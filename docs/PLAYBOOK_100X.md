# 📘 Playbook PromoRadar 100x — Do Zero ao Grupo Mais Lucrativo do Telegram (Custo R$ 0/mês)

Este guia documenta passo a passo como colocar o ecossistema **PromoRadar 100x** no ar gastando **R$ 0**, integrando APIs oficiais e fluxos sancionados sem risco de bloqueio de contas de afiliado.

---

## 1. Preparação do Telegram (10 minutos)

1. **Crie o Bot no `@BotFather`:**
   - Envie `/newbot`, escolha nome e username (ex: `PromoRadarBrasilBot`).
   - Copie o token para `TELEGRAM_BOT_TOKEN`.
   - Envie `/setprivacy` → `Disable` (se quiser que o bot responda comandos no grupo normalmente; ou mantenha padrão para responder `/comandos` com barra).
2. **Crie um Supergrupo com Tópicos (Fórum):**
   - Crie um grupo no Telegram → *Editar Grupo* → **Ativar Tópicos (Topics)** → transforme em Supergrupo público ou privado com link de convite.
   - Adicione seu bot como **Administrador** com permissão de **Gerenciar Tópicos**, **Enviar Mensagens** e **Fixar Mensagens**.
   - Descubra o `chat_id` (ex: `-100...`) e seu `user_id` numérico (via `@userinfobot`), colocando em `TELEGRAM_GROUP_CHAT_ID` e `TELEGRAM_ADMIN_IDS`.
3. **Crie os 7 Tópicos automaticamente:**
   ```bash
   python3 -m promoradar setup-group
   ```
   Ou envie `/setup_grupo` dentro do próprio grupo.

---

## 2. Como Conectar Todos os Marketplaces com Segurança

### A. Shopee Brasil (API GraphQL Oficial — Grátis)
- Cadastre-se no **Programa de Afiliados da Shopee Brasil** informando seu link do grupo/canal no Telegram como mídia de divulgação.
- Solicite acesso à API oficial (`open-api.affiliate.shopee.com.br/graphql`). A análise manual costuma levar de alguns dias úteis a ~2 semanas.
- Preencha `SHOPEE_APP_ID`, `SHOPEE_APP_SECRET` e `SHOPEE_SUB_IDS=telegram,promoradar`.
- **Dica de lucro:** o algoritmo do PromoRadar prioriza itens com `sellerCommissionRate > 0` (comissão extra paga pelo vendedor além da comissão base).

### B. AliExpress (Open Platform / Portals — Grátis)
- Crie conta em `portals.aliexpress.com` e gere um App no **AliExpress Open Platform** (aprovação média de 1–2 dias úteis).
- Preencha `ALIEXPRESS_APP_KEY`, `ALIEXPRESS_APP_SECRET` e `ALIEXPRESS_TRACKING_ID`.
- **Diferencial Remessa Conforme:** o sistema calcula automaticamente o imposto estadual (ICMS) e bloqueia itens acima de US$ 50 quando o custo efetivo (60% II c/ desc. US$ 30 + ICMS) destrói o custo-benefício.

### C. Amazon Brasil (Creators API OAuth 2.0 + SiteStripe)
- Em 2026 a Amazon aposentou a antiga PA-API 5.0 e unificou na **Creators API** (`creatorsapi.amazon`).
- **Antes de bater 10 vendas em 30 dias:** use o fluxo híbrido `/add` com links gerados no SiteStripe ou informe `AMAZON_PARTNER_TAG` para anexar `?tag=` automaticamente.
- **Após 10 vendas qualificadas/30d:** gere `AMAZON_CLIENT_ID` e `AMAZON_CLIENT_SECRET` no Associates Central para ativar busca automática via `AmazonCreatorsAdapter`.

### D. Lojas Nacionais via Lomadee e Awin (Magalu, KaBuM!, Casas Bahia, Nike, etc.)
- Preencha `LOMADEE_CHANNEL` e/ou `AWIN_PUBLISHER_ID` + `AWIN_MERCHANT_MAP`.
- Qualquer feed JSON, CSV ou RSS configurado em `CURATED_FEEDS` terá seus links convertidos automaticamente para links de afiliado Lomadee (`lmdee.link`) ou Awin (`awin1.com/cread.php`).

