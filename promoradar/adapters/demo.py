"""Realistic multi-marketplace demo catalog and 30-day history seeder."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from promoradar.adapters.affiliate_networks import build_awin_deeplink, build_lomadee_deeplink
from promoradar.adapters.amazon import append_amazon_tag
from promoradar.adapters.base import BaseMarketplaceAdapter
from promoradar.config import AppConfig
from promoradar.db.repository import PromoRepository
from promoradar.engine.tax_br import estimate_remessa_conforme
from promoradar.models import Deal, Marketplace


class DemoCatalogAdapter(BaseMarketplaceAdapter):
    """Offline showcase catalog covering all marketplaces and anti-spam edge cases."""

    marketplace = Marketplace.OTHER

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def is_configured(self) -> bool:
        return True

    def fetch_deals(self, keywords: list[str], limit_per_keyword: int = 10) -> list[Deal]:
        usd_rate = self.config.usd_brl_rate
        icms = self.config.br_icms_rate

        ali_mouse_tax = estimate_remessa_conforme(24.50, usd_brl_rate=usd_rate, icms_rate=icms)
        ali_gpu_tax = estimate_remessa_conforme(145.00, usd_brl_rate=usd_rate, icms_rate=icms)
        ali_gan_tax = estimate_remessa_conforme(16.90, usd_brl_rate=usd_rate, icms_rate=icms)

        tag = self.config.amazon_partner_tag or "promoradar-20"
        lomadee_ch = self.config.lomadee_channel or "promoradar-demo"
        awin_pub = self.config.awin_publisher_id or "999999"

        return [
            Deal(
                marketplace=Marketplace.SHOPEE,
                external_id="shp_ssd_1tb",
                title="SSD NVMe Kingston NV3 1TB PCIe 4.0 M.2 Leitura 6000MB/s [SUPER OFERTA ENVIO IMEDIATO]",
                url="https://shopee.com.br/product/1001/9001",
                affiliate_url="https://shope.ee/demo-ssd-nv3-1tb",
                image_url="https://images.unsplash.com/photo-1597872200969-2b65d56bd16b?w=600",
                category="ssd nvme hardware",
                seller_name="TechBr Oficial",
                seller_rating=4.9,
                sales_count=1840,
                commission_rate=0.10,
                seller_extra_commission_rate=0.04,
                price_brl=269.90,
                original_price_brl=459.90,
                coupon_code="TECH40OFF",
                free_shipping=True,
            ),
            Deal(
                marketplace=Marketplace.MERCADO_LIVRE,
                external_id="ml_airfryer_5l",
                title="Fritadeira Elétrica Air Fryer Philco 5,5L Digital Inox 1800W",
                url="https://www.mercadolivre.com.br/air-fryer-philco-55l",
                affiliate_url="https://mercadolivre.com/sec/demoAirFryer55L",
                image_url="https://images.unsplash.com/photo-1626082927389-6cd097cdc6ec?w=600",
                category="air fryer cozinha",
                seller_name="Loja Oficial Philco ML",
                seller_rating=4.9,
                seller_reputation="green",
                sales_count=3200,
                commission_rate=0.12,
                price_brl=219.00,
                original_price_brl=449.00,
                coupon_code="CASA20",
                free_shipping=True,
                is_admin_curated=True,
            ),
            Deal(
                marketplace=Marketplace.ALIEXPRESS,
                external_id="ali_mouse_paw3395",
                title="Mouse Gamer Sem Fio Attack Shark X3 PAW3395 Tri-Mode 49g",
                url="https://pt.aliexpress.com/item/1005009991.html",
                affiliate_url="https://s.click.aliexpress.com/e/_demoMouseX3",
                image_url="https://images.unsplash.com/photo-1527814050087-3793815479db?w=600",
                category="mouse gamer setup",
                seller_name="Attack Shark Global",
                seller_rating=4.9,
                sales_count=5400,
                commission_rate=0.09,
                price_brl=ali_mouse_tax.price_brl,
                original_price_brl=245.00,
                free_shipping=True,
                is_international=True,
                price_usd=24.50,
                tax_estimate=ali_mouse_tax,
            ),
            Deal(
                marketplace=Marketplace.AMAZON,
                external_id="amz_echo_pop",
                title="Echo Pop Smart Speaker Alexa com Som Envolvente — Preto",
                url="https://www.amazon.com.br/dp/B09WNK39JN",
                affiliate_url=append_amazon_tag("https://www.amazon.com.br/dp/B09WNK39JN", tag),
                image_url="https://images.unsplash.com/photo-1543512214-318c7553f230?w=600",
                category="smart casa alexa",
                seller_name="Amazon.com.br",
                seller_rating=4.8,
                sales_count=9800,
                commission_rate=0.095,
                price_brl=189.00,
                original_price_brl=349.00,
                free_shipping=True,
            ),
            Deal(
                marketplace=Marketplace.SHOPEE,
                external_id="shp_skincare_kit",
                title="Sérum Facial Vitamina C 10% + Protetor Solar FPS 60 Kit Skincare",
                url="https://shopee.com.br/product/2002/8002",
                affiliate_url="https://shope.ee/demo-skincare-kit",
                image_url="https://images.unsplash.com/photo-1556228720-195a672e8a03?w=600",
                category="skincare beleza",
                seller_name="DermStore Brasil",
                seller_rating=4.9,
                sales_count=2100,
                commission_rate=0.18,
                seller_extra_commission_rate=0.08,
                price_brl=59.90,
                original_price_brl=119.90,
                coupon_code="BELEZA15",
                free_shipping=True,
            ),
            Deal(
                marketplace=Marketplace.LOMADEE,
                external_id="lom_cafeteira_magalu",
                title="Cafeteira Expresso Oster PrimaLatte II Inox 19 Bar",
                url="https://www.magazineluiza.com.br/cafeteira-oster-primalatte/p/12345/",
                affiliate_url=build_lomadee_deeplink(
                    lomadee_ch,
                    "https://www.magazineluiza.com.br/cafeteira-oster-primalatte/p/12345/",
                    sub_id="casa",
                ),
                image_url="https://images.unsplash.com/photo-1517668808822-9ebb02f2a0e6?w=600",
                category="cafeteira cozinha casa",
                seller_name="Magalu",
                seller_rating=4.8,
                sales_count=620,
                commission_rate=0.07,
                price_brl=749.00,
                original_price_brl=1299.00,
                free_shipping=True,
            ),
            Deal(
                marketplace=Marketplace.AWIN,
                external_id="awn_headset_kabum",
                title="Headset Gamer HyperX Cloud Stinger 2 Drivers 50mm",
                url="https://www.kabum.com.br/produto/390123/headset-hyperx",
                affiliate_url=build_awin_deeplink(
                    "17729",
                    awin_pub,
                    "https://www.kabum.com.br/produto/390123/headset-hyperx",
                    clickref="tech",
                ),
                image_url="https://images.unsplash.com/photo-1583394838336-acd977736f90?w=600",
                category="headset gamer tech",
                seller_name="KaBuM!",
                seller_rating=4.8,
                sales_count=890,
                commission_rate=0.06,
                price_brl=169.90,
                original_price_brl=299.90,
                coupon_code="KABUM10",
            ),
            Deal(
                marketplace=Marketplace.ALIEXPRESS,
                external_id="ali_gan_65w",
                title="Carregador GaN Baseus 65W 3 Portas USB-C Carga Rápida Notebook e Celular",
                url="https://pt.aliexpress.com/item/1005007771.html",
                affiliate_url="https://s.click.aliexpress.com/e/_demoBaseus65W",
                image_url="https://images.unsplash.com/photo-1583863788434-e58a36330cf0?w=600",
                category="carregador gan usb-c",
                seller_name="Baseus Official Store",
                seller_rating=4.9,
                sales_count=12400,
                commission_rate=0.09,
                price_brl=ali_gan_tax.price_brl,
                original_price_brl=180.00,
                free_shipping=True,
                is_international=True,
                price_usd=16.90,
                tax_estimate=ali_gan_tax,
            ),
            Deal(
                marketplace=Marketplace.SHOPEE,
                external_id="shp_garrafa_ate50",
                title="Garrafa Térmica Aço Inox Parede Dupla 950ml Conserva Gelado 24h",
                url="https://shopee.com.br/product/3003/7003",
                affiliate_url="https://shope.ee/demo-garrafa-950ml",
                image_url="https://images.unsplash.com/photo-1602143407151-7111542de6e8?w=600",
                category="garrafa termica cozinha",
                seller_name="Casa Prática BR",
                seller_rating=4.8,
                sales_count=4100,
                commission_rate=0.12,
                seller_extra_commission_rate=0.05,
                price_brl=38.90,
                original_price_brl=79.90,
                free_shipping=True,
            ),
            Deal(
                marketplace=Marketplace.SHEIN,
                external_id="shn_jaqueta_puffer",
                title="Jaqueta Puffer Corta-Vento Forrada Estoque Nacional Brasil",
                url="https://br.shein.com/demo-jaqueta-puffer-p-5511.html",
                affiliate_url="https://api-shein.shein.com/h5/sharejump/appredirect?demo=5511",
                image_url="https://images.unsplash.com/photo-1591047139829-d91aecb6caea?w=600",
                category="moda jaqueta",
                seller_name="Shein Nacional",
                seller_rating=4.8,
                sales_count=980,
                commission_rate=0.16,
                price_brl=99.90,
                original_price_brl=179.90,
                coupon_code="MODABR15",
                free_shipping=True,
                is_admin_curated=True,
            ),
            # --- INTENTIONAL REJECTIONS TO PROVE ANTI-SPAM FILTERS ---
            Deal(
                marketplace=Marketplace.SHOPEE,
                external_id="shp_fake_discount_watch",
                title="Smartwatch Genérico Metade do Dobro Pro Max Ultra",
                url="https://shopee.com.br/product/999/111",
                affiliate_url="https://shope.ee/demo-fake",
                category="smartwatch",
                seller_name="Loja Inflada",
                seller_rating=4.7,
                sales_count=320,
                commission_rate=0.08,
                price_brl=149.90,
                original_price_brl=399.90,  # Claims 62% off, but 30d avg is R$ 145!
            ),
            Deal(
                marketplace=Marketplace.ALIEXPRESS,
                external_id="ali_expensive_above50",
                title="Mini PC Importado US$ 145 Acima da Faixa Isenta",
                url="https://pt.aliexpress.com/item/1005008882.html",
                affiliate_url="https://s.click.aliexpress.com/e/_demoMiniPC",
                category="pc hardware",
                seller_name="Global Hardware",
                seller_rating=4.7,
                sales_count=240,
                commission_rate=0.07,
                price_brl=ali_gpu_tax.price_brl,
                original_price_brl=1050.00,
                is_international=True,
                price_usd=145.00,
                tax_estimate=ali_gpu_tax,
            ),
            Deal(
                marketplace=Marketplace.SHOPEE,
                external_id="shp_low_rating_cable",
                title="Cabo USB Baratinho Nota Ruim",
                url="https://shopee.com.br/product/888/222",
                affiliate_url="https://shope.ee/demo-bad-cable",
                category="cabo usb",
                seller_name="Loja Ruim",
                seller_rating=3.6,
                sales_count=55,
                commission_rate=0.05,
                price_brl=12.90,
                original_price_brl=29.90,
            ),
            Deal(
                marketplace=Marketplace.MERCADO_LIVRE,
                external_id="ml_red_rep_seller",
                title="Fone TWS Vendedor Reputação Vermelha",
                url="https://www.mercadolivre.com.br/fone-reputacao-vermelha",
                affiliate_url="https://mercadolivre.com/sec/demoRed",
                category="fone",
                seller_name="Vendedor Vermelho",
                seller_rating=4.5,
                seller_reputation="red",
                sales_count=120,
                commission_rate=0.08,
                price_brl=79.90,
                original_price_brl=159.90,
                is_admin_curated=True,
            ),
        ]

    def build_affiliate_link(self, url: str, sub_id: str | None = None) -> str:
        return url


def seed_demo_history(repo: PromoRepository, config: AppConfig) -> None:
    """Populate realistic 30-day price history and sample user alerts for demo runs."""
    now = datetime.now(timezone.utc)
    history_points: list[tuple[Marketplace, str, str, float, float]] = [
        # (marketplace, external_id, title, historical_price_high, historical_price_mid)
        (Marketplace.SHOPEE, "shp_ssd_1tb", "SSD NVMe Kingston NV3 1TB", 439.00, 399.00),
        (Marketplace.MERCADO_LIVRE, "ml_airfryer_5l", "Air Fryer Philco 5,5L", 419.00, 389.00),
        (Marketplace.ALIEXPRESS, "ali_mouse_paw3395", "Mouse Attack Shark X3", 235.00, 219.00),
        (Marketplace.AMAZON, "amz_echo_pop", "Echo Pop Alexa", 329.00, 299.00),
        (Marketplace.SHOPEE, "shp_skincare_kit", "Kit Skincare Vitamina C", 109.00, 99.00),
        (Marketplace.LOMADEE, "lom_cafeteira_magalu", "Cafeteira Oster PrimaLatte", 1199.00, 1089.00),
        (Marketplace.AWIN, "awn_headset_kabum", "Headset HyperX Stinger 2", 279.00, 259.00),
        (Marketplace.ALIEXPRESS, "ali_gan_65w", "Carregador GaN Baseus 65W", 165.00, 152.00),
        (Marketplace.SHOPEE, "shp_garrafa_ate50", "Garrafa Térmica 950ml", 69.90, 62.90),
        # Fake discount item was actually R$ 145 on average in the last 30d!
        (Marketplace.SHOPEE, "shp_fake_discount_watch", "Smartwatch Metade do Dobro", 142.00, 148.00),
    ]

    for mkt, ext_id, title, p1, p2 in history_points:
        for days_ago, price in ((25, p1), (15, p2), (7, (p1 + p2) / 2.0)):
            ts = (now - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
            deal = Deal(
                marketplace=mkt,
                external_id=ext_id,
                title=title,
                url="https://example.com",
                price_brl=round(price, 2),
            )
            repo.upsert_product_and_record_price(deal, recorded_at=ts)

    # Seed sample alerts if none exist yet
    if not repo.list_user_alerts(10001):
        repo.add_user_alert(
            user_id=10001,
            username="joao_tech",
            keyword="ssd nvme",
            max_price_brl=300.0,
        )
        repo.add_user_alert(
            user_id=10002,
            username="maria_casa",
            keyword="air fryer",
            max_price_brl=250.0,
        )
