"""Platform URL classification and public-first / auth-required cookie policy helpers."""
from core.cookies import get_effective_platform_cookie_file
from core.urls import (
    is_facebook_url,
    is_instagram_url,
    is_pinterest_url,
    is_reddit_url,
    is_soundcloud_url,
    is_spotify_url,
    is_threads_url,
    is_tiktok_url,
    is_twitch_url,
    is_x_url,
    is_youtube_url,
)

_PLATFORM_CHECKS = (
    ("youtube", is_youtube_url),
    ("instagram", is_instagram_url),
    ("tiktok", is_tiktok_url),
    ("x", is_x_url),
    ("soundcloud", is_soundcloud_url),
    ("reddit", is_reddit_url),
    ("facebook", is_facebook_url),
    ("pinterest", is_pinterest_url),
    ("twitch", is_twitch_url),
    ("threads", is_threads_url),
    ("spotify", is_spotify_url),
)


def detect_url_platform(url: str) -> str:
    """Classify URL into one of the 11 core platform IDs or 'generic'."""
    for plat_id, fn in _PLATFORM_CHECKS:
        if fn(url):
            return plat_id
    return "generic"


def resolve_effective_policy(
    cookie_file: str | None,
    browser: str | None,
    cookie_policy: str | None,
    configured_policy: str,
) -> str:
    """Determine the effective cookie policy for a download batch."""
    if cookie_file or browser:
        return "auth_required"
    return cookie_policy or configured_policy


def resolve_batch_cookie_file(
    cleaned_urls: list[str],
    cookie_file: str | None,
    effective_policy: str,
) -> str | None:
    """Auto-resolve a single-platform cookie file only when policy requires eager auth."""
    if cookie_file or effective_policy not in ("auth_required", "always_use_cookies"):
        return cookie_file
    platforms = {detect_url_platform(u) for u in cleaned_urls}
    platforms.discard("generic")
    if len(platforms) == 1:
        only_plat = next(iter(platforms))
        return get_effective_platform_cookie_file(only_plat)
    return None
