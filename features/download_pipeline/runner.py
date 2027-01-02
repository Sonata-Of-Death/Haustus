"""Batch download orchestrator supporting sequential (1) and parallel (2-8) workers."""
import os
import queue
import sys
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests
import yt_dlp
from requests.adapters import HTTPAdapter

from core.archive import (
    DEFAULT_OUTPUT_DIR,
    HISTORY_FILE,
    DirectoryIndex,
    add_to_archive,
    check_disk_presence,
    extract_url_item_id,
    get_archive_set,
    is_archived,
    record_archived_file,
    remove_from_failed_urls,
    remove_many_from_failed_urls,
    reset_missing_decision_cache,
    resolve_archive_policy,
    resolve_organized_dir,
)
from core.cookies import load_cookie_jar
from core.engine import TokenBucketLimiter
from core.instances import config_mgr
from core.logging_utils import get_logger
from core.resilience import SessionCheckpointLedger, classify_error
from features.download_pipeline.cookie_policy import (
    detect_url_platform,
    resolve_batch_cookie_file,
    resolve_effective_policy,
)
from features.download_pipeline.dispatch import dispatch_platform_url
from features.download_pipeline.dry_run import run_dry_run_preview
from features.download_pipeline.post_pipeline import run_media_post_pipeline
from features.download_pipeline.worker import build_ydl_options, resolve_ydl_outtmpl
from ui.dashboard import (
    RichLiveDownloadDashboard,
    SkipItemRequested,
    YtdlQuietLogger,
    check_cancel_requested,
    interruptible_sleep,
)
from ui.quality import format_audio_quality_label, resolve_embed_metadata
from ui.theme import console, print_summary_table

logger = get_logger("downloader")


def _facade_attr(name: str, fallback: Any) -> Any:
    """Resolve optional test monkeypatch installed on features.downloader."""
    mod = sys.modules.get("features.downloader")
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    return fallback


def _make_domain_limiters() -> dict[str, TokenBucketLimiter]:
    return {
        "instagram.com": TokenBucketLimiter(rate=2.0, capacity=4.0),
        "tiktok.com": TokenBucketLimiter(rate=3.0, capacity=6.0),
        "youtube.com": TokenBucketLimiter(rate=5.0, capacity=10.0),
    }


def _acquire_domain_limiter(limiters: dict[str, TokenBucketLimiter], url: str) -> None:
    host = urllib.parse.urlparse(url).netloc.lower()
    for dom, lim in limiters.items():
        if dom in host:
            lim.acquire()
            return


