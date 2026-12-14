"""Zero-auth public Brazilian deal feeds adapter (Tecnoblog Achados RSS + Steam Brasil Specials)."""

from __future__ import annotations

import hashlib
import html
import logging
import re
import xml.etree.ElementTree as ET
from typing import Any

from promoradar.adapters.base import BaseMarketplaceAdapter
from promoradar.adapters.http_client import HttpClient
from promoradar.config import AppConfig
from promoradar.models import Deal, Marketplace

logger = logging.getLogger(__name__)

TECNOBLOG_RSS_URL = "https://tecnoblog.net/feed/"
STEAM_BR_SPECIALS_URL = "https://store.steampowered.com/api/featuredcategories?cc=br&l=portuguese"

_TITLE_ANCHOR_RE = re.compile(
    r'<a\b[^>]*class=["\'][^"\']*\btitle\b[^"\']*tb-block-link[^"\']*["\'][^>]*>(.*?)</a>',
    re.DOTALL | re.IGNORECASE,
)
_PRICE_ANCHOR_RE = re.compile(
    r'<a\b[^>]*class=["\'][^"\']*\bprice\b[^"\']*tb-block-link[^"\']*["\'][^>]*>\s*R\$\s*([\d.]+(?:,\d{2})?)\s*</a>',
    re.DOTALL | re.IGNORECASE,
)
_STRIKE_PRICE_RE = re.compile(r"<s>\s*R\$\s*([\d.]+(?:,\d{2})?)\s*</s>", re.IGNORECASE)
_PCT_OFF_RE = re.compile(r"(\d{1,2})\s*%\s*OFF", re.IGNORECASE)
_WIDGET_IMG_RE = re.compile(
    r'<div\s+class=["\']imagem["\'][^>]*>.*?<img[^>]+src=["\']([^"\']+)["\']',
    re.DOTALL | re.IGNORECASE,
)
_STORE_LOGO_RE = re.compile(
    r'<span\s+class=["\']logo["\'][^>]*>.*?alt=["\']([^"\']+)["\']',
    re.DOTALL | re.IGNORECASE,
)


def _parse_ptbr_price(raw: str | None) -> float:
    if not raw:
        return 0.0
    cleaned = raw.strip().replace(".", "").replace(",", ".")
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return 0.0


def _strip_html(text: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(without_tags)).strip()


def _map_store(store_name: str) -> Marketplace:
    low = store_name.strip().lower()
    if "mercado livre" in low:
        return Marketplace.MERCADO_LIVRE
    if "amazon" in low:
        return Marketplace.AMAZON
    if "shopee" in low:
        return Marketplace.SHOPEE
    return Marketplace.OTHER


