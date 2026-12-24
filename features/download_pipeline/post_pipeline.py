"""Post-download media engineering pipeline (EBU R128 normalization & transcoding)."""
import os
from pathlib import Path

from core.instances import media_maestro
from ui.theme import console


def run_media_post_pipeline(
    downloaded_files: list[str],
    normalize: bool,
    transcode: bool,
    audio_format: str,
    audio_quality: str,
) -> None:
    """Apply optional audio loudness normalization and video transcoding to completed files."""
    if not ((normalize or transcode) and downloaded_files):
        return
    console.print("[bold cyan][*] Running Media Engineering Pipeline on downloaded files...[/bold cyan]")
    for f_path in downloaded_files:
        if not os.path.isfile(f_path):
            continue
        low = f_path.lower()
        is_vid = low.endswith((".mp4", ".mkv", ".webm"))
        is_aud = low.endswith((".mp3", ".m4a", ".flac", ".wav", ".opus"))

        if normalize and is_aud:
            console.print(f"[cyan][MEDIA] Normalizing audio (EBU R128 -16 LUFS): {os.path.basename(f_path)}[/cyan]")
            tmp_out = str(Path(f_path).with_name(f"norm_{Path(f_path).name}"))
            if media_maestro.normalize_audio(f_path, tmp_out, audio_format=audio_format, bitrate=audio_quality):
                os.replace(tmp_out, f_path)

        if transcode and is_vid:
            console.print(f"[cyan][MEDIA] Transcoding video ({media_maestro.hw_accel.upper()} faststart): {os.path.basename(f_path)}[/cyan]")
            tmp_out = str(Path(f_path).with_name(f"opt_{Path(f_path).name}"))
            if media_maestro.transcode_video(f_path, tmp_out):
                os.replace(tmp_out, f_path)
