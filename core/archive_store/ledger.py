"""History archive ledger, sidecar map, and failed-URL persistence."""
import json
import os
import tempfile
from typing import Any

from core.archive_store.constants import (
    DEFAULT_INSTAGRAM_REPOSTS_DIR,
    DEFAULT_INSTAGRAM_SAVED_DIR,
    DEFAULT_TIKTOK_REPOSTS_DIR,
    DEFAULT_TIKTOK_SAVED_DIR,
    DEFAULT_X_REPOSTS_DIR,
    DEFAULT_X_SAVED_DIR,
    FAILED_REASONS_FILE,
    HISTORY_FILE,
    HISTORY_MAP_FILE,
)
from core.archive_store.disk import DirectoryIndex, check_disk_presence
from core.archive_store.paths import extract_url_item_id, resolve_organized_dir


def _atomic_write_json(target_dir: str, target_path: str, prefix: str, payload: dict[str, Any]) -> None:
    """Write a JSON dictionary atomically using a temporary file in target_dir."""
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=target_dir, prefix=prefix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, target_path)
    except OSError:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _history_map_path(output_dir: str) -> str:
    return os.path.join(os.path.abspath(output_dir), HISTORY_MAP_FILE)


def load_history_map(output_dir: str) -> dict[str, str]:
    """Load platform_id -> relative file path sidecar map."""
    path = _history_map_path(output_dir)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except (OSError, ValueError):
        pass
    return {}


def record_archived_file(output_dir: str, platform: str, item_id: str, file_path: str) -> None:
    """Atomically record the downloaded file's relative path for ID-less filename templates."""
    if not output_dir or not item_id or not file_path:
        return
    abs_dir = os.path.abspath(output_dir)
    abs_file = os.path.abspath(file_path)
    try:
        rel_path = os.path.relpath(abs_file, abs_dir)
    except ValueError:
        rel_path = abs_file
    key = f"{(platform or 'media').strip().lower()} {item_id.strip()}"
    mapping = load_history_map(abs_dir)
    mapping[key] = rel_path
    _atomic_write_json(abs_dir, _history_map_path(abs_dir), ".hmap_", mapping)


def get_archived_file_path(output_dir: str, platform: str, item_id: str) -> str | None:
    """Look up recorded file path for (platform, item_id) in .download_history_map.json."""
    if not output_dir or not item_id:
        return None
    mapping = load_history_map(output_dir)
    key = f"{(platform or 'media').strip().lower()} {item_id.strip()}"
    rel = mapping.get(key)
    if not rel:
        return None
    abs_path = rel if os.path.isabs(rel) else os.path.join(os.path.abspath(output_dir), rel)
    return abs_path if os.path.isfile(abs_path) and os.path.getsize(abs_path) > 0 else None


def load_failed_reasons(output_dir: str) -> dict[str, dict[str, str]]:
    """Load persisted per-URL failure reasons from .failed_reasons.json."""
    path = os.path.join(os.path.abspath(output_dir), FAILED_REASONS_FILE)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except (OSError, ValueError):
        pass
    return {}


def save_failed_reasons(output_dir: str, reasons: dict[str, dict[str, str]]) -> None:
    """Atomically write or clean up .failed_reasons.json in output_dir."""
    abs_dir = os.path.abspath(output_dir)
    path = os.path.join(abs_dir, FAILED_REASONS_FILE)
    if not reasons:
        if os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass
        return
    _atomic_write_json(abs_dir, path, ".fail_rsn_", reasons)


def get_archive_set(archive_path: str) -> set[str]:
    """Load downloaded item IDs from history archive."""
    if not os.path.exists(archive_path):
        return set()
    try:
        with open(archive_path, "r", encoding="utf-8", errors="ignore") as f:
            return {line.strip() for line in f if line.strip()}
    except (IOError, OSError):
        return set()


def _candidate_failed_url_dirs(output_dir: str) -> set[str]:
    """Return candidate directories that may hold a failed_urls.txt ledger."""
    candidate_dirs = [output_dir]
    parent_dir = os.path.dirname(os.path.abspath(output_dir))
    if parent_dir and os.path.isdir(parent_dir):
        candidate_dirs.append(parent_dir)
    for sub in (
        DEFAULT_INSTAGRAM_SAVED_DIR,
        DEFAULT_INSTAGRAM_REPOSTS_DIR,
        DEFAULT_TIKTOK_SAVED_DIR,
        DEFAULT_TIKTOK_REPOSTS_DIR,
        DEFAULT_X_SAVED_DIR,
        DEFAULT_X_REPOSTS_DIR,
    ):
        s_path = os.path.join(output_dir, sub)
        if os.path.isdir(s_path):
            candidate_dirs.append(s_path)
    if os.path.isdir(output_dir):
        try:
            with os.scandir(output_dir) as entries:
                for entry in entries:
                    if entry.is_dir():
                        candidate_dirs.append(entry.path)
        except OSError:
            pass
    return set(candidate_dirs)