def _run_parallel_batch(
    cleaned_urls: list[str],
    workers: int,
    output_dir: str,
    abs_output_dir: str,
    archive_path: str,
    archive_set: set,
    organize_mode: str,
    active_template: str,
    mode: str,
    video_quality: str,
    audio_format: str,
    audio_quality: str,
    delay: float,
    embed_metadata: bool,
    sponsorblock: str | None,
    clip_range: str | None,
    subtitles: bool,
    smart_filters: dict | None,
    proxy: str | None,
    use_aria2: bool,
    cookie_file: str | None,
    browser: str | None,
    cj: Any,
    effective_policy: str,
    prefetched_info: dict[str, dict] | None,
    dashboard: RichLiveDownloadDashboard,
    ledger: SessionCheckpointLedger | None,
    add_arch_fn: Any,
    disk_presence_fn: Any,
    downloaded_files_batch: list[str],
    batch_dir_indexes: dict[str, DirectoryIndex],
    split_chapters: bool = False,
    speed_limit: str | None = None,
) -> tuple[int, int, int, list[str], dict[str, dict[str, str]], bool]:
    """Execute batch downloads concurrently with one isolated yt-dlp + Session per worker."""
    state_lock = threading.Lock()
    limiters = _make_domain_limiters()
    slot_pool: queue.Queue[int] = queue.Queue()
    for w_id in range(1, workers + 1):
        slot_pool.put(w_id)

    successful = 0
    skipped = 0
    failed = 0
    failed_urls_list: list[str] = []
    failed_reasons: dict[str, dict[str, str]] = {}
    cancel_event = threading.Event()

    dashboard.set_worker_count(workers)
    dashboard.set_batch(current=0, total=len(cleaned_urls), done=0, skip=0, fail=0)

    def _get_dir_index_locked(target_dir: str) -> DirectoryIndex:
        key = os.path.abspath(target_dir)
        idx = batch_dir_indexes.get(key)
        if idx is None:
            idx = DirectoryIndex(key)
            batch_dir_indexes[key] = idx
        return idx

    def _worker_task(index: int, url: str) -> None:
        nonlocal successful, skipped, failed
        if cancel_event.is_set():
            return
        worker_id = slot_pool.get()
        local_files: list[str] = []
        w_logger = YtdlQuietLogger(dashboard)
        w_session = requests.Session()
        w_adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
        w_session.mount("http://", w_adapter)
        w_session.mount("https://", w_adapter)
        if cj:
            w_session.cookies.update(cj)
        if proxy:
            w_session.proxies = {"http": proxy, "https": proxy}

        try:
            plat, item_id = extract_url_item_id(url)
            detected_plat = plat or detect_url_platform(url)
            plat_name = detected_plat.capitalize() if detected_plat != "generic" else "Media"
            display_name = f"{plat_name} {item_id}" if item_id else url

            if organize_mode in ("by_platform", "by_platform_and_creator"):
                item_output_dir = resolve_organized_dir(
                    abs_output_dir,
                    "Media" if detected_plat == "generic" else detected_plat,
                    mode="by_platform",
                )
                os.makedirs(item_output_dir, exist_ok=True)
                abs_item_output_dir = item_output_dir
            else:
                item_output_dir = output_dir
                abs_item_output_dir = abs_output_dir

            q_badge = format_audio_quality_label(audio_format, audio_quality) if mode == "audio" else video_quality
            dashboard.start_slot(worker_id, index, title=display_name, platform=plat_name, mode=mode.upper(), quality=q_badge)

            with state_lock:
                already_done = bool(
                    item_id
                    and is_archived(
                        archive_set,
                        item_id,
                        plat or "media",
                        output_dir=item_output_dir,
                        mode=mode,
                        prompt_missing=False,
                        dir_index=_get_dir_index_locked(item_output_dir),
                    )
                )
            if already_done:
                with state_lock:
                    skipped += 1
                    remove_from_failed_urls(output_dir, url)
                    if item_id:
                        remove_from_failed_urls(output_dir, item_id)
                    if ledger:
                        ledger.mark_completed(item_id or url, url)
                dashboard.finish_slot(worker_id, index, status="SKIP", log_msg=f"Skipped: already in archive ({display_name})")
                return

            def _collect_local(d: dict) -> None:
                if d.get("status") == "finished":
                    fn = d.get("filename") or d.get("info_dict", {}).get("_filename") or d.get("info_dict", {}).get("filepath")
                    if fn:
                        abs_fn = os.path.abspath(fn)
                        if abs_fn not in local_files:
                            local_files.append(abs_fn)

            w_opts, _ = build_ydl_options(
                cleaned_urls=[url],
                abs_output_dir=abs_output_dir,
                initial_plat=detected_plat,
                organize_mode=organize_mode,
                mode=mode,
                video_quality=video_quality,
                audio_format=audio_format,
                audio_quality=audio_quality,
                embed_metadata=embed_metadata,
                sponsorblock=sponsorblock,
                clip_range=clip_range,
                subtitles=subtitles,
                smart_filters=smart_filters,
                proxy=proxy,
                use_aria2=use_aria2,
                cookie_file=cookie_file,
                browser=browser,
                ydl_logger=w_logger,
                progress_hook=lambda d: dashboard.update_slot_progress(worker_id, d),
                postprocessor_hook=lambda d: dashboard.update_slot_postprocessor(worker_id, d),
                finished_collector=_collect_local,
                verbose=False,
                filename_template=active_template,
                split_chapters=split_chapters,
                speed_limit=speed_limit,
                ffmpeg_progress_cb=lambda pct, spd, eta, lbl: dashboard.update_slot_merge_progress(worker_id, pct, spd, eta, lbl),
            )
            w_opts["paths"] = {
                "home": abs_item_output_dir,
                "temp": abs_item_output_dir,
                "chapter": abs_item_output_dir,
            }

            _acquire_domain_limiter(limiters, url)
            item_prefetch = prefetched_info.get(url) if prefetched_info else None
            last_err = ""
            s_dl_tot = s_skip_tot = s_fail_tot = 0

            with yt_dlp.YoutubeDL(w_opts) as w_ydl:
                for attempt in range(1, 4):
                    if cancel_event.is_set():
                        return
                    try:
                        s_dl, s_skip, s_fail, err_msg, retryable = dispatch_platform_url(
                            url=url,
                            item_output_dir=item_output_dir,
                            abs_item_output_dir=abs_item_output_dir,
                            item_id=item_id,
                            display_name=display_name,
                            ydl=w_ydl,
                            session=w_session,
                            archive_path=archive_path,
                            archive_set=archive_set,
                            mode=mode,
                            video_quality=video_quality,
                            audio_format=audio_format,
                            audio_quality=audio_quality,
                            delay=delay,
                            smart_filters=smart_filters,
                            dashboard=dashboard,
                            ydl_logger=w_logger,
                            effective_policy=effective_policy,
                            item_prefetch=item_prefetch,
                            downloaded_files_batch=local_files,
                            disk_presence_fn=disk_presence_fn,
                        )
                        if err_msg:
                            last_err = err_msg
                        if retryable and attempt < 3:
                            code, detail, _ = classify_error(err_msg)
                            wait_sec = (2, 5, 12)[min(attempt - 1, 2)]
                            dashboard.add_log("[WARN]", f"[W{worker_id}] [{code}] {detail} - retry {attempt}/3 in {wait_sec}s")
                            w_logger.reset_error()
                            if interruptible_sleep(wait_sec):
                                cancel_event.set()
                                return
                            continue
                        s_dl_tot, s_skip_tot, s_fail_tot = s_dl, s_skip, s_fail
                        break
                    except SkipItemRequested:
                        s_skip_tot = 1
                        break
                    except Exception as exc:
                        last_err = str(exc)
                        code, detail, retryable = classify_error(last_err)
                        if retryable and attempt < 3:
                            wait_sec = (2, 5, 12)[min(attempt - 1, 2)]
                            dashboard.add_log("[WARN]", f"[W{worker_id}] [{code}] {detail} - retry {attempt}/3 in {wait_sec}s")
                            if interruptible_sleep(wait_sec):
                                cancel_event.set()
                                return
                            continue
                        break

            with state_lock:
                downloaded_files_batch.extend(f for f in local_files if f not in downloaded_files_batch)
                if s_dl_tot > 0:
                    successful += s_dl_tot
                    _get_dir_index_locked(item_output_dir).refresh()
                    remove_from_failed_urls(output_dir, url)
                    if item_id:
                        remove_from_failed_urls(output_dir, item_id)
                    if archive_path and item_id:
                        add_arch_fn(archive_path, item_id, plat or "media")
                        archive_set.add(f"{plat or 'media'} {item_id}")
                        if local_files:
                            record_archived_file(abs_output_dir, plat or "media", item_id, local_files[-1])
                    if ledger:
                        ledger.mark_completed(item_id or url, url)
                    status_lbl = "DONE"
                    log_msg = f"[W{worker_id}] Finished: {display_name}"
                elif s_skip_tot > 0 and s_fail_tot == 0:
                    skipped += s_skip_tot
                    remove_from_failed_urls(output_dir, url)
                    if item_id:
                        remove_from_failed_urls(output_dir, item_id)
                    if ledger:
                        ledger.mark_completed(item_id or url, url)
                    status_lbl = "SKIP"
                    log_msg = f"[W{worker_id}] Skipped: {display_name}"
                else:
                    failed += max(1, s_fail_tot)
                    if url not in failed_urls_list:
                        failed_urls_list.append(url)
                    code, detail, _ = classify_error(last_err or w_logger.get_last_error())
                    failed_reasons[url] = {"code": code, "detail": detail}
                    logger.warning(
                        "Download failed [%s] %s | platform=%s mode=%s quality=%s",
                        code,
                        detail,
                        detected_plat,
                        mode,
                        video_quality,
                    )
                    if ledger:
                        ledger.mark_failed(url, f"[{code}] {detail}")
                    status_lbl = "FAIL"
                    log_msg = f"[W{worker_id}] [{code}] {detail} ({display_name})"

            dashboard.finish_slot(worker_id, index, status=status_lbl, log_msg=log_msg)
        finally:
            try:
                w_session.close()
            except Exception:
                pass
            slot_pool.put(worker_id)

    try:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(_worker_task, idx, u) for idx, u in enumerate(cleaned_urls, 1)]
            for fut in as_completed(futures):
                try:
                    fut.result()
                except KeyboardInterrupt:
                    cancel_event.set()
                    break
    except KeyboardInterrupt:
        cancel_event.set()

    return successful, skipped, failed, failed_urls_list, failed_reasons, cancel_event.is_set()


