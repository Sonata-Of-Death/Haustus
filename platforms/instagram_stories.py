"""Native Instagram Stories & Highlights extractor and interactive A7 terminal browser."""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import requests
import yt_dlp
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)
from rich.table import Table
from rich.text import Text

from core.archive import (
    DEFAULT_OUTPUT_DIR,
    HISTORY_FILE,
    add_to_archive,
    download_file,
    get_archive_set,
    is_archived,
    remove_from_failed_urls,
    sanitize_filename,
    tag_audio_metadata,
)
from core.config import parse_speed_limit_bytes
from core.constants import (
    A7_BRASS,
    A7_DANGER,
    A7_MUTED,
    A7_OK,
    A7_SIGNAL,
    A7_TEXT,
    assign_menu_hotkey,
)
from core.cookies import (
    get_cookie_value,
    get_effective_instagram_cookie_file,
    load_cookie_jar,
    prepare_cookies,
)
from core.media import MediaMaestro
from core.urls import parse_instagram_story_url
from ui.components import ask_input, interactive_select
from ui.theme import BOX_STYLES, config_mgr, console

_IG_APP_ID = "936619743392459"
_IG_HIGHLIGHTS_QUERY_HASH = "d4d88dc1500312af6f937f7b804c68c3"
_IG_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)


@dataclass
class StoryItem:
    """Single Instagram Story or Highlight media item."""

    story_id: str
    media_type: str
    media_url: str
    thumbnail_url: str | None
    taken_at: int
    duration: float | None
    width: int
    height: int
    username: str
    title: str


@dataclass
class HighlightReel:
    """Instagram Story Highlight reel summary entry."""

    highlight_id: str
    reel_id: str
    title: str
    media_count: int
    created_at: int
    cover_url: str | None = None


def parse_index_selection(raw: str, total: int) -> list[int]:
    """Parse 'all', 'a', or comma/range indices ('1,3,5-8') into sorted 0-based indices."""
    if total <= 0:
        return []
    text = (raw or "").strip().lower()
    if not text:
        return []
    if text in ("all", "a", "*"):
        return list(range(total))
    picked: set[int] = set()
    for part in text.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            bounds = token.split("-", 1)
            if bounds[0].strip().isdigit() and bounds[1].strip().isdigit():
                start = int(bounds[0].strip())
                end = int(bounds[1].strip())
                if start > end:
                    start, end = end, start
                for idx in range(start, end + 1):
                    if 1 <= idx <= total:
                        picked.add(idx - 1)
        elif token.isdigit():
            idx = int(token)
            if 1 <= idx <= total:
                picked.add(idx - 1)
    return sorted(picked)


def format_relative_age(taken_at: int, now: float | None = None) -> str:
    """Format a Unix timestamp as compact relative age or YYYY-MM-DD."""
    if not taken_at or taken_at <= 0:
        return "-"
    ref = time.time() if now is None else now
    delta = max(0.0, ref - float(taken_at))
    if delta < 3600:
        return f"{max(1, int(delta // 60))}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    if delta < 7 * 86400:
        return f"{int(delta // 86400)}d ago"
    return datetime.fromtimestamp(taken_at).strftime("%Y-%m-%d")


def _pick_best_candidate(candidates: list[dict[str, Any]]) -> tuple[str | None, int, int]:
    """Return (url, width, height) for the highest-resolution media candidate."""
    best_url: str | None = None
    best_w = 0
    best_h = 0
    best_area = -1
    for cand in candidates:
        if not isinstance(cand, dict):
            continue
        url = cand.get("url")
        if not url or not isinstance(url, str):
            continue
        w = int(cand.get("width") or 0)
        h = int(cand.get("height") or 0)
        area = w * h
        if area > best_area:
            best_area = area
            best_url = url
            best_w = w
            best_h = h
    return best_url, best_w, best_h


def _extract_cover_url(node: dict[str, Any]) -> str | None:
    """Extract highlight cover image URL from REST or GraphQL shapes."""
    cover_media = node.get("cover_media") or {}
    if isinstance(cover_media, dict):
        cropped = cover_media.get("cropped_image_version") or {}
        if isinstance(cropped, dict) and cropped.get("url"):
            return str(cropped["url"])
        if cover_media.get("thumbnail_src"):
            return str(cover_media["thumbnail_src"])
    return None


def parse_highlights_tray(payload: dict[str, Any]) -> list[HighlightReel]:
    """Parse Instagram Highlights tray from REST API or GraphQL fallback JSON."""
    results: list[HighlightReel] = []
    tray = payload.get("tray")
    if isinstance(tray, list):
        for entry in tray:
            if not isinstance(entry, dict):
                continue
            raw_id = str(entry.get("id") or "").strip()
            if not raw_id:
                continue
            hl_id = raw_id.split(":", 1)[1] if raw_id.startswith("highlight:") else raw_id
            reel_id = raw_id if raw_id.startswith("highlight:") else f"highlight:{hl_id}"
            title = str(entry.get("title") or "Highlight").strip() or "Highlight"
            count = int(entry.get("media_count") or len(entry.get("items") or []) or 0)
            created_at = int(entry.get("created_at") or entry.get("latest_reel_media") or 0)
            results.append(
                HighlightReel(
                    highlight_id=hl_id,
                    reel_id=reel_id,
                    title=title,
                    media_count=count,
                    created_at=created_at,
                    cover_url=_extract_cover_url(entry),
                )
            )
        return results

    edges = (
        payload.get("data", {})
        .get("user", {})
        .get("edge_highlight_reels", {})
        .get("edges")
    )
    if isinstance(edges, list):
        for edge in edges:
            node = edge.get("node") if isinstance(edge, dict) else None
            if not isinstance(node, dict):
                continue
            hl_id = str(node.get("id") or "").strip()
            if not hl_id:
                continue
            hl_id = hl_id.split(":", 1)[1] if hl_id.startswith("highlight:") else hl_id
            title = str(node.get("title") or "Highlight").strip() or "Highlight"
            results.append(
                HighlightReel(
                    highlight_id=hl_id,
                    reel_id=f"highlight:{hl_id}",
                    title=title,
                    media_count=int(node.get("media_count") or 0),
                    created_at=int(node.get("created_at") or 0),
                    cover_url=_extract_cover_url(node),
                )
            )
    return results


