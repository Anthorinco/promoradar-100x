"""Official Shopee Brasil Affiliate GraphQL API adapter."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from promoradar.adapters.base import BaseMarketplaceAdapter
from promoradar.adapters.http_client import HttpClient
from promoradar.config import AppConfig
from promoradar.models import Deal, Marketplace

SHOPEE_BR_GRAPHQL_URL = "https://open-api.affiliate.shopee.com.br/graphql"

_PRODUCT_OFFER_QUERY = """
query ProductOffer($keyword: String, $page: Int, $limit: Int) {
  productOfferV2(keyword: $keyword, listType: 0, sortType: 2, page: $page, limit: $limit) {
    nodes {
      itemId
      productName
      priceMin
      priceMax
      priceDiscountRate
      commissionRate
      commission
      sellerCommissionRate
      shopeeCommissionRate
      sales
      ratingStar
      shopName
      imageUrl
      productLink
      offerLink
    }
  }
}
""".strip()

_SHORT_LINK_MUTATION = """
mutation GenerateShortLink($originUrl: String!, $subIds: [String]) {
  generateShortLink(input: { originUrl: $originUrl, subIds: $subIds }) {
    shortLink
  }
}
""".strip()


def build_shopee_auth_header(
    app_id: str,
    app_secret: str,
    payload_str: str,
    timestamp: int | None = None,
) -> str:
    """
    Build Shopee GraphQL SHA256 Authorization header.

    Formula: SHA256(AppId + Timestamp + Payload + Secret)
    """
    ts = int(timestamp if timestamp is not None else time.time())
    factor = f"{app_id}{ts}{payload_str}{app_secret}"
    signature = hashlib.sha256(factor.encode("utf-8")).hexdigest()
    return f"SHA256 Credential={app_id},Timestamp={ts},Signature={signature}"


def _parse_rate(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    rate = float(str(value).replace("%", "").strip())
    return rate / 100.0 if rate > 1.0 else max(0.0, rate)


class ShopeeAdapter(BaseMarketplaceAdapter):
    """Shopee Brasil official Affiliate GraphQL client."""

    marketplace = Marketplace.SHOPEE

    def __init__(self, config: AppConfig, http: HttpClient | None = None) -> None:
        self.config = config
        self.http = http or HttpClient()

    def is_configured(self) -> bool:
        return bool(self.config.shopee_app_id and self.config.shopee_app_secret)

    def _graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        payload = {"query": query, "variables": variables}
        # Sign the exact compact JSON string transmitted in the HTTP body
        payload_str = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        auth_header = build_shopee_auth_header(
            self.config.shopee_app_id,
            self.config.shopee_app_secret,
            payload_str,
        )
        headers = {
            "Content-Type": "application/json",
            "Authorization": auth_header,
        }
        data = self.http.post_raw(SHOPEE_BR_GRAPHQL_URL, payload_str, headers=headers)
        if data.get("errors"):
            raise RuntimeError(f"Shopee GraphQL error: {data['errors']}")
        return data.get("data", {})

    def fetch_deals(self, keywords: list[str], limit_per_keyword: int = 10) -> list[Deal]:
        if not self.is_configured():
            return []
        deals_by_id: dict[str, Deal] = {}
        safe_limit = min(50, max(1, int(limit_per_keyword)))
        for kw in keywords:
            data = self._graphql(
                _PRODUCT_OFFER_QUERY,
                {"keyword": kw, "page": 1, "limit": safe_limit},
            )
            nodes = (data.get("productOfferV2") or {}).get("nodes") or []
            for node in nodes:
                item_id = str(node.get("itemId", "")).strip()
                if not item_id or item_id in deals_by_id:
                    continue
                price_min = float(node.get("priceMin") or 0.0)
                if price_min <= 0:
                    continue
                price_max = float(node.get("priceMax") or 0.0)
                discount_pct = float(node.get("priceDiscountRate") or 0.0)
                original_price = price_max if price_max > price_min else None
                if original_price is None and 0.0 < discount_pct < 95.0 and price_min > 0:
                    original_price = round(price_min / (1.0 - discount_pct / 100.0), 2)

                rating_raw = node.get("ratingStar")
                rating = float(rating_raw) if rating_raw not in (None, "") else None
                product_url = str(node.get("productLink") or "").strip()
                offer_url = str(node.get("offerLink") or "").strip() or None

                total_comm = _parse_rate(node.get("commissionRate"))
                extra_comm = _parse_rate(node.get("sellerCommissionRate"))
                shopee_comm = _parse_rate(node.get("shopeeCommissionRate"))
                base_comm = shopee_comm if shopee_comm > 0 else max(0.0, total_comm - extra_comm)

                deals_by_id[item_id] = Deal(
                    marketplace=Marketplace.SHOPEE,
                    external_id=item_id,
                    title=str(node.get("productName") or "Oferta Shopee").strip(),
                    url=product_url or offer_url or "https://shopee.com.br",
                    affiliate_url=offer_url,
                    price_brl=round(price_min, 2),
                    original_price_brl=original_price,
                    image_url=node.get("imageUrl"),
                    category=kw,
                    seller_name=str(node.get("shopName") or ""),
                    seller_rating=rating,
                    sales_count=int(node.get("sales") or 0),
                    commission_rate=base_comm,
                    seller_extra_commission_rate=extra_comm,
                    raw_metadata=node,
                )
        return list(deals_by_id.values())

    def build_affiliate_link(self, url: str, sub_id: str | None = None) -> str:
        if not self.is_configured():
            return url
        sub_ids = list(self.config.shopee_sub_ids)
        if sub_id:
            sub_ids = [sub_id] + [s for s in sub_ids if s != sub_id]
        data = self._graphql(
            _SHORT_LINK_MUTATION,
            {"originUrl": url, "subIds": sub_ids[:5]},
        )
        short = (data.get("generateShortLink") or {}).get("shortLink")
        return str(short).strip() if short else url
