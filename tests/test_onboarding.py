"""Tests for onboarding, env updater, Telegram discovery, doctor, GitHub secrets sync, and go-live."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from promoradar.config import AppConfig
from promoradar.models import DEFAULT_TOPICS
from promoradar.onboarding import (
    discover_telegram_ids,
    parse_env_file,
    run_doctor,
    run_go_live,
    sync_env_to_github_secrets,
    update_env_file,
)
from promoradar.telegram.client import TelegramClient


class _FakeDiscoveryTelegram(TelegramClient):
    def __init__(self) -> None:
        super().__init__("fake-token", dry_run=True)

    def get_me(self):
        return {"id": 88888, "is_bot": True, "username": "PromoRadarTestBot"}

    def get_updates(self, *, offset=None, timeout=25, allowed_updates=None):
        return [
            {
                "update_id": 1,
                "message": {
                    "chat": {"id": -100555666777, "type": "supergroup", "title": "PromoRadar VIP"},
                    "from": {"id": 424242, "is_bot": False, "first_name": "Anthoni"},
                    "text": "oi",
                },
            },
            {
                "update_id": 2,
                "channel_post": {
                    "chat": {"id": -100999888777, "type": "channel", "title": "PromoRadar Canal"},
                    "text": "teste",
                },
            },
        ]

    def get_chat(self, chat_id):
        return {
            "id": chat_id,
            "type": "supergroup",
            "title": "PromoRadar VIP",
            "is_forum": True,
        }


class OnboardingTests(unittest.TestCase):
    def test_update_env_file_preserves_comments_and_adds_missing_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "# Comentario importante\nTELEGRAM_BOT_TOKEN=\nSHOPEE_APP_ID=old_id\n",
                encoding="utf-8",
            )
            update_env_file(
                {
                    "TELEGRAM_BOT_TOKEN": "123:abc",
                    "SHOPEE_APP_ID": "999",
                    "NEW_CUSTOM_KEY": "val_x",
                },
                env_path=env_path,
            )
            content = env_path.read_text(encoding="utf-8")
            self.assertIn("# Comentario importante", content)
            parsed = parse_env_file(env_path)
            self.assertEqual(parsed["TELEGRAM_BOT_TOKEN"], "123:abc")
            self.assertEqual(parsed["SHOPEE_APP_ID"], "999")
            self.assertEqual(parsed["NEW_CUSTOM_KEY"], "val_x")

    def test_discover_telegram_ids_extracts_forum_channel_and_admin(self) -> None:
        tg = _FakeDiscoveryTelegram()
        info = discover_telegram_ids(tg)
        self.assertEqual(info["bot_username"], "PromoRadarTestBot")
        self.assertEqual(info["group_chat_id"], "-100555666777")
        self.assertTrue(info["is_forum"])
        self.assertEqual(info["channel_chat_id"], "-100999888777")
        self.assertEqual(info["admin_user_ids"], [424242])

    def test_doctor_reports_missing_without_tokens_and_ok_with_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig(db_path=str(Path(tmp) / "test.db"))
            checks = run_doctor(cfg, check_github=False)
            by_name = {c["component"]: c for c in checks}
            self.assertEqual(by_name["Telegram Bot Token"]["status"], "MISSING")
            self.assertEqual(by_name["Shopee Affiliate GraphQL"]["status"], "MISSING")
            db_checks = [c for c in checks if c["component"].startswith("Banco de Dados")]
            self.assertEqual(len(db_checks), 1)
            self.assertEqual(db_checks[0]["status"], "OK")

    def test_sync_env_to_github_secrets_uses_stdin_and_skips_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "TELEGRAM_BOT_TOKEN=secret_tok_99\nSHOPEE_APP_ID=\nDATABASE_URL=postgresql://u:p@ep.neon.tech/db\n",
                encoding="utf-8",
            )
            invocations: list[tuple[list[str], str]] = []

            def fake_runner(cmd, *, input=None, text=None, capture_output=None, check=None):
                invocations.append((cmd, input or ""))
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            res = sync_env_to_github_secrets(
                env_path=env_path,
                repo="Anthorinco/promoradar-100x",
                runner=fake_runner,
            )
            self.assertEqual(res["synced"], ["TELEGRAM_BOT_TOKEN", "DATABASE_URL"])
            self.assertIn("SHOPEE_APP_ID", res["skipped_empty"])
            self.assertEqual(res["failed"], [])

            # Secret values must never appear in CLI args, only in stdin input
            for cmd, stdin_val in invocations:
                joined = " ".join(cmd)
                self.assertNotIn("secret_tok_99", joined)
                self.assertNotIn("postgresql://u:p@ep.neon.tech/db", joined)
                self.assertIn("--repo Anthorinco/promoradar-100x", joined)
                self.assertIn(stdin_val, {"secret_tok_99", "postgresql://u:p@ep.neon.tech/db"})

    def test_go_live_dry_run_auto_discovers_saves_env_and_creates_7_topics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text("TELEGRAM_BOT_TOKEN=dry-tok\n", encoding="utf-8")
            cfg = AppConfig(
                telegram_bot_token="dry-tok",
                db_path=str(Path(tmp) / "live.db"),
                dry_run=True,
            )
            tg = _FakeDiscoveryTelegram()
            res = run_go_live(cfg, env_path=env_path, sync_github=False, tg=tg)
            self.assertEqual(res["topics_count"], len(DEFAULT_TOPICS))
            self.assertIn("TELEGRAM_GROUP_CHAT_ID", res["env_updated_keys"])
            self.assertIn("TELEGRAM_ADMIN_IDS", res["env_updated_keys"])
            parsed = parse_env_file(env_path)
            self.assertEqual(parsed["TELEGRAM_GROUP_CHAT_ID"], "-100555666777")
            self.assertEqual(parsed["TELEGRAM_ADMIN_IDS"], "424242")


if __name__ == "__main__":
    unittest.main()
