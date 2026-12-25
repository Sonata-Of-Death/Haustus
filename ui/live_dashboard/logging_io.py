"""Quiet yt-dlp logger and stderr capture stream for the live dashboard."""
import re
import threading
from typing import Any

from ui.live_dashboard.models import _classify_log_tag


class YtdlQuietLogger:
    """Quiet logger for yt-dlp that captures the latest error message."""

    def __init__(self, dashboard=None):
        self.dashboard = dashboard
        self.last_error = ""
        self._lock = threading.Lock()

    def reset_error(self) -> None:
        with self._lock:
            self.last_error = ""

    def get_last_error(self) -> str:
        with self._lock:
            return self.last_error

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        if not msg:
            return
        clean = msg.strip()
        if clean.startswith("[download]") or "ETA" in clean:
            return
        if self.dashboard and clean:
            self.dashboard.add_log("[INFO]", clean)

    def warning(self, msg: str) -> None:
        if not msg:
            return
        clean = msg.strip()
        if clean.startswith("[download]") or "--paths is ignored" in clean:
            return
        if self.dashboard and clean:
            self.dashboard.add_log("[WARN]", clean)

    def error(self, msg: str) -> None:
        if not msg:
            return
        clean = msg.strip()
        if "JSONDecodeError" in clean or "Failed to parse JSON" in clean:
            return
        with self._lock:
            self.last_error = clean
        if self.dashboard and clean:
            self.dashboard.add_log("[FAIL]", clean)


class _StderrLogCapture:
    """Redirect stray stderr lines into the dashboard log buffer while active."""

    def __init__(self, dashboard: Any, orig_stderr: Any):
        self._dashboard = dashboard
        self._orig = orig_stderr
        self._buf = ""

    def write(self, data: str) -> int:
        if not data:
            return 0
        self._buf += str(data)
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            clean = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", line).strip()
            if clean:
                self._dashboard.add_log(_classify_log_tag(clean), clean)
        return len(data)

    def flush(self) -> None:
        if self._buf.strip():
            clean = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", self._buf).strip()
            if clean:
                self._dashboard.add_log(_classify_log_tag(clean), clean)
            self._buf = ""

    def isatty(self) -> bool:
        return False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._orig, name)
