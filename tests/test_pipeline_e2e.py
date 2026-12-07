"""End-to-end tests for PromoPipeline, BRT peak scheduling, click tracker wrapping, and HTML preview."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from promoradar.adapters.base import BaseMarketplaceAdapter
from promoradar.adapters.demo import DemoCatalogAdapter, seed_demo_history
from promoradar.config import AppConfig
from promoradar.db.backend import SQLiteBackend
from promoradar.db.repository import PromoRepository
from promoradar.engine.pipeline import PromoPipeline
from promoradar.engine.scheduler import next_peak_slot
from promoradar.models import Deal, Marketplace
from promoradar.preview import render_preview_html
from promoradar.telegram.client import TelegramAPIError, TelegramClient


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

    def test_pipeline_photo_fallback_dm_url_escape_and_pending_queue_isolation(self) -> None:
        class _PhotoFailTelegramClient(TelegramClient):
            def send_photo(self, **kwargs):  # type: ignore[override]
                raise TelegramAPIError("sendPhoto", 400, "wrong type of the web page content")

        class _SingleFlashAdapter(BaseMarketplaceAdapter):
            marketplace = Marketplace.SHOPEE

            def is_configured(self) -> bool:
                return True

            def fetch_deals(self, keywords: list[str], limit_per_keyword: int = 10) -> list[Deal]:
                return [
                    Deal(
                        marketplace=Marketplace.SHOPEE,
                        external_id="flash_99",
                        title="SSD NVMe Kingston 1TB Flash",
                        url="https://shopee.com.br/ssd-99",
                        affiliate_url="https://shope.ee/go?a=1&b=2",
                        image_url="https://broken.example/img.jpg",
                        price_brl=239.0,
                        original_price_brl=499.0,
                        seller_rating=4.9,
                        sales_count=900,
                        commission_rate=0.12,
                        coupon_code="SSD20",
                        free_shipping=True,
                    )
                ]

            def build_affiliate_link(self, url: str, sub_id: str | None = None) -> str:
                return url

        backend = SQLiteBackend(":memory:")
        repo = PromoRepository(backend)
        repo.init_schema()
        cfg = AppConfig(
            telegram_bot_token="dry-token",
            telegram_group_chat_id="-100999000111",
            dry_run=True,
            max_posts_per_run=5,
        )
        repo.add_user_alert(user_id=777, username="ana", keyword="ssd nvme", max_price_brl=300.0)
        hist_deal = _SingleFlashAdapter().fetch_deals([])[0]
        hist_deal.price_brl = 499.0
        repo.upsert_product_and_record_price(hist_deal, recorded_at="2026-11-20T10:00:00Z")
        repo.upsert_product_and_record_price(hist_deal, recorded_at="2026-11-25T10:00:00Z")

        # Due 'pending' admin draft must NOT be posted automatically; only 'approved' is flushed
        base_payload = {
            "marketplace": "mercadolivre",
            "external_id": "draft_1",
            "title": "Rascunho Admin",
            "url": "https://mercadolivre.com.br/1",
            "affiliate_url": "https://mercadolivre.com/sec/1",
            "price_brl": 199.0,
            "score": 80.0,
            "estimated_commission_brl": 10.0,
            "caption_html": "<b>Rascunho</b>",
        }
        pending_id = repo.enqueue_post(
            marketplace="mercadolivre",
            external_id="draft_1",
            topic_key="casa",
            payload=base_payload,
            score=80.0,
            scheduled_for="2026-01-01T00:00:00Z",
            status="pending",
        )
        approved_payload = dict(base_payload, external_id="sched_1", title="Agendado")
        approved_id = repo.enqueue_post(
            marketplace="mercadolivre",
            external_id="sched_1",
            topic_key="casa",
            payload=approved_payload,
            score=80.0,
            scheduled_for="2026-01-01T00:00:00Z",
            status="approved",
        )

        due = repo.list_due_queued_posts(now_iso="2026-12-07T12:00:00Z")
        self.assertEqual([item.id for item in due], [approved_id])

        tg = _PhotoFailTelegramClient("dry-token", dry_run=True)
        report = PromoPipeline(cfg, repo, tg).run_cycle([_SingleFlashAdapter()], post_immediately_in_batch=False)

        self.assertEqual(report.posted_count, 2)  # 1 due approved + 1 flash deal (via sendMessage fallback)
        self.assertEqual(report.alerts_sent_count, 1)
        self.assertEqual(repo.get_queued_post(pending_id).status, "pending")
        self.assertEqual(repo.get_queued_post(approved_id).status, "posted")

        dm_msgs = [c for c in tg.sent_log if c["method"] == "sendMessage" and c["payload"].get("chat_id") == 777]
        self.assertEqual(len(dm_msgs), 1)
        self.assertIn("a=1&amp;b=2", dm_msgs[0]["payload"]["text"])
        backend.close()


if __name__ == "__main__":
    unittest.main()
