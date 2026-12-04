#!/usr/bin/env python3
"""Unit tests for dashboard status and Umbrel widget JSON."""

from __future__ import annotations

import unittest

import dashboard


class DashboardTests(unittest.TestCase):
    def test_sync_percent_reaches_100_only_at_tip(self) -> None:
        self.assertEqual(dashboard.sync_percent(0, 0, 0.0, True), 0.0)
        self.assertEqual(dashboard.sync_percent(10, 20, 0.9999, True), 99.99)
        self.assertEqual(dashboard.sync_percent(20, 20, 0.5, False), 100.0)

    def test_format_bytes(self) -> None:
        self.assertEqual(dashboard.format_bytes(999), ("999", "B"))
        self.assertEqual(dashboard.format_bytes(1500), ("1.50", "KB"))
        self.assertEqual(dashboard.format_bytes(2_500_000_000), ("2.50", "GB"))

    def test_widget_shapes_match_umbrel(self) -> None:
        view = dashboard.build_view(
            {
                "blocks": 120,
                "headers": 200,
                "verificationprogress": 0.42,
                "initialblockdownload": True,
                "size_on_disk": 50_000_000,
                "chain": "regtest",
                "warnings": "",
            },
            {"connections": 3, "subversion": "/LitecoinCore:0.21.5.8/", "version": 210508},
            {},
        )
        stats = dashboard.widget_stats(view)
        sync = dashboard.widget_sync(view)
        self.assertEqual(stats["type"], "four-stats")
        self.assertEqual(stats["refresh"], "30s")
        self.assertEqual(len(stats["items"]), 4)
        self.assertEqual([item["title"] for item in stats["items"]], ["Sync", "Height", "Peers", "Chain"])
        self.assertEqual(stats["items"][1]["text"], "120")
        self.assertEqual(stats["items"][2]["text"], "3")
        self.assertEqual(sync["type"], "text-with-progress")
        self.assertEqual(sync["refresh"], "5s")
        self.assertEqual(sync["title"], "Blockchain sync")
        self.assertEqual(sync["progressLabel"], "In progress")
        self.assertGreater(sync["progress"], 0)
        self.assertLess(sync["progress"], 1)
        self.assertIn("%", sync["text"])

    def test_synced_widget(self) -> None:
        view = dashboard.build_view(
            {
                "blocks": 8,
                "headers": 8,
                "verificationprogress": 1,
                "initialblockdownload": False,
                "size_on_disk": 2048,
                "chain": "regtest",
                "warnings": "<script>",
            },
            {"connections": 0, "subversion": "/LitecoinCore:0.21.5.8/", "version": 1},
            {"txindex": {"synced": True, "best_block_height": 8}},
        )
        self.assertTrue(view["synced"])
        self.assertTrue(view["txindex"])
        sync = dashboard.widget_sync(view)
        self.assertEqual(sync["progress"], 1)
        self.assertEqual(sync["progressLabel"], "Synced")
        self.assertEqual(sync["text"], "100%")
        page = dashboard.render_page(view)
        self.assertNotIn("<script>", page.split("<body>", 1)[-1].split("<script>", 1)[0])
        self.assertIn("&lt;script&gt;", page)

    def test_starting_widgets_are_still_valid(self) -> None:
        view = dashboard.starting_view("Waiting for litecoind")
        stats = dashboard.widget_stats(view)
        sync = dashboard.widget_sync(view)
        self.assertEqual(stats["refresh"], "30s")
        self.assertEqual(len(stats["items"]), 4)
        self.assertEqual(sync["progress"], 0)
        self.assertEqual(sync["progressLabel"], "Starting")
        self.assertIn("Sync", dashboard.render_page(view))


if __name__ == "__main__":
    unittest.main()
