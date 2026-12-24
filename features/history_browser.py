"""Interactive Download History Browser and one-click Retry Failed workflow."""
import os
import subprocess
import sys

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from core.archive import list_failed_urls, list_recent_history, load_failed_reasons
from core.constants import A7_BRASS, A7_DANGER, A7_MUTED, A7_OK, A7_SIGNAL, A7_TEXT
from core.instances import config_mgr
from core.logging_utils import get_logger
from features.downloader import download_urls
from ui.components import interactive_select, pause_prompt
from ui.theme import BOX_STYLES, clear_terminal, console

logger = get_logger(__name__)


def _open_folder(folder_path: str) -> None:
    """Open output folder in the OS file explorer."""
    abs_path = os.path.abspath(folder_path)
    os.makedirs(abs_path, exist_ok=True)
    try:
        if os.name == "nt":
            os.startfile(abs_path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", abs_path])
        else:
            subprocess.Popen(["xdg-open", abs_path])
    except Exception as exc:
        console.print(f"[yellow][!] Could not open folder: {exc}[/yellow]")


def retry_failed_downloads(
    output_dir: str | None = None,
    mode: str = "video",
    video_quality: str = "best",
    audio_format: str = "mp3",
    audio_quality: str = "192",
    delay: float = 2.0,
    use_aria2: bool = False,
    normalize: bool = False,
    transcode: bool = False,
    proxy: str | None = None,
    cookie_file: str | None = None,
    embed_metadata: bool | None = None,
    sponsorblock: str | None = None,
    dry_run: bool = False,
) -> tuple[int, int, int]:
    """Retry all deduplicated URLs recorded in failed_urls.txt."""
    target_dir = output_dir or config_mgr.get_default_output_dir()
    failed = list_failed_urls(target_dir)
    logger.debug("Retry-failed check in %s found %d URL(s)", target_dir, len(failed))
    if not failed:
        console.print(f"[bold {A7_OK}][INFO] No failed URLs found in failed_urls.txt ({target_dir}).[/bold {A7_OK}]")
        return (0, 0, 0)

    console.print(f"[bold {A7_SIGNAL}][*] Retrying {len(failed)} failed URL(s)...[/bold {A7_SIGNAL}]")
    return download_urls(
        failed,
        output_dir=target_dir,
        cookie_file=cookie_file,
        mode=mode,
        video_quality=video_quality,
        audio_format=audio_format,
        audio_quality=audio_quality,
        delay=delay,
        use_aria2=use_aria2,
        normalize=normalize,
        transcode=transcode,
        proxy=proxy,
        embed_metadata=embed_metadata,
        is_bulk=True,
        sponsorblock=sponsorblock,
        dry_run=dry_run,
    )


def _render_history_overview(output_dir: str, recent: list[dict], failed: list[str]) -> None:
    """Render recent history table and failed URLs summary panel."""
    hist_table = Table(
        title=f"[bold {A7_SIGNAL}]RECENT DOWNLOAD HISTORY (LATEST {len(recent)})[/bold {A7_SIGNAL}]",
        box=BOX_STYLES["normal"],
        border_style=A7_SIGNAL,
        header_style=f"bold {A7_BRASS}",
        expand=True,
    )
    hist_table.add_column("#", width=4, style=f"dim {A7_MUTED}")
    hist_table.add_column("Platform", width=14, style=f"bold {A7_BRASS}")
    hist_table.add_column("Item ID", ratio=1, style=f"{A7_TEXT}")
    hist_table.add_column("Disk Status", width=12)

    if not recent:
        hist_table.add_row("-", "-", "No history entries found in .download_history.txt", "-")
    else:
        for idx, entry in enumerate(recent[:25], 1):
            st = Text("[ON DISK]", style=f"bold {A7_OK}") if entry["on_disk"] else Text("[MISSING]", style=f"bold {A7_DANGER}")
            hist_table.add_row(str(idx), entry["platform"].title(), entry["item_id"], st)

    fail_style = f"bold {A7_DANGER}" if failed else f"bold {A7_OK}"
    fail_reasons = load_failed_reasons(output_dir) if failed else {}
    summary_lines: list[tuple[str, str]] = [
        ("Output Folder: ", f"dim {A7_MUTED}"),
        (f"{os.path.abspath(output_dir)}\n", f"bold {A7_TEXT}"),
        ("Failed URLs Queued (failed_urls.txt): ", f"dim {A7_MUTED}"),
        (str(len(failed)), fail_style),
    ]
    if fail_reasons:
        summary_lines.append(("\nRecent Failure Reasons:\n", f"dim {A7_MUTED}"))
        for f_url in failed[:5]:
            meta = fail_reasons.get(f_url) or {}
            code = meta.get("code") or "UNKNOWN"
            detail = meta.get("detail") or "Download failed"
            short_u = f_url if len(f_url) <= 44 else f_url[:41] + "..."
            summary_lines.append((f"  [{code}] ", f"bold {A7_DANGER}"))
            summary_lines.append((f"{detail} ({short_u})\n", f"{A7_TEXT}"))

    summary_panel = Panel(
        Text.assemble(*summary_lines),
        title="ARCHIVE & RETRY STATUS",
        title_align="left",
        box=BOX_STYLES["normal"],
        border_style=A7_SIGNAL,
    )

    console.print(summary_panel)
    console.print(hist_table)


def run_history_browser_menu() -> None:
    """Display interactive Download History Browser and one-click Retry Failed action."""
    while True:
        clear_terminal()
        out_dir = config_mgr.get_default_output_dir()
        recent = list_recent_history(out_dir, limit=50)
        failed = list_failed_urls(out_dir)

        _render_history_overview(out_dir, recent, failed)

        opts = [
            {
                "key": "1",
                "title": f"Retry All Failed URLs ({len(failed)})",
                "desc": "Re-run failed_urls.txt items through download_urls()",
                "value": "retry",
            },
            {
                "key": "2",
                "title": "Open Output Folder",
                "desc": f"Open {out_dir} in file explorer",
                "value": "open",
            },
            {
                "key": "3",
                "title": "Refresh History",
                "desc": "Re-scan .download_history.txt and failed_urls.txt",
                "value": "refresh",
            },
            {
                "key": "0",
                "title": "[BACK] Return to Main Menu",
                "desc": "Go back",
                "value": "back",
            },
        ]
        pick = interactive_select(
            "HISTORY & RETRY FAILED",
            opts,
            default_index=0,
            border_style=A7_SIGNAL,
            breadcrumb="Library  >  History & Retry Failed",
        )
        if pick in ("back", "cancel", "0", None):
            break
        if pick == "retry":
            if not failed:
                console.print(f"[bold {A7_OK}][INFO] No failed URLs to retry.[/bold {A7_OK}]")
                pause_prompt("Press [Enter] to continue...")
            else:
                mode = config_mgr.get_default_mode() or "video"
                v_qual = config_mgr.get_default_video_quality() or "best"
                a_fmt = config_mgr.get_default_audio_format() or "mp3"
                a_qual = config_mgr.get_default_audio_quality() or "192"
                retry_failed_downloads(
                    output_dir=out_dir,
                    mode=mode,
                    video_quality=v_qual,
                    audio_format=a_fmt,
                    audio_quality=a_qual,
                )
                pause_prompt("Press [Enter] to continue...")
        elif pick == "open":
            _open_folder(out_dir)
