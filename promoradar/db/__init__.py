"""Database layer supporting Neon PostgreSQL HTTP, Turso HTTP v2, and local SQLite."""

from promoradar.db.backend import (
    DatabaseBackend,
    NeonHTTPBackend,
    SQLiteBackend,
    TursoHTTPBackend,
    create_backend,
)
from promoradar.db.repository import PromoRepository

__all__ = [
    "DatabaseBackend",
    "NeonHTTPBackend",
    "PromoRepository",
    "SQLiteBackend",
    "TursoHTTPBackend",
    "create_backend",
]