def _locate_reel_dict(payload: dict[str, Any], reel_id: str) -> dict[str, Any] | None:
    """Locate target reel dict inside reels_media API response."""
    reels_map = payload.get("reels")
    if isinstance(reels_map, dict) and reels_map:
        if reel_id in reels_map and isinstance(reels_map[reel_id], dict):
            return reels_map[reel_id]
        for val in reels_map.values():
            if isinstance(val, dict):
                return val
    reels_list = payload.get("reels_media")
    if isinstance(reels_list, list) and reels_list:
        for entry in reels_list:
            if isinstance(entry, dict) and str(entry.get("id") or "") == reel_id:
                return entry
        first = reels_list[0]
        if isinstance(first, dict):
            return first
    return None


def _parse_single_story_item(
    item: dict[str, Any],
    username: str,
    reel_title: str,
) -> StoryItem | None:
    """Convert one Instagram reel media entry into a StoryItem dataclass."""
    raw_id = str(item.get("pk") or item.get("id") or "").strip()
    story_id = raw_id.split("_", 1)[0]
    if not story_id:
        return None
    img_cands = (item.get("image_versions2") or {}).get("candidates") or []
    thumb_url, img_w, img_h = _pick_best_candidate(img_cands)
    vid_cands = item.get("video_versions") or []
    is_video = item.get("media_type") == 2 or bool(vid_cands)
    if is_video and vid_cands:
        vid_url, vid_w, vid_h = _pick_best_candidate(vid_cands)
        if not vid_url:
            return None
        dur_raw = item.get("video_duration")
        duration = float(dur_raw) if dur_raw is not None else None
        return StoryItem(
            story_id=story_id,
            media_type="video",
            media_url=vid_url,
            thumbnail_url=thumb_url,
            taken_at=int(item.get("taken_at") or 0),
            duration=duration,
            width=vid_w or img_w,
            height=vid_h or img_h,
            username=username,
            title=reel_title or f"Story {story_id}",
        )
    if not thumb_url:
        return None
    return StoryItem(
        story_id=story_id,
        media_type="photo",
        media_url=thumb_url,
        thumbnail_url=thumb_url,
        taken_at=int(item.get("taken_at") or 0),
        duration=None,
        width=img_w,
        height=img_h,
        username=username,
        title=reel_title or f"Story {story_id}",
    )


def parse_reel_items(
    payload: dict[str, Any],
    reel_id: str,
    fallback_user: str = "",
) -> tuple[list[StoryItem], str, str]:
    """Parse story or highlight items from Instagram reels_media JSON."""
    reel = _locate_reel_dict(payload, reel_id)
    if not reel:
        return [], "", fallback_user or "instagram_user"
    reel_title = str(reel.get("title") or "").strip()
    user_dict = reel.get("user") if isinstance(reel.get("user"), dict) else {}
    username = str((user_dict or {}).get("username") or fallback_user or "instagram_user").strip()
    items: list[StoryItem] = []
    for raw_item in reel.get("items") or []:
        if not isinstance(raw_item, dict):
            continue
        parsed = _parse_single_story_item(raw_item, username, reel_title)
        if parsed is not None:
            items.append(parsed)
    return items, reel_title, username


def _ig_api_headers(session: requests.Session) -> dict[str, str]:
    """Build standard Instagram Web API headers with CSRF token when present."""
    headers = {
        "User-Agent": _IG_UA,
        "X-IG-App-ID": _IG_APP_ID,
        "X-Requested-With": "XMLHttpRequest",
        "Referer": "https://www.instagram.com/",
    }
    csrf = get_cookie_value(session.cookies, "csrftoken", "instagram.com")
    if csrf:
        headers["X-CSRFToken"] = csrf
    return headers


def _make_ig_session(
    cookie_file: str | None = None,
    proxy: str | None = None,
) -> requests.Session:
    """Create a requests.Session configured with optional cookies and proxy."""
    session = requests.Session()
    if cookie_file and os.path.isfile(cookie_file):
        cj = load_cookie_jar(cookie_file)
        if cj:
            session.cookies.update(cj)
    if proxy:
        session.proxies = {"http": proxy, "https": proxy}
    return session


