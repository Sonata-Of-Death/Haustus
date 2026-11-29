# -*- coding: utf-8 -*-
import email.utils
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

# Add workspace root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.config import ConfigManager, get_sessions_dir
from core.engine import TokenBucketLimiter
from core.media import MediaMaestro
from core.resilience import AdaptiveNetworkManager, SessionCheckpointLedger


class TestHaustusV101Bugfixes(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_token_bucket_limiter_thread_safety(self):
        limiter = TokenBucketLimiter(rate=100.0, capacity=2.0)
        errors = []
        observed_tokens = []
        obs_lock = threading.Lock()

        def _worker():
            try:
                for _ in range(3):
                    limiter.acquire()
                    with obs_lock:
                        observed_tokens.append(limiter.tokens)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_worker) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        self.assertEqual(errors, [])
        self.assertEqual(len(observed_tokens), 18)
        self.assertLessEqual(limiter.tokens, limiter.capacity)

    def test_checkpoint_ledger_thread_safety_and_url_resume(self):
        chk_path = os.path.join(self.tmp_dir.name, "checkpoint.json")
        ledger = SessionCheckpointLedger(chk_path)
        urls = [f"https://example.com/video/{i}" for i in range(12)]
        ledger.initialize_batch(urls)

        errors = []

        def _complete(idx: int, u: str):
            try:
                ledger.mark_completed(f"id_{idx}", u)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_complete, args=(i, u)) for i, u in enumerate(urls)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        self.assertEqual(errors, [])

        reloaded = SessionCheckpointLedger(chk_path)
        reloaded.initialize_batch(urls)
        self.assertEqual(reloaded.get_pending_queue(), [])

    def test_parse_retry_after_rfc2822_date(self):
        mgr = AdaptiveNetworkManager()
        future_ts = time.time() + 30.0
        rfc_date = email.utils.formatdate(future_ts, usegmt=True)
        mock_resp = mock.MagicMock()
        mock_resp.headers = {"Retry-After": rfc_date}

        parsed = mgr._parse_retry_after(mock_resp)
        self.assertIsNotNone(parsed)
        self.assertIsInstance(parsed, float)
        self.assertGreaterEqual(parsed, 1.0)
        self.assertLessEqual(parsed, 60.0)

    def test_media_transcode_hardware_fallback_to_software(self):
        in_path = os.path.join(self.tmp_dir.name, "input.mp4")
        out_path = os.path.join(self.tmp_dir.name, "output.mp4")
        with open(in_path, "wb") as f:
            f.write(b"dummy_video")

        with mock.patch.object(MediaMaestro, "_detect_hardware_encoder", return_value="nvenc"):
            maestro = MediaMaestro(ffmpeg_bin="ffmpeg")

        def _fake_run(cmd, **kwargs):
            if "-c:v" in cmd and "hevc_nvenc" in cmd:
                return subprocess.CompletedProcess(cmd, 1, b"", b"nvenc failed")
            with open(out_path, "wb") as f:
                f.write(b"transcoded")
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        with mock.patch("core.media.subprocess.run", side_effect=_fake_run) as mock_run:
            ok = maestro.transcode_video(in_path, out_path)

        self.assertTrue(ok)
        self.assertEqual(mock_run.call_count, 2)
        for call in mock_run.call_args_list:
            cmd_arg = call.args[0]
            self.assertIn("-nostdin", cmd_arg)
            self.assertIn("timeout", call.kwargs)

    def test_media_normalize_timeout_returns_false(self):
        in_path = os.path.join(self.tmp_dir.name, "input.mp3")
        out_path = os.path.join(self.tmp_dir.name, "output.mp3")
        with open(in_path, "wb") as f:
            f.write(b"dummy_audio")

        with mock.patch.object(MediaMaestro, "_detect_hardware_encoder", return_value="software"):
            maestro = MediaMaestro(ffmpeg_bin="ffmpeg")

        with mock.patch(
            "core.media.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd=["ffmpeg"], timeout=300),
        ):
            ok = maestro.normalize_audio(in_path, out_path)

        self.assertFalse(ok)

    def test_config_cookie_dir_private_and_permissions(self):
        sessions_dir = os.path.abspath(get_sessions_dir())
        sys_tmp = os.path.abspath(tempfile.gettempdir())
        self.assertFalse(sessions_dir.startswith(sys_tmp))

        cfg = ConfigManager(os.path.join(self.tmp_dir.name, "cfg.json"))
        profile_name = "   "
        cfg.add_cookie_profile(
            "youtube",
            profile_name,
            "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2147483647\tSID\tval\n",
            set_as_default=True,
        )
        cookie_path = cfg.get_effective_cookie_file("youtube")
        self.assertIsNotNone(cookie_path)
        self.assertFalse(os.path.abspath(cookie_path).startswith(sys_tmp))
        self.assertTrue(os.path.isfile(cookie_path))

        if os.name == "posix":
            dir_mode = stat.S_IMODE(os.stat(os.path.dirname(cookie_path)).st_mode)
            file_mode = stat.S_IMODE(os.stat(cookie_path).st_mode)
            self.assertEqual(dir_mode, 0o700)
            self.assertEqual(file_mode, 0o600)

        cfg.delete_cookie_profile("youtube", profile_name)
        self.assertFalse(os.path.exists(cookie_path))


if __name__ == "__main__":
    unittest.main()