def _line_matches_failed_tokens(line: str, match_tokens: set[str], iids: set[str]) -> bool:
    """Check whether a line in failed_urls.txt matches any target token or item ID."""
    _, l_id = extract_url_item_id(line)
    if line in match_tokens:
        return True
    if l_id and l_id in iids:
        return True
    if any(iid in line for iid in iids):
        return True
    return any(tok in line for tok in match_tokens if len(tok) >= 5)


def remove_many_from_failed_urls(output_dir: str, targets: list[str]) -> None:
    """Remove all matching targets from failed_urls.txt files in a single pass."""
    if not output_dir or not targets:
        return

    match_tokens: set[str] = set()
    iids: set[str] = set()
    for target in targets:
        clean_target = str(target or "").strip()
        if not clean_target:
            continue
        match_tokens.add(clean_target)
        _, iid = extract_url_item_id(clean_target)
        if iid:
            match_tokens.add(iid)
            iids.add(iid)

    if not match_tokens:
        return

    for c_dir in _candidate_failed_url_dirs(output_dir):
        failed_path = os.path.join(c_dir, "failed_urls.txt")
        if not os.path.isfile(failed_path):
            continue
        try:
            with open(failed_path, "r", encoding="utf-8", errors="ignore") as f:
                lines = [line.strip() for line in f if line.strip()]

            remaining = []
            removed = False
            for line in lines:
                if _line_matches_failed_tokens(line, match_tokens, iids):
                    removed = True
                else:
                    remaining.append(line)

            if removed:
                if remaining:
                    with open(failed_path, "w", encoding="utf-8") as f:
                        f.write("\n".join(remaining) + "\n")
                else:
                    try:
                        os.remove(failed_path)
                    except OSError:
                        pass
        except (IOError, OSError):
            pass


def remove_from_failed_urls(output_dir: str, url_or_item_id: str) -> None:
    """Remove item from failed URLs file."""
    if not output_dir or not url_or_item_id:
        return
    remove_many_from_failed_urls(output_dir, [url_or_item_id])


def add_to_archive(archive_path: str, item_id: str, platform: str = "media") -> None:
    """Append an item ID to the archive file to prevent future re-downloads."""
    if not item_id:
        return
    try:
        with open(archive_path, "a", encoding="utf-8") as f:
            f.write(f"{platform} {item_id}\n")
    except (IOError, OSError):
        pass
    if archive_path:
        out_dir = os.path.dirname(os.path.abspath(archive_path))
        remove_from_failed_urls(out_dir, item_id)


def _is_item_present_in_archive_tree(
    abs_out: str,
    platform: str,
    item_id: str,
    get_index,
) -> bool:
    """Check sidecar map, root folder, platform folder, and creator subfolders for item presence."""
    if get_archived_file_path(abs_out, platform, item_id):
        return True
    root_idx = get_index(abs_out)
    if root_idx is not None and check_disk_presence(abs_out, item_id=item_id, dir_index=root_idx):
        return True
    plat_dir = resolve_organized_dir(abs_out, platform, mode="by_platform")
    plat_idx = get_index(plat_dir)
    if plat_idx is not None and check_disk_presence(plat_dir, item_id=item_id, dir_index=plat_idx):
        return True
    if os.path.isdir(plat_dir):
        try:
            with os.scandir(plat_dir) as creator_entries:
                for c_entry in creator_entries:
                    if c_entry.is_dir():
                        c_idx = get_index(c_entry.path)
                        if c_idx is not None and check_disk_presence(c_entry.path, item_id=item_id, dir_index=c_idx):
                            return True
        except OSError:
            pass
    return False


