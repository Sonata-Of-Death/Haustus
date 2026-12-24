"""Custom filename template engine for yt-dlp outtmpl and direct HTTP downloads."""
import os
import re

from core.archive import resolve_organized_dir, sanitize_filename

DEFAULT_FILENAME_TEMPLATE = "[Title] [[ID]]"

FILENAME_TEMPLATE_PRESETS: dict[str, tuple[str, str]] = {
    "default": ("[Title] [[ID]]", "Standard title with unique ID"),
    "creator_title": ("[Creator] - [Title] [[ID]]", "Creator prefix with ID"),
    "date_creator_title": ("[Date] - [Creator] - [Title]", "Chronological archive (no ID)"),
    "platform_archive": ("[Platform]_[Date]_[Creator]_[Title] [[ID]]", "Full platform archive name"),
}

_TOKEN_MAP: dict[str, str] = {
    "title": "%(title|untitled).120B",
    "creator": "%(uploader,channel,creator|Unknown).60B",
    "date": "%(upload_date>%Y-%m-%d|)s",
    "platform": "%(extractor_key|Media).24B",
    "id": "%(id|item).40B",
    "index": "%(playlist_index|001)s",
    "quality": "%(height|best)sp",
}

_TOKEN_RE = re.compile(r"\[([A-Za-z]+)\]")
_KNOWN_TOKENS = frozenset(_TOKEN_MAP.keys())


def validate_template(template: str) -> tuple[bool, list[str]]:
    """Validate a custom filename template and return (is_valid, warnings_or_errors)."""
    clean = str(template or "").strip()
    if not clean:
        return False, ["Template cannot be empty."]
    if any(ch in clean for ch in ("/", "\\")):
        return False, ["Template must not contain path separators ('/' or '\\')."]
    if any(ch in clean for ch in ('<', '>', ':', '"', '|', '?', '*')):
        return False, ["Template contains forbidden filename characters (< > : \" | ? *)."]

    tokens = [m.group(1).lower() for m in _TOKEN_RE.finditer(clean)]
    unknown = sorted({t for t in tokens if t not in _KNOWN_TOKENS})
    if unknown:
        known_list = ", ".join(f"[{k.title()}]" for k in sorted(_KNOWN_TOKENS))
        return False, [f"Unknown token(s): {', '.join(unknown)}. Valid tokens: {known_list}"]

    warnings: list[str] = []
    if "id" not in tokens:
        warnings.append("Template omits [ID]; disk verification will rely on .download_history_map.json.")
    return True, warnings


def _collapse_separators(text: str) -> str:
    """Clean orphan separators left behind when an optional metadata token is empty."""
    s = re.sub(r"\s{2,}", " ", text)
    s = re.sub(r"\[\s*\]", "", s)
    s = re.sub(r"\(\s*\)", "", s)
    s = re.sub(r"(?:\s*-\s*){2,}", " - ", s)
    s = re.sub(r"_{2,}", "_", s)
    s = s.strip(" -_.")
    return s or "unnamed"


def render_direct_filename(template: str, metadata: dict, ext: str = "mp4", max_len: int = 160) -> str:
    """Render a safe filename (with extension) for direct HTTP downloads."""
    raw_tpl = str(template or DEFAULT_FILENAME_TEMPLATE).strip() or DEFAULT_FILENAME_TEMPLATE
    raw_date = str(metadata.get("upload_date") or metadata.get("date") or "").strip()
    if len(raw_date) == 8 and raw_date.isdigit():
        fmt_date = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}"
    else:
        fmt_date = raw_date[:10] if raw_date else ""

    raw_idx = metadata.get("index")
    fmt_idx = f"{int(raw_idx):03d}" if isinstance(raw_idx, int) or (isinstance(raw_idx, str) and raw_idx.isdigit()) else ""

    values = {
        "title": sanitize_filename(str(metadata.get("title") or ""), max_len=100) if metadata.get("title") else "",
        "creator": sanitize_filename(str(metadata.get("creator") or metadata.get("uploader") or ""), max_len=50) if (metadata.get("creator") or metadata.get("uploader")) else "",
        "date": fmt_date,
        "platform": sanitize_filename(str(metadata.get("platform") or ""), max_len=24) if metadata.get("platform") else "",
        "id": sanitize_filename(str(metadata.get("id") or ""), max_len=40) if metadata.get("id") else "",
        "index": fmt_idx,
        "quality": sanitize_filename(str(metadata.get("quality") or ""), max_len=16) if metadata.get("quality") else "",
    }

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1).lower()
        return values.get(key, match.group(0))

    rendered = _TOKEN_RE.sub(_replace, raw_tpl)
    cleaned = sanitize_filename(_collapse_separators(rendered), max_len=max_len)
    clean_ext = str(ext or "mp4").lstrip(".").strip()
    return f"{cleaned}.{clean_ext}" if clean_ext else cleaned


