"""Settings overview dashboard and interactive main configuration menu."""
import sys

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from core.config import ConfigManager
from core.constants import A7_BRASS, A7_DANGER, A7_MUTED, A7_SIGNAL, A7_TEXT
from core.cookies import show_cookie_tutorial
from features.settings_menu.behavior import (
    manage_archive_menu,
    manage_metadata_menu,
    manage_speed_limiter_menu,
)
from features.settings_menu.cookies import manage_cookies_menu
from features.settings_menu.quality import manage_quality_menu
from features.settings_menu.storage import manage_folders_menu, manage_links_files_menu
from ui.components import interactive_confirm, pause_prompt, select_platform_grid
from ui.quality import format_audio_quality_label
from ui.theme import (
    BOX_STYLES,
    PLATFORMS_REGISTRY,
    clear_terminal,
    console,
    get_key,
    init_windows_terminal,
    render_screen,
)

_SETTINGS_ACTIONS = (
    {"key": "1", "label": "Cookies", "desc": "Accounts & session cookies for 11 platforms", "danger": False},
    {"key": "2", "label": "Quality", "desc": "Default mode, quality, audio/sub languages & SponsorBlock", "danger": False},
    {"key": "3", "label": "Folders", "desc": "Destination directories, default folder & auto-organize", "danger": False},
    {"key": "4", "label": "Links files", "desc": "Registered .txt links lists & clipboard watcher settings", "danger": False},
    {"key": "5", "label": "Metadata", "desc": "Cover art and ID3 metadata tags embedding preferences", "danger": False},
    {"key": "6", "label": "Speed", "desc": "Bandwidth speed limiter & rate throttling", "danger": False},
    {"key": "7", "label": "History", "desc": "Download history tracking & duplicate skipping", "danger": False},
    {"key": "8", "label": "Guides", "desc": "Platform cookie extraction step-by-step tutorials", "danger": False},
    {"key": "0", "label": "Back", "desc": "Return to Main Navigation Menu", "danger": False},
    {"key": "9", "label": "Reset", "desc": "Reset all configuration settings to factory defaults", "danger": True},
)


