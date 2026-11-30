# ⚡ Kit de Criação de Contas e Conteúdo — PromoRadar 100x

Tudo o que você precisa **só copiar, colar e criar** no dia em que for ativar as contas. O código, o repositório privado no GitHub, os workflows protegidos e o script de ativação automática já estão 100% prontos.

---

## Parte 1 — Checklist Rápido de Contas (Ordem Recomendada)

| Ordem | O que fazer | Tempo | Link / Onde | O que copiar para o `.env` |
| :---: | :--- | :---: | :--- | :--- |
| **1** | Criar Bot no Telegram *(feito!)* | 2 min | `@BotFather` no Telegram | `TELEGRAM_BOT_TOKEN` |
| **2** | Supergrupo com Tópicos + Bot Admin *(feito!)* | 2 min | App do Telegram (mande `"oi"` lá) | *(Nada! O `discover-chat` detecta sozinho)* |
| **3** | Copiar connection string do seu **Neon** *(você já tem!)* | 1 min | [console.neon.tech](https://console.neon.tech) | `DATABASE_URL` |
| **4** | Gerar API Key do **Gemini** *(usando sua conta AI Pro / AI Studio)* | 1 min | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) | `GEMINI_API_KEY` |
| **5** | Subir 24/7 na sua **VPS Oracle** *(você já tem!)* | 2 min | `sudo bash deploy/install_oracle_vps.sh` | *(Roda `python3 -m promoradar bot` em systemd)* |
| **6** | Cadastrar-se na **Shopee Afiliados** e solicitar acesso à API | 5 min | [affiliate.shopee.com.br](https://affiliate.shopee.com.br) | `SHOPEE_APP_ID`, `SHOPEE_APP_SECRET` |
| **7** | Cadastrar-se no **AliExpress Portals** e criar App | 5 min | [portals.aliexpress.com](https://portals.aliexpress.com) | `ALIEXPRESS_APP_KEY`, `ALIEXPRESS_APP_SECRET`, `ALIEXPRESS_TRACKING_ID` |
| **8** | *(Opcional)* Cadastrar-se na **Lomadee / Awin / Amazon** | 5 min | [lomadee.com.br](https://www.lomadee.com.br) / [associados.amazon.com.br](https://associados.amazon.com.br) | `LOMADEE_CHANNEL` / `AWIN_PUBLISHER_ID` / `AMAZON_PARTNER_TAG` |

---

## Parte 2 — Textos Prontos para Copiar e Colar no Telegram

### A. No `@BotFather`
1. Envie `/newbot`
2. **Nome sugerido:** `PromoRadar 100x`
3. **Username sugerido:** `PromoRadarOfertasBRBot` *(ou qualquer variação disponível terminada em `Bot`)*
4. Envie `/setdescription` e cole:
```text
🤖 Radar automático de promoções reais (Shopee, AliExpress c/ Remessa Conforme, Amazon, Mercado Livre e mais).
✅ Sem desconto maquiado (histórico de 30 dias)
🔔 Alertas pessoais grátis no privado (/alerta)
```
5. Envie `/setabouttext` e cole:
```text
PromoRadar 100x — Curadoria inteligente anti-"metade do dobro" e alertas de preço em tempo real.
```
6. Envie `/setcommands` e cole exatamente este bloco:
```text
start - Como funciona o grupo e alertas
buscar - Buscar ofertas ativas por termo
alerta - Criar alerta pessoal (ex: /alerta ssd 280)
meus_alertas - Listar seus alertas ativos
remover_alerta - Desativar um alerta pelo ID
top - Top 5 ofertas mais quentes das últimas 24h
setup_grupo - [Admin] Criar os 7 tópicos do fórum
add - [Admin] Cadastrar oferta híbrida (ML, Shein, etc.)
rodar - [Admin] Executar varredura agora
resumo - [Admin] Publicar Top 5 do dia
stats - [Admin] Métricas do sistema
```

### B. Configuração do Supergrupo no Telegram
1. Crie um **Novo Grupo** no Telegram → adicione 1 amigo (ou seu bot já na criação/logo depois) → acesse **Editar Grupo → Tópicos (Topics) → Ativar**.
2. Em **Tipo de Grupo**, deixe **Público** (para ganhar link curto `t.me/seu_grupo`) ou Privado se quiser filtrar entrada.
3. Em **Administradores**, adicione seu bot e marque:
   - `Gerenciar Tópicos` ✅
   - `Enviar Mensagens` ✅
   - `Fixar Mensagens` ✅
4. **Nome do Grupo:** `🚀 PromoRadar 100x | Achados & Preço Baixo`
5. **Descrição do Grupo:**
```text
🔥 Apenas promoções validadas por histórico de 30 dias (zero "metade do dobro").
📂 Escolha seus tópicos favoritos: Tech, Casa, Até R$ 50, Importados (c/ cálculo de ICMS) e Relâmpago!
🔔 Quer alerta no privado? Mande /alerta produto valor para @SEU_BOT
```
6. **Importante:** mande um `"oi"` dentro do grupo depois de adicionar o bot (para o `discover-chat` detectar o `chat_id` e seu `user_id` automaticamente).

---

## Parte 3 — Textos Prontos para Aprovação na Shopee e AliExpress

Quando o formulário da **Shopee Afiliados** ou do **AliExpress Portals** pedir a descrição da sua mídia / projeto:

```text
Canal e comunidade de curadoria de ofertas e comparação de preços no Telegram (PromoRadar 100x), segmentada por categorias (Tecnologia, Casa & Cozinha, Achados até R$ 50 e Importados com cálculo transparente de tributação), alimentada por tráfego orgânico de vídeos curtos (Instagram Reels, TikTok e YouTube Shorts). O bot utiliza exclusivamente a API oficial de afiliados para consulta de produtos, verificação de variação de preço e geração de links rastreáveis com subIds.
```

---

## Parte 4 — Roteiros Prontos de Tráfego Orgânico (Reels / TikTok / Shorts)

### Roteiro 1 — "Teste do Preço Real" (15–25s)
- **Gancho (0–3s):** *"Para de cair em promoção falsa de metade do dobro na Shopee e no AliExpress."*
- **Meio (3–15s):** *(Mostre o card gerado pelo bot no Telegram com o histórico de 30 dias e cálculo de imposto)* *"Eu coloquei um robô para monitorar o histórico de preço dos últimos 30 dias e calcular até o ICMS antes de postar. Hoje ele achou [NOME DO PRODUTO] por R$ [PREÇO] — menor preço real do mês."*
- **CTA (15–20s):** *"O link verificado e o comando pra criar alerta grátis do produto que você quer estão no grupo do Telegram na bio."*

### Roteiro 2 — "Achadinhos até R$ 50 / Isento de II" (20s)
- **Gancho (0–3s):** *"3 achados reais abaixo de R$ 50 que não pagam Imposto de Importação federal."*
- **Meio (3–16s):** *(Mostre 3 itens do tópico `🪙 Achadinhos até R$ 50` ou `✈️ Importados`)*
- **CTA (16–20s):** *"Todos os links e cupons ficam salvos por categoria lá no nosso grupo do Telegram na bio."*

### Roteiro 3 — Convite para Grupos de WhatsApp (Ponte)
```text
Galera, criei um grupo no Telegram organizado por Tópicos onde um robô filtra promoções REAIS (bloqueia preço inflado, calcula imposto do AliExpress e avisa no privado quando o produto que você quer baixa de preço):
👉 https://t.me/SEU_GRUPO_AQUI
```

---

## Parte 5 — Ativação em 1 Comando (Quando Você Colar os Tokens)

Depois de preencher o `.env` local (ou me passar os tokens aqui pelo campo seguro do T3):

```bash
# 1. Diagnóstico completo
python3 -m promoradar doctor

# 2. Ativação One-Click: descobre chat_id/admin_id, cria banco, cria os 7 tópicos e sobe Secrets no GitHub
python3 -m promoradar go-live
```
