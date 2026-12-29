"""Metadata, speed limiter, concurrent worker, and archive history preference menus."""
import time

from core.config import ConfigManager
from core.constants import A7_OK, A7_SIGNAL
from ui.components import ask_input, interactive_select
from ui.theme import clear_terminal, console


def manage_metadata_menu(cfg: ConfigManager) -> None:
    """Submenu for Auto Metadata & Cover Art embedding configuration."""
    status_msg = ""
    while True:
        clear_terminal()
        cur = cfg.get_default_embed_metadata()
        cur_desc = "Always Yes" if cur is True else ("Always No" if cur is False else "Prompt Each Time")

        meta_opts = [
            {"key": "1", "title": "Prompt Every Time [Default]", "desc": "Ask before starting each download batch", "value": "prompt"},
            {"key": "2", "title": "Always Yes", "desc": "Automatically embed cover art & tags into all audio/video without prompting", "value": "always_yes"},
            {"key": "3", "title": "Always No", "desc": "Never embed cover art or metadata (fastest raw files)", "value": "always_no"},
            {"key": "0", "title": "[BACK] Return to Settings Menu", "desc": "Save and return", "value": "back"},
        ]
        meta_idx = 1 if cur is True else (2 if cur is False else 0)
        bc = f"Settings  >  Metadata{f'  ({status_msg})' if status_msg else ''}"
        pick = interactive_select(
            f"AUTO METADATA CONFIGURATION [Current: {cur_desc}]",
            meta_opts,
            default_index=meta_idx,
            border_style=A7_SIGNAL,
            breadcrumb=bc,
        )
        if pick in ("back", "cancel", "0"):
            break
        if pick == "prompt":
            cfg.set_default_embed_metadata(None)
            status_msg = "[OK] Set to: Prompt each time"
        elif pick == "always_yes":
            cfg.set_default_embed_metadata(True)
            status_msg = "[OK] Set to: Always embed"
        elif pick == "always_no":
            cfg.set_default_embed_metadata(False)
            status_msg = "[OK] Set to: Never embed"


def _select_default_workers(cfg: ConfigManager) -> None:
    """Interactive selector for default concurrent download worker count (1-8)."""
    cur = cfg.get_default_workers()
    opts: list[dict] = [
        {"key": "1", "title": "1 Worker [Default - Safest]", "desc": "Sequential downloads, minimal rate-limit risk", "value": 1},
        {"key": "2", "title": "2 Workers", "desc": "Light concurrency (good for most platforms)", "value": 2},
        {"key": "3", "title": "3 Workers [Balanced]", "desc": "Recommended parallel throughput with multi-slot dashboard", "value": 3},
        {"key": "4", "title": "4 Workers [Fast]", "desc": "High parallel throughput (uses per-domain rate limiter)", "value": 4},
        {"key": "5", "title": "Custom (1-8)", "desc": "Enter exact worker count between 1 and 8", "value": "custom"},
        {"key": "0", "title": "[BACK] Cancel", "desc": f"Keep current ({cur})", "value": "cancel"},
    ]
    pick = interactive_select(
        f"CONCURRENT WORKERS [Current: {cur}]",
        opts,
        default_index=max(0, min(3, cur - 1)),
        border_style=A7_SIGNAL,
        breadcrumb="Settings  >  Speed  >  Workers",
    )
    if pick in ("cancel", "0", None):
        return
    if pick == "custom":
        raw = ask_input("[bold cyan]Enter worker count (1-8)[/bold cyan]", default=str(cur))
        if not raw or not raw.strip().isdigit():
            return
        cfg.set_default_workers(int(raw.strip()))
    else:
        cfg.set_default_workers(int(pick))
    console.print(f"[bold {A7_OK}][OK] Default workers set to: {cfg.get_default_workers()}[/bold {A7_OK}]")
    time.sleep(0.5)


