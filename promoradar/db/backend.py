"""Database backends: Neon PostgreSQL HTTP, Turso HTTP v2, and local SQLite."""

from __future__ import annotations

import json
import re
import sqlite3
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from promoradar.config import AppConfig

_AUTO_ID_TABLES = ("price_history", "posted_deals", "post_queue", "user_alerts")


class DatabaseBackend(ABC):
    """Abstract database backend for PromoRadar."""

    dialect: str = "sqlite"

    @abstractmethod
    def execute(self, sql: str, params: Sequence[Any] = ()) -> int | None:
        """Execute a statement and return lastrowid when applicable."""

    @abstractmethod
    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        """Execute a query and return the first row as a dictionary."""

    @abstractmethod
    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        """Execute a query and return all rows as dictionaries."""

    @abstractmethod
    def executescript(self, statements: Sequence[str]) -> None:
        """Execute multiple DDL/DML statements in order."""

    def close(self) -> None:
        """Close any underlying connections."""


class SQLiteBackend(DatabaseBackend):
    """SQLite database backend using Python stdlib sqlite3."""

    dialect = "sqlite"

    def __init__(self, db_path: str | Path = "data/promoradar.db") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if self.db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int | None:
        cur = self._conn.execute(sql, tuple(params))
        self._conn.commit()
        return cur.lastrowid

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        cur = self._conn.execute(sql, tuple(params))
        row = cur.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        cur = self._conn.execute(sql, tuple(params))
        return [dict(row) for row in cur.fetchall()]

    def executescript(self, statements: Sequence[str]) -> None:
        with self._conn:
            for stmt in statements:
                cleaned = stmt.strip()
                if cleaned:
                    self._conn.execute(cleaned)

    def close(self) -> None:
        self._conn.close()


def translate_qmarks_to_dollar(sql: str) -> str:
    """Convert SQLite '?' placeholders into PostgreSQL '$1, $2, ...' ignoring quoted strings."""
    out: list[str] = []
    idx = 0
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == "?" and not in_single:
            idx += 1
            out.append(f"${idx}")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class NeonHTTPBackend(DatabaseBackend):
    """Zero-dependency Neon Serverless PostgreSQL backend via HTTPS /sql endpoint."""

    dialect = "postgres"

    def __init__(self, database_url: str, timeout: float = 15.0) -> None:
        self.database_url = database_url.strip()
        parsed = urlparse(self.database_url)
        if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
            raise ValueError(
                "DATABASE_URL inválida para Neon. Esperado postgresql://usuario:senha@host.neon.tech/db"
            )
        self.endpoint_url = f"https://{parsed.hostname}/sql"
        self.timeout = timeout

    def _query(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        pg_sql = translate_qmarks_to_dollar(sql.strip())
        payload = json.dumps({"query": pg_sql, "params": list(params)}, ensure_ascii=False).encode("utf-8")
        req = Request(
            self.endpoint_url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Neon-Connection-String": self.database_url,
                "Neon-Array-Mode": "false",
                "Neon-Raw-Text-Output": "false",
            },
        )
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            err_text = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Neon HTTP {exc.code}: {err_text}") from exc
        except URLError as exc:
            raise RuntimeError(f"Neon connection error: {exc.reason}") from exc

        if isinstance(body, dict) and body.get("message") and "rows" not in body:
            raise RuntimeError(f"Neon SQL error: {body.get('message')}")
        rows = body.get("rows", []) if isinstance(body, dict) else []
        return [dict(r) for r in rows]

    @staticmethod
    def _maybe_append_returning_id(sql: str) -> str:
        stripped = sql.strip().rstrip(";")
        upper = stripped.upper()
        if "RETURNING" in upper or "ON CONFLICT" in upper:
            return stripped
        match = re.match(r"^\s*INSERT\s+INTO\s+([a-zA-Z_][a-zA-Z0-9_]*)\b", stripped, flags=re.IGNORECASE)
        if match and match.group(1).lower() in _AUTO_ID_TABLES:
            return f"{stripped} RETURNING id"
        return stripped

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int | None:
        stmt = self._maybe_append_returning_id(sql)
        rows = self._query(stmt, params)
        if rows and "id" in rows[0] and rows[0]["id"] is not None:
            return int(rows[0]["id"])
        return None

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        rows = self.fetchall(sql, params)
        return rows[0] if rows else None

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        return self._query(sql, params)

    def executescript(self, statements: Sequence[str]) -> None:
        for stmt in statements:
            cleaned = stmt.strip()
            if cleaned:
                self._query(cleaned)


