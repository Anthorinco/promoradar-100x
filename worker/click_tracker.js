/**
 * PromoRadar 100x — Zero-cost Cloudflare Worker click tracker & safe deep-link redirector.
 * Free Tier: 100,000 req/day, < 1ms CPU per redirect, optional KV counters.
 */

const ALLOWED_DOMAINS = [
  "shopee.com.br",
  "shope.ee",
  "s.shopee.com.br",
  "aliexpress.com",
  "s.click.aliexpress.com",
  "amazon.com.br",
  "amzn.to",
  "mercadolivre.com",
  "mercadolivre.com.br",
  "meli.la",
  "lmdee.link",
  "compre.vc",
  "oferta.vc",
  "awin1.com",
  "shein.com",
  "temu.com",
];

function isAllowedTarget(rawUrl) {
  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    return null;
  }
  const host = parsed.hostname.toLowerCase();
  const ok = ALLOWED_DOMAINS.some(
    (domain) => host === domain || host.endsWith("." + domain)
  );
  return ok ? parsed.toString() : null;
}

async function incrementMetric(kv, key) {
  if (!kv) return;
  try {
    const current = Number((await kv.get(key)) || "0");
    await kv.put(key, String(current + 1));
  } catch {
    // Never delay or fail user redirect on analytics write failure
  }
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (url.pathname === "/health") {
      return Response.json({ ok: true, service: "promoradar-click-tracker" });
    }

    if (url.pathname === "/stats") {
      const auth = request.headers.get("Authorization") || "";
      if (!env.STATS_TOKEN || auth !== `Bearer ${env.STATS_TOKEN}`) {
        return Response.json({ error: "Unauthorized" }, { status: 401 });
      }
      if (!env.CLICKS_KV) {
        return Response.json({ ok: true, clicks: {}, note: "CLICKS_KV not bound" });
      }
      const list = await env.CLICKS_KV.list({ limit: 100 });
      const entries = {};
      for (const item of list.keys) {
        entries[item.name] = Number((await env.CLICKS_KV.get(item.name)) || "0");
      }
      return Response.json({ ok: true, clicks: entries });
    }

    if (url.pathname.startsWith("/go/")) {
      const targetRaw = url.searchParams.get("to") || "";
      const safeTarget = isAllowedTarget(targetRaw);
      if (!safeTarget) {
        return Response.json(
          { error: "Destino inválido ou fora da allowlist oficial de afiliados" },
          { status: 400 }
        );
      }

      const marketplace = (url.searchParams.get("m") || "unknown").replace(/[^a-z0-9_]/gi, "");
      const topic = (url.searchParams.get("c") || "general").replace(/[^a-z0-9_]/gi, "");
      const day = new Date().toISOString().slice(0, 10);

      if (env.CLICKS_KV) {
        ctx.waitUntil(
          Promise.all([
            incrementMetric(env.CLICKS_KV, `day:${day}:total`),
            incrementMetric(env.CLICKS_KV, `mkt:${marketplace}`),
            incrementMetric(env.CLICKS_KV, `topic:${topic}`),
          ])
        );
      }

      return Response.redirect(safeTarget, 302);
    }

    return Response.json({ service: "PromoRadar 100x Click Tracker", status: "ready" });
  },
};
