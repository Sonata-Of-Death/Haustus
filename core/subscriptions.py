"""Headless subscription registry persisted atomically to subscriptions.json (no SQLite)."""
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from core.config import _get_private_state_dir
from core.logging_utils import get_logger
from core.urls import (
    is_facebook_url,
    is_instagram_url,
    is_pinterest_url,
    is_reddit_url,
    is_soundcloud_url,
    is_spotify_url,
    is_threads_url,
    is_tiktok_url,
    is_twitch_url,
    is_x_url,
    is_youtube_url,
)

logger = get_logger(__name__)


def _infer_platform(url: str) -> str:
    checks = (
        ("youtube", is_youtube_url),
        ("instagram", is_instagram_url),
        ("tiktok", is_tiktok_url),
        ("x", is_x_url),
        ("soundcloud", is_soundcloud_url),
        ("reddit", is_reddit_url),
        ("facebook", is_facebook_url),
        ("pinterest", is_pinterest_url),
        ("twitch", is_twitch_url),
        ("threads", is_threads_url),
        ("spotify", is_spotify_url),
    )
    for pid, fn in checks:
        if fn(url):
            return pid
    return "generic"


def _slug_id(name_or_url: str, existing: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name_or_url.lower()).strip("_")[:28] or "sub"
    cand = base
    n = 2
    while cand in existing:
        cand = f"{base}_{n}"
        n += 1
    return cand


@dataclass
class Subscription:
    """Saved channel, playlist, or creator feed for delta Sync All."""

    id: str
    name: str
    url: str
    platform: str
    output_subdir: str | None = None
    mode: str = "default"
    quality: str = "default"
    audio_format: str = "default"
    audio_quality: str = "default"
    filename_template: str | None = None
    preset: str | None = None
    date_after: str | None = None
    cookie_policy: str = "public_first"
    enabled: bool = True
    max_items_per_sync: int = 50
    last_synced_at: str | None = None
    last_new_count: int = 0
    last_failed_count: int = 0
    last_error: str | None = None
    total_synced: int = 0

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Subscription":
        return cls(
            id=str(raw.get("id") or "sub"),
            name=str(raw.get("name") or raw.get("url") or "Subscription"),
            url=str(raw.get("url") or ""),
            platform=str(raw.get("platform") or _infer_platform(str(raw.get("url") or ""))),
            output_subdir=raw.get("output_subdir"),
            mode=str(raw.get("mode") or "default"),
            quality=str(raw.get("quality") or "default"),
            audio_format=str(raw.get("audio_format") or "default"),
            audio_quality=str(raw.get("audio_quality") or "default"),
            filename_template=raw.get("filename_template"),
            preset=raw.get("preset"),
            date_after=raw.get("date_after"),
            cookie_policy=str(raw.get("cookie_policy") or "public_first"),
            enabled=bool(raw.get("enabled", True)),
            max_items_per_sync=max(1, min(500, int(raw.get("max_items_per_sync") or 50))),
            last_synced_at=raw.get("last_synced_at"),
            last_new_count=int(raw.get("last_new_count") or 0),
            last_failed_count=int(raw.get("last_failed_count") or 0),
            last_error=raw.get("last_error"),
            total_synced=int(raw.get("total_synced") or 0),
        )


def get_default_subscriptions_path() -> str:
    return os.path.join(_get_private_state_dir("state"), "subscriptions.json")


class SubscriptionManager:
    """CRUD manager for saved channel/playlist subscriptions with atomic JSON writes."""

    def __init__(self, path: str | None = None):
        self.path = os.path.abspath(path or get_default_subscriptions_path())
        self._items: list[Subscription] = []
        self.load()

    def load(self) -> None:
        if not os.path.isfile(self.path):
            self._items = []
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self._items = [Subscription.from_dict(r) for r in data if isinstance(r, dict) and r.get("url")]
            else:
                self._items = []
        except (OSError, ValueError):
            logger.debug("Failed reading subscriptions.json", exc_info=True)
            self._items = []

    def save(self) -> None:
        dir_name = os.path.dirname(self.path) or "."
        os.makedirs(dir_name, exist_ok=True)
        payload = [asdict(s) for s in self._items]
        fd, tmp_path = tempfile.mkstemp(dir=dir_name, prefix=".subs_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
            os.replace(tmp_path, self.path)
        except OSError:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def list_all(self, only_enabled: bool = False) -> list[Subscription]:
        if only_enabled:
            return [s for s in self._items if s.enabled]
        return list(self._items)

    def find(self, id_or_name: str) -> Subscription | None:
        target = str(id_or_name or "").strip().lower()
        for sub in self._items:
            if sub.id.lower() == target or sub.name.lower() == target or sub.url.lower() == target:
                return sub
        return None

    def add(
        self,
        url: str,
        name: str | None = None,
        platform: str | None = None,
        output_subdir: str | None = None,
        mode: str = "default",
        quality: str = "default",
        audio_format: str = "default",
        audio_quality: str = "default",
        filename_template: str | None = None,
        preset: str | None = None,
        date_after: str | None = None,
        cookie_policy: str = "public_first",
        max_items_per_sync: int = 50,
    ) -> Subscription:
        clean_url = url.strip()
        if not clean_url:
            raise ValueError("Subscription URL cannot be empty.")
        existing = self.find(clean_url)
        if existing:
            return existing
        plat = platform or _infer_platform(clean_url)
        label = (name or "").strip() or clean_url.rstrip("/").split("/")[-1] or plat.title()
        sub_id = _slug_id(label, {s.id for s in self._items})
        sub = Subscription(
            id=sub_id,
            name=label,
            url=clean_url,
            platform=plat,
            output_subdir=output_subdir,
            mode=mode,
            quality=quality,
            audio_format=audio_format,
            audio_quality=audio_quality,
            filename_template=filename_template,
            preset=preset,
            date_after=date_after,
            cookie_policy=cookie_policy,
            enabled=True,
            max_items_per_sync=max(1, min(500, int(max_items_per_sync))),
        )
        self._items.append(sub)
        self.save()
        return sub

    def remove(self, id_or_name: str) -> bool:
        sub = self.find(id_or_name)
        if not sub:
            return False
        self._items = [s for s in self._items if s.id != sub.id]
        self.save()
        return True

    def toggle_enabled(self, id_or_name: str) -> bool | None:
        sub = self.find(id_or_name)
        if not sub:
            return None
        sub.enabled = not sub.enabled
        self.save()
        return sub.enabled

    def update(self, id_or_name: str, **changes: Any) -> Subscription | None:
        sub = self.find(id_or_name)
        if not sub:
            return None
        allowed = {
            "name",
            "output_subdir",
            "mode",
            "quality",
            "audio_format",
            "audio_quality",
            "filename_template",
            "preset",
            "date_after",
            "cookie_policy",
            "enabled",
            "max_items_per_sync",
        }
        for k, v in changes.items():
            if k in allowed:
                if k == "max_items_per_sync":
                    v = max(1, min(500, int(v)))
                setattr(sub, k, v)
        self.save()
        return sub

    def record_sync_result(
        self,
        id_or_name: str,
        new_downloaded: int,
        failed_count: int = 0,
        last_error: str | None = None,
    ) -> None:
        sub = self.find(id_or_name)
        if not sub:
            return
        sub.last_synced_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        sub.last_new_count = max(0, int(new_downloaded))
        sub.last_failed_count = max(0, int(failed_count))
        sub.last_error = last_error
        sub.total_synced += max(0, int(new_downloaded))
        self.save()
