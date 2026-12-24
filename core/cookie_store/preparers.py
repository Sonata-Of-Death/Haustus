"""Data-driven cookie preparers and effective file lookup for all 11 platforms."""
import json
import os
import re
import time
import urllib.parse

from core.cookie_store.netscape import sanitize_netscape_cookie_text, write_temp_cookie_file
from core.cookie_store.specs import COOKIE_SPECS, PlatformCookieSpec, normalize_platform_key
from core.instances import config_mgr
from core.ui_bridge import emit


def _read_cookie_input(raw_input: str | None) -> str:
    if raw_input and os.path.isfile(raw_input.strip()):
        try:
            with open(raw_input.strip(), "r", encoding="utf-8", errors="ignore") as f:
                return f.read().strip()
        except OSError:
            return ""
    if raw_input and raw_input.strip():
        return raw_input.strip()
    return ""


def _parse_json_cookies(content: str) -> tuple[dict[str, str], list[str]]:
    """Parse Cookie-Editor JSON list or dict; return (simple_map, youtube_netscape_lines)."""
    cookies: dict[str, str] = {}
    yt_lines: list[str] = []
    if not (content.startswith("[") or content.startswith("{")):
        return cookies, yt_lines
    try:
        data = json.loads(content)
    except Exception:
        return cookies, yt_lines

    now_exp = int(time.time()) + (365 * 24 * 3600)
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict) or "name" not in item or "value" not in item:
                continue
            name = str(item["name"])
            val = str(item["value"])
            cookies[name] = val
            dom = str(item.get("domain") or ".youtube.com")
            if not dom.startswith("."):
                dom = f".{dom}"
            exp = int(item.get("expirationDate") or now_exp)
            val_c = val.replace("\r", "").replace("\n", "").strip()
            yt_lines.append(f"{dom}\tTRUE\t/\tTRUE\t{exp}\t{name}\t{val_c}")
    elif isinstance(data, dict):
        cookies.update({str(k): str(v) for k, v in data.items()})
    return cookies, yt_lines


def _apply_platform_cookie_normalization(plat: str, spec: PlatformCookieSpec, content: str, cookies: dict[str, str]) -> None:
    if not cookies:
        if plat == "facebook" and "=" not in content and ":" in content:
            u_p = content.split(":", 1)
            cookies["c_user"] = u_p[0].strip()
            cookies["xs"] = u_p[1].strip()
        elif plat == "facebook" and "=" not in content and content.strip().isdigit():
            cookies["c_user"] = content.strip()
        elif "=" not in content and len(content) >= spec.min_raw_len:
            cookies[spec.default_cookie_key] = content.strip()
            if plat == "tiktok":
                cookies["sessionid_ss"] = content.strip()
        else:
            for part in content.replace("\n", ";").split(";"):
                part = part.strip()
                if "=" in part:
                    k, v = part.split("=", 1)
                    cookies[k.strip()] = v.strip()

    if plat == "instagram":
        if "sessionid" in cookies:
            sid = cookies["sessionid"]
            match = re.match(r"^(\d+):", urllib.parse.unquote(sid))
            if match and "ds_user_id" not in cookies:
                cookies["ds_user_id"] = match.group(1)
            cookies.setdefault("sessionid_ss", sid)
        elif "sessionid_ss" in cookies:
            cookies["sessionid"] = cookies["sessionid_ss"]
    elif plat == "tiktok":
        if "sessionid" in cookies and "sessionid_ss" not in cookies:
            cookies["sessionid_ss"] = cookies["sessionid"]
        elif "sessionid_ss" in cookies and "sessionid" not in cookies:
            cookies["sessionid"] = cookies["sessionid_ss"]


def _persist_or_temp(spec: PlatformCookieSpec, netscape_text: str, handle: str, save_profile: bool, announce: bool = True) -> str | None:
    if save_profile:
        config_mgr.add_cookie_profile(spec.platform_id, handle, netscape_text, set_as_default=True)
        path = config_mgr.get_effective_cookie_file(spec.platform_id)
        if announce:
            emit(spec.saved_message)
        return path
    return write_temp_cookie_file(netscape_text, spec.temp_suffix)


