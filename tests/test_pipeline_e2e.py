"""End-to-end tests for PromoPipeline, BRT peak scheduling, click tracker wrapping, and HTML preview."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from promoradar.adapters.demo import DemoCatalogAdapter, seed_demo_history
from promoradar.config import AppConfig
from promoradar.db.backend import SQLiteBackend
from promoradar.db.repository import PromoRepository
from promoradar.engine.pipeline import PromoPipeline
from promoradar.engine.scheduler import next_peak_slot
from promoradar.preview import render_preview_html
from promoradar.telegram.client import TelegramClient


class PipelineE2ETests(unittest.TestCase):
    def test_next_peak_slot_in_brt_and_full_pipeline_demo(self) -> None:
        # 14:00 UTC == 11:00 BRT -> next BRT peak slot is 12:15 BRT == 15:15 UTC
        ref = datetime(2026, 11, 30, 14, 0, tzinfo=timezone.utc)
        slot = next_peak_slot(ref)
        self.assertEqual(slot, datetime(2026, 11, 30, 15, 15, tzinfo=timezone.utc))

        config = AppConfig(
            telegram_bot_token="dry-token",
            telegram_group_chat_id="-100999000111",
            telegram_channel_chat_id="@promoradar_canal_teste",
            dry_run=True,
            max_posts_per_run=5,
            click_tracker_base_url="https://go.promoradar.workers.dev",
        )
        backend = SQLiteBackend(":memory:")
        repo = PromoRepository(backend)
        repo.init_schema()
        seed_demo_history(repo, config)

        tg = TelegramClient("dry-token", dry_run=True)
        pipeline = PromoPipeline(config, repo, tg)
        report = pipeline.run_cycle(
            [DemoCatalogAdapter(config)],
            post_immediately_in_batch=True,
            now_utc=ref,
        )

        # Must collect 14, reject the 4 bad ones, approve 10, post flash/batch, queue remaining, fire DMs
        self.assertEqual(report.collected_count, 14)
        self.assertEqual(report.rejected_count, 4)
        self.assertEqual(report.approved_count, 10)
        self.assertGreaterEqual(report.posted_count, 5)
        self.assertGreaterEqual(report.alerts_sent_count, 2)

        # All published links wrapped with click tracker
        for entry in report.published + report.queued:
            self.assertTrue(entry.tracked_url.startswith("https://go.promoradar.workers.dev/go/"))

        # Channel mirror also received posts
        mirror_msgs = [
            c for c in tg.sent_log
            if c["payload"].get("chat_id") == "@promoradar_canal_teste"
        ]
        self.assertEqual(len(mirror_msgs), report.posted_count)

        # Running second cycle immediately should dedup previously posted items
        report2 = pipeline.run_cycle([DemoCatalogAdapter(config)], post_immediately_in_batch=True, now_utc=ref)
        self.assertGreaterEqual(report2.deduped_count, report.posted_count)

        # HTML preview generation check
        with tempfile.TemporaryDirectory() as tmp:
            html_path = render_preview_html(report, config, Path(tmp) / "preview.html")
            content = html_path.read_text(encoding="utf-8")
            self.assertGreater(len(content), 5000)
            self.assertIn("PromoRadar 100x", content)
            self.assertIn("Radar Anti-Lixo", content)
            self.assertIn("metade do dobro", content.lower())

        backend.close()


if __name__ == "__main__":
    unittest.main()