def manage_speed_limiter_menu(cfg: ConfigManager) -> None:
    """Submenu for Bandwidth & Download Speed Limiter and Worker Concurrency."""
    status_msg = ""
    while True:
        clear_terminal()
        cur_spd = cfg.get_default_speed_limit() or "Unlimited"
        cur_w = cfg.get_default_workers()
        spd_opts = [
            {"key": "1", "title": "Unlimited [Default]", "desc": "Maximum bandwidth speed (no throttle)", "value": "unlimited"},
            {"key": "2", "title": "2 MB/s", "desc": "Throttle download speed to 2 Megabytes / second", "value": "2M"},
            {"key": "3", "title": "5 MB/s", "desc": "Throttle download speed to 5 Megabytes / second", "value": "5M"},
            {"key": "4", "title": "10 MB/s", "desc": "Throttle download speed to 10 Megabytes / second", "value": "10M"},
            {"key": "5", "title": "Custom Limit", "desc": "Specify custom rate limit (e.g. 500K, 3M, 15M)", "value": "custom"},
            {"key": "6", "title": f"Concurrent Workers: [{cur_w}]", "desc": "Parallel video downloads (1-8; default 1)", "value": "workers"},
            {"key": "0", "title": "[BACK] Return to Settings Menu", "desc": "Save and return", "value": "back"},
        ]
        cur_spd_raw = cfg.get_default_speed_limit()
        spd_idx = {"2M": 1, "5M": 2, "10M": 3}.get(str(cur_spd_raw or "").upper(), 0 if not cur_spd_raw else 4)
        bc = f"Settings  >  Speed & Workers{f'  ({status_msg})' if status_msg else ''}"
        pick = interactive_select(
            f"SPEED LIMITER & WORKERS [Limit: {cur_spd} | Workers: {cur_w}]",
            spd_opts,
            default_index=spd_idx,
            border_style=A7_SIGNAL,
            breadcrumb=bc,
        )
        if pick in ("back", "cancel", "0"):
            break
        if pick == "unlimited":
            cfg.set_default_speed_limit(None)
            status_msg = "[OK] Speed limit: Unlimited"
        elif pick in ("2M", "5M", "10M"):
            cfg.set_default_speed_limit(pick)
            status_msg = f"[OK] Speed limit: {pick}/s"
        elif pick == "workers":
            _select_default_workers(cfg)
            status_msg = f"[OK] Workers: {cfg.get_default_workers()}"
        elif pick == "custom":
            val = ask_input("[bold green]Enter custom speed limit (e.g. 500K, 2M, 8M)[/bold green]")
            if val and val.strip():
                clean_val = val.strip().upper()
                cfg.set_default_speed_limit(clean_val)
                status_msg = f"[OK] Speed limit: {clean_val}"