### E. Mercado Livre, Shein e Temu (Adaptador Híbrido Sancionado + Encaminhamento Inteligente)
- Essas plataformas **não liberam API pública de afiliados** para buscar catálogo e converter links em massa, e o Mercado Livre aplica bloqueios `403 PolicyAgent` contra scraping.
- Para não arriscar banimento da sua conta (e retenção de saldo), basta **encaminhar qualquer mensagem/texto de oferta com link no privado do seu bot** (ou usar `/add`). O Gemini + parser determinístico extraem título, preço De/Por e cupom automaticamente:
  ```text
  /add https://www.mercadolivre.com.br/produto | Air Fryer Philco 5,5L | 219.00 | 449.00 | CASA20 | https://mercadolivre.com/sec/SEU_LINK
  ```
- O sistema valida histórico de 30 dias, calcula o score, limpa o texto e entrega prévia pronta para postar agora ou agendar no próximo horário de pico.

---

## 3. Hospedagem a R$ 0/mês (Rota Principal Recomendada)

### Rota Principal — VPS Oracle 24/7 + Neon PostgreSQL + Gemini (Google AI Pro)
Se você já tem VPS Oracle, banco no Neon e assinatura Google AI Pro, esta é a arquitetura mais rápida, sem atraso de cron e com bot interativo em tempo real:
1. No Neon, copie a `DATABASE_URL` (`postgresql://...`) para o `.env`.
2. No Google AI Studio (com sua conta Google AI Pro / créditos mensais ou free tier), gere `GEMINI_API_KEY` para o `.env`.
3. Na sua VPS Oracle, rode o instalador 1-comando:
   ```bash
   sudo bash deploy/install_oracle_vps.sh
   ```
   Ou suba via Docker (`cd deploy && docker compose up -d`).
4. Roda bot interativo 24/7 (`/buscar`, `/alerta`, votação `🔥/❄️/⚠️`, `/add` ou encaminhamento no privado) + fila de pico BRT sem depender de atrasos do GitHub Actions.

### Rota Alternativa Serverless — GitHub Actions + Neon (ou Turso)
1. Use o repositório privado no GitHub (`Anthorinco/promoradar-100x`).
2. Rode `python3 -m promoradar sync-secrets` para enviar `DATABASE_URL` e tokens ao GitHub Actions.
3. Os workflows `.github/workflows/promoradar-batch.yml` e `daily-digest.yml` já funcionam nativamente com `DATABASE_URL` do Neon. *(Obs.: no modo serverless não há long-polling 24/7 para `/buscar` e botões de voto ao vivo).*

### Rastreamento de Cliques Grátis (Cloudflare Workers)
- Publique `worker/click_tracker.js` com `npx wrangler deploy` (100.000 cliques/dia grátis).
- Configure `CLICK_TRACKER_BASE_URL=https://seu-worker.workers.dev`.
- Mede cliques por dia, marketplace e tópico sem quebrar deep links móveis para os apps oficiais.

---

## 4. Estratégia de Tráfego e Escala (Como Ganhar Dinheiro de Verdade)

1. **Funil Orgânico de Vídeos Curtos (TikTok + Reels + Shorts):**
   - Pegue as ofertas de **Score >= 85** que o próprio bot descobriu.
   - Grave vídeos de 15–30s mostrando o produto em uso ou o comparativo de preço real.
   - CTA único: *"Link com cupom e alerta de menor preço no nosso grupo do Telegram (link na bio)"*.
2. **Retenção 3x maior com Tópicos + Alertas:**
   - Usuários não saem do grupo por spam porque só entram nos tópicos que interessam e usam `/alerta` para compras planejadas.
3. **Otimização semanal via `/stats` + SubIDs:**
   - Acompanhe nos relatórios da Shopee (`subIds`) e AliExpress (`tracking_id`) quais tópicos e faixas de preço geram **comissão aprovada**, e ajuste `PROMORADAR_KEYWORDS` e `MIN_SCORE_TO_POST` para priorizar o que coloca dinheiro no bolso.
4. **Atenção Fiscal no Brasil:**
   - Comece no CPF declarando corretamente no IR/Carnê-Leão; ao escalar na Shopee, lembre-se de que para comissões extras de lojistas via PJ, **MEI geralmente não é aceito** — planeje abertura de ME com CNAE compatível antes de atingir volumes altos.
