"""Deterministic rule-based deal copywriter, discount-tier classifier, and free-form text parser."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from promoradar.config import AppConfig
from promoradar.models import ScoredDeal, TopicKey

_NOISE_PATTERNS = [
    r"\[[^\]]*\]",
    r"\((?:oferta|promoção|promocao|original|envio imediato|pronta entrega)[^)]*\)",
    r"\b(?:super oferta|mega promoção|envio imediato|pronta entrega|queima de estoque)\b",
]


@dataclass(frozen=True)
class DiscountTier:
    """Discount classification tier produced by deterministic rules."""

    code: str
    emoji: str
    label: str
    short_label: str


def clean_marketplace_title(raw_title: str, max_len: int = 86) -> str:
    """Strip SEO keyword stuffing and shouting caps from marketplace titles."""
    text = raw_title.strip()
    for pat in _NOISE_PATTERNS:
        text = re.sub(pat, " ", text, flags=re.IGNORECASE)
    text = re.sub(r"[!|]{2,}", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -–|,.")

    words: list[str] = []
    seen_lower: set[str] = set()
    for token in text.split():
        lower = token.lower()
        if lower in seen_lower and len(lower) > 3:
            continue
        seen_lower.add(lower)
        if token.isupper() and len(token) > 4 and token.isalpha():
            words.append(token.capitalize())
        else:
            words.append(token)
    cleaned = " ".join(words)

    if len(cleaned) <= max_len:
        return cleaned
    clipped = cleaned[: max_len - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    return f"{clipped}…"


def classify_discount_tier(scored: ScoredDeal) -> DiscountTier:
    """Classify deal using explicit if/elif thresholds on real drop and historical low."""
    bd = scored.breakdown
    drop = bd.real_drop_pct
    effective_price = scored.deal.effective_total_brl

    if drop >= 45.0:
        return DiscountTier("bug", "🚨", "PREÇO DE BUG", "PREÇO DE BUG")
    if bd.is_historical_low:
        return DiscountTier("historico", "🔥", "MENOR PREÇO HISTÓRICO", "MENOR HISTÓRICO")
    if drop >= 30.0:
        return DiscountTier("descontasso", "🔥", "DESCONTAÇO", "DESCONTAÇO")
    if drop >= 18.0:
        return DiscountTier("bom_desconto", "⚡", "BOM DESCONTÃO", "BOM DESCONTÃO")
    if drop >= 8.0 or effective_price <= 50.0:
        return DiscountTier("descontinho", "🪙", "DESCONTINHO / ACHADO", "DESCONTINHO")
    return DiscountTier("verificada", "✅", "OFERTA VERIFICADA", "VERIFICADA")


def _fmt_brl(value: float) -> str:
    return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _compute_savings_brl(scored: ScoredDeal) -> float:
    deal = scored.deal
    ref = None
    if scored.price_stats.avg_30d and scored.price_stats.avg_30d > deal.effective_total_brl:
        ref = scored.price_stats.avg_30d
    elif deal.original_price_brl and deal.original_price_brl > deal.price_brl:
        ref = deal.original_price_brl
    if ref is None:
        return 0.0
    return max(0.0, round(ref - deal.effective_total_brl, 2))


def _topic_phrase(scored: ScoredDeal, variant: int) -> str:
    deal = scored.deal
    topic = scored.topic

    if topic == TopicKey.TECH:
        options = ("Upgrade pro setup pagando menos", "Ótimo custo-benefício pra tech e setup")
        return options[variant % len(options)]
    if topic == TopicKey.CASA:
        options = ("Praticidade pra casa e cozinha", "Utilidade doméstica com preço baixo")
        return options[variant % len(options)]
    if topic == TopicKey.ATE50:
        options = ("Achadinho barato abaixo de R$ 50", "Compra rápida sem pesar no bolso")
        return options[variant % len(options)]
    if topic == TopicKey.IMPORTADOS:
        if deal.tax_estimate and deal.tax_estimate.is_under_50_usd:
            return "Importado isento de II (≤ US$ 50, só ICMS)"
        return "Importado com cálculo transparente de imposto"
    if topic == TopicKey.BELEZA:
        options = ("Cuidado pessoal e estilo pagando menos", "Item de beleza/moda em ótimo valor")
        return options[variant % len(options)]
    if topic == TopicKey.FLASH:
        options = ("Corre que costuma acabar rápido", "Oportunidade relâmpago em destaque")
        return options[variant % len(options)]
    return "Aproveite antes do lote virar"


class RuleBasedCopywriter:
    """100% rule-based Portuguese copywriter (no LLMs, zero API cost)."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config

    def classify_tier(self, scored: ScoredDeal) -> DiscountTier:
        """Expose discount tier classification for callers."""
        return classify_discount_tier(scored)

    def generate_copy(self, scored: ScoredDeal) -> tuple[str, str]:
        """Build (clean_headline, rule_based_hook) from product, tier, topic, and extras."""
        deal = scored.deal
        bd = scored.breakdown
        headline = clean_marketplace_title(deal.title)
        tier = classify_discount_tier(scored)

        variant = hashlib.md5(deal.external_id.encode("utf-8")).digest()[0]
        savings = _compute_savings_brl(scored)

        # 1. Lead sentence based on discount tier + savings in R$
        if tier.code == "bug":
            lead_opts = (
                f"Preço de bug! Queda de {bd.real_drop_pct:.0f}%",
                f"Queda absurda de {bd.real_drop_pct:.0f}% — valor fora da curva",
            )
            lead = lead_opts[variant % len(lead_opts)]
        elif tier.code == "historico":
            lead_opts = (
                "Menor preço dos últimos 30 dias",
                "Bateu o menor valor do nosso histórico",
            )
            lead = lead_opts[variant % len(lead_opts)]
        elif tier.code == "descontasso":
            lead = f"Descontaço real de {bd.real_drop_pct:.0f}%"
        elif tier.code == "bom_desconto":
            lead = f"Bom descontão de {bd.real_drop_pct:.0f}% pra aproveitar"
        elif tier.code == "descontinho":
            if bd.real_drop_pct >= 8.0:
                lead = f"Descontinho honesto (-{bd.real_drop_pct:.0f}%)"
            else:
                lead = "Achadinho com ótimo preço"
        else:
            lead = "Oferta checada no radar"

        if savings >= 5.0 and not (deal.is_international and deal.tax_estimate):
            lead = f"{lead} (economize R$ {_fmt_brl(savings)})"

        # 2. Niche/topic phrase
        topic_part = _topic_phrase(scored, variant)

        # 3. Modifiers (coupon, free shipping, social proof)
        extras: list[str] = []
        if deal.coupon_code:
            extras.append(f"Cupom {deal.coupon_code}")
        if deal.free_shipping:
            extras.append("Frete grátis")
        if deal.sales_count >= 1000 and (deal.seller_rating or 0.0) >= 4.8:
            extras.append("muito bem avaliado")

        parts = [lead, topic_part]
        if extras:
            parts.append(" • ".join(extras))

        hook = " | ".join(parts)
        if len(hook) > 140:
            hook = f"{lead} | {topic_part}"
        if len(hook) > 140:
            hook = hook[:139].rstrip(" |•,") + "…"

        return headline, hook

    def extract_deal_from_text(self, raw_text: str) -> dict[str, Any] | None:
        """Extract deal fields deterministically from forwarded free-form text."""
        return parse_freeform_deal_text(raw_text)