def render_current_settings_panel(cfg: ConfigManager, print_to_console: bool = True) -> Table:
    """Render storage, behavior, and accounts summary panels for current settings."""
    t_stor = Table.grid(expand=True, padding=(0, 1))
    t_stor.add_column(style=f"dim {A7_MUTED}", width=16)
    t_stor.add_column(style=f"{A7_TEXT}")
    t_stor.add_row("Primary folder", cfg.get_default_output_dir())
    org_labels = {
        "flat": "Flat",
        "by_platform": "By platform",
        "by_platform_and_creator": "By platform & creator",
    }
    t_stor.add_row("Organize", org_labels.get(cfg.get_organize_mode(), "Flat"))
    t_stor.add_row("Template", cfg.get_filename_template())
    t_stor.add_row("Links files", f"{len(cfg.get_links_files())} registered")
    t_stor.add_row("Default mode", cfg.get_default_mode() or "Prompt each time")
    t_stor.add_row("Video quality", cfg.get_default_video_quality() or "Prompt each time")
    af_raw = cfg.get_default_audio_format()
    aq_raw = cfg.get_default_audio_quality()
    if af_raw:
        audio_preset_lbl = format_audio_quality_label(af_raw, aq_raw)
    elif aq_raw:
        audio_preset_lbl = f"Prompt ({aq_raw}k)" if aq_raw.isdigit() else f"Prompt ({aq_raw})"
    else:
        audio_preset_lbl = "Prompt"
    t_stor.add_row("Audio preset", audio_preset_lbl)
    p_stor = Panel(t_stor, title="STORAGE", title_align="left", box=BOX_STYLES["normal"], border_style=A7_SIGNAL)

    t_beh = Table.grid(expand=True, padding=(0, 1))
    t_beh.add_column(style=f"dim {A7_MUTED}", width=16)
    t_beh.add_column(style=f"{A7_TEXT}")
    m_val = cfg.get_default_embed_metadata()
    m_str = "Always embed" if m_val is True else ("Never embed" if m_val is False else "Prompt every time")
    t_beh.add_row("Metadata", m_str)
    t_beh.add_row("Speed limit", cfg.get_default_speed_limit() or "Unlimited")
    sb_labels = {
        "disabled": "Disabled",
        "sponsors_only": "Sponsors only",
        "all_non_music": "All non-music",
    }
    t_beh.add_row("SponsorBlock", sb_labels.get(cfg.get_sponsorblock_mode(), "Disabled"))
    t_beh.add_row("Audio lang", cfg.get_preferred_audio_lang() or "Auto")
    t_beh.add_row("Sub langs", ", ".join(cfg.get_preferred_sub_langs()))
    t_beh.add_row("History bulk", cfg.get_archive_bulk_mode().capitalize())
    t_beh.add_row("History single", cfg.get_archive_single_mode().capitalize())
    t_beh.add_row("Missing file", cfg.get_archive_missing_policy().capitalize())
    t_beh.add_row("Cookie policy", "Public first" if cfg.get_cookie_policy() == "public_first" else "Always cookies")
    t_beh.add_row("Workers", str(cfg.get_default_workers()))
    p_beh = Panel(t_beh, title="BEHAVIOUR", title_align="left", box=BOX_STYLES["normal"], border_style=A7_SIGNAL)

    top_grid = Table.grid(expand=True)
    top_grid.add_column(ratio=1)
    top_grid.add_column(ratio=1)
    top_grid.add_row(p_stor, p_beh)

    active_count = sum(1 for p in PLATFORMS_REGISTRY if cfg.get_cookie_profiles(p["id"]))
    t_acc = Table.grid(expand=True, padding=(0, 1))
    for _ in range(4):
        t_acc.add_column(ratio=1)

    acc_items = []
    for p in PLATFORMS_REGISTRY:
        profs = cfg.get_cookie_profiles(p["id"])
        def_p = cfg.get_default_cookie_profile_name(p["id"])
        handle = def_p or profs[0]["name"] if profs else "--"
        acc_items.append(f"{p['name']} [{handle}]")

    for r in range(3):
        row_c = acc_items[r * 4 : (r + 1) * 4]
        while len(row_c) < 4:
            row_c.append("")
        t_acc.add_row(*row_c)

    p_acc = Panel(
        t_acc,
        title=f"ACCOUNTS   {active_count} of {len(PLATFORMS_REGISTRY)} signed in",
        title_align="left",
        box=BOX_STYLES["normal"],
        border_style=A7_SIGNAL,
    )

    combined = Table.grid(expand=True)
    combined.add_column(ratio=1)
    combined.add_row(top_grid)
    combined.add_row(p_acc)

    if print_to_console:
        console.print(top_grid)
        console.print(p_acc)
    return combined


def _render_actions_panel(cur_act: int) -> Panel:
    t_act = Table.grid(expand=True, padding=(0, 1))
    for _ in range(5):
        t_act.add_column(ratio=1)

    for row_idx in range(2):
        row_cells: list[Text | str] = []
        for col_idx in range(5):
            idx = row_idx * 5 + col_idx
            if idx < len(_SETTINGS_ACTIONS):
                act = _SETTINGS_ACTIONS[idx]
                is_active = idx == cur_act
                ptr = "> " if is_active else "  "
                if act.get("danger"):
                    label = f"{ptr}[{act['key']}] {act['label']} [CONFIRM]" if is_active else f"{ptr}[{act['key']}] {act['label']}"
                    style = f"bold {A7_DANGER}" if is_active else f"dim {A7_DANGER}"
                else:
                    label = f"{ptr}[{act['key']}] {act['label']}"
                    style = f"bold {A7_SIGNAL}" if is_active else f"{A7_TEXT}"
                row_cells.append(Text(label, style=style))
            else:
                row_cells.append("")
        t_act.add_row(*row_cells)

    active_item = _SETTINGS_ACTIONS[cur_act]
    desc_text = Text.assemble(
        ("Selected: ", f"dim {A7_MUTED}"),
        (f"[{active_item['key']}] {active_item['label']}", f"bold {A7_SIGNAL}"),
        ("  -  ", f"dim {A7_MUTED}"),
        (str(active_item["desc"]), f"{A7_BRASS}" if active_item.get("danger") else f"{A7_TEXT}"),
    )

    act_box = Table.grid(expand=True)
    act_box.add_column(ratio=1)
    act_box.add_row(t_act)
    act_box.add_row("")
    act_box.add_row(desc_text)
    return Panel(act_box, title="ACTIONS", title_align="left", box=BOX_STYLES["focus"], border_style=A7_SIGNAL)


