"""URL matching and platform classification."""
import re

_IG_RESERVED_PATHS = frozenset({
    "p",
    "reel",
    "reels",
    "tv",
    "explore",
    "accounts",
    "stories",
    "direct",
    "about",
    "legal",
})


def is_instagram_url(url: str) -> bool:
    """Check if a URL belongs to Instagram."""
    return "instagram.com" in url.lower()


def is_instagram_highlight_url(url: str) -> bool:
    """Check if a URL points to an Instagram Story Highlight."""
    return bool(re.search(r"instagram\.com/stories/highlights/\d+", url, re.IGNORECASE))


def is_instagram_story_url(url: str) -> bool:
    """Check if a URL points to an Instagram user's active stories."""
    return bool(
        re.search(
            r"instagram\.com/stories/(?!highlights(?:/|$|\?))[^/?#]+",
            url,
            re.IGNORECASE,
        )
    )


def is_instagram_story_or_highlight_url(url: str) -> bool:
    """Check if a URL points to either Instagram Stories or Highlights."""
    return is_instagram_story_url(url) or is_instagram_highlight_url(url)


def parse_instagram_story_url(target: str) -> dict[str, str | None]:
    """Parse an Instagram story URL, highlight URL, profile URL, or @username."""
    raw = target.strip()
    m_hl = re.search(r"instagram\.com/stories/highlights/(\d+)", raw, re.IGNORECASE)
    if m_hl:
        return {
            "kind": "highlights",
            "username": None,
            "story_id": None,
            "highlight_id": m_hl.group(1),
        }

    m_st = re.search(
        r"instagram\.com/stories/([^/?#]+)(?:/(\d+))?",
        raw,
        re.IGNORECASE,
    )
    if m_st and m_st.group(1).lower() != "highlights":
        return {
            "kind": "stories",
            "username": m_st.group(1),
            "story_id": m_st.group(2),
            "highlight_id": None,
        }

    m_prof = re.search(r"instagram\.com/([^/?#]+)", raw, re.IGNORECASE)
    if m_prof and m_prof.group(1).lower() not in _IG_RESERVED_PATHS:
        return {
            "kind": "profile",
            "username": m_prof.group(1),
            "story_id": None,
            "highlight_id": None,
        }

    if not raw.lower().startswith("http"):
        cleaned = raw.lstrip("@").strip().strip("/")
        return {
            "kind": "username",
            "username": cleaned or None,
            "story_id": None,
            "highlight_id": None,
        }

    return {
        "kind": "unknown",
        "username": None,
        "story_id": None,
        "highlight_id": None,
    }

def is_tiktok_url(url: str) -> bool:
    """Check if a URL belongs to TikTok."""
    return any(d in url.lower() for d in ("tiktok.com", "douyin.com", "tiktokv.com"))

def is_youtube_url(url: str) -> bool:
    """Check if a URL belongs to YouTube."""
    return any(d in url.lower() for d in ("youtube.com", "youtu.be"))

def is_x_url(url: str) -> bool:
    """Check if a URL belongs to X (Twitter)."""
    return any(d in url.lower() for d in ("x.com", "twitter.com"))

def is_soundcloud_url(url: str) -> bool:
    """Check if a URL belongs to SoundCloud."""
    return any(d in url.lower() for d in ("soundcloud.com", "snd.sc"))

def is_reddit_url(url: str) -> bool:
    """Check if a URL belongs to Reddit."""
    return any(d in url.lower() for d in ("reddit.com", "redd.it", "v.redd.it"))

def is_facebook_url(url: str) -> bool:
    """Check if a URL belongs to Facebook."""
    return any(d in url.lower() for d in ("facebook.com", "fb.watch", "fb.com", "m.facebook.com", "web.facebook.com"))

def is_pinterest_url(url: str) -> bool:
    """Check if a URL belongs to Pinterest."""
    return any(d in url.lower() for d in ("pinterest.com", "pin.it", "pinterest.co", "pinimg.com"))

def is_twitch_url(url: str) -> bool:
    """Check if a URL belongs to Twitch."""
    return any(d in url.lower() for d in ("twitch.tv", "clips.twitch.tv"))

def is_threads_url(url: str) -> bool:
    """Check if a URL belongs to Threads."""
    return any(d in url.lower() for d in ("threads.net", "threads.com"))

def is_spotify_url(url: str) -> bool:
    """Check if a URL belongs to Spotify."""
    u = url.lower().strip()
    return any(d in u for d in ("open.spotify.com", "spotify.com", "spotify.link")) or u.startswith("spotify:")
