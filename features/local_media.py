"""Local Media Tools interactive suite powered by MediaMaestro and Mutagen."""
import os

from core.constants import A7_DANGER, A7_OK, A7_SIGNAL
from core.instances import media_maestro
from ui.components import MenuItem, ask_input, interactive_confirm, interactive_select, pause_prompt, select_menu
from ui.theme import clear_terminal, console


def _prompt_existing_file(prompt_label: str = "Enter input media file path") -> str | None:
    """Prompt for a local file path and validate it exists on disk."""
    raw = ask_input(f"[bold {A7_SIGNAL}]{prompt_label}[/bold {A7_SIGNAL}]")
    if not raw or not raw.strip():
        return None
    clean = os.path.abspath(raw.strip().strip('"').strip("'"))
    if not os.path.isfile(clean):
        console.print(f"[bold {A7_DANGER}][-] File not found: {clean}[/bold {A7_DANGER}]")
        pause_prompt("Press [Enter] to continue...")
        return None
    return clean


def _resolve_output_path(input_path: str, suffix: str, new_ext: str) -> str | None:
    """Resolve non-destructive output path alongside input or in a custom directory."""
    src_dir = os.path.dirname(input_path)
    stem = os.path.splitext(os.path.basename(input_path))[0]
    ext = new_ext.lstrip(".")
    default_out = os.path.join(src_dir, f"{stem}_{suffix}.{ext}")

    raw_dest = ask_input("[bold cyan]Output file or folder path[/bold cyan]", default=default_out)
    if raw_dest is None:
        return None
    chosen = os.path.abspath(raw_dest.strip().strip('"').strip("'")) if raw_dest.strip() else default_out
    if os.path.isdir(chosen):
        chosen = os.path.join(chosen, f"{stem}_{suffix}.{ext}")

    if os.path.normcase(chosen) == os.path.normcase(os.path.abspath(input_path)):
        if not interactive_confirm("Output matches original file. Overwrite original?", default=False):
            return None
    elif os.path.isfile(chosen):
        if not interactive_confirm(f"File '{os.path.basename(chosen)}' exists. Overwrite?", default=False):
            return None
    return chosen


def _report_result(ok: bool, output_path: str) -> None:
    """Display operation completion status."""
    if ok and os.path.isfile(output_path):
        size_mb = os.path.getsize(output_path) / (1024 * 1024)
        console.print(f"[bold {A7_OK}][OK] Saved: {output_path} ({size_mb:.2f} MB)[/bold {A7_OK}]")
    else:
        console.print(f"[bold {A7_DANGER}][-] Operation failed. Check input format and FFmpeg status.[/bold {A7_DANGER}]")
    pause_prompt("Press [Enter] to continue...")


def _tool_extract_audio() -> None:
    """Tool 1: Extract audio track from video."""
    src = _prompt_existing_file("Enter video file path to extract audio from")
    if not src:
        return
    fmt = interactive_select(
        "TARGET AUDIO FORMAT",
        [
            {"key": "1", "title": "MP3", "desc": "Universal compatibility", "value": "mp3"},
            {"key": "2", "title": "M4A (AAC)", "desc": "High efficiency AAC", "value": "m4a"},
            {"key": "3", "title": "FLAC", "desc": "Lossless compressed audio", "value": "flac"},
            {"key": "4", "title": "OPUS", "desc": "Modern low-bitrate efficiency", "value": "opus"},
            {"key": "5", "title": "WAV", "desc": "Uncompressed PCM", "value": "wav"},
            {"key": "0", "title": "[BACK] Cancel", "desc": "Return", "value": "cancel"},
        ],
        breadcrumb="Local Media  >  Extract Audio",
    )
    if fmt in ("cancel", "0", None):
        return
    bitrate = "320"
    if fmt in ("mp3", "m4a", "opus"):
        bitrate = interactive_select(
            "AUDIO BITRATE",
            [
                {"key": "1", "title": "320 kbps", "desc": "Maximum quality", "value": "320"},
                {"key": "2", "title": "256 kbps", "desc": "High fidelity", "value": "256"},
                {"key": "3", "title": "192 kbps", "desc": "Balanced", "value": "192"},
                {"key": "4", "title": "128 kbps", "desc": "Compact", "value": "128"},
                {"key": "0", "title": "[BACK] Cancel", "desc": "Return", "value": "cancel"},
            ],
            breadcrumb="Local Media  >  Extract Audio  >  Bitrate",
        )
        if bitrate in ("cancel", "0", None):
            return
    dst = _resolve_output_path(src, "audio", fmt)
    if not dst:
        return
    console.print("[cyan][*] Extracting audio via FFmpeg...[/cyan]")
    _report_result(media_maestro.extract_audio(src, dst, audio_format=fmt, bitrate=bitrate), dst)


