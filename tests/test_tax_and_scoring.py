"""Tests for Brazilian Remessa Conforme taxes, topic categorization, and deal scoring."""

from __future__ import annotations

import unittest

from promoradar.config import AppConfig
from promoradar.engine.categorizer import classify_topic
from promoradar.engine.copywriter import clean_marketplace_title
from promoradar.engine.scorer import DealScorer
from promoradar.engine.tax_br import estimate_remessa_conforme
from promoradar.models import Deal, Marketplace, PriceStats, TopicKey


class TaxAndScoringTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = AppConfig(min_score_to_post=60.0)
        self.scorer = DealScorer(self.config)

    def test_remessa_conforme_under_and_at_50_usd(self) -> None:
        est = estimate_remessa_conforme(50.0, usd_brl_rate=5.0, icms_rate=0.17)
        self.assertTrue(est.is_under_50_usd)
        self.assertEqual(est.import_tax_brl, 0.0)
        self.assertEqual(est.price_brl, 250.0)
        # ICMS "por dentro" at 17%: 250 / 0.83 = 301.20
        self.assertAlmostEqual(est.total_landed_brl, 301.20, places=2)
        self.assertAlmostEqual(est.effective_tax_pct, 20.48, places=2)

    def test_remessa_conforme_above_50_usd_with_30_usd_deduction(self) -> None:
        est = estimate_remessa_conforme(100.0, usd_brl_rate=5.0, icms_rate=0.17)
        self.assertFalse(est.is_under_50_usd)
        # 60% of 100 - 30 = 30 USD -> R$ 150.00
        self.assertEqual(est.import_tax_brl, 150.0)
        # Base with II = 130 USD -> / 0.83 = 156.6265 USD -> R$ 783.13
        self.assertAlmostEqual(est.total_landed_brl, 783.13, places=2)
        self.assertGreater(est.effective_tax_pct, 50.0)

    def test_fake_discount_metade_do_dobro_is_rejected(self) -> None:
        deal = Deal(
            marketplace=Marketplace.SHOPEE,
            external_id="fake1",
            title="Smartwatch Inflado",
            url="https://shopee.com.br/p/1",
            price_brl=199.90,
            original_price_brl=499.90,  # claims 60% off
            seller_rating=4.8,
            sales_count=200,
            commission_rate=0.10,
        )
        stats = PriceStats(samples=5, avg_30d=195.00, min_ever=189.00, max_30d=205.00)
        scored = self.scorer.score_deal(deal, stats)
        self.assertFalse(scored.eligible)
        self.assertTrue(scored.breakdown.is_fake_discount)
        self.assertIn("metade do dobro", (scored.rejection_reason or "").lower())

    def test_historical_low_gets_high_score_and_flash_topic(self) -> None:
        deal = Deal(
            marketplace=Marketplace.SHOPEE,
            external_id="real1",
            title="SSD NVMe Kingston 1TB",
            url="https://shopee.com.br/p/2",
            image_url="https://img/ssd.jpg",
            price_brl=250.00,
            original_price_brl=440.00,
            seller_rating=4.9,
            sales_count=1500,
            commission_rate=0.10,
            seller_extra_commission_rate=0.05,
            coupon_code="SSD30",
            free_shipping=True,
        )
        stats = PriceStats(samples=10, avg_30d=410.00, min_ever=280.00, max_30d=450.00)
        scored = self.scorer.score_deal(deal, stats)
        self.assertTrue(scored.eligible)
        self.assertTrue(scored.breakdown.is_historical_low)
        self.assertEqual(scored.topic, TopicKey.FLASH)
        self.assertGreaterEqual(scored.score, 85.0)
        self.assertEqual(scored.breakdown.estimated_commission_brl, 37.50)

    def test_low_rating_and_ml_red_reputation_rejected(self) -> None:
        low_rating = Deal(
            marketplace=Marketplace.SHOPEE,
            external_id="bad1",
            title="Cabo Genérico",
            url="https://shopee.com.br/p/3",
            price_brl=20.0,
            seller_rating=3.9,
            sales_count=50,
        )
        self.assertFalse(self.scorer.score_deal(low_rating, PriceStats()).eligible)

        red_ml = Deal(
            marketplace=Marketplace.MERCADO_LIVRE,
            external_id="bad2",
            title="Fone ML Vendedor Vermelho",
            url="https://www.mercadolivre.com.br/p/4",
            price_brl=100.0,
            seller_rating=4.6,
            seller_reputation="red",
            sales_count=100,
            is_admin_curated=True,
        )
        scored_ml = self.scorer.score_deal(red_ml, PriceStats())
        self.assertFalse(scored_ml.eligible)
        self.assertIn("vermelha", (scored_ml.rejection_reason or "").lower())

    def test_international_over_50_usd_rejected_without_exceptional_drop(self) -> None:
        tax = estimate_remessa_conforme(140.0, usd_brl_rate=5.8, icms_rate=0.17)
        deal = Deal(
            marketplace=Marketplace.ALIEXPRESS,
            external_id="ali_high",
            title="Mini PC Caro",
            url="https://pt.aliexpress.com/item/1.html",
            price_brl=tax.price_brl,
            original_price_brl=tax.total_landed_brl * 1.1,
            seller_rating=4.8,
            sales_count=200,
            is_international=True,
            price_usd=140.0,
            tax_estimate=tax,
        )
        scored = self.scorer.score_deal(deal, PriceStats())
        self.assertFalse(scored.eligible)
        self.assertIn("us$ 50", (scored.rejection_reason or "").lower())

    def test_categorizer_routes_by_niche(self) -> None:
        ate50 = Deal(marketplace=Marketplace.SHOPEE, external_id="a", title="Garrafa Inox", url="https://x", price_brl=39.9)
        tech = Deal(marketplace=Marketplace.SHOPEE, external_id="b", title="Mouse Sem Fio Gamer", url="https://x", price_brl=149.9)
        casa = Deal(marketplace=Marketplace.SHOPEE, external_id="c", title="Air Fryer Fritadeira", url="https://x", price_brl=229.9)
        beleza = Deal(marketplace=Marketplace.SHOPEE, external_id="d", title="Sérum Skincare Vitamina C", url="https://x", price_brl=79.9)

        self.assertEqual(classify_topic(ate50), TopicKey.ATE50)
        self.assertEqual(classify_topic(tech), TopicKey.TECH)
        self.assertEqual(classify_topic(casa), TopicKey.CASA)
        self.assertEqual(classify_topic(beleza), TopicKey.BELEZA)

    def test_clean_marketplace_title_removes_seo_spam(self) -> None:
        raw = "FONE BLUETOOTH FONE TWS [SUPER OFERTA ENVIO IMEDIATO] Original!!!"
        cleaned = clean_marketplace_title(raw)
        self.assertNotIn("SUPER OFERTA", cleaned)
        self.assertNotIn("!!!", cleaned)
        self.assertEqual(cleaned.lower().count("fone"), 1)


if __name__ == "__main__":
    unittest.main()