def _resolve_session_order(
    cookie_file: str | None,
    cookie_policy: str,
) -> list[tuple[str, str | None]]:
    """Build ordered (label, cookie_path) attempts honoring public-first policy."""
    explicit_valid = cookie_file if (cookie_file and os.path.isfile(cookie_file)) else None
    saved_valid = get_effective_instagram_cookie_file(cookie_file)
    if saved_valid and not os.path.isfile(saved_valid):
        saved_valid = None

    if explicit_valid or cookie_policy == "always_use_cookies":
        eff = explicit_valid or saved_valid
        order: list[tuple[str, str | None]] = []
        if eff:
            order.append(("auth", eff))
        order.append(("anon", None))
        return order

    order = [("anon", None)]
    if saved_valid:
        order.append(("auth", saved_valid))
    return order


def resolve_instagram_user_id(
    username: str,
    session: requests.Session,
) -> tuple[str | None, str]:
    """Resolve an Instagram @username to its numeric user_id."""
    clean = username.lstrip("@").strip()
    if not clean:
        return None, "not_found"
    headers = _ig_api_headers(session)
    api_url = f"https://www.instagram.com/api/v1/users/web_profile_info/?username={clean}"
    try:
        resp = session.get(api_url, headers=headers, timeout=10)
        if resp.status_code in (401, 403):
            return None, "auth_required"
        if resp.status_code == 429:
            return None, "rate_limited"
        if resp.status_code == 200:
            data = resp.json()
            user = (data.get("data") or {}).get("user")
            if isinstance(user, dict) and user.get("id"):
                return str(user["id"]), "ok"
            if isinstance(data, dict) and (data.get("data") or {}).get("user") is None:
                return None, "not_found"
    except Exception:
        pass

    try:
        page_resp = session.get(
            f"https://www.instagram.com/{clean}/",
            headers={"User-Agent": _IG_UA, "Accept-Language": "en-US,en;q=0.9"},
            timeout=10,
        )
        if page_resp.status_code in (401, 403):
            return None, "auth_required"
        if page_resp.status_code == 429:
            return None, "rate_limited"
        if page_resp.status_code == 200:
            html = page_resp.text
            for pattern in (r'"profilePage_(\d+)"', r'"user_id":"(\d+)"'):
                match = re.search(pattern, html)
                if match:
                    return match.group(1), "ok"
    except Exception:
        pass
    return None, "not_found"


def fetch_user_highlights_tray(
    user_id: str,
    session: requests.Session,
) -> tuple[list[HighlightReel], str]:
    """Fetch a user's Highlights tray via REST API with GraphQL fallback."""
    headers = _ig_api_headers(session)
    rest_url = f"https://www.instagram.com/api/v1/highlights/{user_id}/highlights_tray/"
    status = "empty"
    try:
        resp = session.get(rest_url, headers=headers, timeout=12)
        if resp.status_code in (401, 403):
            status = "auth_required"
        elif resp.status_code == 429:
            status = "rate_limited"
        elif resp.status_code == 200:
            highlights = parse_highlights_tray(resp.json())
            if highlights:
                return highlights, "ok"
            status = "empty"
    except Exception:
        status = "error"

    if status in ("auth_required", "rate_limited"):
        return [], status

    variables = json.dumps({"user_id": str(user_id), "include_highlight_reels": True})
    try:
        gql_resp = session.get(
            "https://www.instagram.com/graphql/query/",
            headers=headers,
            params={"query_hash": _IG_HIGHLIGHTS_QUERY_HASH, "variables": variables},
            timeout=12,
        )
        if gql_resp.status_code in (401, 403):
            return [], "auth_required"
        if gql_resp.status_code == 429:
            return [], "rate_limited"
        if gql_resp.status_code == 200:
            highlights = parse_highlights_tray(gql_resp.json())
            return highlights, ("ok" if highlights else "empty")
    except Exception:
        pass
    return [], status


def fetch_reel_media(
    reel_id: str,
    session: requests.Session,
    fallback_user: str = "",
) -> tuple[list[StoryItem], str, str, str]:
    """Fetch stories or highlight items from Instagram reels_media endpoint."""
    headers = _ig_api_headers(session)
    url = f"https://www.instagram.com/api/v1/feed/reels_media/?reel_ids={reel_id}"
    try:
        resp = session.get(url, headers=headers, timeout=12)
        if resp.status_code in (401, 403):
            return [], "", fallback_user, "auth_required"
        if resp.status_code == 429:
            return [], "", fallback_user, "rate_limited"
        if resp.status_code == 200:
            items, title, username = parse_reel_items(
                resp.json(),
                reel_id,
                fallback_user=fallback_user,
            )
            return items, title, username, ("ok" if items else "empty")
    except Exception:
        return [], "", fallback_user, "error"
    return [], "", fallback_user, "error"


def _prompt_for_ig_cookie() -> str | None:
    """Interactively ask user for an Instagram sessionid when auth is required."""
    console.print(
        f"[bold {A7_BRASS}][!] Instagram requires a logged-in session to read Stories/Highlights for this account.[/bold {A7_BRASS}]"
    )
    raw_c = ask_input(f"[bold {A7_SIGNAL}]Paste your Instagram sessionid (or press Enter/Esc to cancel)[/bold {A7_SIGNAL}]")
    if not raw_c:
        return None
    c_path = prepare_cookies(raw_c)
    return c_path if (c_path and os.path.isfile(c_path)) else None


