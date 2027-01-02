"""yt-dlp options builder and output template resolver for the download pipeline."""
import os
import shutil
from typing import Any, Callable

import yt_dlp

from core.config import parse_speed_limit_bytes
from core.instances import config_mgr
from core.naming import compile_ydl_outtmpl
from core.urls import is_youtube_url
from core.ytdl_format import (
    apply_resilient_ytdl_defaults,
    apply_wav_rf64_args,
    get_split_chapters_postprocessor,
    get_sponsorblock_postprocessors,
    get_ydl_format,
)
from ui.quality import parse_time_range
from ui.theme import FFMPEG_EXE, console


def resolve_ydl_outtmpl(
    abs_output_dir: str,
    platform: str | None,
    organize_mode: str,
    filename_template: str | None = None,
    quality_hint: str | None = None,
) -> str:
    """Build yt-dlp outtmpl honoring the active organize_mode and custom filename template."""
    tpl = filename_template if filename_template is not None else config_mgr.get_filename_template()
    return compile_ydl_outtmpl(
        template=tpl,
        abs_output_dir=abs_output_dir,
        platform=platform,
        organize_mode=organize_mode,
        quality_hint=quality_hint,
    )


def build_ydl_options(
    cleaned_urls: list[str],
    abs_output_dir: str,
    initial_plat: str,
    organize_mode: str,
    mode: str,
    video_quality: str,
    audio_format: str,
    audio_quality: str,
    embed_metadata: bool,
    sponsorblock: str | None,
    clip_range: str | None,
    subtitles: bool,
    smart_filters: dict | None,
    proxy: str | None,
    use_aria2: bool,
    cookie_file: str | None,
    browser: str | None,
    ydl_logger: Any,
    progress_hook: Callable[[dict], None],
    postprocessor_hook: Callable[[dict], None],
    finished_collector: Callable[[dict], None],
    verbose: bool = True,
    filename_template: str | None = None,
    split_chapters: bool = False,
    speed_limit: str | None = None,
    ffmpeg_progress_cb: Callable[[float, str, str, str], None] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Build yt-dlp options dictionary and return (ydl_opts, filtered_urls)."""
    audio_lang = config_mgr.get_preferred_audio_lang()
    fmt_str, pps = get_ydl_format(
        mode=mode, video_quality=video_quality,
        audio_format=audio_format, audio_quality=audio_quality,
        embed_metadata=embed_metadata,
        audio_lang=audio_lang,
    )
    sb_mode = sponsorblock if sponsorblock is not None else config_mgr.get_sponsorblock_mode()
    sb_pps = get_sponsorblock_postprocessors(sb_mode)
    if sb_pps:
        pps = list(pps) + sb_pps
        if verbose:
            console.print(f"[dim][SPONSORBLOCK] Mode active: {sb_mode}[/dim]")

    ch_pps = get_split_chapters_postprocessor() if split_chapters else []
    if ch_pps:
        pps = list(pps) + ch_pps
        if verbose:
            console.print("[bold cyan][CHAPTERS] Auto-splitting media by chapters active[/bold cyan]")

    active_tpl = filename_template if filename_template is not None else config_mgr.get_filename_template()
    has_any_yt = any(is_youtube_url(u) for u in cleaned_urls)
    ydl_opts: dict[str, Any] = {
        "format": fmt_str,
        "merge_output_format": "mp4",
        "ignoreerrors": False,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "outtmpl": resolve_ydl_outtmpl(
            abs_output_dir,
            initial_plat,
            organize_mode,
            filename_template=active_tpl,
            quality_hint=audio_quality if mode == "audio" else video_quality,
        ),
        "paths": {"home": abs_output_dir, "temp": abs_output_dir, "chapter": abs_output_dir},
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/125.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        },
        "_embed_metadata": embed_metadata,
        "_audio_lang": audio_lang,
        "_sponsorblock_pps": sb_pps,
        "_split_chapters_pps": ch_pps,
        "_subtitle_pps": [],
        "_organize_mode": organize_mode,
        "_filename_template": active_tpl,
    }
    if has_any_yt:
        ydl_opts["remote_components"] = ["ejs:github"]
        ydl_opts["js_runtimes"] = {"node": {}}

    if embed_metadata:
        ydl_opts["writethumbnail"] = True

    if clip_range:
        parsed_clip = parse_time_range(clip_range)
        if parsed_clip:
            start_s, end_s = parsed_clip
            if verbose:
                console.print(f"[bold magenta][CLIP] Time-Range Clipping active: {clip_range} ({start_s:.0f}s -> {end_s:.0f}s)[/bold magenta]")
            if hasattr(yt_dlp.utils, "download_range_func"):
                ydl_opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [(start_s, end_s)])
            ydl_opts["force_keyframes_at_cuts"] = True

    if subtitles:
        if verbose:
            console.print("[bold cyan][SUBTITLES] Auto-downloading & embedding subtitles (.srt/.vtt) active[/bold cyan]")
        ydl_opts["writesubtitles"] = True
        ydl_opts["writeautomaticsub"] = True
        ydl_opts["subtitleslangs"] = config_mgr.get_preferred_sub_langs()
        ydl_opts["subtitlesformat"] = "srt/vtt/best"
        if mode == "video":
            sub_pps = [{"key": "FFmpegEmbedSubtitle"}]
            ydl_opts["_subtitle_pps"] = sub_pps
            pps = list(pps) + sub_pps

    effective_speed_str = speed_limit if speed_limit is not None else config_mgr.get_default_speed_limit()
    speed_limit_bytes = (
        parse_speed_limit_bytes(speed_limit)
        if speed_limit is not None
        else config_mgr.get_speed_limit_bytes()
    )
    if speed_limit_bytes:
        ydl_opts["ratelimit"] = speed_limit_bytes
        ydl_opts["_speed_limit_bytes"] = speed_limit_bytes
        if verbose:
            spd_pref = effective_speed_str or ""
            console.print(f"[bold yellow][SPEED] Bandwidth throttle active: {spd_pref.upper()} max[/bold yellow]")

    filtered_urls = list(cleaned_urls)
    if smart_filters:
        if smart_filters.get("count_limit"):
            cnt = smart_filters["count_limit"]
            ydl_opts["max_downloads"] = cnt
            ydl_opts["playlistend"] = cnt
            if verbose:
                console.print(f"[bold cyan][FILTER] Item Count Cap: First {cnt} items[/bold cyan]")
            filtered_urls = filtered_urls[:cnt]
        if smart_filters.get("date_after"):
            d_after = smart_filters["date_after"]
            ydl_opts["dateafter"] = d_after
            if verbose:
                console.print(f"[bold cyan][FILTER] Date Cutoff: {smart_filters.get('date_label', d_after)}[/bold cyan]")
        if smart_filters.get("shorts_only") or smart_filters.get("max_duration"):
            max_sec = 60 if smart_filters.get("shorts_only") else smart_filters["max_duration"]
            if verbose:
                console.print(f"[bold cyan][FILTER] Duration Cap: {smart_filters.get('dur_label', f'<= {max_sec}s')}[/bold cyan]")

            def _duration_filter(info_dict: dict, *, incomplete: bool = False) -> str | None:
                dur = info_dict.get("duration")
                if dur is not None and dur > max_sec:
                    return f"Duration {dur}s exceeds maximum allowed ({max_sec}s)"
                return None

            ydl_opts["match_filter"] = _duration_filter

    if pps:
        ydl_opts["postprocessors"] = pps
    if FFMPEG_EXE:
        ydl_opts["ffmpeg_location"] = FFMPEG_EXE
    if proxy:
        ydl_opts["proxy"] = proxy

    ydl_opts["logger"] = ydl_logger
    ydl_opts["progress_hooks"] = [progress_hook, finished_collector]
    ydl_opts["postprocessor_hooks"] = [postprocessor_hook]
    if ffmpeg_progress_cb is not None:
        ydl_opts["_ffmpeg_progress_cb"] = ffmpeg_progress_cb

    if use_aria2 and shutil.which("aria2c"):
        if verbose:
            console.print("[bold yellow][PERF] aria2c 16-connection acceleration enabled[/bold yellow]")
        ydl_opts["external_downloader"] = "aria2c"
        aria_args = ["-s 16", "-x 16", "-k 1M", "-j 16", "--summary-interval=0", "--console-log-level=error", "--quiet=true"]
        if effective_speed_str and effective_speed_str.lower() not in ("unlimited", "none", "0"):
            aria_args.append(f"--max-overall-download-limit={effective_speed_str}")
        ydl_opts["external_downloader_args"] = {"default": aria_args}

    if cookie_file and os.path.isfile(cookie_file):
        ydl_opts["cookiefile"] = cookie_file
    elif browser:
        ydl_opts["cookiesfrombrowser"] = (browser.lower(),)

    apply_wav_rf64_args(ydl_opts, mode, audio_format)
    apply_resilient_ytdl_defaults(ydl_opts)
    return ydl_opts, filtered_urls