def _parse_br_price(raw: str) -> float | None:
    cleaned = re.sub(r"[^\d.,]", "", raw.strip())
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        val = float(cleaned)
        return round(val, 2) if val > 0 else None
    except ValueError:
        return None


def parse_freeform_deal_text(raw_text: str) -> dict[str, Any] | None:
    """Deterministic parser for forwarded promo messages containing URL, prices, and coupon."""
    urls = re.findall(r"https?://[^\s<>()]+", raw_text)
    if not urls:
        return None
    url = urls[0].rstrip(".,;!")
    aff_url = urls[1].rstrip(".,;!") if len(urls) > 1 else None

    orig_price: float | None = None
    orig_match = re.search(r"\bde\s*R\$\s*(\d[\d.,]*)", raw_text, flags=re.IGNORECASE)
    if orig_match:
        orig_price = _parse_br_price(orig_match.group(1))

    price_brl: float | None = None
    por_match = re.search(
        r"\b(?:por|apenas|só|so|a partir de)\s*R\$\s*(\d[\d.,]*)",
        raw_text,
        flags=re.IGNORECASE,
    )
    if por_match:
        price_brl = _parse_br_price(por_match.group(1))
    else:
        for m in re.finditer(r"R\$\s*(\d[\d.,]*)", raw_text, flags=re.IGNORECASE):
            cand = _parse_br_price(m.group(1))
            if cand is not None and cand != orig_price:
                price_brl = cand
                break

    coupon: str | None = None
    coup_match = re.search(
        r"\b(?:cupom|código|codigo)\s*[:\-]?\s*([A-Z0-9_-]{3,24})",
        raw_text,
        flags=re.IGNORECASE,
    )
    if coup_match:
        coupon = coup_match.group(1).upper()

    title_src = raw_text
    for u in urls:
        title_src = title_src.replace(u, " ")
    title_src = re.sub(r"\bde\s*R\$\s*\d[\d.,]*", " ", title_src, flags=re.IGNORECASE)
    title_src = re.sub(r"\b(?:por|apenas|só|so)\s*R\$\s*\d[\d.,]*", " ", title_src, flags=re.IGNORECASE)
    title_src = re.sub(r"R\$\s*\d[\d.,]*", " ", title_src, flags=re.IGNORECASE)
    title_src = re.sub(r"\b(?:cupom|código|codigo)\s*[:\-]?\s*[A-Z0-9_-]{3,24}", " ", title_src, flags=re.IGNORECASE)
    first_line = next((ln.strip() for ln in title_src.splitlines() if len(ln.strip()) >= 4), "")
    title = clean_marketplace_title(first_line or title_src)

    return {
        "url": url,
        "title": title,
        "price_brl": price_brl,
        "original_price_brl": orig_price if (orig_price and price_brl and orig_price > price_brl) else None,
        "coupon_code": coupon,
        "affiliate_url": aff_url,
    }
