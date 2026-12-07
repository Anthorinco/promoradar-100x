# 🚀 PromoRadar 100x

Sistema autônomo **multi-marketplace** de curadoria, filtragem anti-desconto falso, conversão de links de afiliado e operação interativa no **Telegram (Supergrupo Fórum com 7 Tópicos + Canal Espelho)** — construído em **Python 3.14 stdlib pura (zero `pip install` obrigatório)** para rodar a **R$ 0/mês**.

## Por que este sistema é 100x superior a grupos comuns

1. **Supergrupo Fórum com 7 Tópicos (`createForumTopic`)**: o membro não silencia o grupo por excesso de spam. Recebe cada nicho separado (`🚨 Relâmpago`, `💻 Tech`, `🏠 Casa`, `🪙 Até R$ 50`, `✈️ Importados`, `✨ Beleza`, `🎟️ Cupons`).
2. **Motor Anti-"Metade do Dobro" (Histórico de 30 dias)**: salva o histórico de preços em **Neon PostgreSQL**, SQLite local ou Turso e rejeita ofertas em que a loja inflou o preço "De" para fingir desconto.
3. **Remessa Conforme Brasil (2026)**: calcula automaticamente **0% de II até US$ 50 + ICMS** e **60% II c/ desconto US$ 30 + ICMS acima de US$ 50**, evitando divulgar importados inviáveis.
4. **Alertas Pessoais por DM (`/alerta ssd 280`)**: cada membro configura alertas próprios e recebe DM instantânea antes mesmo da fila de pico.
5. **Votação Comunitária + Auto-Esgotado**: botões inline `🔥 Valeu`, `❄️ Caro`, `⚠️ Esgotou`; ao atingir o limite de votos `Esgotou`, o bot edita o post para `[OFERTA ESGOTADA]` automaticamente.
6. **Multi-Marketplace Oficial + Encaminhamento Inteligente (100% Regras, Zero LLM)**:
   - **Oficial Grátis:** Shopee Brasil (GraphQL SHA256), AliExpress Open Platform (HMAC-SHA256), Amazon Creators API (OAuth 2.0 2026 + fallback `?tag=`), Lomadee e Awin (deep links + feeds JSON/CSV/RSS).
   - **Híbrido Sancionado (Mercado Livre, Shein, Temu):** encaminhe qualquer mensagem/link no privado do bot (ou use `/add`) para extrair título/preço/cupom via parser determinístico + gerar texto pronto por faixas de desconto (`PREÇO DE BUG`, `MENOR HISTÓRICO`, `DESCONTAÇO`, `BOM DESCONTÃO`, `DESCONTINHO`) sem custo de LLM e sem scraping ilegal.

## Início Rápido (Teste Offline Agora)

```bash
python3 -m promoradar demo --output preview.html
```

Esse comando semeia um histórico realista de 30 dias, roda toda a inteligência de pontuação e filtragem nos 14 produtos de demonstração (incluindo armadilhas bloqueadas pelo Anti-Lixo) e gera o simulador visual [`preview.html`](preview.html).

## Comandos Principais

| Comando | Uso |
| :--- | :--- |
| `python3 -m promoradar demo` | Simulação completa offline + geração do `preview.html` |
| `python3 -m promoradar doctor` | Verifica status do Telegram, banco, APIs e GitHub Secrets |
| `python3 -m promoradar discover-chat --write-env` | Descobre `group_chat_id`, `channel_chat_id` e `admin_id` direto do bot |
| `python3 -m promoradar sync-secrets` | Envia as chaves do `.env` para o GitHub Actions via `stdin` |
| `python3 -m promoradar go-live` | Ativação One-Click: descobre IDs + inicializa DB + 7 tópicos + sync GitHub |
| `python3 -m promoradar setup-group` | Cria os 7 tópicos no supergrupo Telegram e fixa o guia |
| `python3 -m promoradar batch` | Executa 1 rodada de coleta, filtro, alertas e postagem (GitHub Actions) |
| `python3 -m promoradar bot` | Inicia daemon 24/7 com comandos interativos e fila de pico BRT |
| `python3 -m promoradar add-deal "URL \| Título \| Preço"` | Cadastra oferta curada via CLI |
| `python3 -m promoradar digest` | Publica o Top 5 das últimas 24h |
| `python3 -m promoradar stats` | Exibe métricas e comissão potencial acumulada |

## Documentação e Kits Prontos

- [assets/KIT_CRIACAO_CONTA_E_CONTEUDO.md](assets/KIT_CRIACAO_CONTA_E_CONTEUDO.md): checklist de contas, textos prontos de copiar-e-colar para `@BotFather`/Supergrupo/aprovação Shopee e roteiros de tráfego orgânico.
- [assets/curated_feed_template.json](assets/curated_feed_template.json): modelo de feed JSON para redes Lomadee/Awin.
- [docs/PLAYBOOK_100X.md](docs/PLAYBOOK_100X.md): playbook técnico e estratégico completo.

## Estrutura do Projeto

- `promoradar/config.py`: parser `.env` sem dependências e `AppConfig`.
- `promoradar/models.py`: modelos normalizados (`Deal`, `TaxEstimate`, `ScoredDeal`, `DEFAULT_TOPICS`).
- `promoradar/db/`: backend multi-dialeto (`NeonHTTPBackend` PostgreSQL via `/sql`, `TursoHTTPBackend` via Hrana `/v2/pipeline` e `SQLiteBackend`).
- `promoradar/engine/`: `tax_br.py` (Remessa Conforme), `categorizer.py`, `scorer.py`, `copywriter.py` (motor 100% regras/templates por faixas de desconto + parser de texto encaminhado, zero LLM), `scheduler.py` (horários de pico BRT) e `pipeline.py`.
- `promoradar/adapters/`: `shopee.py`, `aliexpress.py`, `amazon.py`, `affiliate_networks.py` (Lomadee/Awin + feeds), `hybrid_intake.py`, `demo.py`.
- `promoradar/telegram/`: `client.py` (throttle 1 msg/s + retry `429`), `formatter.py` (escape HTML + teto 1024 chars), `bot_runner.py`.
- `worker/click_tracker.js`: Cloudflare Worker de rastreamento de cliques com proteção contra *open redirect*.
- `.github/workflows/`: CI contínuo e execução agendada fallback em minutos quebrados.
- `deploy/`: `install_oracle_vps.sh` (instalador 1-comando), `Dockerfile`, `docker-compose.yml` e unit `systemd` para Oracle Cloud VPS 24/7.
- `docs/PLAYBOOK_100X.md`: playbook completo de configuração, APIs, crescimento de tráfego e monetização.

## Testes

```bash
python3 -m unittest discover -s tests -v
```
