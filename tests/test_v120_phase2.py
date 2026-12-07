# -*- coding: utf-8 -*-
"""Tests for Haustus v1.2.0 Phase 2 features."""
import ast
import glob
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

# Add workspace root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import core.archive as core_archive
import core.clipboard as core_clipboard
import core.doctor as core_doctor
from core.config import ConfigManager
from core.media import MediaMaestro


class TestV120Phase2(unittest.TestCase):
    def test_clipboard_extract_matching_urls_scopes_and_dedup(self):
        blob = (
            "Check this video: https://www.youtube.com/watch?v=dQw4w9WgXcQ, "
            "duplicate: https://www.youtube.com/watch?v=dQw4w9WgXcQ "
            "and reel https://www.instagram.com/reel/C3abc123DEF/ "
            "and docs https://docs.google.com/document/d/12345"
        )
        p11 = core_clipboard.extract_matching_urls(blob, scope="platforms_11")
        self.assertEqual(
            p11,
            [
                ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube"),
                ("https://www.instagram.com/reel/C3abc123DEF/", "instagram"),
            ],
        )

        all_u = core_clipboard.extract_matching_urls(blob, scope="all_urls")
        self.assertEqual(len(all_u), 3)
        self.assertEqual(all_u[2], ("https://docs.google.com/document/d/12345", "generic"))

        only_ig = core_clipboard.extract_matching_urls(
            blob, scope="all_urls", allowed_platforms={"instagram"}
        )
        self.assertEqual(only_ig, [("https://www.instagram.com/reel/C3abc123DEF/", "instagram")])

    def test_clipboard_queue_selective_toggle_remove_and_platform_filter(self):
        q = core_clipboard.ClipboardQueue(archive_set={"youtube dQw4w9WgXcQ"})
        # Already in archive -> rejected
        self.assertFalse(q.add_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube"))

        # Add 3 distinct URLs, duplicate rejected
        self.assertTrue(q.add_url("https://www.youtube.com/watch?v=9bZkp7q19f0", "youtube"))
        self.assertFalse(q.add_url("https://www.youtube.com/watch?v=9bZkp7q19f0", "youtube"))
        self.assertTrue(q.add_url("https://www.tiktok.com/@creator/video/7123456789012345678", "tiktok"))
        self.assertTrue(q.add_url("https://www.instagram.com/reel/C3abc123DEF/", "instagram"))

        self.assertEqual(len(q.get_selected_urls()), 3)

        # Toggle off index 0 (youtube)
        self.assertFalse(q.toggle_select(0))
        self.assertEqual(len(q.get_selected_urls()), 2)

        # Filter to tiktok only
        q.filter_by_platform("tiktok")
        self.assertEqual(
            q.get_selected_urls(),
            ["https://www.tiktok.com/@creator/video/7123456789012345678"],
        )

        # Remove index 1 (tiktok) and reset filter
        self.assertTrue(q.remove_at(1))
        q.filter_by_platform(None)
        self.assertEqual(
            q.get_selected_urls(),
            [
                "https://www.youtube.com/watch?v=9bZkp7q19f0",
                "https://www.instagram.com/reel/C3abc123DEF/",
            ],
        )

        # Select all False / True
        q.select_all(False)
        self.assertEqual(q.get_selected_urls(), [])
        q.select_all(True)
        self.assertEqual(len(q.get_selected_urls()), 2)

    def test_local_media_extract_audio_and_convert_format_and_trim(self):
        maestro = MediaMaestro()
        with tempfile.TemporaryDirectory() as tmp_dir:
            src_mp4 = os.path.join(tmp_dir, "synth.mp4")
            cmd = [
                maestro.ffmpeg,
                "-nostdin",
                "-y",
                "-f", "lavfi", "-i", "testsrc=duration=1.2:size=160x120:rate=15",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2",
                "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "aac", "-shortest",
                src_mp4,
            ]
            gen = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            self.assertEqual(gen.returncode, 0, f"FFmpeg lavfi generation failed: {gen.stderr.decode(errors='ignore')}")
            self.assertTrue(os.path.isfile(src_mp4))

            out_mp3 = os.path.join(tmp_dir, "extracted.mp3")
            self.assertTrue(maestro.extract_audio(src_mp4, out_mp3, audio_format="mp3", bitrate="192"))
            self.assertTrue(os.path.isfile(out_mp3) and os.path.getsize(out_mp3) > 0)

            out_flac = os.path.join(tmp_dir, "converted.flac")
            self.assertTrue(maestro.convert_format(out_mp3, out_flac, target_format="flac"))
            self.assertTrue(os.path.isfile(out_flac) and os.path.getsize(out_flac) > 0)

            out_mkv = os.path.join(tmp_dir, "converted.mkv")
            self.assertTrue(maestro.convert_format(src_mp4, out_mkv, target_format="mkv"))
            self.assertTrue(os.path.isfile(out_mkv) and os.path.getsize(out_mkv) > 0)

            trimmed = os.path.join(tmp_dir, "trimmed.mp4")
            self.assertTrue(maestro.trim_media(src_mp4, trimmed, "00:00", "00:01", stream_copy=True))
            self.assertTrue(os.path.isfile(trimmed) and os.path.getsize(trimmed) > 0)

    def test_history_browser_lists_recent_and_failed_urls(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            archive_path = os.path.join(tmp_dir, core_archive.HISTORY_FILE)
            with open(archive_path, "w", encoding="utf-8") as f:
                f.write("youtube old_vid_111\n")
                f.write("instagram C3abc123DEF\n")

            # Only instagram file exists on disk; youtube file is missing
            ig_file = os.path.join(tmp_dir, "post_C3abc123DEF.mp4")
            with open(ig_file, "wb") as f:
                f.write(b"x" * 1024)

            recent = core_archive.list_recent_history(tmp_dir, limit=10)
            self.assertEqual(len(recent), 2)
            # Newest first
            self.assertEqual(recent[0], {"platform": "instagram", "item_id": "C3abc123DEF", "on_disk": True})
            self.assertEqual(recent[1], {"platform": "youtube", "item_id": "old_vid_111", "on_disk": False})

            # Failed URLs across root + subdir with deduplication
            with open(os.path.join(tmp_dir, "failed_urls.txt"), "w", encoding="utf-8") as f:
                f.write("https://www.youtube.com/watch?v=fail1\n")
                f.write("# comment\n")
                f.write("https://www.tiktok.com/@u/video/12345\n")
            sub_dir = os.path.join(tmp_dir, core_archive.DEFAULT_INSTAGRAM_SAVED_DIR)
            os.makedirs(sub_dir, exist_ok=True)
            with open(os.path.join(sub_dir, "failed_urls.txt"), "w", encoding="utf-8") as f:
                f.write("https://www.youtube.com/watch?v=fail1\n")
                f.write("https://www.instagram.com/p/fail2/\n")

            failed = core_archive.list_failed_urls(tmp_dir)
            self.assertEqual(
                failed,
                [
                    "https://www.youtube.com/watch?v=fail1",
                    "https://www.tiktok.com/@u/video/12345",
                    "https://www.instagram.com/p/fail2/",
                ],
            )

    def test_core_still_has_zero_ui_imports(self):
        core_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core")
        py_files = sorted(glob.glob(os.path.join(core_dir, "*.py")))
        self.assertGreater(len(py_files), 0)
        for path in py_files:
            with open(path, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(alias.name == "ui" or alias.name.startswith("ui."))
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    self.assertFalse(mod == "ui" or mod.startswith("ui."))

    def test_clipboard_backend_detection_and_doctor_field(self):
        with mock.patch("core.clipboard.os.name", "nt"):
            ok, desc = core_clipboard.detect_clipboard_backend()
            self.assertTrue(ok)
            self.assertIn("Win32", desc)

        with mock.patch("core.clipboard.os.name", "posix"), \
             mock.patch("core.clipboard.sys.platform", "darwin"), \
             mock.patch("core.clipboard.shutil.which", side_effect=lambda cmd: "/usr/bin/pbpaste" if cmd == "pbpaste" else None):
            ok, desc = core_clipboard.detect_clipboard_backend()
            self.assertTrue(ok)
            self.assertEqual(desc, "pbpaste")

        with mock.patch("core.clipboard.os.name", "posix"), \
             mock.patch("core.clipboard.sys.platform", "linux"), \
             mock.patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True), \
             mock.patch("core.clipboard.shutil.which", side_effect=lambda cmd: "/usr/bin/xclip" if cmd == "xclip" else None):
            ok, desc = core_clipboard.detect_clipboard_backend()
            self.assertTrue(ok)
            self.assertEqual(desc, "xclip")

        with mock.patch("core.clipboard.os.name", "posix"), \
             mock.patch("core.clipboard.sys.platform", "linux"), \
             mock.patch.dict(os.environ, {}, clear=True):
            ok, desc = core_clipboard.detect_clipboard_backend()
            self.assertFalse(ok)
            self.assertIn("headless", desc.lower())

        with tempfile.TemporaryDirectory() as td:
            cfg = ConfigManager(os.path.join(td, "cfg.json"))
            diag = core_doctor.run_diagnostics(cfg)
            self.assertIn("clipboard_ok", diag)
            self.assertIn("clipboard_backend", diag)
            self.assertIsInstance(diag["clipboard_ok"], bool)
            self.assertIsInstance(diag["clipboard_backend"], str)
