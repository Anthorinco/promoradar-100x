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

### E. Mercado Livre, Shein e Temu (Adaptador Híbrido Sancionado)
- Essas plataformas **não liberam API pública de afiliados** para buscar catálogo e converter links em massa, e o Mercado Livre aplica bloqueios `403 PolicyAgent` contra scraping.
- Para não arriscar banimento da sua conta (e retenção de saldo), use o comando `/add` no privado ou tópico admin do bot:
  ```text
  /add https://www.mercadolivre.com.br/produto | Air Fryer Philco 5,5L | 219.00 | 449.00 | CASA20 | https://mercadolivre.com/sec/SEU_LINK
  ```
- O sistema valida histórico de 30 dias, calcula o score, limpa o texto e entrega prévia pronta para postar agora ou agendar no próximo horário de pico.

---

## 3. Hospedagem a R$ 0/mês (Duas Opções Reais)

### Rota 1 — Serverless Sem Cartão de Crédito (GitHub Actions + Turso)
1. Crie um **repositório privado** no GitHub (2.000 minutos/mês grátis).
2. Crie um banco gratuito no **Turso** (5 GB grátis em libSQL) e copie `TURSO_DATABASE_URL` e `TURSO_AUTH_TOKEN`.
3. Adicione suas chaves nos *Repository Secrets* do GitHub.
4. O workflow `.github/workflows/promoradar-batch.yml` já vem agendado em minutos quebrados (`17 11,14,17,20,23 * * *`) para escapar de congestionamentos de fila e roda sem `pip install` porque o código usa 100% stdlib Python.
   > *Nota:* esta rota cobre varredura + fila + envio de ofertas e alertas automáticos. Para comandos interativos em tempo real (`/buscar`, botões de voto e `/alerta`), use a Rota 2 abaixo.

### Rota 2 — Daemon 24/7 Grátis (Oracle Cloud Always Free)
1. Provisione uma VM na **Oracle Cloud Always Free** (até 2 OCPUs Ampere A1 / 12 GB RAM ou AMD Micro 1 GB RAM).
2. Suba com Docker (`cd deploy && docker compose up -d`) ou `systemd` (`deploy/promoradar.service`).
3. Roda bot interativo em tempo real + SQLite local + coleta periódica em um único processo leve (< 40 MB RAM).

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
