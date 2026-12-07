"""Tests for Neon PostgreSQL HTTP backend, rule-based discount tiers, and free-form promo intake."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from promoradar.config import AppConfig
from promoradar.db.backend import (
    NeonHTTPBackend,
    SQLiteBackend,
    TursoHTTPBackend,
    create_backend,
    translate_qmarks_to_dollar,
)
from promoradar.db.repository import PromoRepository
from promoradar.db.schema import POSTGRES_SCHEMA_STATEMENTS
from promoradar.engine.copywriter import (
    RuleBasedCopywriter,
    classify_discount_tier,
    parse_freeform_deal_text,
)
from promoradar.models import Deal, Marketplace, PriceStats, ScoreBreakdown, ScoredDeal, TopicKey
from promoradar.telegram.bot_runner import PromoBotRunner
from promoradar.telegram.client import TelegramClient


class _FakeNeonResp:
    def __init__(self, payload: dict) -> None:
        self._bytes = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._bytes

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class NeonAndSmartIntakeTests(unittest.TestCase):
    def test_translate_qmarks_to_dollar_ignores_quoted_strings(self) -> None:
        sql = "SELECT * FROM products WHERE url = 'https://a.com?x=1&y=2' AND marketplace = ? AND last_price <= ?"
        pg = translate_qmarks_to_dollar(sql)
        self.assertEqual(
            pg,
            "SELECT * FROM products WHERE url = 'https://a.com?x=1&y=2' AND marketplace = $1 AND last_price <= $2",
        )
        escaped = "SELECT * FROM t WHERE a = 'it''s?ok' AND b = ?"
        self.assertEqual(
            translate_qmarks_to_dollar(escaped),
            "SELECT * FROM t WHERE a = 'it''s?ok' AND b = $1",
        )

    def test_neon_http_backend_endpoint_headers_and_selective_returning_id(self) -> None:
        conn_str = "postgresql://user:secret@ep-cool-123.us-east-2.aws.neon.tech/neondb?sslmode=require"
        neon = NeonHTTPBackend(conn_str)
        self.assertEqual(neon.dialect, "postgres")
        self.assertEqual(neon.endpoint_url, "https://ep-cool-123.us-east-2.aws.neon.tech/sql")

        calls: list[tuple[str, dict, dict]] = []

        def fake_urlopen(req, timeout=15):
            calls.append((req.full_url, json.loads(req.data.decode("utf-8")), dict(req.headers)))
            query = calls[-1][1]["query"]
            if "RETURNING id" in query:
                return _FakeNeonResp({"rows": [{"id": 42}]})
            return _FakeNeonResp({"rows": [{"ok": 1}]})

        with patch("promoradar.db.backend.urlopen", side_effect=fake_urlopen):
            new_id = neon.execute(
                "INSERT INTO user_alerts (user_id, keyword, created_at) VALUES (?, ?, ?)",
                (12345678901, "ssd", "2026-11-30T20:00:00Z"),
            )
            self.assertEqual(new_id, 42)
            self.assertIn("RETURNING id", calls[0][1]["query"])
            self.assertIn("$1", calls[0][1]["query"])
            self.assertEqual(calls[0][2]["Neon-connection-string"], conn_str)

            # Table without 'id' column (kv_state / products) must NOT append RETURNING id
            res_kv = neon.execute(
                "INSERT INTO kv_state (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                ("offset", "10", "2026-11-30T20:00:00Z"),
            )
            self.assertIsNone(res_kv)
            self.assertNotIn("RETURNING id", calls[1][1]["query"])

            row = neon.fetchone("SELECT 1 AS ok")
            self.assertEqual(row, {"ok": 1})

    def test_postgres_schema_uses_bigint_for_telegram_ids(self) -> None:
        joined = "\n".join(POSTGRES_SCHEMA_STATEMENTS)
        self.assertIn("BIGSERIAL PRIMARY KEY", joined)
        self.assertIn("user_id BIGINT", joined)
        self.assertIn("message_id BIGINT", joined)
        self.assertIn("thread_id BIGINT", joined)

    def test_create_backend_priority_neon_then_turso_then_sqlite(self) -> None:
        cfg_neon = AppConfig(
            database_url="postgresql://u:p@ep-1.neon.tech/neondb",
            turso_url="libsql://db-org.turso.io",
            turso_auth_token="tok",
        )
        self.assertIsInstance(create_backend(cfg_neon), NeonHTTPBackend)

        cfg_turso = AppConfig(
            turso_url="libsql://db-org.turso.io",
            turso_auth_token="tok",
        )
        self.assertIsInstance(create_backend(cfg_turso), TursoHTTPBackend)

        cfg_sqlite = AppConfig(db_path=":memory:")
        b = create_backend(cfg_sqlite)
        self.assertIsInstance(b, SQLiteBackend)
        b.close()

    def test_repository_upsert_case_when_and_on_conflict_do_nothing(self) -> None:
        backend = SQLiteBackend(":memory:")
        repo = PromoRepository(backend)
        repo.init_schema()
        deal = Deal(
            marketplace=Marketplace.SHOPEE,
            external_id="x99",
            title="Monitor 24",
            url="https://shopee.com.br/p/99",
            price_brl=699.0,
            sales_count=200,
            commission_rate=0.08,
        )
        repo.upsert_product_and_record_price(deal)
        deal.sales_count = 50  # lower than existing 200 -> CASE WHEN keeps 200
        repo.upsert_product_and_record_price(deal)
        row = backend.fetchone("SELECT sales_count FROM products WHERE external_id = 'x99'")
        self.assertEqual(row["sales_count"], 200)

        aid = repo.add_user_alert(user_id=99, username="u", keyword="monitor")
        repo.mark_alert_triggered(aid, "shopee", "x99")
        repo.mark_alert_triggered(aid, "shopee", "x99")  # ON CONFLICT DO NOTHING
        backend.close()

    def test_rule_based_discount_tiers_and_freeform_parser(self) -> None:
        cw = RuleBasedCopywriter(AppConfig())

        def _make_scored(
            *,
            ext_id: str,
            price: float,
            orig: float | None,
            drop: float,
            is_low: bool = False,
            topic: TopicKey = TopicKey.TECH,
            coupon: str | None = None,
            free_ship: bool = False,
            sales: int = 1200,
        ) -> ScoredDeal:
            deal = Deal(
                marketplace=Marketplace.MERCADO_LIVRE,
                external_id=ext_id,
                title="Air Fryer Philco 5L Digital",
                url="https://mercadolivre.com.br/p/1",
                price_brl=price,
                original_price_brl=orig,
                coupon_code=coupon,
                free_shipping=free_ship,
                sales_count=sales,
                seller_rating=4.9,
            )
            return ScoredDeal(
                deal=deal,
                score=85.0,
                topic=topic,
                eligible=True,
                rejection_reason=None,
                breakdown=ScoreBreakdown(real_drop_pct=drop, is_historical_low=is_low),
                price_stats=PriceStats(samples=5, avg_30d=orig, min_ever=price if is_low else None),
            )

        # Verify all 5 rule tiers via if/elif thresholds
        self.assertEqual(
            classify_discount_tier(_make_scored(ext_id="t1", price=100, orig=200, drop=50.0)).code,
            "bug",
        )
        self.assertEqual(
            classify_discount_tier(_make_scored(ext_id="t2", price=150, orig=220, drop=32.0, is_low=True)).code,
            "historico",
        )
        self.assertEqual(
            classify_discount_tier(_make_scored(ext_id="t3", price=130, orig=200, drop=35.0)).code,
            "descontasso",
        )
        self.assertEqual(
            classify_discount_tier(_make_scored(ext_id="t4", price=160, orig=200, drop=20.0)).code,
            "bom_desconto",
        )
        self.assertEqual(
            classify_discount_tier(_make_scored(ext_id="t5", price=88, orig=100, drop=12.0)).code,
            "descontinho",
        )
        self.assertEqual(
            classify_discount_tier(_make_scored(ext_id="t6", price=195, orig=200, drop=2.5)).code,
            "verificada",
        )

        # Verify rule copy combines savings, topic phrase, coupon, and shipping without any LLM call
        sample = _make_scored(
            ext_id="combo1",
            price=219.0,
            orig=400.0,
            drop=35.0,
            topic=TopicKey.CASA,
            coupon="CASA20",
            free_ship=True,
        )
        headline, hook = cw.generate_copy(sample)
        self.assertEqual(headline, "Air Fryer Philco 5L Digital")
        self.assertIn("Descontaço real de 35%", hook)
        self.assertIn("R$ 181,00", hook)
        self.assertIn("casa", hook.lower())
        self.assertIn("Cupom CASA20", hook)
        self.assertIn("Frete grátis", hook)

        parsed = parse_freeform_deal_text(
            "🔥 Fritadeira Elétrica Air Fryer Mondial 5L\n"
            "De R$ 449,90 por R$ 219,90\n"
            "Cupom: CASA20\n"
            "https://www.mercadolivre.com.br/airfryer-5l\n"
            "https://mercadolivre.com/sec/abc123"
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["price_brl"], 219.90)
        self.assertEqual(parsed["original_price_brl"], 449.90)
        self.assertEqual(parsed["coupon_code"], "CASA20")
        self.assertEqual(parsed["url"], "https://www.mercadolivre.com.br/airfryer-5l")
        self.assertEqual(parsed["affiliate_url"], "https://mercadolivre.com/sec/abc123")

    def test_bot_private_forwarded_message_creates_admin_preview(self) -> None:
        cfg = AppConfig(
            telegram_bot_token="dry",
            telegram_group_chat_id="-1001",
            telegram_admin_ids=[9001],
            dry_run=True,
        )
        backend = SQLiteBackend(":memory:")
        repo = PromoRepository(backend)
        repo.init_schema()
        tg = TelegramClient("dry", dry_run=True)
        runner = PromoBotRunner(cfg, repo, tg)

        # Non-admin private link message should be ignored
        runner.handle_update(
            {
                "update_id": 1,
                "message": {
                    "chat": {"id": 555, "type": "private"},
                    "from": {"id": 555, "is_bot": False},
                    "text": "Fone TWS por R$ 99,90 https://www.mercadolivre.com.br/fone",
                },
            }
        )
        self.assertIsNone(repo.get_queued_post(1))

        # Admin forwards raw promo text in private -> queued + preview card sent
        runner.handle_update(
            {
                "update_id": 2,
                "message": {
                    "chat": {"id": 9001, "type": "private"},
                    "from": {"id": 9001, "is_bot": False},
                    "text": "Monitor Gamer 24 144Hz\nDe R$ 999,00 por R$ 649,00\nCupom: MON10\nhttps://www.mercadolivre.com.br/monitor-24",
                },
            }
        )
        queued = repo.get_queued_post(1)
        self.assertIsNotNone(queued)
        self.assertEqual(queued.status, "pending")
        self.assertIn("Prévia da Oferta #1", tg.sent_log[-1]["payload"]["text"])
        backend.close()


if __name__ == "__main__":
    unittest.main()
