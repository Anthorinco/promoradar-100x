"""Repository operations for price history, deduplication, queue, votes, and alerts."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from promoradar.db.backend import DatabaseBackend
from promoradar.db.schema import get_schema_statements
from promoradar.models import Deal, PriceStats, QueuedPost, TopicKey, UserAlert


def utc_now_iso() -> str:
    """Return current UTC timestamp in sortable ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_cutoff_iso(days: int = 0, hours: int = 0) -> str:
    """Return ISO-8601 UTC timestamp in the past."""
    dt = datetime.now(timezone.utc) - timedelta(days=days, hours=hours)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class PromoRepository:
    """High-level data access layer over SQLite or Turso."""

    def __init__(self, backend: DatabaseBackend) -> None:
        self.backend = backend

    def init_schema(self) -> None:
        """Create all tables and indexes if they do not exist."""
        self.backend.executescript(get_schema_statements(self.backend.dialect))

    def upsert_product_and_record_price(
        self,
        deal: Deal,
        topic: TopicKey | None = None,
        recorded_at: str | None = None,
    ) -> None:
        """Upsert product metadata and append a price observation."""
        now = recorded_at or utc_now_iso()
        topic_val = (topic or deal.topic_hint or TopicKey.CUPONS).value
        self.backend.execute(
            """
            INSERT INTO products (
                marketplace, external_id, title, url, affiliate_url, image_url,
                category, topic_key, seller_name, seller_rating, sales_count,
                commission_rate, last_price, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(marketplace, external_id) DO UPDATE SET
                title = excluded.title,
                url = excluded.url,
                affiliate_url = COALESCE(excluded.affiliate_url, products.affiliate_url),
                image_url = COALESCE(excluded.image_url, products.image_url),
                category = excluded.category,
                topic_key = excluded.topic_key,
                seller_name = excluded.seller_name,
                seller_rating = COALESCE(excluded.seller_rating, products.seller_rating),
                sales_count = CASE
                    WHEN excluded.sales_count > products.sales_count THEN excluded.sales_count
                    ELSE products.sales_count
                END,
                commission_rate = CASE
                    WHEN excluded.commission_rate > products.commission_rate THEN excluded.commission_rate
                    ELSE products.commission_rate
                END,
                last_price = excluded.last_price,
                updated_at = excluded.updated_at
            """,
            (
                deal.marketplace.value,
                deal.external_id,
                deal.title,
                deal.url,
                deal.affiliate_url,
                deal.image_url,
                deal.category,
                topic_val,
                deal.seller_name,
                deal.seller_rating,
                deal.sales_count,
                deal.commission_rate,
                round(deal.effective_total_brl, 2),
                now,
            ),
        )
        self.backend.execute(
            """
            INSERT INTO price_history (
                marketplace, external_id, price_brl, original_price_brl, recorded_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                deal.marketplace.value,
                deal.external_id,
                round(deal.effective_total_brl, 2),
                round(deal.original_price_brl, 2) if deal.original_price_brl else None,
                now,
            ),
        )

    def get_price_stats(self, marketplace: str, external_id: str, days: int = 30) -> PriceStats:
        """Compute 30-day average and all-time minimum price for a product."""
        cutoff = utc_cutoff_iso(days=days)
        recent = self.backend.fetchone(
            """
            SELECT COUNT(*) AS samples, AVG(price_brl) AS avg_30d, MAX(price_brl) AS max_30d
            FROM price_history
            WHERE marketplace = ? AND external_id = ? AND recorded_at >= ?
            """,
            (marketplace, external_id, cutoff),
        )
        all_time = self.backend.fetchone(
            """
            SELECT MIN(price_brl) AS min_ever
            FROM price_history
            WHERE marketplace = ? AND external_id = ?
            """,
            (marketplace, external_id),
        )
        if not recent or not recent.get("samples"):
            return PriceStats()
        return PriceStats(
            samples=int(recent["samples"]),
            avg_30d=float(recent["avg_30d"]) if recent.get("avg_30d") is not None else None,
            min_ever=float(all_time["min_ever"]) if all_time and all_time.get("min_ever") is not None else None,
            max_30d=float(recent["max_30d"]) if recent.get("max_30d") is not None else None,
        )

    def was_recently_posted(
        self,
        marketplace: str,
        external_id: str,
        current_price: float,
        dedup_days: int = 7,
        min_new_drop_pct: float = 15.0,
    ) -> bool:
        """Prevent duplicate posting unless price dropped materially since last post."""
        cutoff = utc_cutoff_iso(days=dedup_days)
        row = self.backend.fetchone(
            """
            SELECT price_brl, posted_at
            FROM posted_deals
            WHERE marketplace = ? AND external_id = ? AND posted_at >= ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (marketplace, external_id, cutoff),
        )
        if not row:
            return False
        prev_price = float(row["price_brl"])
        if prev_price <= 0:
            return True
        drop_since_last = (1.0 - (current_price / prev_price)) * 100.0
        return drop_since_last < min_new_drop_pct

    def count_recent_posts_in_topic(self, topic_key: str, hours: int = 6) -> int:
        """Count how many deals were posted to a topic recently."""
        cutoff = utc_cutoff_iso(hours=hours)
        row = self.backend.fetchone(
            "SELECT COUNT(*) AS cnt FROM posted_deals WHERE topic_key = ? AND posted_at >= ?",
            (topic_key, cutoff),
        )
        return int(row["cnt"]) if row else 0

    def record_posted_deal(
        self,
        *,
        marketplace: str,
        external_id: str,
        title: str,
        topic_key: str,
        chat_id: str,
        message_id: int,
        thread_id: int | None,
        price_brl: float,
        score: float,
        estimated_commission_brl: float,
        affiliate_url: str,
        caption_html: str,
    ) -> int:
        """Persist a published deal post and return its post_id."""
        post_id = self.backend.execute(
            """
            INSERT INTO posted_deals (
                marketplace, external_id, title, topic_key, chat_id, message_id,
                thread_id, price_brl, score, estimated_commission_brl,
                affiliate_url, caption_html, status, posted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (
                marketplace,
                external_id,
                title,
                topic_key,
                str(chat_id),
                int(message_id),
                int(thread_id) if thread_id is not None else None,
                round(price_brl, 2),
                round(score, 2),
                round(estimated_commission_brl, 2),
                affiliate_url,
                caption_html,
                utc_now_iso(),
            ),
        )
        return int(post_id or 0)

    def get_posted_deal(self, post_id: int) -> dict[str, Any] | None:
        """Fetch a published deal row by id."""
        return self.backend.fetchone("SELECT * FROM posted_deals WHERE id = ?", (post_id,))

    def register_vote(self, post_id: int, user_id: int, vote_type: str) -> tuple[bool, dict[str, Any]]:
        """Record a unique user vote ('hot', 'cold', 'expired') and return updated counts."""
        if vote_type not in {"hot", "cold", "expired"}:
            raise ValueError(f"Invalid vote type: {vote_type}")

        existing = self.backend.fetchone(
            "SELECT 1 AS ok FROM deal_votes WHERE post_id = ? AND user_id = ? AND vote_type = ?",
            (post_id, user_id, vote_type),
        )
        if existing:
            row = self.get_posted_deal(post_id) or {}
            return False, row

        self.backend.execute(
            "INSERT INTO deal_votes (post_id, user_id, vote_type, voted_at) VALUES (?, ?, ?, ?)",
            (post_id, user_id, vote_type, utc_now_iso()),
        )
        col_map = {
            "hot": "votes_hot",
            "cold": "votes_cold",
            "expired": "votes_expired",
        }
        col = col_map[vote_type]
        self.backend.execute(
            f"UPDATE posted_deals SET {col} = {col} + 1 WHERE id = ?",
            (post_id,),
        )
        updated = self.get_posted_deal(post_id) or {}
        return True, updated

    def mark_deal_expired(self, post_id: int) -> None:
        """Mark a published deal as expired."""
        self.backend.execute("UPDATE posted_deals SET status = 'expired' WHERE id = ?", (post_id,))

    def enqueue_post(
        self,
        *,
        marketplace: str,
        external_id: str,
        topic_key: str,
        payload: dict[str, Any],
        score: float,
        scheduled_for: str,
        status: str = "pending",
    ) -> int:
        """Queue a post for peak-hour delivery or admin approval."""
        qid = self.backend.execute(
            """
            INSERT INTO post_queue (
                marketplace, external_id, topic_key, payload_json, score,
                scheduled_for, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                marketplace,
                external_id,
                topic_key,
                json.dumps(payload, ensure_ascii=False),
                round(score, 2),
                scheduled_for,
                status,
                utc_now_iso(),
            ),
        )
        return int(qid or 0)

    def get_queued_post(self, queue_id: int) -> QueuedPost | None:
        """Load a single queued post by id."""
        row = self.backend.fetchone("SELECT * FROM post_queue WHERE id = ?", (queue_id,))
        return self._row_to_queued_post(row) if row else None

    def list_due_queued_posts(self, now_iso: str | None = None, limit: int = 10) -> list[QueuedPost]:
        """List approved/pending posts whose scheduled time has arrived."""
        cutoff = now_iso or utc_now_iso()
        rows = self.backend.fetchall(
            """
            SELECT * FROM post_queue
            WHERE status IN ('pending', 'approved') AND scheduled_for <= ?
            ORDER BY score DESC, id ASC
            LIMIT ?
            """,
            (cutoff, limit),
        )
        return [self._row_to_queued_post(r) for r in rows]

    def update_queue_status(self, queue_id: int, status: str) -> None:
        """Update queue item status ('approved', 'posted', 'rejected')."""
        self.backend.execute("UPDATE post_queue SET status = ? WHERE id = ?", (status, queue_id))

    @staticmethod
    def _row_to_queued_post(row: dict[str, Any]) -> QueuedPost:
        return QueuedPost(
            id=int(row["id"]),
            marketplace=row["marketplace"],
            external_id=row["external_id"],
            topic_key=row["topic_key"],
            payload=json.loads(row["payload_json"]),
            score=float(row["score"]),
            scheduled_for=row["scheduled_for"],
            status=row["status"],
            created_at=row["created_at"],
        )

    def add_user_alert(
        self,
        *,
        user_id: int,
        username: str,
        keyword: str,
        max_price_brl: float | None = None,
        marketplace_filter: str | None = None,
    ) -> int:
        """Create a personal deal alert for a user."""
        aid = self.backend.execute(
            """
            INSERT INTO user_alerts (
                user_id, username, keyword, max_price_brl, marketplace_filter,
                active, created_at
            ) VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (
                int(user_id),
                username,
                keyword.strip().lower(),
                float(max_price_brl) if max_price_brl is not None else None,
                marketplace_filter.strip().lower() if marketplace_filter else None,
                utc_now_iso(),
            ),
        )
        return int(aid or 0)

    def list_user_alerts(self, user_id: int) -> list[UserAlert]:
        """Return active alerts owned by a user."""
        rows = self.backend.fetchall(
            "SELECT * FROM user_alerts WHERE user_id = ? AND active = 1 ORDER BY id DESC",
            (int(user_id),),
        )
        return [self._row_to_alert(r) for r in rows]

    def remove_user_alert(self, user_id: int, alert_id: int) -> bool:
        """Deactivate a user's alert by id."""
        row = self.backend.fetchone(
            "SELECT id FROM user_alerts WHERE id = ? AND user_id = ? AND active = 1",
            (int(alert_id), int(user_id)),
        )
        if not row:
            return False
        self.backend.execute("UPDATE user_alerts SET active = 0 WHERE id = ?", (int(alert_id),))
        return True

    def find_matching_alerts(self, deal: Deal) -> list[UserAlert]:
        """Find active alerts matching title, max price, and marketplace without repeat spam."""
        rows = self.backend.fetchall("SELECT * FROM user_alerts WHERE active = 1")
        title_lower = deal.title.lower()
        effective_price = deal.effective_total_brl
        matches: list[UserAlert] = []
        for r in rows:
            alert = self._row_to_alert(r)
            if alert.marketplace_filter and alert.marketplace_filter != deal.marketplace.value:
                continue
            if alert.max_price_brl is not None and effective_price > alert.max_price_brl:
                continue
            tokens = [tok for tok in alert.keyword.split() if tok]
            if not tokens or not all(tok in title_lower for tok in tokens):
                continue
            delivered = self.backend.fetchone(
                """
                SELECT 1 AS ok FROM alert_deliveries
                WHERE alert_id = ? AND marketplace = ? AND external_id = ?
                """,
                (alert.id, deal.marketplace.value, deal.external_id),
            )
            if delivered:
                continue
            matches.append(alert)
        return matches

    def mark_alert_triggered(self, alert_id: int, marketplace: str, external_id: str) -> None:
        """Record alert delivery so the same deal is not DM'd twice for the same alert."""
        now = utc_now_iso()
        self.backend.execute(
            "UPDATE user_alerts SET last_triggered_at = ? WHERE id = ?",
            (now, alert_id),
        )
        self.backend.execute(
            """
            INSERT INTO alert_deliveries (alert_id, marketplace, external_id, sent_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(alert_id, marketplace, external_id) DO NOTHING
            """,
            (alert_id, marketplace, external_id, now),
        )

    @staticmethod
    def _row_to_alert(row: dict[str, Any]) -> UserAlert:
        return UserAlert(
            id=int(row["id"]),
            user_id=int(row["user_id"]),
            username=row.get("username") or "",
            keyword=row["keyword"],
            max_price_brl=float(row["max_price_brl"]) if row.get("max_price_brl") is not None else None,
            marketplace_filter=row.get("marketplace_filter"),
            active=bool(row["active"]),
            last_triggered_at=row.get("last_triggered_at"),
            created_at=row["created_at"],
        )

    def save_forum_topic(self, chat_id: str, topic_key: str, thread_id: int, title: str) -> None:
        """Persist Telegram forum topic thread_id mapping."""
        self.backend.execute(
            """
            INSERT INTO forum_topics (chat_id, topic_key, thread_id, title)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id, topic_key) DO UPDATE SET
                thread_id = excluded.thread_id,
                title = excluded.title
            """,
            (str(chat_id), topic_key, int(thread_id), title),
        )

    def get_forum_topics(self, chat_id: str) -> dict[str, int]:
        """Return mapping {topic_key: thread_id} for a chat."""
        rows = self.backend.fetchall(
            "SELECT topic_key, thread_id FROM forum_topics WHERE chat_id = ?",
            (str(chat_id),),
        )
        return {r["topic_key"]: int(r["thread_id"]) for r in rows}

    def search_products(self, term: str, limit: int = 5) -> list[dict[str, Any]]:
        """Search known products by keyword."""
        like_term = f"%{term.strip()}%"
        return self.backend.fetchall(
            """
            SELECT p.*, (
                SELECT pd.affiliate_url FROM posted_deals pd
                WHERE pd.marketplace = p.marketplace AND pd.external_id = p.external_id
                ORDER BY pd.id DESC LIMIT 1
            ) AS latest_post_url
            FROM products p
            WHERE LOWER(p.title) LIKE LOWER(?)
            ORDER BY p.updated_at DESC
            LIMIT ?
            """,
            (like_term, int(limit)),
        )

    def get_top_deals_since(self, hours: int = 24, limit: int = 5) -> list[dict[str, Any]]:
        """Return top active deals ordered by score + community votes."""
        cutoff = utc_cutoff_iso(hours=hours)
        return self.backend.fetchall(
            """
            SELECT * FROM posted_deals
            WHERE status = 'active' AND posted_at >= ?
            ORDER BY (score + (votes_hot * 3) - (votes_cold * 4)) DESC, id DESC
            LIMIT ?
            """,
            (cutoff, int(limit)),
        )

    def get_stats_summary(self) -> dict[str, Any]:
        """Return operational summary metrics for /stats and CLI."""
        totals = self.backend.fetchone(
            """
            SELECT
                COUNT(*) AS total_posts,
                SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) AS active_posts,
                SUM(votes_hot) AS total_hot,
                SUM(votes_cold) AS total_cold,
                SUM(votes_expired) AS total_expired,
                COALESCE(SUM(estimated_commission_brl), 0.0) AS total_est_commission
            FROM posted_deals
            """
        ) or {}
        alerts = self.backend.fetchone("SELECT COUNT(*) AS cnt FROM user_alerts WHERE active = 1") or {}
        queued = self.backend.fetchone(
            "SELECT COUNT(*) AS cnt FROM post_queue WHERE status IN ('pending', 'approved')"
        ) or {}
        by_market = self.backend.fetchall(
            """
            SELECT marketplace, COUNT(*) AS cnt,
                   COALESCE(SUM(estimated_commission_brl), 0.0) AS est_commission
            FROM posted_deals
            GROUP BY marketplace
            ORDER BY cnt DESC
            """
        )
        return {
            "total_posts": int(totals.get("total_posts") or 0),
            "active_posts": int(totals.get("active_posts") or 0),
            "total_hot": int(totals.get("total_hot") or 0),
            "total_cold": int(totals.get("total_cold") or 0),
            "total_expired": int(totals.get("total_expired") or 0),
            "total_est_commission": round(float(totals.get("total_est_commission") or 0.0), 2),
            "active_alerts": int(alerts.get("cnt") or 0),
            "queued_posts": int(queued.get("cnt") or 0),
            "by_marketplace": by_market,
        }

    def get_kv(self, key: str) -> str | None:
        """Read persistent key-value state."""
        row = self.backend.fetchone("SELECT value FROM kv_state WHERE key = ?", (key,))
        return str(row["value"]) if row else None

    def set_kv(self, key: str, value: str) -> None:
        """Write persistent key-value state."""
        self.backend.execute(
            """
            INSERT INTO kv_state (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (key, str(value), utc_now_iso()),
        )
