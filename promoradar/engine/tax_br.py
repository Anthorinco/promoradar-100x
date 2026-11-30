"""Brazilian Remessa Conforme import tax and ICMS estimator (2026 rules)."""

from __future__ import annotations

from promoradar.models import TaxEstimate


def estimate_remessa_conforme(
    price_usd: float,
    usd_brl_rate: float = 5.80,
    icms_rate: float = 0.17,
) -> TaxEstimate:
    """
    Estimate Brazilian landed cost under Remessa Conforme (Lei n. 15.502/2026).

    - Up to US$ 50.00: 0% Federal Import Tax + state ICMS ("por dentro").
    - Above US$ 50.00: 60% Federal Import Tax with US$ 30.00 fixed deduction + ICMS.
    """
    safe_usd = max(0.0, float(price_usd))
    safe_rate = max(0.01, float(usd_brl_rate))
    safe_icms = min(0.30, max(0.0, float(icms_rate)))

    is_under_50 = safe_usd <= 50.0
    if is_under_50:
        import_tax_usd = 0.0
    else:
        import_tax_usd = max(0.0, (safe_usd * 0.60) - 30.0)

    base_with_ii_usd = safe_usd + import_tax_usd
    total_usd = base_with_ii_usd / (1.0 - safe_icms) if safe_icms < 1.0 else base_with_ii_usd
    icms_usd = max(0.0, total_usd - base_with_ii_usd)

    price_brl = round(safe_usd * safe_rate, 2)
    import_tax_brl = round(import_tax_usd * safe_rate, 2)
    icms_brl = round(icms_usd * safe_rate, 2)
    total_landed_brl = round(total_usd * safe_rate, 2)

    effective_tax_pct = (
        round(((total_landed_brl / price_brl) - 1.0) * 100.0, 2)
        if price_brl > 0
        else 0.0
    )

    if is_under_50:
        badge_text = (
            f"✅ Isento de II (≤ US$ 50) • Só ICMS (~{effective_tax_pct:.1f}%) "
            f"→ Total: R$ {total_landed_brl:.2f}"
        )
    else:
        badge_text = (
            f"⚠️ Acima de US$ 50 (60% II c/ desc. US$ 30 + ICMS ~{effective_tax_pct:.1f}%) "
            f"→ Total: R$ {total_landed_brl:.2f}"
        )

    return TaxEstimate(
        price_usd=round(safe_usd, 2),
        usd_brl_rate=safe_rate,
        icms_rate=safe_icms,
        price_brl=price_brl,
        import_tax_brl=import_tax_brl,
        icms_brl=icms_brl,
        total_landed_brl=total_landed_brl,
        effective_tax_pct=effective_tax_pct,
        is_under_50_usd=is_under_50,
        badge_text=badge_text,
    )
