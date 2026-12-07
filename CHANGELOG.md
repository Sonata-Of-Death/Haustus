# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.2.0] - 2026-12-07

### Added
- **Headless Core Bridge (`core/ui_bridge.py`):** Decoupled `core/archive.py` and `core/cookies.py` from `ui/` via optional callback registration in `ui/theme.py` and `ui/components.py`, allowing all `core/` modules to run headlessly.
- **Auto-Resolved Worldline (`core/constants.py`):** Added `_format_worldline()` and `_resolve_worldline()` to derive `A7_WORLDLINE` dynamically from installed package metadata or `pyproject.toml`.
- **Smart Auto-Organize (`core/config.py`, `core/archive.py`, `features/downloader.py`):** Added persistent `organize_mode` (`flat`, `by_platform`, `by_platform_and_creator`) and `resolve_organized_dir()` with creator subfolder templates.
- **SponsorBlock & Language Preferences (`core/ytdl_format.py`, `features/downloader.py`, `platforms/youtube.py`, `haustus.py`):** Added `get_sponsorblock_postprocessors()`, `--sponsorblock` CLI flag (`disabled`, `sponsors_only`, `all_non_music`), `preferred_audio_lang` track preference, and `preferred_sub_langs` subtitle patterns, exposed in `features/settings.py`.
- **System Diagnostics & Batch Preview (`core/doctor.py`, `features/downloader.py`, `haustus.py`):** Added headless `run_diagnostics()` with `--doctor` Rich diagnostics table (including clipboard backend and headless display detection) and `--dry-run` batch archive preview (`DirectoryIndex` scan with zero downloads or writes).
- **Interactive Clipboard Watcher (`core/clipboard.py`, `features/clipboard_watcher.py`, `haustus.py`):** Added cross-platform clipboard polling (`ctypes` Win32 / `pbpaste` / `wl-paste` / `xclip` / `xsel`), `ClipboardQueue` deduplication/filtering, live Rich queue UI (`[Space]`, `[X/Del]`, `[A]`, `[P]`, `[F]`, `[D]`, `[Q/Esc]`), Auto/Queue modes, `--watch` CLI flag, and Main Menu `[A]` entry.
- **Local Media Tools Suite (`core/media.py`, `features/local_media.py`, `haustus.py`):** Added headless `extract_audio()`, `convert_format()`, and `trim_media()` helpers to `MediaMaestro` and unified `[B] Local Media Tools` menu covering 6 offline tools (Extract Audio, Convert Format, Compress/Transcode HEVC/AV1, Trim/Clip, EBU R128 Audio Mastering, Edit Metadata & Cover Art).
- **History Browser & One-Click Retry Failed (`core/archive.py`, `features/history_browser.py`, `haustus.py`):** Added `list_recent_history()` and `list_failed_urls()`, interactive `[C] History & Retry Failed` menu, and `--retry-failed` CLI flag.
- **Python 3.14 Support (`pyproject.toml`, `.github/workflows/ci.yml`):** Added Python 3.14 classifier and CI matrix coverage.

### Changed & Improved
- **Parallel Gallery Downloads (`platforms/reddit.py`, `platforms/instagram.py`):** Upgraded multi-image Reddit galleries and Instagram photo carousels to download concurrently via `ThreadPoolExecutor(max_workers=4)` while preserving deterministic filenames.
- **Settings Overview (`features/settings.py`):** Updated `render_current_settings_panel()` to display active `Organize` and `SponsorBlock` states alongside sub-menus for languages, organization, SponsorBlock, and clipboard watcher settings.

## [1.1.0] - 2026-11-29

### Added
- **Batch Auto-Resume Checkpointing (`features/downloader.py`, `core/resilience.py`):** Added atomic `.download_checkpoint.json` tracking for multi-URL batches via `SessionCheckpointLedger` (`completed_urls` deduplication and automatic cleanup upon clean batch completion).
- **Opt-In Debug File Logging (`core/logging_utils.py`, `haustus.py`):** Added `--debug` CLI flag (and `HAUSTUS_DEBUG=1` env var) enabling a private rotating file logger (`logs/haustus.log`, `0o600` on POSIX) with automatic secret redaction for session cookies, auth headers, and proxy credentials.
- **Resilient yt-dlp Network Defaults (`core/ytdl_format.py`, `platforms/`):** Added `apply_resilient_ytdl_defaults()` providing `socket_timeout`, `retries`, `fragment_retries`, `extractor_retries`, and `concurrent_fragment_downloads=4` defaults across yt-dlp options.
- **POSIX Keyboard & Non-Freezing Dashboard (`ui/dashboard.py`, `ui/components.py`, `ui/theme.py`):** Added background dashboard heartbeat thread to keep timers, ETA, and `[P]`/`[S]`/`[Q]`/`[Esc]` hotkeys responsive during FFmpeg merges or network stalls, plus non-blocking POSIX `termios` keyboard handling.
- **macOS CI Coverage (`.github/workflows/ci.yml`):** Added `macos-latest` to the GitHub Actions test matrix alongside `ubuntu-latest` and `windows-latest`.
- **PyPI Update Notifier (`core/updater.py`, `haustus.py`):** Added a non-blocking PyPI update check (24h local cache in private state directory, opt-out via `HAUSTUS_NO_UPDATE_CHECK=1`, silent network failure) and a subtle notice row inside the interactive main menu details panel.

### Changed & Improved
- **O(N+M) Archive Scanning & Batch Cleanup (`core/archive.py`):** Introduced `DirectoryIndex` to scan target output directories once per batch and `remove_many_from_failed_urls()` to batch-prune resolved entries from `failed_urls.txt` in a single pass.
- **HTTP Connection Pooling & Resource Cleanup (`core/cookies.py`, `features/downloader.py`):** Reused `requests.Session()` instances across platform requests and ensured proper session teardown after use.
- **Media Processing & Multi-Format Tagging (`core/media.py`):** Added `-nostdin` and explicit subprocess timeouts across FFmpeg invocations, Intel QSV hardware acceleration with automatic software encoding fallback in `transcode_video()`, and metadata/cover-art tagging for `.m4a`/`.mp4`, `.flac`, `.opus`, and `.wav` in `tag_audio_file()`.
- **Private Cookie & Session Storage (`core/config.py`):** Moved ephemeral cookie and session directories from shared system temp into private per-user directories (`0o700` directory / `0o600` file permissions on POSIX) and unified filename sanitization in `delete_cookie_profile()`.

### Fixed
- **Thread Safety & Engine Hardening (`core/engine.py`, `core/resilience.py`):** Added locking and slot reservation to `TokenBucketLimiter.acquire()`, synchronized `SessionCheckpointLedger` state and atomic disk writes with a lock, fixed RFC 2822 `Retry-After` parsing (`datetime.now(timezone.utc)`), enforced `check_circuit()` inside retry loops, added `postprocessor_hooks` and `requested_downloads` filepath resolution, and guarded against `None` returns from `ydl.extract_info()`.

## [1.0.0]

### Added
- Initial public release of Haustus with 11 dedicated platform handlers (Instagram, TikTok, YouTube, X/Twitter, SoundCloud, Reddit, Facebook, Pinterest, Twitch, Threads, Spotify) and generic fallback support.
- Rich terminal user interface with live download dashboard, queue view, audio mastering (EBU R128 normalization), hardware-accelerated video transcoding, and ID3/MP4 cover art tagging.
- Multi-profile cookie management, rate-limited download engine, and GitHub Actions CI pipeline.
