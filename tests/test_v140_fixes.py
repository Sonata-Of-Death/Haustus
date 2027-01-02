# -*- coding: utf-8 -*-
"""Unit tests for v1.4.0 Pre-Flight, persistent settings, and platform bug fixes."""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import core.archive_store.media_io as media_io
import core.config as core_config
import core.ytdl_format as ytdl_format
import features.download_pipeline.worker as dl_worker
import features.single_download as single_download
import haustus
import platforms.base as platforms_base
import platforms.instagram as platforms_instagram
import platforms.youtube as platforms_youtube
import ui.quality as ui_quality
import ui.theme as ui_theme


class TestPreflightAndSizeEstimation(unittest.TestCase):
    def _sample_info(self) -> dict:
        return {
            "id": "b_dcbA51xis",
            "title": "Sample Track",
            "duration": 100.0,
            "formats": [
                {"format_id": "251", "vcodec": "none", "acodec": "opus", "asr": 48000, "filesize": 1_600_000},
                {"format_id": "136", "vcodec": "avc1", "acodec": "none", "height": 720, "filesize": 10_000_000},
                {"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080, "filesize": 25_000_000},
                {"format_id": "313", "vcodec": "vp9", "acodec": "none", "height": 2160, "filesize": 80_000_000},
            ],
        }

    def test_format_audio_quality_label(self):
        self.assertEqual(ui_quality.format_audio_quality_label("wav", "320"), "WAV (Lossless)")
        self.assertEqual(ui_quality.format_audio_quality_label("flac", "192"), "FLAC (Lossless)")
        self.assertEqual(ui_quality.format_audio_quality_label("mp3", "320"), "MP3 @ 320k")
        self.assertEqual(ui_quality.format_audio_quality_label("opus", "best"), "OPUS @ Best")

    def test_estimate_download_size_video_audio_and_clip(self):
        info = self._sample_info()
        # Video best = 80MB + 1.6MB
        self.assertEqual(ui_quality.estimate_download_size(info, "video", "best", "mp3", "192"), "~77.8 MB")
        # Video 1080p = 25MB + 1.6MB
        self.assertEqual(ui_quality.estimate_download_size(info, "video", "1080", "mp3", "192"), "~25.4 MB")
        # Video 720p clipped to half (00:00-00:50)
        self.assertEqual(
            ui_quality.estimate_download_size(info, "video", "720", "mp3", "192", clip_range="00:00-00:50"),
            "~5.5 MB",
        )
        # Audio WAV PCM = 48000 * 2 * 2 * 100 = 19,200,000 bytes (~18.3 MB)
        self.assertEqual(ui_quality.estimate_download_size(info, "audio", "best", "wav", "320"), "~18.3 MB")
        # Audio FLAC = ~58% of PCM
        self.assertEqual(ui_quality.estimate_download_size(info, "audio", "best", "flac", "320"), "~10.6 MB")
        # Audio MP3 320k = 320*1000/8*100 = 4,000,000 bytes (~3.8 MB)
        self.assertEqual(ui_quality.estimate_download_size(info, "audio", "best", "mp3", "320"), "~3.8 MB")
        # Audio Opus best native = 1,600,000 bytes (~1.5 MB)
        self.assertEqual(ui_quality.estimate_download_size(info, "audio", "best", "opus", "best"), "~1.5 MB")
        # Live stream or missing info
        self.assertEqual(ui_quality.estimate_download_size({"is_live": True}, "video", "best", "mp3", "192"), "Unknown")
        self.assertEqual(ui_quality.estimate_download_size(None, "video", "best", "mp3", "192"), "Unknown")

    def test_prompt_time_range_esc_preserves_existing_clip(self):
        with mock.patch("ui.quality.ask_input", return_value=None):
            self.assertEqual(ui_quality.prompt_time_range("00:10-00:30"), "00:10-00:30")
        with mock.patch("ui.quality.ask_input", return_value="clear"):
            self.assertIsNone(ui_quality.prompt_time_range("00:10-00:30"))

    def test_preflight_per_download_overrides_do_not_mutate_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            alt_dir = os.path.join(tmp, "one_off")
            os.makedirs(alt_dir, exist_ok=True)
            cfg = core_config.ConfigManager(os.path.join(tmp, "cfg.json"))
            cfg.set_default_video_quality("720")
            orig_dir = cfg.get_default_output_dir()
            info = self._sample_info()
            url = "https://youtu.be/b_dcbA51xis"
            ui_quality._PREFETCHED_INFO_CACHE[url] = info
            try:
                fake_stdin = io.StringIO()
                fake_stdin.isatty = lambda: True  # type: ignore[method-assign]
                # Sequence: toggle metadata, toggle subs, toggle chapters, cancel quality, change folder, start
                menu_choices = iter(["metadata", "subtitles", "chapters", "quality", "folder", "start"])
                captured_sizes: list[str] = []

                def fake_select_menu(**kwargs):
                    det_gen = kwargs.get("details_generator")
                    if det_gen and kwargs.get("items"):
                        panel = det_gen(kwargs["items"][0])
                        c = ui_theme.console
                        with c.capture() as cap:
                            c.print(panel)
                        captured_sizes.append(cap.get())
                    return next(menu_choices)

                with mock.patch.object(ui_quality, "config_mgr", cfg), \
                     mock.patch("sys.stdin", fake_stdin), \
                     mock.patch("ui.quality.clear_terminal"), \
                     mock.patch("ui.quality.select_menu", side_effect=fake_select_menu), \
                     mock.patch("ui.quality.choose_single_video_quality", return_value=None), \
                     mock.patch("ui.quality.resolve_output_dir", return_value=alt_dir) as mock_res_dir:
                    pf = ui_quality.run_preflight_screen(
                        target_label=url,
                        platform="youtube",
                        is_single=True,
                        single_url=url,
                        default_mode="audio",
                        initial_video_quality="720",
                        initial_audio_format="wav",
                        initial_audio_quality="320",
                    )

                self.assertIsNotNone(pf)
                assert pf is not None
                self.assertEqual(pf["output_dir"], alt_dir)
                self.assertEqual(pf["mode"], "audio")
                self.assertEqual(pf["audio_format"], "wav")
                self.assertEqual(pf["video_quality"], "720")
                self.assertFalse(pf["embed_metadata"])
                self.assertTrue(pf["subtitles"])
                self.assertTrue(pf["split_chapters"])
                mock_res_dir.assert_called_once_with(prompt_override=True, save_prompt=False)
                # Global config untouched
                self.assertEqual(cfg.get_default_output_dir(), orig_dir)
                self.assertTrue(cfg.get_default_embed_metadata())
                # Est. Size rendered with WAV lossless estimate
                self.assertTrue(any("Est. Size" in s and "~18.3 MB" in s for s in captured_sizes))
                self.assertTrue(any("WAV (Lossless)" in s for s in captured_sizes))
            finally:
                ui_quality.pop_prefetched_info(url)

    def test_single_download_forwards_initial_and_override_quality(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core_config.ConfigManager(os.path.join(tmp, "cfg.json"))
            cfg.set_default_mode(None)
            pf_result = {
                "output_dir": tmp,
                "mode": "video",
                "video_quality": "1080",
                "audio_format": "mp3",
                "audio_quality": "192",
                "embed_metadata": True,
                "clip_range": None,
                "subtitles": False,
                "split_chapters": False,
                "normalize": False,
                "sponsorblock": None,
                "filename_template": None,
                "organize_mode": "by_platform_and_creator",
            }
            with mock.patch.object(single_download, "config_mgr", cfg), \
                 mock.patch.object(single_download, "clear_terminal"), \
                 mock.patch.object(single_download, "ask_input", return_value="https://youtu.be/b_dcbA51xis"), \
                 mock.patch.object(single_download, "choose_single_video_quality", return_value=("video", "720", "mp3", "192")), \
                 mock.patch.object(single_download, "run_preflight_screen", return_value=pf_result) as mock_pf, \
                 mock.patch.object(single_download, "download_urls") as mock_dl, \
                 mock.patch.object(single_download, "pause_prompt"):
                single_download.run_single_video_menu()

            self.assertEqual(mock_pf.call_args.kwargs["initial_video_quality"], "720")
            self.assertEqual(mock_dl.call_args.kwargs["video_quality"], "1080")
            self.assertEqual(mock_dl.call_args.kwargs["organize_mode"], "by_platform_and_creator")


class TestPersistentConfigAndSettings(unittest.TestCase):
    def test_default_config_uses_state_dir_and_migrates_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_cfg = os.path.join(tmp, "state", "config.json")
            legacy_cwd = os.path.join(tmp, "cwd")
            os.makedirs(legacy_cwd, exist_ok=True)
            legacy_file = os.path.join(legacy_cwd, "config.json")
            with open(legacy_file, "w", encoding="utf-8") as f:
                json.dump({"default_video_quality": "1440", "default_workers": 3}, f)

            old_cwd = os.getcwd()
            os.chdir(legacy_cwd)
            try:
                with mock.patch.object(core_config, "get_default_config_path", return_value=state_cfg):
                    cfg = core_config.ConfigManager()
            finally:
                os.chdir(old_cwd)

            self.assertEqual(cfg.config_path, os.path.abspath(state_cfg))
            self.assertTrue(os.path.isfile(state_cfg))
            self.assertEqual(cfg.get_default_video_quality(), "1440")
            self.assertEqual(cfg.get_default_workers(), 3)

    def test_readonly_load_does_not_create_state_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_cfg = os.path.join(tmp, "state", "config.json")
            empty_cwd = os.path.join(tmp, "empty_cwd")
            os.makedirs(empty_cwd, exist_ok=True)
            old_cwd = os.getcwd()
            os.chdir(empty_cwd)
            try:
                with mock.patch.object(core_config, "get_default_config_path", return_value=state_cfg):
                    cfg = core_config.ConfigManager()
            finally:
                os.chdir(old_cwd)
            self.assertIsNone(cfg.get_default_mode())
            self.assertFalse(os.path.exists(state_cfg))

    def test_migration_after_running_from_other_folder_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_cfg = os.path.join(tmp, "state", "config.json")
            cwd_old = os.path.join(tmp, "cwd_old")
            cwd_other = os.path.join(tmp, "cwd_other")
            out_dir = os.path.join(tmp, "downloads")
            os.makedirs(cwd_old, exist_ok=True)
            os.makedirs(cwd_other, exist_ok=True)
            legacy_data = {
                "default_output_dir": out_dir,
                "output_dirs": [out_dir],
                "default_mode": "audio",
                "default_speed_limit": "5M",
                "cookies": {
                    "instagram": {
                        "profiles": [{"name": "acct", "data": "sessionid=abc123"}],
                        "default": "acct",
                    }
                },
            }
            with open(os.path.join(cwd_old, "config.json"), "w", encoding="utf-8") as f:
                json.dump(legacy_data, f)

            old_cwd = os.getcwd()
            try:
                os.chdir(cwd_other)
                with mock.patch.object(core_config, "get_default_config_path", return_value=state_cfg):
                    cfg_first = core_config.ConfigManager()
                self.assertFalse(os.path.exists(state_cfg))
                self.assertIsNone(cfg_first.get_default_mode())

                os.chdir(cwd_old)
                with mock.patch.object(core_config, "get_default_config_path", return_value=state_cfg):
                    cfg_migrated = core_config.ConfigManager()
                self.assertTrue(os.path.isfile(state_cfg))
                self.assertEqual(cfg_migrated.get_default_mode(), "audio")
                self.assertEqual(cfg_migrated.get_default_speed_limit(), "5M")
                self.assertEqual(cfg_migrated.get_default_output_dir(), os.path.abspath(out_dir))
                self.assertEqual(len(cfg_migrated.get_cookie_profiles("instagram")), 1)

                os.chdir(cwd_other)
                with mock.patch.object(core_config, "get_default_config_path", return_value=state_cfg):
                    cfg_after = core_config.ConfigManager()
                self.assertEqual(cfg_after.get_default_mode(), "audio")
                self.assertEqual(len(cfg_after.get_cookie_profiles("instagram")), 1)
            finally:
                os.chdir(old_cwd)

    def test_migration_over_existing_untouched_default_state_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_cfg = os.path.join(tmp, "state", "config.json")
            os.makedirs(os.path.dirname(state_cfg), exist_ok=True)
            defaults = core_config.ConfigManager(os.path.join(tmp, "tmp_defaults.json"))._default_state()
            with open(state_cfg, "w", encoding="utf-8") as f:
                json.dump(defaults, f)

            cwd_old = os.path.join(tmp, "cwd_old")
            os.makedirs(cwd_old, exist_ok=True)
            with open(os.path.join(cwd_old, "config.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "default_mode": "audio",
                        "default_speed_limit": "7M",
                        "cookies": {
                            "instagram": {
                                "profiles": [{"name": "legacy_ig", "data": "sessionid=xyz"}],
                                "default": "legacy_ig",
                            }
                        },
                    },
                    f,
                )

            old_cwd = os.getcwd()
            os.chdir(cwd_old)
            try:
                with mock.patch.object(core_config, "get_default_config_path", return_value=state_cfg):
                    cfg = core_config.ConfigManager()
            finally:
                os.chdir(old_cwd)

            self.assertEqual(cfg.get_default_mode(), "audio")
            self.assertEqual(cfg.get_default_speed_limit(), "7M")
            self.assertEqual(len(cfg.get_cookie_profiles("instagram")), 1)

    def test_migration_never_overwrites_modified_state_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_cfg = os.path.join(tmp, "state", "config.json")
            os.makedirs(os.path.dirname(state_cfg), exist_ok=True)
            with open(state_cfg, "w", encoding="utf-8") as f:
                json.dump({"default_mode": "video", "default_speed_limit": "2M"}, f)

            cwd_old = os.path.join(tmp, "cwd_old")
            os.makedirs(cwd_old, exist_ok=True)
            with open(os.path.join(cwd_old, "config.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "default_mode": "audio",
                        "default_speed_limit": "9M",
                        "cookies": {
                            "instagram": {
                                "profiles": [{"name": "legacy_ig", "data": "sessionid=xyz"}],
                                "default": "legacy_ig",
                            }
                        },
                    },
                    f,
                )

            old_cwd = os.getcwd()
            os.chdir(cwd_old)
            try:
                with mock.patch.object(core_config, "get_default_config_path", return_value=state_cfg):
                    cfg = core_config.ConfigManager()
            finally:
                os.chdir(old_cwd)

            self.assertEqual(cfg.get_default_mode(), "video")
            self.assertEqual(cfg.get_default_speed_limit(), "2M")
            self.assertEqual(len(cfg.get_cookie_profiles("instagram")), 0)

    def test_cli_speed_limit_does_not_mutate_config_and_respects_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core_config.ConfigManager(os.path.join(tmp, "cfg.json"))
            cfg.set_default_mode("audio")
            cfg.set_default_audio_format("flac")
            cfg.set_default_audio_quality("best")
            cfg.set_default_speed_limit(None)
            with mock.patch.object(haustus, "config_mgr", cfg), \
                 mock.patch.object(sys, "argv", ["haustus.py", "--speed-limit", "3M", "https://youtu.be/b_dcbA51xis"]), \
                 mock.patch("features.downloader.download_urls") as mock_dl:
                haustus.main()

            self.assertIsNone(cfg.get_default_speed_limit())
            kwargs = mock_dl.call_args.kwargs
            self.assertEqual(kwargs["mode"], "audio")
            self.assertEqual(kwargs["audio_format"], "flac")
            self.assertEqual(kwargs["speed_limit"], "3M")

    def test_build_ydl_options_stores_subtitle_pps_and_speed_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core_config.ConfigManager(os.path.join(tmp, "cfg.json"))
            cfg.set_default_speed_limit("10M")
            with mock.patch.object(dl_worker, "config_mgr", cfg):
                opts, _ = dl_worker.build_ydl_options(
                    cleaned_urls=["https://youtu.be/b_dcbA51xis"],
                    abs_output_dir=tmp,
                    initial_plat="youtube",
                    organize_mode="flat",
                    mode="video",
                    video_quality="1080",
                    audio_format="mp3",
                    audio_quality="192",
                    embed_metadata=True,
                    sponsorblock="sponsors_only",
                    clip_range=None,
                    subtitles=True,
                    smart_filters=None,
                    proxy=None,
                    use_aria2=False,
                    cookie_file=None,
                    browser=None,
                    ydl_logger=mock.MagicMock(),
                    progress_hook=lambda d: None,
                    postprocessor_hook=lambda d: None,
                    finished_collector=lambda d: None,
                    verbose=False,
                    split_chapters=True,
                    speed_limit="2M",
                )
            self.assertEqual(opts["_subtitle_pps"], [{"key": "FFmpegEmbedSubtitle"}])
            self.assertEqual(opts["ratelimit"], 2 * 1024 * 1024)
            merged = ytdl_format.merge_extra_postprocessors([], opts)
            keys = [p["key"] for p in merged]
            self.assertIn("SponsorBlock", keys)
            self.assertIn("FFmpegSplitChapters", keys)
            self.assertIn("FFmpegEmbedSubtitle", keys)


class TestPlatformAndMediaBugfixes(unittest.TestCase):
    def test_resolve_creator_target_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            flat = platforms_base.resolve_creator_target_dir(tmp, "Creator", {"_organize_mode": "flat"})
            self.assertEqual(flat, tmp)
            nested = platforms_base.resolve_creator_target_dir(
                tmp, "My Creator!", {"_organize_mode": "by_platform_and_creator"}
            )
            self.assertTrue(os.path.isdir(nested))
            self.assertEqual(os.path.basename(nested), "My Creator!")

    def test_youtube_preserves_subtitle_embed_postprocessor(self):
        mock_ydl = mock.MagicMock()
        mock_ydl.extract_info.return_value = {"id": "vid1", "title": "T", "uploader": "U"}
        mock_ydl.params = {
            "_embed_metadata": False,
            "_subtitle_pps": [{"key": "FFmpegEmbedSubtitle"}],
            "_sponsorblock_pps": [{"key": "SponsorBlock", "categories": ["sponsor"]}],
            "_split_chapters_pps": [{"key": "FFmpegSplitChapters", "force_keyframes": False}],
        }
        mock_ydl.cookiejar = None
        seen_opts: dict = {}

        def fake_dl(url, sub_opts, *args, **kwargs):
            seen_opts.update(sub_opts)
            return (0, "")

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("platforms.youtube._download_youtube_with_anon_fallback", side_effect=fake_dl), \
                 mock.patch("platforms.youtube.check_disk_presence", return_value=True):
                platforms_youtube.process_youtube_url(
                    "https://youtu.be/vid1", tmp, mock_ydl, os.path.join(tmp, "h.txt"), set()
                )
        keys = [p["key"] for p in seen_opts.get("postprocessors", [])]
        self.assertIn("FFmpegEmbedSubtitle", keys)
        self.assertIn("SponsorBlock", keys)
        self.assertIn("FFmpegSplitChapters", keys)

    def test_instagram_carousel_respects_embed_metadata_false(self):
        mock_ydl = mock.MagicMock()
        mock_ydl.params = {"_embed_metadata": False}
        mock_ydl.cookiejar = None
        info = {
            "id": "CAR1",
            "uploader": "creator",
            "entries": [{"id": "c1", "formats": [{"vcodec": "h264", "ext": "mp4"}]}],
        }
        seen_opts: dict = {}

        def fake_ydl(opts):
            seen_opts.update(opts)
            m = mock.MagicMock()
            m.__enter__.return_value = m
            return m

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("yt_dlp.YoutubeDL", side_effect=fake_ydl), \
                 mock.patch("platforms.instagram.check_disk_presence", return_value=True):
                platforms_instagram.process_instagram_post(
                    info, tmp, mock_ydl, mock.MagicMock(), os.path.join(tmp, "h.txt"), set(), mode="video"
                )
        self.assertNotIn("writethumbnail", seen_opts)
        self.assertNotIn("postprocessors", seen_opts)

    def test_download_file_scopes_tiktok_referer(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "out.bin")
            mock_resp = mock.MagicMock()
            mock_resp.status_code = 200
            mock_resp.headers = {"Content-Length": "3"}
            mock_resp.iter_content.return_value = [b"abc"]
            sess = mock.MagicMock()
            sess.get.return_value = mock_resp

            media_io.download_file("https://example.com/file.mp4", dest, sess, speed_limit_bytes=0)
            self.assertNotIn("Referer", sess.get.call_args.kwargs["headers"])

            media_io.download_file("https://www.tiktok.com/media.mp4", dest, sess, speed_limit_bytes=0)
            self.assertEqual(sess.get.call_args.kwargs["headers"]["Referer"], "https://www.tiktok.com/")

    def test_tag_audio_metadata_dispatches_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = os.path.join(tmp, "sample.wav")
            with open(wav_path, "wb") as f:
                f.write(b"RIFF")
            with mock.patch("core.archive_store.media_io._tag_wav") as mock_wav:
                media_io.tag_audio_metadata(wav_path, title="T", artist="A")
                mock_wav.assert_called_once()

    def test_posix_get_key_bare_esc_does_not_block(self):
        if sys.platform == "win32":
            return
        fake_stdin = mock.MagicMock()
        fake_stdin.fileno.return_value = 0
        fake_stdin.read.return_value = "\x1b"
        with mock.patch("sys.stdin", fake_stdin), \
             mock.patch("select.select", return_value=([], [], [])), \
             mock.patch("termios.tcgetattr", return_value=[]), \
             mock.patch("termios.tcsetattr"), \
             mock.patch("tty.setraw"):
            self.assertEqual(ui_theme.get_key(), "esc")


class TestWavRf64AndMergeProgress(unittest.TestCase):
    def test_wav_rf64_postprocessor_args_and_skip_embed_thumbnail(self):
        wav_opts: dict = {}
        ytdl_format.apply_wav_rf64_args(wav_opts, "audio", "wav")
        self.assertEqual(wav_opts["postprocessor_args"]["extractaudio+ffmpeg_o"], ["-rf64", "auto"])
        self.assertEqual(wav_opts["postprocessor_args"]["metadata+ffmpeg_o"], ["-rf64", "auto"])
        self.assertEqual(wav_opts["postprocessor_args"]["splitchapters+ffmpeg_o"], ["-rf64", "auto"])

        mp3_opts: dict = {}
        ytdl_format.apply_wav_rf64_args(mp3_opts, "audio", "mp3")
        self.assertNotIn("postprocessor_args", mp3_opts)

        vid_opts: dict = {}
        ytdl_format.apply_wav_rf64_args(vid_opts, "video", "wav")
        self.assertNotIn("postprocessor_args", vid_opts)

        _, wav_pps = ytdl_format.get_ydl_format(mode="audio", audio_format="wav", audio_quality="best", embed_metadata=True)
        wav_keys = [p["key"] for p in wav_pps]
        self.assertIn("FFmpegExtractAudio", wav_keys)
        self.assertIn("FFmpegMetadata", wav_keys)
        self.assertNotIn("EmbedThumbnail", wav_keys)
        self.assertNotIn("FFmpegThumbnailsConvertor", wav_keys)

        from core.media import MediaMaestro

        maestro = MediaMaestro(lazy=True)
        self.assertEqual(maestro._audio_codec_args("wav"), ["-c:a", "pcm_s16le", "-rf64", "auto"])

    def test_parse_ffmpeg_duration_and_progress_8_hours(self):
        from ui.live_dashboard import ffmpeg_progress

        dur = ffmpeg_progress.parse_ffmpeg_duration_line("  Duration: 08:00:00.00, start: 0.000000, bitrate: 128 kb/s")
        self.assertEqual(dur, 28800.0)
        assert dur is not None
        parsed = ffmpeg_progress.parse_ffmpeg_progress_line("size=2048kB time=02:00:00.00 bitrate=1024kbits/s speed=40.0x", dur)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        pct, spd_x, eta = parsed
        self.assertAlmostEqual(pct, 25.0, places=1)
        self.assertAlmostEqual(spd_x or 0.0, 40.0, places=1)
        self.assertAlmostEqual(eta or 0.0, 540.0, places=1)
        self.assertEqual(ffmpeg_progress.resolve_ffmpeg_action_label("FFmpegExtractAudioPP"), "Converting")
        self.assertEqual(ffmpeg_progress.resolve_ffmpeg_action_label("FFmpegMergerPP"), "Merging")

    def test_dashboard_merge_progress_single_vs_batch_and_parallel(self):
        import re

        from rich.console import Console

        from ui.live_dashboard import RichLiveDownloadDashboard

        # Single item: both main top bar AND side CURRENT bar follow merge_percent
        c_single = Console(file=io.StringIO(), width=100, height=28, force_terminal=True)
        d_single = RichLiveDownloadDashboard(c_single)
        d_single.init_queue(["https://youtu.be/long8h"])
        d_single.start_item(1, title="Long 8h Audio", platform="YouTube", mode="AUDIO", quality="WAV")
        d_single.hook({"status": "finished"})
        d_single.update_merge_progress(45.0, "Converting 32.0x", "01:12", "Converting")
        with c_single.capture() as cap:
            c_single.print(d_single._build_screen())
        txt_single = re.sub(r"\x1b\[[0-9;]*m", "", cap.get())
        self.assertIn("CONVERTING   1 of 1   45%", txt_single)
        self.assertIn("45.0%", txt_single)

        # Multi-item batch: side bar shows 45.0% merge, top BATCH bar stays at 25% (1.0 / 4)
        c_batch = Console(file=io.StringIO(), width=100, height=28, force_terminal=True)
        d_batch = RichLiveDownloadDashboard(c_batch)
        d_batch.init_queue([f"https://youtu.be/v{i}" for i in range(4)])
        d_batch.set_batch(current=1, total=4)
        d_batch.start_item(1, title="Item 1", platform="YouTube", mode="VIDEO", quality="1080")
        d_batch.hook({"status": "finished"})
        d_batch.update_merge_progress(45.0, "Merging 12.0x", "00:10", "Merging")
        with c_batch.capture() as cap:
            c_batch.print(d_batch._build_screen())
        txt_batch = re.sub(r"\x1b\[[0-9;]*m", "", cap.get())
        self.assertIn("BATCH   1 of 4   25%", txt_batch)
        self.assertIn("45.0%", txt_batch)

        # Parallel mode: slot bar shows 40.0% merge while top BATCH keeps slot at 100% downloaded (25%)
        c_par = Console(file=io.StringIO(), width=110, height=28, force_terminal=True)
        d_par = RichLiveDownloadDashboard(c_par)
        d_par.set_worker_count(2)
        d_par.init_queue([f"https://youtu.be/p{i}" for i in range(4)])
        d_par.start_slot(1, 1, title="Par Item 1", platform="YouTube", mode="VIDEO", quality="1080")
        d_par.update_slot_progress(1, {"status": "finished"})
        d_par.update_slot_merge_progress(1, 40.0, "Merging 20.0x", "00:05", "Merging")
        with c_par.capture() as cap:
            c_par.print(d_par._build_screen())
        txt_par = re.sub(r"\x1b\[[0-9;]*m", "", cap.get())
        self.assertIn("BATCH   1 of 4   25%", txt_par)
        self.assertIn("40.0%", txt_par)


class TestDoctorBundleAndAlwaysOnLogging(unittest.TestCase):
    def test_sanitize_config_for_report_strips_cookies_and_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core_config.ConfigManager(os.path.join(tmp, "cfg.json"))
            cfg.set_default_video_quality("1080")
            cfg.add_cookie_profile("youtube", "@tester", "SAPISID=SUPER_SECRET_COOKIE_12345\n", set_as_default=True)
            cfg.data["proxy_note"] = "http://admin:TOP_SECRET_PW@127.0.0.1:8888"

            import core.doctor as core_doctor

            sanitized = core_doctor.sanitize_config_for_report(cfg)
            blob = json.dumps(sanitized)
            self.assertNotIn("SUPER_SECRET_COOKIE_12345", blob)
            self.assertNotIn("TOP_SECRET_PW", blob)
            self.assertEqual(sanitized["default_video_quality"], "1080")
            yt_profs = sanitized["cookies"]["youtube"]["profiles"]
            self.assertEqual(yt_profs[0]["name"], "@tester")
            self.assertIn("[REDACTED", yt_profs[0]["data"])

    def test_export_doctor_bundle_creates_valid_sanitized_zip(self):
        import zipfile

        import core.archive as core_archive
        import core.doctor as core_doctor

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "downloads")
            log_dir = os.path.join(tmp, "logs")
            os.makedirs(out_dir, exist_ok=True)
            os.makedirs(log_dir, exist_ok=True)
            cfg = core_config.ConfigManager(os.path.join(tmp, "cfg.json"))
            cfg.set_default_output_dir(out_dir)
            cfg.add_cookie_profile("instagram", "@user", "sessionid=COOKIE_SECRET_999\n", set_as_default=True)
            core_archive.save_failed_reasons(
                out_dir,
                {"https://example.com/v?token=1": {"code": "RATE_LIMITED_429", "detail": "sessionid=FAIL_SECRET_888"}},
            )
            log_file = os.path.join(log_dir, "haustus.log")
            with open(log_file, "w", encoding="utf-8") as f:
                f.write("2026-12-29 [WARNING] haustus.downloader: Download failed sessionid=LOG_SECRET_777\n")

            with mock.patch("core.config._get_private_state_dir", return_value=log_dir):
                zip_path, diag = core_doctor.export_doctor_bundle(cfg, output_path=tmp)

            self.assertTrue(os.path.isfile(zip_path))
            self.assertTrue(zip_path.endswith(".zip"))
            self.assertIn("os", diag)
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("diagnostics.json", names)
                self.assertIn("config_sanitized.json", names)
                self.assertIn("summary.txt", names)
                self.assertIn("logs/haustus.log", names)
                self.assertIn("failed_reasons.json", names)
                for member in names:
                    content = zf.read(member).decode("utf-8", errors="ignore")
                    self.assertNotIn("COOKIE_SECRET_999", content)
                    self.assertNotIn("FAIL_SECRET_888", content)
                    self.assertNotIn("LOG_SECRET_777", content)

    def test_configure_logging_records_info_and_warnings_by_default(self):
        import logging

        import core.logging_utils as core_logging

        with tempfile.TemporaryDirectory() as tmp:
            log_dir = os.path.join(tmp, "logs")
            os.makedirs(log_dir, exist_ok=True)
            root_logger = logging.getLogger("haustus")
            for h in list(root_logger.handlers):
                root_logger.removeHandler(h)
                try:
                    h.close()
                except OSError:
                    pass
            try:
                with mock.patch("core.config._get_private_state_dir", return_value=log_dir), \
                     mock.patch.dict(os.environ, {"HAUSTUS_DEBUG": ""}, clear=False):
                    lgr = core_logging.configure_logging(debug=False)
                    self.assertEqual(lgr.level, logging.INFO)
                    core_logging.get_logger("test").info("Always-on startup event")
                    core_logging.get_logger("test").warning("Always-on warning event")
                    core_logging.flush_logging()
                with open(os.path.join(log_dir, "haustus.log"), "r", encoding="utf-8") as f:
                    text = f.read()
                self.assertIn("Always-on startup event", text)
                self.assertIn("Always-on warning event", text)
            finally:
                for h in list(root_logger.handlers):
                    root_logger.removeHandler(h)
                    try:
                        h.close()
                    except OSError:
                        pass


class TestDuplicateCookieJarSafety(unittest.TestCase):
    def _build_duplicate_cookie_session(self, tmp: str):
        import requests

        from core.cookies import load_cookie_jar

        cookie_path = os.path.join(tmp, "dup_cookies.txt")
        lines = [
            "# Netscape HTTP Cookie File",
            ".threads.net\tTRUE\t/\tTRUE\t2147483647\tds_user_id\t999000111",
            ".threads.net\tTRUE\t/\tTRUE\t2147483647\tcsrftoken\tthreads_csrf_tok",
            ".instagram.com\tTRUE\t/api/\tTRUE\t2147483647\tds_user_id\t222333444",
            ".instagram.com\tTRUE\t/\tTRUE\t2147483647\tds_user_id\t555666777",
            "www.instagram.com\tFALSE\t/\tTRUE\t2147483647\tcsrftoken\tig_csrf_root",
            ".instagram.com\tTRUE\t/accounts/\tTRUE\t2147483647\tcsrftoken\tig_csrf_sub",
            ".instagram.com\tTRUE\t/\tTRUE\t2147483647\tsessionid\tig_session_dummy",
        ]
        with open(cookie_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        cj = load_cookie_jar(cookie_path)
        self.assertIsNotNone(cj)
        assert cj is not None
        session = requests.Session()
        session.cookies.update(cj)
        return session

    def test_get_cookie_value_resolves_duplicate_domains_without_conflict(self):
        from requests.cookies import CookieConflictError

        from core.cookies import get_cookie_value

        with tempfile.TemporaryDirectory() as tmp:
            with self._build_duplicate_cookie_session(tmp) as session:
                with self.assertRaises(CookieConflictError):
                    session.cookies.get("ds_user_id")
                self.assertEqual(
                    get_cookie_value(session.cookies, "ds_user_id", "instagram.com"),
                    "555666777",
                )
                self.assertEqual(
                    get_cookie_value(session.cookies, "csrftoken", "instagram.com"),
                    "ig_csrf_root",
                )
                self.assertEqual(
                    get_cookie_value(session.cookies, "ds_user_id", "threads.net"),
                    "999000111",
                )
                self.assertIsNone(get_cookie_value(session.cookies, "nonexistent", "instagram.com"))
                self.assertEqual(get_cookie_value({"ds_user_id": "dict_uid"}, "ds_user_id"), "dict_uid")
                self.assertIsNone(get_cookie_value(None, "ds_user_id"))

    def test_instagram_reposts_saved_and_stories_headers_handle_duplicate_cookies(self):
        from platforms import instagram as platforms_ig
        from platforms import instagram_stories as platforms_igs

        with tempfile.TemporaryDirectory() as tmp:
            with self._build_duplicate_cookie_session(tmp) as session:
                headers = platforms_igs._ig_api_headers(session)
                self.assertEqual(headers.get("X-CSRFToken"), "ig_csrf_root")

                fake_resp = mock.MagicMock(status_code=200)
                fake_resp.json.return_value = {
                    "items": [{"media": {"code": "DUPCODE123"}}],
                    "more_available": False,
                }
                with mock.patch.object(session, "get", return_value=fake_resp) as mock_get:
                    reposts = platforms_ig.fetch_instagram_reposted_posts_urls(session)
                self.assertEqual(reposts, ["https://www.instagram.com/p/DUPCODE123/"])
                self.assertIn("/555666777/reposts/", mock_get.call_args.args[0])
                self.assertEqual(mock_get.call_args.kwargs["headers"].get("X-CSRFToken"), "ig_csrf_root")

                with mock.patch.object(session, "get", return_value=fake_resp) as mock_saved_get:
                    saved = platforms_ig.fetch_instagram_saved_posts_urls(session)
                self.assertEqual(saved, ["https://www.instagram.com/p/DUPCODE123/"])
                self.assertEqual(mock_saved_get.call_args.kwargs["headers"].get("X-CSRFToken"), "ig_csrf_root")

    def test_split_chapters_paths_route_to_target_output_dir(self):
        import yt_dlp

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "chapter_out")
            os.makedirs(out_dir, exist_ok=True)
            cfg = core_config.ConfigManager(os.path.join(tmp, "cfg.json"))
            with mock.patch.object(dl_worker, "config_mgr", cfg):
                opts, _ = dl_worker.build_ydl_options(
                    cleaned_urls=["https://youtu.be/b_dcbA51xis"],
                    abs_output_dir=out_dir,
                    initial_plat="youtube",
                    organize_mode="flat",
                    mode="video",
                    video_quality="best",
                    audio_format="mp3",
                    audio_quality="192",
                    embed_metadata=True,
                    sponsorblock=None,
                    clip_range=None,
                    subtitles=False,
                    smart_filters=None,
                    proxy=None,
                    use_aria2=False,
                    cookie_file=None,
                    browser=None,
                    ydl_logger=mock.MagicMock(),
                    progress_hook=lambda d: None,
                    postprocessor_hook=lambda d: None,
                    finished_collector=lambda d: None,
                    verbose=False,
                    split_chapters=True,
                )
            self.assertEqual(opts["paths"]["chapter"], out_dir)
            self.assertEqual(opts["paths"]["home"], out_dir)
            with yt_dlp.YoutubeDL(opts) as ydl:
                pp = yt_dlp.postprocessor.FFmpegSplitChaptersPP(ydl)
                dest = pp._prepare_filename(
                    1,
                    {"start_time": 0, "end_time": 2, "title": "Intro"},
                    {"title": "Demo", "id": "abc", "ext": "mp4"},
                )
            self.assertEqual(os.path.dirname(os.path.abspath(dest)), os.path.abspath(out_dir))


class TestTuiResizeNoDuplication(unittest.TestCase):
    def test_clamp_rendered_frame_prevents_vertical_overflow(self):
        raw = "\n".join(f"line-{i}" for i in range(40)) + "\n\n"
        clamped, count = ui_theme.clamp_rendered_frame(raw, 12)
        self.assertEqual(count, 12)
        self.assertFalse(clamped.endswith("\n"))
        self.assertTrue(clamped.endswith("\033[0m"))
        self.assertEqual(len(clamped.splitlines()), 12)

        short, short_count = ui_theme.clamp_rendered_frame("a\nb\n", 10)
        self.assertEqual(short, "a\nb")
        self.assertEqual(short_count, 2)

        empty, empty_count = ui_theme.clamp_rendered_frame("\n\n", 10)
        self.assertEqual(empty, "")
        self.assertEqual(empty_count, 0)

    def test_select_menu_fullscreen_uses_alt_screen_and_redraws_on_resize(self):
        import ui.components as ui_components

        items = [
            ui_components.MenuItem("1", "Option One", "First", value="one"),
            ui_components.MenuItem("2", "Option Two", "Second", value="two"),
        ]
        buf = io.StringIO()
        buf.isatty = lambda: True  # type: ignore[method-assign]
        fake_in = io.StringIO()
        fake_in.isatty = lambda: True  # type: ignore[method-assign]
        sizes = iter([(100, 30), (100, 30), (70, 20), (70, 20)])
        waits = iter(["resize", "enter"])

        with mock.patch("sys.stdout", buf), \
             mock.patch("sys.stdin", fake_in), \
             mock.patch("ui.components.get_terminal_size_tuple", side_effect=lambda: next(sizes, (70, 20))), \
             mock.patch("ui.components._wait_key_or_resize", side_effect=waits):
            picked = ui_components.select_menu("TEST", items, breadcrumb="Test", fullscreen=True)

        self.assertEqual(picked, "one")
        out = buf.getvalue()
        self.assertIn("\033[?1049h", out)
        self.assertIn("\033[?1049l", out)
        self.assertIn("\033[?2026h", out)
        self.assertIn("\033[?2026l", out)
        self.assertGreaterEqual(out.count("\033[2J\033[H"), 2)

    def test_select_menu_scrolls_long_menu_within_short_terminal(self):
        import ui.components as ui_components

        items = [
            ui_components.MenuItem(str(i), f"Action {i}", f"Desc {i}", group="GROUP A" if i <= 8 else "GROUP B", value=i)
            for i in range(1, 17)
        ]
        buf = io.StringIO()
        buf.isatty = lambda: True  # type: ignore[method-assign]
        fake_in = io.StringIO()
        fake_in.isatty = lambda: True  # type: ignore[method-assign]

        with mock.patch("sys.stdout", buf), \
             mock.patch("sys.stdin", fake_in), \
             mock.patch("ui.components.get_terminal_size_tuple", return_value=(100, 18)), \
             mock.patch("ui.components._wait_key_or_resize", side_effect=["end", "enter"]):
            picked = ui_components.select_menu(
                "MAIN",
                items,
                breadcrumb="Main Menu",
                banner=lambda: "BANNER\nLINE2\nLINE3\nLINE4\nLINE5\nLINE6",
            )

        self.assertEqual(picked, 16)
        out = buf.getvalue()
        self.assertIn("v more below", out)
        self.assertIn("^ more above", out)

    def test_live_dashboard_clamps_frame_and_clears_on_resize(self):
        from rich.console import Console

        from ui.live_dashboard import RichLiveDownloadDashboard

        buf = io.StringIO()
        buf.isatty = lambda: True  # type: ignore[method-assign]
        c = Console(file=buf, width=90, height=18, force_terminal=True)
        dash = RichLiveDownloadDashboard(c)
        dash.init_queue([f"https://youtu.be/v{i}" for i in range(8)])
        dash.start_item(1, title="Test Video", platform="YouTube", mode="VIDEO", quality="1080")
        dash._alt_screen = True

        with mock.patch("sys.stdout", buf), \
             mock.patch("ui.live_dashboard.controller.get_terminal_size_tuple", return_value=(90, 18)):
            dash.refresh(force=True)
        with mock.patch("sys.stdout", buf), \
             mock.patch("ui.live_dashboard.controller.get_terminal_size_tuple", return_value=(72, 16)):
            dash.refresh(force=True)

        out = buf.getvalue()
        self.assertIn("\033[?2026h", out)
        self.assertIn("\033[3J\033[2J\033[H", out)
        self.assertLessEqual(dash._last_lines, 16)

    def test_clipboard_watcher_uses_alt_screen(self):
        from unittest.mock import MagicMock

        from features import clipboard_watcher

        captured_kwargs: dict = {}

        class FakeLive:
            def __init__(self, *args, **kwargs):
                captured_kwargs.update(kwargs)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def update(self, *args):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            cfg = core_config.ConfigManager(os.path.join(tmp, "cfg.json"))
            cfg.set_default_output_dir(tmp)
            with mock.patch.object(clipboard_watcher, "config_mgr", cfg), \
                 mock.patch.object(clipboard_watcher, "_run_prelaunch_check", return_value=True), \
                 mock.patch.object(clipboard_watcher, "read_clipboard_text", return_value=""), \
                 mock.patch.object(clipboard_watcher, "_poll_key_nonblocking", return_value="q"), \
                 mock.patch.object(clipboard_watcher, "Live", FakeLive), \
                 mock.patch("sys.stdin", MagicMock(isatty=lambda: False)):
                clipboard_watcher.run_clipboard_watcher()

        self.assertTrue(captured_kwargs.get("screen"))

    def test_settings_and_audio_quality_use_alt_screen(self):
        from features.settings_menu import overview as settings_overview

        buf_s = io.StringIO()
        buf_s.isatty = lambda: True  # type: ignore[method-assign]
        fake_in = io.StringIO()
        fake_in.isatty = lambda: True  # type: ignore[method-assign]
        with tempfile.TemporaryDirectory() as tmp:
            cfg = core_config.ConfigManager(os.path.join(tmp, "cfg.json"))
            with mock.patch("sys.stdout", buf_s), \
                 mock.patch("sys.stdin", fake_in), \
                 mock.patch("features.settings_menu.overview.get_terminal_size_tuple", return_value=(100, 30)), \
                 mock.patch("features.settings_menu.overview._wait_key_or_resize", side_effect=["resize", "esc"]):
                settings_overview.manage_configuration_menu(cfg)

        out_s = buf_s.getvalue()
        self.assertIn("\033[?1049h", out_s)
        self.assertIn("\033[?1049l", out_s)
        self.assertGreaterEqual(out_s.count("\033[2J\033[H"), 2)

        buf_a = io.StringIO()
        buf_a.isatty = lambda: True  # type: ignore[method-assign]
        with mock.patch("sys.stdout", buf_a), \
             mock.patch("sys.stdin", fake_in), \
             mock.patch("ui.quality.get_terminal_size_tuple", return_value=(100, 26)), \
             mock.patch("ui.quality._wait_key_or_resize", side_effect=["resize", "esc"]):
            ui_quality.choose_audio_quality(allow_cancel=True)

        out_a = buf_a.getvalue()
        self.assertIn("\033[?1049h", out_a)
        self.assertIn("\033[?1049l", out_a)
        self.assertGreaterEqual(out_a.count("\033[2J\033[H"), 2)



if __name__ == "__main__":
    unittest.main()
