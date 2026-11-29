# -*- coding: utf-8 -*-
import io
import logging
import os
import sys
import tempfile
import unittest
from logging.handlers import RotatingFileHandler
from unittest import mock

# Add workspace root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from rich.console import Console

import core.archive as core_archive
import core.logging_utils as core_logging
import core.ytdl_format as core_ytdl_format
import ui.dashboard as ui_dashboard


class TestHaustusPerfAndAntiFreeze(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_apply_resilient_ytdl_defaults_sets_and_preserves_values(self):
        opts = {"socket_timeout": 12, "quiet": True}
        out = core_ytdl_format.apply_resilient_ytdl_defaults(opts)
        self.assertIs(out, opts)
        self.assertEqual(opts["socket_timeout"], 12)
        self.assertEqual(opts["retries"], 3)
        self.assertEqual(opts["fragment_retries"], 5)
        self.assertEqual(opts["extractor_retries"], 3)
        self.assertEqual(opts["concurrent_fragment_downloads"], 4)
        self.assertTrue(opts["quiet"])

    def test_directory_index_matches_check_disk_presence(self):
        out_dir = self.tmp_dir.name
        vid_path = os.path.join(out_dir, "youtube_creator_vidABC123_Demo.mp4")
        aud_path = os.path.join(out_dir, "soundcloud_artist_trkXYZ789_Song.mp3")
        pho_path = os.path.join(out_dir, "pinterest_user_pin555_Art.jpg")
        carousel_dir = os.path.join(out_dir, "instagram_creator_IGPOST999_photos")
        os.makedirs(carousel_dir, exist_ok=True)
        for p in (vid_path, aud_path, pho_path, os.path.join(carousel_dir, "01.jpg")):
            with open(p, "wb") as f:
                f.write(b"media_bytes")

        idx = core_archive.DirectoryIndex(out_dir)
        self.assertTrue(core_archive.check_disk_presence(out_dir, "vidABC123", mode="video", dir_index=idx))
        self.assertFalse(core_archive.check_disk_presence(out_dir, "vidABC123", mode="audio", dir_index=idx))
        self.assertTrue(core_archive.check_disk_presence(out_dir, "trkXYZ789", mode="audio", dir_index=idx))
        self.assertFalse(core_archive.check_disk_presence(out_dir, "trkXYZ789", mode="video", dir_index=idx))
        self.assertTrue(core_archive.check_disk_presence(out_dir, "pin555", mode="photo", dir_index=idx))
        self.assertTrue(core_archive.check_disk_presence(out_dir, "IGPOST999", mode="video", dir_index=idx))
        self.assertFalse(core_archive.check_disk_presence(out_dir, "missing999", mode="video", dir_index=idx))

    def test_remove_many_from_failed_urls_single_pass(self):
        out_dir = self.tmp_dir.name
        failed_path = os.path.join(out_dir, "failed_urls.txt")
        urls = [
            "https://www.youtube.com/watch?v=aaaaaaaaaaa",
            "https://www.youtube.com/watch?v=bbbbbbbbbbb",
            "https://www.instagram.com/p/CCCCCCCCCCC/",
            "https://www.tiktok.com/@user/video/444444444444",
        ]
        with open(failed_path, "w", encoding="utf-8") as f:
            f.write("\n".join(urls) + "\n")

        core_archive.remove_many_from_failed_urls(out_dir, [urls[0], urls[2]])
        self.assertTrue(os.path.isfile(failed_path))
        with open(failed_path, "r", encoding="utf-8") as f:
            rem = [line.strip() for line in f if line.strip()]
        self.assertEqual(rem, [urls[1], urls[3]])

        core_archive.remove_many_from_failed_urls(out_dir, [urls[1], urls[3]])
        self.assertFalse(os.path.exists(failed_path))

    def test_secret_redaction_filter_masks_tokens_and_proxies(self):
        flt = core_logging.SecretRedactionFilter()
        raw = (
            "Cookie: sessionid=abc123SECRET; auth_token=tok999XYZ; sp_dc=spSECRET "
            "Authorization: Bearer super_secret_jwt "
            "proxy=http://myuser:mypassword@127.0.0.1:8080"
        )
        rec = logging.LogRecord(
            name="haustus.test",
            level=logging.DEBUG,
            pathname=__file__,
            lineno=1,
            msg=raw,
            args=None,
            exc_info=None,
        )
        self.assertTrue(flt.filter(rec))
        masked = rec.getMessage()
        self.assertNotIn("abc123SECRET", masked)
        self.assertNotIn("tok999XYZ", masked)
        self.assertNotIn("spSECRET", masked)
        self.assertNotIn("super_secret_jwt", masked)
        self.assertNotIn("myuser:mypassword", masked)
        self.assertIn("[REDACTED]", masked)

    def test_configure_logging_file_only_and_idempotent(self):
        log_dir = os.path.join(self.tmp_dir.name, "private_logs")
        os.makedirs(log_dir, exist_ok=True)
        root_logger = logging.getLogger("haustus")
        prev_handlers = list(root_logger.handlers)
        for h in prev_handlers:
            root_logger.removeHandler(h)
            try:
                h.close()
            except OSError:
                pass

        try:
            with mock.patch("core.config._get_private_state_dir", return_value=log_dir):
                lgr = core_logging.configure_logging(debug=True)
                core_logging.configure_logging(debug=True)
                self.assertEqual(lgr.level, logging.DEBUG)
                self.assertFalse(lgr.propagate)
                self.assertEqual(len(lgr.handlers), 1)
                self.assertIsInstance(lgr.handlers[0], RotatingFileHandler)
                self.assertFalse(any(type(h) is logging.StreamHandler for h in lgr.handlers))

                child = core_logging.get_logger("unit")
                child.debug("Diagnostic entry with sessionid=hidden_tok_1")
                lgr.handlers[0].flush()

            log_file = os.path.join(log_dir, "haustus.log")
            self.assertTrue(os.path.isfile(log_file))
            with open(log_file, "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("Diagnostic entry", content)
            self.assertNotIn("hidden_tok_1", content)
        finally:
            for h in list(root_logger.handlers):
                root_logger.removeHandler(h)
                try:
                    h.close()
                except OSError:
                    pass

    def test_dashboard_background_thread_starts_and_stops_cleanly(self):
        fake_out = io.StringIO()
        fake_out.isatty = lambda: True  # type: ignore[method-assign]
        fake_in = io.StringIO()
        fake_in.isatty = lambda: True  # type: ignore[method-assign]

        console = Console(file=io.StringIO(), width=100, height=28, force_terminal=True)
        dash = ui_dashboard.RichLiveDownloadDashboard(console)

        with mock.patch("sys.stdout", fake_out), \
             mock.patch("sys.stdin", fake_in), \
             mock.patch.object(dash, "_poll_bg_keys"):
            dash.start()
            bg = dash._bg_thread
            self.assertIsNotNone(bg)
            self.assertTrue(bg.is_alive())
            dash.stop()
            self.assertIsNone(dash._bg_thread)
            self.assertFalse(bg.is_alive())


if __name__ == "__main__":
    unittest.main()