def download_urls(
    urls: list[str],
    output_dir: str = DEFAULT_OUTPUT_DIR,
    browser: str | None = None,
    cookie_file: str | None = None,
    mode: str = "video",
    video_quality: str = "best",
    audio_format: str = "mp3",
    audio_quality: str = "192",
    delay: float = 2.0,
    use_aria2: bool = False,
    normalize: bool = False,
    transcode: bool = False,
    proxy: str | None = None,
    smart_filters: dict | None = None,
    embed_metadata: bool | None = None,
    is_bulk: bool = False,
    use_archive: bool | None = None,
    clip_range: str | None = None,
    subtitles: bool = False,
    initial_skipped: int = 0,
    use_checkpoint: bool = True,
    sponsorblock: str | None = None,
    dry_run: bool = False,
    cookie_policy: str | None = None,
    prefetched_info: dict[str, dict] | None = None,
    workers: int | None = None,
    filename_template: str | None = None,
    split_chapters: bool = False,
    organize_mode: str | None = None,
    speed_limit: str | None = None,
):
    """Batch download URLs across all supported platforms."""
    summary_fn = _facade_attr("print_summary_table", print_summary_table)
    add_arch_fn = _facade_attr("add_to_archive", add_to_archive)
    disk_presence_fn = _facade_attr("check_disk_presence", check_disk_presence)

    cleaned_urls = [u.strip() for u in urls if u.strip() and not u.strip().startswith("#")]
    if not cleaned_urls:
        if initial_skipped > 0:
            summary_fn(
                total=initial_skipped, succeeded=0, skipped=initial_skipped,
                failed=0, output_dir=output_dir, failed_urls_list=[],
            )
            return (0, 0, initial_skipped)
        console.print("[bold red][!] No valid URLs provided for download.[/bold red]")
        return (0, 0, 0)

    if dry_run:
        return run_dry_run_preview(cleaned_urls, output_dir, mode, use_archive, initial_skipped)

    if embed_metadata is None:
        embed_metadata = resolve_embed_metadata()
    if use_archive is None:
        use_archive = resolve_archive_policy(is_bulk=is_bulk)

    active_workers = max(1, min(8, int(workers if workers is not None else config_mgr.get_default_workers())))
    active_template = filename_template if filename_template is not None else config_mgr.get_filename_template()

    reset_missing_decision_cache()
    os.makedirs(output_dir, exist_ok=True)
    abs_output_dir = os.path.abspath(output_dir)
    archive_path = os.path.join(output_dir, HISTORY_FILE)
    archive_set = get_archive_set(archive_path) if use_archive else set()

    console.print(f"[bold cyan][*] Starting process for {len(cleaned_urls)} URL(s)...[/bold cyan]")
    console.print(f"[dim][FOLDER] Destination Directory:[/dim] [bold white]{abs_output_dir}[/bold white]")
    console.print(f"[dim][ARCHIVE] Download history tracking {'active' if use_archive else 'disabled'}[/dim]")
    if active_workers > 1:
        console.print(f"[dim][WORKERS] Parallel mode active: {active_workers} concurrent worker(s)[/dim]")

    if mode == "audio":
        console.print(f"[bold magenta][AUDIO] Mode:[/bold magenta] Audio Only ([bold cyan]{format_audio_quality_label(audio_format, audio_quality)}[/bold cyan])")
    elif video_quality and video_quality != "best":
        console.print(f"[bold green][VIDEO] Mode:[/bold green] Video ([bold cyan]{video_quality}p max cap[/bold cyan])")
    else:
        console.print("[bold green][VIDEO] Mode:[/bold green] Video ([bold cyan]Best Available / Full HD / 4K[/bold cyan])")
    if embed_metadata:
        console.print("[dim][METADATA] Auto-embedding cover art & track metadata active[/dim]")

    effective_policy = resolve_effective_policy(cookie_file, browser, cookie_policy, config_mgr.get_cookie_policy())
    cookie_file = resolve_batch_cookie_file(cleaned_urls, cookie_file, effective_policy)
    cj = None
    if effective_policy == "public_first" and not cookie_file:
        console.print("[dim][AUTH] Public-first mode: trying anonymous first, silent cookie fallback if needed[/dim]")
    if cookie_file and os.path.isfile(cookie_file):
        cj = load_cookie_jar(cookie_file)
        if cj:
            console.print(f"[bold green][OK] Loaded cookies from:[/bold green] [dim]{cookie_file}[/dim]")

    active_organize_mode = organize_mode if organize_mode in ("flat", "by_platform", "by_platform_and_creator") else config_mgr.get_organize_mode()
    downloaded_files_batch: list[str] = []
    batch_dir_indexes: dict[str, DirectoryIndex] = {}

    def _get_dir_index(target_dir: str) -> DirectoryIndex:
        key = os.path.abspath(target_dir)
        idx = batch_dir_indexes.get(key)
        if idx is None:
            idx = DirectoryIndex(key)
            batch_dir_indexes[key] = idx
        return idx

    successful = 0
    skipped = initial_skipped
    failed = 0
    failed_urls_list: list[str] = []
    failed_reasons: dict[str, dict[str, str]] = {}
    ledger: SessionCheckpointLedger | None = None
    checkpoint_file: str | None = None
    was_cancelled = False

    if archive_path and archive_set and len(cleaned_urls) > 1:
        pending_cleaned: list[str] = []
        upfront_skipped = 0
        upfront_tokens: list[str] = []
        for u in cleaned_urls:
            plat, iid = extract_url_item_id(u)
            check_dir = abs_output_dir
            if active_organize_mode in ("by_platform", "by_platform_and_creator"):
                detected_p = plat or detect_url_platform(u)
                check_dir = resolve_organized_dir(
                    abs_output_dir,
                    "Media" if detected_p == "generic" else detected_p,
                    mode="by_platform",
                )
            dir_index = _get_dir_index(check_dir)
            if iid and is_archived(archive_set, iid, plat or "media", output_dir=check_dir, mode=mode, prompt_missing=False, dir_index=dir_index):
                upfront_skipped += 1
                skipped += 1
                upfront_tokens.extend([u, iid])
            else:
                pending_cleaned.append(u)
        if upfront_tokens:
            remove_many_from_failed_urls(abs_output_dir, upfront_tokens)
        if upfront_skipped > 0:
            console.print(f"[bold blue][ARCHIVE] {upfront_skipped} items already in archive & verified on disk (skipped upfront).[/bold blue]")
            cleaned_urls = pending_cleaned
            if not cleaned_urls:
                console.print("[bold green][DONE] All items are already downloaded and physically verified on disk![/bold green]")
                summary_fn(total=max(len(urls), successful + skipped + failed), succeeded=successful, skipped=skipped, failed=failed, output_dir=output_dir, failed_urls_list=[])
                return (successful, skipped, failed)

    if use_checkpoint and len(cleaned_urls) > 1 and os.path.isdir(abs_output_dir):
        checkpoint_file = os.path.join(abs_output_dir, ".download_checkpoint.json")
        ledger = SessionCheckpointLedger(checkpoint_file)
        ledger.initialize_batch(cleaned_urls)

    dashboard = RichLiveDownloadDashboard(console)
    dashboard.set_output_dir(abs_output_dir)

    if active_workers > 1 and len(cleaned_urls) > 1:
        dashboard.init_queue(cleaned_urls)
        dashboard.start()
        try:
            p_dl, p_skip, p_fail, failed_urls_list, failed_reasons, was_cancelled = _run_parallel_batch(
                cleaned_urls=cleaned_urls, workers=active_workers,
                output_dir=output_dir, abs_output_dir=abs_output_dir,
                archive_path=archive_path, archive_set=archive_set,
                organize_mode=active_organize_mode, active_template=active_template,
                mode=mode, video_quality=video_quality,
                audio_format=audio_format, audio_quality=audio_quality,
                delay=delay, embed_metadata=embed_metadata,
                sponsorblock=sponsorblock, clip_range=clip_range,
                subtitles=subtitles, split_chapters=split_chapters,
                smart_filters=smart_filters,
                proxy=proxy, use_aria2=use_aria2,
                cookie_file=cookie_file, browser=browser, cj=cj,
                effective_policy=effective_policy, prefetched_info=prefetched_info,
                dashboard=dashboard, ledger=ledger,
                add_arch_fn=add_arch_fn, disk_presence_fn=disk_presence_fn,
                downloaded_files_batch=downloaded_files_batch,
                batch_dir_indexes=batch_dir_indexes,
                speed_limit=speed_limit,
            )
            successful += p_dl
            skipped += p_skip
            failed += p_fail
        finally:
            dashboard.stop()
    else:
        initial_plat = detect_url_platform(cleaned_urls[0]) if cleaned_urls else "Media"

        def _collect_finished(d: dict) -> None:
            if d.get("status") == "finished":
                fn = d.get("filename") or d.get("info_dict", {}).get("_filename") or d.get("info_dict", {}).get("filepath")
                if fn:
                    abs_fn = os.path.abspath(fn)
                    if abs_fn not in downloaded_files_batch:
                        downloaded_files_batch.append(abs_fn)

        ydl_logger = YtdlQuietLogger(dashboard)
        ydl_opts, cleaned_urls = build_ydl_options(
            cleaned_urls=cleaned_urls, abs_output_dir=abs_output_dir,
            initial_plat=initial_plat, organize_mode=active_organize_mode,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            embed_metadata=embed_metadata, sponsorblock=sponsorblock,
            clip_range=clip_range, subtitles=subtitles,
            smart_filters=smart_filters, proxy=proxy,
            use_aria2=use_aria2, cookie_file=cookie_file, browser=browser,
            ydl_logger=ydl_logger, progress_hook=dashboard.hook,
            postprocessor_hook=dashboard.postprocessor_hook,
            finished_collector=_collect_finished,
            filename_template=active_template,
            split_chapters=split_chapters,
            speed_limit=speed_limit,
            ffmpeg_progress_cb=dashboard.update_merge_progress,
        )

        session = requests.Session()
        adapter = HTTPAdapter(pool_connections=10, pool_maxsize=10)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        if cj:
            session.cookies.update(cj)
        if proxy:
            session.proxies = {"http": proxy, "https": proxy}

        ydl = None
        ydl_entered = False
        try:
            ydl = yt_dlp.YoutubeDL(ydl_opts)
            if ydl.cookiejar:
                session.cookies.update(ydl.cookiejar)
        except Exception as e:
            session.close()
            console.print(f"[bold red][-] Error initializing engine: {e}[/bold red]")
            return

        try:
            dashboard.init_queue(cleaned_urls)
            dashboard.start()
            ydl_entered = True
            with ydl:
                for index, url in enumerate(cleaned_urls, 1):
                    if check_cancel_requested():
                        was_cancelled = True
                        break

                    plat, item_id = extract_url_item_id(url)
                    detected_plat = plat or detect_url_platform(url)
                    plat_name = detected_plat.capitalize() if detected_plat != "generic" else "Media"
                    display_name = f"{plat_name} {item_id}" if item_id else url

                    if active_organize_mode in ("by_platform", "by_platform_and_creator"):
                        item_output_dir = resolve_organized_dir(abs_output_dir, "Media" if detected_plat == "generic" else detected_plat, mode="by_platform")
                        os.makedirs(item_output_dir, exist_ok=True)
                        abs_item_output_dir = item_output_dir
                        tmpl = resolve_ydl_outtmpl(
                            abs_output_dir, detected_plat, active_organize_mode,
                            filename_template=active_template,
                            quality_hint=audio_quality if mode == "audio" else video_quality,
                        )
                        if isinstance(ydl.params, dict):
                            if isinstance(ydl.params.get("outtmpl"), dict):
                                ydl.params["outtmpl"]["default"] = tmpl
                            else:
                                ydl.params["outtmpl"] = tmpl
                            ydl.params["paths"] = {
                                "home": abs_item_output_dir,
                                "temp": abs_item_output_dir,
                                "chapter": abs_item_output_dir,
                            }
                    else:
                        item_output_dir = output_dir
                        abs_item_output_dir = abs_output_dir

                    q_badge = format_audio_quality_label(audio_format, audio_quality) if mode == "audio" else video_quality
                    dashboard.set_batch(current=index, total=len(cleaned_urls), done=successful, skip=skipped, fail=failed)
                    dashboard.start_item(index, title=display_name, platform=plat_name, mode=mode.upper(), quality=q_badge)

                    if item_id and is_archived(archive_set, item_id, plat or "media", output_dir=item_output_dir, mode=mode, dir_index=_get_dir_index(item_output_dir)):
                        if not sys.stdout.isatty():
                            console.print(f"[bold blue]  [>>] [SKIPPED] Already downloaded & verified on disk ({plat.title() if plat else 'Media'} ID: {item_id})[/bold blue]")
                        skipped += 1
                        remove_from_failed_urls(output_dir, url)
                        if item_id:
                            remove_from_failed_urls(output_dir, item_id)
                        if ledger:
                            ledger.mark_completed(item_id or url, url)
                        dashboard.finish_item(index, status="SKIP", log_msg=f"Skipped: already in archive ({display_name})", done=successful, skip=skipped, fail=failed)
                        continue

                    if not sys.stdout.isatty():
                        console.print(f"[bold cyan]{'=' * 60}[/bold cyan]")
                        console.print(f"[bold cyan][{index}/{len(cleaned_urls)}] Processing:[/bold cyan] [bold white]{url}[/bold white]")
                        console.print(f"[bold cyan]{'=' * 60}[/bold cyan]")
                    else:
                        dashboard.refresh(force=True)

                    prev_successful, prev_skipped, prev_failed = successful, skipped, failed
                    prev_files_len = len(downloaded_files_batch)
                    max_retries = 3
                    last_item_error = ""
                    item_prefetch = prefetched_info.get(url) if prefetched_info else None
                    ydl_logger.reset_error()

                    for attempt in range(1, max_retries + 1):
                        try:
                            dashboard.poll_live_keys()
                            s_dl, s_skip, s_fail, err_msg, retryable = dispatch_platform_url(
                                url=url, item_output_dir=item_output_dir,
                                abs_item_output_dir=abs_item_output_dir,
                                item_id=item_id, display_name=display_name,
                                ydl=ydl, session=session,
                                archive_path=archive_path, archive_set=archive_set,
                                mode=mode, video_quality=video_quality,
                                audio_format=audio_format, audio_quality=audio_quality,
                                delay=delay, smart_filters=smart_filters,
                                dashboard=dashboard, ydl_logger=ydl_logger,
                                effective_policy=effective_policy,
                                item_prefetch=item_prefetch,
                                downloaded_files_batch=downloaded_files_batch,
                                disk_presence_fn=disk_presence_fn,
                            )
                            if err_msg:
                                last_item_error = err_msg
                            if retryable and attempt < max_retries:
                                code, detail, _ = classify_error(err_msg)
                                wait_sec = (2, 5, 12)[min(attempt - 1, 2)]
                                dashboard.add_log("[WARN]", f"[{code}] {detail} - retry {attempt}/{max_retries} in {wait_sec}s")
                                dashboard.refresh(force=True)
                                ydl_logger.reset_error()
                                if interruptible_sleep(wait_sec):
                                    was_cancelled = True
                                    break
                                continue
                            successful += s_dl
                            skipped += s_skip
                            if s_fail > 0:
                                failed += s_fail
                                if url not in failed_urls_list:
                                    failed_urls_list.append(url)
                                code, detail, _ = classify_error(last_item_error)
                                failed_reasons[url] = {"code": code, "detail": detail}
                            break
                        except SkipItemRequested:
                            skipped += 1
                            if not sys.stdout.isatty():
                                console.print(f"[bold yellow]  [>>] [SKIPPED] User skipped item: {display_name}[/bold yellow]")
                            break
                        except Exception as e:
                            err_str = str(e)
                            if "skipped by user hotkey" in err_str.lower():
                                skipped += 1
                                break
                            last_item_error = err_str
                            code, detail, retryable = classify_error(err_str)
                            if retryable and attempt < max_retries:
                                wait_sec = (2, 5, 12)[min(attempt - 1, 2)]
                                if not sys.stdout.isatty():
                                    console.print(f"[bold yellow]  [!] [{code}] {detail}. Retrying in {wait_sec}s ({attempt}/{max_retries})...[/bold yellow]")
                                dashboard.add_log("[WARN]", f"[{code}] {detail} - retry {attempt}/{max_retries} in {wait_sec}s")
                                dashboard.refresh(force=True)
                                if interruptible_sleep(wait_sec):
                                    was_cancelled = True
                                    break
                            else:
                                if not sys.stdout.isatty():
                                    console.print(f"[bold red][-] [{code}] {detail} ({url})[/bold red]")
                                dashboard.add_log("[FAIL]", f"[{code}] {detail} ({display_name})")
                                break

                    if successful > prev_successful:
                        _get_dir_index(item_output_dir).refresh()
                        remove_from_failed_urls(output_dir, url)
                        if item_id:
                            remove_from_failed_urls(output_dir, item_id)
                        if archive_path and item_id:
                            add_arch_fn(archive_path, item_id, plat or "media")
                            if archive_set is not None:
                                archive_set.add(f"{plat or 'media'} {item_id}")
                            if len(downloaded_files_batch) > prev_files_len:
                                record_archived_file(abs_output_dir, plat or "media", item_id, downloaded_files_batch[-1])
                        if ledger:
                            ledger.mark_completed(item_id or url, url)
                        dashboard.finish_item(index, status="DONE", log_msg=f"Finished: {display_name}", done=successful, skip=skipped, fail=failed)
                    elif skipped > prev_skipped and failed == prev_failed:
                        remove_from_failed_urls(output_dir, url)
                        if item_id:
                            remove_from_failed_urls(output_dir, item_id)
                        if ledger:
                            ledger.mark_completed(item_id or url, url)
                        dashboard.finish_item(index, status="SKIP", log_msg=f"Skipped: {display_name}", done=successful, skip=skipped, fail=failed)
                    else:
                        if failed == prev_failed:
                            failed += 1
                        if url not in failed_urls_list:
                            failed_urls_list.append(url)
                        if url not in failed_reasons:
                            code, detail, _ = classify_error(last_item_error or ydl_logger.get_last_error())
                            failed_reasons[url] = {"code": code, "detail": detail}
                        rsn = failed_reasons[url]
                        logger.warning(
                            "Download failed [%s] %s | platform=%s mode=%s quality=%s",
                            rsn["code"],
                            rsn["detail"],
                            detected_plat,
                            mode,
                            video_quality,
                        )
                        if ledger:
                            ledger.mark_failed(url, f"[{rsn['code']}] {rsn['detail']}")
                        dashboard.finish_item(index, status="FAIL", log_msg=f"[{rsn['code']}] {rsn['detail']} ({display_name})", done=successful, skip=skipped, fail=failed)

                    if index < len(cleaned_urls) and delay > 0:
                        dashboard.add_log("[INFO]", f"Cooldown pause ({delay}s)...")
                        if interruptible_sleep(delay):
                            was_cancelled = True
                            break
        finally:
            dashboard.stop()
            if ydl is not None and not ydl_entered:
                try:
                    ydl.close()
                except Exception:
                    pass
            try:
                session.close()
            except Exception:
                pass

    run_media_post_pipeline(downloaded_files_batch, normalize, transcode, audio_format, audio_quality)

    if failed == 0 and not was_cancelled and ledger is not None and checkpoint_file and os.path.isfile(checkpoint_file):
        try:
            os.remove(checkpoint_file)
        except OSError:
            pass

    summary_fn(
        total=max(len(cleaned_urls) + initial_skipped, successful + skipped + failed),
        succeeded=successful, skipped=skipped, failed=failed,
        output_dir=output_dir, failed_urls_list=failed_urls_list,
        failed_reasons=failed_reasons,
    )
    return (successful, skipped, failed)
