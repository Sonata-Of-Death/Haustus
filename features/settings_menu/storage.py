"""Destination folders, organization mode, filename template, links files, and clipboard watcher menus."""
import os
import time

from core.config import ConfigManager
from core.constants import A7_DANGER, A7_MUTED, A7_OK, A7_SIGNAL, assign_menu_hotkey
from core.naming import FILENAME_TEMPLATE_PRESETS, preview_template, validate_template
from ui.components import ask_input, interactive_confirm, interactive_select, pause_prompt
from ui.theme import clear_terminal, console


def _select_organize_mode(cfg: ConfigManager) -> None:
    """Prompt for output directory organization mode."""
    opts: list[dict] = [
        {"key": "1", "title": "Flat [Default]", "desc": "Save all files directly inside the output directory", "value": "flat"},
        {"key": "2", "title": "By Platform", "desc": "Group downloads into <output>/<Platform>/ subfolders", "value": "by_platform"},
        {"key": "3", "title": "By Platform & Creator", "desc": "Group downloads into <output>/<Platform>/<Creator>/ subfolders", "value": "by_platform_and_creator"},
        {"key": "0", "title": "[BACK] Cancel", "desc": "Keep current setting", "value": "cancel"},
    ]
    def_idx = {"flat": 0, "by_platform": 1, "by_platform_and_creator": 2}.get(cfg.get_organize_mode(), 0)
    pick = interactive_select(
        "FOLDER ORGANIZATION MODE",
        opts,
        default_index=def_idx,
        border_style=A7_SIGNAL,
        breadcrumb="Settings  >  Folders  >  Organize Mode",
    )
    if pick in ("flat", "by_platform", "by_platform_and_creator"):
        cfg.set_organize_mode(pick)
        console.print(f"[bold {A7_OK}][OK] Organization mode set to: {pick}[/bold {A7_OK}]")
        time.sleep(0.5)


def _select_filename_template(cfg: ConfigManager) -> None:
    """Interactive selector for custom filename template presets and patterns."""
    cur = cfg.get_filename_template()
    console.print(f"[dim]Current template:[/dim] [bold {A7_SIGNAL}]{cur}[/bold {A7_SIGNAL}]")
    console.print(f"[dim]Live preview:    [/dim] [bold {A7_OK}]{preview_template(cur)}[/bold {A7_OK}]")
    opts = [
        {
            "key": assign_menu_hotkey(idx),
            "title": tpl,
            "desc": f"{desc} -> {preview_template(tpl)}",
            "value": tpl,
        }
        for idx, (_key, (tpl, desc)) in enumerate(FILENAME_TEMPLATE_PRESETS.items(), 1)
    ]
    opts.append({
        "key": assign_menu_hotkey(len(opts) + 1),
        "title": "[CUSTOM] Enter Custom Template",
        "desc": "Tokens: [Title] [Creator] [Date] [Platform] [ID] [Index] [Quality]",
        "value": "custom",
    })
    opts.append({"key": "0", "title": "[BACK] Cancel", "desc": "Keep current template", "value": "cancel"})
    pick = interactive_select(
        "FILENAME TEMPLATE",
        opts,
        default_index=0,
        border_style=A7_SIGNAL,
        breadcrumb="Settings  >  Folders  >  Template",
    )
    if pick in ("cancel", "0", None):
        return
    chosen = pick
    if pick == "custom":
        raw = ask_input("[bold cyan]Enter filename template (e.g. [Date] - [Creator] - [Title])[/bold cyan]", default=cur)
        if not raw:
            return
        chosen = raw.strip()
    ok, msgs = validate_template(chosen)
    if not ok:
        console.print(f"[bold red][-] Invalid template: {'; '.join(msgs)}[/bold red]")
        pause_prompt("Press [Enter] to continue...")
        return
    cfg.set_filename_template(chosen)
    console.print(f"[bold {A7_OK}][OK] Template saved: {chosen}[/bold {A7_OK}]")
    console.print(f"[dim]Preview: {preview_template(chosen)}[/dim]")
    for w in msgs:
        console.print(f"[yellow][WARN] {w}[/yellow]")
    time.sleep(0.8)


