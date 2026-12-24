"""Headless clipboard reader, URL extractor, and interactive queue state."""
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any

from core.archive import extract_url_item_id
from core.logging_utils import get_logger
from core.urls import (
    is_facebook_url,
    is_instagram_url,
    is_pinterest_url,
    is_reddit_url,
    is_soundcloud_url,
    is_spotify_url,
    is_threads_url,
    is_tiktok_url,
    is_twitch_url,
    is_x_url,
    is_youtube_url,
)

logger = get_logger(__name__)

_URL_REGEX = re.compile(r"https?://[^\s<>\"'\]\)]+", re.IGNORECASE)


def _read_windows_clipboard() -> str:
    """Read CF_UNICODETEXT from Windows clipboard using Win32 API via ctypes."""
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    windll: Any = getattr(ctypes, "windll", None)
    if windll is None:
        return ""
    user32 = windll.user32
    kernel32 = windll.kernel32

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL

    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL

    if not user32.OpenClipboard(None):
        return ""
    locked_ptr = None
    handle = None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        locked_ptr = kernel32.GlobalLock(handle)
        if not locked_ptr:
            return ""
        text = ctypes.wstring_at(locked_ptr)
        return text or ""
    except Exception:
        logger.debug("Failed reading Windows clipboard", exc_info=True)
        return ""
    finally:
        if locked_ptr and handle:
            try:
                kernel32.GlobalUnlock(handle)
            except Exception:
                pass
        try:
            user32.CloseClipboard()
        except Exception:
            pass


def detect_clipboard_backend() -> tuple[bool, str]:
    """Check whether a supported OS clipboard backend is available."""
    if os.name == "nt":
        return (True, "Win32 API (ctypes)")

    if sys.platform == "darwin":
        if shutil.which("pbpaste"):
            return (True, "pbpaste")
        return (False, "pbpaste not found")

    has_wayland = bool(os.environ.get("WAYLAND_DISPLAY"))
    has_x11 = bool(os.environ.get("DISPLAY"))
    if not has_wayland and not has_x11:
        return (False, "No display session (headless server - clipboard unsupported)")

    if has_wayland and shutil.which("wl-paste"):
        return (True, "wl-paste")
    if shutil.which("xclip"):
        return (True, "xclip")
    if shutil.which("xsel"):
        return (True, "xsel")
    if shutil.which("wl-paste"):
        return (True, "wl-paste")
    return (False, "Install wl-clipboard, xclip, or xsel")


def read_clipboard_text() -> str:
    """Read current plain-text clipboard content cross-platform."""
    if os.name == "nt":
        return _read_windows_clipboard()

    if sys.platform == "darwin":
        try:
            res = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=2)
            return res.stdout if res.returncode == 0 else ""
        except Exception:
            return ""

    for cmd in (
        ["wl-paste", "--no-newline"],
        ["xclip", "-selection", "clipboard", "-o"],
        ["xsel", "--clipboard", "--output"],
    ):
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=2)
            if res.returncode == 0:
                return res.stdout or ""
        except Exception:
            continue
    return ""


def classify_url_platform(url: str) -> str:
    """Classify URL into one of the 11 supported platforms or 'generic'."""
    checks = (
        ("youtube", is_youtube_url),
        ("instagram", is_instagram_url),
        ("tiktok", is_tiktok_url),
        ("x", is_x_url),
        ("soundcloud", is_soundcloud_url),
        ("reddit", is_reddit_url),
        ("facebook", is_facebook_url),
        ("pinterest", is_pinterest_url),
        ("twitch", is_twitch_url),
        ("threads", is_threads_url),
        ("spotify", is_spotify_url),
    )
    for plat_id, fn in checks:
        if fn(url):
            return plat_id
    return "generic"


def extract_matching_urls(
    text: str,
    scope: str = "platforms_11",
    allowed_platforms: set[str] | None = None,
) -> list[tuple[str, str]]:
    """Extract and classify matching HTTP/HTTPS URLs from raw clipboard text."""
    if not text or not isinstance(text, str):
        return []

    norm_allowed = {p.strip().lower() for p in allowed_platforms} if allowed_platforms is not None else None
    results: list[tuple[str, str]] = []
    seen: set[str] = set()

    for raw in _URL_REGEX.findall(text):
        cleaned = raw.rstrip(".,;:!?")
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        platform = classify_url_platform(cleaned)
        if scope == "platforms_11" and platform == "generic":
            continue
        if norm_allowed is not None and platform not in norm_allowed:
            continue
        results.append((cleaned, platform))

    return results


@dataclass
class ClipboardQueue:
    """In-memory queue of captured clipboard URLs with selective download state."""

    archive_set: set[str] = field(default_factory=set)
    items: list[dict[str, Any]] = field(default_factory=list)
    active_filter: str | None = None

    def _is_in_archive(self, url: str, platform: str) -> bool:
        if not self.archive_set:
            return False
        ext_plat, iid = extract_url_item_id(url)
        if not iid:
            return False
        plat = ext_plat or platform
        return (
            f"{plat} {iid}" in self.archive_set
            or iid in self.archive_set
        )

    def add_url(self, url: str, platform: str = "generic") -> bool:
        """Add URL if not already queued in this session or recorded in archive."""
        clean_url = str(url or "").strip()
        if not clean_url:
            return False
        if any(it["url"] == clean_url for it in self.items):
            return False
        if self._is_in_archive(clean_url, platform):
            return False

        matches_filter = self.active_filter is None or platform.lower() == self.active_filter.lower()
        self.items.append({
            "url": clean_url,
            "platform": platform,
            "selected": matches_filter,
            "status": "QUEUED",
        })
        return True

    def toggle_select(self, index: int) -> bool:
        """Toggle selection state at index and return new state."""
        if 0 <= index < len(self.items):
            if self.items[index]["status"] == "DONE":
                self.items[index]["selected"] = False
                return False
            self.items[index]["selected"] = not bool(self.items[index]["selected"])
            return bool(self.items[index]["selected"])
        return False

    def remove_at(self, index: int) -> bool:
        """Remove item at index from queue."""
        if 0 <= index < len(self.items):
            self.items.pop(index)
            return True
        return False

    def select_all(self, flag: bool) -> None:
        """Select or deselect all pending queue items."""
        for item in self.items:
            if item["status"] != "DONE":
                item["selected"] = bool(flag)

    def filter_by_platform(self, platform: str | None) -> None:
        """Select only items matching platform, or reset filter when None."""
        self.active_filter = platform.strip().lower() if platform else None
        for item in self.items:
            if item["status"] == "DONE":
                item["selected"] = False
            elif self.active_filter is None:
                item["selected"] = True
            else:
                item["selected"] = item["platform"].lower() == self.active_filter

    def get_selected_urls(self) -> list[str]:
        """Return URLs currently marked selected and not yet downloaded."""
        return [
            item["url"]
            for item in self.items
            if item["selected"] and item["status"] != "DONE"
        ]

    def mark_done(self, urls: list[str]) -> None:
        """Mark processed URLs as DONE and deselect them."""
        done_set = set(urls)
        for item in self.items:
            if item["url"] in done_set:
                item["status"] = "DONE"
                item["selected"] = False
