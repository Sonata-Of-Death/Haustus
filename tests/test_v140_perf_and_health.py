# -*- coding: utf-8 -*-
"""Unit tests for startup performance, YouTube playlist cache, and session health check."""
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import core.cookie_store.health as cookie_health
import platforms.youtube as platforms_youtube
from core.media import MediaMaestro


class TestStartupPerformance(unittest.TestCase):
    def test_importing_core_config_does_not_load_yt_dlp(self):
        code = "import sys; sys.path.insert(0, '.'); import core.config; print('yt_dlp' in sys.modules)"
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "False")

    def test_media_maestro_lazy_defers_hardware_probe(self):
        with mock.patch.object(MediaMaestro, "_detect_hardware_encoder", return_value="software") as mock_det:
            maestro = MediaMaestro(ffmpeg_bin="ffmpeg", lazy=True)
            mock_det.assert_not_called()
            self.assertEqual(maestro.hw_accel, "software")
            mock_det.assert_called_once()


class TestYouTubeFastPlaylistCache(unittest.TestCase):
    def test_parse_yt_initial_data_playlists(self):
        payload = {
            "contents": {
                "grid": [
                    {
                        "gridPlaylistRenderer": {
                            "playlistId": "PL_ALPHA",
                            "title": {"runs": [{"text": "Alpha Mix"}]},
                            "videoCount": "14",
                        }
                    },
                    {
                        "lockupViewModel": {
                            "contentType": "LOCKUP_CONTENT_TYPE_PLAYLIST",
                            "contentId": "PL_BETA",
                            "metadata": {
                                "lockupMetadataViewModel": {
                                    "title": {"content": "Beta Study"},
                                }
                            },
                        }
                    },
                ]
            }
        }
        html = f"<script>var ytInitialData = {json.dumps(payload)};</script>"
        parsed = platforms_youtube._parse_yt_initial_data_playlists(html)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["id"], "PL_ALPHA")
        self.assertEqual(parsed[0]["title"], "Alpha Mix")
        self.assertEqual(parsed[1]["id"], "PL_BETA")
        self.assertEqual(parsed[1]["title"], "Beta Study")

    def test_playlist_disk_cache_hit_and_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            cookie_file = os.path.join(tmp, "yt.txt")
            cache_file = os.path.join(tmp, "yt_playlists.json")
            with open(cookie_file, "w", encoding="utf-8") as f:
                f.write("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tLOGIN_INFO\tabc\n")

            sample = [{"id": "PL1", "title": "Saved List", "desc": "2 items", "url": "https://www.youtube.com/playlist?list=PL1"}]
            with mock.patch("platforms.youtube._playlist_cache_file", return_value=cache_file):
                platforms_youtube._save_playlists_disk_cache(cookie_file, sample)
                loaded = platforms_youtube._load_playlists_disk_cache(cookie_file)
                self.assertEqual(loaded, sample)

                # Expire entry beyond TTL
                with open(cache_file, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                for entry in raw.values():
                    entry["ts"] = time.time() - (platforms_youtube._DISK_PLAYLISTS_TTL + 60)
                with open(cache_file, "w", encoding="utf-8") as f:
                    json.dump(raw, f)
                self.assertIsNone(platforms_youtube._load_playlists_disk_cache(cookie_file))


class TestSessionHealthCheck(unittest.TestCase):
    def test_check_all_sessions_health_statuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            ig_file = os.path.join(tmp, "ig.txt")
            tt_file = os.path.join(tmp, "tt.txt")
            with open(ig_file, "w", encoding="utf-8") as f:
                f.write("# Netscape HTTP Cookie File\n")
            with open(tt_file, "w", encoding="utf-8") as f:
                f.write("# Netscape HTTP Cookie File\n")

            fake_cfg = mock.MagicMock()
            profiles_map = {
                "instagram": [{"name": "@ig_ok", "file": ig_file}],
                "tiktok": [{"name": "@tt_old", "file": tt_file}],
                "youtube": [{"name": "@yt_gone", "file": os.path.join(tmp, "missing.txt")}],
            }
            fake_cfg.get_cookie_profiles.side_effect = lambda p: profiles_map.get(p, [])
            fake_cfg.get_default_cookie_profile_name.side_effect = lambda p: "@ig_ok" if p == "instagram" else None

            fake_verifiers = {
                "instagram": lambda _p: (True, "Authenticated as @ig_ok"),
                "tiktok": lambda _p: (False, "Session expired"),
                "youtube": lambda _p: (True, "Unused"),
            }
            with mock.patch.dict(cookie_health._HEALTH_VERIFIERS, fake_verifiers, clear=False):
                results = cookie_health.check_all_sessions_health(cfg=fake_cfg)

            by_plat = {r.platform: r for r in results}
            self.assertEqual(by_plat["instagram"].status, "ACTIVE")
            self.assertTrue(by_plat["instagram"].is_default)
            self.assertEqual(by_plat["tiktok"].status, "EXPIRED")
            self.assertEqual(by_plat["youtube"].status, "MISSING")


if __name__ == "__main__":
    unittest.main(stream=io.StringIO())
