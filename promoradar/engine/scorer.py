"""Anti-spam deal scoring and fake-discount detection engine."""

from __future__ import annotations

import math

from promoradar.config import AppConfig
from promoradar.engine.categorizer import classify_topic
from promoradar.models import Deal, PriceStats, ScoreBreakdown, ScoredDeal


class DealScorer:
    """Evaluate deals using historical price drops, BRL commission, and social proof."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def score_deal(
        self,
        deal: Deal,
        price_stats: PriceStats,
        recent_topic_posts: int = 0,
    ) -> ScoredDeal:
        """Compute eligibility, score (0-100), topic assignment, and breakdown."""
        effective_price = deal.effective_total_brl
        reasons: list[str] = []

        # 1. Basic hard filters
        if deal.price_brl <= 0:
            return self._reject(deal, price_stats, 0.0, "Preço inválido <= R$ 0")

        if deal.seller_reputation.strip().lower() == "red":
            return self._reject(
                deal,
                price_stats,
                0.0,
                "Vendedor com reputação vermelha (risco de cancelamento / sem comissão)",
            )

        if deal.seller_rating is not None and deal.seller_rating < 4.4:
            return self._reject(
                deal,
                price_stats,
                0.0,
                f"Nota baixa ({deal.seller_rating:.1f} < 4.4 estrelas)",
            )

        if not deal.is_admin_curated and 0 < deal.sales_count < 10:
            return self._reject(
                deal,
                price_stats,
                0.0,
                f"Pouca prova social ({deal.sales_count} vendas < 10)",
            )

        # 2. Real vs fake discount detection ("metade do dobro")
        is_historical_low = False
        is_fake_discount = False
        if price_stats.samples >= 2 and price_stats.avg_30d and price_stats.avg_30d > 0:
            real_drop_pct = max(
                0.0,
                round((1.0 - (effective_price / price_stats.avg_30d)) * 100.0, 2),
            )
            if price_stats.min_ever is not None and effective_price <= price_stats.min_ever * 1.01:
                is_historical_low = True
                reasons.append("Menor preço histórico registrado")
            elif real_drop_pct >= 10.0:
                reasons.append(f"Queda real de {real_drop_pct:.0f}% vs média de 30 dias")

            if deal.declared_discount_pct >= 30.0 and effective_price >= price_stats.avg_30d * 0.97:
                is_fake_discount = True
                return self._reject(
                    deal,
                    price_stats,
                    real_drop_pct,
                    (
                        f"Desconto maquiado ('metade do dobro'): anuncia -{deal.declared_discount_pct:.0f}%, "
                        f"mas R$ {effective_price:.2f} está na média 30d (R$ {price_stats.avg_30d:.2f})"
                    ),
                    is_fake_discount=True,
                )
        else:
            # Without 30d history, discount seller claims conservatively
            real_drop_pct = round(deal.declared_discount_pct * 0.6, 2)
            if real_drop_pct >= 12.0:
                reasons.append(f"Desconto inicial estimado de {real_drop_pct:.0f}%")

        # 3. International > US$ 50 tax check
        if deal.is_international and deal.tax_estimate and not deal.tax_estimate.is_under_50_usd:
            if deal.tax_estimate.effective_tax_pct > 45.0 and real_drop_pct < 30.0:
                return self._reject(
                    deal,
                    price_stats,
                    real_drop_pct,
                    (
                        f"Importado > US$ 50 (US$ {deal.tax_estimate.price_usd:.2f}) com imposto efetivo "
                        f"de {deal.tax_estimate.effective_tax_pct:.1f}% sem queda excepcional"
                    ),
                )

        # 4. Compute weighted score components
        discount_pts = min(25.0, real_drop_pct * 0.75) + (10.0 if is_historical_low else 0.0)

        effective_comm_rate = deal.commission_rate + deal.seller_extra_commission_rate
        est_comm_brl = round(deal.price_brl * effective_comm_rate, 2)
        commission_pts = min(18.0, est_comm_brl * 0.9)
        if deal.seller_extra_commission_rate > 0:
            commission_pts += 4.0
            reasons.append("Comissão extra de vendedor ativa")
        if 30.0 <= effective_price <= 300.0:
            commission_pts += 3.0
        commission_pts = min(25.0, commission_pts)

        if deal.seller_rating is not None:
            rating_pts = min(10.0, max(0.0, (deal.seller_rating - 4.0) * 10.0))
        else:
            rating_pts = 5.0
        sales_pts = min(10.0, math.log10(max(1, deal.sales_count)) * 3.0)
        social_pts = min(20.0, rating_pts + sales_pts)

        bonus_pts = 0.0
        if deal.coupon_code:
            bonus_pts += 6.0
            reasons.append(f"Cupom {deal.coupon_code} ativo")
        if deal.free_shipping:
            bonus_pts += 4.0
            reasons.append("Frete grátis")
        if deal.is_international and deal.tax_estimate and deal.tax_estimate.is_under_50_usd:
            bonus_pts += 5.0
            reasons.append("Isento de II (≤ US$ 50)")
        if deal.is_admin_curated:
            bonus_pts += 5.0
            reasons.append("Curadoria direta admin")
        if real_drop_pct >= 45.0:
            bonus_pts += 10.0
        elif real_drop_pct >= 30.0:
            bonus_pts += 5.0
        bonus_pts = min(20.0, bonus_pts)

        penalty_pts = recent_topic_posts * 3.0
        if not deal.image_url:
            penalty_pts += 4.0
        if deal.is_international and deal.tax_estimate and not deal.tax_estimate.is_under_50_usd:
            penalty_pts += 10.0

        total_score = round(
            max(0.0, min(100.0, discount_pts + commission_pts + social_pts + bonus_pts - penalty_pts)),
            2,
        )

        topic = classify_topic(deal, real_drop_pct=real_drop_pct)
        breakdown = ScoreBreakdown(
            discount_pts=round(discount_pts, 2),
            commission_pts=round(commission_pts, 2),
            social_pts=round(social_pts, 2),
            bonus_pts=round(bonus_pts, 2),
            penalty_pts=round(penalty_pts, 2),
            estimated_commission_brl=est_comm_brl,
            real_drop_pct=real_drop_pct,
            is_historical_low=is_historical_low,
            is_fake_discount=is_fake_discount,
            reasons=reasons,
        )

        if total_score < self.config.min_score_to_post:
            return ScoredDeal(
                deal=deal,
                score=total_score,
                topic=topic,
                eligible=False,
                rejection_reason=(
                    f"Score {total_score:.1f} abaixo do mínimo ({self.config.min_score_to_post:.1f})"
                ),
                breakdown=breakdown,
                price_stats=price_stats,
            )

        return ScoredDeal(
            deal=deal,
            score=total_score,
            topic=topic,
            eligible=True,
            rejection_reason=None,
            breakdown=breakdown,
            price_stats=price_stats,
        )

    def _reject(
        self,
        deal: Deal,
        price_stats: PriceStats,
        real_drop_pct: float,
        reason: str,
        *,
        is_fake_discount: bool = False,
    ) -> ScoredDeal:
        topic = classify_topic(deal, real_drop_pct=real_drop_pct)
        breakdown = ScoreBreakdown(
            estimated_commission_brl=round(deal.price_brl * deal.commission_rate, 2),
            real_drop_pct=real_drop_pct,
            is_fake_discount=is_fake_discount,
            reasons=[reason],
        )
        return ScoredDeal(
            deal=deal,
            score=0.0,
            topic=topic,
            eligible=False,
            rejection_reason=reason,
            breakdown=breakdown,
            price_stats=price_stats,
        )
