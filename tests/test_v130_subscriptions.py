# -*- coding: utf-8 -*-
"""Tests for Haustus v1.3.0 Subscriptions & One-Click Sync All."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import core.archive as core_archive
import core.subscriptions as core_subs
import features.subscriptions as feat_subs


class TestSubscriptionsManagerAndSync(unittest.TestCase):
    def test_subscription_crud_and_atomic_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "subscriptions.json")
            mgr = core_subs.SubscriptionManager(path)
            self.assertEqual(mgr.list_all(), [])

            sub = mgr.add("https://www.youtube.com/@AcmeChannel", name="Acme Channel")
            self.assertEqual(sub.platform, "youtube")
            self.assertTrue(sub.enabled)
            self.assertEqual(mgr.add(sub.url).id, sub.id)

            mgr.record_sync_result(sub.id, 3)
            reloaded = core_subs.SubscriptionManager(path)
            loaded_sub = reloaded.find("Acme Channel")
            self.assertIsNotNone(loaded_sub)
            assert loaded_sub is not None
            self.assertEqual(loaded_sub.total_synced, 3)
            self.assertIsNotNone(loaded_sub.last_synced_at)

            new_state = reloaded.toggle_enabled(sub.id)
            self.assertFalse(new_state)
            self.assertEqual(reloaded.list_all(only_enabled=True), [])

            self.assertTrue(reloaded.remove(sub.id))
            self.assertEqual(reloaded.list_all(), [])

    def test_sync_subscription_downloads_only_new_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            subs_path = os.path.join(tmp, "subscriptions.json")
            out_dir = os.path.join(tmp, "downloads")
            mgr = core_subs.SubscriptionManager(subs_path)
            sub = mgr.add("https://www.youtube.com/playlist?list=PL_SYNC", name="DemoFeed")

            sub_dir = os.path.join(out_dir, "DemoFeed")
            os.makedirs(sub_dir, exist_ok=True)
            media_path = os.path.join(sub_dir, "existing_vid11111111.mp4")
            with open(media_path, "wb") as f:
                f.write(b"data")
            core_archive.add_to_archive(os.path.join(sub_dir, core_archive.HISTORY_FILE), "vid11111111", "youtube")

            discovered = [
                ("https://www.youtube.com/watch?v=vid11111111", "vid11111111"),
                ("https://www.youtube.com/watch?v=vid22222222", "vid22222222"),
            ]
            with mock.patch("features.subscriptions._extract_flat_feed_urls", return_value=discovered), \
                 mock.patch("features.subscriptions.download_urls", return_value=(1, 0, 0)) as mock_dl:
                summary = feat_subs.sync_subscription(sub, output_dir=out_dir, manager=mgr)

            mock_dl.assert_called_once()
            called_urls = mock_dl.call_args[0][0]
            self.assertEqual(called_urls, ["https://www.youtube.com/watch?v=vid22222222"])
            self.assertEqual(summary["checked"], 2)
            self.assertEqual(summary["new"], 1)
            self.assertEqual(summary["skipped"], 1)
            self.assertEqual(summary["failed"], 0)

    def test_sync_all_when_up_to_date_skips_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = core_subs.SubscriptionManager(os.path.join(tmp, "subscriptions.json"))
            mgr.add("https://www.youtube.com/@QuietFeed", name="QuietFeed")
            with mock.patch("features.subscriptions._extract_flat_feed_urls", return_value=[]), \
                 mock.patch("features.subscriptions.download_urls") as mock_dl:
                rows = feat_subs.sync_all_subscriptions(output_dir=tmp, manager=mgr)
            mock_dl.assert_not_called()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["new"], 0)


if __name__ == "__main__":
    unittest.main()