def preview_template(template: str) -> str:
    """Return a realistic sample filename preview for the Settings UI."""
    sample = {
        "title": "Evening Studio Session",
        "creator": "AcmeChannel",
        "date": "2026-12-24",
        "platform": "YouTube",
        "id": "dQw4w9WgXcQ",
        "index": 1,
        "quality": "1080p",
    }
    return render_direct_filename(template, sample, ext="mp4")


def compile_ydl_outtmpl(
    template: str | None,
    abs_output_dir: str,
    platform: str | None,
    organize_mode: str,
    quality_hint: str | None = None,
    playlist_index: int | None = None,
) -> str:
    """Compile a user template + organize_mode into a safe yt-dlp outtmpl path."""
    raw_tpl = str(template or DEFAULT_FILENAME_TEMPLATE).strip() or DEFAULT_FILENAME_TEMPLATE
    ok, _msgs = validate_template(raw_tpl)
    if not ok:
        raw_tpl = DEFAULT_FILENAME_TEMPLATE

    plat_key = "Media" if (not platform or platform == "generic") else platform
    plat_display = plat_key.capitalize() if plat_key != "Media" else "Media"

    def _sub(match: re.Match[str]) -> str:
        key = match.group(1).lower()
        if key == "platform":
            return sanitize_filename(plat_display, max_len=24)
        if key == "quality" and quality_hint:
            clean_q = str(quality_hint).strip()
            return f"{clean_q}p" if clean_q.isdigit() else sanitize_filename(clean_q, max_len=16)
        if key == "index" and playlist_index is not None:
            return f"{playlist_index:03d}"
        return _TOKEN_MAP.get(key, match.group(0))

    stem = _TOKEN_RE.sub(_sub, raw_tpl)
    filename_pattern = f"{stem}.%(ext)s"

    if organize_mode == "by_platform":
        plat_dir = resolve_organized_dir(abs_output_dir, plat_key, mode="by_platform")
        return os.path.join(plat_dir, filename_pattern)
    if organize_mode == "by_platform_and_creator":
        plat_dir = resolve_organized_dir(abs_output_dir, plat_key, mode="by_platform")
        return os.path.join(plat_dir, "%(uploader,channel,creator|Unknown).60B", filename_pattern)
    return os.path.join(abs_output_dir, filename_pattern)


def resolve_handler_outtmpl(
    target_dir: str,
    platform: str,
    ydl_params: dict | None,
    default_outtmpl: str,
    playlist_index: int | None = None,
    quality_hint: str | None = None,
) -> str:
    """Return a compiled custom template outtmpl when non-default, else default_outtmpl."""
    tpl = ""
    if isinstance(ydl_params, dict):
        raw = ydl_params.get("_filename_template")
        if isinstance(raw, str):
            tpl = raw.strip()
    if not tpl or tpl == DEFAULT_FILENAME_TEMPLATE:
        return default_outtmpl
    ok, _ = validate_template(tpl)
    if not ok:
        return default_outtmpl
    return compile_ydl_outtmpl(
        template=tpl,
        abs_output_dir=target_dir,
        platform=platform,
        organize_mode="flat",
        quality_hint=quality_hint,
        playlist_index=playlist_index,
    )
