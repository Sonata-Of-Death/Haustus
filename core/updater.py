"""Lightweight, opt-out PyPI update notifier with 24h local caching."""
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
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
        return "1.4.2"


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


def detect_install_method() -> str:
    """Detect how haustus is installed: 'pipx', 'uv', 'editable', or 'pip'."""
    prefix = sys.prefix.replace("\\", "/").lower()
    if "/pipx/venvs/" in prefix:
        return "pipx"
    if "/uv/tools/" in prefix:
        return "uv"
    abs_file = os.path.abspath(__file__).replace("\\", "/").lower()
    if "site-packages" not in abs_file and "dist-packages" not in abs_file:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if os.path.exists(os.path.join(repo_root, ".git")) or os.path.exists(
            os.path.join(os.path.dirname(repo_root), ".git")
        ):
            return "editable"
    return "pip"


def get_upgrade_command() -> str:
    """Return the manual fallback upgrade command based on installation environment."""
    prefix = sys.prefix.replace("\\", "/").lower()
    if "/pipx/venvs/" in prefix:
        return "pipx upgrade haustus"
    if "/uv/tools/" in prefix:
        return "uv tool upgrade haustus"
    return "pip install -U haustus"


def build_upgrade_argv(method: str | None = None) -> list[str]:
    """Build subprocess argument list to upgrade haustus."""
    resolved = method or detect_install_method()
    if resolved == "pipx" and shutil.which("pipx"):
        return ["pipx", "upgrade", "haustus"]
    if resolved == "uv" and shutil.which("uv"):
        return ["uv", "tool", "upgrade", "haustus"]
    return [sys.executable, "-m", "pip", "install", "--upgrade", "haustus"]


def _build_notice(current: str, latest: str, url: str) -> dict[str, str] | None:
    if not is_newer_version(latest, current):
        return None
    return {
        "current": current,
        "latest": latest,
        "url": url or f"https://pypi.org/project/haustus/{latest}/",
        "command": "haustus update",
        "fallback_command": get_upgrade_command(),
    }


def _set_available_update(notice: dict[str, str] | None) -> None:
    global _available_update
    with _update_lock:
        _available_update = dict(notice) if notice is not None else None


def _clear_update_cache() -> None:
    """Remove persisted update check cache and clear in-memory notice."""
    cache_path = _get_cache_path()
    try:
        if os.path.isfile(cache_path):
            os.remove(cache_path)
    except OSError:
        logger.debug("Suppressed error removing update cache", exc_info=True)
    _set_available_update(None)


def _fetch_pypi_latest(timeout: float = 2.0) -> tuple[str, str] | None:
    """Query PyPI JSON API and return (latest_version, release_url) or None."""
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
    if not latest:
        return None
    release_url = str(
        info.get("package_url")
        or info.get("project_url")
        or f"https://pypi.org/project/haustus/{latest}/"
    ).strip()
    return latest, release_url


def check_for_update(
    force: bool = False,
    timeout: float = 2.0,
    ignore_opt_out: bool = False,
) -> dict[str, str] | None:
    """Check PyPI (or 24h local cache) for a newer haustus release."""
    if not ignore_opt_out and os.environ.get("HAUSTUS_NO_UPDATE_CHECK") == "1":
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

        fetched = _fetch_pypi_latest(timeout=timeout)
        if not fetched:
            return None
        latest, release_url = fetched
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


def _is_windows_lock_error(output: str) -> bool:
    """Detect Windows executable/file lock failures during self-upgrade."""
    low = output.lower()
    return any(
        marker in low
        for marker in (
            "winerror 5",
            "winerror 32",
            "access is denied",
            "being used by another process",
            "haustus.exe",
        )
    )


def run_self_update(force: bool = False, check_timeout: float = 5.0) -> tuple[bool, str]:
    """Check PyPI and upgrade haustus in place when a newer release exists."""
    current = get_current_version()
    latest = ""
    try:
        fetched = _fetch_pypi_latest(timeout=check_timeout)
        if fetched:
            latest, release_url = fetched
            _write_cache_atomic(
                _get_cache_path(),
                {"checked_at": time.time(), "latest": latest, "url": release_url},
            )
            _set_available_update(_build_notice(current, latest, release_url))
    except Exception as exc:
        logger.debug("Failed checking PyPI during self-update: %s", exc)
        if not force:
            return (
                False,
                f"Could not check PyPI for updates ({exc}). Try running manually: {get_upgrade_command()}",
            )

    if latest and not is_newer_version(latest, current) and not force:
        return True, f"Haustus is already up to date (v{current})."

    method = detect_install_method()
    if method == "editable" and not force:
        return (
            False,
            "Haustus is running from a local git checkout. Run 'git pull' to update, or 'haustus update --force' to install from PyPI.",
        )

    argv = build_upgrade_argv(method)
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=180)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return (
            False,
            f"Upgrade could not run ({exc}). Try running manually: {get_upgrade_command()}",
        )

    if proc.returncode == 0:
        _clear_update_cache()
        if latest and is_newer_version(latest, current):
            return True, f"Updated Haustus from v{current} to v{latest}. Restart Haustus to use the new version."
        return True, f"Haustus upgrade completed (v{latest or current}). Restart Haustus to use the updated package."

    combined = f"{proc.stderr or ''}\n{proc.stdout or ''}".strip()
    if _is_windows_lock_error(combined):
        return (
            False,
            f"Windows locked the running haustus.exe binary. Close Haustus and run: {get_upgrade_command()}",
        )
    lines = [line.strip() for line in combined.splitlines() if line.strip()]
    err_line = lines[-1] if lines else f"exit code {proc.returncode}"
    return False, f"Upgrade failed: {err_line}. Try running manually: {get_upgrade_command()}"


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
