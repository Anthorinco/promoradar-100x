"""Base adapter contract and marketplace URL detection."""

from __future__ import annotations

from abc import ABC, abstractmethod
from urllib.parse import urlparse

from promoradar.models import Deal, Marketplace


def extract_domain(url: str) -> str:
    """Return normalized lowercase domain without www. prefix."""
    netloc = urlparse(url.strip()).netloc.lower()
    if ":" in netloc:
        netloc = netloc.split(":", 1)[0]
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc


def detect_marketplace(url: str) -> Marketplace:
    """Detect marketplace from product or affiliate URL."""
    domain = extract_domain(url)
    if any(k in domain for k in ("shopee.", "shope.ee")):
        return Marketplace.SHOPEE
    if "aliexpress." in domain:
        return Marketplace.ALIEXPRESS
    if any(k in domain for k in ("amazon.", "amzn.to")):
        return Marketplace.AMAZON
    if any(k in domain for k in ("mercadolivre.", "mercadolibre.", "meli.la")):
        return Marketplace.MERCADO_LIVRE
    if any(k in domain for k in ("lmdee.link", "compre.vc", "oferta.vc")):
        return Marketplace.LOMADEE
    if "awin1.com" in domain:
        return Marketplace.AWIN
    if "shein." in domain:
        return Marketplace.SHEIN
    if "temu." in domain:
        return Marketplace.TEMU
    return Marketplace.OTHER


class BaseMarketplaceAdapter(ABC):
    """Abstract interface implemented by all marketplace adapters."""

    marketplace: Marketplace

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if credentials or feed inputs are available."""

    @abstractmethod
    def fetch_deals(self, keywords: list[str], limit_per_keyword: int = 10) -> list[Deal]:
        """Collect normalized Deal objects from the marketplace."""

    @abstractmethod
    def build_affiliate_link(self, url: str, sub_id: str | None = None) -> str:
        """Convert a product URL into an affiliate-tracked URL when supported."""
