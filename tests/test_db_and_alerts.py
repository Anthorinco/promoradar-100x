"""Tests for SQLite repository, deduplication, voting, personal alerts, and Turso HTTP v2."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from promoradar.db.backend import SQLiteBackend, TursoHTTPBackend, encode_hrana_arg, normalize_turso_url
from promoradar.db.repository import PromoRepository
from promoradar.models import Deal, Marketplace


class _FakeUrlopenResp:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class DBAndAlertsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = SQLiteBackend(":memory:")
        self.repo = PromoRepository(self.backend)
        self.repo.init_schema()

    def tearDown(self) -> None:
        self.backend.close()

    def test_dedup_blocks_repeat_but_allows_15pct_price_drop(self) -> None:
        post_id = self.repo.record_posted_deal(
            marketplace="shopee",
            external_id="item1",
            title="Fone TWS",
            topic_key="tech",
            chat_id="-1001",
            message_id=10,
            thread_id=2,
            price_brl=100.0,
            score=80.0,
            estimated_commission_brl=10.0,
            affiliate_url="https://shope.ee/1",
            caption_html="caption",
        )
        self.assertGreater(post_id, 0)
        # Same or minor drop -> deduped
        self.assertTrue(self.repo.was_recently_posted("shopee", "item1", 95.0, dedup_days=7))
        # >= 15% drop -> allowed again
        self.assertFalse(self.repo.was_recently_posted("shopee", "item1", 80.0, dedup_days=7))

    def test_unique_votes_per_user_and_counters(self) -> None:
        post_id = self.repo.record_posted_deal(
            marketplace="shopee",
            external_id="item2",
            title="Teclado",
            topic_key="tech",
            chat_id="-1001",
            message_id=11,
            thread_id=2,
            price_brl=200.0,
            score=82.0,
            estimated_commission_brl=20.0,
            affiliate_url="https://shope.ee/2",
            caption_html="cap",
        )
        ok1, row1 = self.repo.register_vote(post_id, 501, "hot")
        ok2, row2 = self.repo.register_vote(post_id, 501, "hot")  # duplicate
        ok3, row3 = self.repo.register_vote(post_id, 502, "expired")
        self.assertTrue(ok1)
        self.assertFalse(ok2)
        self.assertTrue(ok3)
        self.assertEqual(row3["votes_hot"], 1)
        self.assertEqual(row3["votes_expired"], 1)

    def test_personal_alerts_matching_and_no_duplicate_delivery(self) -> None:
        aid = self.repo.add_user_alert(
            user_id=777,
            username="carlos",
            keyword="ssd nvme",
            max_price_brl=300.0,
        )
        deal_ok = Deal(
            marketplace=Marketplace.SHOPEE,
            external_id="ssd_1",
            title="SSD NVMe Kingston 1TB",
            url="https://shopee.com.br/ssd",
            price_brl=269.0,
        )
        deal_too_expensive = Deal(
            marketplace=Marketplace.SHOPEE,
            external_id="ssd_2",
            title="SSD NVMe Samsung 2TB",
            url="https://shopee.com.br/ssd2",
            price_brl=799.0,
        )
        self.assertEqual([a.id for a in self.repo.find_matching_alerts(deal_ok)], [aid])
        self.assertEqual(self.repo.find_matching_alerts(deal_too_expensive), [])

        self.repo.mark_alert_triggered(aid, "shopee", "ssd_1")
        # Already delivered for ssd_1 -> should not repeat
        self.assertEqual(self.repo.find_matching_alerts(deal_ok), [])

    def test_turso_hrana_encoding_and_pipeline_http_roundtrip(self) -> None:
        self.assertEqual(normalize_turso_url("libsql://my-db-org.turso.io/"), "https://my-db-org.turso.io")
        self.assertEqual(encode_hrana_arg(None), {"type": "null"})
        self.assertEqual(encode_hrana_arg(True), {"type": "integer", "value": "1"})
        self.assertEqual(encode_hrana_arg(42), {"type": "integer", "value": "42"})
        self.assertEqual(encode_hrana_arg(19.9), {"type": "float", "value": 19.9})
        self.assertEqual(encode_hrana_arg("abc"), {"type": "text", "value": "abc"})

        turso = TursoHTTPBackend("libsql://demo-org.turso.io", "tok_123")
        captured_requests = []

        def fake_urlopen(req, timeout=15):
            captured_requests.append((req.full_url, json.loads(req.data.decode("utf-8")), dict(req.headers)))
            return _FakeUrlopenResp(
                {
                    "results": [
                        {
                            "type": "ok",
                            "response": {
                                "type": "execute",
                                "result": {
                                    "cols": [
                                        {"name": "id", "decltype": "INTEGER"},
                                        {"name": "title", "decltype": "TEXT"},
                                    ],
                                    "rows": [
                                        [
                                            {"type": "integer", "value": "12"},
                                            {"type": "text", "value": "Mouse"},
                                        ]
                                    ],
                                    "last_insert_rowid": "12",
                                },
                            },
                        },
                        {"type": "ok", "response": {"type": "close"}},
                    ]
                }
            )

        with patch("promoradar.db.backend.urlopen", side_effect=fake_urlopen):
            rows = turso.fetchall("SELECT id, title FROM products WHERE id = ?", (12,))

        self.assertEqual(rows, [{"id": 12, "title": "Mouse"}])
        self.assertEqual(captured_requests[0][0], "https://demo-org.turso.io/v2/pipeline")
        self.assertEqual(captured_requests[0][1]["requests"][0]["stmt"]["args"][0], {"type": "integer", "value": "12"})


if __name__ == "__main__":
    unittest.main()
