"""Automatic deal routing into Telegram supergroup forum topics."""

from __future__ import annotations

from promoradar.models import Deal, Marketplace, TopicKey

_TECH_KEYWORDS = {
    "ssd", "nvme", "mouse", "teclado", "fone", "headset", "earbuds", "tws",
    "monitor", "notebook", "rtx", "gpu", "cpu", "processador", "placa", "gamer",
    "smartwatch", "celular", "smartphone", "carregador", "gan", "usb-c", "powerbank",
    "microfone", "webcam", "roteador", "wifi", "pendrive", "hdmi", "alexa", "kindle",
    "echo", "fire tv", "tablet", "console", "controle", "xbox", "playstation",
    "nintendo", "switch", "ps5", "steam", "jogo", "game", "galaxy", "iphone",
    "tv", "buds", "airpods", "ipad",
}

_CASA_KEYWORDS = {
    "air fryer", "airfryer", "fritadeira", "cafeteira", "aspirador", "robo",
    "panela", "cozinha", "garrafa", "termica", "organizador", "lampada", "smart",
    "tomada", "parafusadeira", "furadeira", "ferramenta", "lençol", "lencol",
    "travesseiro", "ventilador", "umidificador", "liquidificador", "mop", "cadeira",
    "mesa", "casa", "banheiro", "torneira", "chuveiro",
}

_BELEZA_KEYWORDS = {
    "skincare", "protetor solar", "hidratante", "serum", "shampoo", "perfume",
    "maquiagem", "batom", "creme", "secador", "chapinha", "escova", "barbeador",
    "tenis", "tênis", "camiseta", "jaqueta", "moletom", "vestido", "bolsa",
    "mochila", "moda", "beleza", "vitamina", "whey", "creatina", "suplemento",
}


def classify_topic(deal: Deal, real_drop_pct: float = 0.0) -> TopicKey:
    """Classify a deal into the best matching Telegram forum topic."""
    if real_drop_pct >= 35.0:
        return TopicKey.FLASH

    if deal.topic_hint is not None:
        return deal.topic_hint

    if deal.is_international or deal.marketplace == Marketplace.ALIEXPRESS:
        return TopicKey.IMPORTADOS

    if deal.effective_total_brl <= 50.0:
        return TopicKey.ATE50

    haystack = f"{deal.title} {deal.category}".lower()
    tech_hits = sum(1 for kw in _TECH_KEYWORDS if kw in haystack)
    casa_hits = sum(1 for kw in _CASA_KEYWORDS if kw in haystack)
    beleza_hits = sum(1 for kw in _BELEZA_KEYWORDS if kw in haystack)

    best_score = max(tech_hits, casa_hits, beleza_hits)
    if best_score > 0:
        if tech_hits == best_score:
            return TopicKey.TECH
        if casa_hits == best_score:
            return TopicKey.CASA
        return TopicKey.BELEZA

    if deal.coupon_code:
        return TopicKey.CUPONS

    return TopicKey.CUPONS