def _fetch_stories_with_fallback(
    username: str | None = None,
    highlight_id: str | None = None,
    cookie_file: str | None = None,
    cookie_policy: str = "public_first",
    proxy: str | None = None,
    interactive: bool = False,
) -> tuple[tuple[list[StoryItem], str, str] | None, str, str | None]:
    """Fetch stories or a specific highlight reel with public-first + cookie fallback."""
    order = _resolve_session_order(cookie_file, cookie_policy)
    tried_auth = False
    last_status = "error"

    def _attempt(c_path: str | None) -> tuple[tuple[list[StoryItem], str, str] | None, str]:
        with _make_ig_session(c_path, proxy=proxy) as session:
            if highlight_id:
                reel_id = f"highlight:{highlight_id}"
                items, title, user, status = fetch_reel_media(
                    reel_id,
                    session,
                    fallback_user=username or "highlights",
                )
                return ((items, title, user), status) if status == "ok" else (None, status)
            clean_user = (username or "").lstrip("@").strip()
            uid, uid_status = resolve_instagram_user_id(clean_user, session)
            if not uid:
                return None, uid_status
            items, title, user, status = fetch_reel_media(uid, session, fallback_user=clean_user)
            return ((items, title, user), status) if status == "ok" else (None, status)

    for label, c_path in order:
        if label == "auth":
            tried_auth = True
        data, status = _attempt(c_path)
        if data is not None:
            return data, "ok", c_path
        last_status = status
        if status == "empty" and label == "auth":
            return None, "empty", c_path

    if interactive and not tried_auth and last_status in ("auth_required", "rate_limited"):
        new_cookie = _prompt_for_ig_cookie()
        if new_cookie:
            data, status = _attempt(new_cookie)
            if data is not None:
                return data, "ok", new_cookie
            last_status = status
            return None, last_status, new_cookie
    return None, last_status, None


def _fetch_highlights_tray_with_fallback(
    username: str,
    cookie_file: str | None = None,
    cookie_policy: str = "public_first",
    proxy: str | None = None,
    interactive: bool = False,
) -> tuple[list[HighlightReel] | None, str, str | None]:
    """Fetch a user's Highlights tray with public-first + cookie fallback."""
    order = _resolve_session_order(cookie_file, cookie_policy)
    tried_auth = False
    last_status = "error"
    clean_user = username.lstrip("@").strip()

    def _attempt(c_path: str | None) -> tuple[list[HighlightReel] | None, str]:
        with _make_ig_session(c_path, proxy=proxy) as session:
            uid, uid_status = resolve_instagram_user_id(clean_user, session)
            if not uid:
                return None, uid_status
            highlights, status = fetch_user_highlights_tray(uid, session)
            return (highlights, "ok") if status == "ok" else (None, status)

    for label, c_path in order:
        if label == "auth":
            tried_auth = True
        tray, status = _attempt(c_path)
        if tray is not None:
            return tray, "ok", c_path
        last_status = status
        if status == "empty" and label == "auth":
            return [], "empty", c_path

    if interactive and not tried_auth and last_status in ("auth_required", "rate_limited"):
        new_cookie = _prompt_for_ig_cookie()
        if new_cookie:
            tray, status = _attempt(new_cookie)
            if tray is not None:
                return tray, "ok", new_cookie
            return ([] if status == "empty" else None), status, new_cookie
    return ([] if last_status == "empty" else None), last_status, None


def _render_stories_table(
    username: str,
    title: str,
    items: list[StoryItem],
    archive_set: set[str],
    output_dir: str,
) -> None:
    """Render an A7-styled Rich table summarizing stories or highlight items."""
    heading = f"@{username} - {title}" if title else f"@{username} Stories"
    table = Table(
        title=f"[bold {A7_SIGNAL}]{heading} ({len(items)} items)[/bold {A7_SIGNAL}]",
        box=BOX_STYLES["normal"],
        border_style=A7_SIGNAL,
        header_style=f"bold {A7_BRASS}",
        expand=True,
    )
    table.add_column("#", width=4, style=f"dim {A7_MUTED}")
    table.add_column("Type", width=8)
    table.add_column("Resolution", width=12, style=f"{A7_TEXT}")
    table.add_column("Duration", width=10, style=f"{A7_MUTED}")
    table.add_column("Posted", width=12, style=f"{A7_BRASS}")
    table.add_column("Status", width=10)

    for idx, item in enumerate(items, 1):
        type_text = (
            Text("[VIDEO]", style=f"bold {A7_SIGNAL}")
            if item.media_type == "video"
            else Text("[PHOTO]", style=f"bold {A7_OK}")
        )
        res_str = f"{item.width}x{item.height}" if item.width and item.height else "-"
        dur_str = f"{item.duration:.1f}s" if item.duration is not None else "-"
        posted_str = format_relative_age(item.taken_at)
        saved = is_archived(archive_set, item.story_id, "instagram", output_dir=output_dir)
        status_text = (
            Text("[SAVED]", style=f"bold {A7_OK}")
            if saved
            else Text("[NEW]", style=f"bold {A7_SIGNAL}")
        )
        table.add_row(str(idx), type_text, res_str, dur_str, posted_str, status_text)

    console.print(table)


