"""YouTube playlist download workflow."""
from core.cookies import (
    resolve_cookie_file,
)
from features.downloader import (
    download_urls,
)
from platforms.youtube import (
    choose_youtube_playlist_to_download,
)
from ui.components import (
    pause_prompt,
)
from ui.quality import (
    run_preflight_screen,
)
from ui.theme import (
    clear_terminal,
    config_mgr,
)


def run_youtube_playlist_menu():
    """Run YouTube playlist download workflow."""
    clear_terminal()
    policy = config_mgr.get_cookie_policy()
    pl_url = choose_youtube_playlist_to_download(cookie_file=None)
    if not pl_url:
        return
    needs_auth = ("list=WL" in pl_url or "list=LL" in pl_url)
    c_file = config_mgr.get_effective_cookie_file("youtube") if (needs_auth or policy == "always_use_cookies") else None
    if needs_auth and not c_file:
        c_file = resolve_cookie_file("youtube", required=True)
        if not c_file:
            return
    effective_policy = "auth_required" if needs_auth else policy

    pf = run_preflight_screen(
        target_label=pl_url,
        platform="youtube",
        is_single=False,
        cookie_file=c_file,
    )
    if not pf:
        return

    download_urls(
        [pl_url],
        output_dir=pf["output_dir"],
        cookie_file=c_file,
        mode=pf["mode"],
        video_quality=pf["video_quality"],
        audio_format=pf["audio_format"],
        audio_quality=pf["audio_quality"],
        smart_filters=pf["smart_filters"],
        embed_metadata=pf["embed_metadata"],
        is_bulk=True,
        clip_range=pf["clip_range"],
        subtitles=pf["subtitles"],
        split_chapters=pf.get("split_chapters", False),
        normalize=pf.get("normalize", False),
        sponsorblock=pf.get("sponsorblock"),
        filename_template=pf.get("filename_template"),
        organize_mode=pf.get("organize_mode"),
        workers=pf.get("workers"),
        cookie_policy=effective_policy,
    )
    pause_prompt("Press [Enter] or [Esc] to return to main menu...")
