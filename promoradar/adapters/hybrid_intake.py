"""Sanctioned hybrid intake for Mercado Livre, Shein, Temu, and manual admin deals."""

from __future__ import annotations

import hashlib
import json
import re
from html.parser import HTMLParser
from typing import Any

from promoradar.adapters.affiliate_networks import CuratedFeedAdapter
from promoradar.adapters.amazon import append_amazon_tag
from promoradar.adapters.base import detect_marketplace, extract_domain
from promoradar.adapters.http_client import HttpClient, HttpStatusError
from promoradar.config import AppConfig
from promoradar.engine.copywriter import RuleBasedCopywriter
from promoradar.models import Deal, Marketplace


class _MetaTagParser(HTMLParser):
    """Lightweight stdlib parser for public OpenGraph and JSON-LD product metadata."""

    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.title_text: str = ""
        self._in_title = False
        self._in_jsonld = False
        self._jsonld_buf: list[str] = []
        self.jsonld_blocks: list[Any] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag_l == "meta":
            key = (attr_map.get("property") or attr_map.get("name") or "").lower()
            content = attr_map.get("content", "").strip()
            if key and content:
                self.meta[key] = content
        elif tag_l == "title":
            self._in_title = True
        elif tag_l == "script" and "ld+json" in attr_map.get("type", "").lower():
            self._in_jsonld = True
            self._jsonld_buf = []

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "title":
            self._in_title = False
        elif tag_l == "script" and self._in_jsonld:
            self._in_jsonld = False
            raw = "".join(self._jsonld_buf).strip()
            if raw:
                try:
                    self.jsonld_blocks.append(json.loads(raw))
                except ValueError:
                    pass

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_text += data
        elif self._in_jsonld:
            self._jsonld_buf.append(data)


def _parse_brl_number(raw: str) -> float | None:
    cleaned = re.sub(r"[^\d.,]", "", raw.strip())
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


