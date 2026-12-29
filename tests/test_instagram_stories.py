"""Offline unit tests for native Instagram Stories & Highlights extractor."""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

import requests

from core.archive import HISTORY_FILE, get_archive_set
from core.urls import (
    is_instagram_highlight_url,
    is_instagram_story_or_highlight_url,
    is_instagram_story_url,
    parse_instagram_story_url,
)
from features.download_pipeline.dispatch import dispatch_platform_url
from platforms import instagram_stories as igs


class _FakeResponse:
    """Minimal HTTP response stub for offline API tests."""

    def __init__(self, status_code: int, payload: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self) -> dict:
        return self._payload


class _FakeSession:
    """Minimal requests.Session stub returning scripted responses."""

    def __init__(self, responses: list[_FakeResponse]):
        self._responses = list(responses)
        self.cookies: dict[str, str] = {}
        self.proxies: dict[str, str] = {}

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def get(self, url: str, **kwargs: object) -> _FakeResponse:
        if self._responses:
            return self._responses.pop(0)
        return _FakeResponse(404)


class TestInstagramStoryUrls(unittest.TestCase):
    """Test URL matchers and parser helpers in core.urls."""

    def test_url_matchers(self) -> None:
        st_url = "https://www.instagram.com/stories/natgeo/3570766765028588805/"
        hl_url = "https://www.instagram.com/stories/highlights/18090946048123978/"
        post_url = "https://www.instagram.com/p/C3abc123DEF/"

        self.assertTrue(is_instagram_story_url(st_url))
        self.assertFalse(is_instagram_highlight_url(st_url))
        self.assertTrue(is_instagram_story_or_highlight_url(st_url))

        self.assertFalse(is_instagram_story_url(hl_url))
        self.assertTrue(is_instagram_highlight_url(hl_url))
        self.assertTrue(is_instagram_story_or_highlight_url(hl_url))

        self.assertFalse(is_instagram_story_url(post_url))
        self.assertFalse(is_instagram_highlight_url(post_url))
        self.assertFalse(is_instagram_story_or_highlight_url(post_url))

    def test_parse_instagram_story_url_variants(self) -> None:
        self.assertEqual(
            parse_instagram_story_url("https://www.instagram.com/stories/highlights/18090946048123978/"),
            {"kind": "highlights", "username": None, "story_id": None, "highlight_id": "18090946048123978"},
        )
        self.assertEqual(
            parse_instagram_story_url("https://www.instagram.com/stories/natgeo/999888777/"),
            {"kind": "stories", "username": "natgeo", "story_id": "999888777", "highlight_id": None},
        )
        self.assertEqual(
            parse_instagram_story_url("https://www.instagram.com/stories/natgeo/"),
            {"kind": "stories", "username": "natgeo", "story_id": None, "highlight_id": None},
        )
        self.assertEqual(
            parse_instagram_story_url("https://www.instagram.com/natgeo/"),
            {"kind": "profile", "username": "natgeo", "story_id": None, "highlight_id": None},
        )
        self.assertEqual(
            parse_instagram_story_url("@natgeo"),
            {"kind": "username", "username": "natgeo", "story_id": None, "highlight_id": None},
        )
        self.assertEqual(
            parse_instagram_story_url("https://www.instagram.com/reel/C123/"),
            {"kind": "unknown", "username": None, "story_id": None, "highlight_id": None},
        )


