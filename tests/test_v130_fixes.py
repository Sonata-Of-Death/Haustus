# -*- coding: utf-8 -*-
"""Tests for Haustus v1.3.0 Phase 1 fixes: dashboard, hotkeys, diagnostics, cookies, and speed."""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

from rich.console import Console

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import core.archive as core_archive
import core.constants as core_constants
import core.resilience as core_resilience
import platforms.instagram as platforms_instagram
import platforms.tiktok as platforms_tiktok
import platforms.youtube as platforms_youtube
import ui.dashboard as ui_dashboard
import ui.quality as ui_quality
import ui.theme as ui_theme


class TestDashboardFixes(unittest.TestCase):
    def test_windows_down_arrow_never_triggers_pause(self):
        console = Console(file=io.StringIO(), width=100, height=28, force_terminal=True)
        dash = ui_dashboard.RichLiveDownloadDashboard(console)
        for i in range(1, 15):
            dash.add_log("[INFO]", f"Log entry {i}")
        dash.scroll_logs(5)
        self.assertEqual(dash._log_offset, 5)

        # Simulate Windows Down Arrow: 0xe0 followed by 'P' even when kbhit() flickers False mid-sequence.
        seq = iter(["\xe0", "P", "\xe0", "P"])
        kbhit_seq = iter([True, True, False])

        fake_msvcrt = mock.MagicMock()
        fake_msvcrt.kbhit.side_effect = lambda: next(kbhit_seq, False)
        fake_msvcrt.getwch.side_effect = lambda: next(seq)

        with mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt}):
            dash._poll_windows_keys(raise_on_skip=False)

        self.assertFalse(dash._paused, "Down arrow (0xe0 + 'P') must never pause downloads")
        self.assertEqual(dash._log_offset, 3)

    def test_dashboard_alt_screen_and_layout_budget(self):
        fake_stdout = io.StringIO()
        fake_stdout.isatty = lambda: True  # type: ignore[method-assign]
        fake_stdin = io.StringIO()
        fake_stdin.isatty = lambda: False  # type: ignore[method-assign]

        console = Console(file=io.StringIO(), width=80, height=24, force_terminal=True)
        dash = ui_dashboard.RichLiveDownloadDashboard(console)
        dash.init_queue([f"https://example.com/{i}" for i in range(10)])
        dash.add_log("[INFO]", "Testing layout budget")

        with mock.patch("sys.stdout", fake_stdout), mock.patch("sys.stdin", fake_stdin):
            dash.start()
            self.assertTrue(dash._alt_screen)
            dash.refresh(force=True)
            dash.stop()

        out = fake_stdout.getvalue()
        self.assertIn("\033[?1049h", out)
        self.assertIn("\033[?2026h", out)
        self.assertIn("\033[?1049l", out)

        for w, h in ((80, 24), (120, 30), (65, 22)):
            c = Console(file=io.StringIO(), width=w, height=h, force_terminal=True)
            d = ui_dashboard.RichLiveDownloadDashboard(c)
            d.init_queue([f"Item {i}" for i in range(12)])
            for i in range(10):
                d.add_log("[INFO]", f"Entry {i}")
            with c.capture() as cap:
                c.print(d._build_screen())
            rendered_lines = len(cap.get().rstrip("\n").splitlines())
            self.assertLessEqual(rendered_lines, h + 1, f"Layout overflow at {w}x{h}: {rendered_lines} lines")

    def test_live_log_overlay_toggle_without_pausing(self):
        console = Console(file=io.StringIO(), width=80, height=24, force_terminal=True)
        dash = ui_dashboard.RichLiveDownloadDashboard(console)
        long_msg = "A very detailed error message " * 6
        dash.add_log("[FAIL]", long_msg.strip())

        dash._dispatch_key_token("l", raise_on_skip=False)
        self.assertTrue(dash._log_overlay_open)
        self.assertFalse(dash._paused)

        with console.capture() as cap:
            console.print(dash._build_screen())
        text = cap.get()
        self.assertIn("LIVE LOGS (FULL VIEW)", text)
        self.assertIn("Downloading continues", text)
        self.assertNotIn("A very detailed error message ...", text)

        dash._dispatch_key_token("\x1b", raise_on_skip=False)
        self.assertFalse(dash._log_overlay_open)


class TestHotkeysAndBannerUpdate(unittest.TestCase):
    def test_assign_menu_hotkey_always_single_char(self):
        seen = []
        for idx in range(1, 20):
            hk = core_constants.assign_menu_hotkey(idx)
            self.assertEqual(len(hk), 1, f"Hotkey for index {idx} must be 1 char, got {hk!r}")
            self.assertNotIn(hk, ("H", "Q", "W", "S", "K"))
            seen.append(hk)
        self.assertEqual(len(seen), len(set(seen)), "Hotkeys 1..19 must be unique")

    def test_banner_shows_update_notice(self):
        fake_upd = {"latest": "1.3.0", "current": "1.2.0", "command": "pip install --upgrade haustus"}
        with mock.patch("core.updater.get_available_update", return_value=fake_upd):
            panel = ui_theme.render_banner()
            c = Console(file=io.StringIO(), width=100, force_terminal=False)
            with c.capture() as cap:
                c.print(panel)
            out = cap.get()
        self.assertIn("[UPDATE]", out)
        self.assertIn("1.3.0", out)
        self.assertIn("pip install --upgrade haustus", out)