def _tool_convert_format() -> None:
    """Tool 2: Convert container/codec for video or audio."""
    src = _prompt_existing_file("Enter video or audio file path to convert")
    if not src:
        return
    target = interactive_select(
        "TARGET CONTAINER FORMAT",
        [
            {"key": "1", "title": "MP4 (Video - H.264/AAC)", "desc": "Universal video playback", "value": "mp4"},
            {"key": "2", "title": "MKV (Video - H.264/AAC)", "desc": "Matroska container", "value": "mkv"},
            {"key": "3", "title": "WEBM (Video - VP9/Opus)", "desc": "Web-ready open container", "value": "webm"},
            {"key": "4", "title": "MP3 (Audio)", "desc": "Universal audio", "value": "mp3"},
            {"key": "5", "title": "M4A (Audio)", "desc": "AAC audio", "value": "m4a"},
            {"key": "6", "title": "FLAC (Audio)", "desc": "Lossless audio", "value": "flac"},
            {"key": "7", "title": "OPUS (Audio)", "desc": "Opus audio", "value": "opus"},
            {"key": "8", "title": "WAV (Audio)", "desc": "Uncompressed WAV", "value": "wav"},
            {"key": "0", "title": "[BACK] Cancel", "desc": "Return", "value": "cancel"},
        ],
        breadcrumb="Local Media  >  Convert Format",
    )
    if target in ("cancel", "0", None):
        return
    dst = _resolve_output_path(src, "converted", target)
    if not dst:
        return
    console.print(f"[cyan][*] Converting to {target.upper()} via FFmpeg...[/cyan]")
    _report_result(media_maestro.convert_format(src, dst, target_format=target), dst)


def _tool_compress_video() -> None:
    """Tool 3: Compress / Transcode Video with HEVC / AV1."""
    src = _prompt_existing_file("Enter video file path to compress/transcode")
    if not src:
        return
    codec = interactive_select(
        "TARGET VIDEO CODEC",
        [
            {"key": "1", "title": "HEVC (H.265) [Recommended]", "desc": "Great compression & wide compatibility", "value": "hevc"},
            {"key": "2", "title": "AV1", "desc": "Maximum compression efficiency", "value": "av1"},
            {"key": "0", "title": "[BACK] Cancel", "desc": "Return", "value": "cancel"},
        ],
        breadcrumb="Local Media  >  Compress Video",
    )
    if codec in ("cancel", "0", None):
        return
    crf = interactive_select(
        "CRF QUALITY PRESET",
        [
            {"key": "1", "title": "High Quality (CRF 20)", "desc": "Near-lossless visual fidelity", "value": 20},
            {"key": "2", "title": "Balanced (CRF 24) [Default]", "desc": "Ideal size-to-quality ratio", "value": 24},
            {"key": "3", "title": "Compact (CRF 28)", "desc": "Smaller file size", "value": 28},
        ],
        default_index=1,
        breadcrumb="Local Media  >  Compress Video  >  CRF",
    )
    if crf in ("cancel", "0", None):
        return
    dst = _resolve_output_path(src, codec, "mp4")
    if not dst:
        return
    console.print(f"[cyan][*] Transcoding video ({codec.upper()}, CRF={crf}, backend={media_maestro.hw_accel})...[/cyan]")
    _report_result(media_maestro.transcode_video(src, dst, target_codec=codec, target_crf=int(crf)), dst)


def _tool_trim_media() -> None:
    """Tool 4: Trim / Clip Media by time range."""
    src = _prompt_existing_file("Enter video or audio file path to trim")
    if not src:
        return
    raw_range = ask_input("[bold cyan]Enter time range (e.g. 00:10-00:45 or 00:00-00:15)[/bold cyan]")
    if not raw_range or "-" not in raw_range:
        console.print(f"[bold {A7_DANGER}][-] Invalid time range. Expected start-end (e.g. 00:10-00:45).[/bold {A7_DANGER}]")
        pause_prompt("Press [Enter] to continue...")
        return
    start_t, end_t = [p.strip() for p in raw_range.split("-", 1)]
    if not start_t or not end_t:
        return
    stream_copy = interactive_confirm("Use fast stream copy (-c copy) with re-encode fallback?", default=True)
    ext = os.path.splitext(src)[1].lstrip(".") or "mp4"
    dst = _resolve_output_path(src, "trimmed", ext)
    if not dst:
        return
    console.print(f"[cyan][*] Trimming media ({start_t} -> {end_t})...[/cyan]")
    _report_result(media_maestro.trim_media(src, dst, start_t, end_t, stream_copy=stream_copy), dst)


