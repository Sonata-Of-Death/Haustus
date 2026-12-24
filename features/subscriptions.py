"""Subscriptions & one-click Sync All workflow (flat discovery + archive delta)."""
import os
from typing import Any

import yt_dlp
from rich.table import Table

from core.archive import (
    HISTORY_FILE,
    DirectoryIndex,
    extract_url_item_id,
    get_archive_set,
    is_archived,
    sanitize_filename,
)
from core.constants import A7_BRASS, A7_DANGER, A7_MUTED, A7_OK, A7_SIGNAL, A7_TEXT, assign_menu_hotkey
from core.cookies import get_effective_platform_cookie_file
from core.instances import config_mgr
from core.subscriptions import Subscription, SubscriptionManager
from core.ytdl_format import apply_resilient_ytdl_defaults
from features.downloader import download_urls
from ui.components import ask_input, interactive_confirm, interactive_select, pause_prompt
from ui.theme import BOX_STYLES, clear_terminal, console


def _extract_flat_feed_urls(sub: Subscription) -> list[tuple[str, str | None]]:
    """Fetch recent item (url, item_id) pairs using fast flat extraction."""
    opts: dict[str, Any] = {
        "extract_flat": "in_playlist",
        "playlistend": sub.max_items_per_sync,
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
    }
    if sub.platform == "youtube":
        opts["remote_components"] = ["ejs:github"]
        opts["js_runtimes"] = {"node": {}}
    apply_resilient_ytdl_defaults(opts)

    def _run(run_opts: dict[str, Any]) -> dict[str, Any] | None:
        with yt_dlp.YoutubeDL(run_opts) as ydl:
            return ydl.extract_info(sub.url, download=False)

    info: dict[str, Any] | None = None
    try:
        if sub.cookie_policy == "auth_required":
            c_file = get_effective_platform_cookie_file(sub.platform)
            if c_file:
                opts["cookiefile"] = c_file
        info = _run(opts)
    except Exception:
        info = None

    if not info and sub.cookie_policy == "public_first":
        c_file = get_effective_platform_cookie_file(sub.platform)
        if c_file:
            auth_opts = dict(opts)
            auth_opts["cookiefile"] = c_file
            try:
                info = _run(auth_opts)
            except Exception:
                info = None

    if not info:
        return []

    entries = list(info.get("entries") or [])
    results: list[tuple[str, str | None]] = []
    for entry in entries:
        if not entry or not isinstance(entry, dict):
            continue
        eid = str(entry.get("id") or "").strip() or None
        eurl = str(entry.get("url") or entry.get("webpage_url") or "").strip()
        if not eurl and eid and sub.platform == "youtube":
            eurl = f"https://www.youtube.com/watch?v={eid}"
        if not eurl:
            continue
        if not eid:
            _, eid = extract_url_item_id(eurl)
        results.append((eurl, eid))
    return results


def sync_subscription(
    sub: Subscription,
    output_dir: str | None = None,
    workers: int | None = None,
    dry_run: bool = False,
    filename_template: str | None = None,
    manager: SubscriptionManager | None = None,
) -> dict[str, Any]:
    """Check one subscription for strictly new items and download only deltas."""
    base_dir = os.path.abspath(output_dir or config_mgr.get_default_output_dir())
    subdir = sub.output_subdir or sanitize_filename(sub.name, max_len=60)
    target_dir = os.path.join(base_dir, subdir)
    os.makedirs(target_dir, exist_ok=True)

    archive_path = os.path.join(target_dir, HISTORY_FILE)
    archive_set = get_archive_set(archive_path)
    dir_index = DirectoryIndex(target_dir)

    console.print(f"[bold {A7_SIGNAL}][SYNC][/bold {A7_SIGNAL}] Checking [bold]{sub.name}[/bold] ({sub.platform})...")
    discovered = _extract_flat_feed_urls(sub)
    pending_urls: list[str] = []
    skipped_count = 0

    for item_url, item_id in discovered:
        if item_id and is_archived(
            archive_set,
            item_id,
            sub.platform,
            output_dir=target_dir,
            prompt_missing=False,
            dir_index=dir_index,
        ):
            skipped_count += 1
        else:
            pending_urls.append(item_url)

    if not pending_urls:
        console.print(f"[bold {A7_OK}][SYNC][/bold {A7_OK}] {sub.name}: up to date ({skipped_count} archived, 0 new).")
        if manager and not dry_run:
            manager.record_sync_result(sub.id, 0)
        return {
            "name": sub.name,
            "platform": sub.platform,
            "checked": len(discovered),
            "new": 0,
            "skipped": skipped_count,
            "failed": 0,
            "last_sync": sub.last_synced_at or "Now",
        }

    eff_mode = (config_mgr.get_default_mode() or "video") if sub.mode == "default" else sub.mode
    eff_qual = (config_mgr.get_default_video_quality() or "best") if sub.quality == "default" else sub.quality
    res = download_urls(
        pending_urls,
        output_dir=target_dir,
        mode=eff_mode,
        video_quality=eff_qual,
        audio_format=config_mgr.get_default_audio_format() or "mp3",
        audio_quality=config_mgr.get_default_audio_quality() or "192",
        is_bulk=True,
        use_archive=True,
        dry_run=dry_run,
        cookie_policy=sub.cookie_policy,
        workers=workers,
        filename_template=filename_template,
    )
    dl_ok, dl_skip, dl_fail = res if res else (0, 0, len(pending_urls))
    if manager and not dry_run:
        manager.record_sync_result(sub.id, dl_ok)
    return {
        "name": sub.name,
        "platform": sub.platform,
        "checked": len(discovered),
        "new": dl_ok,
        "skipped": skipped_count + dl_skip,
        "failed": dl_fail,
        "last_sync": "Now" if not dry_run else "Dry-run",
    }


