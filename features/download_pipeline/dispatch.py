"""Platform handler dispatch returning normalized (downloaded, skipped, failed, error) tuples."""
import os
import re
import time
from typing import Any, Callable

import requests
import yt_dlp

from core.archive import RESULT_DOWNLOADED, RESULT_SKIPPED, find_downloaded_media_file
from core.resilience import classify_error
from core.urls import (
    is_facebook_url,
    is_instagram_story_or_highlight_url,
    is_instagram_url,
    is_pinterest_url,
    is_reddit_url,
    is_soundcloud_url,
    is_spotify_url,
    is_threads_url,
    is_tiktok_url,
    is_twitch_url,
    is_x_url,
    is_youtube_url,
)
from platforms.facebook import process_facebook_item
from platforms.instagram import (
    extract_instagram_info,
    process_instagram_post,
    process_instagram_story_or_highlight_url,
)
from platforms.pinterest import process_pinterest_pin
from platforms.reddit import process_reddit_post
from platforms.soundcloud import process_soundcloud_item
from platforms.spotify import process_spotify_item
from platforms.threads import process_threads_item
from platforms.tiktok import process_tiktok_post
from platforms.twitch import process_twitch_item
from platforms.x_twitter import process_x_post
from platforms.youtube import process_youtube_url
from ui.theme import console


