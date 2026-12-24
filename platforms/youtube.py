"""YouTube media extractor."""
import os
import time
from typing import Any

import yt_dlp

from core.archive import (
    HISTORY_FILE,
    RESULT_DOWNLOADED,
    RESULT_FAILED,
    RESULT_SKIPPED,
    add_to_archive,
    check_disk_presence,
    find_downloaded_media_file,
    get_archive_set,
    is_archived,
    sanitize_filename,
    tag_audio_metadata,
)
from core.constants import assign_menu_hotkey
from core.instances import config_mgr
from core.naming import resolve_handler_outtmpl
from core.ytdl_format import (
    apply_resilient_ytdl_defaults,
    get_ydl_format,
)
from platforms.base import (
    filter_playlist_items,
)
from ui.components import ask_input, interactive_select
from ui.dashboard import interruptible_sleep
from ui.theme import console

_USER_PLAYLISTS_CACHE: dict[str, tuple[float, list[dict]]] = {}
_USER_PLAYLISTS_TTL = 600.0


class _SilentYdlLogger:
    """Suppress raw yt-dlp console errors while recording the latest failure message."""

    def __init__(self):
        self.last_error = ""

    def debug(self, msg: str):
        pass

    def info(self, msg: str):
        pass

    def warning(self, msg: str):
        pass

    def error(self, msg: str):
        if msg:
            self.last_error = str(msg).strip()


def _download_youtube_with_anon_fallback(
    target_url: str,
    sub_opts: dict,
    retry_label: str,
    cookie_policy: str = "public_first",
    fallback_cookie_file: str | None = None,
    prefetched_info: dict | None = None,
) -> tuple[int, str]:
    """Download a YouTube item honoring public_first or auth_required policy.

    Returns (return_code, last_error_message).
    """
    err_logger = _SilentYdlLogger()
    run_opts = dict(sub_opts)
    run_opts["logger"] = err_logger
    run_opts.setdefault("ignoreerrors", False)
    has_cookies = bool(run_opts.get("cookiejar") or run_opts.get("cookiefile"))

    def _run_once(opts: dict, info: dict | None) -> int:
        apply_resilient_ytdl_defaults(opts)
        try:
            with yt_dlp.YoutubeDL(opts) as runner:
                if info is not None and not info.get("_is_flat") and info.get("formats"):
                    res = runner.process_ie_result(info, download=True)
                    return 0 if res is not None else 1
                return runner.download([target_url])
        except yt_dlp.utils.DownloadError as exc:
            err_logger.error(str(exc))
            return 1
        except Exception as exc:
            err_logger.error(str(exc))
            return 1

    # Public-first: try anonymously first, silently fall back to cookies only on failure.
    if cookie_policy == "public_first" and not has_cookies:
        ret = _run_once(run_opts, prefetched_info)
        if ret == 0:
            return 0, ""
        fb_cookie = fallback_cookie_file or config_mgr.get_effective_cookie_file("youtube")
        if fb_cookie and os.path.isfile(fb_cookie):
            auth_opts = dict(run_opts)
            auth_opts["cookiefile"] = fb_cookie
            auth_opts.pop("cookiejar", None)
            err_logger.last_error = ""
            ret = _run_once(auth_opts, None)
            return ret, "" if ret == 0 else err_logger.last_error
        return ret, err_logger.last_error

    # Authenticated-first (or explicit cookiefile attached): try cookies, fall back to anon.
    ret = _run_once(run_opts, prefetched_info)
    if ret != 0 and has_cookies:
        console.print(f"[yellow]  [!] {retry_label} (HTTP 403 or session error). Retrying anonymously...[/yellow]")
        anon_opts = dict(run_opts)
        anon_opts.pop("cookiejar", None)
        anon_opts.pop("cookiefile", None)
        err_logger.last_error = ""
        ret = _run_once(anon_opts, None)
    return ret, "" if ret == 0 else err_logger.last_error


def _maybe_tag_youtube_audio(
    target_dir: str,
    item_id: str | None,
    mode: str,
    embed_meta: bool,
    title: str,
    artist: str,
    album: str,
    date: str | None,
    cover_url: str | None,
    already_embedded: bool = False,
) -> None:
    """Embed audio metadata and cover art if yt-dlp has not already embedded them."""
    if mode != "audio" or not embed_meta or not item_id or already_embedded:
        return
    media_f = find_downloaded_media_file(target_dir, item_id)
    if media_f:
        tag_audio_metadata(
            media_f,
            title=title,
            artist=artist,
            album=album,
            date=date,
            cover_url=cover_url,
        )


