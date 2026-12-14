"""Zero-friction onboarding, diagnostics, Telegram auto-discovery, and GitHub Secrets sync."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Callable

from promoradar.adapters.affiliate_networks import CuratedFeedAdapter
from promoradar.adapters.aliexpress import AliExpressAdapter
from promoradar.adapters.amazon import AmazonCreatorsAdapter
from promoradar.adapters.public_deals import PublicDealsAdapter
from promoradar.adapters.shopee import ShopeeAdapter
from promoradar.config import AppConfig
from promoradar.db.backend import create_backend
from promoradar.db.repository import PromoRepository
from promoradar.telegram.bot_runner import PromoBotRunner
from promoradar.telegram.client import TelegramAPIError, TelegramClient

SECRET_KEYS: tuple[str, ...] = (
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_GROUP_CHAT_ID",
    "TELEGRAM_CHANNEL_CHAT_ID",
    "TELEGRAM_ADMIN_IDS",
    "DATABASE_URL",
    "TURSO_DATABASE_URL",
    "TURSO_AUTH_TOKEN",
    "SHOPEE_APP_ID",
    "SHOPEE_APP_SECRET",
    "SHOPEE_SUB_IDS",
    "ALIEXPRESS_APP_KEY",
    "ALIEXPRESS_APP_SECRET",
    "ALIEXPRESS_TRACKING_ID",
    "AMAZON_CLIENT_ID",
    "AMAZON_CLIENT_SECRET",
    "AMAZON_PARTNER_TAG",
    "LOMADEE_CHANNEL",
    "AWIN_PUBLISHER_ID",
    "AWIN_MERCHANT_MAP",
    "CLICK_TRACKER_BASE_URL",
)


def parse_env_file(env_path: str | Path = ".env") -> dict[str, str]:
    """Read key=value entries from a .env file into a dictionary."""
    path = Path(env_path)
    result: dict[str, str] = {}
    if not path.is_file():
        return result
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        result[key] = value
    return result


def update_env_file(
    updates: dict[str, str],
    env_path: str | Path = ".env",
    example_path: str | Path = ".env.example",
) -> Path:
    """Update keys inside .env preserving existing comments and ordering."""
    target = Path(env_path)
    if not target.is_file():
        example = Path(example_path)
        if example.is_file():
            lines = example.read_text(encoding="utf-8").splitlines()
        else:
            lines = []
    else:
        lines = target.read_text(encoding="utf-8").splitlines()

    remaining = {str(k).strip(): str(v) for k, v in updates.items() if str(k).strip()}
    new_lines: list[str] = []

    for raw in lines:
        stripped = raw.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key_part = stripped.split("=", 1)[0].strip()
            if key_part.startswith("export "):
                key_part = key_part[len("export "):].strip()
            if key_part in remaining:
                new_lines.append(f"{key_part}={remaining.pop(key_part)}")
                continue
        new_lines.append(raw)

    if remaining:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        for key_part, val in remaining.items():
            new_lines.append(f"{key_part}={val}")

    target.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return target


def discover_telegram_ids(tg: TelegramClient) -> dict[str, Any]:
    """Inspect recent Telegram updates to auto-detect group_chat_id, channel_chat_id, and admin_user_ids."""
    me = tg.get_me()
    updates = tg.get_updates(timeout=1)

    group_chat_id: str | None = None
    group_title: str = ""
    is_forum: bool = False
    channel_chat_id: str | None = None
    admin_ids: list[int] = []

    def _add_human(user_obj: dict[str, Any] | None) -> None:
        if not user_obj or user_obj.get("is_bot"):
            return
        uid = user_obj.get("id")
        if uid is not None:
            uid_int = int(uid)
            if uid_int not in admin_ids:
                admin_ids.append(uid_int)

    for upd in updates:
        if "message" in upd:
            msg = upd["message"]
            _add_human(msg.get("from"))
            chat = msg.get("chat") or {}
            ctype = chat.get("type")
            if ctype in {"supergroup", "group"} and not group_chat_id:
                group_chat_id = str(chat["id"])
                group_title = str(chat.get("title") or "")
        if "my_chat_member" in upd:
            mcm = upd["my_chat_member"]
            _add_human(mcm.get("from"))
            chat = mcm.get("chat") or {}
            if chat.get("type") in {"supergroup", "group"} and not group_chat_id:
                group_chat_id = str(chat["id"])
                group_title = str(chat.get("title") or "")
        if "channel_post" in upd:
            cpost = upd["channel_post"]
            chat = cpost.get("chat") or {}
            if chat.get("type") == "channel" and not channel_chat_id:
                channel_chat_id = str(chat["id"])

    if group_chat_id:
        try:
            chat_info = tg.get_chat(group_chat_id)
            is_forum = bool(chat_info.get("is_forum"))
            group_title = str(chat_info.get("title") or group_title)
        except TelegramAPIError:
            pass

    return {
        "bot_id": me.get("id"),
        "bot_username": me.get("username"),
        "group_chat_id": group_chat_id,
        "group_title": group_title,
        "is_forum": is_forum,
        "channel_chat_id": channel_chat_id,
        "admin_user_ids": admin_ids,
        "updates_inspected": len(updates),
    }


def _check_github_cli(runner: Callable[..., Any] = subprocess.run) -> dict[str, str]:
    try:
        auth = runner(
            ["gh", "auth", "status"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return {
            "component": "GitHub CLI (gh)",
            "status": "OPTIONAL",
            "detail": "gh não instalado no PATH.",
            "action": "Instale gh CLI se quiser sincronizar Secrets via terminal.",
        }

    if auth.returncode != 0:
        return {
            "component": "GitHub CLI (gh)",
            "status": "MISSING",
            "detail": "gh CLI não está autenticado.",
            "action": "Rode `gh auth login` para habilitar sync-secrets.",
        }

    secrets_res = runner(
        ["gh", "secret", "list", "--json", "name"],
        capture_output=True,
        text=True,
        check=False,
    )
    if secrets_res.returncode == 0:
        try:
            names = [item["name"] for item in json.loads(secrets_res.stdout or "[]")]
            return {
                "component": "GitHub Actions Secrets",
                "status": "OK" if "TELEGRAM_BOT_TOKEN" in names else "MISSING",
                "detail": f"{len(names)} secret(s) configurados no repositório remoto.",
                "action": (
                    "Pronto para rodar na nuvem."
                    if "TELEGRAM_BOT_TOKEN" in names
                    else "Preencha .env e rode `python3 -m promoradar sync-secrets`."
                ),
            }
        except ValueError:
            pass

    return {
        "component": "GitHub CLI (gh)",
        "status": "OK",
        "detail": "Autenticado no GitHub (repositório remoto ainda sem secrets listáveis aqui).",
        "action": "Use `python3 -m promoradar sync-secrets --repo USUARIO/REPO` após configurar .env.",
    }


def run_doctor(
    config: AppConfig,
    *,
    tg: TelegramClient | None = None,
    check_github: bool = True,
    runner: Callable[..., Any] = subprocess.run,
) -> list[dict[str, str]]:
    """Diagnose readiness of Telegram, DB, marketplace APIs, optional AI, and GitHub."""
    checks: list[dict[str, str]] = []
    client = tg or TelegramClient(config.telegram_bot_token, dry_run=config.dry_run)

    # 1. Telegram Bot Token
    bot_id: int | None = None
    if not config.telegram_bot_token and not config.dry_run:
        checks.append(
            {
                "component": "Telegram Bot Token",
                "status": "MISSING",
                "detail": "TELEGRAM_BOT_TOKEN vazio.",
                "action": "Crie o bot no @BotFather e cole o token no .env.",
            }
        )
    else:
        try:
            me = client.get_me()
            bot_id = int(me["id"]) if me.get("id") is not None else None
            checks.append(
                {
                    "component": "Telegram Bot Token",
                    "status": "OK",
                    "detail": f"Bot @{me.get('username', 'desconhecido')} autenticado.",
                    "action": "OK",
                }
            )
        except Exception as exc:
            checks.append(
                {
                    "component": "Telegram Bot Token",
                    "status": "ERROR",
                    "detail": str(exc),
                    "action": "Verifique TELEGRAM_BOT_TOKEN no .env.",
                }
            )

    # 2. Telegram Supergrupo Fórum
    if not config.telegram_group_chat_id:
        checks.append(
            {
                "component": "Telegram Supergrupo Fórum",
                "status": "MISSING",
                "detail": "TELEGRAM_GROUP_CHAT_ID vazio.",
                "action": "Adicione o bot como admin no grupo com Tópicos e rode `python3 -m promoradar discover-chat --write-env`.",
            }
        )
    elif bot_id is not None or config.dry_run:
        try:
            chat_info = client.get_chat(config.telegram_group_chat_id)
            is_forum = bool(chat_info.get("is_forum"))
            can_topics = True
            if bot_id is not None:
                member = client.get_chat_member(config.telegram_group_chat_id, bot_id)
                can_topics = bool(member.get("can_manage_topics")) or member.get("status") == "creator"
            if is_forum and can_topics:
                checks.append(
                    {
                        "component": "Telegram Supergrupo Fórum",
                        "status": "OK",
                        "detail": f"Grupo '{chat_info.get('title', config.telegram_group_chat_id)}' com Tópicos e permissão de admin.",
                        "action": "OK",
                    }
                )
            else:
                checks.append(
                    {
                        "component": "Telegram Supergrupo Fórum",
                        "status": "ERROR",
                        "detail": f"is_forum={is_forum}, can_manage_topics={can_topics}.",
                        "action": "Ative Tópicos no grupo e dê permissão 'Gerenciar Tópicos' ao bot.",
                    }
                )
        except Exception as exc:
            checks.append(
                {
                    "component": "Telegram Supergrupo Fórum",
                    "status": "ERROR",
                    "detail": str(exc),
                    "action": "Confirme o chat_id e se o bot foi adicionado como administrador.",
                }
            )

    # 3. Database
    if config.database_url:
        db_label = "Neon PostgreSQL HTTP"
    elif config.turso_url and config.turso_auth_token:
        db_label = "Turso HTTP v2"
    else:
        db_label = f"SQLite ({config.db_path})"

    try:
        backend = create_backend(config)
        backend.fetchone("SELECT 1 AS ok")
        backend.close()
        checks.append(
            {
                "component": f"Banco de Dados ({db_label})",
                "status": "OK",
                "detail": "Conexão e consulta SELECT 1 funcionais.",
                "action": "OK",
            }
        )
    except Exception as exc:
        checks.append(
            {
                "component": f"Banco de Dados ({db_label})",
                "status": "ERROR",
                "detail": str(exc),
                "action": "Verifique DATABASE_URL (Neon), TURSO_DATABASE_URL ou permissão em data/.",
            }
        )

    # 4. Marketplace Adapters
    shopee_ok = ShopeeAdapter(config).is_configured()
    ali_ok = AliExpressAdapter(config).is_configured()
    amz_api_ok = AmazonCreatorsAdapter(config).is_configured()
    amz_tag_ok = bool(config.amazon_partner_tag)
    feeds_ok = CuratedFeedAdapter(config).is_configured() or bool(config.lomadee_channel or config.awin_publisher_id)
    public_ok = PublicDealsAdapter(config).is_configured()

    checks.append(
        {
            "component": "Shopee Affiliate GraphQL",
            "status": "OK" if shopee_ok else "MISSING",
            "detail": "Credenciais configuradas." if shopee_ok else "SHOPEE_APP_ID / SHOPEE_APP_SECRET vazios.",
            "action": "OK" if shopee_ok else "Cadastre no Shopee Afiliados e solicite acesso à API.",
        }
    )
    checks.append(
        {
            "component": "AliExpress Open Platform",
            "status": "OK" if ali_ok else "MISSING",
            "detail": "Credenciais configuradas." if ali_ok else "ALIEXPRESS_APP_KEY / ALIEXPRESS_APP_SECRET vazios.",
            "action": "OK" if ali_ok else "Crie app em portals.aliexpress.com / Open Platform.",
        }
    )
    checks.append(
        {
            "component": "Amazon Brasil (Creators API / Tag)",
            "status": "OK" if (amz_api_ok or amz_tag_ok) else "OPTIONAL",
            "detail": (
                "Creators API completa configurada."
                if amz_api_ok
                else ("Tag SiteStripe ativa (pré-Creators API)." if amz_tag_ok else "Sem credenciais Amazon ainda.")
            ),
            "action": "OK" if (amz_api_ok or amz_tag_ok) else "Preencha AMAZON_PARTNER_TAG (e Creators API após 10 vendas/30d).",
        }
    )
    checks.append(
        {
            "component": "Redes Lomadee / Awin / Feeds",
            "status": "OK" if feeds_ok else "OPTIONAL",
            "detail": "Canal/Feed configurado." if feeds_ok else "Não configurado (opcional).",
            "action": "OK" if feeds_ok else "Preencha LOMADEE_CHANNEL ou AWIN_PUBLISHER_ID + CURATED_FEEDS.",
        }
    )
    checks.append(
        {
            "component": "Radar Público de Ofertas (Tecnoblog + Steam BR)",
            "status": "OK" if public_ok else "OPTIONAL",
            "detail": "Ativo (captando achados públicos reais)." if public_ok else "Desativado (use PROMORADAR_PUBLIC_DEALS=true para testar sem tokens).",
            "action": "OK" if public_ok else "Defina PROMORADAR_PUBLIC_DEALS=true se quiser captar ofertas públicas.",
        }
    )

    # 5. Deterministic Rule Engine & Click Tracker
    checks.append(
        {
            "component": "Motor de Mensagens",
            "status": "OK",
            "detail": "100% regras/templates (zero LLM, zero custo).",
            "action": "OK",
        }
    )
    checks.append(
        {
            "component": "Cloudflare Click Tracker",
            "status": "OK" if config.click_tracker_base_url else "OPTIONAL",
            "detail": config.click_tracker_base_url or "Não configurado (usa links diretos das lojas).",
            "action": "OK" if config.click_tracker_base_url else "Opcional: faça deploy de worker/click_tracker.js.",
        }
    )
    checks.append(
        {
            "component": "Modo de Execução Recomendado",
            "status": "OK",
            "detail": "VPS Oracle 24/7 (python3 -m promoradar bot) ou GitHub Actions batch.",
            "action": "Na VPS Oracle use `bash deploy/install_oracle_vps.sh` para rodar 24/7.",
        }
    )

    if check_github:
        checks.append(_check_github_cli(runner=runner))

    return checks


def sync_env_to_github_secrets(
    env_path: str | Path = ".env",
    *,
    repo: str | None = None,
    runner: Callable[..., Any] = subprocess.run,
) -> dict[str, list[str]]:
    """Push populated SECRET_KEYS from .env into GitHub Repository Secrets via stdin."""
    env_values = parse_env_file(env_path)
    synced: list[str] = []
    skipped_empty: list[str] = []
    failed: list[str] = []

    for key in SECRET_KEYS:
        value = env_values.get(key, "").strip()
        if not value:
            skipped_empty.append(key)
            continue
        cmd = ["gh", "secret", "set", key]
        if repo:
            cmd.extend(["--repo", repo])
        # Never pass secret value as CLI argument; deliver strictly via stdin
        res = runner(cmd, input=value, text=True, capture_output=True, check=False)
        if res.returncode == 0:
            synced.append(key)
        else:
            err = (res.stderr or res.stdout or "erro desconhecido").strip()
            failed.append(f"{key}: {err}")

    return {"synced": synced, "skipped_empty": skipped_empty, "failed": failed}


def run_go_live(
    config: AppConfig,
    *,
    env_path: str | Path = ".env",
    repo_slug: str | None = None,
    sync_github: bool = True,
    tg: TelegramClient | None = None,
) -> dict[str, Any]:
    """One-click activation: auto-discover Telegram IDs, init DB, create 7 topics, sync Secrets."""
    client = tg or TelegramClient(config.telegram_bot_token, dry_run=config.dry_run)
    env_updates: dict[str, str] = {}
    discovery: dict[str, Any] | None = None

    if not config.telegram_group_chat_id or not config.telegram_admin_ids:
        discovery = discover_telegram_ids(client)
        if not config.telegram_group_chat_id and discovery.get("group_chat_id"):
            config.telegram_group_chat_id = str(discovery["group_chat_id"])
            env_updates["TELEGRAM_GROUP_CHAT_ID"] = config.telegram_group_chat_id
        if not config.telegram_channel_chat_id and discovery.get("channel_chat_id"):
            config.telegram_channel_chat_id = str(discovery["channel_chat_id"])
            env_updates["TELEGRAM_CHANNEL_CHAT_ID"] = config.telegram_channel_chat_id
        if not config.telegram_admin_ids and discovery.get("admin_user_ids"):
            config.telegram_admin_ids = [int(u) for u in discovery["admin_user_ids"]]
            env_updates["TELEGRAM_ADMIN_IDS"] = ",".join(str(u) for u in config.telegram_admin_ids)

    if env_updates:
        update_env_file(env_updates, env_path=env_path)

    backend = create_backend(config)
    repo = PromoRepository(backend)
    repo.init_schema()

    topics_created: dict[str, int] = {}
    if config.telegram_group_chat_id:
        runner = PromoBotRunner(config, repo, client)
        topics_created = runner.setup_forum_topics(config.telegram_group_chat_id)
        runner.register_bot_commands()

    backend.close()

    sync_result: dict[str, list[str]] | None = None
    if sync_github and not config.dry_run:
        sync_result = sync_env_to_github_secrets(env_path=env_path, repo=repo_slug)

    return {
        "discovery": discovery,
        "env_updated_keys": sorted(env_updates.keys()),
        "topics_count": len(topics_created),
        "topics": topics_created,
        "github_sync": sync_result,
    }