class PublicDealsAdapter(BaseMarketplaceAdapter):
    """Sanctioned collector reading official public Tecnoblog Achados RSS and Steam BR JSON."""

    marketplace = Marketplace.OTHER

    def __init__(self, config: AppConfig, http: HttpClient | None = None) -> None:
        self.config = config
        self.http = http or HttpClient(timeout=12.0, max_retries=1)

    def is_configured(self) -> bool:
        return bool(self.config.enable_public_deals)

    def fetch_deals(self, keywords: list[str], limit_per_keyword: int = 10) -> list[Deal]:
        if not self.is_configured():
            return []

        collected: list[Deal] = []
        for source_name, loader in (
            ("Tecnoblog Achados RSS", self._fetch_tecnoblog_deals),
            ("Steam Brasil Specials", self._fetch_steam_deals),
        ):
            try:
                collected.extend(loader())
            except Exception as exc:
                logger.warning("PublicDeals source %s failed: %s", source_name, exc)

        deduped: list[Deal] = []
        seen: set[tuple[str, str]] = set()
        for deal in collected:
            key = (deal.marketplace.value, deal.external_id)
            if key not in seen:
                seen.add(key)
                deduped.append(deal)
        return deduped

    def _fetch_tecnoblog_deals(self) -> list[Deal]:
        _, raw_xml = self.http.get_text(TECNOBLOG_RSS_URL)
        return self._parse_tecnoblog_rss(raw_xml)

    def _fetch_steam_deals(self) -> list[Deal]:
        data = self.http.get_json(STEAM_BR_SPECIALS_URL)
        return self._parse_steam_specials(data)

    def _parse_tecnoblog_rss(self, raw_xml: str) -> list[Deal]:
        root = ET.fromstring(raw_xml)
        deals: list[Deal] = []

        for item in root.findall(".//item"):
            link = (item.findtext("link") or "").strip()
            if "/achados/" not in link:
                continue

            rss_title = _strip_html(item.findtext("title") or "")
            encoded = ""
            for child in item:
                if child.tag.endswith("encoded"):
                    encoded = child.text or ""
                    break

            title_match = _TITLE_ANCHOR_RE.search(encoded)
            title = _strip_html(title_match.group(1)) if title_match else rss_title
            if not title:
                continue

            price_match = _PRICE_ANCHOR_RE.search(encoded)
            price_brl = _parse_ptbr_price(price_match.group(1)) if price_match else 0.0
            if price_brl <= 0:
                continue

            strike_match = _STRIKE_PRICE_RE.search(encoded)
            original_price = _parse_ptbr_price(strike_match.group(1)) if strike_match else None
            if original_price is None or original_price <= price_brl:
                pct_match = _PCT_OFF_RE.search(encoded)
                if pct_match:
                    pct = int(pct_match.group(1))
                    if 10 <= pct <= 90:
                        original_price = round(price_brl / (1.0 - pct / 100.0), 2)
            if original_price is None or original_price <= price_brl:
                continue

            img_match = _WIDGET_IMG_RE.search(encoded)
            image_url = html.unescape(img_match.group(1).strip()) if img_match else None

            store_match = _STORE_LOGO_RE.search(encoded)
            store_name = _strip_html(store_match.group(1)) if store_match else "Achados Verificados"
            mkt = _map_store(store_name)
            ext_id = f"tb_{hashlib.sha1(link.encode('utf-8')).hexdigest()[:12]}"

            deals.append(
                Deal(
                    marketplace=mkt,
                    external_id=ext_id,
                    title=title,
                    url=link,
                    affiliate_url=link,
                    image_url=image_url,
                    price_brl=price_brl,
                    original_price_brl=original_price,
                    category="achados",
                    seller_name=store_name,
                    seller_rating=4.8,
                    sales_count=200,
                    commission_rate=0.08,
                    free_shipping=True,
                    is_admin_curated=True,
                )
            )

        return deals

    def _parse_steam_specials(self, data: dict[str, Any]) -> list[Deal]:
        items = (data.get("specials") or {}).get("items") or []
        deals: list[Deal] = []

        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("currency") != "BRL" or not item.get("discounted"):
                continue
            discount_pct = int(item.get("discount_percent") or 0)
            final_cents = int(item.get("final_price") or 0)
            orig_cents = int(item.get("original_price") or 0)
            if discount_pct < 25 or final_cents <= 0 or orig_cents <= final_cents:
                continue

            item_id = str(item.get("id") or "").strip()
            name = str(item.get("name") or "").strip()
            if not item_id or not name:
                continue

            store_url = f"https://store.steampowered.com/app/{item_id}/"
            image_url = item.get("header_image") or item.get("large_capsule_image")
            deals.append(
                Deal(
                    marketplace=Marketplace.OTHER,
                    external_id=f"steam_{item_id}",
                    title=f"{name} (PC / Steam)",
                    url=store_url,
                    affiliate_url=store_url,
                    image_url=str(image_url).strip() if image_url else None,
                    price_brl=round(final_cents / 100.0, 2),
                    original_price_brl=round(orig_cents / 100.0, 2),
                    category="games pc",
                    seller_name="Steam Brasil",
                    seller_rating=4.8,
                    sales_count=500,
                    commission_rate=0.05,
                    free_shipping=True,
                    is_admin_curated=True,
                )
            )

        return deals

    def build_affiliate_link(self, url: str, sub_id: str | None = None) -> str:
        return url
