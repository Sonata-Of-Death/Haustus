"""Archive lookup policy, missing-file session decisions, and user prompts."""
import os
import sys

from core.archive_store.disk import DirectoryIndex, check_disk_presence
from core.archive_store.ledger import get_archived_file_path
from core.instances import config_mgr
from core.ui_bridge import emit, select_option

_ARCHIVE_PLATFORMS = (
    "instagram",
    "tiktok",
    "youtube",
    "x",
    "twitter",
    "soundcloud",
    "reddit",
    "facebook",
    "pinterest",
    "twitch",
    "threads",
    "spotify",
)

_missing_file_session_decision: str | None = None
_missing_file_decisions: dict[str, str] = {}


def _get_session_decision() -> str | None:
    core_arch = sys.modules.get("core.archive")
    if core_arch is not None:
        facade_val = getattr(core_arch, "_missing_file_session_decision", None)
        if facade_val is not None:
            return str(facade_val)
    return _missing_file_session_decision


def _set_session_decision(val: str | None) -> None:
    global _missing_file_session_decision
    _missing_file_session_decision = val
    core_arch = sys.modules.get("core.archive")
    if core_arch is not None:
        setattr(core_arch, "_missing_file_session_decision", val)


def _is_key_in_archive(archive_set: set[str], item_id: str, platform: str) -> bool:
    if item_id in archive_set or f"{platform} {item_id}" in archive_set:
        return True
    return any(f"{plat} {item_id}" in archive_set for plat in _ARCHIVE_PLATFORMS)


def _resolve_missing_file_decision(item_id: str, platform: str, output_dir: str, title: str | None) -> bool:
    """Resolve whether a missing archived file should be treated as skipped (True) or re-downloaded (False)."""
    session_dec = _get_session_decision()
    if session_dec == "skip_all":
        return True
    if session_dec == "redownload_all":
        return False

    if item_id in _missing_file_decisions:
        return _missing_file_decisions[item_id] in ("skip", "skip_all")

    policy = config_mgr.get_archive_missing_policy()
    if policy == "skip":
        _missing_file_decisions[item_id] = "skip"
        emit(
            f"[bold yellow]  [!] [ARCHIVE] '{platform.title()} ID: {item_id}' found in history but missing from disk. "
            "Keeping deleted (skipped) per policy.[/bold yellow]"
        )
        return True
    if policy == "redownload":
        _missing_file_decisions[item_id] = "redownload"
        emit(
            f"[bold yellow]  [!] [ARCHIVE] '{platform.title()} ID: {item_id}' found in history but missing from disk. "
            "Re-downloading per policy.[/bold yellow]"
        )
        return False

    label = f"'{title}'" if title else f"ID: {item_id}"
    emit(f"[bold yellow][!] File missing from disk: {label} was previously downloaded but is missing from '{output_dir}'.[/bold yellow]")
    opts = [
        {"key": "1", "title": "Keep Deleted (Skip)", "desc": "Do not download again; preserve history archive", "value": "skip"},
        {"key": "2", "title": "Re-download Media", "desc": "Download file again to restore it to disk", "value": "redownload"},
        {"key": "3", "title": "Skip All Missing (This Session)", "desc": "Skip all deleted files encountered during this run", "value": "skip_all"},
        {"key": "4", "title": "Re-download All Missing (This Session)", "desc": "Re-download all deleted files encountered during this run", "value": "redownload_all"},
    ]
    choice = select_option(
        "MISSING ARCHIVED FILE ACTION",
        opts,
        default_index=0,
        border_style="yellow",
        default_value="skip",
    )
    if choice in ("skip_all", "redownload_all"):
        _set_session_decision(choice)
    _missing_file_decisions[item_id] = choice
    return choice in ("skip", "skip_all")


def is_archived(
    archive_set: set[str],
    item_id: str,
    platform: str = "media",
    output_dir: str | None = None,
    title: str | None = None,
    prompt_missing: bool = True,
    mode: str | None = None,
    dir_index: DirectoryIndex | None = None,
) -> bool:
    """Check if item is recorded in history and exists on disk."""
    if not item_id or not archive_set:
        return False
    if not _is_key_in_archive(archive_set, item_id, platform):
        return False

    if output_dir and os.path.isdir(output_dir):
        if get_archived_file_path(output_dir, platform, item_id):
            return True
        if check_disk_presence(output_dir, item_id, mode=mode, title=title, dir_index=dir_index):
            return True
        if mode and check_disk_presence(output_dir, item_id, mode=None, title=title, dir_index=dir_index):
            return False
        if not prompt_missing:
            return False
        return _resolve_missing_file_decision(item_id, platform, output_dir, title)

    return True


def reset_missing_decision_cache() -> None:
    """Reset session cache for missing file decisions at the start of a download task."""
    global _missing_file_decisions
    _set_session_decision(None)
    _missing_file_decisions = {}
    core_arch = sys.modules.get("core.archive")
    if core_arch is not None:
        setattr(core_arch, "_missing_file_decisions", {})


def resolve_archive_policy(is_bulk: bool = False) -> bool:
    """Determine if archive check should run for task."""
    if is_bulk:
        mode = config_mgr.get_archive_bulk_mode()
        if mode == "always":
            return True
        if mode == "disabled":
            return False
        opts = [
            {"key": "1", "title": "Yes - Use Download History Archive [Recommended]", "desc": "Skip items already downloaded in previous sessions", "value": "yes"},
            {"key": "2", "title": "No - Ignore Archive History", "desc": "Download everything without skipping previous items", "value": "no"},
        ]
        res = select_option("USE DOWNLOAD HISTORY ARCHIVE?", opts, default_index=0, border_style="cyan", default_value="yes")
        return res == "yes"

    mode = config_mgr.get_archive_single_mode()
    if mode == "always":
        return True
    if mode == "disabled":
        return False
    opts = [
        {"key": "1", "title": "No - Download Directly (Ignore History) [Default]", "desc": "Process file even if downloaded previously", "value": "no"},
        {"key": "2", "title": "Yes - Check & Update History Archive", "desc": "Skip if already recorded in history", "value": "yes"},
    ]
    res = select_option("CHECK DOWNLOAD HISTORY ARCHIVE?", opts, default_index=0, border_style="cyan", default_value="no")
    return res == "yes"
