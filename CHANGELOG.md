# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.4.2] - 2027-01-02

### Fixed
- **Instagram duplicate cookie lookup (`core/cookie_store/netscape.py`, `platforms/instagram.py`, `platforms/instagram_stories.py`):** Added duplicate-safe `get_cookie_value()` with domain preference so Instagram Reposts, Saved Posts, and Stories no longer raise `CookieConflictError` when a cookie jar contains multiple entries for `ds_user_id` or `csrftoken`.
- **TUI duplication on terminal resize (`ui/theme.py`, `ui/components.py`, `ui/quality.py`, `features/local_media.py`, `features/clipboard_watcher.py`, `features/settings_menu/overview.py`, `ui/live_dashboard/`):** Moved interactive menus, Settings, quality selectors, Clipboard Watcher, and log viewers to the Alternate Screen Buffer with synchronized ANSI redraws, live resize polling, height clamping, adaptive grids, and viewport scrolling for short terminals.
- **Chapter splitting output path (`features/download_pipeline/worker.py`, `features/download_pipeline/runner.py`, `platforms/youtube.py`):** Configured yt-dlp `paths["home"]` and `paths["chapter"]` so `--split-chapters` writes chapter files into the selected download directory instead of the current working directory.
- **Lossless audio header label (`features/download_pipeline/runner.py`):** Used `format_audio_quality_label()` so WAV and FLAC runs display `(Lossless)` instead of a bitrate suffix.

## [1.4.1] - 2026-12-30

### Fixed
- **Legacy `config.json` migration (`core/config.py`):** Stopped `ConfigManager` from writing a blank default `state/config.json` on read-only initialization, and allowed migrating a legacy working-directory `config.json` when the existing `state/config.json` still contains untouched defaults (such as after running `v1.4.0` from another directory). User-modified state files are never overwritten.

## [1.4.0] - 2026-12-29

### Added
- **Native Instagram Stories & Highlights Browser (`core/urls.py`, `platforms/instagram_stories.py`, `features/profile.py`, `features/download_pipeline/dispatch.py`, `haustus.py`):** Browse and download active 24h Stories and all Highlights directly by `@username` without needing a link (plus direct Story/Highlight URL support), capturing both photos and videos at maximum resolution with an interactive A7 table/picker, per-highlight subfolders, public-first cookie fallback, archive deduplication, and audio extraction mode.
- **Built-In Self-Updater (`core/updater.py`, `haustus.py`):** Added `haustus update [--force]` and `haustus --update` with automatic `pip` / `pipx` / `uv tool` detection, editable git checkout protection, cache clearing, and Windows binary lock handling. Updated the in-app `[UPDATE]` banner notice to show `haustus update`.
- **Download Presets (`core/presets.py`, `features/presets.py`, `ui/quality.py`, `haustus.py`):** Added atomic `presets.json` storage with 5 built-in presets (`4k-archive`, `podcast-mp3`, `music-flac`, `data-saver`, `shorts-fast`), interactive CRUD menu `[E]`, Pre-Flight `[P]` selector, and `--preset` / `--preset-list` CLI flags.
- **Haustus Doctor Sanitized ZIP Bundle & Always-On Rotating Logs (`core/doctor.py`, `features/doctor.py`, `core/logging_utils.py`, `haustus.py`):** Added standard-library `.zip` support bundle export (`summary.txt`, `diagnostics.json`, `config_sanitized.json`, redacted rotating logs, and failed URL ledgers) via Main Menu `[F]` and `--doctor` / `--doctor-output`. Enabled always-on rotating `INFO` logs (`backupCount=2`, up to 6 MB), an idempotent `sys.excepthook` crash logger, and automatic failure logging.
- **Real-Time FFmpeg Merge Progress (`ui/live_dashboard/ffmpeg_progress.py`, `ui/live_dashboard/`):** Added live FFmpeg merge and conversion progress tracking. Single-item downloads update both top and side progress bars; multi-item batches update only the worker slot bar so the overall `BATCH` bar stays accurate.
- **Chapter Splitting & History Browser Upgrades (`core/ytdl_format.py`, `core/archive_store/ledger.py`, `features/history_browser.py`):** Added `--split-chapters` (and Pre-Flight `[K]`) plus interactive History Browser search, platform/status filtering, missing-entry pruning, and failed URL clearing.
- **Session Health Check (`core/cookie_store/`, `features/settings_menu/`, `haustus.py`):** Added concurrent cookie health verification across all 11 platforms with `--check-sessions`.
- **A7 Architecture Diagrams (`assets/architecture-dark.svg`, `assets/architecture-light.svg`):** Replaced the README ASCII architecture diagram with adaptive dark/light A7 SVG diagrams.

### Changed & Improved
- **Modular Core Packages (`core/archive_store/`, `features/settings_menu/`, `ui/live_dashboard/`):** Decomposed `core/archive.py`, `features/settings.py`, and `ui/dashboard.py` into focused modular packages.
- **Startup, Probing & YouTube Playlist Speedups (`haustus.py`, `core/media.py`, `ui/quality.py`, `platforms/youtube.py`):** Deferred CLI and feature imports, lazy-loaded `MediaMaestro` and FFmpeg discovery, cached single-media probes with `noplaylist`, and added `ytInitialData` parsing with disk caching and async prefetch for YouTube playlists.
- **Upgraded Subscriptions (`core/subscriptions.py`, `features/subscriptions.py`, `haustus.py`):** Added per-feed quality/template/preset/`date_after` overrides, Edit Subscription submenu, parallel flat feed discovery, and `--sync-only`.
- **Per-User Persistent Configuration (`core/config.py`, `haustus.py`):** Moved `config.json` into the private per-user state directory with one-time legacy CWD migration, enforced `CLI > preset > config > fallback` priority, and kept CLI `--speed-limit` non-mutating.
- **RF64 WAV Support (>4 GiB) (`core/ytdl_format.py`, `core/media.py`, `platforms/spotify.py`):** Enabled FFmpeg `-rf64 auto` so uncompressed PCM WAV files exceeding the 4 GiB RIFF header limit (~6h 12m at 48 kHz 16-bit stereo) write valid 64-bit RF64 WAV headers with zero lossy conversion.

