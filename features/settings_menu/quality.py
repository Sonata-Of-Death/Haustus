"""Default quality, language, and SponsorBlock configuration submenu."""
from core.config import ConfigManager
from core.constants import A7_SIGNAL
from ui.components import ask_input, interactive_select
from ui.theme import clear_terminal, console


def _select_audio_language(cfg: ConfigManager) -> None:
    """Prompt for preferred audio track language ISO code."""
    opts: list[dict] = [
        {"key": "1", "title": "Default / Auto (No Preference)", "desc": "Use platform default audio track", "value": None},
        {"key": "2", "title": "English (en)", "desc": "Prefer English audio track when multi-audio exists", "value": "en"},
        {"key": "3", "title": "Arabic (ar)", "desc": "Prefer Arabic audio track when multi-audio exists", "value": "ar"},
        {"key": "4", "title": "Japanese (ja)", "desc": "Prefer Japanese audio track when multi-audio exists", "value": "ja"},
        {"key": "5", "title": "Spanish (es)", "desc": "Prefer Spanish audio track when multi-audio exists", "value": "es"},
        {"key": "6", "title": "French (fr)", "desc": "Prefer French audio track when multi-audio exists", "value": "fr"},
        {"key": "7", "title": "Custom ISO Code", "desc": "Enter a custom ISO 639-1 code (e.g. de, ko, tr)", "value": "custom"},
        {"key": "0", "title": "[BACK] Cancel", "desc": "Keep current setting", "value": "cancel"},
    ]
    cur_val = cfg.get_preferred_audio_lang()
    def_idx = {None: 0, "en": 1, "ar": 2, "ja": 3, "es": 4, "fr": 5}.get(cur_val, 6)
    pick = interactive_select(
        "PREFERRED AUDIO LANGUAGE",
        opts,
        default_index=def_idx,
        border_style=A7_SIGNAL,
        breadcrumb="Settings  >  Quality  >  Audio Language",
    )
    if pick == "cancel":
        return
    if pick == "custom":
        raw = ask_input("[bold cyan]Enter ISO 639-1 language code (e.g. de, fr, ko)[/bold cyan]")
        if raw and raw.strip():
            cfg.set_preferred_audio_lang(raw.strip().lower())
            console.print(f"[bold green][OK] Preferred audio language set to: {cfg.get_preferred_audio_lang()}[/bold green]")
        return
    cfg.set_preferred_audio_lang(pick)
    console.print("[bold green][OK] Preferred audio language updated.[/bold green]")


def _select_subtitle_languages(cfg: ConfigManager) -> None:
    """Prompt for preferred subtitle language patterns."""
    opts: list[dict] = [
        {"key": "1", "title": "English + Arabic [en.*, ar.*] (Default)", "desc": "Download English and Arabic subtitles", "value": ["en.*", "ar.*"]},
        {"key": "2", "title": "English Only [en.*]", "desc": "Download English subtitles only", "value": ["en.*"]},
        {"key": "3", "title": "Arabic Only [ar.*]", "desc": "Download Arabic subtitles only", "value": ["ar.*"]},
        {"key": "4", "title": "All Available [all]", "desc": "Download all available subtitle languages", "value": ["all"]},
        {"key": "5", "title": "Custom Comma-Separated List", "desc": "e.g. en.*, fr.*, ja.*", "value": "custom"},
        {"key": "0", "title": "[BACK] Cancel", "desc": "Keep current setting", "value": "cancel"},
    ]
    cur_langs = cfg.get_preferred_sub_langs()
    def_idx = next((i for i, o in enumerate(opts) if o["value"] == cur_langs), 4)
    pick = interactive_select(
        "PREFERRED SUBTITLE LANGUAGES",
        opts,
        default_index=def_idx,
        border_style=A7_SIGNAL,
        breadcrumb="Settings  >  Quality  >  Subtitles",
    )
    if pick == "cancel":
        return
    if pick == "custom":
        raw = ask_input("[bold cyan]Enter comma-separated subtitle patterns (e.g. en.*, ar.*, ja.*)[/bold cyan]")
        if raw and raw.strip():
            langs = [part.strip() for part in raw.split(",") if part.strip()]
            if langs:
                cfg.set_preferred_sub_langs(langs)
                console.print(f"[bold green][OK] Preferred subtitle languages set to: {', '.join(cfg.get_preferred_sub_langs())}[/bold green]")
        return
    if isinstance(pick, list):
        cfg.set_preferred_sub_langs(pick)
        console.print("[bold green][OK] Preferred subtitle languages updated.[/bold green]")


