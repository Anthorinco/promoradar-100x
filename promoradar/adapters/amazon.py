"""Official Amazon Creators API (OAuth 2.0, 2026) adapter + SiteStripe tag fallback."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from promoradar.adapters.base import BaseMarketplaceAdapter
from promoradar.adapters.http_client import HttpClient
from promoradar.config import AppConfig
from promoradar.models import Deal, Marketplace

AMAZON_TOKEN_URL = "https://api.amazon.com/auth/o2/token"
AMAZON_SEARCH_ITEMS_URL = "https://creatorsapi.amazon/catalog/v1/searchItems"


def append_amazon_tag(url: str, partner_tag: str) -> str:
    """Attach partner tag query parameter to an Amazon product URL."""
    if not partner_tag:
        return url
    parsed = urlparse(url.strip())
    if "amzn.to" in parsed.netloc.lower():
        return url
    query_pairs = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != "tag"]
    query_pairs.append(("tag", partner_tag))
    new_query = urlencode(query_pairs)
    return urlunparse(parsed._replace(query=new_query))


class AmazonCreatorsAdapter(BaseMarketplaceAdapter):
    """Amazon Creators API adapter replacing retired PA-API 5.0."""

    marketplace = Marketplace.AMAZON

    def __init__(
        self,
        config: AppConfig,
        http: HttpClient | None = None,
        token_url: str = AMAZON_TOKEN_URL,
    ) -> None:
        self.config = config
        self.http = http or HttpClient()
        self.token_url = token_url
        self._cached_token: str | None = None
        self._token_expires_at: float = 0.0

    def is_configured(self) -> bool:
        return bool(
            self.config.amazon_client_id
            and self.config.amazon_client_secret
            and self.config.amazon_partner_tag
        )

    def _get_access_token(self) -> str:
        now = time.time()
        if self._cached_token and now < self._token_expires_at:
            return self._cached_token
        payload = {
            "grant_type": "client_credentials",
            "client_id": self.config.amazon_client_id,
            "client_secret": self.config.amazon_client_secret,
            "scope": "creatorsapi::default",
        }
        resp = self.http.post_json(self.token_url, payload)
        token = str(resp.get("access_token") or "").strip()
        if not token:
            raise RuntimeError(f"Amazon OAuth2 token missing in response: {resp}")
        expires_in = int(resp.get("expires_in") or 3600)
        self._cached_token = token
        self._token_expires_at = now + max(60, expires_in - 60)
        return token

    def fetch_deals(self, keywords: list[str], limit_per_keyword: int = 10) -> list[Deal]:
        if not self.is_configured():
            return []
        token = self._get_access_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "x-marketplace": self.config.amazon_marketplace,
        }
        deals_by_asin: dict[str, Deal] = {}
        item_count = min(10, max(1, int(limit_per_keyword)))

        for kw in keywords:
            body: dict[str, Any] = {
                "partnerTag": self.config.amazon_partner_tag,
                "partnerType": "Associates",
                "keywords": kw,
                "itemCount": item_count,
                "resources": [
                    "itemInfo.title",
                    "itemInfo.byLineInfo",
                    "images.primary.large",
                    "offersV2.listings.price",
                ],
            }
            resp = self.http.post_json(AMAZON_SEARCH_ITEMS_URL, body, headers=headers)
            items = (resp.get("searchResult") or {}).get("items") or []
            for item in items:
                asin = str(item.get("asin") or "").strip()
                if not asin or asin in deals_by_asin:
                    continue
                deal = self._item_to_deal(item, category=kw)
                if deal is not None:
                    deals_by_asin[asin] = deal
        return list(deals_by_asin.values())

    def _item_to_deal(self, item: dict[str, Any], category: str) -> Deal | None:
        asin = str(item.get("asin") or "").strip()
        title = (
            item.get("itemInfo", {})
            .get("title", {})
            .get("displayValue", "")
            .strip()
        )
        listings = (item.get("offersV2") or {}).get("listings") or []
        if not listings:
            return None
        price_obj = listings[0].get("price") or {}
        money = price_obj.get("money") or price_obj
        amount = float(money.get("amount") or 0.0)
        if amount <= 0:
            return None

        saving_basis = price_obj.get("savingBasis") or {}
        orig_money = saving_basis.get("money") or saving_basis
        orig_amount = float(orig_money.get("amount") or 0.0)
        original_price = orig_amount if orig_amount > amount else None

        image_url = (
            item.get("images", {})
            .get("primary", {})
            .get("large", {})
            .get("url")
        )
        detail_url = str(
            item.get("detailPageURL")
            or f"https://{self.config.amazon_marketplace}/dp/{asin}"
        )
        affiliate_url = append_amazon_tag(detail_url, self.config.amazon_partner_tag)
        brand = (
            item.get("itemInfo", {})
            .get("byLineInfo", {})
            .get("brand", {})
            .get("displayValue", "")
        )
        return Deal(
            marketplace=Marketplace.AMAZON,
            external_id=asin,
            title=title or f"Amazon {asin}",
            url=detail_url,
            affiliate_url=affiliate_url,
            price_brl=round(amount, 2),
            original_price_brl=round(original_price, 2) if original_price else None,
            image_url=image_url,
            category=category,
            seller_name=brand or "Amazon Brasil",
            seller_rating=4.8,
            sales_count=50,
            commission_rate=0.08,
            free_shipping=amount >= 79.0,
            raw_metadata=item,
        )

    def build_affiliate_link(self, url: str, sub_id: str | None = None) -> str:
        return append_amazon_tag(url, self.config.amazon_partner_tag)
