"""Cookie profile management submenu."""
import os
import time
from collections.abc import Callable

from core.config import ConfigManager
from core.constants import A7_SIGNAL, assign_menu_hotkey
from core.cookies import (
    detect_account_username,
    normalize_platform_key,
    prepare_platform_cookies,
    show_cookie_tutorial,
    verify_facebook_session,
    verify_instagram_session,
    verify_pinterest_session,
    verify_reddit_session,
    verify_soundcloud_session,
    verify_spotify_session,
    verify_threads_session,
    verify_tiktok_session,
    verify_twitch_session,
    verify_x_session,
    verify_youtube_session,
)
from ui.components import (
    ask_input,
    interactive_confirm,
    interactive_select,
    pause_prompt,
    select_platform_grid,
)
from ui.theme import clear_terminal, console

_SessionVerifier = Callable[[str], tuple[bool, str]]

_SESSION_VERIFIERS: dict[str, _SessionVerifier] = {
    "instagram": verify_instagram_session,
    "tiktok": verify_tiktok_session,
    "youtube": verify_youtube_session,
    "x": verify_x_session,
    "soundcloud": verify_soundcloud_session,
    "reddit": verify_reddit_session,
    "facebook": verify_facebook_session,
    "pinterest": verify_pinterest_session,
    "twitch": verify_twitch_session,
    "threads": verify_threads_session,
    "spotify": verify_spotify_session,
}


def _pick_cookie_profile(
    title: str,
    profiles: list[dict[str, str]],
    def_name: str | None,
    border_style: str,
) -> str:
    """Prompt the user to pick one saved cookie profile (or 'cancel')."""
    p_opts = [
        {
            "key": assign_menu_hotkey(i),
            "title": p["name"],
            "desc": "[Default Profile]" if p["name"] == def_name else "[Active Profile]",
            "value": p["name"],
        }
        for i, p in enumerate(profiles, 1)
    ]
    p_opts.append({"key": "0", "title": "[CANCEL] Cancel", "desc": "Cancel", "value": "cancel"})
    return str(interactive_select(title, p_opts, default_index=0, border_style=border_style))


def _add_cookie_profile(cfg: ConfigManager, plat: str, profiles: list[dict[str, str]]) -> None:
    """Import raw cookie string or file path as an isolated internal session profile."""
    console.print(f"[bold cyan]Paste your {plat.title()} session token / cookie string directly below:[/bold cyan]")
    console.print("[dim](No file needed. The session is saved internally in isolated program storage)[/dim]")
    raw_c = ask_input("> ")
    if not raw_c:
        return
    c_path = prepare_platform_cookies(plat, raw_c, save_profile=False)
    if not (c_path and os.path.isfile(c_path)):
        console.print("[bold red][-] Failed to parse cookies.[/bold red]")
        return

    console.print(f"[dim][*] Fetching account details from {plat}...[/dim]")
    detected_user = detect_account_username(plat, c_path)
    if detected_user:
        clean_user = detected_user
        console.print(f"[bold green][OK] Detected account handle:[/bold green] [bold cyan]{clean_user}[/bold cyan]")
    else:
        clean_user = f"@{plat}_{len(profiles) + 1}"
        console.print(f"[bold green][OK] Profile registered as:[/bold green] [bold cyan]{clean_user}[/bold cyan]")

    set_def = interactive_confirm("Set as default profile for this platform?", default=True)
    with open(c_path, "r", encoding="utf-8", errors="ignore") as f:
        cookie_content = f.read()
    cfg.save_internal_session(plat, clean_user, cookie_content, set_as_default=set_def)
    try:
        os.remove(c_path)
    except Exception:
        pass
    console.print(f"[bold green][OK] Added profile '{clean_user}' successfully.[/bold green]")


def _verify_platform_profiles(plat: str, profiles: list[dict[str, str]]) -> None:
    """Verify session validity for all saved profiles of a platform."""
    verifier = _SESSION_VERIFIERS.get(normalize_platform_key(plat))
    console.print(f"[bold cyan][*] Verifying {plat.upper()} profiles...[/bold cyan]")
    for p in profiles:
        pf_path = p["file"]
        if not os.path.isfile(pf_path):
            console.print(f"  Profile '{p['name']}': [bold red]Session file missing[/bold red]")
            continue
        if verifier is None:
            console.print(f"  Profile '{p['name']}': [bold yellow][SKIPPED][/bold yellow] - No verifier registered")
            continue
        ok, msg = verifier(pf_path)
        st = "[bold green][ACTIVE][/bold green]" if ok else "[bold yellow][FAILED][/bold yellow]"
        console.print(f"  Profile '{p['name']}': {st} - {msg}")
    pause_prompt("Press [Enter] to continue...")