class TestInstagramStoryParsers(unittest.TestCase):
    """Test pure parsing and index selection helpers."""

    def test_parse_index_selection(self) -> None:
        self.assertEqual(igs.parse_index_selection("all", 5), [0, 1, 2, 3, 4])
        self.assertEqual(igs.parse_index_selection("a", 3), [0, 1, 2])
        self.assertEqual(igs.parse_index_selection("1,3,5-7,3,99", 8), [0, 2, 4, 5, 6])
        self.assertEqual(igs.parse_index_selection("4-2", 5), [1, 2, 3])
        self.assertEqual(igs.parse_index_selection("", 5), [])
        self.assertEqual(igs.parse_index_selection("invalid", 5), [])
        self.assertEqual(igs.parse_index_selection("all", 0), [])

    def test_parse_highlights_tray_rest_and_graphql(self) -> None:
        rest_payload = {
            "tray": [
                {
                    "id": "highlight:111222",
                    "title": "Travel",
                    "media_count": 7,
                    "created_at": 1700000000,
                    "cover_media": {"cropped_image_version": {"url": "https://cdn/cover1.jpg"}},
                }
            ]
        }
        rest_hls = igs.parse_highlights_tray(rest_payload)
        self.assertEqual(len(rest_hls), 1)
        self.assertEqual(rest_hls[0].highlight_id, "111222")
        self.assertEqual(rest_hls[0].reel_id, "highlight:111222")
        self.assertEqual(rest_hls[0].title, "Travel")
        self.assertEqual(rest_hls[0].media_count, 7)
        self.assertEqual(rest_hls[0].cover_url, "https://cdn/cover1.jpg")

        gql_payload = {
            "data": {
                "user": {
                    "edge_highlight_reels": {
                        "edges": [
                            {
                                "node": {
                                    "id": "333444",
                                    "title": "Studio",
                                    "cover_media": {"thumbnail_src": "https://cdn/cover2.jpg"},
                                }
                            }
                        ]
                    }
                }
            }
        }
        gql_hls = igs.parse_highlights_tray(gql_payload)
        self.assertEqual(len(gql_hls), 1)
        self.assertEqual(gql_hls[0].highlight_id, "333444")
        self.assertEqual(gql_hls[0].title, "Studio")
        self.assertEqual(gql_hls[0].cover_url, "https://cdn/cover2.jpg")

    def test_parse_reel_items_mixed_photo_and_video(self) -> None:
        reels_dict_payload = {
            "reels": {
                "42": {
                    "title": "Daily Log",
                    "user": {"username": "creator_x"},
                    "items": [
                        {
                            "pk": "10001_42",
                            "media_type": 1,
                            "taken_at": 1700001000,
                            "image_versions2": {
                                "candidates": [
                                    {"url": "https://cdn/small.jpg", "width": 480, "height": 854},
                                    {"url": "https://cdn/full.jpg", "width": 1080, "height": 1920},
                                ]
                            },
                        },
                        {
                            "pk": "10002_42",
                            "media_type": 2,
                            "taken_at": 1700002000,
                            "video_duration": 14.5,
                            "image_versions2": {
                                "candidates": [
                                    {"url": "https://cdn/thumb.jpg", "width": 720, "height": 1280},
                                ]
                            },
                            "video_versions": [
                                {"url": "https://cdn/low.mp4", "width": 480, "height": 854},
                                {"url": "https://cdn/hd.mp4", "width": 1080, "height": 1920},
                            ],
                        },
                    ],
                }
            }
        }
        items, title, username = igs.parse_reel_items(reels_dict_payload, "42")
        self.assertEqual(title, "Daily Log")
        self.assertEqual(username, "creator_x")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].media_type, "photo")
        self.assertEqual(items[0].story_id, "10001")
        self.assertEqual(items[0].media_url, "https://cdn/full.jpg")
        self.assertEqual(items[1].media_type, "video")
        self.assertEqual(items[1].story_id, "10002")
        self.assertEqual(items[1].media_url, "https://cdn/hd.mp4")
        self.assertEqual(items[1].thumbnail_url, "https://cdn/thumb.jpg")
        self.assertEqual(items[1].duration, 14.5)

        list_payload = {
            "reels_media": [
                {
                    "id": "highlight:55",
                    "title": "Trips",
                    "user": {"username": "nomad"},
                    "items": [
                        {
                            "id": "20001",
                            "media_type": 1,
                            "image_versions2": {
                                "candidates": [{"url": "https://cdn/trip.jpg", "width": 1080, "height": 1920}]
                            },
                        }
                    ],
                }
            ]
        }
        list_items, list_title, list_user = igs.parse_reel_items(list_payload, "highlight:55")
        self.assertEqual(list_title, "Trips")
        self.assertEqual(list_user, "nomad")
        self.assertEqual(len(list_items), 1)
        self.assertEqual(list_items[0].story_id, "20001")


