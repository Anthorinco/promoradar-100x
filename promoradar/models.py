"""Core domain models for PromoRadar 100x."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Marketplace(str, Enum):
    """Supported e-commerce marketplaces and affiliate networks."""

    SHOPEE = "shopee"
    ALIEXPRESS = "aliexpress"
    AMAZON = "amazon"
    MERCADO_LIVRE = "mercado_livre"
    LOMADEE = "lomadee"
    AWIN = "awin"
    SHEIN = "shein"
    TEMU = "temu"
    OTHER = "other"

    @property
    def display_name(self) -> str:
        """Human-friendly Portuguese display name."""
        names = {
            Marketplace.SHOPEE: "Shopee",
            Marketplace.ALIEXPRESS: "AliExpress",
            Marketplace.AMAZON: "Amazon Brasil",
            Marketplace.MERCADO_LIVRE: "Mercado Livre",
            Marketplace.LOMADEE: "Lojas Parceiras (Lomadee)",
            Marketplace.AWIN: "Lojas Parceiras (Awin)",
            Marketplace.SHEIN: "Shein",
            Marketplace.TEMU: "Temu",
            Marketplace.OTHER: "Oferta Verificada",
        }
        return names.get(self, self.value)


class TopicKey(str, Enum):
    """Telegram supergroup forum topics."""

    FLASH = "flash"
    TECH = "tech"
    CASA = "casa"
    ATE50 = "ate50"
    IMPORTADOS = "importados"
    BELEZA = "beleza"
    CUPONS = "cupons"


@dataclass(frozen=True)
class ForumTopicSpec:
    """Definition for creating/mapping a Telegram forum topic."""

    key: TopicKey
    title: str
    icon_color: int
    description: str


# Telegram API allows strictly: 7322096, 16766590, 13338331, 9367192, 16749490, 16478047
DEFAULT_TOPICS: list[ForumTopicSpec] = [
    ForumTopicSpec(
        key=TopicKey.FLASH,
        title="🚨 Ofertas Relâmpago & Bug",
        icon_color=16478047,
        description="Quedas reais >= 35%, menor preço histórico e erros de preço.",
    ),
    ForumTopicSpec(
        key=TopicKey.TECH,
        title="💻 Tech, Setup & Gamer",
        icon_color=7322096,
        description="Periféricos, hardware, áudio, celulares e acessórios tech.",
    ),
    ForumTopicSpec(
        key=TopicKey.CASA,
        title="🏠 Casa, Cozinha & Smart",
        icon_color=9367192,
        description="Eletroportáteis, organização, ferramentas e casa inteligente.",
    ),
    ForumTopicSpec(
        key=TopicKey.ATE50,
        title="🪙 Achadinhos até R$ 50",
        icon_color=16766590,
        description="Compras rápidas por impulso com ótimo custo-benefício.",
    ),
    ForumTopicSpec(
        key=TopicKey.IMPORTADOS,
        title="✈️ Importados (Remessa Conforme)",
        icon_color=13338331,
        description="AliExpress/China filtrados com cálculo transparente de ICMS/II.",
    ),
    ForumTopicSpec(
        key=TopicKey.BELEZA,
        title="✨ Beleza, Moda & Saúde",
        icon_color=16749490,
        description="Skincare, perfumes, moda e cuidados pessoais.",
    ),
    ForumTopicSpec(
        key=TopicKey.CUPONS,
        title="🎟️ Cupons & Campanhas",
        icon_color=16766590,
        description="Cupons verificados e seleções especiais de loja.",
    ),
]


@dataclass
class TaxEstimate:
    """Brazilian Remessa Conforme import tax and ICMS breakdown."""

    price_usd: float
    usd_brl_rate: float
    icms_rate: float
    price_brl: float
    import_tax_brl: float
    icms_brl: float
    total_landed_brl: float
    effective_tax_pct: float
    is_under_50_usd: bool
    badge_text: str


@dataclass
class Deal:
    """Normalized product offer collected from any marketplace adapter."""

    marketplace: Marketplace
    external_id: str
    title: str
    url: str
    price_brl: float
    original_price_brl: float | None = None
    affiliate_url: str | None = None
    image_url: str | None = None
    category: str = ""
    topic_hint: TopicKey | None = None
    seller_name: str = ""
    seller_rating: float | None = None
    seller_reputation: str = ""
    sales_count: int = 0
    commission_rate: float = 0.0
    seller_extra_commission_rate: float = 0.0
    coupon_code: str | None = None
    free_shipping: bool = False
    is_international: bool = False
    price_usd: float | None = None
    tax_estimate: TaxEstimate | None = None
    is_admin_curated: bool = False
    raw_metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def effective_total_brl(self) -> float:
        """Return total landed BRL (including import taxes when international)."""
        if self.is_international and self.tax_estimate is not None:
            return self.tax_estimate.total_landed_brl
        return self.price_brl

    @property
    def declared_discount_pct(self) -> float:
        """Compute seller-declared discount percentage if original price is higher."""
        if self.original_price_brl and self.original_price_brl > self.price_brl > 0:
            return round((1.0 - (self.price_brl / self.original_price_brl)) * 100.0, 2)
        return 0.0


@dataclass
class PriceStats:
    """30-day and historical price statistics for a product."""

    samples: int = 0
    avg_30d: float | None = None
    min_ever: float | None = None
    max_30d: float | None = None


@dataclass
class ScoreBreakdown:
    """Detailed explanation of how a deal's score was calculated."""

    discount_pts: float = 0.0
    commission_pts: float = 0.0
    social_pts: float = 0.0
    bonus_pts: float = 0.0
    penalty_pts: float = 0.0
    estimated_commission_brl: float = 0.0
    real_drop_pct: float = 0.0
    is_historical_low: bool = False
    is_fake_discount: bool = False
    reasons: list[str] = field(default_factory=list)


@dataclass
class ScoredDeal:
    """Result of evaluating a Deal through filters and scoring rules."""

    deal: Deal
    score: float
    topic: TopicKey
    eligible: bool
    rejection_reason: str | None
    breakdown: ScoreBreakdown
    price_stats: PriceStats


@dataclass
class UserAlert:
    """Personal keyword/price alert configured by a Telegram user."""

    id: int
    user_id: int
    username: str
    keyword: str
    max_price_brl: float | None
    marketplace_filter: str | None
    active: bool
    last_triggered_at: str | None
    created_at: str


@dataclass
class QueuedPost:
    """Scheduled or pending-approval post in the queue table."""

    id: int
    marketplace: str
    external_id: str
    topic_key: str
    payload: dict[str, Any]
    score: float
    scheduled_for: str
    status: str
    created_at: str