def _prompt_story_items_selection(
    username: str,
    title: str,
    items: list[StoryItem],
    archive_set: set[str],
    output_dir: str,
) -> list[StoryItem] | None:
    """Display items table and let the user download all or select specific indices."""
    _render_stories_table(username, title, items, archive_set, output_dir)
    new_count = sum(
        1 for it in items if not is_archived(archive_set, it.story_id, "instagram", output_dir=output_dir)
    )
    opts = [
        {
            "key": "A",
            "title": f"Download All Items ({new_count} new / {len(items)} total)",
            "desc": "Downloads unarchived photos and videos in full resolution",
            "value": "all",
        },
        {
            "key": "S",
            "title": "Select Specific Items (e.g. 1,3,5-8)",
            "desc": "Pick individual items by row number from the table above",
            "value": "select",
        },
        {"key": "0", "title": "Cancel", "desc": "Return without downloading", "value": "cancel"},
    ]
    choice = interactive_select("STORY DOWNLOAD OPTIONS", opts, default_index=0, border_style=A7_SIGNAL)
    if not choice or choice == "cancel":
        return None
    if choice == "all":
        return items
    raw_sel = ask_input(f"[bold {A7_SIGNAL}]Enter item numbers (e.g. 1,3,5-8 or all)[/bold {A7_SIGNAL}]")
    if not raw_sel:
        return None
    indices = parse_index_selection(raw_sel, len(items))
    if not indices:
        console.print(f"[bold {A7_DANGER}][-] No valid item numbers selected.[/bold {A7_DANGER}]")
        return None
    return [items[i] for i in indices]


def _prompt_highlights_selection(
    username: str,
    highlights: list[HighlightReel],
) -> tuple[str, list[HighlightReel]] | None:
    """Present an interactive A7 menu to browse and choose Highlights by @username."""
    total_items = sum(h.media_count for h in highlights)
    opts: list[dict[str, Any]] = [
        {
            "key": "A",
            "title": f"Download ALL Highlights ({len(highlights)} highlights, {total_items} items)",
            "desc": "Saves each Highlight into its own subfolder",
            "value": ("all", None),
        },
        {
            "key": "M",
            "title": "Select Multiple Highlights (e.g. 1,3,5)",
            "desc": "Choose several Highlights at once by index",
            "value": ("multi", None),
        },
    ]
    for idx, hl in enumerate(highlights, 1):
        hotkey = assign_menu_hotkey(idx, reserved={"A", "M", "0"})
        age = format_relative_age(hl.created_at)
        count_label = f"{hl.media_count} items" if hl.media_count else "Open"
        opts.append(
            {
                "key": hotkey,
                "title": f"{idx}. {hl.title}",
                "desc": f"{count_label} | {age}",
                "value": ("single", idx - 1),
            }
        )
    opts.append({"key": "0", "title": "Cancel", "desc": "Return without downloading", "value": ("cancel", None)})

    picked = interactive_select(
        f"INSTAGRAM HIGHLIGHTS - @{username.lstrip('@')}",
        opts,
        default_index=0,
        border_style=A7_SIGNAL,
    )
    if not picked or picked[0] == "cancel":
        return None
    action, pos = picked
    if action == "all":
        return ("all", highlights)
    if action == "single" and isinstance(pos, int):
        return ("single", [highlights[pos]])
    raw_sel = ask_input(f"[bold {A7_SIGNAL}]Enter Highlight numbers (e.g. 1,3,5-7 or all)[/bold {A7_SIGNAL}]")
    if not raw_sel:
        return None
    indices = parse_index_selection(raw_sel, len(highlights))
    if not indices:
        console.print(f"[bold {A7_DANGER}][-] No valid Highlight numbers selected.[/bold {A7_DANGER}]")
        return None
    return ("multi", [highlights[i] for i in indices])


def _download_single_story_item(
    item: StoryItem,
    idx: int,
    target_dir: str,
    session: requests.Session,
    progress: Progress,
    mode: str,
    audio_format: str,
    audio_quality: str,
    embed_metadata: bool,
    speed_limit_bytes: int | None,
) -> bool:
    """Download one StoryItem (photo or video, with optional audio extraction)."""
    date_prefix = datetime.fromtimestamp(item.taken_at).strftime("%Y%m%d") if item.taken_at > 0 else "story"
    stem = sanitize_filename(f"{date_prefix}_{idx:02d}_{item.story_id}")
    ext = "jpg" if item.media_type == "photo" else "mp4"
    out_path = os.path.join(target_dir, f"{stem}.{ext}")
    label = f"[{idx:02d}] {item.media_type.upper()} {item.story_id}"
    task_id = progress.add_task(label, total=None)

    def _on_progress(event: dict[str, Any]) -> None:
        total = event.get("total_bytes") or 0
        done = event.get("downloaded_bytes") or 0
        if total > 0:
            progress.update(task_id, total=total, completed=done)
        elif done > 0:
            progress.update(task_id, completed=done)

    ok = download_file(
        item.media_url,
        out_path,
        session,
        progress_callback=_on_progress,
        speed_limit_bytes=speed_limit_bytes,
    )
    progress.remove_task(task_id)
    if not ok or not os.path.isfile(out_path):
        return False

    if mode == "audio" and item.media_type == "video":
        audio_ext = audio_format.lower().lstrip(".") or "mp3"
        audio_out = os.path.join(target_dir, f"{stem}.{audio_ext}")
        extracted = MediaMaestro(lazy=True).extract_audio(
            out_path,
            audio_out,
            audio_format=audio_ext,
            bitrate=audio_quality,
        )
        try:
            os.remove(out_path)
        except OSError:
            pass
        if not extracted or not os.path.isfile(audio_out):
            return False
        if embed_metadata:
            tag_audio_metadata(
                audio_out,
                title=item.title or f"Story {item.story_id}",
                artist=item.username,
                album=f"{item.username} - Instagram Stories",
                cover_url=item.thumbnail_url,
            )
    return True


