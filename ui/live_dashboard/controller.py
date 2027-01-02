"""Controller coordinating state, terminal lifecycle, hooks, input, and rendering for live downloads."""
import os
import re
import subprocess
import sys
import threading
import time
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from ui.live_dashboard import hooks as _hooks
from ui.live_dashboard import input_handler as _input
from ui.live_dashboard import renderer as _renderer
from ui.live_dashboard.ffmpeg_progress import install_ffmpeg_progress_hook
from ui.live_dashboard.logging_io import _StderrLogCapture
from ui.live_dashboard.models import (
    MAX_LOG_HISTORY,
    SkipItemRequested,
    WorkerSlot,
    _classify_log_tag,
    _fmt_eta,
)
from ui.theme import clamp_rendered_frame, get_terminal_size_tuple, set_last_session_logs


class RichLiveDownloadDashboard:
    """Live download progress dashboard."""

    def __init__(self, console_inst: Console):
        self.console = console_inst
        self._lock = threading.RLock()
        self._progress: Any = None
        self._queue: list[dict[str, Any]] = []
        self._current_filename: str | None = None
        self._current_title: str | None = None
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
        self._item_start_time = 0.0
        self._size_str = "- / -"
        self._percent = 0.0
        self._merge_percent: float | None = None
        self._merge_label = "Merging"
        self._stage = "download"
        self._logs: list[tuple[str, str]] = []
        self._log_offset = 0
        self._log_overlay_open = False
        self._overlay_offset = 0
        self._last_lines = 0
        self._last_size = (0, 0)
        self._last_render_time = 0.0
        self._orig_print: Any = None
        self._orig_stderr: Any = None
        self._alt_screen = False
        self._in_capture = False
        self._output_dir: str | None = None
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
        self._pending_scroll_delta = 0
        self._worker_count = 1
        self._slots: dict[int, WorkerSlot] = {}

    def set_worker_count(self, count: int) -> None:
        """Configure dashboard for sequential (1) or multi-slot parallel (2-8) rendering."""
        with self._lock:
            n = max(1, min(8, int(count)))
            self._worker_count = n
            self._slots = {i: WorkerSlot(worker_id=i) for i in range(1, n + 1)} if n > 1 else {}

    def start_slot(
        self,
        worker_id: int,
        index: int,
        title: str = "",
        platform: str = "",
        mode: str = "VIDEO",
        quality: str = "best",
    ) -> None:
        """Activate a worker slot for an item in parallel download mode."""
        with self._lock:
            slot = self._slots.setdefault(worker_id, WorkerSlot(worker_id=worker_id))
            slot.item_index = index
            slot.title = title or f"Item {index:02d}"
            slot.platform = platform
            slot.mode = mode.upper() if mode else "VIDEO"
            slot.quality = quality or "best"
            slot.percent = 0.0
            slot.speed_bytes = 0.0
            slot.speed_str = "--.- MB/s"
            slot.eta_str = "--:--"
            slot.size_str = "- / -"
            slot.stage = "download"
            slot.merge_percent = None
            slot.merge_label = "Merging"
            slot.active = True
            if 0 <= index - 1 < len(self._queue):
                self._queue[index - 1]["status"] = "RUN"
                if title:
                    self._queue[index - 1]["title"] = title
        self.refresh()

    def update_slot_progress(self, worker_id: int, d: dict) -> None:
        _hooks.update_slot_progress(self, worker_id, d)

    def update_slot_postprocessor(self, worker_id: int, d: dict) -> None:
        _hooks.update_slot_postprocessor(self, worker_id, d)

    def update_merge_progress(
        self,
        percent: float,
        speed_str: str = "",
        eta_str: str = "--:--",
        label: str = "Merging",
    ) -> None:
        """Update live FFmpeg merge/conversion progress for sequential mode."""
        with self._lock:
            self._stage = "merge"
            self._merge_percent = max(0.0, min(100.0, float(percent)))
            self._merge_label = label or "Merging"
            if speed_str:
                self._speed_str = speed_str
            self._eta_str = eta_str or "--:--"
        self.refresh()

    def update_slot_merge_progress(
        self,
        worker_id: int,
        percent: float,
        speed_str: str = "",
        eta_str: str = "--:--",
        label: str = "Merging",
    ) -> None:
        """Update live FFmpeg merge/conversion progress for a single parallel worker slot."""
        with self._lock:
            slot = self._slots.get(worker_id)
            if not slot:
                return
            slot.stage = "merge"
            slot.merge_percent = max(0.0, min(100.0, float(percent)))
            slot.merge_label = label or "Merging"
            if speed_str:
                slot.speed_str = speed_str
            slot.eta_str = eta_str or "--:--"
        self.refresh()

    def finish_slot(self, worker_id: int, index: int, status: str = "DONE", log_msg: str = "") -> None:
        """Mark a parallel worker's item complete and release the slot."""
        with self._lock:
            if 0 <= index - 1 < len(self._queue):
                self._queue[index - 1]["status"] = status
            if status == "DONE":
                self._done_count += 1
            elif status == "SKIP":
                self._skip_count += 1
            elif status == "FAIL":
                self._fail_count += 1
            slot = self._slots.get(worker_id)
            if slot:
                slot.active = False
                slot.stage = "idle"
                slot.speed_bytes = 0.0
            if log_msg:
                self.add_log(f"[{status}]", log_msg)
        self.refresh(force=True)

    def _build_active_slots_panel(self, w: int, h: int, b_box: Any) -> Panel:
        return _renderer.build_active_slots_panel(self, w, h, b_box)

    def set_output_dir(self, output_dir: str) -> None:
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

    def request_skip(self) -> None:
        with self._lock:
            self._skip_current = True

    def _compute_layout_budget(self, height: int) -> tuple[int, int]:
        return _renderer.compute_layout_budget(height)

    def _log_view_size(self, height: int | None = None) -> int:
        return _renderer.log_view_size(height if height is not None else self.console.height)

    def toggle_log_overlay(self) -> None:
        with self._lock:
            self._log_overlay_open = not self._log_overlay_open
            if self._log_overlay_open:
                self._overlay_offset = 0

    def scroll_logs(self, delta: int) -> None:
        with self._lock:
            if self._log_overlay_open:
                page = max(5, self.console.height - 9)
                max_off = max(0, len(self._logs) - page)
                self._overlay_offset = max(0, min(max_off, self._overlay_offset + delta))
            else:
                view_sz = self._log_view_size()
                max_offset = max(0, len(self._logs) - view_sz)
                self._log_offset = max(0, min(max_offset, self._log_offset + delta))

    def scroll_logs_to_end(self) -> None:
        with self._lock:
            if self._log_overlay_open:
                self._overlay_offset = 0
            else:
                self._log_offset = 0

    def _get_visible_logs(self, view_size: int) -> tuple[list[tuple[str, str]], int, int]:
        total = len(self._logs)
        if total == 0:
            return [], 0, 0
        max_offset = max(0, total - view_size)
        self._log_offset = max(0, min(max_offset, self._log_offset))
        end_idx = total - self._log_offset
        start_idx = max(0, end_idx - view_size)
        return self._logs[start_idx:end_idx], start_idx + 1, end_idx

    def _scroll_delta_for_scancode(self, ch2: str) -> int | None:
        return _input.scroll_delta_for_scancode(self, ch2)

    def _handle_scroll_scancode(self, ch2: str) -> bool:
        delta = self._scroll_delta_for_scancode(ch2)
        if delta is None:
            return False
        if delta != 0:
            self.scroll_logs(delta)
        self.refresh(force=True)
        return True

    def _handle_scroll_char(self, low: str) -> bool:
        if low in ("k", "["):
            self._pending_scroll_delta += 1
            return True
        if low in ("j", "]"):
            self._pending_scroll_delta -= 1
            return True
        return False

    def _flush_pending_scroll(self) -> None:
        delta = self._pending_scroll_delta
        self._pending_scroll_delta = 0
        if delta != 0:
            self.scroll_logs(delta)
            self.refresh(force=True)

    def _trigger_skip(self, raise_exc: bool = True) -> None:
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
        self._paused = not self._paused
        if self._paused:
            self.add_log("[WARN]", "PAUSED - Press [P] to resume or [S] to skip")
        else:
            self.add_log("[INFO]", "Resumed download")
        self.refresh(force=True)

    def _dispatch_key_token(self, token: str, raise_on_skip: bool = True) -> str | None:
        return _input.dispatch_key_token(self, token, raise_on_skip=raise_on_skip)

    def _poll_windows_keys(self, raise_on_skip: bool = True) -> None:
        _input.poll_windows_keys(self, raise_on_skip=raise_on_skip)

    def _poll_posix_keys(self, raise_on_skip: bool = True) -> None:
        _input.poll_posix_keys(self, raise_on_skip=raise_on_skip)

    def _poll_bg_keys(self) -> None:
        _input.poll_bg_keys(self)

    def _background_loop(self) -> None:
        last_heartbeat = time.time()
        while not self._bg_stop_event.is_set() and self._running:
            try:
                self._poll_bg_keys()
                now = time.time()
                resized = get_terminal_size_tuple() != self._last_size
                if resized or (now - last_heartbeat >= 0.5):
                    self.refresh(force=resized)
                    last_heartbeat = now
            except Exception:
                pass
            self._bg_stop_event.wait(0.12)

    def _wait_while_paused(self) -> None:
        _input.wait_while_paused(self)

    def poll_live_keys(self) -> None:
        if self._skip_current:
            self._trigger_skip(raise_exc=True)
        if self._bg_thread is None and sys.stdin.isatty():
            with self._key_lock:
                if os.name == "nt":
                    self._poll_windows_keys(raise_on_skip=True)
                elif os.name == "posix":
                    self._poll_posix_keys(raise_on_skip=True)
        if self._paused:
            self._wait_while_paused()

    def init_queue(self, urls_or_titles: list) -> None:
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

    def set_batch(self, current: int, total: int, done: int = 0, skip: int = 0, fail: int = 0) -> None:
        with self._lock:
            self._current_item_idx = current
            self._total_items = max(1, total)
            self._done_count = done
            self._skip_count = skip
            self._fail_count = fail

    def start_item(self, index: int, title: str = "", platform: str = "", mode: str = "VIDEO", quality: str = "best") -> None:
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
            self._merge_percent = None
            self._merge_label = "Merging"
            self._speed_str = "--.- MB/s"
            self._eta_str = "--:--"
            self._size_str = "- / -"
            if 0 <= index - 1 < len(self._queue):
                self._queue[index - 1]["status"] = "RUN"
                if title:
                    self._queue[index - 1]["title"] = title

    def set_stage(self, stage: str) -> None:
        with self._lock:
            self._stage = stage.lower()

    def finish_item(
        self,
        index: int,
        status: str = "DONE",
        log_msg: str = "",
        done: int | None = None,
        skip: int | None = None,
        fail: int | None = None,
    ) -> None:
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
                self.add_log(f"[{status}]", log_msg)
            self._update_batch_eta(pct=100.0)
        self.refresh(force=True)

    def _update_batch_eta(self, pct: float = 0.0) -> None:
        cur = self._current_item_idx
        tot = max(1, self._total_items)
        completed_fraction = (cur - 1 + (pct / 100.0)) / tot if tot > 0 else 0.0
        now = time.time()
        b_start = getattr(self, "_batch_start_time", 0.0)
        if b_start > 0 and completed_fraction > 0.005 and (now - b_start) > 1.0:
            elapsed_b = now - b_start
            rem_b = max(0, (elapsed_b / completed_fraction) - elapsed_b)
            self._batch_eta_str = _fmt_eta(rem_b)
        else:
            self._batch_eta_str = "--:--"

    def add_log(self, tag: str, message: str) -> None:
        with self._lock:
            self._logs.append((tag, message))
            if len(self._logs) > MAX_LOG_HISTORY:
                self._logs.pop(0)
            if self._log_offset > 0:
                view_sz = self._log_view_size()
                max_offset = max(0, len(self._logs) - view_sz)
                self._log_offset = min(max_offset, self._log_offset + 1)

    def _make_intercept_print(self):
        def _intercept_print(*args, **kwargs):
            if self._in_capture or not self._running:
                if self._orig_print is not None:
                    return self._orig_print(*args, **kwargs)
                return None
            if not args:
                return None
            parts = [a if isinstance(a, str) else (str(a.plain) if hasattr(a, "plain") else str(a)) for a in args]
            clean = re.sub(r"\[/?[a-zA-Z0-9_ #]+\]", "", " ".join(parts)).strip()
            if clean and not clean.startswith("===") and not clean.startswith("---"):
                tag = _classify_log_tag(clean)
                clean_msg = re.sub(r"^(\[[^\]]+\]\s*)+", "", clean).strip()
                self.add_log(tag, clean_msg or clean)
                self.refresh()
            return None

        return _intercept_print

    def start(self) -> None:
        with self._lock:
            self._running = True
            install_ffmpeg_progress_hook()
            self._log_offset = 0
            self._log_overlay_open = False
            self._overlay_offset = 0
            if not self._batch_start_time:
                self._batch_start_time = time.time()
            if sys.stdout.isatty() and self._orig_print is None:
                self._orig_print = self.console.print
                if not self._alt_screen:
                    try:
                        sys.stdout.write("\033[?1049h\033[?25l\033[2J\033[H")
                        sys.stdout.flush()
                        self._alt_screen = True
                    except Exception:
                        self._alt_screen = False
                if self._orig_stderr is None:
                    self._orig_stderr = sys.stderr
                    sys.stderr = _StderrLogCapture(self, self._orig_stderr)
                self.console.print = self._make_intercept_print()  # type: ignore[method-assign]
            if sys.stdout.isatty() and sys.stdin.isatty() and self._bg_thread is None:
                if sys.platform != "win32":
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

    def stop(self) -> None:
        with self._lock:
            self._running = False
            self._bg_stop_event.set()
            self._paused = False
            self._skip_current = False
            self._log_overlay_open = False
            bg_thread = self._bg_thread
            self._bg_thread = None
            posix_orig = self._posix_orig_termios
            self._posix_orig_termios = None
            set_last_session_logs(self._logs)
            if self._orig_stderr is not None:
                try:
                    sys.stderr.flush()
                except Exception:
                    pass
                sys.stderr = self._orig_stderr
                self._orig_stderr = None
            if self._orig_print is not None:
                self.console.print = self._orig_print  # type: ignore[method-assign]
                self._orig_print = None
            if self._alt_screen and sys.stdout.isatty():
                try:
                    sys.stdout.write("\033[?1049l\033[?25h")
                    sys.stdout.flush()
                except Exception:
                    pass
                self._alt_screen = False
                self._last_lines = 0
                self._last_size = (0, 0)
            elif self._last_lines > 0 and sys.stdout.isatty():
                up = max(0, min(self._last_lines - 1, max(0, self.console.height - 1)))
                erase_seq = f"\033[{up}F\r\033[0J" if up > 0 else "\r\033[0J"
                sys.stdout.write(erase_seq)
                sys.stdout.flush()
                self._last_lines = 0
                self._last_size = (0, 0)
            self._progress = None

        if bg_thread is not None and bg_thread.is_alive():
            bg_thread.join(timeout=0.5)
        if posix_orig is not None and sys.platform != "win32":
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

    def hook(self, d: dict) -> None:
        _hooks.process_download_hook(self, d)

    def postprocessor_hook(self, d: dict) -> None:
        _hooks.process_postprocessor_hook(self, d)

    def refresh(self, force: bool = False) -> None:
        if not sys.stdout.isatty():
            return
        now = time.time()
        if not force and (now - self._last_render_time < 0.08):
            return

        with self._lock:
            cur_size = get_terminal_size_tuple()
            screen = self._build_screen()
            self._in_capture = True
            try:
                with self.console.capture() as cap:
                    self.console.print(screen)
            finally:
                self._in_capture = False
            rendered_text, lines = clamp_rendered_frame(cap.get(), cur_size[1])
            resized = self._last_lines > 0 and cur_size != self._last_size

            if self._alt_screen:
                prefix = "\033[3J\033[2J\033[H" if (self._last_lines == 0 or resized) else "\033[H"
                out_buf = f"\033[?2026h{prefix}{rendered_text}\033[0J\033[?2026l"
            elif resized or (self._last_lines > 0 and lines >= cur_size[1]):
                out_buf = f"\033[?2026h\033[3J\033[2J\033[H{rendered_text}\033[0J\033[?2026l"
            elif self._last_lines > 0:
                up = max(0, min(self._last_lines - 1, max(0, cur_size[1] - 1)))
                move = f"\033[{up}F\r" if up > 0 else "\r"
                out_buf = f"\033[?2026h{move}\033[0J{rendered_text}\033[?2026l"
            else:
                out_buf = f"\033[?2026h{rendered_text}\033[?2026l"

            sys.stdout.write(out_buf)
            sys.stdout.flush()
            self._last_lines = lines
            self._last_size = cur_size
            self._last_render_time = now

    def _build_full_log_overlay(self, w: int, h: int, p_head: Panel, b_box: Any) -> Table:
        return _renderer.build_full_log_overlay(self, w, h, p_head, b_box)

    def _build_screen(self) -> Table:
        return _renderer.build_dashboard_screen(self)
