"""Interactive terminal Clipboard Watcher queue and auto-downloader."""
import os
import select
import sys
import time
from typing import Any

from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from core.archive import HISTORY_FILE, get_archive_set
from core.clipboard import ClipboardQueue, extract_matching_urls, read_clipboard_text
from core.constants import A7_BRASS, A7_DANGER, A7_MUTED, A7_OK, A7_SIGNAL, A7_TEXT
from core.instances import config_mgr
from features.downloader import download_urls
from features.settings import manage_clipboard_watcher_menu
from ui.components import interactive_confirm, interactive_select, pause_prompt
from ui.theme import BOX_STYLES, clear_terminal, console, normalize_hotkey_char, render_screen

POLL_INTERVAL_SECONDS = 0.6


def _poll_key_nonblocking() -> str | None:
    """Read a single keypress without blocking on Windows or POSIX."""
    if not sys.stdin.isatty():
        return None
    if os.name == "nt":
        import msvcrt

        if not msvcrt.kbhit():
            return None
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            ext = msvcrt.getwch()
            return {"H": "up", "P": "down", "S": "del"}.get(ext, "special")
        if ch == "\x1b":
            return "esc"
        if ch == " ":
            return "space"
        if ch in ("\r", "\n"):
            return "enter"
        if ch == "\x03":
            raise KeyboardInterrupt
        return normalize_hotkey_char(ch)

    ready, _, _ = select.select([sys.stdin], [], [], 0)
    if not ready:
        return None
    ch = sys.stdin.read(1)
    if ch == "\x1b":
        nxt_ready, _, _ = select.select([sys.stdin], [], [], 0.01)
        if nxt_ready:
            nxt = sys.stdin.read(1)
            if nxt == "[":
                code_ready, _, _ = select.select([sys.stdin], [], [], 0.01)
                if code_ready:
                    code = sys.stdin.read(1)
                    if code == "A":
                        return "up"
                    if code == "B":
                        return "down"
                    if code == "3":
                        tilde_ready, _, _ = select.select([sys.stdin], [], [], 0.01)
                        if tilde_ready:
                            sys.stdin.read(1)
                        return "del"
        return "esc"
    if ch == " ":
        return "space"
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\x03":
        raise KeyboardInterrupt
    return normalize_hotkey_char(ch)


def _format_watcher_summary() -> Table:
    """Build a summary grid of the current clipboard watcher preferences."""
    mode = config_mgr.get_clipboard_watcher_mode()
    scope = config_mgr.get_clipboard_watcher_scope()
    bell = config_mgr.get_clipboard_watcher_bell()
    def_mode = config_mgr.get_default_mode() or "video"
    v_qual = config_mgr.get_default_video_quality() or "best"
    a_fmt = config_mgr.get_default_audio_format() or "mp3"
    a_qual = config_mgr.get_default_audio_quality() or "192"
    preset = f"Audio ({a_fmt.upper()} @ {a_qual}k)" if def_mode == "audio" else f"Video ({v_qual})"

    grid = Table.grid(expand=True, padding=(0, 2))
    grid.add_column(style=f"dim {A7_MUTED}", width=18)
    grid.add_column(style=f"bold {A7_TEXT}")
    grid.add_row("Mode", "Auto-Download" if mode == "auto" else "Queue Only")
    grid.add_row("Scope", "All URLs" if scope == "all_urls" else "11 Core Platforms")
    grid.add_row("Quality Preset", preset)
    grid.add_row("Terminal Bell", "On" if bell else "Off")
    grid.add_row("Output Folder", config_mgr.get_default_output_dir())
    return grid