def normalize_turso_url(raw_url: str) -> str:
    """Convert libsql:// URLs to https:// and strip trailing slashes."""
    url = raw_url.strip().rstrip("/")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    return url


def encode_hrana_arg(value: Any) -> dict[str, Any]:
    """Encode a Python scalar into Turso Hrana HTTP v2 typed arg format."""
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": "1" if value else "0"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": float(value)}
    return {"type": "text", "value": str(value)}


def decode_hrana_cell(cell: dict[str, Any]) -> Any:
    """Decode a Turso Hrana cell back to a native Python scalar."""
    ctype = cell.get("type")
    if ctype == "null":
        return None
    if ctype == "integer":
        return int(cell["value"])
    if ctype == "float":
        return float(cell["value"])
    if ctype == "blob":
        return cell.get("base64")
    return cell.get("value")


class TursoHTTPBackend(DatabaseBackend):
    """Turso / libSQL backend using the Hrana over HTTP v2 pipeline endpoint."""

    dialect = "sqlite"

    def __init__(self, url: str, auth_token: str, timeout: float = 15.0) -> None:
        self.base_url = normalize_turso_url(url)
        self.pipeline_url = f"{self.base_url}/v2/pipeline"
        self.auth_token = auth_token.strip()
        self.timeout = timeout

    def _send_pipeline(self, statements: list[tuple[str, Sequence[Any]]]) -> list[dict[str, Any]]:
        requests_body: list[dict[str, Any]] = []
        for sql, params in statements:
            stmt: dict[str, Any] = {"sql": sql.strip()}
            if params:
                stmt["args"] = [encode_hrana_arg(p) for p in params]
            requests_body.append({"type": "execute", "stmt": stmt})
        requests_body.append({"type": "close"})

        payload = json.dumps({"requests": requests_body}).encode("utf-8")
        req = Request(
            self.pipeline_url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.auth_token}",
            },
        )
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            err_text = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Turso HTTP {exc.code}: {err_text}") from exc
        except URLError as exc:
            raise RuntimeError(f"Turso connection error: {exc.reason}") from exc

        results = body.get("results", [])
        parsed_results: list[dict[str, Any]] = []
        for entry in results:
            if entry.get("type") == "error":
                err = entry.get("error", {})
                raise RuntimeError(f"Turso SQL error: {err.get('message', err)}")
            resp_obj = entry.get("response", {})
            if resp_obj.get("type") == "execute":
                parsed_results.append(resp_obj.get("result", {}))
        return parsed_results

    @staticmethod
    def _rows_to_dicts(result: dict[str, Any]) -> list[dict[str, Any]]:
        cols = [col["name"] for col in result.get("cols", [])]
        rows: list[dict[str, Any]] = []
        for raw_row in result.get("rows", []):
            row_dict = {
                col_name: decode_hrana_cell(cell)
                for col_name, cell in zip(cols, raw_row)
            }
            rows.append(row_dict)
        return rows

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int | None:
        results = self._send_pipeline([(sql, params)])
        if not results:
            return None
        last_id = results[0].get("last_insert_rowid")
        return int(last_id) if last_id is not None else None

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        rows = self.fetchall(sql, params)
        return rows[0] if rows else None

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        results = self._send_pipeline([(sql, params)])
        if not results:
            return []
        return self._rows_to_dicts(results[0])

    def executescript(self, statements: Sequence[str]) -> None:
        batch = [(stmt, ()) for stmt in statements if stmt.strip()]
        if batch:
            self._send_pipeline(batch)


def create_backend(config: AppConfig) -> DatabaseBackend:
    """Select Neon PostgreSQL first, then Turso HTTP v2, else local SQLite."""
    if config.database_url:
        return NeonHTTPBackend(config.database_url)
    if config.turso_url and config.turso_auth_token:
        return TursoHTTPBackend(config.turso_url, config.turso_auth_token)
    return SQLiteBackend(config.db_path)