### Fixed
- **Pre-Flight Per-Download Edits & Estimated Size (`ui/quality.py`, `ui/components.py`, `ui/theme.py`):** Drained stale input buffers, fixed POSIX bare-Esc hangs, clamped right-hand panel width, kept Pre-Flight folder edits non-mutating, preserved values on Esc, added a probe spinner, labeled lossless WAV/FLAC properly, and displayed dynamic `Est. Size` for video, audio, and clipped ranges.
- **Platform Handlers & Media Hygiene (`platforms/`, `core/archive_store/media_io.py`, `core/ytdl_format.py`):** Preserved SponsorBlock, chapter splitting, and subtitle embedders in `merge_extra_postprocessors()`, fixed creator target directory resolution, added WAV tagging and skipped unsupported `EmbedThumbnail` on `.wav`, scoped TikTok `Referer` headers with speed pacing, closed `requests.Session` instances via context managers, and fixed SoundCloud/Spotify saved audio modes.

## [1.3.0] - 2026-12-24

### Added
- **Subscriptions & Sync All (`core/subscriptions.py`, `features/subscriptions.py`, `haustus.py`):** Save favorite channels, playlists, and creator profiles in atomic `subscriptions.json` storage and download only newly added unarchived items in one click via Main Menu `[D]` or `--sync`, `--sync-add`, `--sync-name`, `--sync-list`, and `--sync-remove`.
- **Parallel Multi-Video Downloads & Multi-Slot Dashboard (`features/download_pipeline/`, `ui/dashboard.py`, `ui/quality.py`):** Added `--workers N` (`1`-`8`, default `1`, configurable in Settings and Pre-Flight `[W]`) with isolated `yt-dlp` and `requests.Session` instances per worker, shared domain token-bucket rate limiters, and a multi-slot `ACTIVE DOWNLOADS` panel displaying up to 4 concurrent video progress bars and aggregate speed. Routed `--parallel` to `--workers 4`.
- **Custom Filename Templates (`core/naming.py`, `core/archive.py`, `platforms/`, `features/settings.py`):** Added user-defined naming templates (`[Title]`, `[Creator]`, `[Date]`, `[Platform]`, `[ID]`, `[Index]`, `[Quality]`), presets, validation, live preview, `--template` CLI flag, full wiring across all 11 specialized platform handlers, and `.download_history_map.json` sidecar tracking so disk verification stays accurate even when templates omit `[ID]`.
- **Non-Blocking Live Full-Log Viewer (`ui/dashboard.py`):** Added `[L]` overlay during active downloads displaying full word-wrapped, untruncated logs while downloads continue uninterrupted.
- **Structured Failure Diagnostics (`core/resilience.py`, `core/archive.py`, `ui/theme.py`, `features/history_browser.py`):** Added `DownloadResult`, `classify_error()`, and `.failed_reasons.json` persistence to record and display exact failure reason codes with automatic backoff retries on transient errors.
- **Advanced CI & Python 3.15 Support (`pyproject.toml`, `.github/workflows/ci.yml`):** Enabled `mypy`, branch `coverage`, and `twine check` in GitHub Actions, resolved type annotations across all 67 source files, and added Python 3.15 to classifiers and CI matrix.

### Changed & Improved
- **Modular Architecture (`core/cookie_store/`, `features/download_pipeline/`):** Decomposed `core/cookies.py` and `features/downloader.py` into focused, maintainable packages behind thin compatibility facades.
- **Public-First Cookie Strategy (`core/config.py`, `features/`, `platforms/youtube.py`, `platforms/instagram.py`):** Defaulted non-auth workflows to anonymous-first downloads with silent automatic fallback to platform cookies only on failure, reserving eager cookies for auth-required collections.
- **Fetching & Pre-Download Speedups (`ui/quality.py`, `platforms/youtube.py`, `platforms/tiktok.py`, `features/download_pipeline/`):** Reused prefetched single-video metadata, enabled `extract_flat="in_playlist"` for playlists and profiles, scoped `remote_components` to YouTube URLs, made the YouTube playlist picker non-blocking with a 10-minute cache and `[LOAD]` button, reduced `tikwm.com` timeout to 6s with a 60s circuit breaker, and reused `DirectoryIndex` across batches.
- **Top-Banner Update Notification (`ui/theme.py`, `ui/components.py`, `haustus.py`):** Moved the `[UPDATE]` notice out of the side `DETAILS` panel into the top banner box with prominent styling and dynamic refresh.

### Fixed
- **Windows Log Scrolling & Accidental Pause (`ui/dashboard.py`):** Fixed split Windows extended scancode reads (`\xe0` + `P`) and isolated live keyboard polling to the background thread so scrolling with Down Arrow never triggers `[P] Pause`.
- **Duplicated Progress Panels (`ui/dashboard.py`):** Switched the live download dashboard to the terminal Alternate Screen Buffer with synchronized output, stderr log capture, and strict height budgeting to prevent repeated `BATCH` / `Total ETA` blocks.
- **Unreachable Multi-Digit Menu Keys (`core/constants.py`, `features/profile.py`, `features/settings.py`, `ui/quality.py`, `platforms/youtube.py`, `core/cookies.py`):** Added `assign_menu_hotkey()` and replaced `10`+ menu keys with unique single-character shortcuts.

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
