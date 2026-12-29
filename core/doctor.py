"""Headless system diagnostics and sanitized ZIP support bundle generator."""
import copy
import importlib.metadata
import json
import os
import platform
import re
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from typing import Any

from core.archive_store.ledger import list_failed_urls, load_failed_reasons
from core.clipboard import detect_clipboard_backend
from core.config import ConfigManager, _get_private_state_dir
from core.constants import PLATFORMS_REGISTRY
from core.logging_utils import flush_logging, get_log_files, redact_secrets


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
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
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
        "log_file": os.path.join(logs_dir, "haustus.log"),
        "configured_platforms": configured_platforms,
    }


def _redact_obj(obj: Any) -> Any:
    """Recursively redact secrets inside nested JSON-compatible structures."""
    if isinstance(obj, str):
        return redact_secrets(obj)
    if isinstance(obj, list):
        return [_redact_obj(item) for item in obj]
    if isinstance(obj, dict):
        return {str(k): _redact_obj(v) for k, v in obj.items()}
    return obj


def sanitize_config_for_report(cfg: ConfigManager) -> dict[str, Any]:
    """Return a copy of cfg.data with all cookie payloads, file paths, and secrets redacted."""
    clean = copy.deepcopy(cfg.data)
    cookies_map = clean.get("cookies")
    if isinstance(cookies_map, dict):
        for entry in cookies_map.values():
            if not isinstance(entry, dict):
                continue
            profiles = entry.get("profiles")
            if not isinstance(profiles, list):
                continue
            sanitized_profiles: list[dict[str, Any]] = []
            for prof in profiles:
                if not isinstance(prof, dict):
                    continue
                raw_data = str(prof.get("data") or "")
                sanitized_profiles.append({
                    "name": str(prof.get("name") or ""),
                    "data": f"[REDACTED ({len(raw_data)} bytes)]" if raw_data else "",
                })
            entry["profiles"] = sanitized_profiles
    return _redact_obj(clean)


def _read_redacted_log(log_path: str) -> str:
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            return redact_secrets(f.read())
    except OSError:
        return ""


def _collect_recent_issue_lines(log_files: list[str], limit: int = 60) -> list[str]:
    issues: list[str] = []
    for log_path in log_files:
        text = _read_redacted_log(log_path)
        for line in text.splitlines():
            if "[WARNING]" in line or "[ERROR]" in line or "[CRITICAL]" in line or "Traceback" in line:
                issues.append(line)
    return issues[-limit:]


def _build_doctor_summary_text(
    diag: dict[str, Any],
    generated_at: str,
    failed_reasons: dict[str, dict[str, str]],
    failed_urls: list[str],
    issue_lines: list[str],
) -> str:
    plats = diag.get("configured_platforms") or []
    lines = [
        "HAUSTUS DOCTOR SUPPORT SUMMARY",
        "=" * 48,
        f"Generated (UTC): {generated_at}",
        f"Haustus Version: {diag.get('haustus_version')}",
        f"OS:              {diag.get('os')}",
        f"Python Version:  {diag.get('python_version')}",
        f"yt-dlp Version:  {diag.get('yt_dlp_version') or 'Not installed'}",
        f"FFmpeg:          {'OK - ' + str(diag.get('ffmpeg_path')) if diag.get('ffmpeg_ok') else 'MISSING'}",
        f"aria2c:          {'Available' if diag.get('aria2c_available') else 'Not installed'}",
        f"Mutagen:         {'Available' if diag.get('mutagen_available') else 'MISSING'}",
        f"Clipboard:       {diag.get('clipboard_backend')} ({'OK' if diag.get('clipboard_ok') else 'UNAVAILABLE'})",
        f"Output Dir:      {diag.get('output_dir')} (writable={diag.get('output_dir_writable')})",
        f"State Dir:       {diag.get('state_dir')}",
        f"Signed-in Plats: {', '.join(plats) if plats else 'None (Public mode)'}",
        f"Failed URLs:     {len(failed_urls)}",
        "",
    ]
    if failed_reasons:
        lines.append("RECENT FAILED REASONS:")
        for url, meta in list(failed_reasons.items())[:25]:
            code = meta.get("code") or "UNKNOWN"
            detail = redact_secrets(str(meta.get("detail") or ""))
            lines.append(f"  [{code}] {detail} | {redact_secrets(url)}")
        lines.append("")
    if issue_lines:
        lines.append(f"RECENT LOG WARNINGS/ERRORS (last {len(issue_lines)}):")
        lines.extend(issue_lines)
    else:
        lines.append("RECENT LOG WARNINGS/ERRORS: None recorded.")
    return "\n".join(lines) + "\n"


def _resolve_doctor_zip_path(cfg: ConfigManager, output_path: str | None, stamp: str) -> str:
    filename = f"haustus_doctor_{stamp}.zip"
    if not output_path or not str(output_path).strip():
        target_dir = cfg.get_default_output_dir()
        os.makedirs(target_dir, exist_ok=True)
        return os.path.abspath(os.path.join(target_dir, filename))
    raw = str(output_path).strip()
    if raw.endswith(("/", "\\")) or os.path.isdir(raw):
        os.makedirs(raw, exist_ok=True)
        return os.path.abspath(os.path.join(raw, filename))
    abs_target = os.path.abspath(raw)
    if not abs_target.lower().endswith(".zip"):
        abs_target += ".zip"
    os.makedirs(os.path.dirname(abs_target) or ".", exist_ok=True)
    return abs_target


def export_doctor_bundle(
    cfg: ConfigManager,
    output_path: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Create a sanitized .zip support bundle containing diagnostics, config, and logs."""
    flush_logging()
    now_utc = datetime.now(timezone.utc)
    generated_at = now_utc.strftime("%Y-%m-%d %H:%M:%S UTC")
    stamp = now_utc.strftime("%Y%m%d_%H%M%S")

    diag = run_diagnostics(cfg)
    sanitized_cfg = sanitize_config_for_report(cfg)
    log_files = get_log_files()
    out_dir = cfg.get_default_output_dir()
    failed_reasons = _redact_obj(load_failed_reasons(out_dir))
    failed_urls = [redact_secrets(u) for u in list_failed_urls(out_dir)]
    issue_lines = _collect_recent_issue_lines(log_files, limit=60)
    summary_text = _build_doctor_summary_text(diag, generated_at, failed_reasons, failed_urls, issue_lines)

    zip_path = _resolve_doctor_zip_path(cfg, output_path, stamp)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "diagnostics.json",
            json.dumps({"generated_at_utc": generated_at, **diag}, indent=2, ensure_ascii=False),
        )
        zf.writestr(
            "config_sanitized.json",
            json.dumps(sanitized_cfg, indent=2, ensure_ascii=False),
        )
        zf.writestr("summary.txt", summary_text)
        for log_path in log_files:
            zf.writestr(f"logs/{os.path.basename(log_path)}", _read_redacted_log(log_path))
        if failed_reasons:
            zf.writestr("failed_reasons.json", json.dumps(failed_reasons, indent=2, ensure_ascii=False))
        if failed_urls:
            zf.writestr("failed_urls.txt", "\n".join(failed_urls) + "\n")

    return zip_path, diag
