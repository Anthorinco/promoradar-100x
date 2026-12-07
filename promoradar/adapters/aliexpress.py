"""Official AliExpress Open Platform / Portals Affiliate API adapter."""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from typing import Any

from promoradar.adapters.base import BaseMarketplaceAdapter
from promoradar.adapters.http_client import HttpClient
from promoradar.config import AppConfig
from promoradar.engine.tax_br import UsdBrlRateProvider, estimate_remessa_conforme
from promoradar.models import Deal, Marketplace

ALIEXPRESS_GATEWAY_URL = "https://api-sg.aliexpress.com/sync"


def build_aliexpress_signature(params: dict[str, Any], app_secret: str) -> str:
    """
    Compute HMAC-SHA256 signature for AliExpress Open Platform.

    Steps: sort keys lexicographically (excluding 'sign'), concatenate key+value
    without separators, HMAC-SHA256 with app_secret, uppercase hex.
    """
    sorted_items = sorted(
        (str(k), str(v))
        for k, v in params.items()
        if k != "sign" and v is not None
    )
    concatenated = "".join(f"{k}{v}" for k, v in sorted_items)
    digest = hmac.new(
        app_secret.encode("utf-8"),
        concatenated.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).hexdigest()
    return digest.upper()


def _parse_pct_to_rate(raw: Any) -> float:
    if raw is None or raw == "":
        return 0.0
    cleaned = str(raw).replace("%", "").strip()
    val = float(cleaned)
    return val / 100.0 if "%" in str(raw) or val > 1.0 else max(0.0, val)


def _parse_money(raw: Any) -> float:
    if raw is None or raw == "":
        return 0.0
    match = re.search(r"\d+(?:[.,]\d+)?", str(raw))
    if not match:
        return 0.0
    return float(match.group(0).replace(",", "."))


def _evaluate_rate_to_stars(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    pct = _parse_money(raw)
    if pct <= 0:
        return None
    if pct <= 5.0:
        return round(pct, 2)
    return round(min(5.0, (pct / 100.0) * 5.0), 2)


class AliExpressAdapter(BaseMarketplaceAdapter):
    """AliExpress Affiliate API client with Brazilian Remessa Conforme awareness."""

    marketplace = Marketplace.ALIEXPRESS

    def __init__(
        self,
        config: AppConfig,
        http: HttpClient | None = None,
        rate_provider: UsdBrlRateProvider | None = None,
    ) -> None:
        self.config = config
        self.http = http or HttpClient()
        self.rate_provider = rate_provider or UsdBrlRateProvider(
            fallback_rate=config.usd_brl_rate,
            auto_fetch=config.usd_brl_auto and (http is None),
        )

    def is_configured(self) -> bool:
        return bool(self.config.aliexpress_app_key and self.config.aliexpress_app_secret)

    def _call_method(self, method: str, business_params: dict[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "method": method,
            "app_key": self.config.aliexpress_app_key,
            "sign_method": "sha256",
            "timestamp": str(int(time.time() * 1000)),
            "v": "2.0",
            "format": "json",
        }
        payload.update({k: str(v) for k, v in business_params.items() if v is not None})
        payload["sign"] = build_aliexpress_signature(payload, self.config.aliexpress_app_secret)
        resp = self.http.post_form(ALIEXPRESS_GATEWAY_URL, payload)
        if isinstance(resp, dict) and resp.get("error_response"):
            raise RuntimeError(f"AliExpress API error: {resp['error_response']}")
        return resp

    def fetch_deals(self, keywords: list[str], limit_per_keyword: int = 10) -> list[Deal]:
        if not self.is_configured():
            return []
        current_usd_rate = self.rate_provider.get_rate()
        deals_by_id: dict[str, Deal] = {}
        page_size = min(50, max(1, int(limit_per_keyword)))
        for kw in keywords:
            params: dict[str, Any] = {
                "keywords": kw,
                "ship_to_country": "BR",
                "target_currency": "USD",
                "target_language": "PT",
                "page_no": 1,
                "page_size": page_size,
                "fields": (
                    "product_id,product_title,sale_price,original_price,"
                    "commission_rate,hot_product_commission_rate,"
                    "product_main_image_url,product_detail_url,promotion_link,"
                    "shop_title,evaluate_rate,lastestVolume"
                ),
            }
            if self.config.aliexpress_tracking_id:
                params["tracking_id"] = self.config.aliexpress_tracking_id

            resp = self._call_method("aliexpress.affiliate.hotproduct.query", params)
            products = self._extract_products(resp)
            for item in products:
                pid = str(item.get("product_id") or "").strip()
                if not pid or pid in deals_by_id:
                    continue
                price_usd = _parse_money(item.get("app_sale_price") or item.get("sale_price"))
                if price_usd <= 0:
                    continue
                tax_est = estimate_remessa_conforme(
                    price_usd,
                    usd_brl_rate=current_usd_rate,
                    icms_rate=self.config.br_icms_rate,
                )
                orig_usd = _parse_money(item.get("original_price"))
                orig_brl = (
                    round(orig_usd * current_usd_rate, 2)
                    if orig_usd > price_usd
                    else None
                )
                comm_rate = max(
                    _parse_pct_to_rate(item.get("hot_product_commission_rate")),
                    _parse_pct_to_rate(item.get("commission_rate")),
                )
                deals_by_id[pid] = Deal(
                    marketplace=Marketplace.ALIEXPRESS,
                    external_id=pid,
                    title=str(item.get("product_title") or "Oferta AliExpress").strip(),
                    url=str(item.get("product_detail_url") or "https://pt.aliexpress.com").strip(),
                    affiliate_url=str(item.get("promotion_link") or "").strip() or None,
                    price_brl=tax_est.price_brl,
                    original_price_brl=orig_brl,
                    image_url=item.get("product_main_image_url"),
                    category=kw,
                    seller_name=str(item.get("shop_title") or ""),
                    seller_rating=_evaluate_rate_to_stars(item.get("evaluate_rate")),
                    sales_count=int(_parse_money(item.get("lastestVolume"))),
                    commission_rate=comm_rate,
                    is_international=True,
                    price_usd=price_usd,
                    tax_estimate=tax_est,
                    raw_metadata=item,
                )
        return list(deals_by_id.values())

    @staticmethod
    def _extract_products(resp: dict[str, Any]) -> list[dict[str, Any]]:
        for key in (
            "aliexpress_affiliate_hotproduct_query_response",
            "aliexpress_affiliate_product_query_response",
        ):
            if key in resp:
                result = resp[key].get("resp_result", {}).get("result", {})
                products = result.get("products", {}).get("product", [])
                if isinstance(products, list):
                    return products
        return []

    def build_affiliate_link(self, url: str, sub_id: str | None = None) -> str:
        if not self.is_configured() or not self.config.aliexpress_tracking_id:
            return url
        resp = self._call_method(
            "aliexpress.affiliate.link.generate",
            {
                "promotion_link_type": "0",
                "source_values": url,
                "tracking_id": self.config.aliexpress_tracking_id,
            },
        )
        root = resp.get("aliexpress_affiliate_link_generate_response", {})
        links = (
            root.get("resp_result", {})
            .get("result", {})
            .get("promotion_links", {})
            .get("promotion_link", [])
        )
        if links and isinstance(links, list):
            promo = links[0].get("promotion_link")
            if promo:
                return str(promo).strip()
        return url
