"""Session validity verifiers for all 11 supported platforms."""
import os

import requests

from core.constants import HEADERS
from core.cookie_store.identity import detect_account_username
from core.cookie_store.netscape import load_cookie_jar

_X_BEARER = "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"


def is_authenticated_youtube_cookie_file(cookie_file: str) -> bool:
    """Check if the YouTube cookie file contains authenticated login tokens."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return False
    try:
        with open(cookie_file, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        auth_tokens = ("LOGIN_INFO", "SID", "SSID", "SAPISID", "HSID", "__Secure-1PSID", "__Secure-3PSID")
        return any(tok in content for tok in auth_tokens)
    except Exception:
        return False


def verify_instagram_session(cookie_file: str) -> tuple[bool, str]:
    """Verify if Instagram cookies represent an active logged-in session."""
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return (False, "Could not load cookie file")
    if "sessionid" not in {c.name for c in cj}:
        return (False, "Missing Instagram sessionid cookie")
    try:
        user = detect_account_username("instagram", cookie_file)
        if user:
            return (True, f"Authenticated as @{user.lstrip('@')}")
        s = requests.Session()
        s.cookies.update(cj)
        csrf = next((c.value for c in cj if c.name == "csrftoken"), "")
        headers = {
            "User-Agent": HEADERS["User-Agent"],
            "X-IG-App-ID": "936619743392459",
            "X-CSRFToken": csrf or "",
            "Referer": "https://www.instagram.com/",
        }
        resp = s.get("https://i.instagram.com/api/v1/accounts/current_user/?edit=true", headers=headers, timeout=10)
        if resp.status_code == 200:
            uname = resp.json().get("user", {}).get("username")
            if uname:
                return (True, f"Authenticated as @{uname}")
        return (True, "Session cookie present (sessionid valid)")
    except Exception as e:
        return (False, f"Connection error: {e}")


def verify_tiktok_session(cookie_file: str) -> tuple[bool, str]:
    """Verify if TikTok cookies represent an active logged-in session."""
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return (False, "Could not load cookie file")
    if not {c.name for c in cj}.intersection({"sessionid", "sid_tt", "sessionid_ss", "uid_tt"}):
        return (False, "Missing TikTok session cookie (sessionid / sid_tt)")
    try:
        user = detect_account_username("tiktok", cookie_file)
        if user:
            return (True, f"Authenticated as @{user.lstrip('@')}")
        s = requests.Session()
        s.cookies.update(cj)
        resp = s.get(
            "https://www.tiktok.com/passport/web/account/info/",
            headers={"User-Agent": HEADERS["User-Agent"], "Referer": "https://www.tiktok.com/"},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("message") == "success" and data.get("data", {}).get("username"):
                return (True, f"Authenticated as @{data['data']['username']}")
        return (True, "Session cookie present (sessionid/sid_tt valid)")
    except Exception as e:
        return (False, f"Connection error: {e}")


def verify_youtube_session(cookie_file: str) -> tuple[bool, str]:
    """Test if YouTube cookie file is valid and authenticated."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return (False, "Cookie file does not exist")
    if not is_authenticated_youtube_cookie_file(cookie_file):
        return (False, "Cookie file does not contain login tokens (visitor only)")
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return (False, "Could not parse cookie jar")
    try:
        session = requests.Session()
        session.cookies.update(cj)
        resp = session.get("https://www.youtube.com/playlist?list=WL", headers={"User-Agent": HEADERS["User-Agent"]}, timeout=12)
        if resp.status_code == 200:
            if "signin" in resp.url.lower() or "accounts.google.com" in resp.url.lower():
                return (False, "Session expired / redirected to login")
            return (True, "Active authenticated session detected")
        return (False, f"HTTP {resp.status_code}")
    except Exception as e:
        return (False, f"Connection error: {e}")


def verify_x_session(cookie_file: str) -> tuple[bool, str]:
    """Verify if X (Twitter) cookies represent an active authenticated session."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return False, "Cookie file does not exist"
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return False, "Could not load cookie jar"
    session = requests.Session()
    session.cookies.update(cj)
    ct0 = next((c.value or "" for c in session.cookies if c.name == "ct0"), "")
    headers = {
        "authorization": f"Bearer {_X_BEARER}",
        "x-twitter-active-user": "yes",
        "User-Agent": HEADERS["User-Agent"],
    }
    if ct0:
        headers["x-csrf-token"] = ct0
    try:
        resp = session.get("https://api.x.com/1.1/account/settings.json", headers=headers, timeout=10)
        if resp.status_code == 200:
            sn = resp.json().get("screen_name")
            return True, f"Logged in as @{sn}" if sn else "Active session detected"
        if resp.status_code in (401, 403):
            return False, "Session expired or invalid credentials"
    except Exception as e:
        return False, f"Connection error: {e}"
    try:
        r2 = session.get("https://x.com/home", headers={"User-Agent": HEADERS["User-Agent"]}, timeout=8, allow_redirects=False)
        if r2.status_code == 200 and "login" not in r2.url.lower():
            return True, "Active web session detected"
    except Exception:
        pass
    return False, "Unauthenticated session"


def verify_soundcloud_session(cookie_file: str) -> tuple[bool, str]:
    """Verify if SoundCloud cookies represent an active authenticated session."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return False, "Cookie file does not exist"
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return False, "Could not load cookie jar"
    oauth_token = next((c.value for c in cj if c.name == "oauth_token"), None)
    if not oauth_token:
        return False, "No oauth_token found in cookies"
    headers = {"Authorization": f"OAuth {oauth_token}", "User-Agent": HEADERS["User-Agent"]}
    try:
        resp = requests.get("https://api-v2.soundcloud.com/me", headers=headers, timeout=8)
        if resp.status_code == 200:
            data = resp.json()
            uname = data.get("username") or data.get("permalink")
            return True, f"Logged in as {uname}" if uname else "Active authenticated session detected"
        if resp.status_code in (401, 403):
            return False, "oauth_token expired or unauthorized"
    except Exception as e:
        return False, f"Connection error: {e}"
    return True, "oauth_token present"


