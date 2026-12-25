"""Directory indexing and disk presence verification for downloaded media."""
import os

from core.archive_store.constants import ALL_MEDIA_EXTS, AUDIO_EXTS, PHOTO_EXTS, VIDEO_EXTS
from core.archive_store.paths import sanitize_filename

_MEDIA_SEARCH_EXTS = (".mp3", ".m4a", ".mp4", ".flac", ".wav", ".opus", ".ogg", ".mkv", ".webm")


class DirectoryIndex:
    """In-memory snapshot of an output directory for O(1)-scan batch disk presence checks."""

    def __init__(self, output_dir: str):
        self.output_dir = output_dir
        self.files: list[tuple[str, str, int, float]] = []  # (name_lower, ext, size, mtime)
        self.nonempty_dirs: list[str] = []  # name_lower
        self.refresh()

    def refresh(self) -> None:
        self.files.clear()
        self.nonempty_dirs.clear()
        if not self.output_dir or not os.path.isdir(self.output_dir):
            return
        try:
            with os.scandir(self.output_dir) as entries:
                for entry in entries:
                    name_lower = entry.name.lower()
                    try:
                        if entry.is_file():
                            st = entry.stat()
                            ext = os.path.splitext(name_lower)[1]
                            self.files.append((name_lower, ext, st.st_size, st.st_mtime))
                        elif entry.is_dir():
                            with os.scandir(entry.path) as sub:
                                if any(sub):
                                    self.nonempty_dirs.append(name_lower)
                    except OSError:
                        continue
        except OSError:
            pass


def _name_matches_item(name_lower: str, clean_item_id: str | None, clean_title: str | None) -> bool:
    """Check whether a file/directory name matches the target item ID or title."""
    if clean_item_id:
        if clean_item_id in name_lower:
            return True
        if "_" in clean_item_id:
            parts = [p.strip() for p in clean_item_id.split("_") if len(p.strip()) > 2]
            if parts and all(p in name_lower for p in parts):
                return True
    return bool(clean_title and clean_title in name_lower)


def _mode_filter(mode: str | None) -> tuple[tuple[str, ...], bool]:
    """Return allowed file extensions and whether subdirectories count for the given mode."""
    target_mode = (mode or "").lower()
    if target_mode == "video":
        return VIDEO_EXTS, True
    if target_mode == "audio":
        return AUDIO_EXTS, False
    if target_mode == "photo":
        return PHOTO_EXTS, True
    return ALL_MEDIA_EXTS, True


def check_disk_presence(
    output_dir: str,
    item_id: str | None = None,
    min_mtime: float | None = None,
    mode: str | None = None,
    title: str | None = None,
    dir_index: DirectoryIndex | None = None,
) -> bool:
    """Verify if downloaded media file exists on disk."""
    if not output_dir or not os.path.isdir(output_dir):
        return False

    valid_exts, check_dirs = _mode_filter(mode)
    clean_item_id = item_id.strip().lower() if item_id else None
    clean_title = sanitize_filename(title, max_len=50).strip().lower() if title else None

    if dir_index is not None:
        for name_lower, ext, sz, mtime in dir_index.files:
            if _name_matches_item(name_lower, clean_item_id, clean_title):
                if ext in valid_exts and sz > 0:
                    return True
            elif min_mtime and ext in valid_exts and sz > 0 and mtime >= min_mtime:
                return True
        if check_dirs:
            for d_name in dir_index.nonempty_dirs:
                if _name_matches_item(d_name, clean_item_id, clean_title):
                    return True
        return False

    try:
        with os.scandir(output_dir) as entries:
            for entry in entries:
                entry_name_lower = entry.name.lower()
                if _name_matches_item(entry_name_lower, clean_item_id, clean_title):
                    if entry.is_file():
                        ext = os.path.splitext(entry_name_lower)[1]
                        if ext in valid_exts and entry.stat().st_size > 0:
                            return True
                    elif entry.is_dir() and check_dirs:
                        try:
                            with os.scandir(entry.path) as sub_entries:
                                if any(sub_entries):
                                    return True
                        except (IOError, OSError):
                            pass
                elif min_mtime and entry.is_file():
                    ext = os.path.splitext(entry_name_lower)[1]
                    if ext in valid_exts:
                        st = entry.stat()
                        if st.st_size > 0 and st.st_mtime >= min_mtime:
                            return True
    except (IOError, OSError):
        pass
    return False


def find_downloaded_media_file(output_dir: str, item_id: str | None = None) -> str | None:
    """Find downloaded media file path in directory."""
    if not output_dir or not os.path.isdir(output_dir):
        return None
    try:
        cand_list = []
        with os.scandir(output_dir) as entries:
            for entry in entries:
                if entry.is_file() and entry.stat().st_size > 0:
                    ext = os.path.splitext(entry.name)[1].lower()
                    if ext in _MEDIA_SEARCH_EXTS:
                        if item_id and item_id in entry.name:
                            return entry.path
                        cand_list.append(entry)
        if cand_list:
            cand_list.sort(key=lambda e: e.stat().st_mtime, reverse=True)
            return cand_list[0].path
    except Exception:
        pass
    return None