def _show_settings_help() -> None:
    help_grid = Table.grid(expand=True, padding=(0, 2))
    help_grid.add_column(style="bold cyan", width=18)
    help_grid.add_column(style="white")
    help_grid.add_row("[Arrows] / [WASD]", "Navigate between settings actions")
    help_grid.add_row("[Enter] / [Space]", "Open selected configuration submenu")
    help_grid.add_row("[1-9] / [0]", "Jump directly to numbered action")
    help_grid.add_row("[Esc] / [Q]", "Return to Main Menu")
    help_grid.add_row("[?]", "Show this help screen")
    console.print(Panel(help_grid, title="SETTINGS SHORTCUTS", box=BOX_STYLES["focus"], border_style=A7_SIGNAL))
    pause_prompt("Press [Enter] or [Esc] to resume...")


def _dispatch_settings_action(cfg: ConfigManager, selected_key: str) -> None:
    if selected_key == "1":
        manage_cookies_menu(cfg)
    elif selected_key == "2":
        manage_quality_menu(cfg)
    elif selected_key == "3":
        manage_folders_menu(cfg)
    elif selected_key == "4":
        manage_links_files_menu(cfg)
    elif selected_key == "5":
        manage_metadata_menu(cfg)
    elif selected_key == "6":
        manage_speed_limiter_menu(cfg)
    elif selected_key == "7":
        manage_archive_menu(cfg)
    elif selected_key == "8":
        plat_choice = select_platform_grid(breadcrumb="Settings  >  Tutorials", title="SELECT TUTORIAL")
        if plat_choice:
            show_cookie_tutorial(plat_choice)
            pause_prompt()
    elif selected_key == "9" and interactive_confirm("Are you sure you want to RESET all configuration settings?", default=False):
        cfg.reset_to_defaults()
        console.print("[bold green][OK] Configuration reset to defaults.[/bold green]")
        pause_prompt()


def manage_configuration_menu(cfg: ConfigManager) -> None:
    """Interactive grid-based Settings dashboard."""
    init_windows_terminal()
    if not sys.stdin.isatty():
        render_current_settings_panel(cfg, print_to_console=True)
        return

    cur_act = 0
    last_lines = 0
    footer_keys = "[Arrows/WASD] Move  [Enter] Select  [1-9/0] Jump  [?] Help  [Esc] Back"

    try:
        sys.stdout.write("\033[?25l")
        sys.stdout.flush()

        while True:
            body_grid = Table.grid(expand=True)
            body_grid.add_column(ratio=1)
            body_grid.add_row(render_current_settings_panel(cfg, print_to_console=False))
            body_grid.add_row(_render_actions_panel(cur_act))

            screen = render_screen("Settings", body_grid, footer_keys)
            with console.capture() as cap:
                console.print(screen)
            rendered_text = cap.get()
            lines = rendered_text.count("\n")

            out_buf = f"\033[{last_lines}F\033[0J" + rendered_text if last_lines > 0 else rendered_text
            sys.stdout.write(out_buf)
            sys.stdout.flush()
            last_lines = lines

            key = get_key()
            if key in ("right", "d", "l", "tab"):
                cur_act = (cur_act + 1) % len(_SETTINGS_ACTIONS)
            elif key in ("left", "a", "h"):
                cur_act = (cur_act - 1) % len(_SETTINGS_ACTIONS)
            elif key in ("down", "s", "j"):
                cur_act = cur_act + 5 if cur_act < 5 else cur_act - 5
            elif key in ("up", "w", "k"):
                cur_act = cur_act - 5 if cur_act >= 5 else cur_act + 5
            elif key in ("esc", "q", "Q"):
                if last_lines > 0:
                    sys.stdout.write(f"\033[{last_lines}F\033[0J")
                    sys.stdout.flush()
                break
            elif key == "?":
                if last_lines > 0:
                    sys.stdout.write(f"\033[{last_lines}F\033[0J")
                    sys.stdout.flush()
                last_lines = 0
                _show_settings_help()
                continue
            else:
                selected_key = None
                if key in ("enter", "space"):
                    selected_key = str(_SETTINGS_ACTIONS[cur_act]["key"])
                else:
                    for idx, act in enumerate(_SETTINGS_ACTIONS):
                        if act["key"] == key:
                            selected_key = str(key)
                            cur_act = idx
                            break

                if selected_key is None:
                    continue
                if last_lines > 0:
                    sys.stdout.write(f"\033[{last_lines}F\033[0J")
                    sys.stdout.flush()
                last_lines = 0

                if selected_key in ("0", "back"):
                    break
                _dispatch_settings_action(cfg, selected_key)
                clear_terminal()
                last_lines = 0
    finally:
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()