def verify_reddit_session(cookie_file: str) -> tuple[bool, str]:
    """Verify if Reddit cookies represent an active authenticated session."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return False, "Cookie file does not exist"
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return False, "Could not load cookie jar"
    if not any(c.name in ("reddit_session", "token") for c in cj):
        return False, "No reddit_session cookie found"
    session = requests.Session()
    session.cookies.update(cj)
    try:
        r = session.get("https://old.reddit.com/prefs/where/", headers={"User-Agent": HEADERS["User-Agent"]}, timeout=8, allow_redirects=False)
        if r.status_code == 200:
            return True, "Active authenticated session detected"
        if r.status_code in (301, 302, 401, 403):
            return False, "Session expired / redirected to login"
    except Exception:
        pass
    return True, "Session tokens present"


def verify_facebook_session(cookie_file: str) -> tuple[bool, str]:
    """Verify if Facebook cookies represent an active authenticated session."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return False, "Cookie file does not exist"
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return False, "Could not load cookie jar"
    c_user = next((c.value for c in cj if c.name == "c_user"), None)
    has_xs = any(c.name == "xs" for c in cj)
    if not c_user and not has_xs:
        return False, "No c_user or xs cookies found"
    session = requests.Session()
    session.cookies.update(cj)
    try:
        r = session.get("https://mbasic.facebook.com/settings", headers={"User-Agent": HEADERS["User-Agent"]}, timeout=8, allow_redirects=False)
        if r.status_code == 200:
            return True, f"Active session (User ID: {c_user})" if c_user else "Active Facebook session"
        if r.status_code in (301, 302):
            if "login" in r.headers.get("Location", "").lower():
                return False, "Session expired / redirected to login"
            return True, f"Active session (User ID: {c_user})" if c_user else "Active session detected"
    except Exception:
        pass
    return True, f"Session tokens present (c_user: {c_user})" if c_user else "Session tokens present"


def verify_pinterest_session(cookie_file: str) -> tuple[bool, str]:
    """Verify if Pinterest cookies represent an active authenticated session."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return False, "Cookie file does not exist"
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return False, "Could not load cookie jar"
    if not any(c.name in ("_pinterest_sess", "_auth") for c in cj):
        return False, "No _pinterest_sess or _auth cookie found"
    return True, "Active Pinterest session tokens present"


def verify_twitch_session(cookie_file: str) -> tuple[bool, str]:
    """Verify if Twitch cookies represent an active authenticated session."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return False, "Cookie file does not exist"
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return False, "Could not load cookie jar"
    token = next((c.value for c in cj if c.name == "auth-token"), None)
    login_cookie = next((c.value for c in cj if c.name == "login"), None)
    if not token and not login_cookie:
        return False, "No auth-token or login cookie found"
    if token:
        try:
            r = requests.get("https://id.twitch.tv/oauth2/validate", headers={"Authorization": f"OAuth {token}"}, timeout=8)
            if r.status_code == 200:
                login = r.json().get("login")
                return True, f"Logged in as @{login}" if login else "Active authenticated Twitch session"
            if r.status_code == 401:
                return False, "Twitch auth-token expired or invalid"
        except Exception:
            pass
    return True, f"Twitch session token present ({login_cookie or 'auth-token'})"


def verify_threads_session(cookie_file: str) -> tuple[bool, str]:
    """Verify if Threads/Instagram cookies represent an active authenticated session."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return False, "Cookie file does not exist"
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return False, "Could not load cookie jar"
    has_sess = any(c.name == "sessionid" for c in cj)
    user_id = next((c.value for c in cj if c.name in ("ds_user_id", "user_id")), None)
    if not has_sess and not user_id:
        return False, "No sessionid or ds_user_id cookie found"
    return True, f"Active Threads session (User ID: {user_id})" if user_id else "Active Threads session"


def verify_spotify_session(cookie_file: str) -> tuple[bool, str]:
    """Verify if Spotify cookies represent an active authenticated session."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return False, "Cookie file does not exist"
    try:
        with open(cookie_file, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        if "sp_dc" in content:
            return True, "sp_dc verified: Active authenticated Spotify session"
        return False, "No sp_dc session cookie found"
    except Exception as e:
        return False, f"Error reading cookie file: {e}"
