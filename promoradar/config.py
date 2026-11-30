"""Configuration loader with zero-dependency .env parser."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def load_dotenv(path: str | Path = ".env") -> dict[str, str]:
    """Parse a .env file and populate unset environment variables."""
    env_file = Path(path)
    loaded: dict[str, str] = {}
    if not env_file.is_file():
        return loaded

    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        loaded[key] = value
        os.environ.setdefault(key, value)
    return loaded


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "sim", "on"}


def _parse_int(raw: str | None, default: int) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _parse_float(raw: str | None, default: float) -> float:
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


def _parse_csv_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def _parse_int_list(raw: str | None) -> list[int]:
    result: list[int] = []
    for part in _parse_csv_list(raw):
        try:
            result.append(int(part))
        except ValueError:
            continue
    return result


def _parse_kv_map(raw: str | None) -> dict[str, str]:
    """Parse 'domain1:id1,domain2:id2' mappings."""
    mapping: dict[str, str] = {}
    for entry in _parse_csv_list(raw):
        if ":" in entry:
            k, v = entry.split(":", 1)
            k = k.strip().lower()
            v = v.strip()
            if k and v:
                mapping[k] = v
    return mapping


DEFAULT_KEYWORDS: list[str] = [
    "ssd nvme",
    "fone bluetooth",
    "mouse sem fio",
    "teclado mecanico",
    "air fryer",
    "smartwatch",
    "carregador gan",
    "skincare",
]


@dataclass
class AppConfig:
    """Central configuration for PromoRadar 100x."""

    # Telegram
    telegram_bot_token: str = ""
    telegram_group_chat_id: str = ""
    telegram_channel_chat_id: str = ""
    telegram_admin_ids: list[int] = field(default_factory=list)
    dry_run: bool = False

    # Database (Neon PostgreSQL HTTP, Turso HTTP v2, or local SQLite)
    database_url: str = ""
    db_path: str = "data/promoradar.db"
    turso_url: str = ""
    turso_auth_token: str = ""

    # Shopee Affiliate GraphQL
    shopee_app_id: str = ""
    shopee_app_secret: str = ""
    shopee_sub_ids: list[str] = field(default_factory=lambda: ["telegram", "promoradar"])

    # AliExpress Open Platform
    aliexpress_app_key: str = ""
    aliexpress_app_secret: str = ""
    aliexpress_tracking_id: str = ""
    usd_brl_rate: float = 5.80
    br_icms_rate: float = 0.17

    # Amazon Creators API (OAuth2 2026) + fallback tag
    amazon_client_id: str = ""
    amazon_client_secret: str = ""
    amazon_partner_tag: str = ""
    amazon_marketplace: str = "www.amazon.com.br"

    # Affiliate Networks & Curated Feeds
    lomadee_channel: str = ""
    awin_publisher_id: str = ""
    awin_merchant_map: dict[str, str] = field(default_factory=dict)
    curated_feeds: list[str] = field(default_factory=list)

    # Free AI Copywriters (optional)
    groq_api_key: str = ""
    groq_model: str = "llama-3.1-8b-instant"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # Pipeline & Scoring
    click_tracker_base_url: str = ""
    min_score_to_post: float = 65.0
    flash_deal_min_score: float = 85.0
    dedup_days: int = 7
    max_posts_per_run: int = 5
    expired_vote_threshold: int = 3
    bot_poll_interval_sec: int = 1800
    keywords: list[str] = field(default_factory=lambda: list(DEFAULT_KEYWORDS))

    @classmethod
    def from_env(cls, env_path: str | Path | None = ".env") -> "AppConfig":
        """Build configuration from .env file and process environment."""
        if env_path is not None:
            load_dotenv(env_path)

        sub_ids = _parse_csv_list(os.getenv("SHOPEE_SUB_IDS")) or ["telegram", "promoradar"]
        keywords = _parse_csv_list(os.getenv("PROMORADAR_KEYWORDS")) or list(DEFAULT_KEYWORDS)

        return cls(
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_group_chat_id=os.getenv("TELEGRAM_GROUP_CHAT_ID", "").strip(),
            telegram_channel_chat_id=os.getenv("TELEGRAM_CHANNEL_CHAT_ID", "").strip(),
            telegram_admin_ids=_parse_int_list(os.getenv("TELEGRAM_ADMIN_IDS")),
            dry_run=_parse_bool(os.getenv("PROMORADAR_DRY_RUN"), default=False),
            database_url=(os.getenv("DATABASE_URL") or os.getenv("NEON_DATABASE_URL") or "").strip(),
            db_path=os.getenv("PROMORADAR_DB_PATH", "data/promoradar.db").strip(),
            turso_url=os.getenv("TURSO_DATABASE_URL", "").strip(),
            turso_auth_token=os.getenv("TURSO_AUTH_TOKEN", "").strip(),
            shopee_app_id=os.getenv("SHOPEE_APP_ID", "").strip(),
            shopee_app_secret=os.getenv("SHOPEE_APP_SECRET", "").strip(),
            shopee_sub_ids=sub_ids[:5],
            aliexpress_app_key=os.getenv("ALIEXPRESS_APP_KEY", "").strip(),
            aliexpress_app_secret=os.getenv("ALIEXPRESS_APP_SECRET", "").strip(),
            aliexpress_tracking_id=os.getenv("ALIEXPRESS_TRACKING_ID", "").strip(),
            usd_brl_rate=_parse_float(os.getenv("USD_BRL_RATE"), 5.80),
            br_icms_rate=_parse_float(os.getenv("BR_ICMS_RATE"), 0.17),
            amazon_client_id=os.getenv("AMAZON_CLIENT_ID", "").strip(),
            amazon_client_secret=os.getenv("AMAZON_CLIENT_SECRET", "").strip(),
            amazon_partner_tag=os.getenv("AMAZON_PARTNER_TAG", "").strip(),
            amazon_marketplace=os.getenv("AMAZON_MARKETPLACE", "www.amazon.com.br").strip(),
            lomadee_channel=os.getenv("LOMADEE_CHANNEL", "").strip(),
            awin_publisher_id=os.getenv("AWIN_PUBLISHER_ID", "").strip(),
            awin_merchant_map=_parse_kv_map(os.getenv("AWIN_MERCHANT_MAP")),
            curated_feeds=_parse_csv_list(os.getenv("CURATED_FEEDS")),
            groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
            groq_model=os.getenv("GROQ_MODEL", "llama-3.1-8b-instant").strip(),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(),
            click_tracker_base_url=os.getenv("CLICK_TRACKER_BASE_URL", "").strip().rstrip("/"),
            min_score_to_post=_parse_float(os.getenv("MIN_SCORE_TO_POST"), 65.0),
            flash_deal_min_score=_parse_float(os.getenv("FLASH_DEAL_MIN_SCORE"), 85.0),
            dedup_days=_parse_int(os.getenv("DEDUP_DAYS"), 7),
            max_posts_per_run=_parse_int(os.getenv("MAX_POSTS_PER_RUN"), 5),
            expired_vote_threshold=_parse_int(os.getenv("EXPIRED_VOTE_THRESHOLD"), 3),
            bot_poll_interval_sec=_parse_int(os.getenv("BOT_POLL_INTERVAL_SEC"), 1800),
            keywords=keywords,
        )
