"""Database layer supporting local SQLite and Turso HTTP v2."""

from promoradar.db.backend import DatabaseBackend, SQLiteBackend, TursoHTTPBackend, create_backend
from promoradar.db.repository import PromoRepository

__all__ = [
    "DatabaseBackend",
    "PromoRepository",
    "SQLiteBackend",
    "TursoHTTPBackend",
    "create_backend",
]
