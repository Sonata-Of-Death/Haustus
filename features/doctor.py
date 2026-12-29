"""Interactive System Doctor and sanitized ZIP support bundle exporter."""
import os
import subprocess
import sys

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from core.constants import A7_BRASS, A7_DANGER, A7_MUTED, A7_OK, A7_SIGNAL, A7_TEXT
from core.doctor import export_doctor_bundle
from core.instances import config_mgr
from ui.components import ask_input, interactive_select, pause_prompt
from ui.theme import BOX_STYLES, clear_terminal, console


def _open_bundle_folder(zip_path: str) -> None:
    """Open the directory containing the generated doctor ZIP bundle."""
    folder = os.path.dirname(os.path.abspath(zip_path))
    os.makedirs(folder, exist_ok=True)
    try:
        if sys.platform == "win32":
            os.startfile(folder)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])
    except Exception as exc:
        console.print(f"[yellow][!] Could not open folder: {exc}[/yellow]")


def print_doctor_report(diag: dict, zip_path: str | None = None) -> None:
    """Print system diagnostics in a formatted Rich table and show the exported ZIP path."""
    table = Table(
        title=f"[bold {A7_SIGNAL}]HAUSTUS SYSTEM DIAGNOSTICS[/bold {A7_SIGNAL}]",
        box=BOX_STYLES["normal"],
        border_style=A7_SIGNAL,
        header_style=f"bold {A7_BRASS}",
    )
    table.add_column("Check", style=f"bold {A7_TEXT}", width=24)
    table.add_column("Status / Value", style=f"{A7_TEXT}")

    ff_status = (
        f"[bold {A7_OK}][OK][/bold {A7_OK}] {diag['ffmpeg_path']}"
        if diag.get("ffmpeg_ok")
        else f"[bold {A7_DANGER}][MISSING][/bold {A7_DANGER}] Not found"
    )
    aria_status = (
        f"[bold {A7_OK}][OK][/bold {A7_OK}] Available"
        if diag.get("aria2c_available")
        else f"[{A7_MUTED}][OPTIONAL] Not found in PATH[/{A7_MUTED}]"
    )
    mut_status = (
        f"[bold {A7_OK}][OK][/bold {A7_OK}] Available"
        if diag.get("mutagen_available")
        else f"[bold {A7_DANGER}][MISSING][/bold {A7_DANGER}] Not installed"
    )
    clip_status = (
        f"[bold {A7_OK}][OK][/bold {A7_OK}] {diag.get('clipboard_backend', 'Available')}"
        if diag.get("clipboard_ok")
        else f"[{A7_MUTED}][UNAVAILABLE] {diag.get('clipboard_backend', 'Unsupported')}[/{A7_MUTED}]"
    )
    write_tag = (
        f"[bold {A7_OK}][WRITABLE][/bold {A7_OK}]"
        if diag.get("output_dir_writable")
        else f"[bold {A7_DANGER}][NOT WRITABLE][/bold {A7_DANGER}]"
    )
    plats = diag.get("configured_platforms") or []
    plats_str = ", ".join(plats) if plats else "None (Public mode)"

    table.add_row("Haustus Version", str(diag.get("haustus_version") or "-"))
    table.add_row("OS", str(diag.get("os") or "-"))
    table.add_row("Python Version", str(diag.get("python_version") or "-"))
    table.add_row("yt-dlp Version", str(diag.get("yt_dlp_version") or "Not installed"))
    table.add_row("FFmpeg", ff_status)
    table.add_row("aria2c", aria_status)
    table.add_row("Mutagen", mut_status)
    table.add_row("Clipboard", clip_status)
    table.add_row("Output Directory", f"{diag.get('output_dir')} {write_tag}")
    table.add_row("State Directory", str(diag.get("state_dir") or "-"))
    table.add_row("Log File", str(diag.get("log_file") or "-"))
    table.add_row("Configured Platforms", plats_str)

    console.print()
    console.print(table)
    if zip_path:
        size_kb = max(1, os.path.getsize(zip_path) // 1024) if os.path.isfile(zip_path) else 0
        body = Text.assemble(
            ("Saved ZIP: ", f"dim {A7_MUTED}"),
            (f"{zip_path} ({size_kb} KB)\n", f"bold {A7_OK}"),
            ("Privacy:   ", f"dim {A7_MUTED}"),
            ("Cookies, session tokens, auth headers, and proxy passwords are automatically redacted.\n", f"{A7_TEXT}"),
            ("Contents:  ", f"dim {A7_MUTED}"),
            ("summary.txt, diagnostics.json, config_sanitized.json, logs/, failed_reasons.json", f"{A7_BRASS}"),
        )
        console.print(
            Panel(
                body,
                title="SUPPORT BUNDLE (.ZIP)",
                title_align="left",
                box=BOX_STYLES["normal"],
                border_style=A7_OK,
                padding=(0, 1),
            )
        )
    console.print()


def run_doctor_menu() -> None:
    """Interactive menu exporting a sanitized Haustus Doctor ZIP support bundle."""
    clear_terminal()
    zip_path, diag = export_doctor_bundle(config_mgr)
    while True:
        clear_terminal()
        print_doctor_report(diag, zip_path=zip_path)
        pick = interactive_select(
            "SYSTEM DOCTOR & BUG REPORT",
            [
                {"key": "1", "title": "Open Bundle Folder", "desc": f"Show {os.path.basename(zip_path)} in file explorer", "value": "open"},
                {"key": "2", "title": "Export to Custom Folder", "desc": "Save a fresh sanitized .zip report to another directory", "value": "custom"},
                {"key": "0", "title": "[BACK] Return to Main Menu", "desc": "Go back", "value": "back"},
            ],
            default_index=0,
            border_style=A7_SIGNAL,
            breadcrumb="System  >  Doctor & Bug Report",
        )
        if pick in ("back", "cancel", "0", None):
            break
        if pick == "open":
            _open_bundle_folder(zip_path)
        elif pick == "custom":
            raw_dest = ask_input("[bold cyan]Enter destination folder or .zip path[/bold cyan]")
            if raw_dest and raw_dest.strip():
                try:
                    zip_path, diag = export_doctor_bundle(config_mgr, output_path=raw_dest.strip())
                    console.print(f"[bold {A7_OK}][OK] Exported support bundle: {zip_path}[/bold {A7_OK}]")
                except OSError as exc:
                    console.print(f"[bold {A7_DANGER}][-] Failed to export bundle: {exc}[/bold {A7_DANGER}]")
                pause_prompt("Press [Enter] to continue...")
