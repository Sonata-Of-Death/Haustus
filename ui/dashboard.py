"""Live download progress dashboard."""
import os
import re
import select
import subprocess
import sys
import threading
import time
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from core.constants import (
    A7_BRASS,
    A7_DANGER,
    A7_HAIRLINE,
    A7_MUTED,
    A7_OK,
    A7_SIGNAL,
    A7_TEXT,
)
from ui.components import interactive_confirm
from ui.theme import (
    BOX_STYLES,
    console,
    make_progress_bar,
    normalize_hotkey_char,
    set_last_session_logs,
)

MAX_LOG_HISTORY = 500


def _classify_log_tag(clean: str) -> str:
    """Determine log severity tag while prioritizing explicit bracket markers."""
    if "[OK]" in clean or "[+]" in clean:
        return "[OK]"
    if "[!]" in clean or "[WARN]" in clean:
        return "[WARN]"
    if "[-]" in clean or "[ERROR]" in clean or "[FAIL]" in clean:
        return "[FAIL]"
    if "[SKIPPED]" in clean or "[>>]" in clean:
        return "[SKIP]"
    low = clean.lower()
    if "error" in low or "failed" in low:
        return "[FAIL]"
    if "warning" in low:
        return "[WARN]"
    return "[INFO]"


class SkipItemRequested(Exception):
    """Raised when the user presses [S] in the live dashboard to skip the active item."""
    pass

class YtdlQuietLogger:
    """Quiet logger for yt-dlp."""
    def __init__(self, dashboard=None):
        self.dashboard = dashboard

    def debug(self, msg: str):
        pass

    def info(self, msg: str):
        if not msg:
            return
        clean = msg.strip()
        if clean.startswith("[download]") or "ETA" in clean:
            return
        if self.dashboard and clean:
            self.dashboard.add_log("[INFO]", clean)

    def warning(self, msg: str):
        if not msg:
            return
        clean = msg.strip()
        if clean.startswith("[download]") or "--paths is ignored" in clean:
            return
        if self.dashboard and clean:
            self.dashboard.add_log("[WARN]", clean)

    def error(self, msg: str):
        if not msg:
            return
        clean = msg.strip()
        if "JSONDecodeError" in clean or "Failed to parse JSON" in clean:
            return
        if self.dashboard and clean:
            self.dashboard.add_log("[FAIL]", clean)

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
    if os.name == "nt" and sys.stdin.isatty():
        import msvcrt
        if msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch == "\x1b":  # ESC key
                console.print("[bold yellow][!] [ESC] Detected: Process pause / abort requested.[/bold yellow]")
                while msvcrt.kbhit():
                    msvcrt.getwch()
                if interactive_confirm("Are you sure you want to abort the current download process?", default=False):
                    console.print("[bold red][CANCELLED] Download aborted by user.[/bold red]")
                    return True
                else:
                    console.print("[bold green][RESUMING] Download continuing...[/bold green]\n")
    elif os.name == "posix" and sys.stdin.isatty():
        ch = _read_posix_char_nonblocking()
        if ch == "\x1b":
            console.print("[bold yellow][!] [ESC] Detected: Process pause / abort requested.[/bold yellow]")
            if interactive_confirm("Are you sure you want to abort the current download process?", default=False):
                console.print("[bold red][CANCELLED] Download aborted by user.[/bold red]")
                return True
            else:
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

