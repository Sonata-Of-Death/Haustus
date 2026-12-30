# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

# Add workspace root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import core.updater as updater


class TestPyPIUpdateNotifier(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.cache_dir = os.path.join(self.tmp_dir.name, "cache")
        os.makedirs(self.cache_dir, exist_ok=True)
        updater._set_available_update(None)
        updater._check_started = False

    def tearDown(self):
        updater._set_available_update(None)
        updater._check_started = False
        self.tmp_dir.cleanup()

    def test_semver_parsing_and_comparison(self):
        self.assertEqual(updater._parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(updater._parse_version("1.10.0"), (1, 10, 0))
        self.assertTrue(updater.is_newer_version("1.2.0", "1.1.0"))
        self.assertTrue(updater.is_newer_version("1.10.0", "1.2.0"))
        self.assertTrue(updater.is_newer_version("v2.0.0", "1.9.9"))
        self.assertFalse(updater.is_newer_version("1.1.0", "1.1.0"))
        self.assertFalse(updater.is_newer_version("1.2", "1.2.0"))
        self.assertFalse(updater.is_newer_version("1.0.9", "1.1.0"))
        self.assertFalse(updater.is_newer_version("", "1.1.0"))

    def test_opt_out_env_var_skips_check(self):
        with mock.patch.dict(os.environ, {"HAUSTUS_NO_UPDATE_CHECK": "1"}):
            with mock.patch("core.updater.requests.get") as mock_get:
                res = updater.check_for_update(force=True)
                self.assertIsNone(res)
                self.assertIsNone(updater.get_available_update())
                mock_get.assert_not_called()

                updater.start_background_update_check()
                mock_get.assert_not_called()

    def test_fetch_updates_cache_and_reads_fresh_cache_without_http(self):
        env_clean = {k: v for k, v in os.environ.items() if k != "HAUSTUS_NO_UPDATE_CHECK"}
        mock_resp = mock.MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {
            "info": {
                "version": "1.2.0",
                "package_url": "https://pypi.org/project/haustus/1.2.0/",
            }
        }

        with mock.patch.dict(os.environ, env_clean, clear=True), \
             mock.patch("core.updater._get_private_state_dir", return_value=self.cache_dir), \
             mock.patch("core.updater.get_current_version", return_value="1.1.0"), \
             mock.patch("core.updater.requests.get", return_value=mock_resp) as mock_get:
            first = updater.check_for_update()
            self.assertEqual(
                first,
                {
                    "current": "1.1.0",
                    "latest": "1.2.0",
                    "url": "https://pypi.org/project/haustus/1.2.0/",
                    "command": "haustus update",
                    "fallback_command": updater.get_upgrade_command(),
                },
            )
            self.assertEqual(updater.get_available_update(), first)
            mock_get.assert_called_once()

            cache_file = os.path.join(self.cache_dir, "update_check.json")
            self.assertTrue(os.path.isfile(cache_file))
            with open(cache_file, "r", encoding="utf-8") as f:
                cached_json = json.load(f)
            self.assertEqual(cached_json["latest"], "1.2.0")

            # Second call within TTL must use cache and skip HTTP request.
            second = updater.check_for_update()
            self.assertEqual(second, first)
            mock_get.assert_called_once()

            # Expired cache triggers fresh HTTP check cleanly.
            cached_json["checked_at"] = time.time() - (updater.CACHE_TTL_SECONDS + 10)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(cached_json, f)
            third = updater.check_for_update()
            self.assertEqual(third, first)
            self.assertEqual(mock_get.call_count, 2)

    def test_network_failure_is_silent(self):
        env_clean = {k: v for k, v in os.environ.items() if k != "HAUSTUS_NO_UPDATE_CHECK"}
        with mock.patch.dict(os.environ, env_clean, clear=True), \
             mock.patch("core.updater._get_private_state_dir", return_value=self.cache_dir), \
             mock.patch("core.updater.get_current_version", return_value="1.1.0"), \
             mock.patch("core.updater.requests.get", side_effect=OSError("network down")):
            res = updater.check_for_update(force=True)
            self.assertIsNone(res)
            self.assertIsNone(updater.get_available_update())

    def test_background_check_runs_in_daemon_thread(self):
        env_clean = {k: v for k, v in os.environ.items() if k != "HAUSTUS_NO_UPDATE_CHECK"}
        with mock.patch.dict(os.environ, env_clean, clear=True), \
             mock.patch("core.updater.threading.Thread") as mock_thread:
            updater.start_background_update_check()
            mock_thread.assert_called_once()
            _, kwargs = mock_thread.call_args
            self.assertTrue(kwargs.get("daemon"))
            mock_thread.return_value.start.assert_called_once()

    def test_get_upgrade_command_pipx_uv_and_pip(self):
        with mock.patch("core.updater.sys.prefix", r"C:\Users\Adham\pipx\venvs\haustus"):
            self.assertEqual(updater.get_upgrade_command(), "pipx upgrade haustus")

        with mock.patch("core.updater.sys.prefix", "/home/user/.local/pipx/venvs/haustus"):
            self.assertEqual(updater.get_upgrade_command(), "pipx upgrade haustus")

        with mock.patch("core.updater.sys.prefix", "/home/user/.local/share/uv/tools/haustus"):
            self.assertEqual(updater.get_upgrade_command(), "uv tool upgrade haustus")

        with mock.patch("core.updater.sys.prefix", "/usr/local"):
            self.assertEqual(updater.get_upgrade_command(), "pip install -U haustus")

        with mock.patch("core.updater.sys.prefix", r"C:\project\.venv"):
            self.assertEqual(updater.get_upgrade_command(), "pip install -U haustus")

    def test_detect_install_method_and_build_argv(self):
        with mock.patch("core.updater.sys.prefix", "/home/u/.local/pipx/venvs/haustus"):
            self.assertEqual(updater.detect_install_method(), "pipx")
            with mock.patch("core.updater.shutil.which", return_value="/usr/bin/pipx"):
                self.assertEqual(updater.build_upgrade_argv(), ["pipx", "upgrade", "haustus"])
            with mock.patch("core.updater.shutil.which", return_value=None):
                self.assertEqual(
                    updater.build_upgrade_argv(),
                    [sys.executable, "-m", "pip", "install", "--upgrade", "haustus"],
                )

        with mock.patch("core.updater.sys.prefix", "/home/u/.local/share/uv/tools/haustus"):
            self.assertEqual(updater.detect_install_method(), "uv")
            with mock.patch("core.updater.shutil.which", return_value="/usr/bin/uv"):
                self.assertEqual(updater.build_upgrade_argv(), ["uv", "tool", "upgrade", "haustus"])

        with (
            mock.patch("core.updater.sys.prefix", "/usr/local"),
            mock.patch("core.updater.__file__", "/usr/local/lib/python3.12/site-packages/core/updater.py"),
        ):
            self.assertEqual(updater.detect_install_method(), "pip")
            self.assertEqual(
                updater.build_upgrade_argv(),
                [sys.executable, "-m", "pip", "install", "--upgrade", "haustus"],
            )

        with (
            mock.patch("core.updater.sys.prefix", "/usr/local"),
            mock.patch("core.updater.__file__", "/repo/core/updater.py"),
            mock.patch("core.updater.os.path.exists", return_value=True),
        ):
            self.assertEqual(updater.detect_install_method(), "editable")

    def test_run_self_update_already_up_to_date(self):
        with (
            mock.patch("core.updater._get_private_state_dir", return_value=self.cache_dir),
            mock.patch("core.updater.get_current_version", return_value="1.4.0"),
            mock.patch("core.updater._fetch_pypi_latest", return_value=("1.4.0", "https://pypi.org/project/haustus/1.4.0/")),
            mock.patch("core.updater.subprocess.run") as mock_run,
        ):
            ok, msg = updater.run_self_update(force=False)
        self.assertTrue(ok)
        self.assertIn("already up to date", msg.lower())
        mock_run.assert_not_called()

    def test_run_self_update_editable_requires_force(self):
        with (
            mock.patch("core.updater._get_private_state_dir", return_value=self.cache_dir),
            mock.patch("core.updater.get_current_version", return_value="1.3.0"),
            mock.patch("core.updater._fetch_pypi_latest", return_value=("1.4.0", "https://pypi.org/project/haustus/1.4.0/")),
            mock.patch("core.updater.detect_install_method", return_value="editable"),
            mock.patch("core.updater.subprocess.run") as mock_run,
        ):
            ok, msg = updater.run_self_update(force=False)
        self.assertFalse(ok)
        self.assertIn("git pull", msg)
        mock_run.assert_not_called()

    def test_run_self_update_success_clears_cache(self):
        cache_file = os.path.join(self.cache_dir, "update_check.json")
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump({"checked_at": time.time(), "latest": "1.5.0"}, f)
        proc = mock.MagicMock(returncode=0, stdout="Successfully installed haustus-1.5.0", stderr="")
        with (
            mock.patch("core.updater._get_private_state_dir", return_value=self.cache_dir),
            mock.patch("core.updater.get_current_version", return_value="1.4.0"),
            mock.patch("core.updater._fetch_pypi_latest", return_value=("1.5.0", "https://pypi.org/project/haustus/1.5.0/")),
            mock.patch("core.updater.detect_install_method", return_value="pip"),
            mock.patch("core.updater.subprocess.run", return_value=proc) as mock_run,
        ):
            ok, msg = updater.run_self_update(force=False)
        self.assertTrue(ok)
        self.assertIn("v1.4.0", msg)
        self.assertIn("v1.5.0", msg)
        self.assertFalse(os.path.exists(cache_file))
        self.assertIsNone(updater.get_available_update())
        mock_run.assert_called_once()

    def test_run_self_update_windows_lock_error(self):
        proc = mock.MagicMock(
            returncode=1,
            stdout="",
            stderr="ERROR: [WinError 32] The process cannot access the file because it is being used by another process: 'haustus.exe'",
        )
        with (
            mock.patch("core.updater._get_private_state_dir", return_value=self.cache_dir),
            mock.patch("core.updater.get_current_version", return_value="1.4.0"),
            mock.patch("core.updater._fetch_pypi_latest", return_value=("1.5.0", "https://pypi.org/project/haustus/1.5.0/")),
            mock.patch("core.updater.detect_install_method", return_value="pip"),
            mock.patch("core.updater.subprocess.run", return_value=proc),
        ):
            ok, msg = updater.run_self_update(force=False)
        self.assertFalse(ok)
        self.assertIn("locked", msg.lower())
        self.assertIn(updater.get_upgrade_command(), msg)

    def test_cli_update_subcommand_and_flag(self):
        import haustus

        for argv, expected_force in (
            (["haustus", "update"], False),
            (["haustus", "update", "--force"], True),
            (["haustus", "--update"], False),
        ):
            with (
                mock.patch.object(sys, "argv", argv),
                mock.patch("core.updater.run_self_update", return_value=(True, "ok")) as mock_upd,
                mock.patch("haustus.configure_logging"),
                mock.patch("haustus.install_crash_hook"),
            ):
                haustus.main()
            mock_upd.assert_called_once_with(force=expected_force)

    def test_worldline_version_formatting(self):
        from core.constants import _format_worldline, _resolve_worldline

        self.assertEqual(_format_worldline("1.1.0"), "1.1")
        self.assertEqual(_format_worldline("2.0.0"), "2.0")
        self.assertEqual(_format_worldline("1.1.1"), "1.1.1")
        self.assertEqual(_format_worldline("v1.2.3"), "1.2.3")

        with mock.patch("core.constants.importlib.metadata.version", side_effect=Exception("not installed")):
            self.assertEqual(_resolve_worldline(), "1.4.1")
