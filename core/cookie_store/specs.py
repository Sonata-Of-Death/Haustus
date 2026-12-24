"""Data-driven cookie specifications for all 11 supported platforms."""
from dataclasses import dataclass


@dataclass(frozen=True)
class PlatformCookieSpec:
    """Metadata describing cookie formatting, storage, and guidance for a platform."""

    platform_id: str
    display_name: str
    domains: tuple[tuple[str, str, str], ...]  # (domain, include_subdomains, secure)
    default_cookie_key: str
    temp_suffix: str
    saved_message: str
    handle_keys: tuple[str, ...] = ()
    min_raw_len: int = 10
    tutorial_steps: tuple[str, ...] = ()
    fallback_platform: str | None = None


_PLATFORM_ALIASES: dict[str, str] = {
    "twitter": "x",
    "sc": "soundcloud",
    "snd": "soundcloud",
    "rd": "reddit",
    "fb": "facebook",
    "pin": "pinterest",
    "ttv": "twitch",
    "th": "threads",
    "thread": "threads",
    "sp": "spotify",
}


def normalize_platform_key(platform: str) -> str:
    """Normalize platform ID or short alias to canonical key."""
    clean = str(platform or "").strip().lower()
    return _PLATFORM_ALIASES.get(clean, clean)


COOKIE_SPECS: dict[str, PlatformCookieSpec] = {
    "instagram": PlatformCookieSpec(
        platform_id="instagram",
        display_name="Instagram",
        domains=(
            (".instagram.com", "TRUE", "TRUE"),
            (".tiktok.com", "TRUE", "TRUE"),
            (".byteoversea.com", "TRUE", "TRUE"),
            ("www.tiktok.com", "FALSE", "FALSE"),
            (".youtube.com", "TRUE", "TRUE"),
        ),
        default_cookie_key="sessionid",
        temp_suffix="_ig_cookie.txt",
        saved_message="[bold green][OK] Formatted Netscape cookies saved to configuration.[/bold green]",
        handle_keys=("ds_user_id",),
        min_raw_len=16,
        tutorial_steps=(
            "Open Instagram.com in your web browser and ensure you are logged in.",
            "Press F12 to open Developer Tools, then navigate to Application (or Storage) -> Cookies -> https://www.instagram.com.",
            "Find the cookie named 'sessionid' and copy its Value string.",
            "Alternatively, use a browser extension like 'Get cookies.txt LOCALLY' to export cookies.txt.",
            "Paste either the sessionid value or the file path directly into the prompt.",
        ),
    ),
    "tiktok": PlatformCookieSpec(
        platform_id="tiktok",
        display_name="TikTok",
        domains=(
            (".tiktok.com", "TRUE", "TRUE"),
            (".byteoversea.com", "TRUE", "TRUE"),
            ("www.tiktok.com", "FALSE", "FALSE"),
            (".ibytedtos.com", "TRUE", "TRUE"),
        ),
        default_cookie_key="sessionid",
        temp_suffix="_tt.txt",
        saved_message="[bold green][OK] TikTok Netscape cookies saved to configuration.[/bold green]",
        handle_keys=("uid",),
        min_raw_len=10,
        tutorial_steps=(
            "Open TikTok.com in your web browser and log in to your account.",
            "Press F12 -> Developer Tools -> Application -> Cookies -> https://www.tiktok.com.",
            "Locate 'sessionid' (or 'sessionid_ss') and copy its Value.",
            "Alternatively, export cookies using 'Get cookies.txt LOCALLY' or 'Cookie-Editor'.",
            "Or download your user_data.json data export file from TikTok Privacy settings.",
        ),
    ),
    "youtube": PlatformCookieSpec(
        platform_id="youtube",
        display_name="YouTube",
        domains=((".youtube.com", "TRUE", "TRUE"),),
        default_cookie_key="SID",
        temp_suffix="_yt.txt",
        saved_message="[bold green][OK] YouTube Netscape cookies saved to configuration.[/bold green]",
        min_raw_len=10,
        tutorial_steps=(
            "Open YouTube.com in your web browser and sign in to your Google/YouTube account.",
            "Install the browser extension 'Get cookies.txt LOCALLY' (Chrome, Edge, Firefox).",
            "While on YouTube.com, open the extension and click 'Export'.",
            "Save the file as 'youtube_cookies.txt' or copy its full path.",
            "This allows downloading private playlists (Watch Later 'WL', Liked Videos 'LL', and unlisted videos).",
        ),
    ),
    "x": PlatformCookieSpec(
        platform_id="x",
        display_name="X (Twitter)",
        domains=(
            (".x.com", "TRUE", "TRUE"),
            (".twitter.com", "TRUE", "TRUE"),
            ("x.com", "FALSE", "FALSE"),
        ),
        default_cookie_key="auth_token",
        temp_suffix="_x.txt",
        saved_message="[bold green][OK] X (Twitter) Netscape cookies saved to configuration.[/bold green]",
        min_raw_len=10,
        tutorial_steps=(
            "Open X.com (Twitter) in your web browser and ensure you are logged in.",
            "Press F12 to open Developer Tools -> Application (or Storage) -> Cookies -> https://x.com.",
            "Find 'auth_token' and copy its Value string (also copy 'ct0' if available).",
            "Alternatively, export cookies using browser extension 'Get cookies.txt LOCALLY' or 'Cookie-Editor'.",
            "Paste either the auth_token value, 'auth_token=...; ct0=...', or file path directly into the prompt.",
        ),
    ),
    "soundcloud": PlatformCookieSpec(
        platform_id="soundcloud",
        display_name="SoundCloud",
        domains=((".soundcloud.com", "TRUE", "TRUE"),),
        default_cookie_key="oauth_token",
        temp_suffix="_sc.txt",
        saved_message="[bold green][OK] SoundCloud Netscape cookies saved to configuration.[/bold green]",
        min_raw_len=10,
        tutorial_steps=(
            "Open SoundCloud.com in your web browser and ensure you are logged in.",
            "Press F12 to open Developer Tools -> Application (or Storage) -> Cookies -> https://soundcloud.com.",
            "Find 'oauth_token' and copy its Value string.",
            "Alternatively, export cookies using browser extension 'Get cookies.txt LOCALLY' or 'Cookie-Editor'.",
            "Paste either oauth_token, 'oauth_token=...; ...', or file path directly into the prompt.",
        ),
    ),
    "reddit": PlatformCookieSpec(
        platform_id="reddit",
        display_name="Reddit",
        domains=((".reddit.com", "TRUE", "TRUE"),),
        default_cookie_key="reddit_session",
        temp_suffix="_rd.txt",
        saved_message="[bold green][OK] Reddit Netscape cookies saved to configuration.[/bold green]",
        min_raw_len=15,
        tutorial_steps=(
            "Open Reddit.com in your web browser and ensure you are logged in.",
            "Press F12 -> Developer Tools -> Application -> Cookies -> https://www.reddit.com.",
            "Find 'reddit_session' and copy its Value string.",
            "Alternatively, export cookies using browser extension 'Get cookies.txt LOCALLY' or 'Cookie-Editor'.",
            "Paste either reddit_session, cookie header string, or file path directly into the prompt.",
        ),
    ),
    "facebook": PlatformCookieSpec(
        platform_id="facebook",
        display_name="Facebook",
        domains=(
            (".facebook.com", "TRUE", "TRUE"),
            ("www.facebook.com", "FALSE", "FALSE"),
        ),
        default_cookie_key="c_user",
        temp_suffix="_fb.txt",
        saved_message="[bold green][OK] Facebook Netscape cookies saved to configuration.[/bold green]",
        handle_keys=("c_user",),
        min_raw_len=5,
        tutorial_steps=(
            "Open Facebook.com in your web browser and ensure you are logged in.",
            "Press F12 -> Developer Tools -> Application -> Cookies -> https://www.facebook.com.",
            "Find 'c_user' (user ID) and 'xs' (session secret) values.",
            "Alternatively, export cookies using browser extension 'Get cookies.txt LOCALLY' or 'Cookie-Editor'.",
            "Paste either 'c_user=...; xs=...', 'c_user:xs', or file path directly into the prompt.",
        ),
    ),
    "pinterest": PlatformCookieSpec(
        platform_id="pinterest",
        display_name="Pinterest",
        domains=(
            (".pinterest.com", "TRUE", "TRUE"),
            ("www.pinterest.com", "FALSE", "FALSE"),
        ),
        default_cookie_key="_pinterest_sess",
        temp_suffix="_pin.txt",
        saved_message="[bold green][OK] Pinterest Netscape cookies saved to configuration.[/bold green]",
        min_raw_len=10,
        tutorial_steps=(
            "Open Pinterest.com in your web browser and ensure you are logged in.",
            "Press F12 -> Developer Tools -> Application -> Cookies -> https://www.pinterest.com.",
            "Find '_pinterest_sess' and copy its Value string.",
            "Alternatively, export cookies using browser extension 'Get cookies.txt LOCALLY' or 'Cookie-Editor'.",
            "Paste either '_pinterest_sess' value, cookie header, or file path directly into the prompt.",
        ),
    ),
    "twitch": PlatformCookieSpec(
        platform_id="twitch",
        display_name="Twitch",
        domains=(
            (".twitch.tv", "TRUE", "TRUE"),
            ("www.twitch.tv", "FALSE", "FALSE"),
        ),
        default_cookie_key="auth-token",
        temp_suffix="_ttv.txt",
        saved_message="[bold green][OK] Twitch Netscape cookies saved to configuration.[/bold green]",
        handle_keys=("login", "name"),
        min_raw_len=10,
        tutorial_steps=(
            "Open Twitch.tv in your web browser and ensure you are logged in.",
            "Press F12 -> Developer Tools -> Application -> Cookies -> https://www.twitch.tv.",
            "Find 'auth-token' and copy its Value string.",
            "Alternatively, export cookies using browser extension 'Get cookies.txt LOCALLY' or 'Cookie-Editor'.",
            "Paste either the auth-token value, cookie string, or file path directly into the prompt.",
        ),
    ),
    "threads": PlatformCookieSpec(
        platform_id="threads",
        display_name="Threads",
        domains=(
            (".threads.net", "TRUE", "TRUE"),
            ("www.threads.net", "FALSE", "FALSE"),
            (".instagram.com", "TRUE", "TRUE"),
        ),
        default_cookie_key="sessionid",
        temp_suffix="_th.txt",
        saved_message="[bold green][OK] Threads Netscape cookies saved to configuration.[/bold green]",
        handle_keys=("ds_user_id",),
        min_raw_len=10,
        fallback_platform="instagram",
        tutorial_steps=(
            "Open Threads.net in your web browser and ensure you are logged in.",
            "Press F12 -> Developer Tools -> Application -> Cookies -> https://www.threads.net.",
            "Find 'sessionid' and 'ds_user_id' values.",
            "Alternatively, export cookies using browser extension 'Get cookies.txt LOCALLY' or 'Cookie-Editor'.",
            "Note: If you already configured Instagram cookies, Threads can automatically use them!",
        ),
    ),
    "spotify": PlatformCookieSpec(
        platform_id="spotify",
        display_name="Spotify",
        domains=(
            (".spotify.com", "TRUE", "TRUE"),
            ("open.spotify.com", "FALSE", "FALSE"),
        ),
        default_cookie_key="sp_dc",
        temp_suffix="_sp.txt",
        saved_message="[bold green][OK] Spotify Netscape cookies saved to configuration.[/bold green]",
        min_raw_len=10,
        tutorial_steps=(
            "Open open.spotify.com in your web browser and ensure you are logged in.",
            "Press F12 -> Developer Tools -> Application -> Cookies -> https://open.spotify.com.",
            "Find 'sp_dc' (and optionally 'sp_key') and copy the Value string.",
            "Alternatively, export cookies using browser extension 'Get cookies.txt LOCALLY' or 'Cookie-Editor'.",
            "Paste either 'sp_dc' value, cookie header, or file path directly into the prompt.",
        ),
    ),
}
