"""Zero-dependency HTTP client with timeout, retry, and Retry-After handling."""

from __future__ import annotations

import json
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class HttpStatusError(RuntimeError):
    """Raised when an HTTP endpoint returns a non-retryable error status."""

    def __init__(self, status_code: int, body: str, url: str = "") -> None:
        self.status_code = status_code
        self.body = body
        self.url = url
        super().__init__(f"HTTP {status_code} for {url}: {body[:240]}")


class HttpClient:
    """Thin stdlib HTTP wrapper with exponential backoff on 429/5xx."""

    def __init__(
        self,
        timeout: float = 15.0,
        max_retries: int = 2,
        sleep_fn: Callable[[float], None] = time.sleep,
        user_agent: str = "PromoRadarBot/1.0 (+https://github.com/promoradar)",
    ) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self.sleep_fn = sleep_fn
        self.user_agent = user_agent

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        """Execute HTTP request with controlled retries for 429 and 5xx responses."""
        req_headers = {"User-Agent": self.user_agent}
        if headers:
            req_headers.update(headers)

        attempt = 0
        while True:
            req = Request(url, data=data, headers=req_headers, method=method.upper())
            try:
                with urlopen(req, timeout=self.timeout) as resp:
                    status = int(resp.getcode() or 200)
                    resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                    return status, resp_headers, resp.read()
            except HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                err_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
                retryable = exc.code == 429 or 500 <= exc.code < 600
                if retryable and attempt < self.max_retries:
                    retry_after = err_headers.get("retry-after")
                    wait_sec = min(10.0, float(retry_after)) if retry_after and retry_after.isdigit() else (1.5 ** attempt)
                    self.sleep_fn(wait_sec)
                    attempt += 1
                    continue
                raise HttpStatusError(exc.code, err_body, url=url) from exc
            except URLError as exc:
                if attempt < self.max_retries:
                    self.sleep_fn(1.5 ** attempt)
                    attempt += 1
                    continue
                raise RuntimeError(f"Network error for {url}: {exc.reason}") from exc

    def get_json(self, url: str, *, headers: dict[str, str] | None = None) -> dict[str, Any]:
        """Send GET request and decode JSON response."""
        _, _, raw = self.request("GET", url, headers=headers)
        return json.loads(raw.decode("utf-8"))

    def get_text(self, url: str, *, headers: dict[str, str] | None = None) -> tuple[int, str]:
        """Send GET request and return status + UTF-8 text."""
        status, _, raw = self.request("GET", url, headers=headers)
        return status, raw.decode("utf-8", errors="replace")

    def post_raw(
        self,
        url: str,
        raw_body: str,
        *,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Send POST with exact raw UTF-8 body string (essential for HMAC/SHA256 payload signing)."""
        merged_headers = {"Content-Type": "application/json"}
        if headers:
            merged_headers.update(headers)
        _, _, raw = self.request("POST", url, headers=merged_headers, data=raw_body.encode("utf-8"))
        return json.loads(raw.decode("utf-8"))

    def post_json(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Serialize JSON payload and POST it."""
        return self.post_raw(url, json.dumps(payload, ensure_ascii=False), headers=headers)

    def post_form(
        self,
        url: str,
        form_data: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Send application/x-www-form-urlencoded POST and decode JSON response."""
        merged_headers = {"Content-Type": "application/x-www-form-urlencoded;charset=utf-8"}
        if headers:
            merged_headers.update(headers)
        encoded = urlencode({k: str(v) for k, v in form_data.items()}).encode("utf-8")
        _, _, raw = self.request("POST", url, headers=merged_headers, data=encoded)
        return json.loads(raw.decode("utf-8"))
