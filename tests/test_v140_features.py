# -*- coding: utf-8 -*-
"""Unit tests for presets, subscriptions upgrades, chapter splitting, and history browser."""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import core.archive as core_archive
import core.presets as core_presets
import core.subscriptions as core_subs
import core.ytdl_format as core_ytdl_format
import features.download_pipeline.worker as pipeline_worker
import features.subscriptions as feat_subs


class TestDownloadPresets(unittest.TestCase):
    def test_preset_manager_crud_and_builtin_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "presets.json")
            mgr = core_presets.PresetManager(path)
            self.assertIsNotNone(mgr.find("4k-archive"))
            self.assertIsNotNone(mgr.find("podcast-mp3"))

            with self.assertRaises(ValueError):
                mgr.delete("4k-archive")

            created = mgr.create(
                name="Lecture Notes",
                mode="audio",
                audio_format="mp3",
                audio_quality="128",
                sponsorblock="all_non_music",
                split_chapters=True,
                normalize=True,
                workers=2,
            )
            reloaded = core_presets.PresetManager(path)
            found = reloaded.find(created.id)
            self.assertIsNotNone(found)
            assert found is not None
            self.assertTrue(found.split_chapters)
            kwargs = reloaded.to_download_kwargs(found)
            self.assertEqual(kwargs["audio_format"], "mp3")
            self.assertEqual(kwargs["workers"], 2)
            self.assertTrue(kwargs["split_chapters"])

            self.assertTrue(reloaded.delete(created.id))
            self.assertIsNone(reloaded.find(created.id))


class TestSubscriptionsUpgrades(unittest.TestCase):
    def test_subscription_overrides_and_preset_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            subs_path = os.path.join(tmp, "subscriptions.json")
            mgr = core_subs.SubscriptionManager(subs_path)
            sub = mgr.add(
                "https://www.youtube.com/@PodChannel",
                name="PodChannel",
                preset="podcast-mp3",
                audio_quality="192",
                filename_template="[Date] - [Title]",
                date_after="20260101",
            )
            mgr.record_sync_result(sub.id, 2, failed_count=1, last_error="1 item(s) failed")
            reloaded = core_subs.SubscriptionManager(subs_path).find(sub.id)
            self.assertIsNotNone(reloaded)
            assert reloaded is not None
            self.assertEqual(reloaded.preset, "podcast-mp3")
            self.assertEqual(reloaded.last_failed_count, 1)
            self.assertEqual(reloaded.last_error, "1 item(s) failed")

            opts = feat_subs._resolve_subscription_options(reloaded, workers=None, filename_template=None)
            self.assertEqual(opts["mode"], "audio")
            self.assertEqual(opts["audio_format"], "mp3")
            self.assertEqual(opts["audio_quality"], "192")  # per-sub override wins
            self.assertEqual(opts["filename_template"], "[Date] - [Title]")
            self.assertTrue(opts["split_chapters"])
            self.assertEqual(opts["smart_filters"], {"date_after": "20260101"})

    def test_sync_all_runs_parallel_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = core_subs.SubscriptionManager(os.path.join(tmp, "subscriptions.json"))
            mgr.add("https://www.youtube.com/@FeedOne", name="FeedOne")
            mgr.add("https://www.youtube.com/@FeedTwo", name="FeedTwo")
            with mock.patch("features.subscriptions._extract_flat_feed_urls", return_value=[]) as mock_ext, \
                 mock.patch("features.subscriptions.download_urls"):
                rows = feat_subs.sync_all_subscriptions(output_dir=tmp, manager=mgr)
            self.assertEqual(mock_ext.call_count, 2)
            self.assertEqual(len(rows), 2)


class TestChaptersAndHistoryUpgrades(unittest.TestCase):
    def test_split_chapters_postprocessor_and_ydl_options(self):
        pps = core_ytdl_format.get_split_chapters_postprocessor()
        self.assertEqual(pps, [{"key": "FFmpegSplitChapters", "force_keyframes": False}])

        with tempfile.TemporaryDirectory() as tmp:
            ydl_opts, _ = pipeline_worker.build_ydl_options(
                cleaned_urls=["https://www.youtube.com/watch?v=abc12345678"],
                abs_output_dir=tmp,
                initial_plat="YouTube",
                organize_mode="flat",
                mode="video",
                video_quality="best",
                audio_format="mp3",
                audio_quality="192",
                embed_metadata=False,
                sponsorblock="disabled",
                clip_range=None,
                subtitles=False,
                smart_filters=None,
                proxy=None,
                use_aria2=False,
                cookie_file=None,
                browser=None,
                ydl_logger=mock.MagicMock(),
                progress_hook=lambda _d: None,
                postprocessor_hook=lambda _d: None,
                finished_collector=lambda _d: None,
                verbose=False,
                split_chapters=True,
            )
            self.assertTrue(any(p.get("key") == "FFmpegSplitChapters" for p in ydl_opts.get("postprocessors", [])))
            self.assertEqual(len(ydl_opts.get("_split_chapters_pps", [])), 1)

    def test_history_filter_prune_and_clear_failed(self):
        entries = [
            {"platform": "youtube", "item_id": "vid_keep", "on_disk": True},
            {"platform": "youtube", "item_id": "vid_gone", "on_disk": False},
            {"platform": "instagram", "item_id": "reel_123", "on_disk": True},
        ]
        self.assertEqual(len(core_archive.filter_history_entries(entries, platform="youtube")), 2)
        self.assertEqual(len(core_archive.filter_history_entries(entries, status="missing")), 1)
        self.assertEqual(len(core_archive.filter_history_entries(entries, query="reel")), 1)

        with tempfile.TemporaryDirectory() as tmp:
            kept_file = os.path.join(tmp, "youtube_vid_keep.mp4")
            with open(kept_file, "wb") as f:
                f.write(b"video")
            hist = os.path.join(tmp, core_archive.HISTORY_FILE)
            with open(hist, "w", encoding="utf-8") as f:
                f.write("youtube vid_keep\nyoutube vid_gone\n")
            removed = core_archive.prune_missing_history(tmp)
            self.assertEqual(removed, 1)
            self.assertEqual(core_archive.get_archive_set(hist), {"youtube vid_keep"})

            failed_path = os.path.join(tmp, "failed_urls.txt")
            with open(failed_path, "w", encoding="utf-8") as f:
                f.write("https://example.com/1\nhttps://example.com/2\n")
            core_archive.save_failed_reasons(tmp, {"https://example.com/1": {"code": "TIMEOUT", "detail": "Timed out"}})
            cleared = core_archive.clear_failed_urls(tmp)
            self.assertEqual(cleared, 2)
            self.assertFalse(os.path.exists(failed_path))
            self.assertEqual(core_archive.load_failed_reasons(tmp), {})


if __name__ == "__main__":
    unittest.main(stream=io.StringIO())
