# -*- coding: utf-8 -*-
"""Tests for Haustus v1.3.0 custom filename templates, archive sidecar map, and parallel workers."""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

from rich.console import Console

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import core.archive as core_archive
import core.config as core_config
import core.naming as core_naming
import features.download_pipeline.runner as pipeline_runner
import ui.dashboard as ui_dashboard


class TestFilenameTemplatesAndArchiveMap(unittest.TestCase):
    def test_validate_and_preview_templates(self):
        ok, warnings = core_naming.validate_template("[Date] - [Creator] - [Title]")
        self.assertTrue(ok)
        self.assertTrue(any(".download_history_map.json" in w for w in warnings))

        ok_bad, errs = core_naming.validate_template("[Date] - [UnknownToken]")
        self.assertFalse(ok_bad)
        self.assertTrue(any("Unknown token" in e for e in errs))

        ok_slash, errs_slash = core_naming.validate_template("../[Title]")
        self.assertFalse(ok_slash)
        self.assertTrue(any("path separators" in e for e in errs_slash))

        preview = core_naming.preview_template("[Date] - [Creator] - [Title]")
        self.assertEqual(preview, "2026-12-24 - AcmeChannel - Evening Studio Session.mp4")

    def test_render_direct_filename_collapses_empty_tokens(self):
        name = core_naming.render_direct_filename(
            "[Date] - [Creator] - [Title]",
            {"creator": "Solo", "title": "Track One"},
            ext="mp3",
        )
        self.assertEqual(name, "Solo - Track One.mp3")

    def test_compile_ydl_outtmpl_with_organize_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            flat = core_naming.compile_ydl_outtmpl("[Date] - [Creator] - [Title]", tmp, "youtube", "flat")
            self.assertTrue(flat.endswith(".%(ext)s"))
            self.assertIn("%(upload_date>%Y-%m-%d|)s", flat)

            by_plat = core_naming.compile_ydl_outtmpl("[Creator] - [Title] [[ID]]", tmp, "youtube", "by_platform")
            self.assertIn("YouTube", by_plat)

    def test_resolve_handler_outtmpl_overrides_only_when_custom(self):
        with tempfile.TemporaryDirectory() as tmp:
            default_tmpl = os.path.join(tmp, "youtube_creator_id_title.%(ext)s")
            # Default template leaves handler default intact.
            self.assertEqual(
                core_naming.resolve_handler_outtmpl(tmp, "youtube", {"_filename_template": core_naming.DEFAULT_FILENAME_TEMPLATE}, default_tmpl),
                default_tmpl,
            )
            # Custom template overrides handler outtmpl consistently across platforms.
            custom = core_naming.resolve_handler_outtmpl(
                tmp,
                "youtube",
                {"_filename_template": "[Date] - [Creator] - [Title]"},
                default_tmpl,
            )
            self.assertNotEqual(custom, default_tmpl)
            self.assertIn("%(upload_date>%Y-%m-%d|)s", custom)
            self.assertIn("%(uploader,channel,creator|Unknown).60B", custom)

    def test_history_map_matches_files_when_template_omits_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            media_file = os.path.join(tmp, "2026-12-24 - Creator - Clean Title.mp4")
            with open(media_file, "wb") as f:
                f.write(b"video-bytes")
            core_archive.record_archived_file(tmp, "youtube", "abc12345678", media_file)
            resolved = core_archive.get_archived_file_path(tmp, "youtube", "abc12345678")
            self.assertEqual(resolved, os.path.abspath(media_file))

            arch_set = {"youtube abc12345678"}
            self.assertTrue(core_archive.is_archived(arch_set, "abc12345678", "youtube", output_dir=tmp, prompt_missing=False))

    def test_default_workers_is_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core_config.ConfigManager(os.path.join(tmp, "cfg.json"))
            self.assertEqual(cfg.get_default_workers(), 1)
            cfg.set_default_workers(12)
            self.assertEqual(cfg.get_default_workers(), 8)
            cfg.set_default_workers(0)
            self.assertEqual(cfg.get_default_workers(), 1)