def _select_sponsorblock_mode(cfg: ConfigManager) -> None:
    """Prompt for SponsorBlock segment skipping mode."""
    opts: list[dict] = [
        {"key": "1", "title": "Disabled [Default]", "desc": "Keep all video segments untouched", "value": "disabled"},
        {"key": "2", "title": "Sponsors Only", "desc": "Remove paid sponsor segments via SponsorBlock", "value": "sponsors_only"},
        {"key": "3", "title": "All Non-Music Segments", "desc": "Remove sponsor, selfpromo, interaction, intro, outro, music_offtopic", "value": "all_non_music"},
        {"key": "0", "title": "[BACK] Cancel", "desc": "Keep current setting", "value": "cancel"},
    ]
    def_idx = {"disabled": 0, "sponsors_only": 1, "all_non_music": 2}.get(cfg.get_sponsorblock_mode(), 0)
    pick = interactive_select(
        "SPONSORBLOCK SEGMENT REMOVAL",
        opts,
        default_index=def_idx,
        border_style=A7_SIGNAL,
        breadcrumb="Settings  >  Quality  >  SponsorBlock",
    )
    if pick in ("disabled", "sponsors_only", "all_non_music"):
        cfg.set_sponsorblock_mode(pick)
        console.print(f"[bold green][OK] SponsorBlock mode set to: {pick}[/bold green]")


def _select_default_mode(cfg: ConfigManager) -> None:
    m_opts = [
        {"key": "1", "title": "Prompt Every Time (Default)", "desc": "Ask video or audio on each download", "value": "ask"},
        {"key": "2", "title": "Video Mode Always", "desc": "Download video with merged audio directly", "value": "video"},
        {"key": "3", "title": "Audio Mode Always", "desc": "Download audio only directly", "value": "audio"},
    ]
    def_idx = {None: 0, "video": 1, "audio": 2}.get(cfg.get_default_mode(), 0)
    m_pick = interactive_select("SELECT DEFAULT MODE", m_opts, default_index=def_idx, border_style=A7_SIGNAL)
    if m_pick != "cancel":
        cfg.set_default_mode(None if m_pick == "ask" else m_pick)
        console.print("[bold green][OK] Mode preference updated.[/bold green]")


def _select_default_video_quality(cfg: ConfigManager) -> None:
    vq_opts = [
        {"key": "1", "title": "Prompt Every Time (Default)", "desc": "Ask resolution for each download", "value": "ask"},
        {"key": "2", "title": "Best Available (Native Max 4K/1080p)", "desc": "Always best quality without asking", "value": "best"},
        {"key": "3", "title": "4K Ultra HD (2160p)", "desc": "Cap at 4K", "value": "2160"},
        {"key": "4", "title": "2K Quad HD (1440p)", "desc": "Cap at 1440p", "value": "1440"},
        {"key": "5", "title": "Full HD (1080p)", "desc": "Cap at 1080p standard", "value": "1080"},
        {"key": "6", "title": "HD (720p)", "desc": "Cap at 720p", "value": "720"},
        {"key": "7", "title": "SD (480p)", "desc": "Cap at 480p", "value": "480"},
        {"key": "8", "title": "Data Saver (360p)", "desc": "Cap at 360p", "value": "360"},
    ]
    def_idx = {None: 0, "best": 1, "2160": 2, "1440": 3, "1080": 4, "720": 5, "480": 6, "360": 7}.get(cfg.get_default_video_quality(), 0)
    vq_pick = interactive_select("SELECT DEFAULT VIDEO QUALITY", vq_opts, default_index=def_idx, border_style="green")
    if vq_pick != "cancel":
        cfg.set_default_video_quality(None if vq_pick == "ask" else vq_pick)
        console.print("[bold green][OK] Video quality preference updated.[/bold green]")


def _select_default_audio_format(cfg: ConfigManager) -> None:
    af_opts = [
        {"key": "1", "title": "Prompt Every Time", "desc": "Ask container format each time", "value": "ask"},
        {"key": "2", "title": "MP3", "desc": "Universal compatibility", "value": "mp3"},
        {"key": "3", "title": "M4A (AAC)", "desc": "Apple / modern compatibility", "value": "m4a"},
        {"key": "4", "title": "FLAC", "desc": "Lossless studio quality", "value": "flac"},
        {"key": "5", "title": "WAV", "desc": "Uncompressed lossless", "value": "wav"},
        {"key": "6", "title": "OPUS", "desc": "Ultra efficient modern codec", "value": "opus"},
    ]
    def_idx = {None: 0, "mp3": 1, "m4a": 2, "flac": 3, "wav": 4, "opus": 5}.get(cfg.get_default_audio_format(), 0)
    af_pick = interactive_select("SELECT DEFAULT AUDIO FORMAT", af_opts, default_index=def_idx, border_style="magenta")
    if af_pick != "cancel":
        cfg.set_default_audio_format(None if af_pick == "ask" else af_pick)
        console.print("[bold green][OK] Audio format preference updated.[/bold green]")