class TestDiagnosticsPublicFirstAndSpeed(unittest.TestCase):
    def test_classify_error_and_retryable_flags(self):
        code, _, retryable = core_resilience.classify_error("HTTP Error 429: Too Many Requests")
        self.assertEqual(code, "RATE_LIMITED_429")
        self.assertTrue(retryable)

        code, _, retryable = core_resilience.classify_error("Read timed out. (read timeout=30)")
        self.assertEqual(code, "NETWORK_TIMEOUT")
        self.assertTrue(retryable)

        code, _, retryable = core_resilience.classify_error("HTTP Error 503: Service Unavailable")
        self.assertEqual(code, "SERVER_5XX")
        self.assertTrue(retryable)

        code, _, retryable = core_resilience.classify_error("Sign in to confirm your age")
        self.assertEqual(code, "AUTH_REQUIRED")
        self.assertFalse(retryable)
        self.assertTrue(core_resilience.is_auth_fallback_trigger(code))

        code, _, retryable = core_resilience.classify_error("This video unavailable")
        self.assertEqual(code, "UNAVAILABLE_DELETED")
        self.assertFalse(retryable)

    def test_failed_reasons_roundtrip_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            reasons = {"https://example.com/v/1": {"code": "RATE_LIMITED_429", "detail": "Rate limited"}}
            core_archive.save_failed_reasons(tmp, reasons)
            loaded = core_archive.load_failed_reasons(tmp)
            self.assertEqual(loaded, reasons)
            core_archive.save_failed_reasons(tmp, {})
            self.assertEqual(core_archive.load_failed_reasons(tmp), {})

    def test_youtube_public_first_falls_back_to_cookies_silently(self):
        calls = []

        def fake_ydl_factory(opts):
            m = mock.MagicMock()
            m.__enter__.return_value = m
            has_cookie = bool(opts.get("cookiefile"))
            calls.append(has_cookie)
            if not has_cookie:
                m.download.return_value = 1
            else:
                m.download.return_value = 0
            return m

        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as tf:
            tf.write("# Netscape HTTP Cookie File\n")
            c_path = tf.name
        try:
            with mock.patch("yt_dlp.YoutubeDL", side_effect=fake_ydl_factory):
                ret, err = platforms_youtube._download_youtube_with_anon_fallback(
                    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    {"quiet": True},
                    "YouTube retry",
                    cookie_policy="public_first",
                    fallback_cookie_file=c_path,
                )
        finally:
            os.remove(c_path)

        self.assertEqual(ret, 0)
        self.assertEqual(err, "")
        self.assertEqual(calls, [False, True])

    def test_instagram_public_first_tries_anonymous_before_cookies(self):
        seen_cookies = []

        def fake_extract(url, opts):
            seen_cookies.append(bool(opts.get("cookiefile")))
            if not opts.get("cookiefile"):
                return {"id": "ABC123"}, True, ""
            return None, False, "Should not be called"

        fake_ydl = mock.MagicMock()
        fake_ydl.params = {"quiet": True}
        fake_ydl.cookiejar = None

        with mock.patch("platforms.instagram._try_ig_extract", side_effect=fake_extract):
            info, is_single = platforms_instagram.extract_instagram_info(
                "https://www.instagram.com/reel/ABC123/",
                fake_ydl,
                cookie_policy="public_first",
            )
        self.assertEqual(info, {"id": "ABC123"})
        self.assertTrue(is_single)
        self.assertEqual(seen_cookies, [False])

    def test_tikwm_timeout_and_circuit_breaker(self):
        platforms_tiktok.reset_tikwm_circuit()
        with mock.patch("requests.get", side_effect=TimeoutError("timeout")) as mock_get:
            self.assertIsNone(platforms_tiktok.fetch_tiktok_api_data("https://www.tiktok.com/@u/video/1"))
            self.assertEqual(mock_get.call_args.kwargs.get("timeout"), 6)
            self.assertIsNone(platforms_tiktok.fetch_tiktok_api_data("https://www.tiktok.com/@u/video/2"))
            # Third call should short-circuit without hitting requests.get.
            self.assertIsNone(platforms_tiktok.fetch_tiktok_api_data("https://www.tiktok.com/@u/video/3"))
            self.assertEqual(mock_get.call_count, 2)
        platforms_tiktok.reset_tikwm_circuit()

    def test_single_video_prefetch_cache_and_scoped_remote_components(self):
        sample_url = "https://www.instagram.com/reel/TEST999/"
        seen_opts = {}

        def fake_ydl(opts):
            seen_opts.update(opts)
            m = mock.MagicMock()
            m.__enter__.return_value = m
            m.extract_info.return_value = {"id": "TEST999", "title": "IG Reel", "formats": []}
            return m

        with mock.patch("yt_dlp.YoutubeDL", side_effect=fake_ydl):
            info = ui_quality._probe_single_media_info(sample_url, "instagram", None)

        self.assertIsNotNone(info)
        self.assertNotIn("remote_components", seen_opts)
        ui_quality._PREFETCHED_INFO_CACHE[sample_url] = info
        popped = ui_quality.pop_prefetched_info(sample_url)
        self.assertEqual(popped, info)
        self.assertIsNone(ui_quality.pop_prefetched_info(sample_url))


if __name__ == "__main__":
    unittest.main()