class TestParallelWorkersAndMultiSlotDashboard(unittest.TestCase):
    def test_multi_slot_dashboard_renders_active_workers(self):
        console = Console(file=io.StringIO(), width=110, height=30, force_terminal=True)
        dash = ui_dashboard.RichLiveDownloadDashboard(console)
        urls = [f"https://www.youtube.com/watch?v=vid{i:08d}" for i in range(4)]
        dash.init_queue(urls)
        dash.set_worker_count(3)
        dash.start_slot(1, 1, title="First Video", platform="YouTube", mode="VIDEO", quality="1080p")
        dash.update_slot_progress(1, {"status": "downloading", "downloaded_bytes": 500, "total_bytes": 1000, "speed": 2_000_000, "eta": 12})
        dash.start_slot(2, 2, title="Second Video", platform="TikTok", mode="VIDEO", quality="best")
        dash.update_slot_progress(2, {"status": "downloading", "downloaded_bytes": 250, "total_bytes": 1000, "speed": 1_000_000, "eta": 30})

        with console.capture() as cap:
            console.print(dash._build_screen())
        out = cap.get()
        self.assertIn("ACTIVE DOWNLOADS", out)
        self.assertIn("2/3 workers", out)
        self.assertIn("[W1]", out)
        self.assertIn("[W2]", out)
        self.assertIn("First Video", out)
        self.assertIn("Second Video", out)

        dash.finish_slot(1, 1, status="DONE", log_msg="Done 1")
        self.assertEqual(dash._done_count, 1)
        self.assertFalse(dash._slots[1].active)

    def test_parallel_batch_runs_concurrent_items_and_updates_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            console = Console(file=io.StringIO(), width=100, height=28, force_terminal=False)
            dash = ui_dashboard.RichLiveDownloadDashboard(console)
            urls = [
                "https://www.youtube.com/watch?v=aaa11111111",
                "https://www.youtube.com/watch?v=bbb22222222",
                "https://www.youtube.com/watch?v=ccc33333333",
            ]
            dash.init_queue(urls)

            def fake_dispatch(**kwargs):
                return (1, 0, 0, "", False)

            with mock.patch("features.download_pipeline.runner.dispatch_platform_url", side_effect=fake_dispatch), \
                 mock.patch("yt_dlp.YoutubeDL") as mock_ydl_cls:
                mock_ydl_cls.return_value.__enter__.return_value = mock.MagicMock()
                ok, skip, fail, f_urls, f_rsn, cancelled = pipeline_runner._run_parallel_batch(
                    cleaned_urls=urls,
                    workers=3,
                    output_dir=tmp,
                    abs_output_dir=tmp,
                    archive_path=os.path.join(tmp, core_archive.HISTORY_FILE),
                    archive_set=set(),
                    organize_mode="flat",
                    active_template="[Date] - [Creator] - [Title]",
                    mode="video",
                    video_quality="best",
                    audio_format="mp3",
                    audio_quality="192",
                    delay=0,
                    embed_metadata=False,
                    sponsorblock=None,
                    clip_range=None,
                    subtitles=False,
                    smart_filters=None,
                    proxy=None,
                    use_aria2=False,
                    cookie_file=None,
                    browser=None,
                    cj=None,
                    effective_policy="public_first",
                    prefetched_info=None,
                    dashboard=dash,
                    ledger=None,
                    add_arch_fn=core_archive.add_to_archive,
                    disk_presence_fn=lambda *a, **k: True,
                    downloaded_files_batch=[],
                    batch_dir_indexes={},
                )

            self.assertEqual((ok, skip, fail, f_urls, f_rsn, cancelled), (3, 0, 0, [], {}, False))


if __name__ == "__main__":
    unittest.main()
