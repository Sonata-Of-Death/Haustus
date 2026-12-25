"""Shared constants for archive storage, media extensions, and download results."""
from core.instances import config_mgr

DEFAULT_OUTPUT_DIR = config_mgr.get_default_output_dir()
DEFAULT_INSTAGRAM_SAVED_DIR = "my_saved_posts"
DEFAULT_INSTAGRAM_REPOSTS_DIR = "my_instagram_reposts"
DEFAULT_TIKTOK_SAVED_DIR = "my_tiktok_saved"
DEFAULT_TIKTOK_REPOSTS_DIR = "my_tiktok_reposts"
DEFAULT_X_SAVED_DIR = "my_x_bookmarks"
DEFAULT_X_REPOSTS_DIR = "my_x_reposts"

HISTORY_FILE = ".download_history.txt"
HISTORY_MAP_FILE = ".download_history_map.json"
FAILED_REASONS_FILE = ".failed_reasons.json"

RESULT_DOWNLOADED = "DOWNLOADED"
RESULT_SKIPPED = "SKIPPED"
RESULT_FAILED = "FAILED"

VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv")
AUDIO_EXTS = (".mp3", ".m4a", ".flac", ".wav", ".opus", ".ogg", ".aac")
PHOTO_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
ALL_MEDIA_EXTS = VIDEO_EXTS + AUDIO_EXTS + PHOTO_EXTS

_PLATFORM_FOLDER_NAMES = {
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "youtube": "YouTube",
    "x": "X",
    "twitter": "X",
    "soundcloud": "SoundCloud",
    "reddit": "Reddit",
    "facebook": "Facebook",
    "pinterest": "Pinterest",
    "twitch": "Twitch",
    "threads": "Threads",
    "spotify": "Spotify",
}