def _print_sync_summary_table(rows: list[dict[str, Any]]) -> None:
    table = Table(
        title=f"[bold {A7_SIGNAL}]SUBSCRIPTIONS SYNC SUMMARY[/bold {A7_SIGNAL}]",
        box=BOX_STYLES["normal"],
        border_style=A7_SIGNAL,
        header_style=f"bold {A7_BRASS}",
        expand=True,
    )
    table.add_column("Channel / Feed", style=f"bold {A7_TEXT}")
    table.add_column("Platform", style=f"{A7_BRASS}")
    table.add_column("Checked", justify="right")
    table.add_column("New", justify="right", style=f"bold {A7_OK}")
    table.add_column("Skipped", justify="right", style=f"dim {A7_MUTED}")
    table.add_column("Failed", justify="right", style=f"bold {A7_DANGER}")
    table.add_column("Last Sync", style=f"dim {A7_MUTED}")

    for r in rows:
        table.add_row(
            str(r["name"]),
            str(r["platform"]).title(),
            str(r["checked"]),
            str(r["new"]),
            str(r["skipped"]),
            str(r["failed"]),
            str(r["last_sync"]),
        )
    console.print()
    console.print(table)
    console.print()


def sync_all_subscriptions(
    output_dir: str | None = None,
    workers: int | None = None,
    dry_run: bool = False,
    filename_template: str | None = None,
    manager: SubscriptionManager | None = None,
) -> list[dict[str, Any]]:
    """Sync all enabled subscriptions sequentially and print a summary table."""
    mgr = manager or SubscriptionManager()
    subs = mgr.list_all(only_enabled=True)
    if not subs:
        console.print(f"[bold {A7_BRASS}][INFO] No enabled subscriptions configured yet. Add one with --sync-add or Menu [D].[/bold {A7_BRASS}]")
        return []
    rows = [
        sync_subscription(
            sub,
            output_dir=output_dir,
            workers=workers,
            dry_run=dry_run,
            filename_template=filename_template,
            manager=mgr,
        )
        for sub in subs
    ]
    _print_sync_summary_table(rows)
    return rows


