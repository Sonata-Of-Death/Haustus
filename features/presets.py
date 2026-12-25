"""Interactive Download Presets manager, CLI listing, and selector helpers."""
from rich.table import Table

from core.constants import A7_BRASS, A7_DANGER, A7_MUTED, A7_OK, A7_SIGNAL, A7_TEXT, assign_menu_hotkey
from core.presets import DownloadPreset, PresetManager
from ui.components import ask_input, interactive_confirm, interactive_select, pause_prompt
from ui.theme import BOX_STYLES, clear_terminal, console


def _format_preset_target(p: DownloadPreset) -> str:
    if p.mode == "audio":
        return f"Audio {p.audio_format.upper()} @ {p.audio_quality}"
    return f"Video {'Best' if p.video_quality == 'best' else p.video_quality + 'p'}"


def _format_preset_flags(p: DownloadPreset) -> str:
    flags: list[str] = []
    if p.embed_metadata:
        flags.append("Meta")
    if p.subtitles:
        flags.append("Subs")
    if p.split_chapters:
        flags.append("Chapters")
    if p.normalize:
        flags.append("Norm")
    if p.sponsorblock and p.sponsorblock != "disabled":
        flags.append(f"SB:{p.sponsorblock}")
    if p.workers > 1:
        flags.append(f"{p.workers}w")
    return ", ".join(flags) if flags else "Raw"


def print_presets_table(mgr: PresetManager | None = None) -> None:
    """Display all built-in and custom download presets in a Rich table."""
    manager = mgr or PresetManager()
    presets = manager.list_all(include_builtin=True)
    tbl = Table(
        title=f"[bold {A7_SIGNAL}]DOWNLOAD PRESETS ({len(presets)})[/bold {A7_SIGNAL}]",
        box=BOX_STYLES["normal"],
        border_style=A7_SIGNAL,
        header_style=f"bold {A7_BRASS}",
        expand=True,
    )
    tbl.add_column("ID", width=16, style=f"bold {A7_SIGNAL}")
    tbl.add_column("Name", width=18, style=f"bold {A7_TEXT}")
    tbl.add_column("Target", width=18, style=f"{A7_BRASS}")
    tbl.add_column("Options", ratio=1, style=f"{A7_TEXT}")
    tbl.add_column("Type", width=9, style=f"dim {A7_MUTED}")
    for p in presets:
        tbl.add_row(
            p.id,
            p.name,
            _format_preset_target(p),
            _format_preset_flags(p),
            "Built-in" if p.builtin else "Custom",
        )
    console.print()
    console.print(tbl)
    console.print()


def choose_preset_interactive(mgr: PresetManager | None = None, title: str = "SELECT DOWNLOAD PRESET") -> DownloadPreset | None:
    """Prompt user to pick one preset; returns None on cancel."""
    manager = mgr or PresetManager()
    presets = manager.list_all(include_builtin=True)
    opts = [
        {
            "key": assign_menu_hotkey(i),
            "title": f"{p.name} ({_format_preset_target(p)})",
            "desc": f"{p.description or _format_preset_flags(p)} [{'Built-in' if p.builtin else 'Custom'}]",
            "value": p.id,
        }
        for i, p in enumerate(presets, 1)
    ]
    opts.append({"key": "0", "title": "[BACK] Cancel", "desc": "Keep current settings", "value": "cancel"})
    pick = interactive_select(title, opts, default_index=0, border_style=A7_SIGNAL, breadcrumb="Presets  >  Select")
    if pick in ("cancel", "0", None):
        return None
    return manager.find(str(pick))


