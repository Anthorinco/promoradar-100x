"""Interactive Telegram bot runner handling member commands, admin intake, and vote callbacks."""

from __future__ import annotations

import html
import logging
import re
import time
from typing import Any, Callable

from promoradar.adapters.hybrid_intake import HybridIntakeService
from promoradar.config import AppConfig
from promoradar.db.repository import PromoRepository
from promoradar.engine.copywriter import RuleBasedCopywriter
from promoradar.engine.scheduler import next_peak_slot
from promoradar.engine.scorer import DealScorer
from promoradar.models import DEFAULT_TOPICS, Deal, Marketplace, TopicKey
from promoradar.telegram.client import TelegramAPIError, TelegramClient
from promoradar.telegram.formatter import (
    build_admin_preview_keyboard,
    build_deal_keyboard,
    escape_html,
    format_daily_digest_html,
    format_deal_html,
)

logger = logging.getLogger(__name__)


def parse_alert_args(raw_args: str) -> tuple[str, float | None]:
    """Parse '/alerta ssd nvme 250' or '/alerta fone bluetooth' into (keyword, max_price)."""
    tokens = [t for t in raw_args.strip().split() if t]
    if not tokens:
        raise ValueError("Uso: /alerta <palavra-chave> [preço_máximo]")
    max_price: float | None = None
    last = tokens[-1].replace("R$", "").replace("r$", "").replace(",", ".")
    try:
        candidate = float(last)
        if candidate > 0 and len(tokens) >= 2:
            max_price = round(candidate, 2)
            tokens = tokens[:-1]
    except ValueError:
        pass
    keyword = " ".join(tokens).strip().lower()
    if len(keyword) < 2:
        raise ValueError("Informe uma palavra-chave com pelo menos 2 caracteres.")
    return keyword, max_price


