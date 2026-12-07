"""Self-contained Telegram-style dark-mode HTML visual simulator and audit dashboard."""

from __future__ import annotations

import html
from pathlib import Path

from promoradar.config import AppConfig
from promoradar.engine.copywriter import classify_discount_tier
from promoradar.engine.pipeline import PipelineReport, PublishedEntry
from promoradar.models import DEFAULT_TOPICS


def _brl(val: float) -> str:
    return f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _render_entry_card(entry: PublishedEntry) -> str:
    scored = entry.scored
    deal = scored.deal
    bd = scored.breakdown
    topic_label = next((t.title for t in DEFAULT_TOPICS if t.key == scored.topic), scored.topic.value)

    tier = classify_discount_tier(scored)
    cls_map = {
        "bug": "badge-drop",
        "historico": "badge-fire",
        "descontasso": "badge-fire",
        "bom_desconto": "badge-ok",
        "descontinho": "badge-ok",
        "verificada": "badge-ok",
    }
    badge_cls = cls_map.get(tier.code, "badge-ok")
    drop_suffix = f" (-{bd.real_drop_pct:.0f}%)" if bd.real_drop_pct >= 10.0 else ""
    badge_txt = f"{tier.emoji} {tier.label}{drop_suffix}"

    status_pill = (
        '<span class="pill pill-live">POSTADO AGORA</span>'
        if entry.status == "posted"
        else f'<span class="pill pill-queue">FILA PICO: {html.escape(entry.scheduled_for or "")}</span>'
    )

    ref_html = ""
    if deal.original_price_brl and deal.original_price_brl > deal.price_brl:
        ref_html = f'<span class="old-price">De R$ {_brl(deal.original_price_brl)}</span>'

    tax_html = ""
    if deal.is_international and deal.tax_estimate:
        tax_cls = "tax-ok" if deal.tax_estimate.is_under_50_usd else "tax-warn"
        tax_html = f'<div class="tax-box {tax_cls}">{html.escape(deal.tax_estimate.badge_text)}</div>'

    coupon_html = ""
    if deal.coupon_code:
        coupon_html = (
            f'<div class="coupon-box">🎟️ Cupom: <code>{html.escape(deal.coupon_code)}</code></div>'
        )

    img_html = (
        f'<img class="deal-img" src="{html.escape(deal.image_url)}" alt="{html.escape(entry.headline)}" loading="lazy" />'
        if deal.image_url
        else '<div class="deal-img-placeholder">🛍️ PromoRadar</div>'
    )

    reasons_html = "".join(f"<li>{html.escape(r)}</li>" for r in bd.reasons)

    return f"""
    <article class="deal-card" data-topic="{html.escape(scored.topic.value)}">
      <div class="card-top">
        <span class="{badge_cls}">{badge_txt}</span>
        {status_pill}
      </div>
      <div class="card-meta-store">{html.escape(deal.marketplace.display_name)} • {html.escape(topic_label)}</div>
      {img_html}
      <h3>{html.escape(entry.headline)}</h3>
      <p class="hook">{html.escape(entry.hook)}</p>
      <div class="price-row">
        {ref_html}
        <span class="new-price">R$ {_brl(deal.price_brl)}</span>
      </div>
      {tax_html}
      {coupon_html}
      <div class="stats-line">
        ⭐ {deal.seller_rating or 4.8:.1f} &nbsp;•&nbsp; 📦 {deal.sales_count:,} vendas &nbsp;•&nbsp; 🎯 Score <b>{scored.score:.1f}/100</b> &nbsp;•&nbsp; 💵 Est. Comissão <b>R$ {_brl(bd.estimated_commission_brl)}</b>
      </div>
      <details class="audit-details">
        <summary>Raio-X do Algoritmo (Por que foi aprovada)</summary>
        <ul>
          <li>Desconto/Histórico: {bd.discount_pts:.1f}/35 pts (queda real {bd.real_drop_pct:.1f}%)</li>
          <li>Comissão BRL: {bd.commission_pts:.1f}/25 pts</li>
          <li>Prova Social: {bd.social_pts:.1f}/20 pts</li>
          <li>Bônus: +{bd.bonus_pts:.1f} | Penalidade: -{bd.penalty_pts:.1f}</li>
          {reasons_html}
        </ul>
      </details>
      <div class="tg-buttons">
        <a class="btn-cta" href="{html.escape(entry.tracked_url)}" target="_blank" rel="noopener">🛒 PEGAR PROMOÇÃO</a>
        <div class="btn-votes">
          <button type="button" onclick="bumpVote(this)">🔥 Valeu (<span>0</span>)</button>
          <button type="button" onclick="bumpVote(this)">❄️ Caro (<span>0</span>)</button>
          <button type="button" onclick="bumpVote(this)">⚠️ Esgotou (<span>0</span>)</button>
        </div>
      </div>
    </article>
    """


