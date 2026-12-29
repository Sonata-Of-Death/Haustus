"""Haustus CLI entry point."""
import argparse
import os
import sys

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from core.constants import (
    A7_BRASS,
    A7_DANGER,
    A7_MUTED,
    A7_OK,
    A7_OPUS,
    A7_SIGNAL,
    A7_TEXT,
)
from core.logging_utils import configure_logging, get_logger, install_crash_hook
from core.updater import start_background_update_check
from ui.components import (
    MenuItem,
    select_menu,
)
from ui.theme import (
    BOX_STYLES,
    PLATFORMS_REGISTRY,
    clear_terminal,
    config_mgr,
    console,
    init_windows_terminal,
    render_banner,
    reset_breadcrumb,
)


def _maybe_clean_dummy_cookies() -> None:
    if any(config_mgr.get_cookie_profiles(p["id"]) for p in PLATFORMS_REGISTRY):
        from core.cookies import clean_dummy_cookie_profiles

        clean_dummy_cookie_profiles(config_mgr)


def interactive_menu():
    """Run main interactive menu loop."""
    from core.subscriptions import SubscriptionManager

    init_windows_terminal()
    _maybe_clean_dummy_cookies()
    start_background_update_check()
    if config_mgr.get_cookie_profiles("youtube"):
        from platforms.youtube import prefetch_youtube_playlists_async

        prefetch_youtube_playlists_async()
    while True:
        clear_terminal()
        reset_breadcrumb("Main Menu")

        main_items = [
            MenuItem("1", "Single Media / Audio", "Download single video, reel, post, track from 11 platforms or 1000+ sites", group="DOWNLOAD", value="1"),
            MenuItem("2", "Batch Links File (.txt)", "Queue multiple links from a text file with mixed platform detection", group="DOWNLOAD", value="2"),
            MenuItem("3", "Paste URLs Interactively", "Multi-line quick paste buffer for instant ad-hoc batch processing", group="DOWNLOAD", value="3"),
            MenuItem("4", "Download Saved / Bookmarks", "Bulk download saved collections from Instagram, TikTok, Reddit, X", group="LIBRARY", value="4"),
            MenuItem("5", "Audio-Only Suite", "Download tracks, extract high-res audio, EBU R128 loudness normalization", group="DOWNLOAD", value="5"),
            MenuItem("6", "YouTube Playlists & Channels", "Full playlists, watch later, liked videos, creator channel index", group="CHANNELS", value="6"),
            MenuItem("7", "Creator Profiles & Feeds", "Instagram stories, TikTok profiles, X timelines, Threads", group="CHANNELS", value="7"),
            MenuItem("8", "Reposts & Retweets", "TikTok Reposted videos, Instagram Reposts archive, X/Twitter Retweets", group="LIBRARY", value="8"),
            MenuItem("C", "History & Retry Failed", "Browse recent archive history and one-click retry failed URLs", group="LIBRARY", value="C"),
            MenuItem("D", "Subscriptions & Sync All", "Save favorite channels/playlists and download only new items", group="CHANNELS", value="D"),
            MenuItem("A", "Clipboard Watcher", "Live terminal clipboard monitor with selective queue or auto-download", group="TOOLS", value="A"),
            MenuItem("B", "Local Media Tools", "Extract audio, convert format, compress video, trim, master & tag", group="TOOLS", value="B"),
            MenuItem("E", "Download Presets", "Create and manage reusable quality, naming, and post-processing profiles", group="TOOLS", value="E"),
            MenuItem("9", "Settings & Accounts", "11 platform credentials, speed limiter, missing file policy, folder presets", group="SYSTEM", value="9"),
            MenuItem("F", "System Doctor & Bug Report", "Run diagnostics and export sanitized .zip bundle for support", group="SYSTEM", value="F"),
            MenuItem("0", "Exit Workstation", "Safely close session checkpoints and exit", group="SYSTEM", danger=True, value="0"),
        ]

        def _main_details(item: MenuItem):
            det = Table.grid(expand=True, padding=(0, 0))
            det.add_column(ratio=1)
            det.add_row(Text(item.label, style=f"bold {A7_TEXT}"))
            det.add_row(Text(item.detail, style=f"dim {A7_MUTED}"))
            det.add_row("")

            spec_map = {
                "1": [("Platforms", "11 Specialized + 1000+ Sites"), ("Engines", "yt-dlp, aria2c, Mutagen, EBU R128"), ("Formats", "MP4, MKV, MP3, FLAC, M4A, WAV")],
                "2": [("Platforms", "Any text file with mixed platform links"), ("Deduplication", "Automatic pre-flight check vs history"), ("Engines", "Parallel aria2c / yt-dlp workers")],
                "3": [("Buffer", "Multi-line paste buffer"), ("Batching", "Instant queue resolution"), ("Detection", "11 Core + 1000+ Universal URLs")],
                "4": [("Feeds", "Instagram, TikTok, Reddit, X, FB, Pinterest"), ("Auth", "Uses saved session cookies"), ("Storage", "Dedicated sub-folders per collection")],
                "5": [("Formats", "MP3, FLAC, M4A, OPUS, WAV"), ("Mastering", "EBU R128 Loudness Normalization (-14 LUFS)"), ("Tagging", "ID3v2.4 Cover Art & Metadata")],
                "6": [("Playlists", "Full playlists, Watch Later, Liked Videos"), ("Channels", "Creator uploads & channel video archives"), ("Indexing", "Ordered batch processing")],
                "7": [("Sources", "Instagram Stories/Highlights, TikTok, X, Threads"), ("Extraction", "Native JSON API & media scrapers"), ("History", "Smart delta skip")],
                "8": [("Supported", "TikTok Reposts, Instagram Reposts, X Retweets"), ("Data", "JSON exports or live session feeds"), ("Deduplication", "Archive-aware incremental sync")],
                "A": [("Mode", config_mgr.get_clipboard_watcher_mode().upper()), ("Scope", config_mgr.get_clipboard_watcher_scope()), ("Controls", "Space toggle, P pause, F filter, D download")],
                "B": [("Tools", "Extract Audio, Convert, Compress, Trim"), ("Mastering", "EBU R128 loudness normalization"), ("Tagging", "Title, Artist, Album & Cover Art")],
                "E": [("Presets", "Built-in + custom download profiles"), ("Scopes", "Quality, template, SponsorBlock, workers"), ("CLI", "--preset <name> / --preset-list")],
                "C": [("Archive", ".download_history.txt disk verification"), ("Recovery", "One-click retry of failed_urls.txt"), ("CLI", "--retry-failed")],
                "D": [("Saved", f"{len(SubscriptionManager().list_all())} subscriptions"), ("Sync", "Flat discovery + archive delta only"), ("CLI", "--sync / --sync-add")],
                "9": [("Sessions", f"11 Platforms ({sum(1 for p in PLATFORMS_REGISTRY if config_mgr.get_cookie_profiles(p['id']))} signed in)"), ("Limiter", config_mgr.get_default_speed_limit() or "Unlimited"), ("Folder", os.path.basename(config_mgr.get_default_output_dir()) or config_mgr.get_default_output_dir())],
                "F": [("Output", "Sanitized .zip support bundle"), ("Includes", "summary, diagnostics, logs, failed reasons"), ("CLI", "--doctor / --doctor-output <path>")],
                "0": [("Status", "Clean exit"), ("Sessions", "All auth sessions preserved safely"), ("Workstation", f"Haustus Opus #{A7_OPUS}")]
            }
            item_val = str(item.value)
            specs = spec_map.get(item_val, [])
            for k_spec, v_spec in specs:
                det.add_row(Text(f"  {k_spec:<12} {v_spec}", style=f"{A7_BRASS}"))
            det.add_row("")

            m_val = config_mgr.get_default_embed_metadata()
            m_str = "Cover + tags" if m_val is not False else "No metadata"
            mode_str = config_mgr.get_default_mode() or "Prompt each time"
            spd_str = config_mgr.get_default_speed_limit() or "Unlimited"
            out_str = os.path.basename(config_mgr.get_default_output_dir()) or config_mgr.get_default_output_dir()

            sub_t = Table.grid(expand=True, padding=(0, 1))
            sub_t.add_column(style=f"dim {A7_MUTED}", width=12)
            sub_t.add_column(style=f"{A7_TEXT}")
            sub_t.add_row("Folder", out_str)
            sub_t.add_row("Mode", mode_str)
            sub_t.add_row("Metadata", m_str)
            sub_t.add_row("Speed", spd_str)
            det.add_row(sub_t)

            det.add_row("")
            det.add_row(Text(f"  Hotkeys      Press [{item.key}] to trigger instantly", style=f"{A7_SIGNAL}"))

            return Panel(det, title="DETAILS", title_align="left", box=BOX_STYLES["normal"], border_style=A7_SIGNAL)

        choice = select_menu(
            title=f"MENU ({len(main_items)})",
            items=main_items,
            breadcrumb="Main Menu",
            default_index=0,
            details_generator=_main_details,
            footer_keys="[Up/Down] Move [Enter] Open [1-9/A-F] Jump [H/?] Help [Esc] Back [Q] Quit",
            banner=render_banner,
        )

        if choice in ("0", "exit"):
            clear_terminal()
            console.print(f"[bold {A7_SIGNAL}]Goodbye![/bold {A7_SIGNAL}]\n")
            sys.exit(0)

        if choice in ("cancel", "back", None):
            continue

        choice_up = str(choice).upper()
        if choice_up == "1":
            from features.single_download import run_single_video_menu

            run_single_video_menu()
        elif choice_up == "2":
            from features.bulk_file import run_bulk_file_menu

            run_bulk_file_menu()
        elif choice_up == "3":
            from features.paste_urls import run_paste_urls_menu

            run_paste_urls_menu()
        elif choice_up == "4":
            from features.saved_posts import unified_saved_posts_menu

            unified_saved_posts_menu()
        elif choice_up == "5":
            from features.audio_mode import run_audio_mode_menu

            run_audio_mode_menu()
        elif choice_up == "6":
            from features.playlist import run_youtube_playlist_menu

            run_youtube_playlist_menu()
        elif choice_up == "7":
            from features.profile import run_profile_menu

            run_profile_menu()
        elif choice_up == "8":
            from features.reposts import dedicated_reposts_menu

            dedicated_reposts_menu()
        elif choice_up == "A":
            from features.clipboard_watcher import run_clipboard_watcher

            run_clipboard_watcher()
        elif choice_up == "B":
            from features.local_media import run_local_media_tools_menu

            run_local_media_tools_menu()
        elif choice_up == "E":
            from features.presets import run_presets_menu

            run_presets_menu()
        elif choice_up == "C":
            from features.history_browser import run_history_browser_menu

            run_history_browser_menu()
        elif choice_up == "D":
            from features.subscriptions import run_subscriptions_menu

            run_subscriptions_menu()
        elif choice_up == "9":
            from features.settings import manage_configuration_menu

            manage_configuration_menu(config_mgr)
        elif choice_up == "F":
            from features.doctor import run_doctor_menu

            run_doctor_menu()

