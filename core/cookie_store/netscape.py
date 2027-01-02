"""Netscape cookie file sanitization and MozillaCookieJar loading helpers."""
import http.cookiejar
import io
import os
import tempfile
from typing import Any

from core.config import ConfigManager
from core.constants import PLATFORMS_REGISTRY
from core.instances import config_mgr
from core.ui_bridge import emit

_KNOWN_PLATFORMS = frozenset({
    "instagram", "tiktok", "youtube", "x", "twitter", "soundcloud",
    "reddit", "facebook", "pinterest", "twitch", "threads", "spotify",
})


def clean_dummy_cookie_profiles(cfg: ConfigManager) -> None:
    """Clean any orphaned dummy profiles (e.g. named containing default or user)."""
    for plat in PLATFORMS_REGISTRY:
        p_id = plat["id"]
        profs = list(cfg.get_cookie_profiles(p_id))
        for prof in profs:
            p_name = prof.get("name", "").lower()
            if "user" in p_name or "default" in p_name:
                cfg.delete_cookie_profile(p_id, prof["name"])


def sanitize_netscape_cookie_text(content: str) -> str:
    """Ensure Netscape cookie lines adhere strictly to MozillaCookieJar specification."""
    if not content:
        return ""
    lines = content.splitlines()
    cleaned = ["# Netscape HTTP Cookie File", "# https://curl.haxx.se/rfc/cookie_spec.html", ""]
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        stripped = stripped.removeprefix("#HttpOnly_")
        if stripped.startswith("#"):
            continue
        parts = stripped.split("\t")
        if len(parts) < 7:
            parts = stripped.split()
        if len(parts) >= 7:
            domain, _flag, path, secure, exp, name = parts[0], parts[1], parts[2], parts[3], parts[4], parts[5]
            value = " ".join(parts[6:]) if "\t" not in stripped else "\t".join(parts[6:])
            flag = "TRUE" if domain.startswith(".") else "FALSE"
            secure = "TRUE" if secure.upper() == "TRUE" else "FALSE"
            try:
                exp_int = int(float(exp))
                if exp_int <= 0:
                    exp_int = 2147483647
                exp = str(exp_int)
            except ValueError:
                exp = "2147483647"
            cleaned.append(f"{domain}\t{flag}\t{path}\t{secure}\t{exp}\t{name}\t{value}")
    return "\n".join(cleaned) + "\n"


def sanitize_netscape_cookie_file(file_path: str) -> bool:
    """Format cookie file on disk for MozillaCookieJar compatibility."""
    if not file_path or not os.path.isfile(file_path):
        return False
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            raw = f.read()
        sanitized = sanitize_netscape_cookie_text(raw)
        has_entries = any(
            line.strip() and not line.strip().startswith("#")
            for line in sanitized.splitlines()
        )
        if not has_entries:
            return False
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(sanitized)
        return True
    except Exception:
        return False


def write_temp_cookie_file(content: str, suffix: str) -> str:
    """Write Netscape cookie content to a temporary file and return its path."""
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=suffix, encoding="utf-8") as tf:
        tf.write(content)
        return tf.name


def get_cookie_value(
    cookies: Any,
    name: str,
    domain_suffix: str | None = None,
) -> str | None:
    """Safely read a cookie value without raising CookieConflictError on duplicates.

    Works with RequestsCookieJar, MozillaCookieJar, or plain dict stubs.
    When multiple cookies share the same name across domains/paths, prefers
    non-empty values matching domain_suffix and shorter paths (e.g. '/').
    """
    if cookies is None:
        return None
    if isinstance(cookies, dict):
        val = cookies.get(name)
        return str(val) if val else None

    suffix = domain_suffix.lstrip(".").lower() if domain_suffix else None
    matches: list[tuple[int, int, str]] = []
    try:
        for c in cookies:
            if getattr(c, "name", None) != name:
                continue
            val = getattr(c, "value", None)
            if not val:
                continue
            dom = str(getattr(c, "domain", "") or "").lstrip(".").lower()
            path = str(getattr(c, "path", "") or "/")
            domain_rank = 0
            if suffix:
                if dom == suffix or dom.endswith("." + suffix):
                    domain_rank = 0
                else:
                    domain_rank = 1
            matches.append((domain_rank, len(path), str(val)))
    except TypeError:
        return None

    if not matches:
        return None
    matches.sort(key=lambda item: (item[0], item[1]))
    return matches[0][2]


def load_cookie_jar(cookie_file: str) -> http.cookiejar.MozillaCookieJar | None:
    """Load Netscape cookie file, platform key, or raw cookie text into a cookie jar."""
    if not cookie_file:
        return None
    plat = cookie_file.lower().strip()
    if plat in _KNOWN_PLATFORMS:
        cj = config_mgr.get_effective_cookie_jar(plat)
        if cj:
            return cj
    if os.path.isfile(cookie_file):
        sanitize_netscape_cookie_file(cookie_file)
        cj = http.cookiejar.MozillaCookieJar(cookie_file)
        try:
            cj.load(ignore_discard=True, ignore_expires=True)
            return cj
        except Exception as e:
            emit(f"[bold red][-] Could not load cookie jar:[/bold red] {e}")
            return None
    if "# Netscape" in cookie_file or "\tTRUE\t" in cookie_file or "\tFALSE\t" in cookie_file:
        cj = http.cookiejar.MozillaCookieJar()
        try:
            sanitized = sanitize_netscape_cookie_text(cookie_file)
            cj._really_load(io.StringIO(sanitized), "<string>", ignore_discard=True, ignore_expires=True)  # type: ignore[attr-defined]
            return cj
        except Exception:
            pass
    from core.cookie_store.preparers import prepare_cookies

    valid_file = prepare_cookies(cookie_file, save_profile=False)
    if valid_file and os.path.isfile(valid_file):
        cj = http.cookiejar.MozillaCookieJar(valid_file)
        try:
            cj.load(ignore_discard=True, ignore_expires=True)
            return cj
        except Exception as e:
            emit(f"[bold red][-] Could not load cookie jar:[/bold red] {e}")
            return None
    return None