def download_story_items(
    items: list[StoryItem],
    target_dir: str,
    session: requests.Session,
    mode: str = "video",
    audio_format: str = "mp3",
    audio_quality: str = "192",
    embed_metadata: bool = True,
    delay: float = 1.0,
    speed_limit_bytes: int | None = None,
    archive_path: str | None = None,
    archive_set: set[str] | None = None,
) -> tuple[int, int, int]:
    """Download a list of StoryItem entries with Rich progress and archive deduplication."""
    os.makedirs(target_dir, exist_ok=True)
    eff_archive_path = archive_path or os.path.join(target_dir, HISTORY_FILE)
    eff_archive_set = archive_set if archive_set is not None else get_archive_set(eff_archive_path)
    downloaded = skipped = failed = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold cyan]{task.description}[/bold cyan]"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        for idx, item in enumerate(items, 1):
            if is_archived(eff_archive_set, item.story_id, "instagram", output_dir=target_dir):
                skipped += 1
                console.print(f"[dim]  [SKIPPED] Story {item.story_id} already archived[/dim]")
                continue
            if mode == "audio" and item.media_type == "photo":
                skipped += 1
                console.print(f"[dim]  [SKIPPED] Photo story {item.story_id} has no audio stream[/dim]")
                continue

            ok = _download_single_story_item(
                item=item,
                idx=idx,
                target_dir=target_dir,
                session=session,
                progress=progress,
                mode=mode,
                audio_format=audio_format,
                audio_quality=audio_quality,
                embed_metadata=embed_metadata,
                speed_limit_bytes=speed_limit_bytes,
            )
            if ok:
                add_to_archive(eff_archive_path, item.story_id, "instagram")
                eff_archive_set.add(f"instagram {item.story_id}")
                remove_from_failed_urls(target_dir, item.story_id)
                downloaded += 1
            else:
                failed += 1
            if delay > 0 and idx < len(items):
                time.sleep(delay)

    console.print(
        f"[bold {A7_OK}][OK] Done:[/bold {A7_OK}] {downloaded} downloaded, {skipped} skipped, {failed} failed -> {target_dir}"
    )
    return downloaded, skipped, failed


def _fallback_to_download_urls(
    story_url: str,
    target_dir: str,
    cookie_file: str | None,
    mode: str,
    video_quality: str,
    audio_format: str,
    audio_quality: str,
    delay: float,
    embed_metadata: bool | None,
    proxy: str | None,
    speed_limit: str | None,
) -> tuple[int, int, int]:
    """Fallback to the standard yt-dlp pipeline when native API extraction fails."""
    from features.downloader import download_urls

    os.makedirs(target_dir, exist_ok=True)
    result = download_urls(
        [story_url],
        output_dir=target_dir,
        cookie_file=cookie_file,
        mode=mode,
        video_quality=video_quality,
        audio_format=audio_format,
        audio_quality=audio_quality,
        delay=delay,
        embed_metadata=embed_metadata,
        proxy=proxy,
        speed_limit=speed_limit,
        is_bulk=True,
    )
    if isinstance(result, tuple) and len(result) == 3:
        return result
    return (0, 0, 0)


def _download_highlight_reel_items(
    hl: HighlightReel,
    base_dir: str,
    winning_cookie: str | None,
    cookie_policy: str,
    proxy: str | None,
    mode: str,
    audio_format: str,
    audio_quality: str,
    embed_metadata: bool,
    delay: float,
    speed_limit_bytes: int | None,
    interactive_items: bool,
) -> tuple[int, int, int]:
    """Fetch and download one HighlightReel into its dedicated subfolder."""
    data, status, used_cookie = _fetch_stories_with_fallback(
        highlight_id=hl.highlight_id,
        cookie_file=winning_cookie,
        cookie_policy="always_use_cookies" if winning_cookie else cookie_policy,
        proxy=proxy,
        interactive=interactive_items,
    )
    if not data:
        console.print(f"[bold {A7_BRASS}][!] Could not fetch Highlight '{hl.title}' (status: {status}).[/bold {A7_BRASS}]")
        return (0, 0, 1)
    items, title, username = data
    folder_label = sanitize_filename(title or hl.title or hl.highlight_id)
    hl_dir = os.path.join(base_dir, folder_label)
    os.makedirs(hl_dir, exist_ok=True)
    arch_path = os.path.join(hl_dir, HISTORY_FILE)
    arch_set = get_archive_set(arch_path)
    selected = items
    if interactive_items and items:
        picked = _prompt_story_items_selection(username, title or hl.title, items, arch_set, hl_dir)
        if not picked:
            return (0, 0, 0)
        selected = picked
    with _make_ig_session(used_cookie or winning_cookie, proxy=proxy) as session:
        return download_story_items(
            selected,
            target_dir=hl_dir,
            session=session,
            mode=mode,
            audio_format=audio_format,
            audio_quality=audio_quality,
            embed_metadata=embed_metadata,
            delay=delay,
            speed_limit_bytes=speed_limit_bytes,
            archive_path=arch_path,
            archive_set=arch_set,
        )


