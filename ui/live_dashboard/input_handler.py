"""Non-blocking cross-platform keyboard input handling for the live download dashboard."""
import os
import select
import sys
import time
from typing import Any

from ui.components import interactive_confirm
from ui.theme import console, normalize_hotkey_char

_POSIX_SCANCODES: dict[str, str] = {
    "\x1b[A": "H",
    "\x1b[B": "P",
    "\x1b[5~": "I",
    "\x1b[6~": "Q",
    "\x1b[H": "G",
    "\x1b[F": "O",
    "\x1bOA": "H",
    "\x1bOB": "P",
}


def _read_posix_char_nonblocking() -> str | None:
    """Read a single key or normalized arrow/page scancode on POSIX without blocking."""
    try:
        ready, _, _ = select.select([sys.stdin], [], [], 0)
        if not ready:
            return None
        ch = sys.stdin.read(1)
        if not ch:
            return None
        if ch == "\x1b":
            seq_ready, _, _ = select.select([sys.stdin], [], [], 0.01)
            if seq_ready:
                nxt = sys.stdin.read(1)
                if nxt == "[":
                    code_ready, _, _ = select.select([sys.stdin], [], [], 0.01)
                    if code_ready:
                        code = sys.stdin.read(1)
                        if code in ("5", "6"):
                            tilde_ready, _, _ = select.select([sys.stdin], [], [], 0.01)
                            if tilde_ready:
                                sys.stdin.read(1)
                            return "\x1b[5~" if code == "5" else "\x1b[6~"
                        return f"\x1b[{code}"
            return "\x1b"
        return ch
    except Exception:
        return None


def check_cancel_requested() -> bool:
    """Check if Esc key was pressed. If so, prompt confirmation before aborting."""
    if sys.platform == "win32" and sys.stdin.isatty():
        import msvcrt
        if msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch == "\x1b":
                console.print("[bold yellow][!] [ESC] Detected: Process pause / abort requested.[/bold yellow]")
                while msvcrt.kbhit():
                    msvcrt.getwch()
                if interactive_confirm("Are you sure you want to abort the current download process?", default=False):
                    console.print("[bold red][CANCELLED] Download aborted by user.[/bold red]")
                    return True
                console.print("[bold green][RESUMING] Download continuing...[/bold green]\n")
    elif sys.platform != "win32" and sys.stdin.isatty():
        ch_p = _read_posix_char_nonblocking()
        if ch_p == "\x1b":
            console.print("[bold yellow][!] [ESC] Detected: Process pause / abort requested.[/bold yellow]")
            if interactive_confirm("Are you sure you want to abort the current download process?", default=False):
                console.print("[bold red][CANCELLED] Download aborted by user.[/bold red]")
                return True
            console.print("[bold green][RESUMING] Download continuing...[/bold green]\n")
    return False


def interruptible_sleep(duration: float) -> bool:
    """Sleep with cancellation check. Returns True if cancelled."""
    if duration <= 0:
        return False
    step = 0.1
    elapsed = 0.0
    while elapsed < duration:
        if check_cancel_requested():
            return True
        time.sleep(min(step, duration - elapsed))
        elapsed += step
    return False


def scroll_delta_for_scancode(dash: Any, ch2: str) -> int | None:
    """Translate extended navigation scancode to a scroll delta (None if unhandled)."""
    page = max(5, dash.console.height - 9) if dash._log_overlay_open else dash._log_view_size()
    if ch2 == "H":  # Up
        return 1
    if ch2 == "P":  # Down
        return -1
    if ch2 == "I":  # PageUp
        return page
    if ch2 == "Q":  # PageDown
        return -page
    if ch2 == "G":  # Home
        return len(dash._logs)
    if ch2 == "O":  # End
        dash.scroll_logs_to_end()
        return 0
    return None


