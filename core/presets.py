"""Headless download profiles / presets persisted atomically to presets.json (no SQLite)."""
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from typing import Any

from core.config import _get_private_state_dir
from core.logging_utils import get_logger

logger = get_logger(__name__)


def _slug_id(name: str, existing: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:28] or "preset"
    cand = base
    n = 2
    while cand in existing:
        cand = f"{base}-{n}"
        n += 1
    return cand


@dataclass
class DownloadPreset:
    """Reusable bundle of download quality, naming, and post-processing options."""

    id: str
    name: str
    description: str = ""
    mode: str = "video"
    video_quality: str = "best"
    audio_format: str = "mp3"
    audio_quality: str = "192"
    output_dir: str | None = None
    filename_template: str | None = None
    organize_mode: str | None = None
    sponsorblock: str | None = None
    embed_metadata: bool = True
    subtitles: bool = False
    split_chapters: bool = False
    normalize: bool = False
    workers: int = 1
    builtin: bool = False

    @classmethod
    def from_dict(cls, raw: dict[str, Any], *, builtin: bool = False) -> "DownloadPreset":
        workers_raw = int(raw.get("workers") or 1)
        return cls(
            id=str(raw.get("id") or "preset"),
            name=str(raw.get("name") or raw.get("id") or "Preset"),
            description=str(raw.get("description") or ""),
            mode=str(raw.get("mode") or "video").lower(),
            video_quality=str(raw.get("video_quality") or "best"),
            audio_format=str(raw.get("audio_format") or "mp3").lower(),
            audio_quality=str(raw.get("audio_quality") or "192"),
            output_dir=raw.get("output_dir"),
            filename_template=raw.get("filename_template"),
            organize_mode=raw.get("organize_mode"),
            sponsorblock=raw.get("sponsorblock"),
            embed_metadata=bool(raw.get("embed_metadata", True)),
            subtitles=bool(raw.get("subtitles", False)),
            split_chapters=bool(raw.get("split_chapters", False)),
            normalize=bool(raw.get("normalize", False)),
            workers=max(1, min(8, workers_raw)),
            builtin=builtin or bool(raw.get("builtin", False)),
        )


BUILTIN_PRESETS: tuple[DownloadPreset, ...] = (
    DownloadPreset(
        id="4k-archive",
        name="4K Archive",
        description="Best video up to 4K with embedded cover, subtitles, and metadata",
        mode="video",
        video_quality="2160",
        embed_metadata=True,
        subtitles=True,
        organize_mode="by_platform_and_creator",
        filename_template="[Date] - [Creator] - [Title] [[ID]]",
        builtin=True,
    ),
    DownloadPreset(
        id="podcast-mp3",
        name="Podcast MP3",
        description="128 kbps MP3, SponsorBlock non-music removal, chapter splitting, normalized",
        mode="audio",
        audio_format="mp3",
        audio_quality="128",
        sponsorblock="all_non_music",
        embed_metadata=True,
        split_chapters=True,
        normalize=True,
        builtin=True,
    ),
    DownloadPreset(
        id="music-flac",
        name="Music FLAC",
        description="Lossless FLAC audio with cover art, tags, and loudness normalization",
        mode="audio",
        audio_format="flac",
        audio_quality="best",
        embed_metadata=True,
        normalize=True,
        builtin=True,
    ),
    DownloadPreset(
        id="data-saver",
        name="Data Saver",
        description="Compact 480p video without extra subtitle or artwork overhead",
        mode="video",
        video_quality="480",
        embed_metadata=False,
        subtitles=False,
        workers=2,
        builtin=True,
    ),
    DownloadPreset(
        id="shorts-fast",
        name="Shorts Fast",
        description="1080p parallel batch preset tuned for short-form reels and clips",
        mode="video",
        video_quality="1080",
        embed_metadata=True,
        workers=4,
        builtin=True,
    ),
)


def get_default_presets_path() -> str:
    return os.path.join(_get_private_state_dir("state"), "presets.json")