def _build_watcher_screen(
    queue: ClipboardQueue,
    cursor_idx: int,
    paused: bool,
    status_line: str,
) -> Any:
    """Render the live Rich Clipboard Watcher TUI screen."""
    mode = config_mgr.get_clipboard_watcher_mode()
    scope = config_mgr.get_clipboard_watcher_scope()
    bell = config_mgr.get_clipboard_watcher_bell()

    status_bar = Text()
    status_bar.append("WATCHER: ", style=f"dim {A7_MUTED}")
    if paused:
        status_bar.append("[PAUSED]", style=f"bold {A7_DANGER}")
    else:
        status_bar.append("[LISTENING]", style=f"bold {A7_OK}")
    status_bar.append(f"  |  Mode: {'AUTO' if mode == 'auto' else 'QUEUE'}", style=f"bold {A7_BRASS}")
    status_bar.append(f"  |  Scope: {'All URLs' if scope == 'all_urls' else '11 Platforms'}", style=f"{A7_TEXT}")
    status_bar.append(f"  |  Bell: {'ON' if bell else 'OFF'}", style=f"dim {A7_MUTED}")
    if queue.active_filter:
        status_bar.append(f"  |  Filter: {queue.active_filter.upper()}", style=f"bold {A7_SIGNAL}")

    q_table = Table(expand=True, box=BOX_STYLES["normal"], border_style=A7_SIGNAL, header_style=f"bold {A7_BRASS}")
    q_table.add_column("", width=2)
    q_table.add_column("Sel", width=5)
    q_table.add_column("Platform", width=12)
    q_table.add_column("URL", ratio=1, overflow="ellipsis")
    q_table.add_column("Status", width=10)

    if not queue.items:
        q_table.add_row("", "[ ]", "-", "Copy a media URL to capture it into the queue...", "WAITING")
    else:
        start = max(0, cursor_idx - 7)
        end = min(len(queue.items), start + 14)
        for idx in range(start, end):
            it = queue.items[idx]
            is_cur = idx == cursor_idx
            ptr = ">" if is_cur else " "
            sel_mark = "[x]" if it["selected"] else "[ ]"
            st_style = f"bold {A7_OK}" if it["status"] == "DONE" else f"bold {A7_SIGNAL}"
            row_style = f"bold {A7_TEXT}" if is_cur else f"{A7_TEXT}"
            q_table.add_row(
                Text(ptr, style=f"bold {A7_SIGNAL}"),
                Text(sel_mark, style=f"bold {A7_OK}" if it["selected"] else f"dim {A7_MUTED}"),
                Text(it["platform"].upper(), style=f"{A7_BRASS}"),
                Text(it["url"], style=row_style),
                Text(it["status"], style=st_style),
            )

    selected_count = len(queue.get_selected_urls())
    info_panel = Panel(
        Text.assemble(
            status_bar,
            ("\n", ""),
            (f"Queued: {len(queue.items)}  |  Selected: {selected_count}  |  {status_line}", f"dim {A7_TEXT}"),
        ),
        title="CLIPBOARD WATCHER",
        title_align="left",
        box=BOX_STYLES["normal"],
        border_style=A7_SIGNAL,
    )

    body = Table.grid(expand=True)
    body.add_column(ratio=1)
    body.add_row(info_panel)
    body.add_row(q_table)

    footer = "[Up/Down] Move [Space] Toggle [A] All [F] Filter [X/Del] Remove [P] Pause [D] Download [Q/Esc] Exit"
    return render_screen("Tools  >  Clipboard Watcher", body, footer)


def _download_selected_from_queue(queue: ClipboardQueue, urls_to_dl: list[str]) -> str:
    """Execute download_urls for selected queue URLs and mark them DONE."""
    if not urls_to_dl:
        return "No selected URLs to download."
    out_dir = config_mgr.get_default_output_dir()
    mode = config_mgr.get_default_mode() or "video"
    v_qual = config_mgr.get_default_video_quality() or "best"
    a_fmt = config_mgr.get_default_audio_format() or "mp3"
    a_qual = config_mgr.get_default_audio_quality() or "192"
    embed_meta = config_mgr.get_default_embed_metadata()
    if embed_meta is None:
        embed_meta = True

    download_urls(
        urls_to_dl,
        output_dir=out_dir,
        mode=mode,
        video_quality=v_qual,
        audio_format=a_fmt,
        audio_quality=a_qual,
        embed_metadata=embed_meta,
        is_bulk=(len(urls_to_dl) > 1),
    )
    queue.mark_done(urls_to_dl)
    return f"Processed {len(urls_to_dl)} URL(s)."


def _cycle_platform_filter(queue: ClipboardQueue) -> str:
    """Cycle platform filter through captured queue platforms and None."""
    present = sorted({it["platform"].lower() for it in queue.items if it["status"] != "DONE"})
    if not present:
        queue.filter_by_platform(None)
        return "Filter cleared (no active items)."
    choices: list[str | None] = [None] + present
    if queue.active_filter in choices:
        next_idx = (choices.index(queue.active_filter) + 1) % len(choices)
    else:
        next_idx = 1 if len(choices) > 1 else 0
    chosen = choices[next_idx]
    queue.filter_by_platform(chosen)
    return f"Filter: {chosen.upper()}" if chosen else "Filter: ALL"


def _run_prelaunch_check() -> bool:
    """Ensure watcher is enabled and allow user to review/edit watcher settings."""
    if not sys.stdin.isatty():
        console.print("[bold yellow][!] Clipboard Watcher requires an interactive terminal.[/bold yellow]")
        return False

    if not config_mgr.get_clipboard_watcher_enabled():
        console.print("[bold yellow][!] Clipboard Watcher is currently disabled in Settings.[/bold yellow]")
        if interactive_confirm("Enable Clipboard Watcher now?", default=True):
            config_mgr.set_clipboard_watcher_enabled(True)
        else:
            if interactive_confirm("Open Clipboard Watcher Settings instead?", default=False):
                manage_clipboard_watcher_menu(config_mgr)
            return bool(config_mgr.get_clipboard_watcher_enabled())

    while True:
        clear_terminal()
        console.print(
            Panel(
                _format_watcher_summary(),
                title="CLIPBOARD WATCHER CONFIGURATION",
                title_align="left",
                box=BOX_STYLES["normal"],
                border_style=A7_SIGNAL,
            )
        )
        pick = interactive_select(
            "CLIPBOARD WATCHER READY",
            [
                {"key": "1", "title": "Start Clipboard Watcher", "desc": "Monitor copied URLs while this terminal stays open", "value": "start"},
                {"key": "2", "title": "Configure Watcher Settings", "desc": "Change Mode (Queue/Auto), Scope, or Bell", "value": "settings"},
                {"key": "0", "title": "[BACK] Return to Main Menu", "desc": "Cancel", "value": "back"},
            ],
            default_index=0,
            breadcrumb="Tools  >  Clipboard Watcher",
        )
        if pick == "start":
            return True
        if pick == "settings":
            manage_clipboard_watcher_menu(config_mgr)
            continue
        return False