def process_youtube_url(
    url: str,
    output_dir: str,
    ydl: yt_dlp.YoutubeDL,
    archive_path: str,
    archive_set: set,
    mode: str = "video",
    video_quality: str = "best",
    audio_format: str = "mp3",
    audio_quality: str = "192",
    delay: float = 2.0,
    smart_filters: dict = None,
    dashboard: Any = None,
    prefetched_info: dict | None = None,
    cookie_policy: str = "public_first",
    fallback_cookie_file: str | None = None,
) -> tuple[str, int, int, int]:
    """Download YouTube video, short, playlist, or audio using flat discovery when applicable."""
    try:
        info = prefetched_info
        if info is None:
            console.print(f"[cyan]  [*] Inspecting YouTube media information: {url}[/cyan]")
            is_playlist_url = ("list=" in url) or ("/channel/" in url) or ("/@" in url) or ("/playlist" in url) or ("/videos" in url) or ("/shorts" in url)
            if is_playlist_url and isinstance(getattr(ydl, "params", None), dict):
                prev_flat = ydl.params.get("extract_flat")
                ydl.params["extract_flat"] = "in_playlist"
                try:
                    info = ydl.extract_info(url, download=False)
                finally:
                    if prev_flat is None:
                        ydl.params.pop("extract_flat", None)
                    else:
                        ydl.params["extract_flat"] = prev_flat
            else:
                info = ydl.extract_info(url, download=False)
        if not info:
            console.print("[bold red]  [-] Could not retrieve YouTube video info.[/bold red]")
            return (RESULT_FAILED, 0, 0, 1)

        if info.get("_type") == "playlist" and "entries" in info:
            entries = list(info.get("entries") or [])
            if smart_filters:
                if smart_filters.get("items"):
                    entries = filter_playlist_items(entries, smart_filters["items"])
                if smart_filters.get("count_limit"):
                    entries = entries[:smart_filters["count_limit"]]
                if smart_filters.get("date_after"):
                    d_after = smart_filters["date_after"]
                    entries = [e for e in entries if not (e and e.get("upload_date") and e.get("upload_date") < d_after)]
                if smart_filters.get("shorts_only") or smart_filters.get("max_duration"):
                    max_sec = 60 if smart_filters.get("shorts_only") else smart_filters.get("max_duration")
                    entries = [e for e in entries if not (e and e.get("duration") and e.get("duration") > max_sec)]

            playlist_title = sanitize_filename(info.get("title") or "youtube_playlist")
            console.print(f"[bold cyan]  [PLAYLIST] YouTube Playlist/Channel detected: '{playlist_title}' ({len(entries)} items).[/bold cyan]")

            playlist_dir = os.path.join(output_dir, playlist_title)
            os.makedirs(playlist_dir, exist_ok=True)
            pl_archive_path = os.path.join(playlist_dir, HISTORY_FILE)
            pl_archive_set = get_archive_set(pl_archive_path)

            if dashboard and entries:
                dashboard.set_output_dir(playlist_dir)
                queue_items = [
                    sanitize_filename(e.get("title") or f"Video {i:02d}", max_len=60)
                    for i, e in enumerate(entries, 1) if e
                ]
                dashboard.init_queue(queue_items)

            pl_dl = 0
            pl_skip = 0
            pl_fail = 0

            embed_meta = ydl.params.get("_embed_metadata", True)

            for p_idx, entry in enumerate(entries, 1):
                if not entry:
                    continue
                entry_id = entry.get("id")
                entry_title = sanitize_filename(entry.get("title") or f"video_{p_idx}", max_len=140)
                uploader = sanitize_filename(entry.get("uploader") or entry.get("channel") or "youtube_user", max_len=60)

                if dashboard:
                    dashboard.set_batch(current=p_idx, total=len(entries), done=pl_dl, skip=pl_skip, fail=pl_fail)
                    dashboard.start_item(p_idx, title=entry_title, platform="YouTube", mode=mode.upper(), quality=video_quality)

                if entry_id and (is_archived(pl_archive_set, entry_id, "youtube", output_dir=playlist_dir, title=entry_title, mode=mode) or is_archived(archive_set, entry_id, "youtube", output_dir=playlist_dir, title=entry_title, mode=mode)):
                    console.print(f"[bold blue]  [>>] [{p_idx}/{len(entries)}] [SKIPPED] Already downloaded: {entry_title} (ID: {entry_id})[/bold blue]")
                    pl_skip += 1
                    if dashboard:
                        dashboard.finish_item(p_idx, status="SKIP", done=pl_dl, skip=pl_skip, fail=pl_fail)
                    continue

                console.print(f"[bold cyan]--- [{p_idx}/{len(entries)}] YouTube Item: {entry_title} ---[/bold cyan]")
                entry_url = entry.get("url") or entry.get("webpage_url") or f"https://www.youtube.com/watch?v={entry_id}"

                sub_opts = dict(ydl.params)
                sub_opts.pop("cookiesfrombrowser", None)
                if ydl.cookiejar:
                    sub_opts["cookiejar"] = ydl.cookiejar

                default_pl_tmpl = os.path.join(playlist_dir, f"{p_idx:03d}_{uploader}_{entry_id}_{entry_title}.%(ext)s")
                sub_opts["outtmpl"] = resolve_handler_outtmpl(
                    playlist_dir,
                    "youtube",
                    ydl.params,
                    default_pl_tmpl,
                    playlist_index=p_idx,
                    quality_hint=audio_quality if mode == "audio" else video_quality,
                )
                fmt_str, pps = get_ydl_format(
                    mode=mode,
                    video_quality=video_quality,
                    audio_format=audio_format,
                    audio_quality=audio_quality,
                    embed_metadata=embed_meta,
                    audio_lang=ydl.params.get("_audio_lang"),
                )
                sb_pps = ydl.params.get("_sponsorblock_pps") or []
                if sb_pps:
                    pps = list(pps) + list(sb_pps)
                sub_opts["format"] = fmt_str
                if pps:
                    sub_opts["postprocessors"] = pps
                else:
                    sub_opts.pop("postprocessors", None)
                if embed_meta:
                    sub_opts["writethumbnail"] = True

                ret_val = _download_youtube_with_anon_fallback(
                    entry_url,
                    sub_opts,
                    "Item cookie session rejected",
                    cookie_policy=cookie_policy,
                    fallback_cookie_file=fallback_cookie_file,
                )
                ret = ret_val[0] if isinstance(ret_val, tuple) else ret_val
                err_msg = ret_val[1] if isinstance(ret_val, tuple) else ""
                if ret == 0 and (not entry_id or check_disk_presence(playlist_dir, entry_id)):
                    has_embed_pp = any(p.get("key") == "EmbedThumbnail" for p in pps)
                    _maybe_tag_youtube_audio(
                        playlist_dir,
                        entry_id,
                        mode,
                        embed_meta,
                        title=entry.get("title") or entry_title,
                        artist=entry.get("uploader") or entry.get("channel") or uploader,
                        album=playlist_title,
                        date=entry.get("upload_date"),
                        cover_url=entry.get("thumbnail"),
                        already_embedded=has_embed_pp,
                    )
                    if entry_id:
                        add_to_archive(pl_archive_path, entry_id, "youtube")
                        add_to_archive(archive_path, entry_id, "youtube")
                        pl_archive_set.add(f"youtube {entry_id}")
                        archive_set.add(f"youtube {entry_id}")
                    pl_dl += 1
                    if dashboard:
                        dashboard.finish_item(p_idx, status="DONE", done=pl_dl, skip=pl_skip, fail=pl_fail)
                else:
                    pl_fail += 1
                    if err_msg and dashboard:
                        dashboard.add_log("[FAIL]", f"{entry_title}: {err_msg}")
                    if dashboard:
                        dashboard.finish_item(p_idx, status="FAIL", done=pl_dl, skip=pl_skip, fail=pl_fail)

                if delay > 0:
                    if interruptible_sleep(delay):
                        break

            status = RESULT_DOWNLOADED if pl_dl > 0 else (RESULT_SKIPPED if pl_skip > 0 and pl_fail == 0 else RESULT_FAILED)
            return (status, pl_dl, pl_skip, pl_fail)

        else:
            video_id = info.get("id") or str(int(time.time()))
            title = sanitize_filename(info.get("title") or "youtube_video")
            uploader = sanitize_filename(info.get("uploader") or info.get("channel") or "youtube_user")
            target_dir = output_dir
            if ydl.params.get("_organize_mode") == "by_platform_and_creator":
                creator_name = sanitize_filename(info.get("uploader") or info.get("channel") or "Unknown", max_len=60)
                target_dir = os.path.join(output_dir, creator_name)
                os.makedirs(target_dir, exist_ok=True)

            if is_archived(archive_set, video_id, "youtube", output_dir=target_dir, title=title, mode=mode):
                console.print(f"[bold blue]  [>>] [SKIPPED] Already downloaded previously (YouTube ID: {video_id})[/bold blue]")
                return (RESULT_SKIPPED, 0, 1, 0)

            sub_opts = dict(ydl.params)
            sub_opts.pop("cookiesfrombrowser", None)
            if ydl.cookiejar:
                sub_opts["cookiejar"] = ydl.cookiejar

            embed_meta = ydl.params.get("_embed_metadata", True)
            clean_title = sanitize_filename(info.get("title") or "youtube_video", max_len=140)
            default_yt_tmpl = os.path.join(target_dir, f"youtube_{uploader}_{video_id}_{clean_title}.%(ext)s")
            sub_opts["outtmpl"] = resolve_handler_outtmpl(
                target_dir,
                "youtube",
                ydl.params,
                default_yt_tmpl,
                quality_hint=audio_quality if mode == "audio" else video_quality,
            )
            fmt_str, pps = get_ydl_format(
                mode=mode,
                video_quality=video_quality,
                audio_format=audio_format,
                audio_quality=audio_quality,
                embed_metadata=embed_meta,
                audio_lang=ydl.params.get("_audio_lang"),
            )
            sb_pps = ydl.params.get("_sponsorblock_pps") or []
            if sb_pps:
                pps = list(pps) + list(sb_pps)
            sub_opts["format"] = fmt_str
            if pps:
                sub_opts["postprocessors"] = pps
            else:
                sub_opts.pop("postprocessors", None)
            if embed_meta:
                sub_opts["writethumbnail"] = True

            if mode == "audio":
                console.print(f"[bold magenta]  [AUDIO] Downloading YouTube audio as {audio_format.upper()} ({audio_quality}k): {clean_title}[/bold magenta]")
            else:
                q_label = f"({video_quality}p with merged audio)" if video_quality and video_quality != "best" else "(Full HD/Best with merged audio)"
                console.print(f"[bold green]  [VIDEO] Downloading YouTube video {q_label}: {clean_title}[/bold green]")

            ret_val = _download_youtube_with_anon_fallback(
                url,
                sub_opts,
                "YouTube cookie session rejected",
                cookie_policy=cookie_policy,
                fallback_cookie_file=fallback_cookie_file,
                prefetched_info=prefetched_info,
            )
            ret = ret_val[0] if isinstance(ret_val, tuple) else ret_val
            err_msg = ret_val[1] if isinstance(ret_val, tuple) else ""
            if ret == 0 and check_disk_presence(target_dir, video_id):
                has_embed_pp = any(p.get("key") == "EmbedThumbnail" for p in pps)
                _maybe_tag_youtube_audio(
                    target_dir,
                    video_id,
                    mode,
                    embed_meta,
                    title=info.get("title") or clean_title,
                    artist=info.get("uploader") or info.get("channel") or uploader,
                    album=info.get("album") or info.get("playlist_title") or f"{uploader} - YouTube",
                    date=info.get("upload_date"),
                    cover_url=info.get("thumbnail"),
                    already_embedded=has_embed_pp,
                )
                add_to_archive(archive_path, video_id, "youtube")
                archive_set.add(f"youtube {video_id}")
                return (RESULT_DOWNLOADED, 1, 0, 0)

            if err_msg:
                ydl._last_yt_error = err_msg
                if dashboard:
                    dashboard.add_log("[FAIL]", f"{clean_title}: {err_msg}")
            return (RESULT_FAILED, 0, 0, 1)

    except Exception as e:
        console.print(f"[bold red]  [-] Error downloading YouTube media:[/bold red] {e}")
        return (RESULT_FAILED, 0, 0, 1)