def dispatch_platform_url(
    url: str,
    item_output_dir: str,
    abs_item_output_dir: str,
    item_id: str | None,
    display_name: str,
    ydl: yt_dlp.YoutubeDL,
    session: requests.Session,
    archive_path: str,
    archive_set: set,
    mode: str,
    video_quality: str,
    audio_format: str,
    audio_quality: str,
    delay: float,
    smart_filters: dict | None,
    dashboard: Any,
    ydl_logger: Any,
    effective_policy: str,
    item_prefetch: dict | None,
    downloaded_files_batch: list[str],
    disk_presence_fn: Callable[..., bool],
) -> tuple[int, int, int, str, bool]:
    """Execute platform-specific handler for a single URL.

    Returns (s_dl, s_skip, s_fail, last_error_msg, should_retry).
    """
    if is_youtube_url(url):
        _status, s_dl, s_skip, s_fail = process_youtube_url(
            url, item_output_dir, ydl, archive_path, archive_set,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=delay, smart_filters=smart_filters,
            dashboard=dashboard,
            prefetched_info=item_prefetch,
            cookie_policy=effective_policy,
        )
        if s_fail > 0:
            err = getattr(ydl, "_last_yt_error", "") or ydl_logger.get_last_error()
            _code, _detail, retryable = classify_error(err)
            return s_dl, s_skip, s_fail, err, retryable
        return s_dl, s_skip, 0, "", False

    if is_tiktok_url(url):
        if re.search(r"tiktok\.com/@[\w.-]+/?(?:$|[#?])", url):
            console.print("[cyan][*] TikTok profile detected: extracting video list (fast flat mode)...[/cyan]")
            flat_opts = dict(ydl.params)
            flat_opts["extract_flat"] = "in_playlist"
            flat_opts["quiet"] = True
            flat_opts["no_warnings"] = True
            with yt_dlp.YoutubeDL(flat_opts) as flat_ydl:
                info = flat_ydl.extract_info(url, download=False)
            entries = list((info or {}).get("entries") or [])
            if smart_filters and smart_filters.get("count_limit"):
                entries = entries[:smart_filters["count_limit"]]
            prof_dl = prof_skip = prof_fail = 0
            for p_idx, entry in enumerate(entries, 1):
                if not entry:
                    continue
                entry_url = entry.get("url") or entry.get("webpage_url")
                if not entry_url:
                    continue
                console.print(f"[dim]--- TikTok Profile Item [{p_idx}/{len(entries)}] ---[/dim]")
                res = process_tiktok_post(
                    entry_url, item_output_dir, ydl, session, archive_path, archive_set,
                    mode=mode, video_quality=video_quality,
                    audio_format=audio_format, audio_quality=audio_quality,
                )
                if res == RESULT_DOWNLOADED:
                    prof_dl += 1
                elif res == RESULT_SKIPPED:
                    prof_skip += 1
                else:
                    prof_fail += 1
                if delay > 0:
                    time.sleep(delay)
            return prof_dl, prof_skip, prof_fail, "", False
        res = process_tiktok_post(
            url, item_output_dir, ydl, session, archive_path, archive_set,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
        )
        return (1 if res == RESULT_DOWNLOADED else 0), (1 if res == RESULT_SKIPPED else 0), 0, "", False

    if is_instagram_url(url):
        if is_instagram_story_or_highlight_url(url) and not item_prefetch:
            story_res = process_instagram_story_or_highlight_url(
                url,
                item_output_dir,
                ydl,
                session,
                archive_path,
                archive_set,
                mode=mode,
                audio_format=audio_format,
                audio_quality=audio_quality,
                delay=delay,
                effective_policy=effective_policy,
            )
            if story_res is not None:
                return story_res
        if item_prefetch:
            info, is_single_post = item_prefetch, True
        else:
            info, is_single_post = extract_instagram_info(url, ydl, cookie_policy=effective_policy)
        if not info:
            err = getattr(ydl, "_last_ig_error", "") or ydl_logger.get_last_error()
            code, detail, retryable = classify_error(err)
            if not retryable:
                console.print(f"[bold yellow]  [!] Instagram extraction failed [{code}]: {detail} ({url})[/bold yellow]")
                dashboard.add_log("[WARN]", f"[{code}] {detail}: {display_name}")
            return 0, 0, 0, err, retryable
        if is_single_post or not (info.get("_type") == "playlist" and "entries" in info):
            res = process_instagram_post(
                info, item_output_dir, ydl, session, archive_path, archive_set,
                mode=mode, video_quality=video_quality,
                audio_format=audio_format, audio_quality=audio_quality,
            )
            return (1 if res == RESULT_DOWNLOADED else 0), (1 if res == RESULT_SKIPPED else 0), 0, "", False
        all_posts = list(info.get("entries") or [])
        if smart_filters and smart_filters.get("count_limit"):
            all_posts = all_posts[:smart_filters["count_limit"]]
        console.print(f"[cyan][*] Instagram profile playlist detected: {len(all_posts)} items found.[/cyan]")
        ig_dl = ig_skip = ig_fail = 0
        for p_idx, post_info in enumerate(all_posts, 1):
            if not post_info:
                continue
            console.print(f"[dim]--- Instagram Item [{p_idx}/{len(all_posts)}] ---[/dim]")
            res = process_instagram_post(
                post_info, item_output_dir, ydl, session, archive_path, archive_set,
                mode=mode, video_quality=video_quality,
                audio_format=audio_format, audio_quality=audio_quality,
            )
            if res == RESULT_DOWNLOADED:
                ig_dl += 1
            elif res == RESULT_SKIPPED:
                ig_skip += 1
            else:
                ig_fail += 1
            if delay > 0:
                time.sleep(delay)
        return ig_dl, ig_skip, ig_fail, "", False

    if is_x_url(url):
        res = process_x_post(url, item_output_dir, ydl, session, archive_path, archive_set, mode=mode, video_quality=video_quality, audio_format=audio_format, audio_quality=audio_quality)
        return (1 if res == RESULT_DOWNLOADED else 0), (1 if res == RESULT_SKIPPED else 0), 0, "", False
    if is_soundcloud_url(url):
        res = process_soundcloud_item(url, item_output_dir, ydl, session, archive_path, archive_set, mode=mode, audio_format=audio_format, audio_quality=audio_quality, delay=delay, smart_filters=smart_filters, dashboard=dashboard)
        return (1 if res == RESULT_DOWNLOADED else 0), (1 if res == RESULT_SKIPPED else 0), 0, "", False
    if is_reddit_url(url):
        res = process_reddit_post(url, item_output_dir, ydl, session, archive_path, archive_set, mode=mode, video_quality=video_quality, audio_format=audio_format, audio_quality=audio_quality)
        return (1 if res == RESULT_DOWNLOADED else 0), (1 if res == RESULT_SKIPPED else 0), 0, "", False
    if is_facebook_url(url):
        res = process_facebook_item(url, item_output_dir, ydl, session, archive_path, archive_set, mode=mode, video_quality=video_quality, audio_format=audio_format, audio_quality=audio_quality, delay=delay, smart_filters=smart_filters)
        return (1 if res == RESULT_DOWNLOADED else 0), (1 if res == RESULT_SKIPPED else 0), 0, "", False
    if is_pinterest_url(url):
        res = process_pinterest_pin(url, item_output_dir, ydl, session, archive_path, archive_set, mode=mode, video_quality=video_quality, audio_format=audio_format, audio_quality=audio_quality, delay=delay, smart_filters=smart_filters)
        return (1 if res == RESULT_DOWNLOADED else 0), (1 if res == RESULT_SKIPPED else 0), 0, "", False
    if is_twitch_url(url):
        res = process_twitch_item(url, item_output_dir, ydl, session, archive_path, archive_set, mode=mode, video_quality=video_quality, audio_format=audio_format, audio_quality=audio_quality, delay=delay, smart_filters=smart_filters)
        return (1 if res == RESULT_DOWNLOADED else 0), (1 if res == RESULT_SKIPPED else 0), 0, "", False
    if is_threads_url(url):
        res = process_threads_item(url, item_output_dir, ydl, session, archive_path, archive_set, mode=mode, video_quality=video_quality, audio_format=audio_format, audio_quality=audio_quality, delay=delay, smart_filters=smart_filters)
        return (1 if res == RESULT_DOWNLOADED else 0), (1 if res == RESULT_SKIPPED else 0), 0, "", False
    if is_spotify_url(url):
        res = process_spotify_item(url, item_output_dir, ydl, session, archive_path, archive_set, mode=mode, audio_format=audio_format, audio_quality=audio_quality, delay=delay, smart_filters=smart_filters, dashboard=dashboard)
        return (1 if res == RESULT_DOWNLOADED else 0), (1 if res == RESULT_SKIPPED else 0), 0, "", False

    item_start_t = time.time()
    ret = ydl.download([url])
    if ret == 0 and (disk_presence_fn(abs_item_output_dir, item_id, min_mtime=item_start_t, mode=mode) or downloaded_files_batch):
        return 1, 0, 0, "", False
    media_f = find_downloaded_media_file(abs_item_output_dir, item_id)
    if media_f and os.path.isfile(media_f) and os.path.getsize(media_f) > 0:
        return 1, 0, 0, "", False
    err = ydl_logger.get_last_error()
    return 0, 0, 0, err, False