def manage_folders_menu(cfg: ConfigManager) -> None:
    """Submenu for download destination folders and auto-organization."""
    org_labels = {
        "flat": "Flat",
        "by_platform": "By Platform",
        "by_platform_and_creator": "By Platform & Creator",
    }
    while True:
        clear_terminal()
        def_dir = cfg.get_default_output_dir()
        dirs = cfg.get_output_dirs()
        org_desc = org_labels.get(cfg.get_organize_mode(), cfg.get_organize_mode())

        f_opts = [
            {"key": "1", "title": "[ADD] Add New Download Folder", "desc": "Register another destination path", "value": "add"},
            {"key": "2", "title": "[DEFAULT] Set Default Download Folder", "desc": "Select which folder is used by default", "value": "set_default"},
            {"key": "3", "title": "[REMOVE] Remove Download Folder", "desc": "Remove from registered list", "value": "remove"},
            {"key": "4", "title": f"[ORGANIZE] Organization Mode: [{org_desc}]", "desc": "Flat, By Platform, or By Platform & Creator", "value": "organize"},
            {"key": "5", "title": f"[TEMPLATE] Filename Template: [{cfg.get_filename_template()}]", "desc": "Customize output naming like [Date] - [Creator] - [Title]", "value": "template"},
            {"key": "0", "title": "[BACK] Return to Settings", "desc": "Go back", "value": "back"},
        ]
        f_title = f"DESTINATION FOLDERS ({len(dirs)} saved, default: {os.path.basename(def_dir) or def_dir})"
        f_pick = interactive_select(f_title, f_opts, default_index=0, border_style=A7_SIGNAL, breadcrumb="Settings  >  Folders")
        if f_pick in ("back", "cancel", "0"):
            break

        if f_pick == "add":
            raw_p = ask_input("[bold cyan]Enter new directory path[/bold cyan]")
            if raw_p:
                norm_p = os.path.abspath(raw_p.strip("\"'"))
                set_def = interactive_confirm("Set as default download folder?", default=False)
                cfg.add_output_dir(norm_p, set_as_default=set_def)
                console.print(f"[bold green][OK] Registered folder: {norm_p}[/bold green]")
                time.sleep(0.5)
        elif f_pick == "set_default":
            if not dirs:
                continue
            d_opts = [{"key": assign_menu_hotkey(i), "title": os.path.basename(d) or d, "desc": d, "value": d} for i, d in enumerate(dirs, 1)]
            d_opts.append({"key": "0", "title": "[CANCEL] Cancel", "desc": "Cancel", "value": "cancel"})
            chosen = interactive_select("SELECT DEFAULT FOLDER", d_opts, default_index=0, border_style=A7_OK, breadcrumb="Settings  >  Folders  >  Set Default")
            if chosen not in ("cancel", "0"):
                cfg.set_default_output_dir(chosen)
                console.print(f"[bold {A7_OK}][OK] Default folder set to: {chosen}[/bold {A7_OK}]")
                time.sleep(0.5)
        elif f_pick == "remove":
            if len(dirs) <= 1:
                console.print(f"[{A7_MUTED}][!] Cannot remove the only remaining destination folder.[/{A7_MUTED}]")
                pause_prompt("Press [Enter] to continue...")
                continue
            d_opts = [{"key": assign_menu_hotkey(i), "title": os.path.basename(d) or d, "desc": d, "value": d} for i, d in enumerate(dirs, 1)]
            d_opts.append({"key": "0", "title": "[CANCEL] Cancel", "desc": "Cancel", "value": "cancel"})
            chosen = interactive_select("SELECT FOLDER TO REMOVE", d_opts, default_index=0, border_style=A7_DANGER, breadcrumb="Settings  >  Folders  >  Remove")
            if chosen not in ("cancel", "0"):
                cfg.remove_output_dir(chosen)
                console.print(f"[bold green][OK] Removed: {chosen}[/bold green]")
                time.sleep(0.5)
        elif f_pick == "organize":
            _select_organize_mode(cfg)
        elif f_pick == "template":
            _select_filename_template(cfg)


