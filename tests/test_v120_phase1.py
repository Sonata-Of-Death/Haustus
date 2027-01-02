# -*- coding: utf-8 -*-
"""Tests for Haustus v1.2.0 Phase 1 features."""
import ast
import glob
import os
import sys
import tempfile
import unittest
from unittest import mock

# Add workspace root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.dirname(__file__))

from helpers import restore_config_mgr, swap_config_mgr

import core.archive as core_archive
import core.constants as core_constants
import core.doctor as core_doctor
import core.ytdl_format as core_ytdl_format
import features.downloader as features_downloader
from core.config import ConfigManager


class TestV120Phase1(unittest.TestCase):
    def test_core_modules_have_zero_ui_imports(self):
        core_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core")
        py_files = sorted(glob.glob(os.path.join(core_dir, "*.py")))
        self.assertGreater(len(py_files), 0)

        for path in py_files:
            with open(path, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(
                            alias.name == "ui" or alias.name.startswith("ui."),
                            f"Forbidden ui import '{alias.name}' in {os.path.basename(path)}",
                        )
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    self.assertFalse(
                        mod == "ui" or mod.startswith("ui."),
                        f"Forbidden ui import-from '{mod}' in {os.path.basename(path)}",
                    )

    def test_worldline_formatting_rules(self):
        self.assertEqual(core_constants._format_worldline("1.1.0"), "1.1")
        self.assertEqual(core_constants._format_worldline("2.0.0"), "2.0")
        self.assertEqual(core_constants._format_worldline("1.2.0"), "1.2")
        self.assertEqual(core_constants._format_worldline("1.1.1"), "1.1.1")
        self.assertEqual(core_constants._format_worldline("v1.2.3"), "1.2.3")
        with mock.patch("core.constants.importlib.metadata.version", return_value="1.4.2"):
            self.assertEqual(core_constants._resolve_worldline(), "1.4.2")

    def test_new_config_preferences_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = os.path.join(tmp_dir, "config.json")
            cfg = ConfigManager(cfg_path)

            # Verify defaults
            self.assertEqual(cfg.get_organize_mode(), "flat")
            self.assertEqual(cfg.get_sponsorblock_mode(), "disabled")
            self.assertIsNone(cfg.get_preferred_audio_lang())
            self.assertEqual(cfg.get_preferred_sub_langs(), ["en.*", "ar.*"])
            self.assertFalse(cfg.get_clipboard_watcher_enabled())
            self.assertEqual(cfg.get_clipboard_watcher_mode(), "queue")
            self.assertEqual(cfg.get_clipboard_watcher_scope(), "platforms_11")
            self.assertFalse(cfg.get_clipboard_watcher_bell())

            # Mutate and reload from disk
            cfg.set_organize_mode("by_platform_and_creator")
            cfg.set_sponsorblock_mode("all_non_music")
            cfg.set_preferred_audio_lang("ja")
            cfg.set_preferred_sub_langs(["en.*", "ja.*"])
            cfg.set_clipboard_watcher_enabled(True)
            cfg.set_clipboard_watcher_mode("auto")
            cfg.set_clipboard_watcher_scope("all_urls")
            cfg.set_clipboard_watcher_bell(True)

            reloaded = ConfigManager(cfg_path)
            self.assertEqual(reloaded.get_organize_mode(), "by_platform_and_creator")
            self.assertEqual(reloaded.get_sponsorblock_mode(), "all_non_music")
            self.assertEqual(reloaded.get_preferred_audio_lang(), "ja")
            self.assertEqual(reloaded.get_preferred_sub_langs(), ["en.*", "ja.*"])
            self.assertTrue(reloaded.get_clipboard_watcher_enabled())
            self.assertEqual(reloaded.get_clipboard_watcher_mode(), "auto")
            self.assertEqual(reloaded.get_clipboard_watcher_scope(), "all_urls")
            self.assertTrue(reloaded.get_clipboard_watcher_bell())

    def test_resolve_organized_dir_modes(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = os.path.join(tmp_dir, "config.json")
            cfg = ConfigManager(cfg_path)
            saved = swap_config_mgr(cfg)
            try:
                base = os.path.join(tmp_dir, "downloads")

                cfg.set_organize_mode("flat")
                self.assertEqual(
                    core_archive.resolve_organized_dir(base, "youtube", "Creator:One"),
                    os.path.abspath(base),
                )

                cfg.set_organize_mode("by_platform")
                self.assertEqual(
                    core_archive.resolve_organized_dir(base, "youtube", "Creator:One"),
                    os.path.join(os.path.abspath(base), "YouTube"),
                )

                cfg.set_organize_mode("by_platform_and_creator")
                self.assertEqual(
                    core_archive.resolve_organized_dir(base, "youtube", "Creator:One"),
                    os.path.join(os.path.abspath(base), "YouTube", "Creator_One"),
                )
                self.assertEqual(
                    core_archive.resolve_organized_dir(base, "instagram", None),
                    os.path.join(os.path.abspath(base), "Instagram", "Unknown"),
                )
            finally:
                restore_config_mgr(saved)

    def test_sponsorblock_postprocessors(self):
        self.assertEqual(core_ytdl_format.get_sponsorblock_postprocessors("disabled"), [])

        sp_only = core_ytdl_format.get_sponsorblock_postprocessors("sponsors_only")
        self.assertEqual(len(sp_only), 2)
        self.assertEqual(sp_only[0]["key"], "SponsorBlock")
        self.assertEqual(sp_only[0]["categories"], ["sponsor"])
        self.assertEqual(sp_only[1]["key"], "ModifyChapters")
        self.assertEqual(sp_only[1]["remove_sponsor_segments"], ["sponsor"])

        all_nm = core_ytdl_format.get_sponsorblock_postprocessors("all_non_music")
        self.assertEqual(len(all_nm), 2)
        self.assertEqual(
            all_nm[0]["categories"],
            ["sponsor", "selfpromo", "interaction", "intro", "outro", "music_offtopic"],
        )
        self.assertEqual(
            all_nm[1]["remove_sponsor_segments"],
            ["sponsor", "selfpromo", "interaction", "intro", "outro", "music_offtopic"],
        )

        fmt_lang, _ = core_ytdl_format.get_ydl_format(mode="audio", audio_lang="ar")
        self.assertIn("bestaudio[language^=ar]/bestaudio/best", fmt_lang)

    def test_doctor_diagnostics_structure(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg = ConfigManager(os.path.join(tmp_dir, "config.json"))
            out_dir = os.path.join(tmp_dir, "out")
            os.makedirs(out_dir, exist_ok=True)
            cfg.set_default_output_dir(out_dir)

            diag = core_doctor.run_diagnostics(cfg)
            expected_keys = {
                "python_version",
                "haustus_version",
                "yt_dlp_version",
                "ffmpeg_path",
                "ffmpeg_ok",
                "aria2c_available",
                "mutagen_available",
                "output_dir",
                "output_dir_writable",
                "state_dir",
                "configured_platforms",
            }
            self.assertTrue(expected_keys.issubset(set(diag.keys())))
            self.assertTrue(diag["output_dir_writable"])
            self.assertIsInstance(diag["configured_platforms"], list)

    def test_download_urls_dry_run_makes_no_downloads(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = os.path.join(tmp_dir, "out")
            os.makedirs(out_dir, exist_ok=True)

            # Create one archived YouTube item present on disk.
            archive_path = os.path.join(out_dir, core_archive.HISTORY_FILE)
            with open(archive_path, "w", encoding="utf-8") as f:
                f.write("youtube dQw4w9WgXcQ\n")
            archived_file = os.path.join(out_dir, "Rick [dQw4w9WgXcQ].mp4")
            with open(archived_file, "wb") as f:
                f.write(b"0" * 1024)

            urls = [
                "# comment line",
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "https://www.instagram.com/reel/C3abc123DEF/",
                "https://www.tiktok.com/@creator/video/7123456789012345678",
            ]

            with mock.patch("yt_dlp.YoutubeDL") as mock_ydl_cls, \
                 mock.patch("features.downloader.add_to_archive") as mock_add_arch:
                result = features_downloader.download_urls(
                    urls,
                    output_dir=out_dir,
                    dry_run=True,
                )

            self.assertEqual(result, (0, 1, 0))
            mock_ydl_cls.assert_not_called()
            mock_add_arch.assert_not_called()
            self.assertFalse(os.path.exists(os.path.join(out_dir, ".download_checkpoint.json")))