def fetch_youtube_user_playlists(cookie_file: str = None) -> list[dict]:
    """Fetch playlists from authenticated YouTube account."""
    playlists = [
        {"id": "WL", "title": "Watch Later (WL)", "desc": "Official YouTube Watch Later queue", "url": "https://www.youtube.com/playlist?list=WL"},
        {"id": "LL", "title": "Liked Videos (LL)", "desc": "All videos you have liked on YouTube", "url": "https://www.youtube.com/playlist?list=LL"},
    ]

    effective_cookie = cookie_file or config_mgr.get_effective_cookie_file("youtube")
    if not effective_cookie or not os.path.isfile(effective_cookie):
        return playlists

    silent_logger = _SilentYdlLogger()
    try:
        console.print("[dim][*] Fetching user playlists from YouTube account...[/dim]")
        ydl_opts = {
            "extract_flat": True,
            "quiet": True,
            "no_warnings": True,
            "cookiefile": effective_cookie,
            "logger": silent_logger,
        }
        apply_resilient_ytdl_defaults(ydl_opts)
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info("https://www.youtube.com/feed/playlists", download=False)
            if info:
                entries = info.get("entries", [])
                for e in entries:
                    pl_id = e.get("id")
                    pl_title = e.get("title") or f"Playlist {pl_id}"
                    pl_url = e.get("url") or f"https://www.youtube.com/playlist?list={pl_id}"
                    item_count = e.get("playlist_count") or e.get("item_count")
                    desc = f"{item_count} items" if item_count else "User playlist"
                    if pl_id and pl_id not in ("WL", "LL"):
                        playlists.append({
                            "id": pl_id,
                            "title": pl_title,
                            "desc": desc,
                            "url": pl_url
                        })
            elif silent_logger.last_error:
                console.print("[yellow][!] Could not fetch YouTube account playlists (cookies lack feed access or expired). Showing default queues.[/yellow]")
    except Exception as exc:
        err_msg = f"{exc} {silent_logger.last_error}".lower()
        if "401" in err_msg or "unauthorized" in err_msg:
            console.print("[yellow][!] Could not fetch YouTube account playlists (HTTP 401 Unauthorized — re-import fresh browser cookies for feed access). Showing default queues.[/yellow]")
        else:
            console.print("[yellow][!] Could not fetch YouTube account playlists right now. Showing default queues.[/yellow]")

    return playlists

