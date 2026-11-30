"""Official affiliate network deep links (Lomadee & Awin) and curated feed ingestion."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import quote

from promoradar.adapters.base import BaseMarketplaceAdapter, detect_marketplace, extract_domain
from promoradar.adapters.http_client import HttpClient
from promoradar.config import AppConfig
from promoradar.models import Deal, Marketplace


def build_lomadee_deeplink(channel: str, destination_url: str, sub_id: str = "") -> str:
    """
    Build official Lomadee deep link.

    Format: https://lmdee.link/deep/{channel}?url={destination}&mdasc={sub_id}
    """
    if not channel:
        return destination_url
    encoded_dest = quote(destination_url.strip(), safe="")
    base = f"https://lmdee.link/deep/{quote(channel.strip(), safe='')}?url={encoded_dest}"
    if sub_id:
        return f"{base}&mdasc={quote(sub_id.strip(), safe='')}"
    return base


def build_awin_deeplink(
    advertiser_id: str,
    publisher_id: str,
    destination_url: str,
    clickref: str = "",
) -> str:
    """
    Build official Awin deep link.

    Format: https://www.awin1.com/cread.php?awinmid=ADV&awinaffid=PUB&clickref=REF&ued=ENC_URL
    """
    if not advertiser_id or not publisher_id:
        return destination_url
    encoded_dest = quote(destination_url.strip(), safe="")
    encoded_ref = quote(clickref.strip(), safe="") if clickref else ""
    return (
        f"https://www.awin1.com/cread.php"
        f"?awinmid={quote(str(advertiser_id), safe='')}"
        f"&awinaffid={quote(str(publisher_id), safe='')}"
        f"&clickref={encoded_ref}"
        f"&ued={encoded_dest}"
    )


class CuratedFeedAdapter(BaseMarketplaceAdapter):
    """Ingests official/curated JSON, CSV, or RSS feeds and applies Lomadee/Awin links."""

    marketplace = Marketplace.LOMADEE

    def __init__(self, config: AppConfig, http: HttpClient | None = None) -> None:
        self.config = config
        self.http = http or HttpClient()

    def is_configured(self) -> bool:
        return bool(self.config.curated_feeds)

    def fetch_deals(self, keywords: list[str], limit_per_keyword: int = 10) -> list[Deal]:
        if not self.is_configured():
            return []
        deals: list[Deal] = []
        for source in self.config.curated_feeds:
            try:
                raw_text = self._read_source(source)
                deals.extend(self._parse_feed_text(raw_text, source))
            except Exception:
                continue
        if keywords:
            lower_kws = [k.lower() for k in keywords]
            filtered = [
                d for d in deals
                if any(kw in f"{d.title} {d.category}".lower() for kw in lower_kws)
            ]
            # Keep curated feeds inclusive if none matched specific keywords
            if filtered:
                return filtered[: limit_per_keyword * max(1, len(keywords))]
        return deals

    def _read_source(self, source: str) -> str:
        if source.startswith(("http://", "https://")):
            _, text = self.http.get_text(source)
            return text
        return Path(source).read_text(encoding="utf-8")

    def _parse_feed_text(self, raw_text: str, source_name: str) -> list[Deal]:
        stripped = raw_text.lstrip()
        if stripped.startswith(("[", "{")):
            return self._parse_json(json.loads(raw_text))
        if stripped.startswith("<"):
            return self._parse_rss(raw_text)
        return self._parse_csv(raw_text, source_name)

    def _parse_json(self, data: Any) -> list[Deal]:
        items = data.get("items", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            return []
        deals: list[Deal] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            deal = self._dict_to_deal(item)
            if deal is not None:
                deals.append(deal)
        return deals

    def _parse_csv(self, raw_text: str, source_name: str) -> list[Deal]:
        reader = csv.DictReader(io.StringIO(raw_text))
        deals: list[Deal] = []
        for row in reader:
            deal = self._dict_to_deal(dict(row), fallback_source=source_name)
            if deal is not None:
                deals.append(deal)
        return deals

    def _parse_rss(self, raw_text: str) -> list[Deal]:
        root = ET.fromstring(raw_text)
        deals: list[Deal] = []
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            price_text = (item.findtext("price") or "0").strip()
            try:
                price = float(price_text.replace(",", "."))
            except ValueError:
                price = 0.0
            if not title or not link or price <= 0:
                continue
            deals.append(
                self._dict_to_deal({"title": title, "url": link, "price_brl": price})
            )
        return [d for d in deals if d is not None]

    def _dict_to_deal(self, row: dict[str, Any], fallback_source: str = "") -> Deal | None:
        url = str(row.get("url") or row.get("link") or "").strip()
        title = str(row.get("title") or row.get("name") or "").strip()
        if not url or not title:
            return None
        try:
            price = float(str(row.get("price_brl") or row.get("price") or 0).replace(",", "."))
        except ValueError:
            return None
        if price <= 0:
            return None

        orig_raw = row.get("original_price_brl") or row.get("original_price")
        orig = float(str(orig_raw).replace(",", ".")) if orig_raw else None
        external_id = str(
            row.get("external_id")
            or row.get("id")
            or hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
        )
        detected = detect_marketplace(url)
        domain = extract_domain(url)
        if detected == Marketplace.OTHER:
            if domain in self.config.awin_merchant_map:
                detected = Marketplace.AWIN
            elif self.config.lomadee_channel:
                detected = Marketplace.LOMADEE

        aff_url = str(row.get("affiliate_url") or "").strip() or self.build_affiliate_link(url)
        rating_raw = row.get("seller_rating") or row.get("rating")
        rating = float(rating_raw) if rating_raw not in (None, "") else 4.7
        sales = int(row.get("sales_count") or row.get("sales") or 25)
        comm_raw = row.get("commission_rate")
        comm = float(comm_raw) if comm_raw not in (None, "") else 0.06

        return Deal(
            marketplace=detected,
            external_id=external_id,
            title=title,
            url=url,
            affiliate_url=aff_url,
            price_brl=round(price, 2),
            original_price_brl=round(orig, 2) if orig else None,
            image_url=row.get("image_url"),
            category=str(row.get("category") or fallback_source),
            seller_name=str(row.get("seller_name") or domain),
            seller_rating=rating,
            sales_count=sales,
            commission_rate=comm / 100.0 if comm > 1.0 else comm,
            coupon_code=row.get("coupon_code") or None,
            free_shipping=str(row.get("free_shipping", "")).lower() in {"1", "true", "sim"},
            raw_metadata=row,
        )

    def build_affiliate_link(self, url: str, sub_id: str | None = None) -> str:
        domain = extract_domain(url)
        if self.config.awin_publisher_id:
            for mapped_domain, adv_id in self.config.awin_merchant_map.items():
                if mapped_domain in domain:
                    return build_awin_deeplink(
                        adv_id,
                        self.config.awin_publisher_id,
                        url,
                        clickref=sub_id or "promoradar",
                    )
        if self.config.lomadee_channel:
            return build_lomadee_deeplink(
                self.config.lomadee_channel,
                url,
                sub_id=sub_id or "promoradar",
            )
        return url
