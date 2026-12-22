#!/usr/bin/env python3
"""Unit tests for dashboard status and Umbrel widget JSON."""

from __future__ import annotations

import os
import threading
import unittest
import urllib.request

import dashboard


def reset_mweb_cache() -> None:
    with dashboard._mweb_lock:
        dashboard._mweb_cache["at"] = 0.0
        dashboard._mweb_cache["data"] = None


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

    def test_page_uses_bundled_icon_not_inline_svg(self) -> None:
        view = dashboard.build_view(
            {"blocks": 1, "headers": 1, "verificationprogress": 1,
             "initialblockdownload": False, "size_on_disk": 1, "chain": "main",
             "warnings": ""},
            {"connections": 0, "subversion": "/LitecoinCore:0.21.5.8/", "version": 1},
            {},
        )
        page = dashboard.render_page(view)
        self.assertIn('src="/icon.png"', page)
        self.assertIn('rel="icon"', page)
        self.assertNotIn("<svg class=\"mark\"", page)

    def test_format_amount(self) -> None:
        self.assertEqual(dashboard.format_amount(0), ("0.00", ""))
        self.assertEqual(dashboard.format_amount(123_456_789), ("1.23", ""))
        self.assertEqual(dashboard.format_amount(483_368_658_511_48), ("483", "K"))
        self.assertEqual(dashboard.format_amount(1_234_567_890_000), ("12.3", "K"))

    def test_mweb_widget_off_by_env(self) -> None:
        reset_mweb_cache()
        os.environ["MWEB_API"] = "0"
        try:
            widget = dashboard.widget_mweb({"ok": True})
        finally:
            del os.environ["MWEB_API"]
            reset_mweb_cache()
        self.assertEqual(widget["type"], "four-stats")
        self.assertEqual(widget["refresh"], dashboard.MWEB_REFRESH)
        self.assertEqual(len(widget["items"]), 4)
        self.assertTrue(all(item["text"] == "—" for item in widget["items"]))

    def test_mweb_widget_with_fake_feed(self) -> None:
        reset_mweb_cache()

        def fake_fetch(url: str, path: str):
            if path == "/supply/current":
                return {"currentLitoshi": 483_368_658_511_48, "allTimeOutputCount": 465565}
            if path == "/blocks/count":
                return {"count": 968239, "as_of_height": 3234222}
            if path == "/sync/status":
                return {"indexed": True, "tip_hash": "abc", "tip_height": 3234222}
            raise AssertionError(f"unexpected path {path}")

        original = dashboard.mweb_fetch
        dashboard.mweb_fetch = fake_fetch  # type: ignore[assignment]
        try:
            widget = dashboard.widget_mweb({"ok": True})
        finally:
            dashboard.mweb_fetch = original  # type: ignore[assignment]
            reset_mweb_cache()
        titles = [item["title"] for item in widget["items"]]
        self.assertEqual(titles, ["MWEB supply", "MWEB blocks", "MWEB tip", "MWEB outputs"])
        self.assertEqual(widget["items"][0]["text"], "483 K")
        self.assertEqual(widget["items"][1]["text"], "968,239")
        self.assertEqual(widget["items"][2]["text"], "3,234,222")

    def test_mweb_section_appears_on_page_when_feed_ok(self) -> None:
        reset_mweb_cache()

        def fake_fetch(url: str, path: str):
            if path == "/supply/current":
                return {"currentLitoshi": 100_000_000, "allTimeOutputCount": 10}
            if path == "/blocks/count":
                return {"count": 5, "as_of_height": 5}
            if path == "/sync/status":
                return {"indexed": True, "tip_hash": "abc", "tip_height": 5}
            raise AssertionError(path)

        original = dashboard.mweb_fetch
        dashboard.mweb_fetch = fake_fetch  # type: ignore[assignment]
        try:
            view = dashboard.build_view(
                {"blocks": 5, "headers": 5, "verificationprogress": 1,
                 "initialblockdownload": False, "size_on_disk": 1, "chain": "main",
                 "warnings": ""},
                {"connections": 0, "subversion": "/LitecoinCore:0.21.5.8/", "version": 1},
                {},
            )
            page = dashboard.render_page(view)
        finally:
            dashboard.mweb_fetch = original  # type: ignore[assignment]
            reset_mweb_cache()
        self.assertIn("MWEB (MimbleWimble Extension Blocks)", page)
        self.assertIn("MWEB supply", page)

    def test_icon_route_serves_png(self) -> None:
        server = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/icon.png", timeout=5) as resp:
                self.assertEqual(resp.headers.get("Content-Type"), "image/png")
                blob = resp.read()
            self.assertTrue(blob.startswith(b"\x89PNG\r\n\x1a\n"))
            with open(dashboard.ICON_PATH, "rb") as handle:
                self.assertEqual(blob, handle.read())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