def manage_clipboard_watcher_menu(cfg: ConfigManager) -> None:
    """Submenu for Clipboard Watcher configuration (Phase 2 foundation)."""
    while True:
        clear_terminal()
        enabled = cfg.get_clipboard_watcher_enabled()
        mode = cfg.get_clipboard_watcher_mode()
        scope = cfg.get_clipboard_watcher_scope()
        bell = cfg.get_clipboard_watcher_bell()

        cw_opts = [
            {"key": "1", "title": f"Watcher Status: [{'ENABLED' if enabled else 'DISABLED'}]", "desc": "Toggle clipboard URL monitoring on/off", "value": "toggle_enabled"},
            {"key": "2", "title": f"Intake Mode: [{mode.upper()}]", "desc": "Queue URLs for review or Auto-download immediately", "value": "mode"},
            {"key": "3", "title": f"URL Scope: [{scope}]", "desc": "Match 11 core platforms only or all HTTP(S) URLs", "value": "scope"},
            {"key": "4", "title": f"Terminal Bell: [{'ON' if bell else 'OFF'}]", "desc": "Ring terminal bell when a matching URL is captured", "value": "toggle_bell"},
            {"key": "0", "title": "[BACK] Return to Links Files", "desc": "Go back", "value": "back"},
        ]
        pick = interactive_select(
            "CLIPBOARD WATCHER SETTINGS",
            cw_opts,
            default_index=0,
            border_style=A7_SIGNAL,
            breadcrumb="Settings  >  Links Files  >  Clipboard Watcher",
        )
        if pick in ("back", "cancel", "0"):
            break
        if pick == "toggle_enabled":
            cfg.set_clipboard_watcher_enabled(not enabled)
        elif pick == "mode":
            m_idx = {"queue": 0, "auto": 1}.get(mode, 0)
            m_pick = interactive_select(
                "CLIPBOARD INTAKE MODE",
                [
                    {"key": "1", "title": "Queue [Default]", "desc": "Collect detected URLs into a batch queue", "value": "queue"},
                    {"key": "2", "title": "Auto", "desc": "Automatically trigger download on detected URL", "value": "auto"},
                    {"key": "0", "title": "[BACK] Cancel", "desc": "Keep current setting", "value": "cancel"},
                ],
                default_index=m_idx,
                border_style=A7_SIGNAL,
            )
            if m_pick in ("queue", "auto"):
                cfg.set_clipboard_watcher_mode(m_pick)
        elif pick == "scope":
            s_idx = {"platforms_11": 0, "all_urls": 1}.get(scope, 0)
            s_pick = interactive_select(
                "CLIPBOARD URL SCOPE",
                [
                    {"key": "1", "title": "11 Core Platforms [Default]", "desc": "Capture links from Haustus 11 supported platforms only", "value": "platforms_11"},
                    {"key": "2", "title": "All URLs", "desc": "Capture any HTTP/HTTPS URL copied to clipboard", "value": "all_urls"},
                    {"key": "0", "title": "[BACK] Cancel", "desc": "Keep current setting", "value": "cancel"},
                ],
                default_index=s_idx,
                border_style=A7_SIGNAL,
            )
            if s_pick in ("platforms_11", "all_urls"):
                cfg.set_clipboard_watcher_scope(s_pick)
        elif pick == "toggle_bell":
            cfg.set_clipboard_watcher_bell(not bell)