def list_recent_history(output_dir: str, limit: int = 50) -> list[dict[str, Any]]:
    """Read .download_history.txt newest-first and verify disk presence via DirectoryIndex."""
    if not output_dir:
        return []
    abs_out = os.path.abspath(output_dir)
    archive_path = os.path.join(abs_out, HISTORY_FILE)
    if not os.path.isfile(archive_path):
        return []

    try:
        with open(archive_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = [line.strip() for line in f if line.strip()]
    except OSError:
        return []

    dir_indexes: dict[str, DirectoryIndex] = {}

    def _get_index(target_dir: str) -> DirectoryIndex | None:
        if not os.path.isdir(target_dir):
            return None
        if target_dir not in dir_indexes:
            dir_indexes[target_dir] = DirectoryIndex(target_dir)
        return dir_indexes[target_dir]

    results: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for line in reversed(lines):
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            platform, item_id = parts[0].strip(), parts[1].strip()
        else:
            platform, item_id = "media", parts[0].strip()
        if not item_id or (platform, item_id) in seen:
            continue
        seen.add((platform, item_id))
        results.append({
            "platform": platform,
            "item_id": item_id,
            "on_disk": _is_item_present_in_archive_tree(abs_out, platform, item_id, _get_index),
        })
        if len(results) >= limit:
            break

    return results


def list_failed_urls(output_dir: str) -> list[str]:
    """Collect deduplicated failed URLs from failed_urls.txt across candidate directories."""
    if not output_dir:
        return []
    urls: list[str] = []
    seen: set[str] = set()
    for c_dir in sorted(_candidate_failed_url_dirs(output_dir)):
        failed_path = os.path.join(c_dir, "failed_urls.txt")
        if not os.path.isfile(failed_path):
            continue
        try:
            with open(failed_path, "r", encoding="utf-8", errors="ignore") as f:
                for raw in f:
                    clean = raw.strip()
                    if clean and not clean.startswith("#") and clean not in seen:
                        seen.add(clean)
                        urls.append(clean)
        except OSError:
            continue
    return urls


def filter_history_entries(
    entries: list[dict[str, Any]],
    platform: str | None = None,
    status: str | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    """Filter history entry dicts by platform, disk status ('on_disk'/'missing'), and keyword query."""
    plat_f = (platform or "").strip().lower()
    st_f = (status or "").strip().lower()
    q_f = (query or "").strip().lower()

    out: list[dict[str, Any]] = []
    for entry in entries:
        e_plat = str(entry.get("platform") or "").strip().lower()
        e_id = str(entry.get("item_id") or "").strip().lower()
        on_disk = bool(entry.get("on_disk", False))
        if plat_f and plat_f != "all" and e_plat != plat_f:
            continue
        if st_f == "on_disk" and not on_disk:
            continue
        if st_f == "missing" and on_disk:
            continue
        if q_f and q_f not in e_id and q_f not in e_plat:
            continue
        out.append(entry)
    return out


def prune_missing_history(output_dir: str) -> int:
    """Atomically remove entries from .download_history.txt whose files are missing from disk."""
    if not output_dir:
        return 0
    abs_out = os.path.abspath(output_dir)
    archive_path = os.path.join(abs_out, HISTORY_FILE)
    if not os.path.isfile(archive_path):
        return 0
    try:
        with open(archive_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = [line.strip() for line in f if line.strip()]
    except OSError:
        return 0

    dir_indexes: dict[str, DirectoryIndex] = {}

    def _get_index(target_dir: str) -> DirectoryIndex | None:
        if not os.path.isdir(target_dir):
            return None
        if target_dir not in dir_indexes:
            dir_indexes[target_dir] = DirectoryIndex(target_dir)
        return dir_indexes[target_dir]

    kept: list[str] = []
    removed = 0
    for line in lines:
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            platform, item_id = parts[0].strip(), parts[1].strip()
        else:
            platform, item_id = "media", parts[0].strip()
        if item_id and _is_item_present_in_archive_tree(abs_out, platform, item_id, _get_index):
            kept.append(line)
        else:
            removed += 1

    if removed == 0:
        return 0

    fd, tmp_path = tempfile.mkstemp(dir=abs_out, prefix=".hist_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if kept:
                f.write("\n".join(kept) + "\n")
        os.replace(tmp_path, archive_path)
    except OSError:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return 0
    return removed


def clear_failed_urls(output_dir: str) -> int:
    """Clear failed_urls.txt across candidate directories and remove .failed_reasons.json."""
    if not output_dir:
        return 0
    seen: set[str] = set()
    for c_dir in _candidate_failed_url_dirs(output_dir):
        failed_path = os.path.join(c_dir, "failed_urls.txt")
        if not os.path.isfile(failed_path):
            continue
        try:
            with open(failed_path, "r", encoding="utf-8", errors="ignore") as f:
                for raw in f:
                    clean = raw.strip()
                    if clean and not clean.startswith("#"):
                        seen.add(clean)
            os.remove(failed_path)
        except OSError:
            continue
    reasons_path = os.path.join(os.path.abspath(output_dir), FAILED_REASONS_FILE)
    if os.path.isfile(reasons_path):
        try:
            os.remove(reasons_path)
        except OSError:
            pass
    return len(seen)
