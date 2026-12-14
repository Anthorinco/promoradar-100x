"""CLI entry point for PromoRadar 100x (`python3 -m promoradar ...`)."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from promoradar.adapters.affiliate_networks import CuratedFeedAdapter
from promoradar.adapters.aliexpress import AliExpressAdapter
from promoradar.adapters.amazon import AmazonCreatorsAdapter
from promoradar.adapters.demo import DemoCatalogAdapter, seed_demo_history
from promoradar.adapters.hybrid_intake import HybridIntakeService
from promoradar.adapters.public_deals import PublicDealsAdapter
from promoradar.adapters.shopee import ShopeeAdapter
from promoradar.config import AppConfig
from promoradar.db.backend import create_backend
from promoradar.db.repository import PromoRepository
from promoradar.engine.pipeline import PromoPipeline
from promoradar.engine.scheduler import next_peak_slot
from promoradar.engine.scorer import DealScorer
from promoradar.onboarding import (
    discover_telegram_ids,
    run_doctor,
    run_go_live,
    sync_env_to_github_secrets,
    update_env_file,
)
from promoradar.preview import render_preview_html
from promoradar.telegram.bot_runner import PromoBotRunner
from promoradar.telegram.client import TelegramClient
from promoradar.telegram.formatter import format_daily_digest_html, format_deal_html


def build_adapters(config: AppConfig) -> list:
    """Instantiate all official/sanctioned marketplace adapters."""
    return [
        ShopeeAdapter(config),
        AliExpressAdapter(config),
        AmazonCreatorsAdapter(config),
        CuratedFeedAdapter(config),
        PublicDealsAdapter(config),
    ]


def cmd_demo(args: argparse.Namespace) -> int:
    """Run an offline end-to-end showcase and generate preview.html."""
    config = AppConfig.from_env(None)
    config.dry_run = True
    config.db_path = args.db_path
    config.telegram_group_chat_id = config.telegram_group_chat_id or "-100999000111"
    config.max_posts_per_run = 6

    db_file = Path(config.db_path)
    if db_file.exists():
        db_file.unlink()

    backend = create_backend(config)
    repo = PromoRepository(backend)
    repo.init_schema()
    seed_demo_history(repo, config)

    tg = TelegramClient(config.telegram_bot_token or "dry-run-token", dry_run=True)
    pipeline = PromoPipeline(config, repo, tg)
    report = pipeline.run_cycle([DemoCatalogAdapter(config)], post_immediately_in_batch=True)
    out = render_preview_html(report, config, output_path=args.output)

    print("=== PROMORADAR 100X — DEMO OFFLINE CONCLUIDA ===")
    print(f"Coletadas: {report.collected_count}")
    print(f"Aprovadas: {report.approved_count}")
    print(f"Postadas agora (dry-run): {report.posted_count}")
    print(f"Enfileiradas p/ proximo pico BRT: {report.queued_count}")
    print(f"Rejeitadas pelo Anti-Lixo: {report.rejected_count}")
    print(f"Alertas DM disparados: {report.alerts_sent_count}")
    print("\n--- Ofertas Aprovadas ---")
    for entry in report.published + report.queued:
        d = entry.scored.deal
        print(
            f"  [{entry.status.upper():6}] [{entry.scored.topic.value:10}] "
            f"{d.marketplace.display_name:24} | R$ {d.effective_total_brl:7.2f} | "
            f"Score {entry.scored.score:5.1f} | {entry.headline}"
        )
    print("\n--- Ofertas Bloqueadas (Anti-Spam) ---")
    for rej in report.rejected:
        print(f"  [BLOQ  ] {rej.deal.marketplace.display_name:18} | {rej.deal.title[:40]} -> {rej.rejection_reason}")
    print(f"\nPreview visual salvo em: {out.resolve()}")
    backend.close()
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    """Run a single production batch cycle (ideal for GitHub Actions)."""
    config = AppConfig.from_env()
    if args.dry_run:
        config.dry_run = True
    backend = create_backend(config)
    repo = PromoRepository(backend)
    repo.init_schema()

    tg = TelegramClient(config.telegram_bot_token, dry_run=config.dry_run)
    adapters = build_adapters(config)
    if not any(a.is_configured() for a in adapters):
        print("Nenhum adaptador oficial configurado no .env. Rode `python3 -m promoradar demo` para testar offline.")
        backend.close()
        return 1

    pipeline = PromoPipeline(config, repo, tg)
    report = pipeline.run_cycle(adapters, post_immediately_in_batch=True)
    print(
        f"Batch finalizado: coletadas={report.collected_count}, aprovadas={report.approved_count}, "
        f"postadas={report.posted_count}, fila={report.queued_count}, "
        f"rejeitadas={report.rejected_count}, alertas={report.alerts_sent_count}"
    )
    if report.adapter_errors:
        print("Erros de adaptadores:", report.adapter_errors)
    backend.close()
    return 0


def cmd_bot(args: argparse.Namespace) -> int:
    """Start 24/7 interactive Telegram bot + scheduled sweep daemon."""
    config = AppConfig.from_env()
    if args.dry_run:
        config.dry_run = True
    backend = create_backend(config)
    repo = PromoRepository(backend)
    repo.init_schema()

    tg = TelegramClient(config.telegram_bot_token, dry_run=config.dry_run)
    adapters = build_adapters(config)
    pipeline = PromoPipeline(config, repo, tg)
    hybrid = HybridIntakeService(
        config,
        shopee_adapter=adapters[0],
        aliexpress_adapter=adapters[1],
    )
    runner = PromoBotRunner(
        config,
        repo,
        tg,
        hybrid_intake=hybrid,
        run_pipeline_fn=lambda: pipeline.run_cycle(adapters, post_immediately_in_batch=False),
    )
    runner.run_forever()
    return 0


def cmd_setup_group(args: argparse.Namespace) -> int:
    """Create the 7 forum topics in the configured Telegram supergroup."""
    config = AppConfig.from_env()
    if args.dry_run:
        config.dry_run = True
    backend = create_backend(config)
    repo = PromoRepository(backend)
    repo.init_schema()
    tg = TelegramClient(config.telegram_bot_token, dry_run=config.dry_run)
    runner = PromoBotRunner(config, repo, tg)
    topics = runner.setup_forum_topics()
    print("Tópicos configurados:", topics)
    backend.close()
    return 0


def cmd_digest(args: argparse.Namespace) -> int:
    """Publish Top 5 daily deals digest."""
    config = AppConfig.from_env()
    if args.dry_run:
        config.dry_run = True
    backend = create_backend(config)
    repo = PromoRepository(backend)
    repo.init_schema()
    tg = TelegramClient(config.telegram_bot_token, dry_run=config.dry_run)
    top = repo.get_top_deals_since(hours=24, limit=5)
    html_msg = format_daily_digest_html(top)
    target = config.telegram_group_chat_id or config.telegram_channel_chat_id
    if target:
        tg.send_message(chat_id=target, text=html_msg)
        print("Resumo diário enviado.")
    else:
        print(html_msg)
    backend.close()
    return 0


def cmd_add_deal(args: argparse.Namespace) -> int:
    """Intake a single manual/hybrid deal via CLI (e.g., Mercado Livre or Shein)."""
    config = AppConfig.from_env()
    if args.dry_run:
        config.dry_run = True
    backend = create_backend(config)
    repo = PromoRepository(backend)
    repo.init_schema()
    intake = HybridIntakeService(
        config,
        shopee_adapter=ShopeeAdapter(config),
        aliexpress_adapter=AliExpressAdapter(config),
    )
    deal = intake.parse_admin_command(args.spec)
    repo.upsert_product_and_record_price(deal)
    stats = repo.get_price_stats(deal.marketplace.value, deal.external_id)
    scored = DealScorer(config).score_deal(deal, stats)
    aff = deal.affiliate_url or deal.url
    caption = format_deal_html(scored, deal.title, "Curadoria verificada", aff)
    qid = repo.enqueue_post(
        marketplace=deal.marketplace.value,
        external_id=deal.external_id,
        topic_key=scored.topic.value,
        payload={
            "marketplace": deal.marketplace.value,
            "external_id": deal.external_id,
            "title": deal.title,
            "url": deal.url,
            "affiliate_url": aff,
            "image_url": deal.image_url,
            "price_brl": deal.price_brl,
            "score": scored.score,
            "estimated_commission_brl": scored.breakdown.estimated_commission_brl,
            "caption_html": caption,
        },
        score=scored.score,
        scheduled_for=next_peak_slot().strftime("%Y-%m-%dT%H:%M:%SZ"),
        status="approved",
    )
    print(f"Oferta enfileirada (#{qid}) no tópico [{scored.topic.value}] com score {scored.score:.1f}.")
    backend.close()
    return 0


def cmd_stats(_: argparse.Namespace) -> int:
    """Print database summary statistics."""
    config = AppConfig.from_env()
    backend = create_backend(config)
    repo = PromoRepository(backend)
    repo.init_schema()
    print(repo.get_stats_summary())
    backend.close()
    return 0


def cmd_discover_chat(args: argparse.Namespace) -> int:
    """Auto-discover group_chat_id, channel_chat_id, and admin user_id from recent bot updates."""
    config = AppConfig.from_env()
    if args.dry_run:
        config.dry_run = True
    tg = TelegramClient(config.telegram_bot_token, dry_run=config.dry_run)
    info = discover_telegram_ids(tg)
    print("=== DESCOBERTA TELEGRAM ===")
    print(f"Bot: @{info.get('bot_username')} (id={info.get('bot_id')})")
    print(f"Grupo detectado: {info.get('group_chat_id')} ({info.get('group_title') or '-'}) | is_forum={info.get('is_forum')}")
    print(f"Canal detectado: {info.get('channel_chat_id') or '-'}")
    print(f"Admins humanos detectados: {info.get('admin_user_ids')}")

    if args.write_env:
        updates: dict[str, str] = {}
        if info.get("group_chat_id"):
            updates["TELEGRAM_GROUP_CHAT_ID"] = str(info["group_chat_id"])
        if info.get("channel_chat_id"):
            updates["TELEGRAM_CHANNEL_CHAT_ID"] = str(info["channel_chat_id"])
        if info.get("admin_user_ids"):
            updates["TELEGRAM_ADMIN_IDS"] = ",".join(str(u) for u in info["admin_user_ids"])
        if updates:
            dest = update_env_file(updates, env_path=args.env_file)
            print(f"Atualizado em {dest}: {', '.join(sorted(updates))}")
        else:
            print("Nenhum ID novo encontrado nos updates recentes. Envie 'oi' no grupo e tente novamente.")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    """Run readiness diagnostics for Telegram, DB, marketplace APIs, and GitHub."""
    config = AppConfig.from_env(args.env_file)
    if args.dry_run:
        config.dry_run = True
    checks = run_doctor(config, check_github=not args.no_github)
    print("=== PROMORADAR 100X — DIAGNOSTICO ===")
    icons = {"OK": "[OK      ]", "OPTIONAL": "[OPCIONAL]", "MISSING": "[FALTA   ]", "ERROR": "[ERRO    ]"}
    for c in checks:
        tag = icons.get(c["status"], f"[{c['status']}]")
        print(f"{tag} {c['component']}: {c['detail']}")
        if c["status"] not in {"OK"} and c.get("action"):
            print(f"           -> Acao: {c['action']}")
    return 0


def cmd_sync_secrets(args: argparse.Namespace) -> int:
    """Sync populated .env keys to GitHub Actions Repository Secrets safely via stdin."""
    res = sync_env_to_github_secrets(env_path=args.env_file, repo=args.repo)
    print("=== SYNC GITHUB SECRETS ===")
    print(f"Sincronizados ({len(res['synced'])}): {', '.join(res['synced']) or 'nenhum'}")
    print(f"Ignorados por estarem vazios ({len(res['skipped_empty'])}): {', '.join(res['skipped_empty'])}")
    if res["failed"]:
        print("Falhas:", res["failed"])
        return 1
    return 0


def cmd_go_live(args: argparse.Namespace) -> int:
    """One-click activation: discover IDs, init DB, create 7 topics, sync GitHub Secrets."""
    config = AppConfig.from_env(args.env_file)
    if args.dry_run:
        config.dry_run = True
    res = run_go_live(
        config,
        env_path=args.env_file,
        repo_slug=args.repo,
        sync_github=not args.no_github,
    )
    print("=== PROMORADAR 100X — GO-LIVE ===")
    print(f"Chaves atualizadas no .env: {res['env_updated_keys']}")
    print(f"Topicos configurados no Supergrupo: {res['topics_count']} -> {res['topics']}")
    if res["github_sync"] is not None:
        gs = res["github_sync"]
        print(f"Secrets enviados ao GitHub: {gs['synced']}")
        if gs["failed"]:
            print(f"Falhas no sync: {gs['failed']}")
            return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="promoradar", description="PromoRadar 100x CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("demo", help="Rodar simulacao completa offline + gerar preview.html")
    p_demo.add_argument("--output", default="preview.html")
    p_demo.add_argument("--db-path", default="data/demo_promoradar.db")
    p_demo.set_defaults(func=cmd_demo)

    p_batch = sub.add_parser("batch", help="Executar 1 rodada autonoma (GitHub Actions)")
    p_batch.add_argument("--dry-run", action="store_true")
    p_batch.set_defaults(func=cmd_batch)

    p_bot = sub.add_parser("bot", help="Iniciar daemon 24/7 com comandos e fila de pico")
    p_bot.add_argument("--dry-run", action="store_true")
    p_bot.set_defaults(func=cmd_bot)

    p_setup = sub.add_parser("setup-group", help="Criar os 7 topicos no supergrupo Telegram")
    p_setup.add_argument("--dry-run", action="store_true")
    p_setup.set_defaults(func=cmd_setup_group)

    p_digest = sub.add_parser("digest", help="Publicar Top 5 ofertas das ultimas 24h")
    p_digest.add_argument("--dry-run", action="store_true")
    p_digest.set_defaults(func=cmd_digest)

    p_add = sub.add_parser("add-deal", help="Adicionar oferta hibrida via linha de comando")
    p_add.add_argument("spec", help="URL | Titulo | Preco | [Original] | [Cupom] | [LinkAfiliado]")
    p_add.add_argument("--dry-run", action="store_true")
    p_add.set_defaults(func=cmd_add_deal)

    p_stats = sub.add_parser("stats", help="Exibir metricas salvas no banco")
    p_stats.set_defaults(func=cmd_stats)

    p_disc = sub.add_parser("discover-chat", help="Descobrir IDs do grupo/canal/admin via bot")
    p_disc.add_argument("--write-env", action="store_true")
    p_disc.add_argument("--env-file", default=".env")
    p_disc.add_argument("--dry-run", action="store_true")
    p_disc.set_defaults(func=cmd_discover_chat)

    p_doc = sub.add_parser("doctor", help="Verificar prontidao das integracoes e APIs")
    p_doc.add_argument("--env-file", default=".env")
    p_doc.add_argument("--no-github", action="store_true")
    p_doc.add_argument("--dry-run", action="store_true")
    p_doc.set_defaults(func=cmd_doctor)

    p_sync = sub.add_parser("sync-secrets", help="Enviar segredos do .env para o GitHub Actions")
    p_sync.add_argument("--env-file", default=".env")
    p_sync.add_argument("--repo", default=None)
    p_sync.set_defaults(func=cmd_sync_secrets)

    p_live = sub.add_parser("go-live", help="Ativacao completa: descobrir IDs + topicos + GitHub Secrets")
    p_live.add_argument("--env-file", default=".env")
    p_live.add_argument("--repo", default=None)
    p_live.add_argument("--no-github", action="store_true")
    p_live.add_argument("--dry-run", action="store_true")
    p_live.set_defaults(func=cmd_go_live)

    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
