"""Safe HTML message and inline keyboard formatters for Telegram (<= 1024 chars)."""

from __future__ import annotations

import html
from typing import Any

from promoradar.engine.copywriter import classify_discount_tier
from promoradar.models import Marketplace, ScoredDeal

TELEGRAM_CAPTION_LIMIT = 1024


def _fmt_brl(value: float) -> str:
    formatted = f"{value:,.2f}"
    return formatted.replace(",", "X").replace(".", ",").replace("X", ".")


def escape_html(value: str) -> str:
    """Escape text for Telegram HTML parse_mode without mangling quotes unnecessarily."""
    return html.escape(str(value), quote=False)


def _select_badge(scored: ScoredDeal, expired: bool) -> str:
    if expired:
        return "❌ <b>[OFERTA ESGOTADA]</b>"
    tier = classify_discount_tier(scored)
    drop_suffix = (
        f" (-{scored.breakdown.real_drop_pct:.0f}%)"
        if scored.breakdown.real_drop_pct >= 10.0
        else ""
    )
    return f"{tier.emoji} <b>{escape_html(tier.label)}{drop_suffix}</b>"


def format_deal_html(
    scored: ScoredDeal,
    headline: str,
    hook: str,
    final_url: str,
    *,
    expired: bool = False,
) -> str:
    """
    Build Telegram HTML caption guaranteed to stay within 1024 characters
    with properly escaped text and closed HTML tags.
    """
    deal = scored.deal
    bd = scored.breakdown
    badge = _select_badge(scored, expired)
    store_label = (
        deal.seller_name
        if deal.marketplace == Marketplace.OTHER and deal.seller_name
        else deal.marketplace.display_name
    )
    store = escape_html(store_label)
    safe_url = html.escape(final_url, quote=True)

    # Price block
    ref_price = None
    if deal.original_price_brl and deal.original_price_brl > deal.price_brl:
        ref_price = deal.original_price_brl
    elif scored.price_stats.avg_30d and scored.price_stats.avg_30d > deal.effective_total_brl:
        ref_price = scored.price_stats.avg_30d

    if deal.is_international and deal.tax_estimate is not None:
        tax = deal.tax_estimate
        price_lines = [
            f"💰 <b>Por: R$ {_fmt_brl(tax.price_brl)}</b> (US$ {tax.price_usd:.2f})",
            f"🧾 <i>{escape_html(tax.badge_text)}</i>",
        ]
    else:
        if ref_price:
            savings = ref_price - deal.effective_total_brl
            sav_txt = f" <i>(economize R$ {_fmt_brl(savings)})</i>" if savings >= 5.0 else ""
            price_lines = [
                f"💸 De <s>R$ {_fmt_brl(ref_price)}</s> → <b>Por R$ {_fmt_brl(deal.price_brl)}</b>{sav_txt}"
            ]
        else:
            price_lines = [f"💰 <b>Por R$ {_fmt_brl(deal.price_brl)}</b>"]

    if deal.coupon_code:
        price_lines.append(f"🎟️ Cupom: <code>{escape_html(deal.coupon_code)}</code> <i>(toque p/ copiar)</i>")

    meta_parts: list[str] = []
    if deal.seller_rating is not None:
        meta_parts.append(f"⭐ {deal.seller_rating:.1f}")
    if deal.sales_count > 0:
        meta_parts.append(f"📦 {deal.sales_count:,} vendas".replace(",", "."))
    if deal.free_shipping:
        meta_parts.append("🚚 Frete Grátis")

    tags = f"#{scored.topic.value} #{deal.marketplace.value} #promoradar"

    def render(cur_headline: str, cur_hook: str) -> str:
        safe_head = escape_html(cur_headline)
        safe_hook = escape_html(cur_hook)
        lines = [
            f"{badge} • <b>{store}</b>",
            "",
            f"<b>{safe_head}</b>",
            f"<i>{safe_hook}</i>",
            "",
            *price_lines,
            "",
        ]
        if meta_parts:
            lines.append(" | ".join(meta_parts))
        lines.extend(
            [
                f'🔗 <a href="{safe_url}">Acessar oferta verificada</a>',
                "",
                tags,
            ]
        )
        return "\n".join(lines)

    caption = render(headline, hook)
    if len(caption) <= TELEGRAM_CAPTION_LIMIT:
        return caption

    # Trim hook first, then headline, keeping tags valid
    cur_hook = hook
    cur_headline = headline
    while len(caption) > TELEGRAM_CAPTION_LIMIT and len(cur_hook) > 25:
        cur_hook = cur_hook[:-15].rstrip() + "…"
        caption = render(cur_headline, cur_hook)
    while len(caption) > TELEGRAM_CAPTION_LIMIT and len(cur_headline) > 30:
        cur_headline = cur_headline[:-10].rstrip() + "…"
        caption = render(cur_headline, cur_hook)
    return caption[:TELEGRAM_CAPTION_LIMIT]


def build_deal_keyboard(
    post_id: int,
    affiliate_url: str,
    *,
    votes_hot: int = 0,
    votes_cold: int = 0,
    votes_expired: int = 0,
    expired: bool = False,
) -> dict[str, Any]:
    """Create inline CTA + community voting buttons."""
    cta_text = "❌ OFERTA ESGOTADA" if expired else "🛒 PEGAR PROMOÇÃO"
    return {
        "inline_keyboard": [
            [{"text": cta_text, "url": affiliate_url}],
            [
                {"text": f"🔥 Valeu ({votes_hot})", "callback_data": f"vote:hot:{post_id}"},
                {"text": f"❄️ Caro ({votes_cold})", "callback_data": f"vote:cold:{post_id}"},
                {"text": f"⚠️ Esgotou ({votes_expired})", "callback_data": f"vote:expired:{post_id}"},
            ],
        ]
    }


def build_admin_preview_keyboard(queue_id: int, affiliate_url: str) -> dict[str, Any]:
    """Create admin approval inline keyboard for /add deals."""
    return {
        "inline_keyboard": [
            [{"text": "🔗 Testar Link Afiliado", "url": affiliate_url}],
            [
                {"text": "✅ Postar Agora", "callback_data": f"adm:post:{queue_id}"},
                {"text": "⏰ Agendar Pico", "callback_data": f"adm:sched:{queue_id}"},
                {"text": "❌ Rejeitar", "callback_data": f"adm:reject:{queue_id}"},
            ],
        ]
    }


def format_daily_digest_html(top_deals: list[dict[str, Any]]) -> str:
    """Format Top 5 deals digest message for pinning."""
    if not top_deals:
        return "📊 <b>Top Ofertas das Últimas 24h</b>\n\nNenhuma oferta ativa registrada ainda."

    lines = ["🏆 <b>TOP OFERTAS QUENTES (24H) — PROMORADAR 100X</b>", ""]
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    for idx, row in enumerate(top_deals[:5]):
        medal = medals[idx] if idx < len(medals) else f"{idx + 1}."
        title = escape_html(str(row["title"])[:72])
        price = _fmt_brl(float(row["price_brl"]))
        hot = int(row.get("votes_hot") or 0)
        url = html.escape(str(row["affiliate_url"]), quote=True)
        lines.append(
            f'{medal} <a href="{url}"><b>{title}</b></a> — <b>R$ {price}</b> (🔥 {hot})'
        )
    lines.append("")
    lines.append("💡 <i>Ative alertas pessoais no privado do bot com /alerta &lt;produto&gt; &lt;valor&gt;</i>")
    return "\n".join(lines)