class RichLiveDownloadDashboard:
    """Live download progress dashboard."""
    def __init__(self, console_inst: Console):
        self.console = console_inst
        self._lock = threading.RLock()
        self._progress = None
        self._queue = []
        self._current_filename = None
        self._current_title = None
        self._platform = ""
        self._mode = "VIDEO"
        self._quality = "best"
        self._total_items = 1
        self._current_item_idx = 1
        self._done_count = 0
        self._skip_count = 0
        self._fail_count = 0
        self._speed_str = "--.- MB/s"
        self._eta_str = "--:--"
        self._batch_eta_str = "--:--"
        self._batch_start_time = 0.0
        self._size_str = "- / -"
        self._percent = 0.0
        self._stage = "download"
        self._logs = []
        self._log_offset = 0
        self._last_lines = 0
        self._last_size = (0, 0)
        self._last_render_time = 0.0
        self._orig_print = None
        self._in_capture = False
        self._output_dir = None
        self._paused = False
        self._skip_current = False
        self._last_calc_speed = 0.0
        self._last_bytes = 0
        self._last_time = 0.0
        self._running = False
        self._bg_stop_event = threading.Event()
        self._bg_thread: threading.Thread | None = None
        self._posix_orig_termios: Any = None
        self._key_lock = threading.Lock()

    def set_output_dir(self, output_dir: str):
        with self._lock:
            self._output_dir = output_dir

    def open_output_folder(self) -> bool:
        target = self._output_dir
        if not target or not os.path.isdir(target):
            self.add_log("[WARN]", "Output folder not available yet")
            self.refresh(force=True)
            return False
        try:
            abs_target = os.path.abspath(target)
            if os.name == "nt" and hasattr(os, "startfile"):
                os.startfile(abs_target)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", abs_target])
            else:
                subprocess.Popen(["xdg-open", abs_target])
            self.add_log("[INFO]", f"Opened folder: {os.path.basename(abs_target) or abs_target}")
            self.refresh(force=True)
            return True
        except Exception as e:
            self.add_log("[WARN]", f"Could not open folder: {e}")
            self.refresh(force=True)
            return False

    def request_skip(self):
        with self._lock:
            self._skip_current = True

    def _log_view_size(self, height: int | None = None) -> int:
        """Compute number of visible log lines suited to current terminal height."""
        h = height if height is not None else self.console.height
        if h >= 30:
            return 5
        if h >= 26:
            return 4
        return 3

    def scroll_logs(self, delta: int) -> None:
        """Scroll log viewport up (positive delta) or down (negative delta)."""
        with self._lock:
            view_sz = self._log_view_size()
            max_offset = max(0, len(self._logs) - view_sz)
            self._log_offset = max(0, min(max_offset, self._log_offset + delta))

    def scroll_logs_to_end(self) -> None:
        """Jump log viewport back to live auto-follow at the latest entry."""
        with self._lock:
            self._log_offset = 0

    def _get_visible_logs(self, view_size: int) -> tuple[list[tuple[str, str]], int, int]:
        """Return visible log slice and 1-based start/end indices."""
        total = len(self._logs)
        if total == 0:
            return [], 0, 0
        max_offset = max(0, total - view_size)
        self._log_offset = max(0, min(max_offset, self._log_offset))
        end_idx = total - self._log_offset
        start_idx = max(0, end_idx - view_size)
        return self._logs[start_idx:end_idx], start_idx + 1, end_idx

    def _handle_scroll_scancode(self, ch2: str) -> bool:
        """Handle Windows extended navigation scancodes for live log scrolling."""
        if ch2 == "H":  # Up
            self.scroll_logs(1)
        elif ch2 == "P":  # Down
            self.scroll_logs(-1)
        elif ch2 == "I":  # PageUp
            self.scroll_logs(self._log_view_size())
        elif ch2 == "Q":  # PageDown
            self.scroll_logs(-self._log_view_size())
        elif ch2 == "G":  # Home
            self.scroll_logs(len(self._logs))
        elif ch2 == "O":  # End
            self.scroll_logs_to_end()
        else:
            return False
        self.refresh(force=True)
        return True

    def _handle_scroll_char(self, low: str) -> bool:
        """Handle single-key log scroll shortcuts."""
        if low in ("k", "["):
            self.scroll_logs(1)
        elif low in ("j", "]"):
            self.scroll_logs(-1)
        else:
            return False
        self.refresh(force=True)
        return True

    def _trigger_skip(self, raise_exc: bool = True) -> None:
        """Mark active item skipped and optionally raise SkipItemRequested on main thread."""
        self._paused = False
        if raise_exc:
            self._skip_current = False
            self.add_log("[SKIP]", "Skipping current item ([S] pressed)...")
            self.refresh(force=True)
            raise SkipItemRequested("Skipped by user hotkey [S]")
        self._skip_current = True
        self.add_log("[SKIP]", "Skipping current item ([S] pressed)...")
        self.refresh(force=True)

    def _toggle_pause(self) -> None:
        """Toggle paused state and log transition."""
        self._paused = not self._paused
        if self._paused:
            self.add_log("[WARN]", "PAUSED - Press [P] to resume or [S] to skip")
        else:
            self.add_log("[INFO]", "Resumed download")
        self.refresh(force=True)

    def _dispatch_key_token(self, token: str, raise_on_skip: bool = True) -> str | None:
        """Dispatch a normalized single key or escape sequence."""
        posix_scancodes = {
            "\x1b[A": "H",
            "\x1b[B": "P",
            "\x1b[5~": "I",
            "\x1b[6~": "Q",
            "\x1b[H": "G",
            "\x1b[F": "O",
        }
        if token in posix_scancodes:
            self._handle_scroll_scancode(posix_scancodes[token])
            return None
        if token == "\x03":
            self._paused = False
            if raise_on_skip:
                raise KeyboardInterrupt()
            return None
        low = normalize_hotkey_char(token).lower()
        if self._handle_scroll_char(low):
            return None
        if low == "s":
            self._trigger_skip(raise_exc=raise_on_skip)
            return None
        if low == "o":
            self.open_output_folder()
            return None
        if low == "p":
            self._toggle_pause()
            return "p"
        return low

    def _poll_windows_keys(self, raise_on_skip: bool = True) -> None:
        """Drain pending Windows msvcrt key events."""
        import msvcrt
        while msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):
                if msvcrt.kbhit():
                    self._handle_scroll_scancode(msvcrt.getwch())
                continue
            self._dispatch_key_token(ch, raise_on_skip=raise_on_skip)

    def _poll_posix_keys(self, raise_on_skip: bool = True) -> None:
        """Drain pending POSIX stdin key events without blocking."""
        while True:
            tok = _read_posix_char_nonblocking()
            if tok is None:
                break
            self._dispatch_key_token(tok, raise_on_skip=raise_on_skip)

    def _poll_bg_keys(self) -> None:
        """Thread-safe non-blocking key poll used by both main hook and background heartbeat."""
        if not sys.stdin.isatty():
            return
        with self._key_lock:
            if os.name == "nt":
                self._poll_windows_keys(raise_on_skip=False)
            elif os.name == "posix":
                self._poll_posix_keys(raise_on_skip=False)

    def _background_loop(self) -> None:
        """Background heartbeat keeping hotkeys and timer/ETA live during merges/stalls."""
        last_heartbeat = time.time()
        while not self._bg_stop_event.is_set() and self._running:
            try:
                self._poll_bg_keys()
                now = time.time()
                if now - last_heartbeat >= 0.5:
                    self.refresh()
                    last_heartbeat = now
            except Exception:
                pass
            self._bg_stop_event.wait(0.12)

    def _wait_while_paused(self) -> None:
        """Hold main download thread while paused while keeping UI keys responsive."""
        while self._paused and self._running:
            time.sleep(0.1)
            if self._skip_current:
                self._trigger_skip(raise_exc=True)
            if not sys.stdin.isatty():
                continue
            with self._key_lock:
                if os.name == "nt":
                    self._poll_windows_keys(raise_on_skip=True)
                elif os.name == "posix":
                    self._poll_posix_keys(raise_on_skip=True)

    def poll_live_keys(self):
        """Non-blocking hotkey handler for [P] Pause, [S] Skip, [O] Open, [Up/Down] Scroll."""
        if self._skip_current:
            self._trigger_skip(raise_exc=True)

        if sys.stdin.isatty():
            with self._key_lock:
                if os.name == "nt":
                    self._poll_windows_keys(raise_on_skip=True)
                elif os.name == "posix":
                    self._poll_posix_keys(raise_on_skip=True)

        if self._paused:
            self._wait_while_paused()

    def init_queue(self, urls_or_titles: list):
        with self._lock:
            self._queue = [{"title": str(u), "status": "WAIT", "url": str(u)} for u in urls_or_titles]
            self._total_items = max(1, len(urls_or_titles))
            self._current_item_idx = 1
            self._done_count = 0
            self._skip_count = 0
            self._fail_count = 0
            self._paused = False
            self._skip_current = False
            self._batch_start_time = time.time()
            self._batch_eta_str = "--:--"

    def set_batch(self, current: int, total: int, done: int = 0, skip: int = 0, fail: int = 0):
        with self._lock:
            self._current_item_idx = current
            self._total_items = max(1, total)
            self._done_count = done
            self._skip_count = skip
            self._fail_count = fail

    def start_item(self, index: int, title: str = "", platform: str = "", mode: str = "VIDEO", quality: str = "best"):
        with self._lock:
            self._skip_current = False
            self._current_item_idx = index
            self._current_title = title or self._current_title
            self._platform = platform or self._platform
            self._mode = mode.upper() if mode else "VIDEO"
            self._quality = quality or "best"
            self._item_start_time = time.time()
            self._stage = "download"
            self._percent = 0.0
            self._speed_str = "--.- MB/s"
            self._eta_str = "--:--"
            self._size_str = "- / -"
            if 0 <= index - 1 < len(self._queue):
                self._queue[index - 1]["status"] = "RUN"
                if title:
                    self._queue[index - 1]["title"] = title

    def set_stage(self, stage: str):
        with self._lock:
            self._stage = stage.lower()

    def finish_item(self, index: int, status: str = "DONE", log_msg: str = "", done: int | None = None, skip: int | None = None, fail: int | None = None):
        with self._lock:
            if 0 <= index - 1 < len(self._queue):
                self._queue[index - 1]["status"] = status
            if done is not None:
                self._done_count = done
            elif status == "DONE":
                self._done_count += 1

            if skip is not None:
                self._skip_count = skip
            elif status == "SKIP":
                self._skip_count += 1

            if fail is not None:
                self._fail_count = fail
            elif status == "FAIL":
                self._fail_count += 1

            if log_msg:
                tag = f"[{status}]"
                self.add_log(tag, log_msg)
            self._update_batch_eta(pct=100.0)
        self.refresh(force=True)

    def _update_batch_eta(self, pct: float = 0.0):
        cur = self._current_item_idx
        tot = max(1, self._total_items)
        completed_fraction = (cur - 1 + (pct / 100.0)) / tot if tot > 0 else 0.0
        now = time.time()
        b_start = getattr(self, "_batch_start_time", 0.0)
        if b_start > 0 and completed_fraction > 0.005 and (now - b_start) > 1.0:
            elapsed_b = now - b_start
            est_total = elapsed_b / completed_fraction
            rem_b = max(0, est_total - elapsed_b)
            b_mins, b_secs = divmod(int(rem_b), 60)
            b_hrs, b_mins = divmod(b_mins, 60)
            if b_hrs > 0:
                self._batch_eta_str = f"{b_hrs:02d}:{b_mins:02d}:{b_secs:02d}"
            else:
                self._batch_eta_str = f"{b_mins:02d}:{b_secs:02d}"
        else:
            self._batch_eta_str = "--:--"

    def add_log(self, tag: str, message: str):
        with self._lock:
            self._logs.append((tag, message))
            if len(self._logs) > MAX_LOG_HISTORY:
                self._logs.pop(0)
            if self._log_offset > 0:
                view_sz = self._log_view_size()
                max_offset = max(0, len(self._logs) - view_sz)
                self._log_offset = min(max_offset, self._log_offset + 1)

    def start(self):
        with self._lock:
            self._running = True
            self._log_offset = 0
            if not self._batch_start_time:
                self._batch_start_time = time.time()
            if sys.stdout.isatty() and self._orig_print is None:
                self._orig_print = self.console.print
                def _intercept_print(*args, **kwargs):
                    if self._in_capture or not self._running:
                        if self._orig_print is not None:
                            return self._orig_print(*args, **kwargs)
                        return
                    if not args:
                        return
                    parts = []
                    for a in args:
                        if isinstance(a, str):
                            parts.append(a)
                        elif hasattr(a, "plain"):
                            parts.append(str(a.plain))
                        else:
                            parts.append(str(a))
                    clean = re.sub(r"\[/?[a-zA-Z0-9_ #]+\]", "", " ".join(parts)).strip()
                    if clean and not clean.startswith("===") and not clean.startswith("---"):
                        tag = _classify_log_tag(clean)
                        clean_msg = re.sub(r"^(\[[^\]]+\]\s*)+", "", clean).strip()
                        self.add_log(tag, clean_msg or clean)
                        self.refresh()
                    return
                self.console.print = _intercept_print
            if sys.stdout.isatty() and sys.stdin.isatty() and self._bg_thread is None:
                if os.name == "posix":
                    try:
                        import termios
                        import tty
                        fd = sys.stdin.fileno()
                        self._posix_orig_termios = termios.tcgetattr(fd)
                        tty.setcbreak(fd)
                    except Exception:
                        self._posix_orig_termios = None
                self._bg_stop_event.clear()
                self._bg_thread = threading.Thread(
                    target=self._background_loop,
                    name="haustus-dashboard-bg",
                    daemon=True,
                )
                self._bg_thread.start()

    def stop(self):
        with self._lock:
            self._running = False
            self._bg_stop_event.set()
            self._paused = False
            self._skip_current = False
            bg_thread = self._bg_thread
            self._bg_thread = None
            posix_orig = self._posix_orig_termios
            self._posix_orig_termios = None
            set_last_session_logs(self._logs)
            if self._orig_print is not None:
                self.console.print = self._orig_print
                self._orig_print = None
            if self._last_lines > 0 and sys.stdout.isatty():
                up = max(0, min(self._last_lines - 1, max(0, self.console.height - 1)))
                erase_seq = f"\033[{up}F\r\033[0J" if up > 0 else "\r\033[0J"
                sys.stdout.write(erase_seq)
                sys.stdout.flush()
                self._last_lines = 0
                self._last_size = (0, 0)
            self._progress = None

        if bg_thread is not None and bg_thread.is_alive():
            bg_thread.join(timeout=0.5)
        if posix_orig is not None and os.name == "posix":
            try:
                import termios
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, posix_orig)
            except Exception:
                pass

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()

    def hook(self, d: dict):
        self.poll_live_keys()
        status = d.get("status")

        if status == "downloading":
            raw_fn = d.get("filename") or "media_stream"
            fn_base = os.path.basename(raw_fn)

            downloaded = d.get("downloaded_bytes", 0) or 0
            total = d.get("total_bytes")
            is_estimate = False
            if not total:
                total = d.get("total_bytes_estimate")
                if total:
                    is_estimate = True
                elif d.get("info_dict"):
                    total = d["info_dict"].get("filesize") or d["info_dict"].get("filesize_approx")
                    if total:
                        is_estimate = True

            now = time.time()

            speed_val = d.get("speed")
            speed_str = None
            if speed_val and speed_val > 0:
                self._last_calc_speed = speed_val
                if speed_val >= 1024 * 1024:
                    speed_str = f"{speed_val / (1024 * 1024):.1f} MB/s"
                elif speed_val >= 1024:
                    speed_str = f"{speed_val / 1024:.1f} KB/s"
                else:
                    speed_str = f"{speed_val:.0f} B/s"
            elif d.get("_speed_str"):
                raw_s = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", str(d.get("_speed_str"))).strip()
                raw_s = raw_s.replace("KiB/s", " KB/s").replace("MiB/s", " MB/s").replace("GiB/s", " GB/s")
                raw_s = re.sub(r"\s+", " ", raw_s).strip()
                if raw_s:
                    speed_str = raw_s

            if not speed_str:
                if self._last_time > 0 and now > self._last_time:
                    dt = now - self._last_time
                    db = downloaded - self._last_bytes
                    if dt >= 0.3 and db >= 0:
                        self._last_calc_speed = db / dt
                        self._last_bytes = downloaded
                        self._last_time = now
                else:
                    self._last_bytes = downloaded
                    self._last_time = now

                calc_spd = getattr(self, "_last_calc_speed", 0.0)
                if calc_spd > 0:
                    if calc_spd >= 1024 * 1024:
                        speed_str = f"{calc_spd / (1024 * 1024):.1f} MB/s"
                    elif calc_spd >= 1024:
                        speed_str = f"{calc_spd / 1024:.1f} KB/s"
                    else:
                        speed_str = f"{calc_spd:.0f} B/s"
                else:
                    item_start = getattr(self, "_item_start_time", 0.0)
                    if item_start > 0 and (now - item_start) > 0.2 and downloaded > 0:
                        overall_spd = downloaded / (now - item_start)
                        self._last_calc_speed = overall_spd
                        if overall_spd >= 1024 * 1024:
                            speed_str = f"{overall_spd / (1024 * 1024):.1f} MB/s"
                        elif overall_spd >= 1024:
                            speed_str = f"{overall_spd / 1024:.1f} KB/s"
                        else:
                            speed_str = f"{overall_spd:.0f} B/s"
                    else:
                        speed_str = "--.- MB/s"

            eta_val = d.get("eta")
            eta_str = None
            if eta_val is not None and eta_val >= 0:
                mins, secs = divmod(int(eta_val), 60)
                hrs, mins = divmod(mins, 60)
                if hrs > 0:
                    eta_str = f"{hrs:02d}:{mins:02d}:{secs:02d}"
                else:
                    eta_str = f"{mins:02d}:{secs:02d}"
            elif d.get("_eta_str"):
                raw_eta = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", str(d.get("_eta_str"))).strip()
                if raw_eta and raw_eta != "--:--":
                    eta_str = raw_eta

            if not eta_str:
                calc_spd = getattr(self, "_last_calc_speed", 0.0)
                if calc_spd > 0 and total and total > downloaded:
                    calc_eta = int((total - downloaded) / calc_spd)
                    mins, secs = divmod(max(0, calc_eta), 60)
                    hrs, mins = divmod(mins, 60)
                    if hrs > 0:
                        eta_str = f"{hrs:02d}:{mins:02d}:{secs:02d}"
                    else:
                        eta_str = f"{mins:02d}:{secs:02d}"
                else:
                    eta_str = "--:--"

            def _fmt_sz(b):
                if b >= 1024 * 1024 * 1024:
                    return f"{b / (1024 * 1024 * 1024):.1f} GB"
                if b >= 1024 * 1024:
                    return f"{b / (1024 * 1024):.1f} MB"
                if b >= 1024:
                    return f"{b / 1024:.1f} KB"
                return f"{b:.0f} B"

            pct = 0.0
            raw_pct = d.get("_percent_str")
            if raw_pct:
                clean_pct = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", str(raw_pct)).strip()
                m = re.search(r"([\d.]+)%", clean_pct)
                if m:
                    try:
                        pct = float(m.group(1))
                    except ValueError:
                        pct = 0.0

            if total and total > 0:
                calc_pct = (downloaded / total) * 100.0
                if pct <= 0.0 or calc_pct > pct:
                    pct = calc_pct
                pfx = "~" if is_estimate else ""
                sz_str = f"{_fmt_sz(downloaded)} / {pfx}{_fmt_sz(total)}"
            elif pct > 0.0 and downloaded > 0:
                est_total = downloaded / (pct / 100.0)
                sz_str = f"{_fmt_sz(downloaded)} / ~{_fmt_sz(est_total)}"
            else:
                if downloaded > 0:
                    sz_str = f"{_fmt_sz(downloaded)} / Unknown"
                else:
                    sz_str = "- / -"

            pct = max(0.0, min(100.0, pct))

            info_dict = d.get("info_dict") or {}
            vid_title = info_dict.get("title")

            with self._lock:
                self._current_filename = fn_base
                if vid_title:
                    self._current_title = vid_title
                    if 0 <= self._current_item_idx - 1 < len(self._queue):
                        self._queue[self._current_item_idx - 1]["title"] = vid_title
                self._speed_str = speed_str
                self._eta_str = eta_str
                self._size_str = sz_str
                self._percent = pct
                self._stage = "download"

                self._update_batch_eta(pct=pct)

        elif status == "finished":
            with self._lock:
                self._percent = 100.0
                self._stage = "merge"
                self._speed_str = "Finished"
                self._eta_str = "00:00"

        self.refresh()

    def postprocessor_hook(self, d: dict):
        self.poll_live_keys()
        status = d.get("status")
        postprocessor = str(d.get("postprocessor", ""))
        with self._lock:
            if status == "started":
                if any(k in postprocessor for k in ("Merger", "Fixup", "ExtractAudio", "VideoRemuxer", "Remuxer")):
                    self._stage = "merge"
                    self._percent = 100.0
                    self._speed_str = "Merging..."
                    self._eta_str = "00:00"
                    self.add_log("[INFO]", "Merging media streams (ffmpeg)...")
                elif any(k in postprocessor for k in ("Metadata", "Thumb", "EmbedSubtitle", "AtomicParsley")):
                    self._stage = "tag"
                    self._percent = 100.0
                    self._speed_str = "Tagging..."
                    self._eta_str = "00:00"
                    self.add_log("[INFO]", "Embedding metadata & artwork...")
            elif status == "finished":
                info = d.get("info_dict") or {}
                final_f = info.get("_filename") or info.get("filepath")
                if final_f:
                    self._current_filename = os.path.basename(final_f)
        self.refresh()

    def refresh(self, force: bool = False):
        if not sys.stdout.isatty():
            return

        now = time.time()
        if not force and (now - self._last_render_time < 0.08):
            return

        with self._lock:
            cur_size = (self.console.width, self.console.height)
            screen = self._build_screen()
            self._in_capture = True
            try:
                with self.console.capture() as cap:
                    self.console.print(screen)
            finally:
                self._in_capture = False
            rendered_text = cap.get().rstrip("\n")
            lines = (rendered_text.count("\n") + 1) if rendered_text else 0

            if self._last_lines > 0 and cur_size != self._last_size:
                out_buf = "\033[2J\033[H" + rendered_text
            elif self._last_lines > 0:
                up = max(0, min(self._last_lines - 1, max(0, cur_size[1] - 1)))
                out_buf = (f"\033[{up}F\r\033[0J" if up > 0 else "\r\033[0J") + rendered_text
            else:
                out_buf = rendered_text

            sys.stdout.write(out_buf)
            sys.stdout.flush()
            self._last_lines = lines
            self._last_size = cur_size
            self._last_render_time = now

    def _build_screen(self):
        w = self.console.width
        h = self.console.height
        is_narrow = (w < 76)
        is_short = (h < 25)
        b_box = BOX_STYLES["normal"]

        head_table = Table.grid(expand=True)
        head_table.add_column(justify="left", ratio=1)
        head_table.add_column(justify="right", width=26)

        run_state = ("Paused [P]", f"bold {A7_SIGNAL}") if self._paused else ("Running", f"bold {A7_TEXT}")
        crumb = Text.assemble(
            ("HAUSTUS", f"bold {A7_SIGNAL}"),
            ("  >  ", f"dim {A7_MUTED}"),
            ("Download", f"dim {A7_MUTED}"),
            ("  >  ", f"dim {A7_MUTED}"),
            run_state
        )
        chips = Text.assemble(
            ("DONE ", f"dim {A7_MUTED}"),
            (f"{self._done_count}  ", f"bold {A7_OK}"),
            ("SKIP ", f"dim {A7_MUTED}"),
            (f"{self._skip_count}  ", f"dim {A7_MUTED}"),
            ("FAIL ", f"dim {A7_MUTED}"),
            (f"{self._fail_count}", f"bold {A7_DANGER}" if self._fail_count > 0 else f"dim {A7_MUTED}")
        )
        head_table.add_row(crumb, chips)
        p_head = Panel(head_table, box=b_box, border_style=A7_SIGNAL, padding=(0, 1))

        cur = self._current_item_idx
        tot = max(1, self._total_items)
        batch_pct = ((cur - 1 + (self._percent / 100.0)) / tot) * 100.0 if tot > 0 else 0.0
        batch_pct = max(0.0, min(100.0, batch_pct))

        b_width = max(16, w - 24)
        batch_table = Table.grid(expand=True)
        batch_table.add_column(ratio=1)
        batch_table.add_row(make_progress_bar(batch_pct, width=b_width))

        batch_title = f"BATCH   {cur} of {tot}   {batch_pct:.0f}%"
        if tot > 1 and getattr(self, "_batch_eta_str", "--:--") != "--:--":
            batch_title += f"   [Total ETA: {self._batch_eta_str}]"

        p_batch = Panel(
            batch_table,
            title=batch_title,
            title_align="left",
            box=b_box,
            border_style=A7_SIGNAL,
            padding=(0, 1)
        )

        c_table = Table.grid(expand=True, padding=(0, 0))
        c_table.add_column(ratio=1)

        disp_title = self._current_title or self._current_filename or f"Item {cur:02d}"
        max_title_len = 34 if not is_narrow else (w - 10)
        if len(disp_title) > max_title_len:
            disp_title = disp_title[:max_title_len - 3] + "..."
        c_table.add_row(Text(disp_title, style=f"bold {A7_TEXT}"))

        mode_tag = f"[{self._mode}]" if self._mode else "[VIDEO]"
        q_lbl = self._quality or "best"
        plat_lbl = self._platform or ""
        info_t = Text.assemble((f"{mode_tag} ", f"bold {A7_BRASS}"), (f"{q_lbl}  ", f"{A7_SIGNAL}"), (plat_lbl, f"dim {A7_MUTED}"))
        c_table.add_row(info_t)
        if not is_short:
            c_table.add_row("")

        item_bar_w = 20 if not is_narrow else max(16, w - 20)
        c_table.add_row(make_progress_bar(self._percent, width=item_bar_w))

        if tot > 1 and getattr(self, "_batch_eta_str", "--:--") != "--:--":
            metrics_t = Text.assemble(
                ("Speed  ", f"dim {A7_MUTED}"),
                (f"{self._speed_str:<11}", f"bold {A7_TEXT}"),
                ("  ETA ", f"dim {A7_MUTED}"),
                (f"{self._eta_str:<7}", f"bold {A7_TEXT}"),
                ("  Total ETA ", f"dim {A7_MUTED}"),
                (self._batch_eta_str, f"bold {A7_SIGNAL}")
            )
        else:
            metrics_t = Text.assemble(
                ("Speed  ", f"dim {A7_MUTED}"),
                (f"{self._speed_str:<12}", f"bold {A7_TEXT}"),
                ("  ETA   ", f"dim {A7_MUTED}"),
                (self._eta_str, f"bold {A7_TEXT}")
            )
        c_table.add_row(metrics_t)

        size_t = Text.assemble(("Size   ", f"dim {A7_MUTED}"), (self._size_str, f"{A7_TEXT}"))
        c_table.add_row(size_t)

        stg = (self._stage or "download").lower()
        x_dl = "x" if stg in ("download", "merge", "tag", "done") else " "
        x_mg = "x" if stg in ("merge", "tag", "done") else " "
        x_tg = "x" if stg in ("tag", "done") else " "

        merge_sep = " Merge  " if (is_short and w >= 86) else " Merge\n       "
        stage_t = Text.assemble(
            ("Stage  ", f"dim {A7_MUTED}"),
            (f"[{x_dl}]", f"bold {A7_OK}" if x_dl == "x" else f"dim {A7_MUTED}"),
            (" Download ", f"{A7_TEXT}" if x_dl == "x" else f"dim {A7_MUTED}"),
            (f"[{x_mg}]", f"bold {A7_OK}" if x_mg == "x" else f"dim {A7_MUTED}"),
            (merge_sep, f"{A7_TEXT}" if x_mg == "x" else f"dim {A7_MUTED}"),
            (f"[{x_tg}]", f"bold {A7_OK}" if x_tg == "x" else f"dim {A7_MUTED}"),
            (" Tag", f"{A7_TEXT}" if x_tg == "x" else f"dim {A7_MUTED}")
        )
        c_table.add_row(stage_t)

        p_current = Panel(
            c_table,
            title="CURRENT",
            title_align="left",
            box=b_box,
            border_style=A7_SIGNAL,
            padding=(0, 1)
        )

        if not is_narrow:
            q_table = Table.grid(expand=True, padding=(0, 0))
            q_table.add_column(ratio=1)

            visible_count = 8 if not is_short else max(4, min(8, h - 18))
            q_len = len(self._queue)
            cur_q_idx = max(0, min(q_len - 1, cur - 1)) if q_len > 0 else 0
            start_q = max(0, min(cur_q_idx - 3, q_len - visible_count))
            end_q = min(q_len, start_q + visible_count)

            visible_queue = self._queue[start_q:end_q] if self._queue else []
            if not visible_queue:
                q_table.add_row(Text(f"[RUN ] Item {cur:02d}", style=f"bold {A7_SIGNAL}"))
                for _ in range(visible_count - 1):
                    q_table.add_row("")
            else:
                for it in visible_queue:
                    st = it.get("status", "WAIT")
                    t_str = it.get("title") or it.get("url") or "Item"
                    if len(t_str) > 26:
                        t_str = t_str[:23] + "..."
                    row_t = Text()
                    if st == "DONE":
                        row_t.append("[DONE] ", style=f"bold {A7_OK}")
                        row_t.append(t_str, style=f"dim {A7_TEXT}")
                    elif st == "SKIP":
                        row_t.append("[SKIP] ", style=f"dim {A7_MUTED}")
                        row_t.append(t_str, style=f"dim {A7_MUTED}")
                    elif st == "FAIL":
                        row_t.append("[FAIL] ", style=f"bold {A7_DANGER}")
                        row_t.append(t_str, style=f"dim {A7_DANGER}")
                    elif st == "RUN":
                        row_t.append("[RUN ] ", style=f"bold {A7_SIGNAL}")
                        row_t.append(t_str, style=f"bold {A7_TEXT}")
                    else:
                        row_t.append("[WAIT] ", style=f"dim {A7_MUTED}")
                        row_t.append(t_str, style=f"dim {A7_MUTED}")
                    q_table.add_row(row_t)
                while len(visible_queue) < visible_count:
                    q_table.add_row("")
                    visible_queue.append({})

            p_queue = Panel(
                q_table,
                title="QUEUE",
                title_align="left",
                box=b_box,
                border_style=A7_SIGNAL,
                padding=(0, 1)
            )

            mid_grid = Table.grid(expand=True)
            mid_grid.add_column(ratio=1)
            mid_grid.add_column(ratio=1)
            mid_grid.add_row(p_queue, p_current)
        else:
            mid_grid = p_current

        log_view_sz = self._log_view_size(h)
        log_table = Table.grid(expand=True, padding=(0, 0))
        log_table.add_column(ratio=1)
        total_logs = len(self._logs)
        if total_logs == 0:
            disp_logs = [("[INFO]", "Ready to process stream")]
            log_title = "LOG"
        else:
            disp_logs, s_idx, e_idx = self._get_visible_logs(log_view_sz)
            if total_logs > log_view_sz:
                mode_lbl = "LIVE" if self._log_offset == 0 else "SCROLLED · End: Latest"
                log_title = f"LOG  [{s_idx}-{e_idx}/{total_logs} · {mode_lbl}]"
            else:
                log_title = f"LOG  [{total_logs}]"

        while len(disp_logs) < log_view_sz:
            disp_logs.insert(0, ("", ""))
        for tag, msg in disp_logs:
            if not tag and not msg:
                log_table.add_row("")
                continue
            lt = Text()
            tag_style = f"bold {A7_OK}" if "OK" in tag or "DONE" in tag else (f"bold {A7_DANGER}" if "FAIL" in tag else (f"bold {A7_SIGNAL}" if "WARN" in tag else f"bold {A7_BRASS}"))
            lt.append(f"{tag:<7} ", style=tag_style)
            max_log_len = max(16, w - 16)
            if len(msg) > max_log_len:
                msg = msg[:max_log_len - 3] + "..."
            lt.append(msg, style=f"dim {A7_TEXT}")
            log_table.add_row(lt)

        p_log = Panel(
            log_table,
            title=log_title,
            title_align="left",
            box=b_box,
            border_style=A7_SIGNAL,
            padding=(0, 1)
        )

        foot_txt = (
            "[P] Pause  [S] Skip  [O] Open  [Up/Down] Scroll Log  [Ctrl+C] Stop after current item"
            if w >= 90
            else "[P] Pause [S] Skip [O] Open [Up/Down] Log [Ctrl+C] Stop after current item"
        )
        p_foot = Panel(
            Text(foot_txt, style=f"dim {A7_MUTED}"),
            box=b_box,
            border_style=A7_HAIRLINE,
            padding=(0, 1)
        )

        screen = Table.grid(expand=True)
        screen.add_column(ratio=1)
        screen.add_row(p_head)
        screen.add_row(p_batch)
        screen.add_row(mid_grid)
        screen.add_row(p_log)
        screen.add_row(p_foot)
        return screen
