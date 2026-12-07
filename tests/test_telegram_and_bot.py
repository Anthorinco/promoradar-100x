"""Tests for Telegram HTML formatting, 1024-char ceiling, bot commands, and vote auto-expire."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from promoradar.config import AppConfig
from promoradar.db.backend import SQLiteBackend
from promoradar.db.repository import PromoRepository
from promoradar.models import DEFAULT_TOPICS, Deal, Marketplace, PriceStats, ScoreBreakdown, ScoredDeal, TopicKey
from promoradar.telegram.bot_runner import PromoBotRunner, parse_alert_args
from promoradar.telegram.client import TelegramAPIError, TelegramClient
from promoradar.telegram.formatter import TELEGRAM_CAPTION_LIMIT, format_deal_html


class TelegramAndBotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = AppConfig(
            telegram_bot_token="dry-token",
            telegram_group_chat_id="-10012345",
            telegram_admin_ids=[9001],
            dry_run=True,
            expired_vote_threshold=3,
        )
        self.backend = SQLiteBackend(":memory:")
        self.repo = PromoRepository(self.backend)
        self.repo.init_schema()
        self.tg = TelegramClient("dry-token", dry_run=True)
        self.runner = PromoBotRunner(self.config, self.repo, self.tg)

    def tearDown(self) -> None:
        self.backend.close()

    def test_formatter_escapes_html_and_respects_1024_limit(self) -> None:
        deal = Deal(
            marketplace=Marketplace.SHOPEE,
            external_id="x1",
            title="Prod <script> & > test",
            url="https://shopee.com.br/p/1",
            price_brl=99.9,
            original_price_brl=199.9,
            coupon_code="CUPOM<10>",
            seller_rating=4.9,
            sales_count=500,
        )
        scored = ScoredDeal(
            deal=deal,
            score=91.0,
            topic=TopicKey.FLASH,
            eligible=True,
            rejection_reason=None,
            breakdown=ScoreBreakdown(real_drop_pct=50.0, is_historical_low=True),
            price_stats=PriceStats(samples=5, avg_30d=199.9, min_ever=99.9),
        )
        huge_headline = "Título Muito Longo <unsafe> & " + ("palavra " * 120)
        huge_hook = "Gancho enorme com detalhes " * 40
        caption = format_deal_html(scored, huge_headline, huge_hook, "https://shope.ee/link?a=1&b=2")
        self.assertLessEqual(len(caption), TELEGRAM_CAPTION_LIMIT)
        self.assertNotIn("<script>", caption)
        self.assertNotIn("Score ", caption)
        self.assertIn("&lt;unsafe&gt;", caption)
        self.assertIn("<code>CUPOM&lt;10&gt;</code>", caption)

    def test_parse_alert_args(self) -> None:
        self.assertEqual(parse_alert_args("ssd nvme 280"), ("ssd nvme", 280.0))
        self.assertEqual(parse_alert_args("air fryer R$249,90"), ("air fryer", 249.90))
        self.assertEqual(parse_alert_args("monitor gamer"), ("monitor gamer", None))

    def test_setup_grupo_admin_only_and_creates_all_7_topics(self) -> None:
        # Non-admin blocked
        self.runner.handle_update(
            {
                "update_id": 1,
                "message": {
                    "chat": {"id": -10012345},
                    "from": {"id": 111, "username": "random"},
                    "text": "/setup_grupo",
                },
            }
        )
        self.assertEqual(self.repo.get_forum_topics("-10012345"), {})
        self.assertIn("restrito", self.tg.sent_log[-1]["payload"]["text"].lower())

        # Admin succeeds
        self.runner.handle_update(
            {
                "update_id": 2,
                "message": {
                    "chat": {"id": -10012345},
                    "from": {"id": 9001, "username": "admin"},
                    "text": "/setup_grupo",
                },
            }
        )
        topics = self.repo.get_forum_topics("-10012345")
        self.assertEqual(len(topics), len(DEFAULT_TOPICS))

    def test_member_alert_search_and_auto_expire_on_3_votes(self) -> None:
        self.runner.handle_update(
            {
                "update_id": 10,
                "message": {
                    "chat": {"id": 555},
                    "from": {"id": 555, "username": "ana"},
                    "text": "/alerta teclado mecanico 220",
                },
            }
        )
        alerts = self.repo.list_user_alerts(555)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].keyword, "teclado mecanico")
        self.assertEqual(alerts[0].max_price_brl, 220.0)

        post_id = self.repo.record_posted_deal(
            marketplace="amazon",
            external_id="B001",
            title="Teclado Mecânico",
            topic_key="tech",
            chat_id="-10012345",
            message_id=77,
            thread_id=101,
            price_brl=199.0,
            score=85.0,
            estimated_commission_brl=15.9,
            affiliate_url="https://www.amazon.com.br/dp/B001?tag=x",
            caption_html="⚡ <b>Teclado Mecânico</b>",
        )

        # 3 different users vote "expired"
        for idx, uid in enumerate((201, 202, 203), start=11):
            self.runner.handle_update(
                {
                    "update_id": idx,
                    "callback_query": {
                        "id": f"cb_{uid}",
                        "from": {"id": uid},
                        "data": f"vote:expired:{post_id}",
                        "message": {"chat": {"id": -10012345}, "message_id": 77},
                    },
                }
            )

        updated = self.repo.get_posted_deal(post_id)
        self.assertIsNotNone(updated)
        self.assertEqual(updated["status"], "expired")
        self.assertEqual(updated["votes_expired"], 3)
        edit_calls = [c for c in self.tg.sent_log if c["method"] == "editMessageCaption"]
        self.assertEqual(len(edit_calls), 1)
        self.assertIn("OFERTA ESGOTADA", edit_calls[0]["payload"]["caption"])

    def test_admin_add_preview_and_approve_post_and_search(self) -> None:
        self.runner.setup_forum_topics("-10012345")
        self.runner.handle_update(
            {
                "update_id": 20,
                "message": {
                    "chat": {"id": 9001},
                    "from": {"id": 9001, "username": "admin"},
                    "text": "/add https://www.mercadolivre.com.br/airfryer | Air Fryer 5L | 229.90 | 399.90 | CASA20 | https://mercadolivre.com/sec/af5l",
                },
            }
        )
        queued = self.repo.get_queued_post(1)
        self.assertIsNotNone(queued)
        self.assertEqual(queued.status, "pending")

        # Non-admin cannot approve
        self.runner.handle_update(
            {
                "update_id": 21,
                "callback_query": {
                    "id": "cb_no",
                    "from": {"id": 555},
                    "data": "adm:post:1",
                    "message": {"chat": {"id": 9001}, "message_id": 1},
                },
            }
        )
        self.assertEqual(self.repo.get_queued_post(1).status, "pending")

        # Admin approves -> publishes into forum topic
        self.runner.handle_update(
            {
                "update_id": 22,
                "callback_query": {
                    "id": "cb_ok",
                    "from": {"id": 9001},
                    "data": "adm:post:1",
                    "message": {"chat": {"id": 9001}, "message_id": 1},
                },
            }
        )
        self.assertEqual(self.repo.get_queued_post(1).status, "posted")

        # Public /buscar finds the newly published product
        self.runner.handle_update(
            {
                "update_id": 23,
                "message": {
                    "chat": {"id": 555},
                    "from": {"id": 555, "username": "ana"},
                    "text": "/buscar air fryer",
                },
            }
        )
        self.assertIn("Air Fryer 5L", self.tg.sent_log[-1]["payload"]["text"])

    def test_dotenv_config_loader(self) -> None:
        import os
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "TEST_PR_KEY='abc123'\nSHOPEE_SUB_IDS=tg,vip\n",
                encoding="utf-8",
            )
            old = os.environ.pop("SHOPEE_SUB_IDS", None)
            try:
                cfg = AppConfig.from_env(env_file)
                self.assertEqual(os.environ.get("TEST_PR_KEY"), "abc123")
                self.assertEqual(cfg.shopee_sub_ids, ["tg", "vip"])
            finally:
                os.environ.pop("TEST_PR_KEY", None)
                if old is not None:
                    os.environ["SHOPEE_SUB_IDS"] = old
                else:
                    os.environ.pop("SHOPEE_SUB_IDS", None)

    def test_get_updates_http_timeout_exceeds_long_poll_wait(self) -> None:
        timeouts: list[float] = []

        class _FakeResp:
            def read(self) -> bytes:
                return json.dumps({"ok": True, "result": []}).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout=20.0):
            timeouts.append(float(timeout))
            return _FakeResp()

        tg = TelegramClient("123456:fake-token", dry_run=False, timeout=20.0)
        with patch("promoradar.telegram.client.urlopen", side_effect=fake_urlopen):
            res = tg.get_updates(timeout=20)
        self.assertEqual(res, [])
        self.assertEqual(timeouts, [30.0])

    def test_auto_expire_uses_edit_message_text_for_text_only_messages(self) -> None:
        post_id = self.repo.record_posted_deal(
            marketplace="shopee",
            external_id="txt1",
            title="Monitor 24",
            topic_key="tech",
            chat_id="-10012345",
            message_id=88,
            thread_id=101,
            price_brl=599.0,
            score=84.0,
            estimated_commission_brl=40.0,
            affiliate_url="https://shope.ee/mon",
            caption_html="🔥 <b>Monitor 24</b>",
        )
        for idx, uid in enumerate((301, 302, 303), start=50):
            self.runner.handle_update(
                {
                    "update_id": idx,
                    "callback_query": {
                        "id": f"cb_{uid}",
                        "from": {"id": uid},
                        "data": f"vote:expired:{post_id}",
                        "message": {
                            "chat": {"id": -10012345},
                            "message_id": 88,
                            "text": "🔥 Monitor 24",
                        },
                    },
                }
            )
        text_edits = [c for c in self.tg.sent_log if c["method"] == "editMessageText"]
        cap_edits = [c for c in self.tg.sent_log if c["method"] == "editMessageCaption"]
        self.assertEqual(len(cap_edits), 0)
        self.assertEqual(len(text_edits), 1)
        self.assertIn("OFERTA ESGOTADA", text_edits[0]["payload"]["text"])


if __name__ == "__main__":
    unittest.main()
