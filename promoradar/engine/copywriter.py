"""Deal title cleaner and free-tier AI copywriter (Groq -> Gemini -> deterministic fallback)."""

from __future__ import annotations

import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from promoradar.config import AppConfig
from promoradar.models import ScoredDeal

_NOISE_PATTERNS = [
    r"\[[^\]]*\]",
    r"\((?:oferta|promoção|promocao|original|envio imediato|pronta entrega)[^)]*\)",
    r"\b(?:super oferta|mega promoção|envio imediato|pronta entrega|queima de estoque)\b",
]


def clean_marketplace_title(raw_title: str, max_len: int = 86) -> str:
    """Strip SEO keyword stuffing and shouting caps from marketplace titles."""
    text = raw_title.strip()
    for pat in _NOISE_PATTERNS:
        text = re.sub(pat, " ", text, flags=re.IGNORECASE)
    text = re.sub(r"[!|]{2,}", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -–|,.")

    # Normalize ALL CAPS words > 4 chars while keeping short acronyms (SSD, TWS, USB, RGB)
    words: list[str] = []
    seen_lower: set[str] = set()
    for token in text.split():
        lower = token.lower()
        if lower in seen_lower and len(lower) > 3:
            continue
        seen_lower.add(lower)
        if token.isupper() and len(token) > 4 and token.isalpha():
            words.append(token.capitalize())
        else:
            words.append(token)
    cleaned = " ".join(words)

    if len(cleaned) <= max_len:
        return cleaned
    clipped = cleaned[: max_len - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    return f"{clipped}…"


class AICopywriter:
    """Generates crisp Portuguese deal copy with zero mandatory external dependencies."""

    def __init__(self, config: AppConfig, timeout: float = 8.0) -> None:
        self.config = config
        self.timeout = timeout

    def generate_copy(self, scored: ScoredDeal) -> tuple[str, str]:
        """Return (clean_headline, persuasive_hook) via Groq, Gemini, or deterministic fallback."""
        fallback_headline = clean_marketplace_title(scored.deal.title)
        fallback_hook = self._deterministic_hook(scored)

        prompt = self._build_prompt(scored, fallback_headline)

        if self.config.groq_api_key:
            result = self._try_groq(prompt)
            if result:
                return result

        if self.config.gemini_api_key:
            result = self._try_gemini(prompt)
            if result:
                return result

        return fallback_headline, fallback_hook

    @staticmethod
    def _deterministic_hook(scored: ScoredDeal) -> str:
        deal = scored.deal
        bd = scored.breakdown
        if bd.is_historical_low:
            base = "Menor preço registrado no nosso histórico de 30 dias"
        elif bd.real_drop_pct >= 25.0:
            base = f"Queda real de {bd.real_drop_pct:.0f}% em relação à média recente"
        elif deal.coupon_code:
            base = f"Use o cupom {deal.coupon_code} antes que o lote acabe"
        elif deal.is_international and deal.tax_estimate and deal.tax_estimate.is_under_50_usd:
            base = "Abaixo de US$ 50: isento de Imposto de Importação (só ICMS)"
        else:
            base = f"Alta aprovação ({deal.seller_rating or 4.8:.1f}★) e ótimo custo-benefício"

        if deal.free_shipping and "frete" not in base.lower():
            return f"{base} • Frete grátis disponível"
        return base

    @staticmethod
    def _build_prompt(scored: ScoredDeal, clean_title: str) -> str:
        deal = scored.deal
        bd = scored.breakdown
        return (
            "Você é editor de um canal brasileiro de promoções no Telegram.\n"
            "Reescreva em português natural, direto e sem exagero mentiroso.\n"
            "Responda APENAS JSON válido no formato {\"headline\":\"...\",\"hook\":\"...\"}.\n"
            "Regras: headline <= 80 chars sem caps lock; hook <= 110 chars focado em benefício/economia real.\n"
            f"Dados: loja={deal.marketplace.display_name}, titulo={clean_title}, "
            f"preco=R${deal.effective_total_brl:.2f}, queda_real={bd.real_drop_pct:.1f}%, "
            f"menor_historico={bd.is_historical_low}, cupom={deal.coupon_code or 'nenhum'}, "
            f"frete_gratis={deal.free_shipping}."
        )

    def _try_groq(self, prompt: str) -> tuple[str, str] | None:
        url = "https://api.groq.com/openai/v1/chat/completions"
        body = {
            "model": self.config.groq_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "max_tokens": 160,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.config.groq_api_key}",
        }
        try:
            req = Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
            with urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = data["choices"][0]["message"]["content"]
            return self._parse_json_copy(text)
        except (HTTPError, URLError, KeyError, IndexError, ValueError, TimeoutError):
            return None

    def _try_gemini(self, prompt: str) -> tuple[str, str] | None:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.config.gemini_model}:generateContent?key={self.config.gemini_api_key}"
        )
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 160},
        }
        headers = {"Content-Type": "application/json"}
        try:
            req = Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
            with urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return self._parse_json_copy(text)
        except (HTTPError, URLError, KeyError, IndexError, ValueError, TimeoutError):
            return None

    @staticmethod
    def _parse_json_copy(raw_text: str) -> tuple[str, str] | None:
        match = re.search(r"\{.*\}", raw_text, flags=re.DOTALL)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
        except ValueError:
            return None
        headline = str(parsed.get("headline", "")).strip()
        hook = str(parsed.get("hook", "")).strip()
        if not headline or not hook:
            return None
        return clean_marketplace_title(headline, max_len=86), hook[:120]
