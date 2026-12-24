"""Dry-run batch preview table without network or disk writes."""
import os

from rich.table import Table

from core.archive import (
    _PLATFORM_FOLDER_NAMES,
    HISTORY_FILE,
    DirectoryIndex,
    extract_url_item_id,
    get_archive_set,
    is_archived,
    resolve_organized_dir,
)
from core.constants import A7_BRASS, A7_OK, A7_SIGNAL, A7_TEXT
from core.instances import config_mgr
from core.logging_utils import get_logger
from features.download_pipeline.cookie_policy import detect_url_platform
from ui.theme import BOX_STYLES, console

logger = get_logger(__name__)


def run_dry_run_preview(
    cleaned_urls: list[str],
    output_dir: str,
    mode: str,
    use_archive: bool | None,
    initial_skipped: int,
) -> tuple[int, int, int]:
    """Preview archive status and pending counts by platform without network or disk writes."""
    abs_output_dir = os.path.abspath(output_dir)
    archive_path = os.path.join(abs_output_dir, HISTORY_FILE)
    archive_set = get_archive_set(archive_path) if use_archive is not False else set()
    organize_mode = config_mgr.get_organize_mode()
    dir_indexes: dict[str, DirectoryIndex] = {}

    def _get_index(target_dir: str) -> DirectoryIndex | None:
        if not os.path.isdir(target_dir):
            return None
        if target_dir not in dir_indexes:
            dir_indexes[target_dir] = DirectoryIndex(target_dir)
        return dir_indexes[target_dir]

    stats: dict[str, dict[str, int]] = {}
    archived_count = 0

    for u in cleaned_urls:
        ext_plat, iid = extract_url_item_id(u)
        plat_id = ext_plat or detect_url_platform(u)
        plat_display = _PLATFORM_FOLDER_NAMES.get(plat_id, "Generic" if plat_id == "generic" else plat_id.title())
        bucket = stats.setdefault(plat_display, {"archived": 0, "pending": 0})

        already = False
        if archive_set and iid:
            candidate_dirs = [abs_output_dir]
            if organize_mode != "flat":
                plat_dir = resolve_organized_dir(abs_output_dir, plat_id, mode="by_platform")
                if plat_dir not in candidate_dirs:
                    candidate_dirs.append(plat_dir)
            for c_dir in candidate_dirs:
                c_idx = _get_index(c_dir)
                if c_idx is not None and is_archived(
                    archive_set,
                    iid,
                    plat_id,
                    output_dir=c_dir,
                    mode=mode,
                    prompt_missing=False,
                    dir_index=c_idx,
                ):
                    already = True
                    break

        if already:
            bucket["archived"] += 1
            archived_count += 1
        else:
            bucket["pending"] += 1

    total_urls = len(cleaned_urls)
    pending_total = total_urls - archived_count
    skipped_total = initial_skipped + archived_count

    table = Table(
        title=f"[bold {A7_SIGNAL}]DRY-RUN BATCH PREVIEW[/bold {A7_SIGNAL}]",
        box=BOX_STYLES["normal"],
        border_style=A7_SIGNAL,
        header_style=f"bold {A7_BRASS}",
    )
    table.add_column("Platform", style=f"bold {A7_TEXT}")
    table.add_column("Archived (Disk)", justify="right", style=f"bold {A7_OK}")
    table.add_column("Pending", justify="right", style=f"bold {A7_SIGNAL}")
    table.add_column("Total", justify="right", style=f"{A7_TEXT}")

    for plat_name in sorted(stats.keys()):
        row = stats[plat_name]
        row_total = row["archived"] + row["pending"]
        table.add_row(plat_name, str(row["archived"]), str(row["pending"]), str(row_total))

    table.add_section()
    table.add_row("TOTAL", str(archived_count), str(pending_total), str(total_urls))

    console.print()
    console.print(f"[dim][DRY-RUN] Destination:[/dim] [bold white]{abs_output_dir}[/bold white]")
    console.print(table)
    console.print(
        f"[bold {A7_OK}][DRY-RUN] Total: {total_urls} | Already Archived: {archived_count} | Pending: {pending_total} (0 downloads performed)[/bold {A7_OK}]"
    )
    console.print()
    logger.debug(
        "Dry-run preview completed: total=%d archived=%d pending=%d output_dir=%s",
        total_urls,
        archived_count,
        pending_total,
        abs_output_dir,
    )
    return (0, skipped_total, 0)