class HybridIntakeService:
    """
    Sanctioned intake for marketplaces without open affiliate APIs (Mercado Livre, Shein, Temu).

    Never circumvents 403/PolicyAgent, CAPTCHAs, or authentication barriers.
    Reads public HTTP 200 OpenGraph/JSON-LD metadata only as best-effort enrichment.
    """

    def __init__(
        self,
        config: AppConfig,
        *,
        http: HttpClient | None = None,
        shopee_adapter: Any = None,
        aliexpress_adapter: Any = None,
        copywriter: RuleBasedCopywriter | None = None,
    ) -> None:
        self.config = config
        self.http = http or HttpClient(timeout=8.0, max_retries=0)
        self.shopee_adapter = shopee_adapter
        self.aliexpress_adapter = aliexpress_adapter
        self.copywriter = copywriter or RuleBasedCopywriter(config)
        self.network_adapter = CuratedFeedAdapter(config, http=self.http)

    def try_fetch_public_metadata(self, url: str) -> dict[str, Any] | None:
        """Fetch public OpenGraph/JSON-LD metadata strictly on HTTP 200 responses."""
        try:
            status, body = self.http.get_text(url)
        except (HttpStatusError, RuntimeError):
            return None
        if status != 200 or not body:
            return None

        parser = _MetaTagParser()
        try:
            parser.feed(body[:250_000])
        except Exception:
            return None

        title = parser.meta.get("og:title") or parser.title_text.strip()
        image = parser.meta.get("og:image")
        price: float | None = None

        raw_meta_price = parser.meta.get("product:price:amount") or parser.meta.get("og:price:amount")
        if raw_meta_price:
            price = _parse_brl_number(raw_meta_price)

        if price is None:
            price = self._extract_price_from_jsonld(parser.jsonld_blocks)

        return {"title": title, "image_url": image, "price_brl": price}

    @staticmethod
    def _extract_price_from_jsonld(blocks: list[Any]) -> float | None:
        for block in blocks:
            items = block if isinstance(block, list) else [block]
            for obj in items:
                if not isinstance(obj, dict):
                    continue
                offers = obj.get("offers")
                if isinstance(offers, list) and offers:
                    offers = offers[0]
                if isinstance(offers, dict):
                    val = offers.get("price") or offers.get("lowPrice")
                    if val is not None:
                        parsed = _parse_brl_number(str(val))
                        if parsed and parsed > 0:
                            return parsed
        return None

    def parse_admin_command(self, text: str) -> Deal:
        """
        Parse pipe-separated '/add URL | Título | Preço | [Original] | [Cupom] | [Link Afiliado]'
        or free-form forwarded text containing URL and price.
        """
        if "|" not in text:
            extracted = self.copywriter.extract_deal_from_text(text)
            if not extracted or not extracted.get("url"):
                raise ValueError(
                    "Envie uma URL válida ou use: /add URL | Título | Preço | [Original] | [Cupom] | [Link Afiliado]"
                )
            url = str(extracted["url"])
            title = str(extracted.get("title") or "").strip()
            price_raw = extracted.get("price_brl")
            price = float(price_raw) if price_raw is not None else None
            orig_raw = extracted.get("original_price_brl")
            orig = float(orig_raw) if orig_raw is not None else None
            coupon = str(extracted["coupon_code"]).upper() if extracted.get("coupon_code") else None
            explicit_aff = str(extracted["affiliate_url"]) if extracted.get("affiliate_url") else None
        else:
            parts = [p.strip() for p in text.split("|")]
            if not parts or not parts[0].startswith(("http://", "https://")):
                raise ValueError(
                    "Formato esperado: /add URL | Título | Preço | [Preço Original] | [Cupom] | [Link Afiliado]"
                )
            url = parts[0]
            title = parts[1] if len(parts) > 1 and parts[1] else ""
            price = _parse_brl_number(parts[2]) if len(parts) > 2 and parts[2] else None
            orig = _parse_brl_number(parts[3]) if len(parts) > 3 and parts[3] else None
            coupon = parts[4].upper() if len(parts) > 4 and parts[4] else None
            explicit_aff = parts[5] if len(parts) > 5 and parts[5].startswith("http") else None

        meta = None
        if not title or price is None:
            meta = self.try_fetch_public_metadata(url)

        if not title:
            title = (meta or {}).get("title") or f"Oferta {extract_domain(url)}"
        if price is None:
            price = (meta or {}).get("price_brl")
        if price is None or price <= 0:
            raise ValueError("Não foi possível ler o preço automaticamente. Informe no formato: URL | Título | Preço")

        return self.build_curated_deal(
            url=url,
            title=title,
            price_brl=price,
            original_price_brl=orig,
            coupon_code=coupon,
            explicit_affiliate_url=explicit_aff,
            image_url=(meta or {}).get("image_url"),
        )

    def build_curated_deal(
        self,
        *,
        url: str,
        title: str,
        price_brl: float,
        original_price_brl: float | None = None,
        coupon_code: str | None = None,
        explicit_affiliate_url: str | None = None,
        image_url: str | None = None,
    ) -> Deal:
        """Construct a normalized Deal with official affiliate URL conversion when available."""
        mkt = detect_marketplace(url)
        aff_url = explicit_affiliate_url

        if not aff_url:
            if mkt == Marketplace.SHOPEE and self.shopee_adapter and self.shopee_adapter.is_configured():
                aff_url = self.shopee_adapter.build_affiliate_link(url)
            elif mkt == Marketplace.ALIEXPRESS and self.aliexpress_adapter and self.aliexpress_adapter.is_configured():
                aff_url = self.aliexpress_adapter.build_affiliate_link(url)
            elif mkt == Marketplace.AMAZON and self.config.amazon_partner_tag:
                aff_url = append_amazon_tag(url, self.config.amazon_partner_tag)
            else:
                aff_url = self.network_adapter.build_affiliate_link(url)

        default_comm = {
            Marketplace.SHOPEE: 0.10,
            Marketplace.ALIEXPRESS: 0.08,
            Marketplace.AMAZON: 0.08,
            Marketplace.MERCADO_LIVRE: 0.09,
            Marketplace.SHEIN: 0.12,
            Marketplace.TEMU: 0.12,
        }.get(mkt, 0.07)

        ext_id = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
        return Deal(
            marketplace=mkt,
            external_id=f"cur_{ext_id}",
            title=title,
            url=url,
            affiliate_url=aff_url or url,
            image_url=image_url,
            price_brl=round(price_brl, 2),
            original_price_brl=round(original_price_brl, 2) if original_price_brl else None,
            seller_name=mkt.display_name,
            seller_rating=4.8,
            seller_reputation="green",
            sales_count=100,
            commission_rate=default_comm,
            coupon_code=coupon_code,
            free_shipping=True,
            is_admin_curated=True,
        )
