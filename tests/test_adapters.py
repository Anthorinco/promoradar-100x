"""Offline mocked tests for Shopee, AliExpress, Amazon Creators, Lomadee/Awin, and Hybrid Intake."""

from __future__ import annotations

import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path

from promoradar.adapters.affiliate_networks import (
    CuratedFeedAdapter,
    build_awin_deeplink,
    build_lomadee_deeplink,
)
from promoradar.adapters.aliexpress import AliExpressAdapter, build_aliexpress_signature
from promoradar.adapters.amazon import AmazonCreatorsAdapter, append_amazon_tag
from promoradar.adapters.http_client import HttpStatusError
from promoradar.adapters.hybrid_intake import HybridIntakeService
from promoradar.adapters.public_deals import PublicDealsAdapter
from promoradar.adapters.shopee import ShopeeAdapter, build_shopee_auth_header
from promoradar.config import AppConfig
from promoradar.models import Marketplace


class FakeHttpClient:
    """Deterministic stub replacing network HTTP requests."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.next_responses: list[object] = []

    def queue(self, value: object) -> None:
        self.next_responses.append(value)

    def _pop(self, kind: str, url: str, data: dict) -> object:
        self.calls.append((kind, url, data))
        if not self.next_responses:
            raise AssertionError("No fake HTTP response queued")
        item = self.next_responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def post_raw(self, url: str, raw_body: str, *, headers=None):
        return self._pop("post_raw", url, {"raw_body": raw_body, "headers": headers or {}})

    def post_json(self, url: str, payload: dict, *, headers=None):
        return self._pop("post_json", url, {"payload": payload, "headers": headers or {}})

    def post_form(self, url: str, form_data: dict, *, headers=None):
        return self._pop("post_form", url, {"form_data": form_data, "headers": headers or {}})

    def get_text(self, url: str, *, headers=None):
        return self._pop("get_text", url, {"headers": headers or {}})

    def get_json(self, url: str, *, headers=None):
        return self._pop("get_json", url, {"headers": headers or {}})


class AdapterTests(unittest.TestCase):
    def test_shopee_sha256_signature_and_fetch_deals(self) -> None:
        payload_str = '{"query":"q","variables":{}}'
        header = build_shopee_auth_header("12345", "sec_xyz", payload_str, timestamp=1700000000)
        expected_sig = hashlib.sha256(f"123451700000000{payload_str}sec_xyz".encode("utf-8")).hexdigest()
        self.assertEqual(header, f"SHA256 Credential=12345,Timestamp=1700000000,Signature={expected_sig}")

        cfg = AppConfig(shopee_app_id="12345", shopee_app_secret="sec_xyz", shopee_sub_ids=["tg", "vip"])
        http = FakeHttpClient()
        http.queue(
            {
                "data": {
                    "productOfferV2": {
                        "nodes": [
                            {
                                "itemId": "000bad",
                                "productName": "Item Quebrado Sem Preco",
                                "priceMin": "0",
                                "priceMax": "0",
                                "priceDiscountRate": "0",
                                "commissionRate": "0.10",
                                "sales": "100",
                                "ratingStar": "4.8",
                                "shopName": "Loja",
                                "productLink": "https://shopee.com.br/bad-i.1.2",
                            },
                            {
                                "itemId": "987654",
                                "productName": "Mouse Gamer Sem Fio",
                                "priceMin": "129.90",
                                "priceMax": "199.90",
                                "priceDiscountRate": "35",
                                "commissionRate": "0.12",
                                "sellerCommissionRate": "0.04",
                                "sales": "450",
                                "ratingStar": "4.9",
                                "shopName": "Loja Top",
                                "imageUrl": "https://img/mouse.jpg",
                                "productLink": "https://shopee.com.br/mouse-i.1.987654",
                                "offerLink": "https://shope.ee/abc123",
                            },
                        ]
                    }
                }
            }
        )
        http.queue({"data": {"generateShortLink": {"shortLink": "https://shope.ee/short99"}}})

        adapter = ShopeeAdapter(cfg, http=http)  # type: ignore[arg-type]
        deals = adapter.fetch_deals(["mouse"], limit_per_keyword=5)
        self.assertEqual(len(deals), 1)
        self.assertEqual(deals[0].marketplace, Marketplace.SHOPEE)
        self.assertEqual(deals[0].price_brl, 129.90)
        self.assertAlmostEqual(deals[0].commission_rate, 0.08)
        self.assertAlmostEqual(deals[0].seller_extra_commission_rate, 0.04)

        # Verify signed raw JSON string is compact and matches Authorization header
        raw_sent = http.calls[0][2]["raw_body"]
        auth_sent = http.calls[0][2]["headers"]["Authorization"]
        self.assertIn("Signature=", auth_sent)
        self.assertNotIn('": ', raw_sent)
        self.assertNotIn('", "', raw_sent)
        ts_part = [p.split("=", 1)[1] for p in auth_sent.split(",") if p.startswith("Timestamp=")][0]
        sig_part = [p.split("=", 1)[1] for p in auth_sent.split(",") if p.startswith("Signature=")][0]
        recomputed = hashlib.sha256(f"12345{ts_part}{raw_sent}sec_xyz".encode("utf-8")).hexdigest()
        self.assertEqual(sig_part, recomputed)

        short = adapter.build_affiliate_link("https://shopee.com.br/mouse-i.1.987654", sub_id="tech")
        self.assertEqual(short, "https://shope.ee/short99")

    def test_aliexpress_hmac_signature_and_tax_enrichment(self) -> None:
        params = {"b": "2", "a": "1", "sign": "ignored"}
        sig = build_aliexpress_signature(params, "secret_key")
        expected = hmac.new(b"secret_key", b"a1b2", hashlib.sha256).hexdigest().upper()
        self.assertEqual(sig, expected)

        cfg = AppConfig(
            aliexpress_app_key="ak1",
            aliexpress_app_secret="sec1",
            aliexpress_tracking_id="track1",
            usd_brl_rate=5.0,
            br_icms_rate=0.17,
        )
        http = FakeHttpClient()
        http.queue(
            {
                "aliexpress_affiliate_hotproduct_query_response": {
                    "resp_result": {
                        "result": {
                            "products": {
                                "product": [
                                    {
                                        "product_id": "1005001",
                                        "product_title": "Baseus 65W GaN",
                                        "sale_price": "20.00",
                                        "original_price": "40.00",
                                        "hot_product_commission_rate": "9.5%",
                                        "product_main_image_url": "https://img/gan.jpg",
                                        "product_detail_url": "https://pt.aliexpress.com/item/1005001.html",
                                        "promotion_link": "https://s.click.aliexpress.com/e/123",
                                        "shop_title": "Baseus Store",
                                        "evaluate_rate": "96.0%",
                                        "lastestVolume": 1200,
                                    }
                                ]
                            }
                        }
                    }
                }
            }
        )
        http.queue(
            {
                "aliexpress_affiliate_link_generate_response": {
                    "resp_result": {
                        "result": {
                            "promotion_links": {
                                "promotion_link": [{"promotion_link": "https://s.click.aliexpress.com/e/newlink"}]
                            }
                        }
                    }
                }
            }
        )

        adapter = AliExpressAdapter(cfg, http=http)  # type: ignore[arg-type]
        deals = adapter.fetch_deals(["gan"], limit_per_keyword=5)
        self.assertEqual(len(deals), 1)
        d = deals[0]
        self.assertTrue(d.is_international)
        self.assertIsNotNone(d.tax_estimate)
        self.assertTrue(d.tax_estimate.is_under_50_usd)
        self.assertEqual(d.price_brl, 100.0)
        self.assertAlmostEqual(d.commission_rate, 0.095)
        self.assertAlmostEqual(d.seller_rating or 0, 4.8)

        gen = adapter.build_affiliate_link("https://pt.aliexpress.com/item/1005001.html")
        self.assertEqual(gen, "https://s.click.aliexpress.com/e/newlink")

        http.queue({"error_response": {"code": "InvalidSignature", "msg": "bad sign"}})
        with self.assertRaises(RuntimeError):
            adapter.fetch_deals(["gan"], limit_per_keyword=1)

    def test_amazon_creators_api_oauth2_and_lower_camel_case(self) -> None:
        cfg = AppConfig(
            amazon_client_id="cid",
            amazon_client_secret="csec",
            amazon_partner_tag="meutag-20",
            amazon_marketplace="www.amazon.com.br",
        )
        http = FakeHttpClient()
        http.queue({"access_token": "Atc|token123", "expires_in": 3600})
        http.queue(
            {
                "searchResult": {
                    "items": [
                        {
                            "asin": "B09WNK39JN",
                            "detailPageURL": "https://www.amazon.com.br/dp/B09WNK39JN",
                            "itemInfo": {
                                "title": {"displayValue": "Echo Pop"},
                                "byLineInfo": {"brand": {"displayValue": "Amazon"}},
                            },
                            "images": {"primary": {"large": {"url": "https://img/echo.jpg"}}},
                            "offersV2": {
                                "listings": [
                                    {
                                        "price": {
                                            "money": {"amount": 189.0},
                                            "savingBasis": {"money": {"amount": 349.0}},
                                        }
                                    }
                                ]
                            },
                        }
                    ]
                }
            }
        )

        adapter = AmazonCreatorsAdapter(cfg, http=http)  # type: ignore[arg-type]
        deals = adapter.fetch_deals(["echo"], limit_per_keyword=3)
        self.assertEqual(len(deals), 1)
        self.assertIn("tag=meutag-20", deals[0].affiliate_url or "")

        search_call_payload = http.calls[1][2]["payload"]
        search_call_headers = http.calls[1][2]["headers"]
        self.assertEqual(http.calls[0][0], "post_form")
        self.assertEqual(search_call_headers["x-marketplace"], "www.amazon.com.br")
        self.assertIn("partnerTag", search_call_payload)
        self.assertIn("itemCount", search_call_payload)
        self.assertIn("offersV2.listings.price", search_call_payload["resources"])

        tagged = append_amazon_tag("https://www.amazon.com.br/dp/B09WNK39JN?ref=abc", "meutag-20")
        self.assertIn("tag=meutag-20", tagged)

    def test_lomadee_awin_and_curated_feed_adapter(self) -> None:
        lm = build_lomadee_deeplink("canal-x", "https://www.magazineluiza.com.br/p/1", sub_id="tg")
        self.assertTrue(lm.startswith("https://lmdee.link/deep/canal-x?url="))
        self.assertIn("mdasc=tg", lm)

        aw = build_awin_deeplink("17729", "999111", "https://www.kabum.com.br/p/2", clickref="tech")
        self.assertIn("awinmid=17729", aw)
        self.assertIn("awinaffid=999111", aw)
        self.assertIn("clickref=tech", aw)

        with tempfile.TemporaryDirectory() as tmp:
            feed_path = Path(tmp) / "feed.json"
            feed_path.write_text(
                json.dumps(
                    [
                        {
                            "title": "Headset KaBuM",
                            "url": "https://www.kabum.com.br/produto/1",
                            "price_brl": 149.9,
                            "original_price_brl": 299.9,
                        },
                        {
                            "title": "Air Fryer Magalu",
                            "url": "https://www.magazineluiza.com.br/produto/2",
                            "price_brl": 249.9,
                        },
                    ]
                ),
                encoding="utf-8",
            )
            cfg = AppConfig(
                lomadee_channel="canal-x",
                awin_publisher_id="999111",
                awin_merchant_map={"kabum.com.br": "17729"},
                curated_feeds=[str(feed_path)],
            )
            adapter = CuratedFeedAdapter(cfg)
            deals = adapter.fetch_deals([])
            self.assertEqual(len(deals), 2)
            self.assertIn("awin1.com/cread.php", deals[0].affiliate_url or "")
            self.assertIn("lmdee.link/deep/canal-x", deals[1].affiliate_url or "")

    def test_curated_feed_csv_and_rss_and_env_loader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "deals.csv"
            csv_path.write_text(
                "title,url,price_brl,original_price_brl,coupon_code\n"
                "Monitor LG 27,https://www.kabum.com.br/produto/99,899.90,1299.90,MON10\n",
                encoding="utf-8",
            )
            rss_path = Path(tmp) / "deals.xml"
            rss_path.write_text(
                "<rss><channel><item><title>Aspirador Robo</title>"
                "<link>https://www.magazineluiza.com.br/p/77</link>"
                "<price>499.00</price></item></channel></rss>",
                encoding="utf-8",
            )
            cfg = AppConfig(
                lomadee_channel="canal-x",
                awin_publisher_id="999111",
                awin_merchant_map={"kabum.com.br": "17729"},
                curated_feeds=[str(csv_path), str(rss_path)],
            )
            deals = CuratedFeedAdapter(cfg).fetch_deals([])
            self.assertEqual(len(deals), 2)
            self.assertEqual(deals[0].coupon_code, "MON10")
            self.assertIn("awin1.com/cread.php", deals[0].affiliate_url or "")
            self.assertIn("lmdee.link/deep/canal-x", deals[1].affiliate_url or "")

    def test_hybrid_intake_gracefully_handles_403_and_parses_200_og_tags(self) -> None:
        cfg = AppConfig(amazon_partner_tag="tag-20")
        http = FakeHttpClient()
        # 403 on ML should NOT fail when admin provides title and price
        http.queue(HttpStatusError(403, "PolicyAgent forbidden", url="https://www.mercadolivre.com.br/p/1"))
        intake = HybridIntakeService(cfg, http=http)  # type: ignore[arg-type]
        self.assertIsNone(intake.try_fetch_public_metadata("https://www.mercadolivre.com.br/p/1"))

        deal_ml = intake.parse_admin_command(
            "https://www.mercadolivre.com.br/p/1 | Air Fryer Philco | 219,90 | 429,90 | CASA10 | https://mercadolivre.com/sec/abc"
        )
        self.assertEqual(deal_ml.marketplace, Marketplace.MERCADO_LIVRE)
        self.assertEqual(deal_ml.price_brl, 219.90)
        self.assertEqual(deal_ml.affiliate_url, "https://mercadolivre.com/sec/abc")
        self.assertEqual(deal_ml.coupon_code, "CASA10")

        # HTTP 200 public OpenGraph extraction
        http.queue(
            (
                200,
                '<html><head><meta property="og:title" content="Kindle 11 Geracao">'
                '<meta property="og:image" content="https://img/kindle.jpg">'
                '<meta property="product:price:amount" content="399.00"></head></html>',
            )
        )
        deal_amz = intake.parse_admin_command("https://www.amazon.com.br/dp/B09SWW583J")
        self.assertEqual(deal_amz.marketplace, Marketplace.AMAZON)
        self.assertEqual(deal_amz.title, "Kindle 11 Geracao")
        self.assertEqual(deal_amz.price_brl, 399.00)
        self.assertIn("tag=tag-20", deal_amz.affiliate_url or "")

    def test_public_deals_adapter_parses_tecnoblog_rss_and_steam_specials(self) -> None:
        self.assertFalse(PublicDealsAdapter(AppConfig()).is_configured())

        sample_rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
          <channel>
            <item>
              <title>Artigo comum sem achado</title>
              <link>https://tecnoblog.net/noticias/artigo-comum/</link>
            </item>
            <item>
              <title>Chega pro Natal: Echo Spot fica mais barato no Mercado Livre</title>
              <link>https://tecnoblog.net/achados/echo-spot-ml/</link>
              <content:encoded><![CDATA[
                <div class="widget-produto">
                  <span class="logo"><img src="ml.png" alt="Mercado Livre"></span>
                  <div class="imagem"><a href="https://tecno.click/a33"><img src="https://files.tecnoblog.net/wp-content/uploads/echo.jpg"></a></div>
                  <div class="widget-info-container">
                    <div class="widget-info">
                      <a href="https://tecno.click/a33" class="title tb-block-link">Echo Spot (2024)</a>
                      <a href="https://tecno.click/a33" class="price tb-block-link">R$ 479,00</a>
                    </div>
                    <div class="discount"><s>R$ 899,00</s><b>47% OFF</b></div>
                  </div>
                </div>
              ]]></content:encoded>
            </item>
          </channel>
        </rss>"""

        sample_steam = {
            "specials": {
                "items": [
                    {
                        "id": 361420,
                        "name": "ASTRONEER",
                        "discounted": True,
                        "discount_percent": 90,
                        "original_price": 8899,
                        "final_price": 889,
                        "currency": "BRL",
                        "header_image": "https://cdn.example/astroneer.jpg",
                    }
                ]
            }
        }

        cfg = AppConfig(enable_public_deals=True)
        http = FakeHttpClient()
        http.queue((200, sample_rss))
        http.queue(sample_steam)

        adapter = PublicDealsAdapter(cfg, http=http)  # type: ignore[arg-type]
        self.assertTrue(adapter.is_configured())
        deals = adapter.fetch_deals([], limit_per_keyword=5)
        self.assertEqual(len(deals), 2)

        tb_deal, steam_deal = deals
        self.assertEqual(tb_deal.marketplace, Marketplace.MERCADO_LIVRE)
        self.assertEqual(tb_deal.title, "Echo Spot (2024)")
        self.assertEqual(tb_deal.price_brl, 479.0)
        self.assertEqual(tb_deal.original_price_brl, 899.0)
        self.assertEqual(tb_deal.image_url, "https://files.tecnoblog.net/wp-content/uploads/echo.jpg")
        self.assertEqual(tb_deal.url, "https://tecnoblog.net/achados/echo-spot-ml/")
        self.assertNotIn("tecno.click", tb_deal.affiliate_url or "")

        self.assertEqual(steam_deal.marketplace, Marketplace.OTHER)
        self.assertEqual(steam_deal.seller_name, "Steam Brasil")
        self.assertEqual(steam_deal.price_brl, 8.89)
        self.assertEqual(steam_deal.original_price_brl, 88.99)
        self.assertEqual(steam_deal.url, "https://store.steampowered.com/app/361420/")


if __name__ == "__main__":
    unittest.main()