def dispatch_key_token(dash: Any, token: str, raise_on_skip: bool = True) -> str | None:
    """Dispatch a normalized single key or escape sequence."""
    if token in _POSIX_SCANCODES:
        delta = scroll_delta_for_scancode(dash, _POSIX_SCANCODES[token])
        if delta is not None:
            if delta == 0:
                dash.refresh(force=True)
            else:
                dash._pending_scroll_delta += delta
        return None
    if token == "\x1b" and dash._log_overlay_open:
        dash.toggle_log_overlay()
        dash.refresh(force=True)
        return None
    if token == "\x03":
        dash._paused = False
        if raise_on_skip:
            raise KeyboardInterrupt()
        return None
    low = normalize_hotkey_char(token).lower()
    if dash._handle_scroll_char(low):
        return None
    if low == "l":
        dash.toggle_log_overlay()
        dash.refresh(force=True)
        return None
    if low == "s":
        dash._trigger_skip(raise_exc=raise_on_skip)
        return None
    if low == "o":
        dash.open_output_folder()
        return None
    if low == "p":
        dash._toggle_pause()
        return "p"
    return low


def read_win_vt_sequence(msvcrt_mod: Any) -> str:
    """Consume an ANSI VT escape sequence starting with ESC on Windows Terminal."""
    seq = "\x1b"
    if not msvcrt_mod.kbhit():
        return seq
    nxt = msvcrt_mod.getwch()
    seq += nxt
    if nxt in ("[", "O") and msvcrt_mod.kbhit():
        code = msvcrt_mod.getwch()
        seq += code
        if code in ("5", "6") and msvcrt_mod.kbhit():
            seq += msvcrt_mod.getwch()
    return seq


def poll_windows_keys(dash: Any, raise_on_skip: bool = True) -> None:
    """Drain pending Windows msvcrt key events with batched scrolling.

    Always reads the second byte unconditionally after a 0x00/0xe0 prefix
    so Down Arrow (0xe0 + 'P') can never split into standalone [P] Pause.
    """
    import msvcrt
    msvcrt_mod: Any = msvcrt
    dash._pending_scroll_delta = 0
    while msvcrt_mod.kbhit():
        ch = msvcrt_mod.getwch()
        if ch in ("\x00", "\xe0"):
            scancode = msvcrt_mod.getwch()
            delta = scroll_delta_for_scancode(dash, scancode)
            if delta is not None:
                if delta == 0:
                    dash.refresh(force=True)
                else:
                    dash._pending_scroll_delta += delta
            continue
        if ch == "\x1b":
            vt_seq = read_win_vt_sequence(msvcrt_mod)
            dispatch_key_token(dash, vt_seq, raise_on_skip=raise_on_skip)
            continue
        dispatch_key_token(dash, ch, raise_on_skip=raise_on_skip)
    dash._flush_pending_scroll()


def poll_posix_keys(dash: Any, raise_on_skip: bool = True) -> None:
    """Drain pending POSIX stdin key events without blocking."""
    dash._pending_scroll_delta = 0
    while True:
        tok = _read_posix_char_nonblocking()
        if tok is None:
            break
        dispatch_key_token(dash, tok, raise_on_skip=raise_on_skip)
    dash._flush_pending_scroll()


def poll_bg_keys(dash: Any) -> None:
    """Thread-safe non-blocking key poll used by both main hook and background heartbeat."""
    if not sys.stdin.isatty():
        return
    with dash._key_lock:
        if os.name == "nt":
            dash._poll_windows_keys(raise_on_skip=False)
        elif os.name == "posix":
            dash._poll_posix_keys(raise_on_skip=False)


def wait_while_paused(dash: Any) -> None:
    """Hold main download thread while paused while keeping UI keys responsive."""
    while dash._paused and dash._running:
        time.sleep(0.08)
        if dash._skip_current:
            dash._trigger_skip(raise_exc=True)
        if dash._bg_thread is not None and dash._bg_thread.is_alive():
            continue
        if not sys.stdin.isatty():
            continue
        with dash._key_lock:
            if os.name == "nt":
                dash._poll_windows_keys(raise_on_skip=True)
            elif os.name == "posix":
                dash._poll_posix_keys(raise_on_skip=True)
