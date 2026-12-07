"""Headless system diagnostics for Haustus runtime environment."""
import importlib.metadata
import os
import platform
import re
import shutil
import tempfile
from typing import Any

from core.clipboard import detect_clipboard_backend
from core.config import ConfigManager, _get_private_state_dir
from core.constants import PLATFORMS_REGISTRY


def _resolve_haustus_version() -> str:
    """Resolve active haustus version from local pyproject.toml or installed metadata."""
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
        return "1.2.0"


def _resolve_yt_dlp_version() -> str | None:
    """Return installed yt-dlp version string if available."""
    try:
        import yt_dlp
        return str(getattr(yt_dlp.version, "__version__", "") or "") or None
    except Exception:
        return None


def _resolve_ffmpeg_path() -> str | None:
    """Locate ffmpeg executable via imageio-ffmpeg or system PATH."""
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return os.path.abspath(exe)
    except Exception:
        pass
    sys_ffmpeg = shutil.which("ffmpeg")
    return os.path.abspath(sys_ffmpeg) if sys_ffmpeg else None


def _check_mutagen_available() -> bool:
    """Check whether mutagen audio tagging package is importable."""
    try:
        import mutagen  # noqa: F401
        return True
    except Exception:
        return False


def _is_path_writable(target_dir: str) -> bool:
    """Check if target_dir (or its nearest existing ancestor) is writable."""
    probe = os.path.abspath(target_dir)
    while probe and not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return False
        probe = parent
    if not probe or not os.path.isdir(probe):
        return False
    try:
        with tempfile.TemporaryFile(dir=probe):
            return True
    except OSError:
        return False


def run_diagnostics(cfg: ConfigManager) -> dict[str, Any]:
    """Collect headless system, dependency, and configuration diagnostics."""
    output_dir = cfg.get_default_output_dir()
    ffmpeg_path = _resolve_ffmpeg_path()
    logs_dir = _get_private_state_dir("logs")
    state_dir = os.path.dirname(logs_dir)
    clip_ok, clip_backend = detect_clipboard_backend()
    configured_platforms = [
        plat["id"] for plat in PLATFORMS_REGISTRY if cfg.get_cookie_profiles(plat["id"])
    ]

    return {
        "python_version": platform.python_version(),
        "haustus_version": _resolve_haustus_version(),
        "yt_dlp_version": _resolve_yt_dlp_version(),
        "ffmpeg_path": ffmpeg_path,
        "ffmpeg_ok": bool(ffmpeg_path and os.path.isfile(ffmpeg_path)),
        "aria2c_available": bool(shutil.which("aria2c")),
        "mutagen_available": _check_mutagen_available(),
        "clipboard_ok": clip_ok,
        "clipboard_backend": clip_backend,
        "output_dir": output_dir,
        "output_dir_writable": _is_path_writable(output_dir),
        "state_dir": state_dir,
        "configured_platforms": configured_platforms,
    }
