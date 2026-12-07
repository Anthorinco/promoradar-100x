"""End-to-end autonomous collection, scoring, alert matching, and publishing pipeline."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

from promoradar.adapters.base import BaseMarketplaceAdapter
from promoradar.config import AppConfig
from promoradar.db.repository import PromoRepository
from promoradar.engine.copywriter import RuleBasedCopywriter
from promoradar.engine.scheduler import next_peak_slot, should_post_immediately
from promoradar.engine.scorer import DealScorer
from promoradar.models import DEFAULT_TOPICS, Deal, ScoredDeal
from promoradar.telegram.client import TelegramAPIError, TelegramClient
from promoradar.telegram.formatter import build_deal_keyboard, escape_html, format_deal_html

logger = logging.getLogger(__name__)


@dataclass
class PublishedEntry:
    """Published or queued deal snapshot for reports and HTML preview."""

    scored: ScoredDeal
    headline: str
    hook: str
    affiliate_url: str
    tracked_url: str
    caption_html: str
    post_id: int | None = None
    scheduled_for: str | None = None
    status: str = "posted"


@dataclass
class PipelineReport:
    """Structured summary of a full autonomous pipeline execution."""

    collected_count: int = 0
    approved_count: int = 0
    rejected_count: int = 0
    deduped_count: int = 0
    posted_count: int = 0
    queued_count: int = 0
    alerts_sent_count: int = 0
    adapter_errors: dict[str, str] = field(default_factory=dict)
    published: list[PublishedEntry] = field(default_factory=list)
    queued: list[PublishedEntry] = field(default_factory=list)
    rejected: list[ScoredDeal] = field(default_factory=list)
    triggered_alerts: list[dict[str, Any]] = field(default_factory=list)


def wrap_click_tracker(
    base_url: str,
    affiliate_url: str,
    marketplace: str,
    topic: str,
    external_id: str,
) -> str:
    """Optionally route clicks through our Cloudflare Worker tracker."""
    if not base_url:
        return affiliate_url
    slug = hashlib.sha1(f"{marketplace}:{external_id}".encode("utf-8")).hexdigest()[:10]
    query = urlencode({"to": affiliate_url, "m": marketplace, "c": topic})
    return f"{base_url.rstrip('/')}/go/{slug}?{query}"


class PromoPipeline:
    """Orchestrates adapters -> price history -> scorer -> alerts -> Telegram."""

    def __init__(
        self,
        config: AppConfig,
        repo: PromoRepository,
        tg: TelegramClient,
        *,
        scorer: DealScorer | None = None,
        copywriter: RuleBasedCopywriter | None = None,
    ) -> None:
        self.config = config
        self.repo = repo
        self.tg = tg
        self.scorer = scorer or DealScorer(config)
        self.copywriter = copywriter or RuleBasedCopywriter(config)

    def run_cycle(
        self,
        adapters: list[BaseMarketplaceAdapter],
        *,
        post_immediately_in_batch: bool = True,
        now_utc: datetime | None = None,
    ) -> PipelineReport:
        """Execute a complete autonomous cycle."""
        report = PipelineReport()
        target_chat = self.config.telegram_group_chat_id or self.config.telegram_channel_chat_id
        topics_map = self._ensure_topic_map(target_chat) if target_chat else {}

        # 1. Flush any due scheduled posts first
        now_dt = now_utc or datetime.now(timezone.utc)
        due_items = self.repo.list_due_queued_posts(
            now_iso=now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            limit=self.config.max_posts_per_run,
        )
        for q_item in due_items:
            if report.posted_count >= self.config.max_posts_per_run or not target_chat:
                break
            self._publish_payload(
                target_chat=target_chat,
                thread_id=topics_map.get(q_item.topic_key),
                marketplace=q_item.marketplace,
                external_id=q_item.external_id,
                topic_key=q_item.topic_key,
                payload=q_item.payload,
            )
            self.repo.update_queue_status(q_item.id, "posted")
            report.posted_count += 1

        # 2. Collect raw deals across all configured adapters safely
        raw_deals: list[Deal] = []
        adapter_by_market: dict[str, BaseMarketplaceAdapter] = {}
        for adapter in adapters:
            adapter_by_market[adapter.marketplace.value] = adapter
            if not adapter.is_configured():
                continue
            try:
                fetched = adapter.fetch_deals(self.config.keywords, limit_per_keyword=10)
                raw_deals.extend(fetched)
            except Exception as exc:
                name = adapter.__class__.__name__
                logger.warning("Adapter %s failed: %s", name, exc)
                report.adapter_errors[name] = str(exc)

        report.collected_count = len(raw_deals)

        # 3. Evaluate against historical stats BEFORE recording the new price point
        eligible_deals: list[ScoredDeal] = []
        seen_in_cycle: set[tuple[str, str]] = set()
        for deal in raw_deals:
            dedup_key = (deal.marketplace.value, deal.external_id)
            if dedup_key in seen_in_cycle:
                continue
            seen_in_cycle.add(dedup_key)

            stats = self.repo.get_price_stats(deal.marketplace.value, deal.external_id, days=30)
            recent_topic_posts = (
                self.repo.count_recent_posts_in_topic(deal.topic_hint.value, hours=6)
                if deal.topic_hint
                else 0
            )
            scored = self.scorer.score_deal(deal, stats, recent_topic_posts=recent_topic_posts)
            self.repo.upsert_product_and_record_price(deal, topic=scored.topic)

            if not scored.eligible:
                report.rejected_count += 1
                report.rejected.append(scored)
                continue

            if self.repo.was_recently_posted(
                deal.marketplace.value,
                deal.external_id,
                deal.effective_total_brl,
                dedup_days=self.config.dedup_days,
            ):
                report.deduped_count += 1
                continue

            eligible_deals.append(scored)

        eligible_deals.sort(key=lambda s: s.score, reverse=True)
        report.approved_count = len(eligible_deals)

        # 4. Dispatch personal alerts + publish or schedule top deals
        for scored in eligible_deals:
            deal = scored.deal
            aff_url = deal.affiliate_url
            if not aff_url:
                adapter = adapter_by_market.get(deal.marketplace.value)
                aff_url = adapter.build_affiliate_link(deal.url, sub_id=scored.topic.value) if adapter else deal.url

            tracked_url = wrap_click_tracker(
                self.config.click_tracker_base_url,
                aff_url,
                deal.marketplace.value,
                scored.topic.value,
                deal.external_id,
            )

            # Personal alerts fire immediately for every matching user
            alerts_sent = self._dispatch_personal_alerts(scored, tracked_url, report)
            report.alerts_sent_count += alerts_sent

            headline, hook = self.copywriter.generate_copy(scored)
            caption = format_deal_html(scored, headline, hook, tracked_url)

            is_flash = should_post_immediately(
                scored.score,
                scored.breakdown.is_historical_low,
                self.config.flash_deal_min_score,
            )
            can_post_now = (
                target_chat
                and report.posted_count < self.config.max_posts_per_run
                and (is_flash or post_immediately_in_batch)
            )

            payload = {
                "marketplace": deal.marketplace.value,
                "external_id": deal.external_id,
                "title": deal.title,
                "url": deal.url,
                "affiliate_url": tracked_url,
                "image_url": deal.image_url,
                "price_brl": deal.effective_total_brl,
                "score": scored.score,
                "estimated_commission_brl": scored.breakdown.estimated_commission_brl,
                "caption_html": caption,
            }

            if can_post_now:
                post_id = self._publish_payload(
                    target_chat=target_chat,
                    thread_id=topics_map.get(scored.topic.value),
                    marketplace=deal.marketplace.value,
                    external_id=deal.external_id,
                    topic_key=scored.topic.value,
                    payload=payload,
                )
                report.posted_count += 1
                report.published.append(
                    PublishedEntry(
                        scored=scored,
                        headline=headline,
                        hook=hook,
                        affiliate_url=aff_url,
                        tracked_url=tracked_url,
                        caption_html=caption,
                        post_id=post_id,
                        status="posted",
                    )
                )
            else:
                slot = next_peak_slot(now_dt).strftime("%Y-%m-%dT%H:%M:%SZ")
                self.repo.enqueue_post(
                    marketplace=deal.marketplace.value,
                    external_id=deal.external_id,
                    topic_key=scored.topic.value,
                    payload=payload,
                    score=scored.score,
                    scheduled_for=slot,
                    status="approved",
                )
                report.queued_count += 1
                report.queued.append(
                    PublishedEntry(
                        scored=scored,
                        headline=headline,
                        hook=hook,
                        affiliate_url=aff_url,
                        tracked_url=tracked_url,
                        caption_html=caption,
                        scheduled_for=slot,
                        status="queued",
                    )
                )

        return report

    def _ensure_topic_map(self, chat_id: str) -> dict[str, int]:
        existing = self.repo.get_forum_topics(chat_id)
        if existing or not self.config.dry_run:
            return existing
        for idx, spec in enumerate(DEFAULT_TOPICS, start=101):
            self.repo.save_forum_topic(chat_id, spec.key.value, idx, spec.title)
            existing[spec.key.value] = idx
        return existing

    def _dispatch_personal_alerts(
        self,
        scored: ScoredDeal,
        tracked_url: str,
        report: PipelineReport,
    ) -> int:
        deal = scored.deal
        matches = self.repo.find_matching_alerts(deal)
        sent_count = 0
        for alert in matches:
            text = (
                f"🔔 <b>Alerta Pessoal Disparado (#{alert.id}: {escape_html(alert.keyword)})</b>\n\n"
                f"<b>{escape_html(deal.title)}</b>\n"
                f"💰 <b>R$ {deal.effective_total_brl:.2f}</b> em {escape_html(deal.marketplace.display_name)} "
                f"(Score {scored.score:.0f}/100)\n"
                f'🛒 <a href="{tracked_url}">Abrir oferta agora</a>'
            )
            try:
                self.tg.send_message(chat_id=alert.user_id, text=text)
                self.repo.mark_alert_triggered(alert.id, deal.marketplace.value, deal.external_id)
                report.triggered_alerts.append(
                    {
                        "alert_id": alert.id,
                        "user_id": alert.user_id,
                        "username": alert.username,
                        "keyword": alert.keyword,
                        "deal_title": deal.title,
                        "price_brl": deal.effective_total_brl,
                    }
                )
                sent_count += 1
            except Exception as exc:
                logger.warning("Failed to send DM alert %s to %s: %s", alert.id, alert.user_id, exc)
        return sent_count

    def _publish_payload(
        self,
        *,
        target_chat: str,
        thread_id: int | None,
        marketplace: str,
        external_id: str,
        topic_key: str,
        payload: dict[str, Any],
    ) -> int:
        caption = str(payload["caption_html"])
        aff_url = str(payload["affiliate_url"])
        image_url = payload.get("image_url")
        temp_kb = build_deal_keyboard(0, aff_url)

        if image_url:
            sent = self.tg.send_photo(
                chat_id=target_chat,
                photo=str(image_url),
                caption=caption,
                message_thread_id=thread_id,
                reply_markup=temp_kb,
            )
        else:
            sent = self.tg.send_message(
                chat_id=target_chat,
                text=caption,
                message_thread_id=thread_id,
                reply_markup=temp_kb,
                disable_web_page_preview=False,
            )

        msg_id = int(sent["message_id"])
        post_id = self.repo.record_posted_deal(
            marketplace=marketplace,
            external_id=external_id,
            title=str(payload["title"]),
            topic_key=topic_key,
            chat_id=str(target_chat),
            message_id=msg_id,
            thread_id=thread_id,
            price_brl=float(payload["price_brl"]),
            score=float(payload["score"]),
            estimated_commission_brl=float(payload.get("estimated_commission_brl") or 0.0),
            affiliate_url=aff_url,
            caption_html=caption,
        )
        if not self.config.dry_run:
            try:
                self.tg.edit_message_reply_markup(
                    chat_id=target_chat,
                    message_id=msg_id,
                    reply_markup=build_deal_keyboard(post_id, aff_url),
                )
            except TelegramAPIError:
                pass

        mirror_id = self.config.telegram_channel_chat_id
        if mirror_id and str(mirror_id) != str(target_chat):
            mirror_kb = build_deal_keyboard(post_id, aff_url)
            if image_url:
                self.tg.send_photo(
                    chat_id=mirror_id,
                    photo=str(image_url),
                    caption=caption,
                    reply_markup=mirror_kb,
                )
            else:
                self.tg.send_message(
                    chat_id=mirror_id,
                    text=caption,
                    reply_markup=mirror_kb,
                )
        return post_id