def _handle_cookie_action(cfg: ConfigManager, plat: str, act: str) -> None:
    profiles = cfg.get_cookie_profiles(plat)
    def_name = cfg.get_default_cookie_profile_name(plat)

    if act == "add":
        _add_cookie_profile(cfg, plat, profiles)
    elif act == "set_default":
        if not profiles:
            console.print("[yellow][!] No profiles configured yet.[/yellow]")
            return
        chosen = _pick_cookie_profile("SELECT DEFAULT PROFILE", profiles, def_name, "green")
        if chosen not in ("cancel", "0"):
            cfg.set_default_cookie_profile(plat, chosen)
            console.print(f"[bold green][OK] Default profile set to: {chosen}[/bold green]")
    elif act == "edit":
        if not profiles:
            console.print("[yellow][!] No profiles configured yet.[/yellow]")
            return
        chosen = _pick_cookie_profile("SELECT PROFILE TO RENAME", profiles, def_name, "yellow")
        if chosen not in ("cancel", "0"):
            new_n = ask_input("[bold cyan]Enter new account handle (@username)[/bold cyan]", default=chosen)
            if new_n and new_n != chosen:
                clean_n = new_n if new_n.startswith("@") else f"@{new_n}"
                cfg.edit_cookie_profile_name(plat, chosen, clean_n)
                console.print(f"[bold green][OK] Renamed '{chosen}' to '{clean_n}'.[/bold green]")
    elif act == "delete":
        if not profiles:
            console.print("[yellow][!] No profiles configured yet.[/yellow]")
            return
        chosen = _pick_cookie_profile("SELECT PROFILE TO DELETE", profiles, def_name, "red")
        if chosen not in ("cancel", "0") and interactive_confirm(
            f"Are you sure you want to delete profile '{chosen}'?", default=False
        ):
            cfg.delete_cookie_profile(plat, chosen)
            console.print(f"[bold green][OK] Profile '{chosen}' deleted.[/bold green]")
    elif act == "verify":
        if not profiles:
            console.print("[yellow][!] No profiles configured yet.[/yellow]")
            return
        _verify_platform_profiles(plat, profiles)
    elif act == "tutorial":
        show_cookie_tutorial(plat)
        pause_prompt("Press [Enter] to return...")
    elif act == "policy":
        new_pol = "always_use_cookies" if cfg.get_cookie_policy() == "public_first" else "public_first"
        cfg.set_cookie_policy(new_pol)
        console.print(f"[bold green][OK] Cookie strategy updated to: {new_pol}[/bold green]")
        time.sleep(0.5)


def manage_cookies_menu(cfg: ConfigManager) -> None:
    """Submenu for multi-profile cookie management."""
    while True:
        clear_terminal()
        plat = select_platform_grid(breadcrumb="Settings  >  Cookies  >  Platform", title="SELECT PLATFORM")
        if not plat or plat in ("back", "cancel", "0"):
            break

        while True:
            profiles = cfg.get_cookie_profiles(plat)
            def_name = cfg.get_default_cookie_profile_name(plat)
            def_str = f"default: {def_name}" if def_name else "no default"
            p_title = f"{plat.upper()} PROFILES ({len(profiles)} active, {def_str})"

            act_opts = [
                {"key": "1", "title": "[ADD] Add New Cookie Profile", "desc": "Import from file path or paste token directly", "value": "add"},
                {"key": "2", "title": "[DEFAULT] Set Default Profile", "desc": "Choose which profile to use automatically", "value": "set_default"},
                {"key": "3", "title": "[EDIT] Rename / Edit Profile", "desc": "Rename existing profile", "value": "edit"},
                {"key": "4", "title": "[DELETE] Delete Cookie Profile", "desc": "Remove profile and its stored cookies", "value": "delete"},
                {"key": "5", "title": "[VERIFY] Verify Session Validity", "desc": "Test connection and authentication status", "value": "verify"},
                {"key": "6", "title": "[TUTORIAL] View How-To Guide", "desc": "Step-by-step retrieval instructions", "value": "tutorial"},
                {"key": "7", "title": f"[POLICY] Cookie Strategy ({cfg.get_cookie_policy()})", "desc": "Toggle public_first (try anon first) vs always_use_cookies", "value": "policy"},
                {"key": "0", "title": "[BACK] Back to Platforms", "desc": "Return to platform selection", "value": "back"},
            ]
            act = interactive_select(
                p_title,
                act_opts,
                default_index=0,
                border_style=A7_SIGNAL,
                breadcrumb=f"Settings  >  Cookies  >  {plat.title()}",
            )
            if act in ("back", "cancel", "0"):
                break
            _handle_cookie_action(cfg, plat, act)
