"""Concurrent health checks for saved cookie session profiles (headless)."""
import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from core.cookie_store.specs import COOKIE_SPECS, normalize_platform_key
from core.cookie_store.verifiers import (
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
from core.instances import config_mgr

_VerifierFn = Callable[[str], tuple[bool, str]]

_HEALTH_VERIFIERS: dict[str, _VerifierFn] = {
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


@dataclass(frozen=True)
class SessionHealthResult:
    """Result of verifying one saved cookie profile."""

    platform: str
    profile_name: str
    is_default: bool
    status: str  # "ACTIVE" | "EXPIRED" | "MISSING" | "ERROR"
    detail: str
    elapsed_ms: int


def _check_one_profile(
    platform: str,
    profile: dict[str, Any],
    default_name: str | None,
) -> SessionHealthResult:
    name = str(profile.get("name") or "unknown")
    is_def = bool(default_name and name == default_name)
    file_path = str(profile.get("file") or "")
    t0 = time.perf_counter()

    if not file_path or not os.path.isfile(file_path):
        return SessionHealthResult(
            platform=platform,
            profile_name=name,
            is_default=is_def,
            status="MISSING",
            detail="Session file missing on disk",
            elapsed_ms=int((time.perf_counter() - t0) * 1000),
        )

    verifier = _HEALTH_VERIFIERS.get(normalize_platform_key(platform))
    if verifier is None:
        return SessionHealthResult(
            platform=platform,
            profile_name=name,
            is_default=is_def,
            status="ERROR",
            detail="No verifier registered for platform",
            elapsed_ms=int((time.perf_counter() - t0) * 1000),
        )

    try:
        ok, msg = verifier(file_path)
        return SessionHealthResult(
            platform=platform,
            profile_name=name,
            is_default=is_def,
            status="ACTIVE" if ok else "EXPIRED",
            detail=str(msg or ""),
            elapsed_ms=int((time.perf_counter() - t0) * 1000),
        )
    except Exception as exc:
        return SessionHealthResult(
            platform=platform,
            profile_name=name,
            is_default=is_def,
            status="ERROR",
            detail=str(exc),
            elapsed_ms=int((time.perf_counter() - t0) * 1000),
        )


def check_all_sessions_health(
    cfg: Any = None,
    platform: str | None = None,
    max_workers: int = 6,
) -> list[SessionHealthResult]:
    """Verify all saved cookie profiles concurrently in deterministic platform order."""
    active_cfg = cfg if cfg is not None else config_mgr
    if platform:
        platforms = [normalize_platform_key(platform)]
    else:
        platforms = list(COOKIE_SPECS.keys())

    tasks: list[tuple[str, dict[str, Any], str | None]] = []
    for plat in platforms:
        profiles = active_cfg.get_cookie_profiles(plat) or []
        def_name = active_cfg.get_default_cookie_profile_name(plat)
        for prof in profiles:
            if isinstance(prof, dict):
                tasks.append((plat, prof, def_name))

    if not tasks:
        return []

    if len(tasks) == 1:
        p, prof, def_n = tasks[0]
        return [_check_one_profile(p, prof, def_n)]

    worker_count = max(1, min(max_workers, len(tasks)))
    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        futures = [pool.submit(_check_one_profile, p, prof, def_n) for p, prof, def_n in tasks]
        return [f.result() for f in futures]