def prepare_platform_cookies(platform: str, raw_input: str | None = None, save_profile: bool = True) -> str | None:
    """Parse raw cookie string, JSON, header, or Netscape file for the given platform."""
    plat = normalize_platform_key(platform)
    spec = COOKIE_SPECS[plat]
    content = _read_cookie_input(raw_input)
    if not content:
        return config_mgr.get_effective_cookie_file(plat) if save_profile else None

    if content.startswith("# Netscape") or (plat == "instagram" and "\tTRUE\t" in content) or (plat == "youtube" and "\tTRUE\t" in content):
        sanitized = sanitize_netscape_cookie_text(content)
        return _persist_or_temp(spec, sanitized, "@account_1", save_profile, announce=False)

    cookies, yt_lines = _parse_json_cookies(content)
    if plat == "youtube" and yt_lines:
        yt_text = "\n".join(["# Netscape HTTP Cookie File", "", *yt_lines]) + "\n"
        return _persist_or_temp(spec, yt_text, "@account_1", save_profile)

    _apply_platform_cookie_normalization(plat, spec, content, cookies)
    if not cookies:
        if content.startswith("# Netscape"):
            return _persist_or_temp(spec, content, "@account_1", save_profile, announce=False)
        return config_mgr.get_effective_cookie_file(plat) if save_profile else None

    exp_sec = int(time.time()) + (365 * 24 * 3600)
    lines = [
        "# Netscape HTTP Cookie File",
        f"# Generated automatically for {spec.display_name} by Haustus",
        "",
    ]
    for k, v in cookies.items():
        clean_v = str(v).replace("\r", "").replace("\n", "").strip()
        for domain, subdom, secure in spec.domains:
            lines.append(f"{domain}\t{subdom}\t/\t{secure}\t{exp_sec}\t{k}\t{clean_v}")

    handle = "@account_1"
    for h_key in spec.handle_keys:
        val = cookies.get(h_key)
        if val:
            handle = f"@{val}"
            break

    return _persist_or_temp(spec, "\n".join(lines) + "\n", handle, save_profile)


def get_effective_platform_cookie_file(platform: str, cookie_file: str | None = None) -> str | None:
    """Resolve the best available cookie file on disk for the given platform."""
    if cookie_file and os.path.isfile(cookie_file):
        return os.path.abspath(cookie_file)
    plat = normalize_platform_key(platform)
    cfg_file = config_mgr.get_effective_cookie_file(plat)
    if cfg_file and os.path.isfile(cfg_file):
        return os.path.abspath(cfg_file)
    spec = COOKIE_SPECS.get(plat)
    if spec and spec.fallback_platform:
        fb_file = config_mgr.get_effective_cookie_file(spec.fallback_platform)
        if fb_file and os.path.isfile(fb_file):
            return os.path.abspath(fb_file)
    return None


def prepare_cookies(cookie_input: str | None = None, save_profile: bool = True) -> str | None:
    """Prepare Instagram cookie file from input."""
    return prepare_platform_cookies("instagram", cookie_input, save_profile=save_profile)


def get_effective_instagram_cookie_file(cookie_file: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("instagram", cookie_file)


def prepare_tiktok_cookies(cookie_input: str | None = None, save_profile: bool = True) -> str | None:
    return prepare_platform_cookies("tiktok", cookie_input, save_profile=save_profile)


def get_effective_tiktok_cookie_file(cookie_file: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("tiktok", cookie_file)


def prepare_youtube_cookies(raw_input: str | None = None, save_profile: bool = True) -> str | None:
    return prepare_platform_cookies("youtube", raw_input, save_profile=save_profile)


def get_effective_youtube_cookie_file(explicit_path: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("youtube", explicit_path)


def prepare_x_cookies(raw_input: str | None = None, save_profile: bool = True) -> str | None:
    return prepare_platform_cookies("x", raw_input, save_profile=save_profile)


def get_effective_x_cookie_file(cookie_file: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("x", cookie_file)


def prepare_soundcloud_cookies(raw_input: str | None = None, save_profile: bool = True) -> str | None:
    return prepare_platform_cookies("soundcloud", raw_input, save_profile=save_profile)


def get_effective_soundcloud_cookie_file(cookie_file: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("soundcloud", cookie_file)


def prepare_reddit_cookies(raw_input: str | None = None, save_profile: bool = True) -> str | None:
    return prepare_platform_cookies("reddit", raw_input, save_profile=save_profile)


def get_effective_reddit_cookie_file(cookie_file: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("reddit", cookie_file)


def prepare_facebook_cookies(raw_input: str | None = None, save_profile: bool = True) -> str | None:
    return prepare_platform_cookies("facebook", raw_input, save_profile=save_profile)


def get_effective_facebook_cookie_file(cookie_file: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("facebook", cookie_file)


def prepare_pinterest_cookies(raw_input: str | None = None, save_profile: bool = True) -> str | None:
    return prepare_platform_cookies("pinterest", raw_input, save_profile=save_profile)


def get_effective_pinterest_cookie_file(cookie_file: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("pinterest", cookie_file)


def prepare_twitch_cookies(raw_input: str | None = None, save_profile: bool = True) -> str | None:
    return prepare_platform_cookies("twitch", raw_input, save_profile=save_profile)


def get_effective_twitch_cookie_file(cookie_file: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("twitch", cookie_file)


def prepare_threads_cookies(raw_input: str | None = None, save_profile: bool = True) -> str | None:
    return prepare_platform_cookies("threads", raw_input, save_profile=save_profile)


def get_effective_threads_cookie_file(cookie_file: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("threads", cookie_file)


def prepare_spotify_cookies(raw_input: str | None = None, save_profile: bool = True) -> str | None:
    return prepare_platform_cookies("spotify", raw_input, save_profile=save_profile)


def get_effective_spotify_cookie_file(cookie_file: str | None = None) -> str | None:
    return get_effective_platform_cookie_file("spotify", cookie_file)
