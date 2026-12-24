"""Account handle detection from authenticated cookie sessions."""
import os
import re

import requests

from core.constants import HEADERS
from core.cookie_store.netscape import load_cookie_jar
from core.cookie_store.specs import normalize_platform_key

_X_BEARER = "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"


def detect_account_username(platform: str, cookie_file: str) -> str | None:
    """Extract account handle from cookie session when reachable."""
    if not cookie_file or not os.path.isfile(cookie_file):
        return None
    plat = normalize_platform_key(platform)
    cj = load_cookie_jar(cookie_file)
    if not cj:
        return None

    cookie_dict: dict[str, str] = {c.name: (c.value or "") for c in cj}
    s = requests.Session()
    s.cookies.update(cj)
    ua = {"User-Agent": HEADERS["User-Agent"]}

    try:
        if plat == "instagram":
            return _detect_instagram(s, cookie_dict)
        if plat == "tiktok":
            r = s.get("https://www.tiktok.com/passport/web/account/info/", headers=ua, timeout=8)
            if r.status_code == 200:
                u = r.json().get("data", {}).get("username")
                if u:
                    return f"@{u}"
            return f"@user_{cookie_dict['uid']}" if cookie_dict.get("uid") else None
        if plat == "youtube":
            r = s.get("https://www.youtube.com", headers=ua, timeout=8)
            if r.status_code == 200:
                for pat in (r'"USER_NAME":"([^"]+)"', r'"channelName":"([^"]+)"', r'"canonicalChannelUrl":"[^"]*@([^"]+)"'):
                    m = re.search(pat, r.text)
                    if m and m.group(1):
                        return f"@{m.group(1)}"
        elif plat == "x":
            h: dict[str, str] = {**ua, "authorization": f"Bearer {_X_BEARER}"}
            if cookie_dict.get("ct0"):
                h["x-csrf-token"] = cookie_dict["ct0"]
            r = s.get("https://api.x.com/1.1/account/settings.json", headers=h, timeout=8)
            if r.status_code == 200 and r.json().get("screen_name"):
                return f"@{r.json()['screen_name']}"
        elif plat == "soundcloud":
            r = s.get("https://soundcloud.com/you", allow_redirects=True, timeout=8)
            if r.url and "soundcloud.com/you" not in r.url:
                last = r.url.rstrip("/").split("/")[-1]
                if last and last != "you":
                    return f"@{last}"
        elif plat == "reddit":
            r = s.get("https://www.reddit.com/api/v1/me.json", headers=ua, timeout=8)
            if r.status_code == 200 and r.json().get("name"):
                return f"u/{r.json()['name']}"
        elif plat == "spotify":
            r = s.get("https://open.spotify.com", headers=ua, timeout=8)
            if r.status_code == 200:
                m = re.search(r'"name":"([^"]+)"', r.text)
                if m and m.group(1):
                    return f"@{m.group(1)}"
        elif plat == "twitch":
            login = cookie_dict.get("login") or cookie_dict.get("name")
            if login:
                return f"@{login}"
            r = s.get("https://www.twitch.tv", headers=ua, timeout=8)
            if r.status_code == 200:
                m = re.search(r'"login":"([^"]+)"', r.text)
                if m and m.group(1):
                    return f"@{m.group(1)}"
        elif plat == "facebook":
            return f"@user_{cookie_dict['c_user']}" if cookie_dict.get("c_user") else None
        elif plat == "threads":
            return f"@threads_{cookie_dict['ds_user_id']}" if cookie_dict.get("ds_user_id") else None
        elif plat == "pinterest":
            r = s.get("https://www.pinterest.com", headers=ua, timeout=8)
            if r.url and "pinterest.com" in r.url:
                last = r.url.rstrip("/").split("/")[-1]
                if last not in ("www.pinterest.com", "pinterest.com", ""):
                    return f"@{last}"
    except Exception:
        pass
    return None


def _detect_instagram(session: requests.Session, cookie_dict: dict[str, str]) -> str | None:
    user_id = cookie_dict.get("ds_user_id")
    try:
        h = {
            "User-Agent": HEADERS["User-Agent"],
            "X-IG-App-ID": "936619743392459",
            "X-Requested-With": "XMLHttpRequest",
        }
        r = session.get("https://www.instagram.com/api/v1/accounts/edit/web_form_data/", headers=h, timeout=8)
        if r.status_code == 200:
            u = r.json().get("form_data", {}).get("username")
            if u:
                return f"@{u}"
    except Exception:
        pass
    if user_id:
        try:
            r = session.get(
                f"https://i.instagram.com/api/v1/users/{user_id}/info/",
                headers={"User-Agent": "Instagram 219.0.0.12.117 Android"},
                timeout=8,
            )
            if r.status_code == 200:
                u = r.json().get("user", {}).get("username")
                if u:
                    return f"@{u}"
        except Exception:
            pass
        return f"@user_{user_id}"
    return None
