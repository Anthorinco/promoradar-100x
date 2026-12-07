"""Zero-dependency Telegram Bot API client with per-chat throttling and 429 retry."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)


class TelegramAPIError(RuntimeError):
    """Raised when Telegram Bot API returns ok=false."""

    def __init__(self, method: str, error_code: int, description: str) -> None:
        self.method = method
        self.error_code = error_code
        self.description = description
        super().__init__(f"Telegram {method} failed ({error_code}): {description}")


class TelegramClient:
    """HTTP client for Telegram Bot API supporting dry-run simulation."""

    def __init__(
        self,
        bot_token: str,
        *,
        dry_run: bool = False,
        timeout: float = 20.0,
        min_chat_interval_sec: float = 1.05,
        sleep_fn: Callable[[float], None] = time.sleep,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.bot_token = bot_token.strip()
        self.dry_run = dry_run
        self.timeout = timeout
        self.min_chat_interval_sec = min_chat_interval_sec
        self.sleep_fn = sleep_fn
        self.time_fn = time_fn
        self._last_chat_send: dict[str, float] = {}
        self._fake_message_seq = 1000
        self.sent_log: list[dict[str, Any]] = []

    def _throttle_chat(self, chat_id: str | int | None) -> None:
        if self.dry_run or chat_id is None:
            return
        key = str(chat_id)
        now = self.time_fn()
        last = self._last_chat_send.get(key)
        if last is not None:
            elapsed = now - last
            if elapsed < self.min_chat_interval_sec:
                self.sleep_fn(self.min_chat_interval_sec - elapsed)
        self._last_chat_send[key] = self.time_fn()

    def call(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        """Invoke any Telegram Bot API JSON method with automatic 429 retry."""
        clean_payload = {k: v for k, v in (payload or {}).items() if v is not None}

        if self.dry_run:
            return self._simulate_call(method, clean_payload)

        if not self.bot_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")

        if method in {"sendMessage", "sendPhoto", "editMessageCaption", "editMessageReplyMarkup", "editMessageText"}:
            self._throttle_chat(clean_payload.get("chat_id"))

        url = f"https://api.telegram.org/bot{self.bot_token}/{method}"
        body_bytes = json.dumps(clean_payload, ensure_ascii=False).encode("utf-8")
        req_timeout = self.timeout
        if method == "getUpdates" and "timeout" in clean_payload:
            req_timeout = max(self.timeout, float(clean_payload["timeout"]) + 10.0)

        attempts = 0
        while True:
            req = Request(
                url,
                data=body_bytes,
                method="POST",
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            try:
                with urlopen(req, timeout=req_timeout) as resp:
                    parsed = json.loads(resp.read().decode("utf-8"))
                if not parsed.get("ok"):
                    raise TelegramAPIError(
                        method,
                        int(parsed.get("error_code", 400)),
                        str(parsed.get("description", "Unknown Telegram error")),
                    )
                return parsed.get("result")
            except HTTPError as exc:
                raw = exc.read().decode("utf-8", errors="replace")
                try:
                    err_json = json.loads(raw)
                except ValueError:
                    err_json = {}
                if exc.code == 429 and attempts < 2:
                    retry_after = int((err_json.get("parameters") or {}).get("retry_after", 3))
                    self.sleep_fn(min(30, retry_after + 1))
                    attempts += 1
                    continue
                raise TelegramAPIError(
                    method,
                    int(err_json.get("error_code", exc.code)),
                    str(err_json.get("description", raw[:240])),
                ) from exc
            except URLError as exc:
                if attempts < 2:
                    self.sleep_fn(1.5 ** attempts)
                    attempts += 1
                    continue
                raise RuntimeError(f"Telegram network error on {method}: {exc.reason}") from exc
            except ValueError as exc:
                raise TelegramAPIError(method, 400, f"Malformed Telegram token or request URL: {exc}") from exc

    def _simulate_call(self, method: str, payload: dict[str, Any]) -> Any:
        self.sent_log.append({"method": method, "payload": payload})
        if method in {"sendMessage", "sendPhoto"}:
            self._fake_message_seq += 1
            return {
                "message_id": self._fake_message_seq,
                "chat": {"id": payload.get("chat_id")},
                "message_thread_id": payload.get("message_thread_id"),
            }
        if method == "createForumTopic":
            self._fake_message_seq += 1
            return {
                "message_thread_id": self._fake_message_seq,
                "name": payload.get("name"),
                "icon_color": payload.get("icon_color"),
            }
        if method == "getUpdates":
            return []
        if method == "getMe":
            return {"id": 999999, "is_bot": True, "username": "PromoRadarDryRunBot"}
        if method == "getChat":
            return {
                "id": payload.get("chat_id"),
                "type": "supergroup",
                "is_forum": True,
                "title": "PromoRadar DryRun",
            }
        if method == "getChatMember":
            return {
                "status": "administrator",
                "can_manage_topics": True,
                "can_pin_messages": True,
            }
        return True

    def get_me(self) -> dict[str, Any]:
        return self.call("getMe")

    def get_chat(self, chat_id: str | int) -> dict[str, Any]:
        """Fetch chat metadata (type, title, is_forum)."""
        return self.call("getChat", {"chat_id": chat_id})

    def get_chat_member(self, chat_id: str | int, user_id: int) -> dict[str, Any]:
        """Fetch bot or member permissions in a chat."""
        return self.call("getChatMember", {"chat_id": chat_id, "user_id": user_id})

    def get_updates(
        self,
        *,
        offset: int | None = None,
        timeout: int = 25,
        allowed_updates: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        return self.call(
            "getUpdates",
            {
                "offset": offset,
                "timeout": timeout,
                "allowed_updates": allowed_updates or ["message", "callback_query", "my_chat_member", "channel_post"],
            },
        )

    def send_message(
        self,
        *,
        chat_id: str | int,
        text: str,
        parse_mode: str = "HTML",
        message_thread_id: int | None = None,
        reply_markup: dict[str, Any] | None = None,
        disable_web_page_preview: bool = True,
    ) -> dict[str, Any]:
        return self.call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": parse_mode,
                "message_thread_id": message_thread_id,
                "reply_markup": reply_markup,
                "disable_web_page_preview": disable_web_page_preview,
            },
        )

    def send_photo(
        self,
        *,
        chat_id: str | int,
        photo: str,
        caption: str,
        parse_mode: str = "HTML",
        message_thread_id: int | None = None,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.call(
            "sendPhoto",
            {
                "chat_id": chat_id,
                "photo": photo,
                "caption": caption,
                "parse_mode": parse_mode,
                "message_thread_id": message_thread_id,
                "reply_markup": reply_markup,
            },
        )

    def edit_message_caption(
        self,
        *,
        chat_id: str | int,
        message_id: int,
        caption: str,
        parse_mode: str = "HTML",
        reply_markup: dict[str, Any] | None = None,
    ) -> Any:
        return self.call(
            "editMessageCaption",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "caption": caption,
                "parse_mode": parse_mode,
                "reply_markup": reply_markup,
            },
        )

    def edit_message_text(
        self,
        *,
        chat_id: str | int,
        message_id: int,
        text: str,
        parse_mode: str = "HTML",
        reply_markup: dict[str, Any] | None = None,
        disable_web_page_preview: bool = True,
    ) -> Any:
        return self.call(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "parse_mode": parse_mode,
                "reply_markup": reply_markup,
                "disable_web_page_preview": disable_web_page_preview,
            },
        )

    def edit_message_reply_markup(
        self,
        *,
        chat_id: str | int,
        message_id: int,
        reply_markup: dict[str, Any],
    ) -> Any:
        return self.call(
            "editMessageReplyMarkup",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "reply_markup": reply_markup,
            },
        )

    def answer_callback_query(
        self,
        callback_query_id: str,
        text: str = "",
        show_alert: bool = False,
    ) -> Any:
        return self.call(
            "answerCallbackQuery",
            {
                "callback_query_id": callback_query_id,
                "text": text,
                "show_alert": show_alert,
            },
        )

    def create_forum_topic(
        self,
        *,
        chat_id: str | int,
        name: str,
        icon_color: int | None = None,
    ) -> dict[str, Any]:
        return self.call(
            "createForumTopic",
            {
                "chat_id": chat_id,
                "name": name[:128],
                "icon_color": icon_color,
            },
        )

    def pin_chat_message(self, *, chat_id: str | int, message_id: int) -> Any:
        return self.call(
            "pinChatMessage",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "disable_notification": True,
            },
        )

    def delete_message(self, *, chat_id: str | int, message_id: int) -> Any:
        return self.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    def send_deal_post(
        self,
        *,
        chat_id: str | int,
        caption_html: str,
        image_url: str | None = None,
        message_thread_id: int | None = None,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Send a photo post with automatic fallback to text message if image fetch fails."""
        if image_url:
            try:
                return self.send_photo(
                    chat_id=chat_id,
                    photo=str(image_url),
                    caption=caption_html,
                    message_thread_id=message_thread_id,
                    reply_markup=reply_markup,
                )
            except TelegramAPIError as exc:
                logger.warning("sendPhoto failed (%s); falling back to sendMessage", exc)
        return self.send_message(
            chat_id=chat_id,
            text=caption_html,
            message_thread_id=message_thread_id,
            reply_markup=reply_markup,
            disable_web_page_preview=False,
        )

    def set_my_commands(self, commands: list[dict[str, str]]) -> Any:
        return self.call("setMyCommands", {"commands": commands})