def run_subscriptions_menu() -> None:
    """Interactive Subscriptions & Sync All menu."""
    mgr = SubscriptionManager()
    while True:
        clear_terminal()
        subs = mgr.list_all()
        tbl = Table(
            title=f"[bold {A7_SIGNAL}]SAVED SUBSCRIPTIONS ({len(subs)})[/bold {A7_SIGNAL}]",
            box=BOX_STYLES["normal"],
            border_style=A7_SIGNAL,
            header_style=f"bold {A7_BRASS}",
            expand=True,
        )
        tbl.add_column("ID", width=18, style=f"dim {A7_MUTED}")
        tbl.add_column("Name", style=f"bold {A7_TEXT}")
        tbl.add_column("Platform", width=12, style=f"{A7_BRASS}")
        tbl.add_column("Status", width=10)
        tbl.add_column("Last Sync", width=18, style=f"dim {A7_MUTED}")
        if not subs:
            tbl.add_row("-", "No subscriptions saved yet", "-", "-", "-")
        else:
            for s in subs:
                st = "[ON]" if s.enabled else "[OFF]"
                tbl.add_row(s.id, s.name, s.platform.title(), st, s.last_synced_at or "Never")
        console.print(tbl)

        opts = [
            {"key": "1", "title": "Sync All Enabled Subscriptions", "desc": "Check every active feed and download only new items", "value": "sync_all"},
            {"key": "2", "title": "Sync One Subscription", "desc": "Pick a single saved channel or playlist to sync", "value": "sync_one"},
            {"key": "3", "title": "Add Channel / Playlist / Account", "desc": "Save a YouTube, TikTok, Instagram, or other feed URL", "value": "add"},
            {"key": "4", "title": "Toggle Enable / Disable", "desc": "Pause or resume a subscription from Sync All", "value": "toggle"},
            {"key": "5", "title": "Remove Subscription", "desc": "Delete a saved subscription (downloaded files stay intact)", "value": "remove"},
            {"key": "0", "title": "[BACK] Return to Main Menu", "desc": "Go back", "value": "back"},
        ]
        pick = interactive_select("SUBSCRIPTIONS & SYNC ALL", opts, default_index=0, border_style=A7_SIGNAL, breadcrumb="Channels  >  Subscriptions")
        if pick in ("back", "cancel", "0", None):
            break

        if pick == "sync_all":
            sync_all_subscriptions(manager=mgr)
            pause_prompt("Press [Enter] to continue...")
        elif pick == "sync_one" and subs:
            s_opts = [{"key": assign_menu_hotkey(i), "title": s.name, "desc": f"{s.platform.title()} | {s.url}", "value": s.id} for i, s in enumerate(subs, 1)]
            s_opts.append({"key": "0", "title": "[BACK] Cancel", "desc": "Cancel", "value": "cancel"})
            chosen = interactive_select("SELECT SUBSCRIPTION TO SYNC", s_opts, default_index=0, border_style=A7_SIGNAL)
            target = mgr.find(str(chosen)) if chosen not in ("cancel", "0", None) else None
            if target:
                sync_subscription(target, manager=mgr)
                pause_prompt("Press [Enter] to continue...")
        elif pick == "add":
            raw_url = ask_input("[bold cyan]Enter channel, playlist, or profile URL[/bold cyan]")
            if raw_url and raw_url.strip():
                raw_name = ask_input("[bold cyan]Display name (optional)[/bold cyan]")
                sub = mgr.add(raw_url.strip(), name=raw_name.strip() if raw_name else None)
                console.print(f"[bold {A7_OK}][OK] Added subscription: {sub.name} ({sub.id})[/bold {A7_OK}]")
                pause_prompt("Press [Enter] to continue...")
        elif pick == "toggle" and subs:
            s_opts = [{"key": assign_menu_hotkey(i), "title": f"{'[ON]' if s.enabled else '[OFF]'} {s.name}", "desc": s.url, "value": s.id} for i, s in enumerate(subs, 1)]
            s_opts.append({"key": "0", "title": "[BACK] Cancel", "desc": "Cancel", "value": "cancel"})
            chosen = interactive_select("TOGGLE SUBSCRIPTION", s_opts, default_index=0, border_style=A7_SIGNAL)
            if chosen not in ("cancel", "0", None):
                new_state = mgr.toggle_enabled(str(chosen))
                console.print(f"[bold {A7_OK}][OK] Subscription enabled = {new_state}[/bold {A7_OK}]")
                pause_prompt("Press [Enter] to continue...")
        elif pick == "remove" and subs:
            s_opts = [{"key": assign_menu_hotkey(i), "title": s.name, "desc": s.url, "value": s.id} for i, s in enumerate(subs, 1)]
            s_opts.append({"key": "0", "title": "[BACK] Cancel", "desc": "Cancel", "value": "cancel"})
            chosen = interactive_select("REMOVE SUBSCRIPTION", s_opts, default_index=0, border_style=A7_DANGER)
            if chosen not in ("cancel", "0", None) and interactive_confirm(f"Remove subscription '{chosen}'?", default=False):
                mgr.remove(str(chosen))
                console.print(f"[bold {A7_OK}][OK] Removed subscription.[/bold {A7_OK}]")
                pause_prompt("Press [Enter] to continue...")