def _select_default_audio_quality(cfg: ConfigManager) -> None:
    aq_opts = [
        {"key": "1", "title": "Prompt Every Time", "desc": "Ask bitrate each time", "value": "ask"},
        {"key": "2", "title": "320 kbps (Audiophile Extreme)", "desc": "Maximum bitrate", "value": "320"},
        {"key": "3", "title": "256 kbps (Studio Quality)", "desc": "Very high fidelity", "value": "256"},
        {"key": "4", "title": "192 kbps (Standard High Quality)", "desc": "Balanced (Recommended)", "value": "192"},
        {"key": "5", "title": "128 kbps (Standard Quality)", "desc": "Compact file size", "value": "128"},
        {"key": "6", "title": "64 kbps (Voice / Podcast Saver)", "desc": "Smallest file size", "value": "64"},
    ]
    def_idx = {None: 0, "320": 1, "256": 2, "192": 3, "128": 4, "64": 5}.get(cfg.get_default_audio_quality(), 0)
    aq_pick = interactive_select("SELECT DEFAULT AUDIO BITRATE", aq_opts, default_index=def_idx, border_style="magenta")
    if aq_pick != "cancel":
        cfg.set_default_audio_quality(None if aq_pick == "ask" else aq_pick)
        console.print("[bold green][OK] Audio bitrate preference updated.[/bold green]")


def manage_quality_menu(cfg: ConfigManager) -> None:
    """Submenu for pre-configuring default mode, qualities, languages, and SponsorBlock."""
    handlers = {
        "mode": _select_default_mode,
        "video_quality": _select_default_video_quality,
        "audio_fmt": _select_default_audio_format,
        "audio_q": _select_default_audio_quality,
        "audio_lang": _select_audio_language,
        "sub_langs": _select_subtitle_languages,
        "sponsorblock": _select_sponsorblock_mode,
    }
    while True:
        clear_terminal()
        cur_mode = cfg.get_default_mode() or "Prompt Every Time"
        cur_v_q = cfg.get_default_video_quality() or "Prompt Every Time"
        cur_a_fmt = cfg.get_default_audio_format() or "Prompt Every Time"
        cur_a_q_raw = cfg.get_default_audio_quality()
        cur_a_q = f"{cur_a_q_raw}k" if (cur_a_q_raw and cur_a_q_raw.isdigit()) else (cur_a_q_raw or "Prompt Every Time")
        cur_alang = cfg.get_preferred_audio_lang() or "Auto"
        cur_slangs = ", ".join(cfg.get_preferred_sub_langs())
        cur_sb = cfg.get_sponsorblock_mode()

        q_opts = [
            {"key": "1", "title": f"Default Download Mode: [{cur_mode.upper()}]", "desc": "Video, Audio, or Prompt Each Time", "value": "mode"},
            {"key": "2", "title": f"Default Video Quality: [{cur_v_q}]", "desc": "Best, 4K, 2K, 1080p, 720p, etc.", "value": "video_quality"},
            {"key": "3", "title": f"Default Audio Format: [{cur_a_fmt.upper()}]", "desc": "MP3, M4A, FLAC, WAV, OPUS", "value": "audio_fmt"},
            {"key": "4", "title": f"Default Audio Bitrate: [{cur_a_q}]", "desc": "320k, 256k, 192k, 128k, 64k", "value": "audio_q"},
            {"key": "5", "title": f"Preferred Audio Language: [{cur_alang}]", "desc": "Prefer specific audio track language (multi-audio)", "value": "audio_lang"},
            {"key": "6", "title": f"Preferred Subtitle Languages: [{cur_slangs}]", "desc": "Subtitle language patterns when subtitles are enabled", "value": "sub_langs"},
            {"key": "7", "title": f"SponsorBlock Mode: [{cur_sb}]", "desc": "Skip sponsored / non-music segments automatically", "value": "sponsorblock"},
            {"key": "8", "title": "[CLEAR] Clear All Quality Defaults", "desc": "Revert to prompting every time", "value": "clear"},
            {"key": "0", "title": "[BACK] Return to Settings", "desc": "Go back", "value": "back"},
        ]
        q_sel = interactive_select("DEFAULT QUALITY, LANGUAGES & SPONSORBLOCK", q_opts, default_index=0, border_style="green")
        if q_sel in ("back", "cancel", "0"):
            break
        if q_sel == "clear":
            cfg.set_default_mode(None)
            cfg.set_default_video_quality(None)
            cfg.set_default_audio_format(None)
            cfg.set_default_audio_quality(None)
            console.print("[bold green][OK] All quality defaults cleared. Program will prompt on each run.[/bold green]")
        elif q_sel in handlers:
            handlers[q_sel](cfg)
