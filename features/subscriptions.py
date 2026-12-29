"""Subscriptions & one-click Sync All workflow (parallel flat discovery + per-feed overrides)."""
import os
from concurrent.futures import ThreadPoolExecutor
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
from core.presets import PresetManager
from core.subscriptions import Subscription, SubscriptionManager
from core.ytdl_format import apply_resilient_ytdl_defaults
from features.downloader import download_urls
from features.presets import choose_preset_interactive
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
        "socket_timeout": 12,
        "extractor_retries": 1,
    }
    if sub.platform == "youtube":
        opts["remote_components"] = ["ejs:github"]
        opts["js_runtimes"] = {"node": {}}
    apply_resilient_ytdl_defaults(opts)

    def _run(run_opts: dict[str, Any]) -> dict[str, Any] | None:
        with yt_dlp.YoutubeDL(opts if run_opts is opts else run_opts) as ydl:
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


def _resolve_subscription_options(
    sub: Subscription,
    workers: int | None,
    filename_template: str | None,
) -> dict[str, Any]:
    """Resolve effective download options merging preset defaults with per-subscription overrides."""
    preset = PresetManager().find(sub.preset) if sub.preset else None
    mode = (preset.mode if preset else (config_mgr.get_default_mode() or "video")) if sub.mode == "default" else sub.mode
    v_qual = (
        (preset.video_quality if preset else (config_mgr.get_default_video_quality() or "best"))
        if sub.quality == "default"
        else sub.quality
    )
    a_fmt = (
        (preset.audio_format if preset else (config_mgr.get_default_audio_format() or "mp3"))
        if sub.audio_format == "default"
        else sub.audio_format
    )
    a_qual = (
        (preset.audio_quality if preset else (config_mgr.get_default_audio_quality() or "192"))
        if sub.audio_quality == "default"
        else sub.audio_quality
    )
    eff_tpl = filename_template or sub.filename_template or (preset.filename_template if preset else None)
    eff_workers = workers if workers is not None else (preset.workers if preset else None)
    smart_filters = {"date_after": sub.date_after} if sub.date_after else None

    return {
        "mode": mode,
        "video_quality": v_qual,
        "audio_format": a_fmt,
        "audio_quality": a_qual,
        "filename_template": eff_tpl,
        "workers": eff_workers,
        "sponsorblock": preset.sponsorblock if preset else None,
        "embed_metadata": preset.embed_metadata if preset else None,
        "subtitles": preset.subtitles if preset else False,
        "split_chapters": preset.split_chapters if preset else False,
        "normalize": preset.normalize if preset else False,
        "organize_mode": preset.organize_mode if preset else None,
        "smart_filters": smart_filters,
    }


def sync_subscription(
    sub: Subscription,
    output_dir: str | None = None,
    workers: int | None = None,
    dry_run: bool = False,
    filename_template: str | None = None,
    manager: SubscriptionManager | None = None,
    prefetched_discovered: list[tuple[str, str | None]] | None = None,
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
    discovered = prefetched_discovered if prefetched_discovered is not None else _extract_flat_feed_urls(sub)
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
            manager.record_sync_result(sub.id, 0, failed_count=0, last_error=None)
        return {
            "name": sub.name,
            "platform": sub.platform,
            "checked": len(discovered),
            "new": 0,
            "skipped": skipped_count,
            "failed": 0,
            "last_sync": sub.last_synced_at or "Now",
        }

    opts = _resolve_subscription_options(sub, workers=workers, filename_template=filename_template)
    res = download_urls(
        pending_urls,
        output_dir=target_dir,
        mode=opts["mode"],
        video_quality=opts["video_quality"],
        audio_format=opts["audio_format"],
        audio_quality=opts["audio_quality"],
        is_bulk=True,
        use_archive=True,
        dry_run=dry_run,
        cookie_policy=sub.cookie_policy,
        workers=opts["workers"],
        filename_template=opts["filename_template"],
        sponsorblock=opts["sponsorblock"],
        embed_metadata=opts["embed_metadata"],
        subtitles=opts["subtitles"],
        split_chapters=opts["split_chapters"],
        normalize=opts["normalize"],
        organize_mode=opts["organize_mode"],
        smart_filters=opts["smart_filters"],
    )
    dl_ok, dl_skip, dl_fail = res if res else (0, 0, len(pending_urls))
    err_note = f"{dl_fail} item(s) failed" if dl_fail > 0 else None
    if manager and not dry_run:
        manager.record_sync_result(sub.id, dl_ok, failed_count=dl_fail, last_error=err_note)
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
    """Sync all enabled subscriptions using parallel flat feed discovery."""
    mgr = manager or SubscriptionManager()
    subs = mgr.list_all(only_enabled=True)
    if not subs:
        console.print(f"[bold {A7_BRASS}][INFO] No enabled subscriptions configured yet. Add one with --sync-add or Menu [D].[/bold {A7_BRASS}]")
        return []

    discovered_map: dict[str, list[tuple[str, str | None]]] = {}
    if len(subs) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(subs))) as pool:
            futures = {sub.id: pool.submit(_extract_flat_feed_urls, sub) for sub in subs}
            for sub in subs:
                try:
                    discovered_map[sub.id] = futures[sub.id].result()
                except Exception:
                    discovered_map[sub.id] = []

    rows = [
        sync_subscription(
            sub,
            output_dir=output_dir,
            workers=workers,
            dry_run=dry_run,
            filename_template=filename_template,
            manager=mgr,
            prefetched_discovered=discovered_map.get(sub.id),
        )
        for sub in subs
    ]
    _print_sync_summary_table(rows)
    return rows