def _tool_master_audio() -> None:
    """Tool 5: Audio Mastering (EBU R128 loudness normalization)."""
    src = _prompt_existing_file("Enter audio file path to master")
    if not src:
        return
    trim_silence = interactive_confirm("Trim leading/trailing silence?", default=True)
    ext = os.path.splitext(src)[1].lstrip(".").lower()
    if ext not in ("mp3", "m4a", "flac", "wav", "opus"):
        ext = "mp3"
    dst = _resolve_output_path(src, "mastered", ext)
    if not dst:
        return
    console.print("[cyan][*] Running two-pass EBU R128 loudness normalization...[/cyan]")
    _report_result(
        media_maestro.normalize_audio(src, dst, trim_silence=trim_silence, audio_format=ext),
        dst,
    )


def _tool_edit_metadata() -> None:
    """Tool 6: Edit Metadata & Cover Art."""
    src = _prompt_existing_file("Enter media file path (MP3/M4A/MP4/FLAC/OPUS/WAV)")
    if not src:
        return
    title = ask_input("[bold cyan]Title[/bold cyan]", default=os.path.splitext(os.path.basename(src))[0])
    if title is None:
        return
    artist = ask_input("[bold cyan]Artist[/bold cyan]", default="Unknown Artist")
    if artist is None:
        return
    album = ask_input("[bold cyan]Album[/bold cyan]", default="Media Vault")
    if album is None:
        return
    cover_raw = ask_input("[bold cyan]Cover image path (optional, press Enter to skip)[/bold cyan]", default="")
    cover_path = None
    if cover_raw and cover_raw.strip():
        cand = os.path.abspath(cover_raw.strip().strip('"').strip("'"))
        if os.path.isfile(cand):
            cover_path = cand
        else:
            console.print(f"[yellow][!] Cover file not found ({cand}); tagging without cover.[/yellow]")

    ext = os.path.splitext(src)[1].lower()
    if ext == ".mp4":
        ok = media_maestro.tag_mp4_video(src, title=title, artist=artist, cover_image_path=cover_path)
    else:
        ok = media_maestro.tag_audio_file(src, title=title, artist=artist, album=album, cover_image_path=cover_path)
    _report_result(ok, src)


def run_local_media_tools_menu() -> None:
    """Single Local Media Tools entry menu branching into 6 dedicated tools."""
    while True:
        clear_terminal()
        items = [
            MenuItem("1", "Extract Audio from Video", "Extract audio track into MP3, FLAC, M4A, OPUS, or WAV", value="extract"),
            MenuItem("2", "Convert Format", "Convert video (MP4/MKV/WEBM) or audio container/codec", value="convert"),
            MenuItem("3", "Compress / Transcode Video", "Encode HEVC or AV1 with CRF quality preset", value="compress"),
            MenuItem("4", "Trim / Clip Media", "Cut start-end time range (stream copy or accurate re-encode)", value="trim"),
            MenuItem("5", "Audio Mastering (EBU R128)", "Two-pass loudness normalization + optional silence trimming", value="master"),
            MenuItem("6", "Edit Metadata & Cover Art", "Edit Title, Artist, Album, and Cover Art tags", value="metadata"),
            MenuItem("0", "Back to Main Menu", "Return to main navigation", value="back"),
        ]
        pick = select_menu(
            title="LOCAL MEDIA TOOLS",
            items=items,
            breadcrumb="Main Menu  >  Local Media Tools",
            default_index=0,
            fullscreen=True,
        )
        if pick in ("back", "cancel", "0", None):
            break
        if pick == "extract":
            _tool_extract_audio()
        elif pick == "convert":
            _tool_convert_format()
        elif pick == "compress":
            _tool_compress_video()
        elif pick == "trim":
            _tool_trim_media()
        elif pick == "master":
            _tool_master_audio()
        elif pick == "metadata":
            _tool_edit_metadata()
