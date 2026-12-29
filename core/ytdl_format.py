"""yt-dlp format string builders and resilient network defaults."""
import re
from typing import Any

DEFAULT_YTDL_NETWORK_OPTS = {
    "socket_timeout": 30,
    "retries": 3,
    "fragment_retries": 5,
    "extractor_retries": 3,
    "concurrent_fragment_downloads": 4,
    "continuedl": True,
}


def apply_resilient_ytdl_defaults(ydl_opts: dict) -> dict:
    """Apply safe timeout, retry, and parallel-fragment defaults without overriding explicit caller values."""
    for key, val in DEFAULT_YTDL_NETWORK_OPTS.items():
        ydl_opts.setdefault(key, val)
    return ydl_opts


def get_sponsorblock_postprocessors(mode: str) -> list[dict]:
    """Build yt-dlp SponsorBlock and ModifyChapters postprocessor dictionaries."""
    clean_mode = str(mode or "disabled").strip().lower()
    if clean_mode == "sponsors_only":
        categories = ["sponsor"]
    elif clean_mode == "all_non_music":
        categories = ["sponsor", "selfpromo", "interaction", "intro", "outro", "music_offtopic"]
    else:
        return []
    return [
        {"key": "SponsorBlock", "categories": categories},
        {"key": "ModifyChapters", "remove_sponsor_segments": categories},
    ]


def get_split_chapters_postprocessor() -> list[dict[str, Any]]:
    """Build yt-dlp postprocessor configuration for splitting media by chapters."""
    return [{"key": "FFmpegSplitChapters", "force_keyframes": False}]


def get_wav_postprocessor_args() -> dict[str, list[str]]:
    """Return scoped FFmpeg output args enabling RF64 auto-upgrade for >4 GiB WAV files."""
    return {
        "extractaudio+ffmpeg_o": ["-rf64", "auto"],
        "metadata+ffmpeg_o": ["-rf64", "auto"],
        "splitchapters+ffmpeg_o": ["-rf64", "auto"],
    }


def apply_wav_rf64_args(ydl_opts: dict[str, Any], mode: str, audio_format: str) -> None:
    """Attach scoped -rf64 auto args when extracting audio to WAV without affecting other muxers."""
    if str(mode or "").strip().lower() != "audio":
        return
    if str(audio_format or "").strip().lower() != "wav":
        return
    pp_args = ydl_opts.get("postprocessor_args")
    merged = dict(pp_args) if isinstance(pp_args, dict) else {}
    for key, val in get_wav_postprocessor_args().items():
        merged[key] = list(val)
    ydl_opts["postprocessor_args"] = merged


def merge_extra_postprocessors(
    base_pps: list[dict[str, Any]] | None,
    ydl_params: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Append SponsorBlock, chapter splitting, and subtitle embed postprocessors without duplicates."""
    merged = list(base_pps or [])
    if not isinstance(ydl_params, dict):
        return merged
    seen_keys = {str(p.get("key") or "") for p in merged if isinstance(p, dict)}
    for param_key in ("_sponsorblock_pps", "_split_chapters_pps", "_subtitle_pps"):
        extras = ydl_params.get(param_key) or []
        for pp in extras:
            if not isinstance(pp, dict):
                continue
            pp_key = str(pp.get("key") or "")
            if pp_key and pp_key in seen_keys:
                continue
            merged.append(pp)
            if pp_key:
                seen_keys.add(pp_key)
    return merged


def get_ydl_format(
    mode: str = "video",
    video_quality: str = "best",
    audio_format: str = "mp3",
    audio_quality: str = "192",
    embed_metadata: bool = True,
    audio_lang: str | None = None,
) -> tuple[str, list]:
    """Build yt-dlp format string and postprocessors."""
    clean_lang = re.sub(r"[^a-zA-Z0-9_-]", "", audio_lang.strip()) if isinstance(audio_lang, str) and audio_lang.strip() else ""

    if mode == "audio":
        pps: list[dict[str, Any]] = []
        clean_af = str(audio_format).lower()
        preferred_q = "0" if str(audio_quality).lower() == "best" else str(audio_quality)
        pps.append({
            "key": "FFmpegExtractAudio",
            "preferredcodec": clean_af,
            "preferredquality": preferred_q,
        })
        if embed_metadata:
            pps.append({"key": "FFmpegMetadata", "add_metadata": True})
            # yt-dlp's EmbedThumbnailPP does not support .wav; Mutagen handles RIFF WAV cover art.
            if clean_af != "wav":
                pps.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg"})
                pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
        fmt = f"bestaudio[language^={clean_lang}]/bestaudio/best" if clean_lang else "bestaudio/best"
        return (fmt, pps)

    pps = []
    if embed_metadata:
        pps.append({"key": "FFmpegMetadata", "add_metadata": True})
        pps.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg"})
        pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})

    clean_q = str(video_quality).lower().strip() if video_quality else ""
    h = None
    if clean_q in ("4k", "2160", "2160p"):
        h = 2160
    elif clean_q in ("2k", "1440", "1440p"):
        h = 1440
    elif clean_q in ("1080", "1080p", "fhd"):
        h = 1080
    elif clean_q in ("720", "720p", "hd"):
        h = 720
    elif clean_q in ("480", "480p", "sd"):
        h = 480
    elif clean_q in ("360", "360p", "low"):
        h = 360
    elif clean_q in ("240", "240p"):
        h = 240
    elif clean_q in ("144", "144p"):
        h = 144
    elif clean_q.isdigit():
        h = int(clean_q)

    if h:
        if clean_lang:
            return (f"bestvideo[height<={h}]+bestaudio[language^={clean_lang}]/bestvideo[height<={h}]+bestaudio/best[height<={h}]/best", pps)
        return (f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best", pps)

    if clean_lang:
        return (f"bestvideo+bestaudio[language^={clean_lang}]/bestvideo+bestaudio/best", pps)
    return ("bestvideo+bestaudio/best", pps)
