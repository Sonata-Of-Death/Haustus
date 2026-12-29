"""Interactive multi-line URL paste workflow."""
from features.downloader import (
    download_urls,
)
from ui.components import (
    ask_input,
    pause_prompt,
)
from ui.quality import (
    choose_single_video_quality,
    pop_prefetched_info,
    resolve_embed_metadata,
    resolve_output_dir,
    resolve_quality_settings,
)
from ui.theme import (
    clear_terminal,
    config_mgr,
    console,
)


def run_paste_urls_menu():
    """Run interactive URL paste workflow."""
    clear_terminal()
    console.print("[bold cyan]Paste your URLs below (press Enter on empty line or [Esc] to finish/cancel):[/bold cyan]")
    lines: list[str] = []
    while True:
        line = ask_input(f"URL #{len(lines)+1} (or Enter to finish)")
        if line is None:
            break
        if not line.strip() or line.strip().upper() == "END":
            break
        for sub_line in line.splitlines():
            cleaned_sub = sub_line.strip().strip('"').strip("'")
            if cleaned_sub and cleaned_sub.upper() != "END":
                lines.append(cleaned_sub)
    if not lines:
        return

    out_dir = resolve_output_dir()
    if not out_dir:
        return
    policy = config_mgr.get_cookie_policy()
    prefetched = None
    if len(lines) == 1:
        mode = config_mgr.get_default_mode()
        if mode:
            mode, quality, af, aq = resolve_quality_settings(mode_override=mode)
        else:
            q_res = choose_single_video_quality(lines[0], cookie_file=None, allow_cancel=True)
            if q_res is None:
                pop_prefetched_info(lines[0])
                return
            mode, quality, af, aq = q_res
            p_info = pop_prefetched_info(lines[0])
            if p_info:
                prefetched = {lines[0]: p_info}
    else:
        mode, quality, af, aq = resolve_quality_settings()

    embed_meta = resolve_embed_metadata()
    download_urls(
        lines, output_dir=out_dir,
        mode=mode, video_quality=quality, audio_format=af, audio_quality=aq,
        embed_metadata=embed_meta, is_bulk=False,
        cookie_policy=policy, prefetched_info=prefetched,
    )
    pause_prompt("Press [Enter] or [Esc] to return to main menu...")
