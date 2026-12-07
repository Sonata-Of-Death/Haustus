"""Lightweight, opt-out PyPI update notifier with 24h local caching."""
import importlib.metadata
import json
import os
import re
import sys
import threading
import time
from typing import Any

import requests

from .config import _get_private_state_dir
from .logging_utils import get_logger

PYPI_JSON_URL = "https://pypi.org/pypi/haustus/json"
CACHE_TTL_SECONDS = 24 * 3600

logger = get_logger(__name__)

_update_lock = threading.Lock()
_available_update: dict[str, str] | None = None
_check_started = False


def get_current_version() -> str:
    """Return active haustus version from local pyproject.toml or installed metadata."""
    is_installed_pkg = any(seg in os.path.abspath(__file__).lower() for seg in ("site-packages", "dist-packages"))
    pyproject_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "pyproject.toml",
    )
    if not is_installed_pkg and os.path.isfile(pyproject_path):
        try:
            with open(pyproject_path, "r", encoding="utf-8") as f:
                match = re.search(r'^version\s*=\s*"([^"]+)"', f.read(), re.MULTILINE)
            if match:
                return match.group(1)
        except OSError:
            pass
    try:
        return importlib.metadata.version("haustus")
    except Exception:
        logger.debug("Suppressed error reading installed version", exc_info=True)
        return "1.2.0"


def _parse_version(v: str) -> tuple[int, ...]:
    """Parse a version string into comparable numeric segments."""
    cleaned = str(v or "").strip().lstrip("vV")
    head = re.split(r"[-+]", cleaned, maxsplit=1)[0]
    parts: list[int] = []
    for token in head.split("."):
        match = re.match(r"^(\d+)", token.strip())
        if not match:
            break
        parts.append(int(match.group(1)))
    return tuple(parts) if parts else (0,)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if latest is strictly newer than current."""
    if not latest or not current:
        return False
    lat = _parse_version(latest)
    cur = _parse_version(current)
    if lat == (0,):
        return False
    width = max(len(lat), len(cur))
    lat_padded = lat + (0,) * (width - len(lat))
    cur_padded = cur + (0,) * (width - len(cur))
    return lat_padded > cur_padded


def _get_cache_path() -> str:
    return os.path.join(_get_private_state_dir("cache"), "update_check.json")


def _read_fresh_cache(cache_path: str) -> dict[str, Any] | None:
    if not os.path.isfile(cache_path):
        return None
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None
        checked_at = float(data.get("checked_at", 0.0))
        if (time.time() - checked_at) >= CACHE_TTL_SECONDS:
            return None
        if not isinstance(data.get("latest"), str):
            return None
        return data
    except Exception:
        logger.debug("Suppressed error reading update cache", exc_info=True)
        return None


def _write_cache_atomic(cache_path: str, payload: dict[str, Any]) -> None:
    tmp_path = f"{cache_path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp_path, cache_path)
        if os.name == "posix":
            os.chmod(cache_path, 0o600)
    except Exception:
        logger.debug("Suppressed error writing update cache", exc_info=True)
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def get_upgrade_command() -> str:
    """Return the appropriate upgrade command based on installation environment."""
    prefix = sys.prefix.replace("\\", "/").lower()
    if "/pipx/venvs/" in prefix:
        return "pipx upgrade haustus"
    return "pip install -U haustus"


def _build_notice(current: str, latest: str, url: str) -> dict[str, str] | None:
    if not is_newer_version(latest, current):
        return None
    return {
        "current": current,
        "latest": latest,
        "url": url or f"https://pypi.org/project/haustus/{latest}/",
        "command": get_upgrade_command(),
    }


def _set_available_update(notice: dict[str, str] | None) -> None:
    global _available_update
    with _update_lock:
        _available_update = dict(notice) if notice is not None else None


def check_for_update(force: bool = False, timeout: float = 2.0) -> dict[str, str] | None:
    """Check PyPI (or 24h local cache) for a newer haustus release."""
    if os.environ.get("HAUSTUS_NO_UPDATE_CHECK") == "1":
        _set_available_update(None)
        return None

    try:
        current = get_current_version()
        cache_path = _get_cache_path()

        if not force:
            cached = _read_fresh_cache(cache_path)
            if cached is not None:
                notice = _build_notice(current, str(cached.get("latest", "")), str(cached.get("url", "")))
                _set_available_update(notice)
                return notice

        resp = requests.get(
            PYPI_JSON_URL,
            timeout=timeout,
            headers={"Accept": "application/json"},
        )
        resp.raise_for_status()
        data = resp.json()
        info = data.get("info") if isinstance(data, dict) else {}
        if not isinstance(info, dict):
            info = {}
        latest = str(info.get("version") or "").strip()
        release_url = str(
            info.get("package_url")
            or info.get("project_url")
            or (f"https://pypi.org/project/haustus/{latest}/" if latest else "")
        ).strip()

        if latest:
            _write_cache_atomic(
                cache_path,
                {"checked_at": time.time(), "latest": latest, "url": release_url},
            )

        notice = _build_notice(current, latest, release_url)
        _set_available_update(notice)
        return notice
    except Exception:
        logger.debug("Suppressed error in check_for_update", exc_info=True)
        return None


def start_background_update_check() -> None:
    """Launch non-blocking daemon update check once per process."""
    global _check_started
    if os.environ.get("HAUSTUS_NO_UPDATE_CHECK") == "1":
        return
    with _update_lock:
        if _check_started:
            return
        _check_started = True
    thread = threading.Thread(
        target=check_for_update,
        name="haustus-update-check",
        daemon=True,
    )
    thread.start()


def get_available_update() -> dict[str, str] | None:
    """Return cached in-memory update notice dictionary if an update is available."""
    if os.environ.get("HAUSTUS_NO_UPDATE_CHECK") == "1":
        return None
    with _update_lock:
        return dict(_available_update) if _available_update is not None else None