def render_preview_html(
    report: PipelineReport,
    config: AppConfig,
    output_path: str | Path = "preview.html",
) -> Path:
    """Write a complete interactive HTML preview simulating the Telegram supergroup."""
    all_entries = report.published + report.queued
    topic_counts: dict[str, int] = {t.key.value: 0 for t in DEFAULT_TOPICS}
    est_commission_total = 0.0
    for entry in all_entries:
        k = entry.scored.topic.value
        topic_counts[k] = topic_counts.get(k, 0) + 1
        est_commission_total += entry.scored.breakdown.estimated_commission_brl

    sidebar_items = [
        '<button class="topic-btn active" onclick="filterTopic(\'all\', this)">🌐 Todos os Tópicos '
        f'<span>{len(all_entries)}</span></button>'
    ]
    for spec in DEFAULT_TOPICS:
        cnt = topic_counts.get(spec.key.value, 0)
        sidebar_items.append(
            f'<button class="topic-btn" onclick="filterTopic(\'{spec.key.value}\', this)">'
            f'{html.escape(spec.title)} <span>{cnt}</span></button>'
        )

    cards_html = "\n".join(_render_entry_card(e) for e in all_entries)
    rejected_rows = "\n".join(
        f"<tr><td>{html.escape(s.deal.marketplace.display_name)}</td>"
        f"<td>{html.escape(s.deal.title[:60])}</td>"
        f"<td>R$ {_brl(s.deal.effective_total_brl)}</td>"
        f'<td class="rej-reason">{html.escape(s.rejection_reason or "Score insuficiente")}</td></tr>'
        for s in report.rejected
    )
    alerts_rows = "\n".join(
        f"<li>🔔 <b>@{html.escape(a['username'] or str(a['user_id']))}</b> (alerta <code>{html.escape(a['keyword'])}</code>) "
        f"→ {html.escape(a['deal_title'][:55])} por <b>R$ {_brl(float(a['price_brl']))}</b></li>"
        for a in report.triggered_alerts
    ) or "<li>Nenhum alerta pessoal disparado neste ciclo.</li>"

    page = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>PromoRadar 100x — Simulador do Supergrupo Telegram</title>
