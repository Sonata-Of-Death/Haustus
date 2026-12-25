# -*- coding: utf-8 -*-
"""Modular architecture tests for core.archive_store, features.settings_menu, and ui.live_dashboard."""
import ast
import importlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import core.archive as core_archive
import core.archive_store as core_archive_store
import core.archive_store.policy as archive_policy
import features.settings as features_settings
import features.settings_menu as features_settings_menu
import ui.dashboard as ui_dashboard
import ui.live_dashboard as ui_live_dashboard

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestModularRefactorPackages(unittest.TestCase):
    def test_all_new_subpackage_modules_exist_and_import(self):
        expected_modules = [
            "core/archive_store/__init__.py",
            "core/archive_store/constants.py",
            "core/archive_store/paths.py",
            "core/archive_store/disk.py",
            "core/archive_store/ledger.py",
            "core/archive_store/policy.py",
            "core/archive_store/media_io.py",
            "features/settings_menu/__init__.py",
            "features/settings_menu/cookies.py",
            "features/settings_menu/quality.py",
            "features/settings_menu/storage.py",
            "features/settings_menu/behavior.py",
            "features/settings_menu/overview.py",
            "ui/live_dashboard/__init__.py",
            "ui/live_dashboard/models.py",
            "ui/live_dashboard/logging_io.py",
            "ui/live_dashboard/input_handler.py",
            "ui/live_dashboard/hooks.py",
            "ui/live_dashboard/renderer.py",
            "ui/live_dashboard/controller.py",
        ]
        for rel in expected_modules:
            full = os.path.join(REPO_ROOT, rel)
            self.assertTrue(os.path.isfile(full), f"Missing refactored module: {rel}")
            mod_name = rel[:-3].replace("/", ".")
            if mod_name.endswith(".__init__"):
                mod_name = mod_name[:-9]
            importlib.import_module(mod_name)

    def test_archive_store_is_headless_without_ui_imports(self):
        pkg_dir = os.path.join(REPO_ROOT, "core", "archive_store")
        for fname in os.listdir(pkg_dir):
            if not fname.endswith(".py"):
                continue
            path = os.path.join(pkg_dir, fname)
            with open(path, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(
                            alias.name == "ui" or alias.name.startswith("ui."),
                            f"Forbidden ui import {alias.name!r} in core/archive_store/{fname}",
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertFalse(
                        node.module == "ui" or node.module.startswith("ui."),
                        f"Forbidden ui import from {node.module!r} in core/archive_store/{fname}",
                    )

    def test_facade_exports_match_subpackages(self):
        self.assertEqual(set(core_archive.__all__), set(core_archive_store.__all__))
        for name in core_archive_store.__all__:
            self.assertTrue(hasattr(core_archive, name), f"core.archive missing {name}")

        self.assertEqual(set(features_settings.__all__), set(features_settings_menu.__all__))
        for name in features_settings_menu.__all__:
            self.assertTrue(hasattr(features_settings, name), f"features.settings missing {name}")

        self.assertEqual(set(ui_dashboard.__all__), set(ui_live_dashboard.__all__))
        for name in ui_live_dashboard.__all__:
            self.assertTrue(hasattr(ui_dashboard, name), f"ui.dashboard missing {name}")

    def test_missing_file_session_decision_syncs_through_facade(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            archive_set = {"youtube abc12345678"}
            core_archive.reset_missing_decision_cache()
            try:
                core_archive._missing_file_session_decision = "skip_all"
                self.assertEqual(archive_policy._get_session_decision(), "skip_all")
                self.assertTrue(core_archive.is_archived(archive_set, "abc12345678", "youtube", output_dir=tmp_dir))

                core_archive._missing_file_session_decision = "redownload_all"
                self.assertEqual(archive_policy._get_session_decision(), "redownload_all")
                self.assertFalse(core_archive.is_archived(archive_set, "abc12345678", "youtube", output_dir=tmp_dir))

                core_archive.reset_missing_decision_cache()
                self.assertIsNone(core_archive._missing_file_session_decision)
                self.assertIsNone(archive_policy._get_session_decision())
            finally:
                core_archive.reset_missing_decision_cache()

    def test_pyproject_registers_refactored_subpackages(self):
        pyproject_path = os.path.join(REPO_ROOT, "pyproject.toml")
        with open(pyproject_path, "r", encoding="utf-8") as f:
            content = f.read()
        for pkg in ("core.archive_store", "features.settings_menu", "ui.live_dashboard"):
            self.assertIn(f'"{pkg}"', content, f"Missing {pkg} in pyproject.toml packages")