def _handle_highlights_by_username(
    username: str,
    output_dir: str,
    cookie_file: str | None,
    eff_policy: str,
    proxy: str | None,
    mode: str,
    audio_format: str,
    audio_quality: str,
    eff_embed: bool,
    delay: float,
    eff_speed: int | None,
    interactive: bool,
) -> tuple[int, int, int]:
    """Browse and download all or selected Highlights for an Instagram @username."""
    console.print(f"[bold {A7_SIGNAL}][*] Fetching Instagram Highlights tray for @{username}...[/bold {A7_SIGNAL}]")
    highlights, status, winning_cookie = _fetch_highlights_tray_with_fallback(
        username=username,
        cookie_file=cookie_file,
        cookie_policy=eff_policy,
        proxy=proxy,
        interactive=interactive,
    )
    if status == "empty" or (highlights is not None and len(highlights) == 0):
        console.print(f"[bold {A7_BRASS}][INFO] No highlights found for @{username}.[/bold {A7_BRASS}]")
        return (0, 0, 0)
    if not highlights:
        console.print(
            f"[bold {A7_DANGER}][-] Could not load Highlights for @{username} ({status}). "
            "Configure an Instagram session cookie in Settings -> Accounts if this profile requires login.[/bold {A7_DANGER}]"
        )
        return (0, 0, 0)

    if interactive:
        sel = _prompt_highlights_selection(username, highlights)
        if not sel:
            return (0, 0, 0)
        action, chosen_hls = sel
    else:
        action, chosen_hls = "all", highlights

    base_dir = os.path.join(output_dir, f"instagram_{sanitize_filename(username)}_highlights")
    os.makedirs(base_dir, exist_ok=True)
    total_dl = total_skip = total_fail = 0
    for hl in chosen_hls:
        dl, sk, fl = _download_highlight_reel_items(
            hl=hl,
            base_dir=base_dir,
            winning_cookie=winning_cookie,
            cookie_policy=eff_policy,
            proxy=proxy,
            mode=mode,
            audio_format=audio_format,
            audio_quality=audio_quality,
            embed_metadata=eff_embed,
            delay=delay,
            speed_limit_bytes=eff_speed,
            interactive_items=(interactive and action == "single"),
        )
        total_dl += dl
        total_skip += sk
        total_fail += fl
    return (total_dl, total_skip, total_fail)


def download_instagram_stories_or_highlights(
    user_or_url: str,
    output_dir: str = DEFAULT_OUTPUT_DIR,
    cookie_file: str | None = None,
    mode: str = "video",
    video_quality: str = "best",
    audio_format: str = "mp3",
    audio_quality: str = "192",
    delay: float = 2.0,
    embed_metadata: bool | None = None,
    kind: str = "stories",
    cookie_policy: str | None = None,
    proxy: str | None = None,
    interactive: bool = False,
    speed_limit: str | None = None,
) -> tuple[int, int, int]:
    """Download Instagram Stories or Highlights by @username or URL (public-first with cookie fallback)."""
    parsed = parse_instagram_story_url(user_or_url)
    eff_policy = cookie_policy or config_mgr.get_cookie_policy()
    eff_embed = True if embed_metadata is None else embed_metadata
    eff_speed = parse_speed_limit_bytes(speed_limit) if speed_limit else config_mgr.get_speed_limit_bytes()
    username = (parsed.get("username") or "").lstrip("@").strip()
    highlight_id = parsed.get("highlight_id")
    story_id = parsed.get("story_id")
    eff_kind = "highlights" if highlight_id else (kind or parsed.get("kind") or "stories")

    if highlight_id:
        story_url = f"https://www.instagram.com/stories/highlights/{highlight_id}/"
        console.print(f"[bold {A7_SIGNAL}][*] Fetching Instagram Highlight {highlight_id}...[/bold {A7_SIGNAL}]")
        data, _status, winning_cookie = _fetch_stories_with_fallback(
            highlight_id=highlight_id,
            cookie_file=cookie_file,
            cookie_policy=eff_policy,
            proxy=proxy,
            interactive=interactive,
        )
        if not data:
            return _fallback_to_download_urls(
                story_url,
                os.path.join(output_dir, f"instagram_highlight_{highlight_id}"),
                cookie_file,
                mode,
                video_quality,
                audio_format,
                audio_quality,
                delay,
                embed_metadata,
                proxy,
                speed_limit,
            )
        items, title, hl_user = data
        hl_dir = os.path.join(
            output_dir,
            f"instagram_{sanitize_filename(hl_user)}_highlights",
            sanitize_filename(title or highlight_id),
        )
        os.makedirs(hl_dir, exist_ok=True)
        arch_path = os.path.join(hl_dir, HISTORY_FILE)
        arch_set = get_archive_set(arch_path)
        selected = items
        if interactive and items:
            picked = _prompt_story_items_selection(hl_user, title, items, arch_set, hl_dir)
            if not picked:
                return (0, 0, 0)
            selected = picked
        with _make_ig_session(winning_cookie, proxy=proxy) as session:
            return download_story_items(
                selected,
                target_dir=hl_dir,
                session=session,
                mode=mode,
                audio_format=audio_format,
                audio_quality=audio_quality,
                embed_metadata=eff_embed,
                delay=delay,
                speed_limit_bytes=eff_speed,
                archive_path=arch_path,
                archive_set=arch_set,
            )

    if eff_kind == "highlights":
        if not username:
            console.print(f"[bold {A7_DANGER}][-] Please provide a valid Instagram username or Highlight URL.[/bold {A7_DANGER}]")
            return (0, 0, 0)
        return _handle_highlights_by_username(
            username=username,
            output_dir=output_dir,
            cookie_file=cookie_file,
            eff_policy=eff_policy,
            proxy=proxy,
            mode=mode,
            audio_format=audio_format,
            audio_quality=audio_quality,
            eff_embed=eff_embed,
            delay=delay,
            eff_speed=eff_speed,
            interactive=interactive,
        )

    if not username:
        console.print(f"[bold {A7_DANGER}][-] Please provide a valid Instagram username or Story URL.[/bold {A7_DANGER}]")
        return (0, 0, 0)

    story_url = f"https://www.instagram.com/stories/{username}/"
    console.print(f"[bold {A7_SIGNAL}][*] Fetching active Instagram Stories for @{username}...[/bold {A7_SIGNAL}]")
    data, status, winning_cookie = _fetch_stories_with_fallback(
        username=username,
        cookie_file=cookie_file,
        cookie_policy=eff_policy,
        proxy=proxy,
        interactive=interactive,
    )
    target_dir = os.path.join(output_dir, f"instagram_{sanitize_filename(username)}_stories")
    if status == "empty":
        console.print(f"[bold {A7_BRASS}][INFO] No active 24h stories found for @{username}.[/bold {A7_BRASS}]")
        return (0, 0, 0)
    if not data:
        return _fallback_to_download_urls(
            story_url,
            target_dir,
            cookie_file,
            mode,
            video_quality,
            audio_format,
            audio_quality,
            delay,
            embed_metadata,
            proxy,
            speed_limit,
        )

    items, title, st_user = data
    if story_id:
        filtered = [it for it in items if it.story_id == story_id]
        if filtered:
            items = filtered
    os.makedirs(target_dir, exist_ok=True)
    arch_path = os.path.join(target_dir, HISTORY_FILE)
    arch_set = get_archive_set(arch_path)
    selected = items
    if interactive and len(items) > 1:
        picked = _prompt_story_items_selection(st_user, title or "Active Stories", items, arch_set, target_dir)
        if not picked:
            return (0, 0, 0)
        selected = picked
    with _make_ig_session(winning_cookie, proxy=proxy) as session:
        return download_story_items(
            selected,
            target_dir=target_dir,
            session=session,
            mode=mode,
            audio_format=audio_format,
            audio_quality=audio_quality,
            embed_metadata=eff_embed,
            delay=delay,
            speed_limit_bytes=eff_speed,
            archive_path=arch_path,
            archive_set=arch_set,
        )