def manage_archive_menu(cfg: ConfigManager) -> None:
    """Submenu for Download History & Duplicate Detection preferences."""
    status_msg = ""
    while True:
        clear_terminal()
        cur_bulk = cfg.get_archive_bulk_mode()
        cur_single = cfg.get_archive_single_mode()
        cur_miss = cfg.get_archive_missing_policy()

        bulk_desc = {"always": "Always Active [Default]", "disabled": "Disabled", "prompt": "Prompt Each Time"}.get(cur_bulk, cur_bulk)
        single_desc = {"disabled": "Disabled [Default]", "always": "Always Active", "prompt": "Prompt Each Time"}.get(cur_single, cur_single)
        miss_desc = {"prompt": "Prompt Each Time [Default]", "skip": "Keep Deleted (Skip)", "redownload": "Always Re-download"}.get(cur_miss, cur_miss)

        arch_opts = [
            {"key": "1", "title": f"Bulk & Collections History [{bulk_desc}]", "desc": "Playlists, channels, profiles, saved media, reposts (.download_history.txt)", "value": "bulk"},
            {"key": "2", "title": f"Single & Direct Downloads History [{single_desc}]", "desc": "Single video download, direct URL paste, links files", "value": "single"},
            {"key": "3", "title": f"Missing / Deleted File Policy [{miss_desc}]", "desc": "Behavior when an item is in history but its file was deleted from disk", "value": "missing"},
            {"key": "0", "title": "[BACK] Return to Settings Menu", "desc": "Save and return", "value": "back"},
        ]
        bc = f"Settings  >  History{f'  ({status_msg})' if status_msg else ''}"
        pick = interactive_select(
            "DOWNLOAD HISTORY & ARCHIVE SETTINGS",
            arch_opts,
            default_index=0,
            border_style=A7_SIGNAL,
            breadcrumb=bc,
        )
        if pick in ("back", "cancel", "0"):
            break
        if pick == "bulk":
            bulk_idx = {"always": 0, "disabled": 1, "prompt": 2}.get(cur_bulk, 0)
            sub_pick = interactive_select(
                "BULK DOWNLOADS HISTORY MODE",
                [
                    {"key": "1", "title": "Always Active [Default]", "desc": "Automatically record and skip previously downloaded collection items", "value": "always"},
                    {"key": "2", "title": "Disabled", "desc": "Do not check or record download history for bulk collections", "value": "disabled"},
                    {"key": "3", "title": "Prompt Each Time", "desc": "Ask before starting each collection/channel/playlist task", "value": "prompt"},
                    {"key": "0", "title": "[BACK] Cancel", "desc": "Keep current setting", "value": "cancel"},
                ],
                default_index=bulk_idx,
                border_style=A7_SIGNAL,
                breadcrumb="Settings  >  History  >  Bulk",
            )
            if sub_pick not in ("cancel", "back", "0"):
                cfg.set_archive_bulk_mode(sub_pick)
                status_msg = f"[OK] Bulk history: {sub_pick}"
        elif pick == "single":
            single_idx = {"disabled": 0, "always": 1, "prompt": 2}.get(cur_single, 0)
            sub_pick = interactive_select(
                "SINGLE DOWNLOADS HISTORY MODE",
                [
                    {"key": "1", "title": "Disabled [Default]", "desc": "Do not skip single video or direct URL downloads based on history", "value": "disabled"},
                    {"key": "2", "title": "Always Active", "desc": "Check and skip single downloads if already recorded in history", "value": "always"},
                    {"key": "3", "title": "Prompt Each Time", "desc": "Ask before downloading single videos or direct links", "value": "prompt"},
                    {"key": "0", "title": "[BACK] Cancel", "desc": "Keep current setting", "value": "cancel"},
                ],
                default_index=single_idx,
                border_style=A7_SIGNAL,
                breadcrumb="Settings  >  History  >  Single",
            )
            if sub_pick not in ("cancel", "back", "0"):
                cfg.set_archive_single_mode(sub_pick)
                status_msg = f"[OK] Single history: {sub_pick}"
        elif pick == "missing":
            miss_idx = {"prompt": 0, "skip": 1, "redownload": 2}.get(cur_miss, 0)
            sub_pick = interactive_select(
                "MISSING / DELETED FILE POLICY",
                [
                    {"key": "1", "title": "Prompt Each Time [Default]", "desc": "Ask whether to re-download or keep deleted when missing file detected", "value": "prompt"},
                    {"key": "2", "title": "Keep Deleted (Always Skip)", "desc": "Assume deleted files were removed intentionally and never re-download", "value": "skip"},
                    {"key": "3", "title": "Always Re-download", "desc": "Automatically re-download missing files without asking", "value": "redownload"},
                    {"key": "0", "title": "[BACK] Cancel", "desc": "Keep current setting", "value": "cancel"},
                ],
                default_index=miss_idx,
                border_style=A7_SIGNAL,
                breadcrumb="Settings  >  History  >  Missing Policy",
            )
            if sub_pick not in ("cancel", "back", "0"):
                cfg.set_archive_missing_policy(sub_pick)
                status_msg = f"[OK] Missing policy: {sub_pick}"