<style>
  :root {{
    --bg: #0e1621;
    --panel: #17212b;
    --card: #1e2c3a;
    --border: #2b3a4a;
    --text: #eef3f8;
    --muted: #8ea1b4;
    --accent: #38bdf8;
    --green: #22c55e;
    --amber: #f59e0b;
    --red: #ef4444;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: var(--bg); color: var(--text);
  }}
  header {{
    padding: 18px 24px; background: var(--panel); border-bottom: 1px solid var(--border);
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 16px;
  }}
  header h1 {{ margin: 0; font-size: 20px; }}
  header p {{ margin: 4px 0 0; color: var(--muted); font-size: 13px; }}
  .kpi-strip {{ display: flex; flex-wrap: wrap; gap: 10px; }}
  .kpi {{
    background: var(--card); border: 1px solid var(--border); border-radius: 10px;
    padding: 8px 14px; font-size: 12px;
  }}
  .kpi b {{ display: block; font-size: 16px; color: var(--accent); }}
  .layout {{ display: grid; grid-template-columns: 280px 1fr; min-height: calc(100vh - 82px); }}
  aside {{
    background: var(--panel); border-right: 1px solid var(--border); padding: 16px;
    display: flex; flex-direction: column; gap: 8px;
  }}
  .topic-btn {{
    display: flex; justify-content: space-between; align-items: center;
    background: transparent; color: var(--text); border: 1px solid transparent;
    border-radius: 8px; padding: 10px 12px; text-align: left; cursor: pointer; font-size: 13px;
  }}
  .topic-btn:hover, .topic-btn.active {{ background: var(--card); border-color: var(--accent); }}
  .topic-btn span {{ background: #263646; padding: 2px 8px; border-radius: 99px; font-size: 11px; }}
  main {{ padding: 22px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(330px, 1fr)); gap: 16px; }}
  .deal-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 14px; display: flex; flex-direction: column; gap: 8px;
  }}
  .card-top {{ display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; }}
  .badge-fire {{ background: #7c2d12; color: #fed7aa; padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: 700; }}
  .badge-drop {{ background: #7f1d1d; color: #fecaca; padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: 700; }}
  .badge-ok {{ background: #14532d; color: #bbf7d0; padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: 700; }}
  .pill {{ font-size: 10px; padding: 3px 7px; border-radius: 99px; font-weight: 600; }}
  .pill-live {{ background: rgba(34,197,94,0.18); color: #86efac; }}
  .pill-queue {{ background: rgba(245,158,11,0.18); color: #fcd34d; }}
  .card-meta-store {{ color: var(--muted); font-size: 12px; }}
  .deal-img {{ width: 100%; height: 150px; object-fit: cover; border-radius: 10px; background: #0b121a; }}
  .deal-img-placeholder {{
    height: 150px; border-radius: 10px; background: #0b121a; display: flex;
    align-items: center; justify-content: center; color: var(--muted);
  }}
  h3 {{ margin: 2px 0 0; font-size: 15px; line-height: 1.3; }}
  .hook {{ margin: 0; font-size: 12.5px; color: #cbd5e1; font-style: italic; }}
  .price-row {{ display: flex; align-items: baseline; gap: 10px; margin-top: 4px; }}
  .old-price {{ text-decoration: line-through; color: var(--muted); font-size: 13px; }}
  .new-price {{ font-size: 21px; font-weight: 800; color: var(--green); }}
  .tax-box {{ padding: 6px 9px; border-radius: 8px; font-size: 11.5px; }}
  .tax-ok {{ background: rgba(34,197,94,0.14); color: #bbf7d0; }}
  .tax-warn {{ background: rgba(245,158,11,0.16); color: #fde68a; }}
  .coupon-box {{ background: #13202c; border: 1px dashed var(--accent); padding: 6px 9px; border-radius: 8px; font-size: 12px; }}
  .stats-line {{ font-size: 11.5px; color: var(--muted); }}
  .audit-details {{ font-size: 11.5px; color: #cbd5e1; background: #141f2a; padding: 6px 9px; border-radius: 8px; }}
  .audit-details summary {{ cursor: pointer; color: var(--accent); font-weight: 600; }}
  .audit-details ul {{ margin: 6px 0 0; padding-left: 16px; }}
  .tg-buttons {{ margin-top: auto; display: flex; flex-direction: column; gap: 6px; padding-top: 6px; }}
  .btn-cta {{
    display: block; text-align: center; background: #2aabee; color: #05131f;
    text-decoration: none; font-weight: 800; padding: 9px; border-radius: 8px; font-size: 13px;
  }}
  .btn-votes {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }}
  .btn-votes button {{
    background: #273747; border: 1px solid var(--border); color: var(--text);
    border-radius: 7px; padding: 6px 4px; font-size: 11px; cursor: pointer;
  }}
  .section-box {{
    margin-top: 26px; background: var(--panel); border: 1px solid var(--border);
    border-radius: 14px; padding: 16px;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; margin-top: 10px; }}
  th, td {{ text-align: left; padding: 8px; border-bottom: 1px solid var(--border); }}
  .rej-reason {{ color: #fca5a5; }}
  @media (max-width: 820px) {{
    .layout {{ grid-template-columns: 1fr; }}
    aside {{ border-right: none; border-bottom: 1px solid var(--border); }}
  }}
</style>
</head>
<body>
<header>
  <div>
    <h1>🚀 PromoRadar 100x — Supergrupo Fórum Telegram</h1>
    <p>Custo de infra: R$ 0/mês (GitHub Actions + Turso / Oracle Always Free) • Anti-Desconto Falso • Remessa Conforme BR</p>
  </div>
  <div class="kpi-strip">
    <div class="kpi">Coletadas<b>{report.collected_count}</b></div>
    <div class="kpi">Aprovadas<b>{report.approved_count}</b></div>
    <div class="kpi">Bloqueadas (Anti-Lixo)<b>{report.rejected_count}</b></div>
    <div class="kpi">Alertas DM<b>{report.alerts_sent_count}</b></div>
    <div class="kpi">Comissão Potencial<b>R$ {_brl(est_commission_total)}</b></div>
  </div>
</header>
<div class="layout">
  <aside>
    <div style="font-size:12px;color:var(--muted);font-weight:700;margin-bottom:4px;">TÓPICOS DO SUPERGRUPO</div>
    {"".join(sidebar_items)}
    <div class="section-box" style="margin-top:14px;font-size:12px;">
      <b>🔔 Alertas DM Disparados</b>
      <ul style="padding-left:16px;margin:8px 0 0;">{alerts_rows}</ul>
    </div>
  </aside>
  <main>
    <div class="grid" id="cards-grid">
      {cards_html}
    </div>
    <div class="section-box">
      <h2 style="margin:0;font-size:16px;">🛡️ Radar Anti-Lixo — Ofertas Rejeitadas Automaticamente</h2>
      <p style="margin:4px 0 0;color:var(--muted);font-size:12.5px;">Protege a retenção do grupo bloqueando "metade do dobro", vendedores vermelhos, nota baixa e importados acima de US$ 50 com imposto abusivo.</p>
      <table>
        <thead><tr><th>Loja</th><th>Produto</th><th>Custo Final</th><th>Motivo da Rejeição</th></tr></thead>
        <tbody>{rejected_rows}</tbody>
      </table>
    </div>
  </main>
</div>
<script>
function filterTopic(topic, btn) {{
  document.querySelectorAll('.topic-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('.deal-card').forEach(card => {{
    card.style.display = (topic === 'all' || card.dataset.topic === topic) ? 'flex' : 'none';
  }});
}}
function bumpVote(btn) {{
  const span = btn.querySelector('span');
  span.textContent = String(Number(span.textContent) + 1);
}}
</script>
</body>
</html>
"""
    dest = Path(output_path)
    dest.write_text(page, encoding="utf-8")
    return dest