class TestInstagramStoryWorkflows(unittest.TestCase):
    """Test fallback, downloading, highlights subfolders, and dispatch routing."""

    def test_public_first_falls_back_to_saved_cookie(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cookie_path = os.path.join(tmp, "ig_cookies.txt")
            with open(cookie_path, "w", encoding="utf-8") as f:
                f.write("# Netscape HTTP Cookie File\n")

            anon_sess = _FakeSession([_FakeResponse(429)])
            auth_sess = _FakeSession([
                _FakeResponse(200, {"data": {"user": {"id": "77"}}}),
                _FakeResponse(
                    200,
                    {
                        "reels": {
                            "77": {
                                "user": {"username": "demo"},
                                "items": [
                                    {
                                        "pk": "9001",
                                        "media_type": 1,
                                        "image_versions2": {
                                            "candidates": [
                                                {"url": "https://cdn/s1.jpg", "width": 1080, "height": 1920}
                                            ]
                                        },
                                    }
                                ],
                            }
                        }
                    },
                ),
            ])

            with (
                mock.patch.object(igs, "get_effective_instagram_cookie_file", return_value=cookie_path),
                mock.patch.object(igs, "_make_ig_session", side_effect=[anon_sess, auth_sess]),
            ):
                data, status, winning = igs._fetch_stories_with_fallback(
                    username="demo",
                    cookie_policy="public_first",
                    interactive=False,
                )

            self.assertEqual(status, "ok")
            self.assertEqual(winning, cookie_path)
            assert data is not None
            items, _title, user = data
            self.assertEqual(user, "demo")
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].story_id, "9001")

    def test_download_story_items_video_audio_and_archive_dedup(self) -> None:
        items = [
            igs.StoryItem(
                story_id="p1",
                media_type="photo",
                media_url="https://cdn/p1.jpg",
                thumbnail_url="https://cdn/p1.jpg",
                taken_at=1700000000,
                duration=None,
                width=1080,
                height=1920,
                username="demo",
                title="Set",
            ),
            igs.StoryItem(
                story_id="v1",
                media_type="video",
                media_url="https://cdn/v1.mp4",
                thumbnail_url="https://cdn/v1.jpg",
                taken_at=1700000010,
                duration=10.0,
                width=1080,
                height=1920,
                username="demo",
                title="Set",
            ),
        ]

        def _fake_dl(url: str, save_path: str, session: object, **kwargs: object) -> bool:
            with open(save_path, "wb") as f:
                f.write(b"media")
            return True

        with tempfile.TemporaryDirectory() as tmp:
            sess = requests.Session()
            with mock.patch.object(igs, "download_file", side_effect=_fake_dl):
                dl, sk, fl = igs.download_story_items(items, tmp, sess, mode="video", delay=0.0)
                self.assertEqual((dl, sk, fl), (2, 0, 0))
                files = sorted(os.listdir(tmp))
                self.assertTrue(any(name.endswith("_p1.jpg") for name in files))
                self.assertTrue(any(name.endswith("_v1.mp4") for name in files))

                dl2, sk2, fl2 = igs.download_story_items(items, tmp, sess, mode="video", delay=0.0)
                self.assertEqual((dl2, sk2, fl2), (0, 2, 0))

        def _fake_extract(self_obj: object, inp: str, outp: str, **kwargs: object) -> bool:
            with open(outp, "wb") as f:
                f.write(b"audio")
            return True

        with tempfile.TemporaryDirectory() as tmp_audio:
            sess = requests.Session()
            with (
                mock.patch.object(igs, "download_file", side_effect=_fake_dl),
                mock.patch("core.media.MediaMaestro.extract_audio", new=_fake_extract),
                mock.patch.object(igs, "tag_audio_metadata") as mock_tag,
            ):
                dl_a, sk_a, fl_a = igs.download_story_items(
                    items,
                    tmp_audio,
                    sess,
                    mode="audio",
                    audio_format="mp3",
                    audio_quality="192",
                    embed_metadata=True,
                    delay=0.0,
                )
            self.assertEqual((dl_a, sk_a, fl_a), (1, 1, 0))
            mock_tag.assert_called_once()
            self.assertTrue(any(name.endswith("_v1.mp3") for name in os.listdir(tmp_audio)))

    def test_highlights_by_username_creates_subfolders(self) -> None:
        hls = [
            igs.HighlightReel("101", "highlight:101", "Music", 1, 1700000000),
            igs.HighlightReel("102", "highlight:102", "Trip 2026", 1, 1700000100),
        ]
        item_1 = [igs.StoryItem("s1", "photo", "https://cdn/1.jpg", None, 1700000000, None, 1080, 1920, "artist", "Music")]
        item_2 = [igs.StoryItem("s2", "photo", "https://cdn/2.jpg", None, 1700000100, None, 1080, 1920, "artist", "Trip 2026")]

        def _fake_dl(url: str, save_path: str, session: object, **kwargs: object) -> bool:
            with open(save_path, "wb") as f:
                f.write(b"jpg")
            return True

        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(igs, "_fetch_highlights_tray_with_fallback", return_value=(hls, "ok", None)),
                mock.patch.object(
                    igs,
                    "_fetch_stories_with_fallback",
                    side_effect=[
                        ((item_1, "Music", "artist"), "ok", None),
                        ((item_2, "Trip 2026", "artist"), "ok", None),
                    ],
                ),
                mock.patch.object(igs, "download_file", side_effect=_fake_dl),
            ):
                res = igs.download_instagram_stories_or_highlights(
                    "@artist",
                    output_dir=tmp,
                    kind="highlights",
                    delay=0.0,
                    interactive=False,
                )
            self.assertEqual(res, (2, 0, 0))
            base = os.path.join(tmp, "instagram_artist_highlights")
            self.assertTrue(os.path.isdir(os.path.join(base, "Music")))
            self.assertTrue(os.path.isdir(os.path.join(base, "Trip 2026")))

    def test_dispatch_routes_story_and_highlight_urls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            arch_path = os.path.join(tmp, HISTORY_FILE)
            arch_set = get_archive_set(arch_path)
            fake_ydl = mock.MagicMock()
            fake_ydl.params = {"_embed_metadata": True}
            fake_dash = mock.MagicMock()
            fake_logger = mock.MagicMock()
            sess = requests.Session()

            for url in (
                "https://www.instagram.com/stories/demo/",
                "https://www.instagram.com/stories/highlights/18090946048123978/",
            ):
                with mock.patch(
                    "features.download_pipeline.dispatch.process_instagram_story_or_highlight_url",
                    return_value=(2, 0, 0, "", False),
                ) as mock_story_proc:
                    res = dispatch_platform_url(
                        url=url,
                        item_output_dir=tmp,
                        abs_item_output_dir=tmp,
                        item_id="demo",
                        display_name="demo",
                        ydl=fake_ydl,
                        session=sess,
                        archive_path=arch_path,
                        archive_set=arch_set,
                        mode="video",
                        video_quality="best",
                        audio_format="mp3",
                        audio_quality="192",
                        delay=0.0,
                        smart_filters=None,
                        dashboard=fake_dash,
                        ydl_logger=fake_logger,
                        effective_policy="public_first",
                        item_prefetch=None,
                        downloaded_files_batch=[],
                        disk_presence_fn=lambda *a, **kw: False,
                    )
                mock_story_proc.assert_called_once()
                self.assertEqual(res, (2, 0, 0, "", False))


if __name__ == "__main__":
    unittest.main()
