"""Headless-safe interactive cookie profile resolver."""
import os
import sys

from core.constants import assign_menu_hotkey
from core.cookie_store.identity import detect_account_username
from core.cookie_store.preparers import prepare_platform_cookies
from core.cookie_store.specs import normalize_platform_key
from core.cookie_store.tutorials import show_cookie_tutorial
from core.instances import config_mgr
from core.ui_bridge import ask_text, emit, select_option


def resolve_cookie_file(platform: str, force_prompt: bool = False, required: bool = True) -> str | None:
    """Resolve active cookie file for platform, prompting interactively if needed."""
    plat = normalize_platform_key(platform)
    profiles = config_mgr.get_cookie_profiles(plat)
    default_name = config_mgr.get_default_cookie_profile_name(plat)

    if not force_prompt:
        if default_name:
            for p in profiles:
                if p["name"] == default_name and os.path.isfile(p["file"]):
                    return os.path.abspath(p["file"])
        if len(profiles) == 1 and os.path.isfile(profiles[0]["file"]):
            return os.path.abspath(profiles[0]["file"])
        if not profiles and not required:
            return None

    valid_profiles = [p for p in profiles if os.path.isfile(p["file"])]
    if valid_profiles and (force_prompt or not default_name):
        opts = [
            {
                "key": assign_menu_hotkey(i),
                "title": f"Profile: {p['name']}",
                "desc": "[Default Profile]" if p["name"] == default_name else "[Active Profile]",
                "value": p["file"],
            }
            for i, p in enumerate(valid_profiles, 1)
        ]
        opts.append({
            "key": assign_menu_hotkey(len(opts) + 1),
            "title": "[ADD] Add New Profile",
            "desc": "Paste session token directly",
            "value": "add",
        })
        opts.append({
            "key": "0",
            "title": "[CANCEL] Cancel / Continue Without",
            "desc": "Proceed without cookies",
            "value": "cancel",
        })
        sel = select_option(
            f"SELECT {platform.upper()} COOKIE PROFILE",
            opts,
            default_index=0,
            border_style="yellow",
            default_value="cancel",
        )
        if sel not in ("cancel", "add", None):
            return sel
        if sel in ("cancel", None):
            return None

    if not sys.stdin.isatty():
        return None

    emit(f"[bold yellow][!] Authentication required for {platform.title()}. No cookies configured.[/bold yellow]")
    show_cookie_tutorial(plat)

    raw_c = ask_text(f"[bold cyan]Paste {platform.title()} session token / cookies string or file path directly[/bold cyan]")
    if not raw_c:
        emit("[dim]Operation cancelled or continuing without cookies.[/dim]")
        return None

    c_path = prepare_platform_cookies(plat, raw_c, save_profile=False)
    if c_path and os.path.isfile(c_path):
        detected_user = detect_account_username(plat, c_path)
        if detected_user:
            clean_user = detected_user if detected_user.startswith("@") else f"@{detected_user}"
            emit(f"[bold green][OK] Auto-detected account username:[/bold green] [bold cyan]{clean_user}[/bold cyan]")
        else:
            prof_name = ask_text("[bold cyan]Enter account username handle (e.g. @username)[/bold cyan]")
            if not prof_name:
                return os.path.abspath(c_path)
            clean_user = prof_name if prof_name.startswith("@") else f"@{prof_name}"
        with open(c_path, "r", encoding="utf-8", errors="ignore") as f:
            cookie_content = f.read()
        saved_file = config_mgr.save_internal_session(plat, clean_user, cookie_content, set_as_default=True)
        emit(f"[bold green][OK] Saved and set '{clean_user}' as default {platform.title()} profile.[/bold green]")
        return os.path.abspath(saved_file)
    emit("[bold red][-] Failed to parse provided cookies.[/bold red]")
    return None