class PromoBotRunner:
    """Long-polling Telegram bot with member utility, community votes, and admin control."""

    def __init__(
        self,
        config: AppConfig,
        repo: PromoRepository,
        tg: TelegramClient,
        *,
        scorer: DealScorer | None = None,
        copywriter: RuleBasedCopywriter | None = None,
        hybrid_intake: HybridIntakeService | None = None,
        run_pipeline_fn: Callable[[], Any] | None = None,
    ) -> None:
        self.config = config
        self.repo = repo
        self.tg = tg
        self.scorer = scorer or DealScorer(config)
        self.copywriter = copywriter or RuleBasedCopywriter(config)
        self.hybrid_intake = hybrid_intake or HybridIntakeService(config, copywriter=self.copywriter)
        self.run_pipeline_fn = run_pipeline_fn

    def is_admin(self, user_id: int | None) -> bool:
        return user_id is not None and int(user_id) in self.config.telegram_admin_ids

    def register_bot_commands(self) -> None:
        """Publish slash command menu to Telegram clients."""
        self.tg.set_my_commands(
            [
                {"command": "start", "description": "Como funciona o grupo e alertas"},
                {"command": "buscar", "description": "Buscar ofertas ativas por termo"},
                {"command": "alerta", "description": "Criar alerta de preço no privado"},
                {"command": "meus_alertas", "description": "Listar seus alertas ativos"},
                {"command": "top", "description": "Top 5 ofertas mais quentes das 24h"},
                {"command": "setup_grupo", "description": "[Admin] Criar tópicos do fórum"},
                {"command": "add", "description": "[Admin] Cadastrar oferta híbrida/ML"},
                {"command": "rodar", "description": "[Admin] Executar varredura agora"},
                {"command": "stats", "description": "[Admin] Métricas do sistema"},
            ]
        )

    def setup_forum_topics(self, chat_id: str | int | None = None) -> dict[str, int]:
        """Create all 7 supergroup forum topics and persist their message_thread_id."""
        target_chat = str(chat_id or self.config.telegram_group_chat_id)
        if not target_chat:
            raise RuntimeError("TELEGRAM_GROUP_CHAT_ID não configurado.")

        existing = self.repo.get_forum_topics(target_chat)
        for spec in DEFAULT_TOPICS:
            if spec.key.value in existing:
                continue
            res = self.tg.create_forum_topic(
                chat_id=target_chat,
                name=spec.title,
                icon_color=spec.icon_color,
            )
            thread_id = int(res["message_thread_id"])
            self.repo.save_forum_topic(target_chat, spec.key.value, thread_id, spec.title)
            existing[spec.key.value] = thread_id

        guide_lines = [
            "🚀 <b>BEM-VINDO AO PROMORADAR 100X</b>",
            "",
            "Este grupo usa <b>Tópicos Organizados</b> + radar anti-desconto falso:",
            *[f"• <b>{escape_html(s.title)}</b>: {escape_html(s.description)}" for s in DEFAULT_TOPICS],
            "",
            "🔔 <b>Alerta Pessoal Grátis:</b> chame o bot no privado e envie <code>/alerta ssd 250</code>.",
            "🗳️ <b>Ajude a comunidade:</b> vote 🔥 Valeu / ❄️ Caro / ⚠️ Esgotou abaixo das ofertas!",
        ]
        welcome_msg = self.tg.send_message(chat_id=target_chat, text="\n".join(guide_lines))
        msg_id = welcome_msg.get("message_id")
        if msg_id:
            try:
                self.tg.pin_chat_message(chat_id=target_chat, message_id=int(msg_id))
            except TelegramAPIError:
                pass
        return existing

    def handle_update(self, update: dict[str, Any]) -> None:
        """Process a single Telegram update (message or callback_query)."""
        if "callback_query" in update:
            self._handle_callback(update["callback_query"])
            return
        if "message" in update:
            self._handle_message(update["message"])

    def _handle_message(self, msg: dict[str, Any]) -> None:
        text = str(msg.get("text") or msg.get("caption") or "").strip()
        chat_id = msg["chat"]["id"]
        chat_type = str(msg["chat"].get("type") or "")
        user = msg.get("from") or {}
        user_id = int(user.get("id") or 0)
        username = str(user.get("username") or user.get("first_name") or "")
        thread_id = msg.get("message_thread_id")

        if not text.startswith("/"):
            if chat_type == "private" and self.is_admin(user_id) and re.search(r"https?://\S+", text):
                self._handle_admin_add(chat_id, thread_id, text)
            return

        cmd_part, _, rest = text.partition(" ")
        cmd = cmd_part.split("@", 1)[0].lower()
        args = rest.strip()

        if cmd in {"/start", "/ajuda", "/help"}:
            self.tg.send_message(
                chat_id=chat_id,
                message_thread_id=thread_id,
                text=(
                    "🤖 <b>PromoRadar 100x ativo!</b>\n\n"
                    "Comandos disponíveis:\n"
                    "• <code>/buscar fone</code> — procura ofertas recentes\n"
                    "• <code>/alerta ssd nvme 280</code> — avisa no privado quando cair abaixo de R$ 280\n"
                    "• <code>/meus_alertas</code> — lista seus alertas ativos\n"
                    "• <code>/remover_alerta ID</code> — desativa um alerta\n"
                    "• <code>/top</code> — Top 5 ofertas mais quentes das 24h"
                ),
            )
            return

        if cmd == "/buscar":
            if not args:
                self.tg.send_message(
                    chat_id=chat_id,
                    message_thread_id=thread_id,
                    text="Use <code>/buscar termo</code>, ex: <code>/buscar air fryer</code>",
                )
                return
            rows = self.repo.search_products(args, limit=5)
            if not rows:
                self.tg.send_message(
                    chat_id=chat_id,
                    message_thread_id=thread_id,
                    text=f"Nenhuma oferta encontrada para <b>{escape_html(args)}</b> ainda. Crie um alerta com <code>/alerta {escape_html(args)}</code>!",
                )
                return
            lines = [f"🔎 <b>Resultados para {escape_html(args)}:</b>", ""]
            for r in rows:
                url = r.get("latest_post_url") or r.get("affiliate_url") or r.get("url")
                safe_url = html.escape(str(url), quote=True)
                lines.append(
                    f'• <a href="{safe_url}">{escape_html(str(r["title"])[:70])}</a> — <b>R$ {float(r["last_price"]):.2f}</b>'
                )
            self.tg.send_message(chat_id=chat_id, message_thread_id=thread_id, text="\n".join(lines))
            return

        if cmd == "/alerta":
            try:
                kw, max_p = parse_alert_args(args)
            except ValueError as exc:
                self.tg.send_message(
                    chat_id=chat_id,
                    message_thread_id=thread_id,
                    text=f"⚠️ {escape_html(str(exc))}",
                )
                return
            aid = self.repo.add_user_alert(
                user_id=user_id,
                username=username,
                keyword=kw,
                max_price_brl=max_p,
            )
            limit_txt = f" até <b>R$ {max_p:.2f}</b>" if max_p else ""
            self.tg.send_message(
                chat_id=chat_id,
                message_thread_id=thread_id,
                text=(
                    f"🔔 Alerta <b>#{aid}</b> criado! Vou te avisar no privado quando aparecer "
                    f"<b>{escape_html(kw)}</b>{limit_txt}."
                ),
            )
            return

        if cmd == "/meus_alertas":
            alerts = self.repo.list_user_alerts(user_id)
            if not alerts:
                self.tg.send_message(
                    chat_id=chat_id,
                    message_thread_id=thread_id,
                    text="Você não tem alertas ativos. Crie com <code>/alerta produto 200</code>.",
                )
                return
            lines = ["🔔 <b>Seus Alertas Ativos:</b>", ""]
            for a in alerts:
                p_txt = f"≤ R$ {a.max_price_brl:.2f}" if a.max_price_brl else "qualquer preço"
                lines.append(f"• <b>#{a.id}</b>: <code>{escape_html(a.keyword)}</code> ({p_txt})")
            lines.append("\nPara remover: <code>/remover_alerta ID</code>")
            self.tg.send_message(chat_id=chat_id, message_thread_id=thread_id, text="\n".join(lines))
            return

        if cmd == "/remover_alerta":
            try:
                aid = int(args)
            except ValueError:
                self.tg.send_message(chat_id=chat_id, message_thread_id=thread_id, text="Informe o ID numérico.")
                return
            ok = self.repo.remove_user_alert(user_id, aid)
            msg_txt = f"✅ Alerta #{aid} removido." if ok else f"⚠️ Alerta #{aid} não encontrado."
            self.tg.send_message(chat_id=chat_id, message_thread_id=thread_id, text=msg_txt)
            return

        if cmd == "/top":
            top = self.repo.get_top_deals_since(hours=24, limit=5)
            self.tg.send_message(
                chat_id=chat_id,
                message_thread_id=thread_id,
                text=format_daily_digest_html(top),
            )
            return

        # --- Admin commands ---
        if cmd in {"/setup_grupo", "/add", "/rodar", "/resumo", "/stats"}:
            if not self.is_admin(user_id):
                self.tg.send_message(
                    chat_id=chat_id,
                    message_thread_id=thread_id,
                    text="⛔ Comando restrito aos administradores configurados em TELEGRAM_ADMIN_IDS.",
                )
                return

        if cmd == "/setup_grupo":
            topics = self.setup_forum_topics()
            self.tg.send_message(
                chat_id=chat_id,
                message_thread_id=thread_id,
                text=f"✅ {len(topics)} tópicos configurados e salvos no banco!",
            )
            return

        if cmd == "/add":
            self._handle_admin_add(chat_id, thread_id, args)
            return

        if cmd == "/rodar":
            if not self.run_pipeline_fn:
                self.tg.send_message(chat_id=chat_id, message_thread_id=thread_id, text="Pipeline não vinculado.")
                return
            report = self.run_pipeline_fn()
            self.tg.send_message(
                chat_id=chat_id,
                message_thread_id=thread_id,
                text=(
                    f"✅ Varredura concluída:\n"
                    f"• Coletadas: {report.collected_count}\n"
                    f"• Aprovadas: {report.approved_count}\n"
                    f"• Postadas agora: {report.posted_count}\n"
                    f"• Enfileiradas p/ pico: {report.queued_count}\n"
                    f"• Alertas DM enviados: {report.alerts_sent_count}"
                ),
            )
            return

        if cmd == "/resumo":
            top = self.repo.get_top_deals_since(hours=24, limit=5)
            target = self.config.telegram_group_chat_id or chat_id
            self.tg.send_message(chat_id=target, text=format_daily_digest_html(top))
            return

        if cmd == "/stats":
            s = self.repo.get_stats_summary()
            mkt_lines = [
                f"  - {r['marketplace']}: {r['cnt']} posts (est. R$ {float(r['est_commission']):.2f})"
                for r in s["by_marketplace"]
            ]
            text_out = (
                "📊 <b>Métricas PromoRadar 100x</b>\n\n"
                f"• Posts totais: <b>{s['total_posts']}</b> ({s['active_posts']} ativos)\n"
                f"• Votos comunidade: 🔥 {s['total_hot']} | ❄️ {s['total_cold']} | ⚠️ {s['total_expired']}\n"
                f"• Na fila de pico: <b>{s['queued_posts']}</b>\n"
                f"• Alertas pessoais ativos: <b>{s['active_alerts']}</b>\n"
                f"• Comissão potencial acumulada: <b>R$ {s['total_est_commission']:.2f}</b>\n\n"
                + ("\n".join(mkt_lines) if mkt_lines else "Sem posts por marketplace ainda.")
            )
            self.tg.send_message(chat_id=chat_id, message_thread_id=thread_id, text=text_out)

    def _handle_admin_add(self, chat_id: int | str, thread_id: int | None, args: str) -> None:
        try:
            deal = self.hybrid_intake.parse_admin_command(args)
        except ValueError as exc:
            self.tg.send_message(
                chat_id=chat_id,
                message_thread_id=thread_id,
                text=f"⚠️ {escape_html(str(exc))}",
            )
            return

        self.repo.upsert_product_and_record_price(deal)
        stats = self.repo.get_price_stats(deal.marketplace.value, deal.external_id)
        scored = self.scorer.score_deal(deal, stats)
        headline, hook = self.copywriter.generate_copy(scored)
        final_url = deal.affiliate_url or deal.url
        caption = format_deal_html(scored, headline, hook, final_url)

        payload = {
            "marketplace": deal.marketplace.value,
            "external_id": deal.external_id,
            "title": deal.title,
            "url": deal.url,
            "affiliate_url": final_url,
            "image_url": deal.image_url,
            "price_brl": deal.price_brl,
            "original_price_brl": deal.original_price_brl,
            "coupon_code": deal.coupon_code,
            "topic_key": scored.topic.value,
            "score": scored.score,
            "estimated_commission_brl": scored.breakdown.estimated_commission_brl,
            "caption_html": caption,
        }
        qid = self.repo.enqueue_post(
            marketplace=deal.marketplace.value,
            external_id=deal.external_id,
            topic_key=scored.topic.value,
            payload=payload,
            score=scored.score,
            scheduled_for=next_peak_slot().strftime("%Y-%m-%dT%H:%M:%SZ"),
            status="pending",
        )
        self.tg.send_message(
            chat_id=chat_id,
            message_thread_id=thread_id,
            text=f"📝 <b>Prévia da Oferta #{qid}</b> (Tópico: <code>{scored.topic.value}</code>)\n\n{caption}",
            reply_markup=build_admin_preview_keyboard(qid, final_url),
        )

    def _handle_callback(self, cb: dict[str, Any]) -> None:
        cb_id = str(cb["id"])
        data = str(cb.get("data") or "")
        user_id = int((cb.get("from") or {}).get("id") or 0)
        msg = cb.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        message_id = msg.get("message_id")

        parts = data.split(":")
        if len(parts) == 3 and parts[0] == "vote":
            vote_type = parts[1]
            try:
                post_id = int(parts[2])
            except ValueError:
                self.tg.answer_callback_query(cb_id, "Voto inválido.")
                return

            accepted, row = self.repo.register_vote(post_id, user_id, vote_type)
            if not row:
                self.tg.answer_callback_query(cb_id, "Oferta não encontrada.")
                return
            if not accepted:
                self.tg.answer_callback_query(cb_id, "Você já registrou esse voto nesta oferta.")
                return

            votes_hot = int(row.get("votes_hot") or 0)
            votes_cold = int(row.get("votes_cold") or 0)
            votes_expired = int(row.get("votes_expired") or 0)
            became_expired = (
                vote_type == "expired"
                and votes_expired >= self.config.expired_vote_threshold
                and row.get("status") != "expired"
            )
            if became_expired:
                self.repo.mark_deal_expired(post_id)

            is_expired = became_expired or row.get("status") == "expired"
            kb = build_deal_keyboard(
                post_id,
                str(row["affiliate_url"]),
                votes_hot=votes_hot,
                votes_cold=votes_cold,
                votes_expired=votes_expired,
                expired=is_expired,
            )
            if chat_id and message_id:
                if became_expired:
                    old_cap = str(row.get("caption_html") or "")
                    if "[OFERTA ESGOTADA]" not in old_cap:
                        new_cap = "❌ <b>[OFERTA ESGOTADA PELOS MEMBROS]</b>\n\n" + old_cap
                    else:
                        new_cap = old_cap
                    if "text" in msg and "photo" not in msg:
                        self.tg.edit_message_text(
                            chat_id=chat_id,
                            message_id=int(message_id),
                            text=new_cap[:4096],
                            reply_markup=kb,
                            disable_web_page_preview=False,
                        )
                    else:
                        try:
                            self.tg.edit_message_caption(
                                chat_id=chat_id,
                                message_id=int(message_id),
                                caption=new_cap[:1024],
                                reply_markup=kb,
                            )
                        except TelegramAPIError:
                            self.tg.edit_message_text(
                                chat_id=chat_id,
                                message_id=int(message_id),
                                text=new_cap[:4096],
                                reply_markup=kb,
                                disable_web_page_preview=False,
                            )
                else:
                    self.tg.edit_message_reply_markup(
                        chat_id=chat_id,
                        message_id=int(message_id),
                        reply_markup=kb,
                    )
            self.tg.answer_callback_query(
                cb_id,
                "Oferta marcada como esgotada!" if became_expired else "Voto computado! Obrigado.",
            )
            return

        if len(parts) == 3 and parts[0] == "adm":
            if not self.is_admin(user_id):
                self.tg.answer_callback_query(cb_id, "Somente administradores.", show_alert=True)
                return
            action = parts[1]
            try:
                queue_id = int(parts[2])
            except ValueError:
                self.tg.answer_callback_query(cb_id, "ID inválido.")
                return
            item = self.repo.get_queued_post(queue_id)
            if not item:
                self.tg.answer_callback_query(cb_id, "Item não encontrado na fila.")
                return

            if action == "reject":
                self.repo.update_queue_status(queue_id, "rejected")
                self.tg.answer_callback_query(cb_id, f"Oferta #{queue_id} rejeitada.")
                return

            if action == "sched":
                self.repo.update_queue_status(queue_id, "approved")
                self.tg.answer_callback_query(cb_id, f"Agendada para {item.scheduled_for}.")
                return

            if action == "post":
                self.publish_queued_item(item)
                self.tg.answer_callback_query(cb_id, f"Oferta #{queue_id} publicada no grupo!")
                return

        self.tg.answer_callback_query(cb_id)

    def publish_queued_item(self, item: Any) -> int:
        """Publish a QueuedPost payload to the configured group topic and channel mirror."""
        payload = item.payload
        target_chat = self.config.telegram_group_chat_id or self.config.telegram_channel_chat_id
        if not target_chat:
            raise RuntimeError("Nenhum TELEGRAM_GROUP_CHAT_ID ou TELEGRAM_CHANNEL_CHAT_ID configurado.")

        topics = self.repo.get_forum_topics(target_chat)
        thread_id = topics.get(item.topic_key)
        caption = str(payload["caption_html"])
        aff_url = str(payload["affiliate_url"])
        image_url = payload.get("image_url")

        temp_kb = build_deal_keyboard(0, aff_url)
        sent = self.tg.send_deal_post(
            chat_id=target_chat,
            caption_html=caption,
            image_url=str(image_url) if image_url else None,
            message_thread_id=thread_id,
            reply_markup=temp_kb,
        )

        msg_id = int(sent["message_id"])
        post_id = self.repo.record_posted_deal(
            marketplace=item.marketplace,
            external_id=item.external_id,
            title=str(payload["title"]),
            topic_key=item.topic_key,
            chat_id=str(target_chat),
            message_id=msg_id,
            thread_id=thread_id,
            price_brl=float(payload["price_brl"]),
            score=float(payload["score"]),
            estimated_commission_brl=float(payload.get("estimated_commission_brl") or 0.0),
            affiliate_url=aff_url,
            caption_html=caption,
        )
        if not self.config.dry_run:
            try:
                self.tg.edit_message_reply_markup(
                    chat_id=target_chat,
                    message_id=msg_id,
                    reply_markup=build_deal_keyboard(post_id, aff_url),
                )
            except TelegramAPIError:
                pass

        if self.config.telegram_channel_chat_id and str(self.config.telegram_channel_chat_id) != str(target_chat):
            mirror_kb = build_deal_keyboard(post_id, aff_url)
            self.tg.send_deal_post(
                chat_id=self.config.telegram_channel_chat_id,
                caption_html=caption,
                image_url=str(image_url) if image_url else None,
                reply_markup=mirror_kb,
            )

        self.repo.update_queue_status(item.id, "posted")
        return post_id

    def poll_once(self) -> int:
        """Fetch and process pending Telegram updates once."""
        raw_offset = self.repo.get_kv("telegram_update_offset")
        offset = int(raw_offset) if raw_offset else None
        updates = self.tg.get_updates(offset=offset, timeout=20)
        max_id = offset or 0
        for upd in updates:
            uid = int(upd.get("update_id", 0))
            try:
                self.handle_update(upd)
            except Exception as exc:
                logger.exception("Error handling update %s: %s", uid, exc)
            if uid >= max_id:
                max_id = uid + 1
        if updates:
            self.repo.set_kv("telegram_update_offset", str(max_id))
        return len(updates)

    def run_forever(self) -> None:
        """24/7 bot loop: handles live Telegram commands and periodic autonomous sweeps."""
        self.register_bot_commands()
        last_sweep: float | None = None
        logger.info("PromoRadar 100x bot daemon started.")
        while True:
            try:
                self.poll_once()
            except Exception as exc:
                logger.warning("Polling error: %s", exc)
                time.sleep(5)

            now = time.monotonic()
            if self.run_pipeline_fn and (last_sweep is None or (now - last_sweep) >= self.config.bot_poll_interval_sec):
                try:
                    self.run_pipeline_fn()
                except Exception as exc:
                    logger.warning("Pipeline sweep error: %s", exc)
                last_sweep = now