def manage_links_files_menu(cfg: ConfigManager) -> None:
    """Submenu for registered links files and clipboard watcher settings."""
    while True:
        clear_terminal()
        def_file = cfg.get_default_links_file()
        files = cfg.get_links_files()
        def_name = os.path.basename(def_file) if def_file else "None"
        cw_state = "Enabled" if cfg.get_clipboard_watcher_enabled() else "Disabled"

        l_opts = [
            {"key": "1", "title": "[ADD] Add / Register Links File", "desc": "Register any .txt links file on disk", "value": "add"},
            {"key": "2", "title": "[DEFAULT] Set Default Links File", "desc": "Set primary file for automatic bulk downloading", "value": "set_default"},
            {"key": "3", "title": "[CLEAR-DEF] Clear Default Selection", "desc": "Prompt for file choice instead of using default", "value": "clear_default"},
            {"key": "4", "title": "[REMOVE] Remove from Registered List", "desc": "Remove file from quick-access list", "value": "remove"},
            {"key": "5", "title": f"[WATCHER] Clipboard Watcher [{cw_state}]", "desc": "Configure clipboard URL monitoring mode, scope & bell", "value": "clipboard"},
            {"key": "0", "title": "[BACK] Return to Settings", "desc": "Go back", "value": "back"},
        ]
        l_title = f"LINKS FILES ({len(files)} registered, default: {def_name})"
        l_pick = interactive_select(l_title, l_opts, default_index=0, border_style=A7_SIGNAL, breadcrumb="Settings  >  Links Files")
        if l_pick in ("back", "cancel", "0"):
            break

        if l_pick == "add":
            raw_f = ask_input(f"[bold {A7_SIGNAL}]Enter path to links text file[/bold {A7_SIGNAL}]")
            if raw_f:
                norm_f = os.path.abspath(raw_f.strip("\"'"))
                if os.path.isfile(norm_f):
                    set_def = interactive_confirm("Set as default links file?", default=False)
                    cfg.add_links_file(norm_f, set_as_default=set_def)
                    console.print(f"[bold {A7_OK}][OK] Registered: {norm_f}[/bold {A7_OK}]")
                    time.sleep(0.5)
                else:
                    console.print(f"[bold {A7_DANGER}][-] File not found: {norm_f}[/bold {A7_DANGER}]")
                    pause_prompt("Press [Enter] to continue...")
        elif l_pick == "set_default":
            if not files:
                console.print(f"[{A7_MUTED}][!] No links files registered yet.[/{A7_MUTED}]")
                pause_prompt("Press [Enter] to continue...")
                continue
            fl_opts = [{"key": assign_menu_hotkey(i), "title": os.path.basename(f), "desc": f, "value": f} for i, f in enumerate(files, 1)]
            fl_opts.append({"key": "0", "title": "[CANCEL] Cancel", "desc": "Cancel", "value": "cancel"})
            chosen = interactive_select("SELECT DEFAULT LINKS FILE", fl_opts, default_index=0, border_style=A7_OK, breadcrumb="Settings  >  Links Files  >  Set Default")
            if chosen not in ("cancel", "0"):
                cfg.set_default_links_file(chosen)
                console.print(f"[bold {A7_OK}][OK] Default links file set to: {chosen}[/bold {A7_OK}]")
                time.sleep(0.5)
        elif l_pick == "clear_default":
            cfg.set_default_links_file(None)
            console.print(f"[bold {A7_OK}][OK] Default links file cleared. Program will prompt next time.[/bold {A7_OK}]")
            time.sleep(0.5)
        elif l_pick == "remove":
            if not files:
                console.print(f"[{A7_MUTED}][!] No files registered.[/{A7_MUTED}]")
                pause_prompt("Press [Enter] to continue...")
                continue
            fl_opts = [{"key": assign_menu_hotkey(i), "title": os.path.basename(f), "desc": f, "value": f} for i, f in enumerate(files, 1)]
            fl_opts.append({"key": "0", "title": "[CANCEL] Cancel", "desc": "Cancel", "value": "cancel"})
            chosen = interactive_select("SELECT FILE TO REMOVE", fl_opts, default_index=0, border_style=A7_DANGER, breadcrumb="Settings  >  Links Files  >  Remove")
            if chosen not in ("cancel", "0"):
                cfg.remove_links_file(chosen)
                console.print(f"[bold {A7_OK}][OK] Removed: {chosen}[/bold {A7_OK}]")
                time.sleep(0.5)
        elif l_pick == "clipboard":
            manage_clipboard_watcher_menu(cfg)
