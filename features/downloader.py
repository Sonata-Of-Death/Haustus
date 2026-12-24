"""Batch download pipeline and progress orchestrator facade."""
from core.archive import add_to_archive, check_disk_presence
from features.download_pipeline import (
    detect_url_platform as _detect_url_platform,
)
from features.download_pipeline import (
    download_urls,
)
from features.download_pipeline import (
    resolve_ydl_outtmpl as _resolve_ydl_outtmpl,
)
from features.download_pipeline import (
    run_dry_run_preview as _run_dry_run_preview,
)
from ui.theme import print_summary_table

__all__ = [
    "_detect_url_platform",
    "_resolve_ydl_outtmpl",
    "_run_dry_run_preview",
    "add_to_archive",
    "check_disk_presence",
    "download_urls",
    "print_summary_table",
]