def _handle_watcher_key(
    key: str,
    queue: ClipboardQueue,
    cursor_idx: int,
    paused: bool,
    live: Live,
) -> tuple[int, bool, str, bool]:
    """Process one keypress in the watcher loop. Returns (cursor_idx, paused, status, should_exit)."""
    if key in ("q", "Q", "esc"):
        return cursor_idx, paused, "Stopped.", True
    if key in ("up", "w", "W", "k", "K"):
        if queue.items:
            cursor_idx = (cursor_idx - 1) % len(queue.items)
        return cursor_idx, paused, "Cursor moved.", False
    if key in ("down", "s", "S", "j", "J"):
        if queue.items:
            cursor_idx = (cursor_idx + 1) % len(queue.items)
        return cursor_idx, paused, "Cursor moved.", False
    if key == "space":
        if queue.items:
            state = queue.toggle_select(cursor_idx)
            return cursor_idx, paused, ("Selected item." if state else "Deselected item."), False
        return cursor_idx, paused, "Queue is empty.", False
    if key in ("x", "X", "del"):
        if queue.items and queue.remove_at(cursor_idx):
            cursor_idx = max(0, min(cursor_idx, len(queue.items) - 1))
            return cursor_idx, paused, "Removed highlighted URL.", False
        return cursor_idx, paused, "Nothing to remove.", False
    if key in ("a", "A"):
        all_selected = bool(queue.items) and all(it["selected"] for it in queue.items if it["status"] != "DONE")
        queue.select_all(not all_selected)
        return cursor_idx, paused, ("Deselected all." if all_selected else "Selected all."), False
    if key in ("p", "P"):
        paused = not paused
        return cursor_idx, paused, ("Watcher paused." if paused else "Watcher resumed."), False
    if key in ("f", "F"):
        msg = _cycle_platform_filter(queue)
        return cursor_idx, paused, msg, False
    if key in ("d", "D"):
        selected = queue.get_selected_urls()
        if not selected:
            return cursor_idx, paused, "No selected URLs to download.", False
        live.stop()
        try:
            msg = _download_selected_from_queue(queue, selected)
            pause_prompt("Press [Enter] to return to Clipboard Watcher...")
        finally:
            live.start(refresh=True)
        return cursor_idx, paused, msg, False
    return cursor_idx, paused, "Listening...", False


def run_clipboard_watcher() -> None:
    """Launch the interactive Rich terminal Clipboard Watcher."""
    if not _run_prelaunch_check():
        return

    out_dir = config_mgr.get_default_output_dir()
    archive_set = get_archive_set(os.path.join(out_dir, HISTORY_FILE))
    queue = ClipboardQueue(archive_set=archive_set)

    last_clip_text = read_clipboard_text()
    cursor_idx = 0
    paused = False
    status_line = "Listening for copied URLs..."
    last_poll_t = 0.0

    posix_old = None
    if os.name != "nt" and sys.stdin.isatty():
        import termios
        import tty

        fd = sys.stdin.fileno()
        posix_old = termios.tcgetattr(fd)  # type: ignore[attr-defined]
        tty.setcbreak(fd)  # type: ignore[attr-defined]

    try:
        with Live(
            _build_watcher_screen(queue, cursor_idx, paused, status_line),
            console=console,
            refresh_per_second=6,
            screen=False,
        ) as live:
            while True:
                now = time.monotonic()
                if not paused and (now - last_poll_t) >= POLL_INTERVAL_SECONDS:
                    last_poll_t = now
                    cur_text = read_clipboard_text()
                    if cur_text and cur_text != last_clip_text:
                        last_clip_text = cur_text
                        scope = config_mgr.get_clipboard_watcher_scope()
                        matches = extract_matching_urls(cur_text, scope=scope)
                        added_urls: list[str] = []
                        for url, plat in matches:
                            if queue.add_url(url, plat):
                                added_urls.append(url)
                        if added_urls:
                            if config_mgr.get_clipboard_watcher_bell():
                                sys.stdout.write("\a")
                                sys.stdout.flush()
                            status_line = f"Captured {len(added_urls)} new URL(s)."
                            if config_mgr.get_clipboard_watcher_mode() == "auto":
                                live.stop()
                                try:
                                    status_line = _download_selected_from_queue(queue, added_urls)
                                finally:
                                    live.start(refresh=True)

                key = _poll_key_nonblocking()
                if key:
                    cursor_idx, paused, status_line, should_exit = _handle_watcher_key(
                        key, queue, cursor_idx, paused, live
                    )
                    if should_exit:
                        break

                live.update(_build_watcher_screen(queue, cursor_idx, paused, status_line))
                time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        if posix_old is not None:
            import termios

            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, posix_old)  # type: ignore[attr-defined]