class PresetManager:
    """CRUD manager for built-in and custom download presets with atomic JSON storage."""

    def __init__(self, path: str | None = None):
        self.path = os.path.abspath(path or get_default_presets_path())
        self._custom: list[DownloadPreset] = []
        self.load()

    def load(self) -> None:
        if not os.path.isfile(self.path):
            self._custom = []
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self._custom = [
                    DownloadPreset.from_dict(item, builtin=False)
                    for item in data
                    if isinstance(item, dict) and item.get("name")
                ]
            else:
                self._custom = []
        except (OSError, ValueError):
            logger.debug("Failed reading presets.json", exc_info=True)
            self._custom = []

    def save(self) -> None:
        dir_name = os.path.dirname(self.path) or "."
        os.makedirs(dir_name, exist_ok=True)
        payload = [asdict(p) for p in self._custom if not p.builtin]
        fd, tmp_path = tempfile.mkstemp(dir=dir_name, prefix=".presets_")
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

    def list_all(self, include_builtin: bool = True) -> list[DownloadPreset]:
        if include_builtin:
            return list(BUILTIN_PRESETS) + list(self._custom)
        return list(self._custom)

    def find(self, id_or_name: str) -> DownloadPreset | None:
        target = str(id_or_name or "").strip().lower()
        if not target:
            return None
        for preset in self.list_all(include_builtin=True):
            if preset.id.lower() == target or preset.name.lower() == target:
                return preset
        return None

    def add_or_update(self, preset: DownloadPreset) -> DownloadPreset:
        builtin_ids = {b.id.lower() for b in BUILTIN_PRESETS}
        if preset.builtin or preset.id.lower() in builtin_ids:
            raise ValueError(f"Cannot overwrite built-in preset '{preset.id}'.")

        existing_idx = next(
            (i for i, p in enumerate(self._custom) if p.id.lower() == preset.id.lower()),
            None,
        )
        preset.builtin = False
        preset.workers = max(1, min(8, int(preset.workers)))
        if existing_idx is not None:
            self._custom[existing_idx] = preset
        else:
            existing_ids = {p.id for p in self.list_all(include_builtin=True)}
            if not preset.id or preset.id in existing_ids:
                preset.id = _slug_id(preset.name, existing_ids)
            self._custom.append(preset)
        self.save()
        return preset

    def create(
        self,
        name: str,
        description: str = "",
        mode: str = "video",
        video_quality: str = "best",
        audio_format: str = "mp3",
        audio_quality: str = "192",
        output_dir: str | None = None,
        filename_template: str | None = None,
        organize_mode: str | None = None,
        sponsorblock: str | None = None,
        embed_metadata: bool = True,
        subtitles: bool = False,
        split_chapters: bool = False,
        normalize: bool = False,
        workers: int = 1,
    ) -> DownloadPreset:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Preset name cannot be empty.")
        existing_ids = {p.id for p in self.list_all(include_builtin=True)}
        preset = DownloadPreset(
            id=_slug_id(clean_name, existing_ids),
            name=clean_name,
            description=description.strip(),
            mode=mode.lower(),
            video_quality=video_quality,
            audio_format=audio_format.lower(),
            audio_quality=audio_quality,
            output_dir=output_dir or None,
            filename_template=filename_template or None,
            organize_mode=organize_mode or None,
            sponsorblock=sponsorblock or None,
            embed_metadata=bool(embed_metadata),
            subtitles=bool(subtitles),
            split_chapters=bool(split_chapters),
            normalize=bool(normalize),
            workers=max(1, min(8, int(workers))),
            builtin=False,
        )
        self._custom.append(preset)
        self.save()
        return preset

    def delete(self, id_or_name: str) -> bool:
        target = self.find(id_or_name)
        if not target:
            return False
        if target.builtin:
            raise ValueError(f"Built-in preset '{target.id}' cannot be deleted.")
        self._custom = [p for p in self._custom if p.id != target.id]
        self.save()
        return True

    @staticmethod
    def to_download_kwargs(preset: DownloadPreset) -> dict[str, Any]:
        """Convert a DownloadPreset into keyword arguments compatible with download_urls()."""
        kwargs: dict[str, Any] = {
            "mode": preset.mode,
            "video_quality": preset.video_quality,
            "audio_format": preset.audio_format,
            "audio_quality": preset.audio_quality,
            "embed_metadata": preset.embed_metadata,
            "subtitles": preset.subtitles,
            "split_chapters": preset.split_chapters,
            "normalize": preset.normalize,
            "workers": preset.workers,
        }
        if preset.output_dir:
            kwargs["output_dir"] = preset.output_dir
        if preset.filename_template:
            kwargs["filename_template"] = preset.filename_template
        if preset.organize_mode:
            kwargs["organize_mode"] = preset.organize_mode
        if preset.sponsorblock:
            kwargs["sponsorblock"] = preset.sponsorblock
        return kwargs