def _edit_subscription_menu(mgr: SubscriptionManager, sub: Subscription) -> None:
    """Interactive per-subscription overrides editor."""
    while True:
        clear_terminal()
        opts = [
            {"key": "1", "title": f"Subfolder: [{sub.output_subdir or '(auto)'}]", "desc": "Custom destination subfolder inside output directory", "value": "output_subdir"},
            {"key": "2", "title": f"Mode: [{sub.mode}]", "desc": "default, video, or audio", "value": "mode"},
            {"key": "3", "title": f"Video Quality: [{sub.quality}]", "desc": "default, best, 2160, 1080, 720, 480, 360", "value": "quality"},
            {"key": "4", "title": f"Audio Format / Bitrate: [{sub.audio_format} / {sub.audio_quality}]", "desc": "Override audio format and bitrate", "value": "audio"},
            {"key": "5", "title": f"Filename Template: [{sub.filename_template or '(global)'}]", "desc": "Custom naming pattern for this feed", "value": "filename_template"},
            {"key": "6", "title": f"Preset: [{sub.preset or '(none)'}]", "desc": "Attach a download preset as base configuration", "value": "preset"},
            {"key": "7", "title": f"Max Items Per Sync: [{sub.max_items_per_sync}]", "desc": "How many recent items to check (1-500)", "value": "max_items"},
            {"key": "8", "title": f"Date Cutoff: [{sub.date_after or '(none)'}]", "desc": "Filter items uploaded after YYYYMMDD or now-7days", "value": "date_after"},
            {"key": "9", "title": f"Cookie Policy: [{sub.cookie_policy}]", "desc": "Toggle public_first vs auth_required", "value": "cookie_policy"},
            {"key": "0", "title": "[BACK] Done Editing", "desc": "Return to subscriptions menu", "value": "back"},
        ]
        pick = interactive_select(f"EDIT SUBSCRIPTION: {sub.name}", opts, default_index=0, border_style=A7_SIGNAL)
        if pick in ("back", "cancel", "0", None):
            break
        if pick == "output_subdir":
            val = ask_input("[bold cyan]Subfolder name (empty for auto)[/bold cyan]", default=sub.output_subdir or "")
            mgr.update(sub.id, output_subdir=val.strip() if val and val.strip() else None)
        elif pick == "mode":
            m_pick = interactive_select(
                "SUBSCRIPTION MODE",
                [
                    {"key": "1", "title": "Default (inherit global/preset)", "desc": "", "value": "default"},
                    {"key": "2", "title": "Video", "desc": "", "value": "video"},
                    {"key": "3", "title": "Audio", "desc": "", "value": "audio"},
                ],
                default_index=0,
                border_style=A7_SIGNAL,
            )
            if m_pick in ("default", "video", "audio"):
                mgr.update(sub.id, mode=m_pick)
        elif pick == "quality":
            q_val = ask_input("[bold cyan]Quality (default/best/2160/1080/720/480/360)[/bold cyan]", default=sub.quality)
            if q_val and q_val.strip():
                mgr.update(sub.id, quality=q_val.strip())
        elif pick == "audio":
            af = ask_input("[bold cyan]Audio format (default/mp3/m4a/flac/opus/wav)[/bold cyan]", default=sub.audio_format)
            aq = ask_input("[bold cyan]Audio quality (default/320/256/192/128/64/best)[/bold cyan]", default=sub.audio_quality)
            mgr.update(
                sub.id,
                audio_format=af.strip().lower() if af and af.strip() else "default",
                audio_quality=aq.strip() if aq and aq.strip() else "default",
            )
        elif pick == "filename_template":
            tpl = ask_input("[bold cyan]Filename template (empty to inherit global/preset)[/bold cyan]", default=sub.filename_template or "")
            mgr.update(sub.id, filename_template=tpl.strip() if tpl and tpl.strip() else None)
        elif pick == "preset":
            picked_p = choose_preset_interactive(title=f"PRESET FOR {sub.name}")
            mgr.update(sub.id, preset=picked_p.id if picked_p else None)
        elif pick == "max_items":
            mi = ask_input("[bold cyan]Max items per sync (1-500)[/bold cyan]", default=str(sub.max_items_per_sync))
            if mi and mi.strip().isdigit():
                mgr.update(sub.id, max_items_per_sync=int(mi.strip()))
        elif pick == "date_after":
            da = ask_input("[bold cyan]Date cutoff YYYYMMDD or now-7days (empty to clear)[/bold cyan]", default=sub.date_after or "")
            mgr.update(sub.id, date_after=da.strip() if da and da.strip() else None)
        elif pick == "cookie_policy":
            new_pol = "auth_required" if sub.cookie_policy == "public_first" else "public_first"
            mgr.update(sub.id, cookie_policy=new_pol)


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
        tbl.add_column("ID", width=16, style=f"dim {A7_MUTED}")
        tbl.add_column("Name", style=f"bold {A7_TEXT}")
        tbl.add_column("Platform", width=10, style=f"{A7_BRASS}")
        tbl.add_column("Mode/Qual", width=13)
        tbl.add_column("Preset", width=12, style=f"dim {A7_MUTED}")
        tbl.add_column("Total", width=6, justify="right", style=f"bold {A7_OK}")
        tbl.add_column("Status", width=6)
        tbl.add_column("Last Sync", width=17, style=f"dim {A7_MUTED}")
        if not subs:
            tbl.add_row("-", "No subscriptions saved yet", "-", "-", "-", "-", "-", "-")
        else:
            for s in subs:
                st = "[ON]" if s.enabled else "[OFF]"
                mq = f"{s.mode}/{s.quality}"
                tbl.add_row(s.id, s.name, s.platform.title(), mq, s.preset or "-", str(s.total_synced), st, s.last_synced_at or "Never")
        console.print(tbl)

        opts = [
            {"key": "1", "title": "Sync All Enabled Subscriptions", "desc": "Parallel discovery across active feeds, downloads only new items", "value": "sync_all"},
            {"key": "2", "title": "Sync One Subscription", "desc": "Pick a single saved channel or playlist to sync", "value": "sync_one"},
            {"key": "3", "title": "Add Channel / Playlist / Account", "desc": "Save a YouTube, TikTok, Instagram, or other feed URL", "value": "add"},
            {"key": "4", "title": "Edit Subscription Settings", "desc": "Override folder, quality, template, preset, date cutoff, or cap", "value": "edit"},
            {"key": "5", "title": "Toggle Enable / Disable", "desc": "Pause or resume a subscription from Sync All", "value": "toggle"},
            {"key": "6", "title": "Remove Subscription", "desc": "Delete a saved subscription (downloaded files stay intact)", "value": "remove"},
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
        elif pick == "edit" and subs:
            s_opts = [{"key": assign_menu_hotkey(i), "title": s.name, "desc": f"{s.platform.title()} | {s.mode}/{s.quality}", "value": s.id} for i, s in enumerate(subs, 1)]
            s_opts.append({"key": "0", "title": "[BACK] Cancel", "desc": "Cancel", "value": "cancel"})
            chosen = interactive_select("SELECT SUBSCRIPTION TO EDIT", s_opts, default_index=0, border_style=A7_SIGNAL)
            target = mgr.find(str(chosen)) if chosen not in ("cancel", "0", None) else None
            if target:
                _edit_subscription_menu(mgr, target)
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
