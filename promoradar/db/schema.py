"""Database schema statements compatible with SQLite, Turso (libSQL), and PostgreSQL (Neon)."""

SCHEMA_STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS products (
        marketplace TEXT NOT NULL,
        external_id TEXT NOT NULL,
        title TEXT NOT NULL,
        url TEXT NOT NULL,
        affiliate_url TEXT,
        image_url TEXT,
        category TEXT DEFAULT '',
        topic_key TEXT DEFAULT 'cupons',
        seller_name TEXT DEFAULT '',
        seller_rating REAL,
        sales_count INTEGER DEFAULT 0,
        commission_rate REAL DEFAULT 0.0,
        last_price REAL NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (marketplace, external_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS price_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        marketplace TEXT NOT NULL,
        external_id TEXT NOT NULL,
        price_brl REAL NOT NULL,
        original_price_brl REAL,
        recorded_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_price_history_lookup
    ON price_history (marketplace, external_id, recorded_at)
    """,
    """
    CREATE TABLE IF NOT EXISTS posted_deals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        marketplace TEXT NOT NULL,
        external_id TEXT NOT NULL,
        title TEXT NOT NULL,
        topic_key TEXT NOT NULL,
        chat_id TEXT NOT NULL,
        message_id INTEGER NOT NULL,
        thread_id INTEGER,
        price_brl REAL NOT NULL,
        score REAL NOT NULL,
        estimated_commission_brl REAL DEFAULT 0.0,
        affiliate_url TEXT NOT NULL,
        caption_html TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active',
        votes_hot INTEGER NOT NULL DEFAULT 0,
        votes_cold INTEGER NOT NULL DEFAULT 0,
        votes_expired INTEGER NOT NULL DEFAULT 0,
        posted_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_posted_deals_dedup
    ON posted_deals (marketplace, external_id, posted_at)
    """,
    """
    CREATE TABLE IF NOT EXISTS post_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        marketplace TEXT NOT NULL,
        external_id TEXT NOT NULL,
        topic_key TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        score REAL NOT NULL,
        scheduled_for TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS user_alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        username TEXT DEFAULT '',
        keyword TEXT NOT NULL,
        max_price_brl REAL,
        marketplace_filter TEXT,
        active INTEGER NOT NULL DEFAULT 1,
        last_triggered_at TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS alert_deliveries (
        alert_id INTEGER NOT NULL,
        marketplace TEXT NOT NULL,
        external_id TEXT NOT NULL,
        sent_at TEXT NOT NULL,
        PRIMARY KEY (alert_id, marketplace, external_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS deal_votes (
        post_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        vote_type TEXT NOT NULL,
        voted_at TEXT NOT NULL,
        PRIMARY KEY (post_id, user_id, vote_type)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS forum_topics (
        chat_id TEXT NOT NULL,
        topic_key TEXT NOT NULL,
        thread_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        PRIMARY KEY (chat_id, topic_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS kv_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
]

POSTGRES_SCHEMA_STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS products (
        marketplace TEXT NOT NULL,
        external_id TEXT NOT NULL,
        title TEXT NOT NULL,
        url TEXT NOT NULL,
        affiliate_url TEXT,
        image_url TEXT,
        category TEXT DEFAULT '',
        topic_key TEXT DEFAULT 'cupons',
        seller_name TEXT DEFAULT '',
        seller_rating DOUBLE PRECISION,
        sales_count INTEGER DEFAULT 0,
        commission_rate DOUBLE PRECISION DEFAULT 0.0,
        last_price DOUBLE PRECISION NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (marketplace, external_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS price_history (
        id BIGSERIAL PRIMARY KEY,
        marketplace TEXT NOT NULL,
        external_id TEXT NOT NULL,
        price_brl DOUBLE PRECISION NOT NULL,
        original_price_brl DOUBLE PRECISION,
        recorded_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_price_history_lookup
    ON price_history (marketplace, external_id, recorded_at)
    """,
    """
    CREATE TABLE IF NOT EXISTS posted_deals (
        id BIGSERIAL PRIMARY KEY,
        marketplace TEXT NOT NULL,
        external_id TEXT NOT NULL,
        title TEXT NOT NULL,
        topic_key TEXT NOT NULL,
        chat_id TEXT NOT NULL,
        message_id BIGINT NOT NULL,
        thread_id BIGINT,
        price_brl DOUBLE PRECISION NOT NULL,
        score DOUBLE PRECISION NOT NULL,
        estimated_commission_brl DOUBLE PRECISION DEFAULT 0.0,
        affiliate_url TEXT NOT NULL,
        caption_html TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active',
        votes_hot INTEGER NOT NULL DEFAULT 0,
        votes_cold INTEGER NOT NULL DEFAULT 0,
        votes_expired INTEGER NOT NULL DEFAULT 0,
        posted_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_posted_deals_dedup
    ON posted_deals (marketplace, external_id, posted_at)
    """,
    """
    CREATE TABLE IF NOT EXISTS post_queue (
        id BIGSERIAL PRIMARY KEY,
        marketplace TEXT NOT NULL,
        external_id TEXT NOT NULL,
        topic_key TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        score DOUBLE PRECISION NOT NULL,
        scheduled_for TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS user_alerts (
        id BIGSERIAL PRIMARY KEY,
        user_id BIGINT NOT NULL,
        username TEXT DEFAULT '',
        keyword TEXT NOT NULL,
        max_price_brl DOUBLE PRECISION,
        marketplace_filter TEXT,
        active INTEGER NOT NULL DEFAULT 1,
        last_triggered_at TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS alert_deliveries (
        alert_id BIGINT NOT NULL,
        marketplace TEXT NOT NULL,
        external_id TEXT NOT NULL,
        sent_at TEXT NOT NULL,
        PRIMARY KEY (alert_id, marketplace, external_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS deal_votes (
        post_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        vote_type TEXT NOT NULL,
        voted_at TEXT NOT NULL,
        PRIMARY KEY (post_id, user_id, vote_type)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS forum_topics (
        chat_id TEXT NOT NULL,
        topic_key TEXT NOT NULL,
        thread_id BIGINT NOT NULL,
        title TEXT NOT NULL,
        PRIMARY KEY (chat_id, topic_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS kv_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
]


def get_schema_statements(dialect: str = "sqlite") -> list[str]:
    """Return DDL statements matching the target database dialect."""
    if dialect == "postgres":
        return POSTGRES_SCHEMA_STATEMENTS
    return SCHEMA_STATEMENTS