def process_instagram_story_or_highlight_url(
    url: str,
    output_dir: str,
    ydl: yt_dlp.YoutubeDL,
    session: requests.Session,
    archive_path: str,
    archive_set: set[str],
    mode: str = "video",
    audio_format: str = "mp3",
    audio_quality: str = "192",
    delay: float = 1.0,
    effective_policy: str = "public_first",
) -> tuple[int, int, int, str, bool] | None:
    """Pipeline adapter for Instagram /stories/ and /stories/highlights/ URLs.

    Returns (downloaded, skipped, failed, error_msg, should_retry) on success,
    or None so dispatch.py can fall back to extract_instagram_info (yt-dlp).
    """
    parsed = parse_instagram_story_url(url)
    highlight_id = parsed.get("highlight_id")
    username = parsed.get("username")
    story_id = parsed.get("story_id")
    if not highlight_id and not username:
        return None

    cookie_file = ydl.params.get("cookiefile")
    proxy = ydl.params.get("proxy")
    speed_limit_bytes = ydl.params.get("_speed_limit_bytes")
    embed_metadata = bool(ydl.params.get("_embed_metadata", True))

    data, _status, winning_cookie = _fetch_stories_with_fallback(
        username=username,
        highlight_id=highlight_id,
        cookie_file=cookie_file if isinstance(cookie_file, str) else None,
        cookie_policy=effective_policy,
        proxy=proxy if isinstance(proxy, str) else None,
        interactive=False,
    )
    if not data:
        return None

    items, title, resolved_user = data
    if story_id:
        filtered = [it for it in items if it.story_id == story_id]
        if filtered:
            items = filtered

    if highlight_id:
        target_dir = os.path.join(
            output_dir,
            f"instagram_{sanitize_filename(resolved_user)}_highlights",
            sanitize_filename(title or highlight_id),
        )
    else:
        target_dir = os.path.join(output_dir, f"instagram_{sanitize_filename(resolved_user)}_stories")

    if winning_cookie and os.path.isfile(winning_cookie):
        with _make_ig_session(winning_cookie, proxy=proxy if isinstance(proxy, str) else None) as auth_sess:
            dl, sk, fl = download_story_items(
                items,
                target_dir=target_dir,
                session=auth_sess,
                mode=mode,
                audio_format=audio_format,
                audio_quality=audio_quality,
                embed_metadata=embed_metadata,
                delay=delay,
                speed_limit_bytes=speed_limit_bytes,
                archive_path=archive_path,
                archive_set=archive_set,
            )
    else:
        dl, sk, fl = download_story_items(
            items,
            target_dir=target_dir,
            session=session,
            mode=mode,
            audio_format=audio_format,
            audio_quality=audio_quality,
            embed_metadata=embed_metadata,
            delay=delay,
            speed_limit_bytes=speed_limit_bytes,
            archive_path=archive_path,
            archive_set=archive_set,
        )
    return (dl, sk, fl, "", False)
