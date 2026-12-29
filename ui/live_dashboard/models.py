"""Data structures, constants, and formatting helpers for the live download dashboard."""
from dataclasses import dataclass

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


@dataclass
class WorkerSlot:
    """Live progress snapshot for a single concurrent download worker."""

    worker_id: int
    item_index: int = 0
    title: str = ""
    platform: str = ""
    mode: str = "VIDEO"
    quality: str = "best"
    percent: float = 0.0
    speed_bytes: float = 0.0
    speed_str: str = "--.- MB/s"
    eta_str: str = "--:--"
    size_str: str = "- / -"
    stage: str = "idle"
    active: bool = False
    merge_percent: float | None = None
    merge_label: str = "Merging"


def _fmt_bytes(b: float) -> str:
    if b >= 1024 * 1024 * 1024:
        return f"{b / (1024 * 1024 * 1024):.1f} GB"
    if b >= 1024 * 1024:
        return f"{b / (1024 * 1024):.1f} MB"
    if b >= 1024:
        return f"{b / 1024:.1f} KB"
    return f"{b:.0f} B"


def _fmt_speed(val: float) -> str:
    if val >= 1024 * 1024:
        return f"{val / (1024 * 1024):.1f} MB/s"
    if val >= 1024:
        return f"{val / 1024:.1f} KB/s"
    return f"{val:.0f} B/s"


def _fmt_eta(seconds: float) -> str:
    mins, secs = divmod(max(0, int(seconds)), 60)
    hrs, mins = divmod(mins, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs > 0 else f"{mins:02d}:{secs:02d}"
