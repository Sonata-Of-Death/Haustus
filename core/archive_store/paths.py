"""Filename sanitization, organized path resolution, and URL item ID extraction."""
import os
import re
from collections.abc import Callable

from core.archive_store.constants import _PLATFORM_FOLDER_NAMES
from core.instances import config_mgr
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

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
    }
)

_TWITCH_RESERVED_PATHS = frozenset({"directory", "downloads", "p", "search"})

_UrlMatcher = tuple[Callable[[str], bool], str, tuple[str, ...]]

_URL_ID_MATCHERS: tuple[_UrlMatcher, ...] = (
    (is_instagram_url, "instagram", (r"instagram\.com/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)",)),
    (is_youtube_url, "youtube", (r"(?:v=|\/|youtu\.be\/|shorts\/)([a-zA-Z0-9_-]{11})",)),
    (is_tiktok_url, "tiktok", (r"/(?:video|photo)/(\d+)",)),
    (is_x_url, "x", (r"(?:x\.com|twitter\.com)/(?:[^/]+)/status/(\d+)",)),
    (is_soundcloud_url, "soundcloud", (r"soundcloud\.com/([^/?#]+/[^/?#]+)", r"snd\.sc/([^/?#]+)")),
    (is_reddit_url, "reddit", (r"comments/([a-zA-Z0-9]+)", r"redd\.it/([a-zA-Z0-9]+)")),
    (
        is_facebook_url,
        "facebook",
        (
            r"/(?:reel|reels)/(\d+)",
            r"[?&]v=(\d+)",
            r"/videos/(\d+)",
            r"/share/[rvp]/([A-Za-z0-9_-]+)",
            r"fb\.watch/([A-Za-z0-9_-]+)",
        ),
    ),
    (
        is_pinterest_url,
        "pinterest",
        (r"/pin/(?:[\w-]+--)?(\d+)", r"pin\.it/([A-Za-z0-9_-]+)", r"/pin/([A-Za-z0-9_-]+)"),
    ),
    (
        is_twitch_url,
        "twitch",
        (r"(?:clips\.twitch\.tv/|/clip/)([A-Za-z0-9_-]+)", r"/(?:videos|video)/(\d+)", r"twitch\.tv/([A-Za-z0-9_]+)"),
    ),
    (is_threads_url, "threads", (r"/post/([A-Za-z0-9_-]+)", r"/t/([A-Za-z0-9_-]+)")),
    (
        is_spotify_url,
        "spotify",
        (
            r"/(?:track|album|playlist|artist|episode|show)/([A-Za-z0-9]+)",
            r"spotify:(?:track|album|playlist|artist|episode|show):([A-Za-z0-9]+)",
        ),
    ),
)


def sanitize_filename(name: str, max_len: int = 180) -> str:
    """Sanitize string for safe cross-platform file naming."""
    if not name:
        return "unnamed"
    clean = re.sub(r'[\\/*?:"<>|]', "_", str(name)).strip(" .\t\r\n")
    if not clean or clean in (".", ".."):
        return "unnamed"
    stem = clean.split(".")[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        clean = f"_{clean}"
    return clean[:max_len].strip(" .") if len(clean) > max_len else clean


def resolve_organized_dir(
    base_dir: str,
    platform: str | None,
    creator: str | None = None,
    mode: str | None = None,
) -> str:
    """Resolve destination directory path according to active organize_mode."""
    abs_base = os.path.abspath(base_dir)
    active_mode = mode if mode in ("flat", "by_platform", "by_platform_and_creator") else config_mgr.get_organize_mode()
    if active_mode == "flat":
        return abs_base

    plat_raw = (platform or "Media").strip()
    plat_display = _PLATFORM_FOLDER_NAMES.get(plat_raw.lower(), plat_raw.title())
    plat_folder = sanitize_filename(plat_display, max_len=60)

    if active_mode == "by_platform":
        return os.path.join(abs_base, plat_folder)

    creator_folder = sanitize_filename(str(creator).strip(), max_len=60) if (creator and str(creator).strip()) else "Unknown"
    return os.path.join(abs_base, plat_folder, creator_folder)


def extract_url_item_id(url: str) -> tuple[str | None, str | None]:
    """Extract platform and item ID from URL."""
    if not url:
        return None, None
    clean = url.strip()
    for predicate, platform, patterns in _URL_ID_MATCHERS:
        if not predicate(clean):
            continue
        for idx, pattern in enumerate(patterns):
            match = re.search(pattern, clean)
            if not match:
                continue
            item_id = match.group(1)
            if platform == "soundcloud" and idx == 0:
                return platform, item_id.replace("/", "_")
            if platform == "twitch" and idx == 2 and item_id.lower() in _TWITCH_RESERVED_PATHS:
                continue
            return platform, item_id
        return None, None
    return None, None