def _prompt_create_preset(mgr: PresetManager) -> None:
    name = ask_input("[bold cyan]Preset name[/bold cyan]")
    if not name or not name.strip():
        return
    desc = ask_input("[bold cyan]Short description (optional)[/bold cyan]") or ""
    mode = interactive_select(
        "PRESET MODE",
        [
            {"key": "1", "title": "Video", "desc": "Download video with merged audio", "value": "video"},
            {"key": "2", "title": "Audio", "desc": "Extract audio only", "value": "audio"},
        ],
        default_index=0,
        border_style=A7_SIGNAL,
    )
    if mode not in ("video", "audio"):
        return

    v_qual = "best"
    a_fmt = "mp3"
    a_qual = "192"
    if mode == "video":
        v_pick = interactive_select(
            "VIDEO QUALITY",
            [
                {"key": "1", "title": "Best Available", "desc": "Maximum source quality", "value": "best"},
                {"key": "2", "title": "2160p (4K)", "desc": "Cap at 4K", "value": "2160"},
                {"key": "3", "title": "1080p (Full HD)", "desc": "Cap at 1080p", "value": "1080"},
                {"key": "4", "title": "720p (HD)", "desc": "Cap at 720p", "value": "720"},
                {"key": "5", "title": "480p (SD)", "desc": "Compact file size", "value": "480"},
            ],
            default_index=0,
            border_style=A7_SIGNAL,
        )
        if v_pick:
            v_qual = str(v_pick)
    else:
        af_pick = interactive_select(
            "AUDIO FORMAT",
            [
                {"key": "1", "title": "MP3", "desc": "Universal", "value": "mp3"},
                {"key": "2", "title": "M4A", "desc": "AAC", "value": "m4a"},
                {"key": "3", "title": "FLAC", "desc": "Lossless", "value": "flac"},
                {"key": "4", "title": "OPUS", "desc": "Efficient", "value": "opus"},
                {"key": "5", "title": "WAV", "desc": "Uncompressed", "value": "wav"},
            ],
            default_index=0,
            border_style=A7_SIGNAL,
        )
        if af_pick:
            a_fmt = str(af_pick)
        if a_fmt not in ("flac", "wav"):
            aq_pick = ask_input("[bold cyan]Audio bitrate (320/256/192/128/64/best)[/bold cyan]", default="192")
            if aq_pick and aq_pick.strip():
                a_qual = aq_pick.strip()
        else:
            a_qual = "best"

    out_dir = ask_input("[bold cyan]Custom output directory (optional, leave empty for default)[/bold cyan]")
    tpl = ask_input("[bold cyan]Custom filename template (optional, e.g. [Date] - [Title])[/bold cyan]")
    sb = interactive_select(
        "SPONSORBLOCK MODE",
        [
            {"key": "1", "title": "Disabled", "desc": "Keep all segments", "value": "disabled"},
            {"key": "2", "title": "Sponsors Only", "desc": "Skip sponsor segments", "value": "sponsors_only"},
            {"key": "3", "title": "All Non-Music", "desc": "Skip sponsor/intro/outro/selfpromo", "value": "all_non_music"},
        ],
        default_index=0,
        border_style=A7_SIGNAL,
    )
    workers_raw = ask_input("[bold cyan]Concurrent workers (1-8)[/bold cyan]", default="1")
    workers = int(workers_raw) if (workers_raw and workers_raw.strip().isdigit()) else 1

    embed_meta = interactive_confirm("Embed metadata & cover art?", default=True)
    subtitles = interactive_confirm("Download & embed subtitles?", default=False)
    split_chapters = interactive_confirm("Split video/audio into chapters?", default=False)
    normalize = interactive_confirm("Apply EBU R128 loudness normalization?", default=False)

    created = mgr.create(
        name=name.strip(),
        description=desc,
        mode=mode,
        video_quality=v_qual,
        audio_format=a_fmt,
        audio_quality=a_qual,
        output_dir=out_dir.strip() if out_dir and out_dir.strip() else None,
        filename_template=tpl.strip() if tpl and tpl.strip() else None,
        sponsorblock=str(sb) if sb in ("disabled", "sponsors_only", "all_non_music") else None,
        embed_metadata=embed_meta,
        subtitles=subtitles,
        split_chapters=split_chapters,
        normalize=normalize,
        workers=workers,
    )
    console.print(f"[bold {A7_OK}][OK] Saved preset '{created.name}' (id={created.id}).[/bold {A7_OK}]")
    pause_prompt("Press [Enter] to continue...")


def run_presets_menu(mgr: PresetManager | None = None) -> None:
    """Interactive Download Presets manager."""
    manager = mgr or PresetManager()
    while True:
        clear_terminal()
        print_presets_table(manager)
        custom_presets = manager.list_all(include_builtin=False)
        opts = [
            {"key": "1", "title": "Create Custom Preset", "desc": "Save a reusable bundle of quality, naming, and media flags", "value": "create"},
            {"key": "2", "title": f"Delete Custom Preset ({len(custom_presets)})", "desc": "Remove a user-created preset (built-ins are protected)", "value": "delete"},
            {"key": "0", "title": "[BACK] Return to Main Menu", "desc": "Go back", "value": "back"},
        ]
        pick = interactive_select("DOWNLOAD PRESETS", opts, default_index=0, border_style=A7_SIGNAL, breadcrumb="Tools  >  Presets")
        if pick in ("back", "cancel", "0", None):
            break
        if pick == "create":
            _prompt_create_preset(manager)
        elif pick == "delete":
            if not custom_presets:
                console.print(f"[{A7_MUTED}][INFO] No custom presets to delete.[/{A7_MUTED}]")
                pause_prompt("Press [Enter] to continue...")
                continue
            d_opts = [
                {"key": assign_menu_hotkey(i), "title": p.name, "desc": _format_preset_target(p), "value": p.id}
                for i, p in enumerate(custom_presets, 1)
            ]
            d_opts.append({"key": "0", "title": "[BACK] Cancel", "desc": "Cancel", "value": "cancel"})
            chosen = interactive_select("DELETE CUSTOM PRESET", d_opts, default_index=0, border_style=A7_DANGER)
            if chosen not in ("cancel", "0", None) and interactive_confirm(f"Delete preset '{chosen}'?", default=False):
                try:
                    manager.delete(str(chosen))
                    console.print(f"[bold {A7_OK}][OK] Deleted preset '{chosen}'.[/bold {A7_OK}]")
                except ValueError as exc:
                    console.print(f"[bold {A7_DANGER}][-] {exc}[/bold {A7_DANGER}]")
                pause_prompt("Press [Enter] to continue...")
