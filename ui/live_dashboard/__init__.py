"""Modular live download progress dashboard package."""
from ui.live_dashboard.controller import RichLiveDownloadDashboard
from ui.live_dashboard.input_handler import (
    _read_posix_char_nonblocking,
    check_cancel_requested,
    interruptible_sleep,
)
from ui.live_dashboard.logging_io import YtdlQuietLogger, _StderrLogCapture
from ui.live_dashboard.models import (
    MAX_LOG_HISTORY,
    SkipItemRequested,
    WorkerSlot,
    _classify_log_tag,
    _fmt_bytes,
    _fmt_eta,
    _fmt_speed,
)

__all__ = [
    "MAX_LOG_HISTORY",
    "RichLiveDownloadDashboard",
    "SkipItemRequested",
    "WorkerSlot",
    "YtdlQuietLogger",
    "_StderrLogCapture",
    "_classify_log_tag",
    "_fmt_bytes",
    "_fmt_eta",
    "_fmt_speed",
    "_read_posix_char_nonblocking",
    "check_cancel_requested",
    "interruptible_sleep",
]
