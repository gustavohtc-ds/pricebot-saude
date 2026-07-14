from __future__ import annotations

import argparse
import unittest
from decimal import Decimal

from pricebot.cli import category_offer_matches, product_payload_from_args, products_from_args, site_payload_from_args
from pricebot.models import Offer


class CliTests(unittest.TestCase):
    def test_builds_single_ad_hoc_product_from_item_field(self) -> None:
        args = argparse.Namespace(
            item="Máscara cirúrgica tripla SSPlus",
            category="proteção",
            brand="SSPlus",
            code="DC26643",
            sku=None,
            ean=None,
            package="Caixa com 50 unidades",
            model=None,
            products="config/products.json",
            only_product=None,
            terms=None,
        )

        products = products_from_args(args)

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0].id, "item-avulso")
        self.assertEqual(products[0].name, "Máscara cirúrgica tripla SSPlus")
        self.assertEqual(products[0].brand, "SSPlus")
        self.assertEqual(products[0].code, "DC26643")
        self.assertEqual(products[0].terms, ("Máscara cirúrgica tripla SSPlus",))

    def test_builds_payloads_for_future_registrations(self) -> None:
        args = argparse.Namespace(
            product_id="mascara-ssplus",
            item="Máscara cirúrgica tripla SSPlus",
            category="proteção",
            brand="SSPlus",
            code=None,
            sku=None,
            ean=None,
            package="Caixa com 50 unidades",
            model=None,
            terms="máscara tripla, máscara descartável ssplus",
            site_id="loja-auto",
            site_name="Loja Auto",
            site_url="https://example.com",
            site_adapter="scrapers.auto:AutoDiscoveryAdapter",
            site_integration="structured_data",
            site_status="active",
            api_allowed=False,
        )

        product = product_payload_from_args(args)
        site = site_payload_from_args(args)

        self.assertEqual(product["id"], "mascara-ssplus")
        self.assertEqual(product["terms"], ["máscara tripla", "máscara descartável ssplus"])
        self.assertEqual(site["adapter"], "scrapers.auto:AutoDiscoveryAdapter")
        self.assertEqual(site["url"], "https://example.com/")
        self.assertEqual(site["settings"]["methods"], ["structured_data", "html"])

    def test_category_offer_filter_keeps_disposable_masks(self) -> None:
        offer = Offer("Loja", "mascaras", "Máscara Cirúrgica Descartável Tripla", Decimal("10"), "https://item")
        pff2 = Offer("Loja", "mascaras", "Máscara Respirador Facial PFF2", Decimal("10"), "https://pff2")

        self.assertTrue(category_offer_matches("mascara", offer))
        self.assertTrue(category_offer_matches("mascara", pff2))

    def test_category_offer_filter_removes_cosmetic_or_face_shield_results(self) -> None:
        cosmetic = Offer("Loja", "mascaras", "Máscara Capilar Siage 250g", Decimal("10"), "https://cosmetic")
        shield = Offer("Loja", "mascaras", "Protetor Facial ProFace com Lupa", Decimal("10"), "https://shield")

        self.assertFalse(category_offer_matches("mascara", cosmetic))
        self.assertFalse(category_offer_matches("mascara", shield))
        self.assertFalse(category_offer_matches("descartaveis>mascara", cosmetic))

    def test_category_offer_filter_removes_web_manifest_false_positive(self) -> None:
        manifest = Offer(
            "Loja",
            "mascaras",
            "Máscara Descartável Tripla",
            Decimal("10"),
            "https://loja.test/manifest.json",
        )

        self.assertFalse(category_offer_matches("mascara", manifest))


if __name__ == "__main__":
    unittest.main()