def choose_youtube_playlist_to_download(cookie_file: str = None, fetch_account_now: bool = False) -> str | None:
    """Prompt user to select YouTube playlist without blocking menu startup."""
    default_playlists = [
        {"id": "WL", "title": "Watch Later (WL)", "desc": "Official YouTube Watch Later queue", "url": "https://www.youtube.com/playlist?list=WL"},
        {"id": "LL", "title": "Liked Videos (LL)", "desc": "All videos you have liked on YouTube", "url": "https://www.youtube.com/playlist?list=LL"},
    ]
    effective_cookie = cookie_file or config_mgr.get_effective_cookie_file("youtube")
    cache_key = effective_cookie or ""
    playlists: list[dict] = list(default_playlists)

    cached = _USER_PLAYLISTS_CACHE.get(cache_key)
    if fetch_account_now or (cached and (time.monotonic() - cached[0]) < _USER_PLAYLISTS_TTL):
        if cached and not fetch_account_now and (time.monotonic() - cached[0]) < _USER_PLAYLISTS_TTL:
            playlists = cached[1]
        else:
            playlists = fetch_youtube_user_playlists(cookie_file=effective_cookie)
            _USER_PLAYLISTS_CACHE[cache_key] = (time.monotonic(), playlists)

    while True:
        opts = []
        for i, pl in enumerate(playlists, 1):
            opts.append({
                "key": assign_menu_hotkey(i),
                "title": pl["title"],
                "desc": pl["desc"],
                "value": pl["url"],
            })
        if effective_cookie and not cached:
            opts.append({
                "key": assign_menu_hotkey(len(opts) + 1),
                "title": "[LOAD] Fetch My Account Playlists",
                "desc": "Query YouTube for your saved & created playlists (cached 10 min)",
                "value": "load_account",
            })
        opts.append({
            "key": assign_menu_hotkey(len(opts) + 1),
            "title": "[CUSTOM] Enter Playlist URL Manually",
            "desc": "Paste any public, unlisted, or private playlist URL",
            "value": "custom",
        })
        opts.append({
            "key": "0",
            "title": "[BACK] Cancel",
            "desc": "Return to previous menu",
            "value": "cancel",
        })

        chosen = interactive_select("SELECT YOUTUBE PLAYLIST", opts, default_index=0, border_style="red")
        if chosen in ("cancel", "0"):
            return None
        if chosen == "load_account":
            playlists = fetch_youtube_user_playlists(cookie_file=effective_cookie)
            cached = (time.monotonic(), playlists)
            _USER_PLAYLISTS_CACHE[cache_key] = cached
            continue
        if chosen == "custom":
            url = ask_input("[bold green]Enter YouTube Playlist URL[/bold green]")
            return url.strip() if url else None
        return chosen