def _handle_self_update(force: bool = False) -> None:
    """Check PyPI and upgrade haustus from CLI."""
    from core.updater import get_current_version, run_self_update

    console.print(f"[bold {A7_SIGNAL}][UPDATE][/bold {A7_SIGNAL}] Checking for updates (current: v{get_current_version()})...")
    ok, msg = run_self_update(force=force)
    if ok:
        console.print(f"[bold {A7_OK}][OK][/bold {A7_OK}] {msg}")
        return
    console.print(f"[bold {A7_DANGER}][-][/bold {A7_DANGER}] {msg}")
    sys.exit(1)


def main():
    if len(sys.argv) >= 2 and sys.argv[1].lower() == "update":
        upd_parser = argparse.ArgumentParser(
            prog="haustus update",
            description="Upgrade Haustus to the latest release from PyPI.",
        )
        upd_parser.add_argument(
            "-f",
            "--force",
            action="store_true",
            help="Reinstall or upgrade from PyPI even if already up to date or running from source",
        )
        upd_args = upd_parser.parse_args(sys.argv[2:])
        configure_logging(debug=False)
        install_crash_hook()
        _handle_self_update(force=upd_args.force)
        return

    default_out_dir = config_mgr.get_default_output_dir()
    parser = argparse.ArgumentParser(
        description="Haustus: High-performance bulk media downloader supporting 11 specialized platforms (Instagram, TikTok, YouTube, X, SoundCloud, Reddit, Facebook, Pinterest, Twitch, Threads, Spotify) and universal download for 1000+ websites and direct media streams."
    )
    parser.add_argument("-f", "--file", help="Path to links text file (any .txt file supported)")
    parser.add_argument("-u", "--user", help="Username or profile/channel URL (Instagram, TikTok, or YouTube)")
    parser.add_argument("-p", "--playlist", help="YouTube playlist URL to download in bulk")
    parser.add_argument("-q", "--quality", help="Target video quality (e.g. 'best', '2160', '1440', '1080', '720', '480', '360')")
    parser.add_argument("-a", "--audio", action="store_true", help="Download in Audio-Only mode")
    parser.add_argument("-aq", "--audio-quality", default=None, help="Audio bitrate ('320', '256', '192', '128', '64', 'best')")
    parser.add_argument("-af", "--audio-format", default=None, help="Audio container format ('mp3', 'm4a', 'flac', 'wav', 'opus')")
    parser.add_argument("-o", "--output", default=default_out_dir, help="Destination directory for downloads")
    parser.add_argument("-c", "--cookies", help="Path to cookies.txt or raw cookie string / sessionid")
    parser.add_argument("--clip", help="Download a specific time range only (e.g. '01:20-03:45' or '00:01:20-00:03:45')")
    parser.add_argument("--subtitles", action="store_true", help="Download and embed subtitles (.srt / .vtt)")
    parser.add_argument("--split-chapters", action="store_true", help="Split video/audio into separate files by chapters")
    parser.add_argument("--instagram-stories", help="Download active 24h Instagram Stories for @username or URL")
    parser.add_argument("--instagram-highlights", help="Download all Instagram Story Highlights for @username or a specific Highlight URL")
    parser.add_argument("--saved", action="store_true", help="Download all saved posts from your authenticated Instagram account")
    parser.add_argument("--instagram-reposts", action="store_true", help="Download all reposted posts and reels from your authenticated Instagram account")
    parser.add_argument("--instagram-json", help="Path to Instagram data export JSON file (e.g. reposts.json)")
    parser.add_argument("--tiktok-saved", action="store_true", help="Download all saved / favorite videos from your authenticated TikTok account")
    parser.add_argument("--tiktok-reposts", action="store_true", help="Download all reposted videos from your authenticated TikTok account")
    parser.add_argument("--tiktok-cookies", help="Path to tiktok_cookies.txt or raw TikTok sessionid")
    parser.add_argument("--tiktok-json", help="Path to TikTok user_data.json data export file")
    parser.add_argument("--tiktok-collection", help="URL of TikTok collection to download in bulk")
    parser.add_argument("--x-bookmarks", action="store_true", help="Download all saved / bookmarked tweets from your authenticated X account")
    parser.add_argument("--x-reposts", action="store_true", help="Download all reposted / retweeted media from your authenticated X account")
    parser.add_argument("--x-cookies", help="Path to x_cookies.txt or raw X auth_token")
    parser.add_argument("--x-json", help="Path to X archive JSON or JS file (bookmarks.json, tweets.json)")
    parser.add_argument("--soundcloud-likes", help="SoundCloud username or URL to download liked tracks in bulk")
    parser.add_argument("--soundcloud-cookies", help="Path to soundcloud_cookies.txt or raw SoundCloud oauth_token")
    parser.add_argument("--reddit-saved", action="store_true", help="Download all saved posts from your authenticated Reddit account")
    parser.add_argument("--reddit-upvoted", action="store_true", help="Download all upvoted posts from your authenticated Reddit account")
    parser.add_argument("--reddit-subreddit", help="Subreddit name or URL to download in bulk (e.g. 'videos' or 'r/wallpapers')")
    parser.add_argument("--reddit-sort", choices=['hot', 'new', 'top', 'rising'], default='hot', help="Subreddit sorting method (default: hot)")
    parser.add_argument("--reddit-timeframe", choices=['hour', 'day', 'week', 'month', 'year', 'all'], default='all', help="Timeframe for top subreddit posts (default: all)")
    parser.add_argument("--reddit-cookies", help="Path to reddit_cookies.txt or raw Reddit session token")
    parser.add_argument("--facebook-saved", action="store_true", help="Download all saved videos from your authenticated Facebook account")
    parser.add_argument("--facebook-cookies", help="Path to facebook_cookies.txt or raw Facebook c_user/xs cookies")
    parser.add_argument("--pinterest-board", help="URL of Pinterest board to download in bulk")
    parser.add_argument("--pinterest-saved", action="store_true", help="Download all saved pins from your authenticated Pinterest account")
    parser.add_argument("--pinterest-cookies", help="Path to pinterest_cookies.txt or raw Pinterest _pinterest_sess cookie")
    parser.add_argument("--twitch-channel", help="Twitch streamer/channel username or URL to download in bulk")
    parser.add_argument("--twitch-cookies", help="Path to twitch_cookies.txt or raw Twitch auth-token")
    parser.add_argument("--threads-profile", help="Threads creator username or profile URL to download in bulk")
    parser.add_argument("--threads-cookies", help="Path to threads_cookies.txt or raw Threads sessionid")
    parser.add_argument("--spotify-playlist", help="Spotify playlist, album, or collection URL to download in bulk")
    parser.add_argument("--spotify-cookies", help="Path to spotify_cookies.txt or raw Spotify sp_dc session token")
    parser.add_argument("--delay", type=float, default=2.0, help="Polite delay in seconds between downloads (default: 2.0)")
    parser.add_argument("--aria2", action="store_true", help="Enable segmented 16-connection multi-stream download via aria2c")
    parser.add_argument("--normalize", action="store_true", help="Enable two-pass EBU R128 (-16 LUFS) loudness normalization")
    parser.add_argument("--transcode", action="store_true", help="Enable GPU-accelerated video transcoding (NVENC/VAAPI/AV1)")
    parser.add_argument("--parallel", action="store_true", help="Enable parallel downloads (equivalent to --workers 4)")
    parser.add_argument("--workers", type=int, default=None, help="Concurrent video download workers (1-8; default from Settings: 1)")
    parser.add_argument("--template", default=None, help="Custom filename template (e.g. '[Date] - [Creator] - [Title]')")
    parser.add_argument("--preset", default=None, help="Apply a built-in or custom download preset by ID or name")
    parser.add_argument("--preset-list", action="store_true", help="List available download presets and exit")
    parser.add_argument("--sync", action="store_true", help="Sync all enabled subscriptions (download only new items)")
    parser.add_argument("--sync-only", default=None, help="Sync a single subscription by ID, name, or URL")
    parser.add_argument("--sync-add", help="Add a channel, playlist, or profile URL to subscriptions")
    parser.add_argument("--sync-name", help="Optional display name for --sync-add")
    parser.add_argument("--sync-list", action="store_true", help="List saved subscriptions and exit")
    parser.add_argument("--sync-remove", help="Remove a subscription by ID, name, or URL")
    parser.add_argument("--debug", action="store_true", help="Enable verbose debug logging to private log file")
    parser.add_argument("--proxy", help="HTTP/HTTPS/SOCKS5 proxy URI (e.g. http://127.0.0.1:7890)")
    parser.add_argument("--speed-limit", help="Download bandwidth speed limit (e.g. '2M', '5M', '10M', '500K')")
    parser.add_argument("--embed-metadata", action="store_true", default=None, help="Force embedding thumbnail cover art and metadata tags")
    parser.add_argument("--no-embed-metadata", action="store_true", help="Force disabling embedding cover art and metadata")
    parser.add_argument("--count-limit", type=int, help="Cap download batch at maximum number of items")
    parser.add_argument("--date-after", help="Filter items uploaded after date (YYYYMMDD or 'now-7days')")
    parser.add_argument("--shorts-only", action="store_true", help="Download short videos only (<= 60s)")
    parser.add_argument("--items", "--playlist-items", dest="items", help="Specify item indices or range to download (e.g. '1,3,5-8' or exclude '~2,4')")
    parser.add_argument("--archive", action="store_true", default=None, help="Force checking download history archive (skip already downloaded)")
    parser.add_argument("--no-archive", action="store_true", help="Force ignoring download history archive (re-download everything)")
    parser.add_argument("--sponsorblock", nargs="?", const="sponsors_only", default=None, choices=["disabled", "sponsors_only", "all_non_music"], help="SponsorBlock segment removal mode (sponsors_only, all_non_music, disabled)")
    parser.add_argument("--doctor", action="store_true", help="Run system diagnostics, export sanitized .zip support bundle, and exit")
    parser.add_argument("--doctor-output", default=None, help="Optional output directory or .zip file path for --doctor support bundle")
    parser.add_argument("--update", action="store_true", help="Check PyPI and upgrade Haustus to the latest version")
    parser.add_argument("--check-sessions", action="store_true", help="Verify saved cookie session health across all platforms and exit")
    parser.add_argument("--dry-run", action="store_true", help="Preview batch archive status without downloading")
    parser.add_argument("--watch", action="store_true", help="Launch interactive Clipboard Watcher queue")
    parser.add_argument("--retry-failed", action="store_true", help="Retry all failed URLs recorded in failed_urls.txt")
    parser.add_argument("urls", nargs="*", help="Direct media URLs from 1000+ supported sites (YouTube, Instagram, TikTok, Vimeo, etc.) or direct media links")

    args = parser.parse_args()
    configure_logging(debug=args.debug)
    install_crash_hook()
    cli_logger = get_logger("cli")
    cli_logger.info("Haustus started (argv_count=%d debug=%s)", len(sys.argv) - 1, bool(args.debug))
    _maybe_clean_dummy_cookies()

    if args.doctor:
        from core.doctor import export_doctor_bundle
        from features.doctor import print_doctor_report

        zip_path, diag = export_doctor_bundle(config_mgr, output_path=args.doctor_output)
        cli_logger.info("Doctor support bundle exported to %s", zip_path)
        print_doctor_report(diag, zip_path=zip_path)
        return

    if args.update:
        _handle_self_update(force=False)
        return

    if args.check_sessions:
        from features.settings import run_session_health_check

        run_session_health_check(config_mgr)
        return

    if args.preset_list:
        from features.presets import print_presets_table

        print_presets_table()
        return

    active_preset = None
    if args.preset:
        from core.presets import PresetManager

        active_preset = PresetManager().find(args.preset)
        if active_preset is None:
            console.print(f"[bold {A7_DANGER}][-] Unknown preset: {args.preset}. Use --preset-list to see available presets.[/bold {A7_DANGER}]")
            sys.exit(2)
        console.print(f"[bold {A7_SIGNAL}][PRESET][/bold {A7_SIGNAL}] Applying '{active_preset.name}' ({active_preset.id})")
        if args.output == default_out_dir and active_preset.output_dir:
            args.output = active_preset.output_dir
        if args.template is None and active_preset.filename_template:
            args.template = active_preset.filename_template
        if args.sponsorblock is None and active_preset.sponsorblock:
            args.sponsorblock = active_preset.sponsorblock
        if not args.subtitles and active_preset.subtitles:
            args.subtitles = True
        if not args.split_chapters and active_preset.split_chapters:
            args.split_chapters = True
        if not args.normalize and active_preset.normalize:
            args.normalize = True
        if args.workers is None and not args.parallel and active_preset.workers > 1:
            args.workers = active_preset.workers
        if args.embed_metadata is None and not args.no_embed_metadata:
            args.embed_metadata = active_preset.embed_metadata
    cli_speed_limit = args.speed_limit
    cli_organize_mode = active_preset.organize_mode if active_preset else None

    filters_dict: dict[str, object] = {}
    if args.items:
        filters_dict["items"] = args.items
        filters_dict["items_label"] = args.items
    if args.count_limit:
        filters_dict["count_limit"] = args.count_limit
    if args.date_after:
        filters_dict["date_after"] = args.date_after
    if args.shorts_only:
        filters_dict["shorts_only"] = True
    cli_smart_filters: dict | None = filters_dict or None

    cli_use_archive = None
    if args.no_archive:
        cli_use_archive = False
    elif args.archive:
        cli_use_archive = True

    cli_embed_metadata = False if args.no_embed_metadata else (True if args.embed_metadata else None)

    cookie_file = None
    if args.cookies:
        from core.cookies import prepare_cookies

        cookie_file = prepare_cookies(args.cookies)
    if args.spotify_cookies:
        from core.cookies import prepare_spotify_cookies

        prepare_spotify_cookies(args.spotify_cookies)

    cfg_mode = config_mgr.get_default_mode()
    cfg_v_qual = config_mgr.get_default_video_quality()
    cfg_a_fmt = config_mgr.get_default_audio_format()
    cfg_a_qual = config_mgr.get_default_audio_quality()

    if args.audio or str(args.quality).lower() == "audio":
        mode = "audio"
    elif active_preset is not None and not args.quality:
        mode = active_preset.mode
    elif cfg_mode and not args.quality:
        mode = cfg_mode
    else:
        mode = "video"
    video_quality = args.quality or (active_preset.video_quality if active_preset else (cfg_v_qual or "best"))
    audio_format = (
        args.audio_format
        or (active_preset.audio_format if active_preset else None)
        or cfg_a_fmt
        or "mp3"
    ).lower()
    audio_quality = (
        args.audio_quality
        or (active_preset.audio_quality if active_preset else None)
        or cfg_a_qual
        or "192"
    )
    should_prompt_quality = not args.quality and not args.audio and active_preset is None and not cfg_mode and not cfg_v_qual

    if args.watch:
        from features.clipboard_watcher import run_clipboard_watcher

        run_clipboard_watcher()
        return
    if args.retry_failed:
        from features.history_browser import retry_failed_downloads

        retry_failed_downloads(
            output_dir=args.output,
            cookie_file=cookie_file,
            mode=mode,
            video_quality=video_quality,
            audio_format=audio_format,
            audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2,
            normalize=args.normalize,
            transcode=args.transcode,
            proxy=args.proxy,
            embed_metadata=cli_embed_metadata,
            sponsorblock=args.sponsorblock,
            dry_run=args.dry_run,
        )
        return

    if args.instagram_stories:
        from platforms.instagram import download_instagram_stories_or_highlights

        download_instagram_stories_or_highlights(
            args.instagram_stories,
            output_dir=args.output,
            cookie_file=cookie_file,
            mode=mode,
            video_quality=video_quality,
            audio_format=audio_format,
            audio_quality=audio_quality,
            delay=args.delay,
            embed_metadata=cli_embed_metadata,
            kind="stories",
            cookie_policy=config_mgr.get_cookie_policy(),
            proxy=args.proxy,
            interactive=sys.stdin.isatty(),
            speed_limit=args.speed_limit,
        )
        return
    if args.instagram_highlights:
        from platforms.instagram import download_instagram_stories_or_highlights

        download_instagram_stories_or_highlights(
            args.instagram_highlights,
            output_dir=args.output,
            cookie_file=cookie_file,
            mode=mode,
            video_quality=video_quality,
            audio_format=audio_format,
            audio_quality=audio_quality,
            delay=args.delay,
            embed_metadata=cli_embed_metadata,
            kind="highlights",
            cookie_policy=config_mgr.get_cookie_policy(),
            proxy=args.proxy,
            interactive=sys.stdin.isatty(),
            speed_limit=args.speed_limit,
        )
        return

    cli_workers = args.workers if args.workers is not None else (4 if args.parallel else None)

    if args.sync_add:
        from core.subscriptions import SubscriptionManager

        sub = SubscriptionManager().add(args.sync_add, name=args.sync_name)
        console.print(f"[bold {A7_OK}][OK] Added subscription: {sub.name} (id={sub.id}, platform={sub.platform})[/bold {A7_OK}]")
        return

    if args.sync_list:
        from core.subscriptions import SubscriptionManager

        subs = SubscriptionManager().list_all()
        if not subs:
            console.print("[dim]No subscriptions configured yet.[/dim]")
            return
        for s in subs:
            state = "ON" if s.enabled else "OFF"
            console.print(f"[{state}] {s.id} | {s.name} ({s.platform}) | {s.url} | last={s.last_synced_at or 'never'}")
        return

    if args.sync_remove:
        from core.subscriptions import SubscriptionManager

        ok = SubscriptionManager().remove(args.sync_remove)
        if ok:
            console.print(f"[bold {A7_OK}][OK] Removed subscription: {args.sync_remove}[/bold {A7_OK}]")
        else:
            console.print(f"[bold {A7_DANGER}][-] Subscription not found: {args.sync_remove}[/bold {A7_DANGER}]")
        return

    if args.sync_only:
        from core.subscriptions import SubscriptionManager
        from features.subscriptions import sync_subscription

        mgr = SubscriptionManager()
        target_sub = mgr.find(args.sync_only)
        if not target_sub:
            console.print(f"[bold {A7_DANGER}][-] Subscription not found: {args.sync_only}[/bold {A7_DANGER}]")
            sys.exit(2)
        sync_subscription(
            target_sub,
            output_dir=args.output,
            workers=cli_workers,
            dry_run=args.dry_run,
            filename_template=args.template,
            manager=mgr,
        )
        return

    if args.sync:
        from features.subscriptions import sync_all_subscriptions

        sync_all_subscriptions(
            output_dir=args.output,
            workers=cli_workers,
            dry_run=args.dry_run,
            filename_template=args.template,
        )
        return

    if (args.parallel or (cli_workers is not None and cli_workers > 1)) and (args.file or args.urls):
        urls_to_download = []
        if args.file and os.path.isfile(args.file):
            with open(args.file, "r", encoding="utf-8") as f:
                urls_to_download.extend([line.strip() for line in f if line.strip() and not line.strip().startswith("#")])
        if args.urls:
            urls_to_download.extend([u.strip() for u in args.urls if u.strip() and not u.strip().startswith("#")])

        if urls_to_download:
            from features.downloader import download_urls

            download_urls(
                urls_to_download,
                output_dir=args.output,
                cookie_file=cookie_file,
                mode=mode,
                video_quality=video_quality,
                audio_format=audio_format,
                audio_quality=audio_quality,
                delay=args.delay,
                use_aria2=args.aria2,
                normalize=args.normalize,
                transcode=args.transcode,
                proxy=args.proxy,
                smart_filters=cli_smart_filters,
                embed_metadata=cli_embed_metadata,
                is_bulk=True,
                use_archive=cli_use_archive,
                clip_range=args.clip,
                subtitles=args.subtitles,
                split_chapters=args.split_chapters,
                sponsorblock=args.sponsorblock,
                dry_run=args.dry_run,
                workers=cli_workers,
                filename_template=args.template,
                organize_mode=cli_organize_mode,
                speed_limit=cli_speed_limit,
            )
            return

    if args.saved:
        from platforms.instagram import download_instagram_saved_posts
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        download_instagram_saved_posts(
            cookie_file=cookie_file, output_dir=args.output,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy
        )
    elif args.instagram_reposts or args.instagram_json:
        from core.cookies import get_effective_instagram_cookie_file
        from platforms.instagram import download_instagram_reposted_posts, parse_instagram_reposts_json
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        ig_c = cookie_file or get_effective_instagram_cookie_file()
        custom_urls = None
        if args.instagram_json:
            custom_urls = parse_instagram_reposts_json(args.instagram_json)
        download_instagram_reposted_posts(
            cookie_file=ig_c, output_dir=args.output,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy,
            custom_urls=custom_urls
        )
    elif args.tiktok_reposts:
        from core.cookies import get_effective_tiktok_cookie_file, prepare_tiktok_cookies
        from platforms.tiktok import download_tiktok_reposted_videos
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        tt_c = prepare_tiktok_cookies(args.tiktok_cookies) if args.tiktok_cookies else (cookie_file or get_effective_tiktok_cookie_file())
        download_tiktok_reposted_videos(
            cookie_file=tt_c, output_dir=args.output,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy
        )
    elif args.tiktok_saved or args.tiktok_json:
        from core.cookies import get_effective_tiktok_cookie_file, prepare_tiktok_cookies
        from platforms.tiktok import download_tiktok_saved_posts, parse_tiktok_user_data_json
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        tt_c = prepare_tiktok_cookies(args.tiktok_cookies) if args.tiktok_cookies else (cookie_file or get_effective_tiktok_cookie_file())
        custom_urls = None
        if args.tiktok_json:
            custom_urls = parse_tiktok_user_data_json(args.tiktok_json)
        download_tiktok_saved_posts(
            cookie_file=tt_c, output_dir=args.output,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy,
            custom_urls=custom_urls
        )
    elif args.tiktok_collection:
        from features.downloader import download_urls
        from ui.quality import choose_bulk_quality

        if not args.dry_run and should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        download_urls(
            [args.tiktok_collection], output_dir=os.path.join(args.output, "tiktok_collections"),
            cookie_file=args.tiktok_cookies or cookie_file,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy,
            is_bulk=True, clip_range=args.clip, subtitles=args.subtitles,
            sponsorblock=args.sponsorblock, dry_run=args.dry_run
        )
    elif args.x_reposts:
        from core.cookies import get_effective_x_cookie_file, prepare_x_cookies
        from platforms.x_twitter import download_x_reposts, parse_x_data_archive
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        x_c = prepare_x_cookies(args.x_cookies) if args.x_cookies else (cookie_file or get_effective_x_cookie_file())
        custom_urls = None
        if args.x_json:
            custom_urls = parse_x_data_archive(args.x_json, kind="reposts")
        download_x_reposts(
            cookie_file=x_c, output_dir=args.output,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy,
            custom_urls=custom_urls
        )
    elif args.x_bookmarks or (args.x_json and not args.tiktok_saved and not args.tiktok_reposts):
        from core.cookies import get_effective_x_cookie_file, prepare_x_cookies
        from platforms.x_twitter import download_x_bookmarks, parse_x_data_archive
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        x_c = prepare_x_cookies(args.x_cookies) if args.x_cookies else (cookie_file or get_effective_x_cookie_file())
        custom_urls = None
        if args.x_json:
            custom_urls = parse_x_data_archive(args.x_json, kind="bookmarks")
        download_x_bookmarks(
            cookie_file=x_c, output_dir=args.output,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy,
            custom_urls=custom_urls
        )
    elif args.soundcloud_likes:
        from core.cookies import get_effective_soundcloud_cookie_file, prepare_soundcloud_cookies
        from platforms.soundcloud import download_soundcloud_liked_tracks

        if not args.audio and sys.stdin.isatty():
            mode = "audio"
        sc_c = prepare_soundcloud_cookies(args.soundcloud_cookies) if args.soundcloud_cookies else (cookie_file or get_effective_soundcloud_cookie_file())
        download_soundcloud_liked_tracks(
            username_or_url=args.soundcloud_likes,
            cookie_file=sc_c,
            output_dir=args.output,
            audio_format=audio_format,
            audio_quality=audio_quality,
            smart_filters=cli_smart_filters,
            embed_metadata=cli_embed_metadata
        )
    elif args.reddit_saved or args.reddit_upvoted or args.reddit_subreddit:
        from core.cookies import get_effective_reddit_cookie_file, prepare_reddit_cookies
        from platforms.reddit import download_reddit_feed
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        rd_c = prepare_reddit_cookies(args.reddit_cookies) if args.reddit_cookies else (cookie_file or get_effective_reddit_cookie_file())
        feed_target = "saved" if args.reddit_saved else ("upvoted" if args.reddit_upvoted else args.reddit_subreddit)
        download_reddit_feed(
            feed_target,
            output_dir=args.output,
            sort=args.reddit_sort,
            timeframe=args.reddit_timeframe,
            cookie_file=rd_c,
            mode=mode,
            video_quality=video_quality,
            audio_format=audio_format,
            audio_quality=audio_quality,
            delay=args.delay,
            smart_filters=cli_smart_filters,
            embed_metadata=cli_embed_metadata
        )
    elif args.facebook_saved:
        from core.cookies import get_effective_facebook_cookie_file, prepare_facebook_cookies
        from platforms.facebook import download_facebook_saved_videos
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        fb_c = prepare_facebook_cookies(args.facebook_cookies) if args.facebook_cookies else (cookie_file or get_effective_facebook_cookie_file())
        download_facebook_saved_videos(
            cookie_file=fb_c,
            output_dir=args.output,
            mode=mode,
            video_quality=video_quality,
            audio_format=audio_format,
            audio_quality=audio_quality,
            delay=args.delay,
            smart_filters=cli_smart_filters
        )
    elif args.pinterest_board or args.pinterest_saved:
        from core.cookies import get_effective_pinterest_cookie_file, prepare_pinterest_cookies
        from features.downloader import download_urls
        from platforms.pinterest import download_pinterest_board
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        pin_c = prepare_pinterest_cookies(args.pinterest_cookies) if args.pinterest_cookies else (cookie_file or get_effective_pinterest_cookie_file())
        if args.pinterest_board:
            download_pinterest_board(
                board_url=args.pinterest_board,
                output_dir=args.output,
                cookie_file=pin_c,
                mode=mode,
                video_quality=video_quality,
                audio_format=audio_format,
                audio_quality=audio_quality,
                delay=args.delay,
                smart_filters=cli_smart_filters
            )
        else:
            download_urls(
                ["https://www.pinterest.com/"],
                output_dir=os.path.join(args.output, "pinterest_saved"),
                cookie_file=pin_c,
                mode=mode,
                video_quality=video_quality,
                audio_format=audio_format,
                audio_quality=audio_quality,
                delay=args.delay,
                smart_filters=cli_smart_filters,
                is_bulk=True
            )
    elif args.twitch_channel:
        from core.cookies import get_effective_twitch_cookie_file, prepare_twitch_cookies
        from platforms.twitch import download_twitch_channel
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        tw_c = prepare_twitch_cookies(args.twitch_cookies) if args.twitch_cookies else (cookie_file or get_effective_twitch_cookie_file())
        download_twitch_channel(
            channel_url=args.twitch_channel,
            output_dir=args.output,
            cookie_file=tw_c,
            mode=mode,
            video_quality=video_quality,
            audio_format=audio_format,
            audio_quality=audio_quality,
            delay=args.delay,
            smart_filters=cli_smart_filters
        )
    elif args.threads_profile:
        from core.cookies import get_effective_threads_cookie_file, prepare_threads_cookies
        from platforms.threads import download_threads_profile
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        th_c = prepare_threads_cookies(args.threads_cookies) if args.threads_cookies else (cookie_file or get_effective_threads_cookie_file())
        download_threads_profile(
            profile_url_or_user=args.threads_profile,
            output_dir=args.output,
            cookie_file=th_c,
            mode=mode,
            video_quality=video_quality,
            audio_format=audio_format,
            audio_quality=audio_quality,
            delay=args.delay,
            smart_filters=cli_smart_filters
        )
    elif args.spotify_playlist:
        from core.cookies import get_effective_spotify_cookie_file, prepare_spotify_cookies
        from platforms.spotify import download_spotify_playlist

        sp_c = prepare_spotify_cookies(args.spotify_cookies) if args.spotify_cookies else (cookie_file or get_effective_spotify_cookie_file())
        download_spotify_playlist(
            url=args.spotify_playlist,
            output_dir=args.output,
            cookie_file=sp_c,
            audio_format=audio_format,
            audio_quality=audio_quality,
            delay=args.delay,
            smart_filters=cli_smart_filters,
            embed_metadata=cli_embed_metadata
        )
    elif args.playlist:
        from features.downloader import download_urls
        from ui.quality import choose_bulk_quality

        if not args.dry_run and should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        download_urls(
            [args.playlist], output_dir=args.output, cookie_file=cookie_file,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy,
            smart_filters=cli_smart_filters, embed_metadata=cli_embed_metadata,
            is_bulk=True, clip_range=args.clip, subtitles=args.subtitles,
            split_chapters=args.split_chapters,
            use_archive=cli_use_archive, sponsorblock=args.sponsorblock,
            dry_run=args.dry_run, workers=cli_workers, filename_template=args.template,
            organize_mode=cli_organize_mode, speed_limit=cli_speed_limit
        )
    elif args.file:
        from features.bulk_file import download_from_file
        from ui.quality import choose_bulk_quality

        if not args.dry_run and should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        download_from_file(
            args.file, output_dir=args.output, cookie_file=cookie_file,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy,
            smart_filters=cli_smart_filters, embed_metadata=cli_embed_metadata,
            use_archive=cli_use_archive, sponsorblock=args.sponsorblock,
            dry_run=args.dry_run, split_chapters=args.split_chapters,
            workers=cli_workers, filename_template=args.template,
            organize_mode=cli_organize_mode, speed_limit=cli_speed_limit
        )
    elif args.user:
        from features.profile import download_profile
        from ui.quality import choose_bulk_quality

        if should_prompt_quality and sys.stdin.isatty():
            q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        download_profile(
            args.user, output_dir=args.output, cookie_file=cookie_file,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy,
            smart_filters=cli_smart_filters, embed_metadata=cli_embed_metadata,
            clip_range=args.clip, subtitles=args.subtitles,
            split_chapters=args.split_chapters,
            use_archive=cli_use_archive, sponsorblock=args.sponsorblock,
            workers=cli_workers, filename_template=args.template,
            organize_mode=cli_organize_mode, speed_limit=cli_speed_limit
        )
    elif args.urls:
        from features.downloader import download_urls
        from ui.quality import choose_bulk_quality, choose_single_video_quality

        if not args.dry_run and should_prompt_quality and sys.stdin.isatty():
            if len(args.urls) == 1:
                q_res = choose_single_video_quality(args.urls[0], cookie_file=cookie_file)
            else:
                q_res = choose_bulk_quality()
            if q_res is not None:
                mode, video_quality, audio_format, audio_quality = q_res
        download_urls(
            args.urls, output_dir=args.output, cookie_file=cookie_file,
            mode=mode, video_quality=video_quality,
            audio_format=audio_format, audio_quality=audio_quality,
            delay=args.delay,
            use_aria2=args.aria2, normalize=args.normalize,
            transcode=args.transcode, proxy=args.proxy,
            smart_filters=cli_smart_filters, embed_metadata=cli_embed_metadata,
            clip_range=args.clip, subtitles=args.subtitles,
            split_chapters=args.split_chapters,
            use_archive=cli_use_archive, sponsorblock=args.sponsorblock,
            dry_run=args.dry_run, workers=cli_workers, filename_template=args.template,
            organize_mode=cli_organize_mode, speed_limit=cli_speed_limit
        )
    else:
        interactive_menu()

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        console.print("[bold yellow][!] Operation interrupted by user. Exiting...[/bold yellow]")
        sys.exit(0)
