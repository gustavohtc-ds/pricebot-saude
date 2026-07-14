from __future__ import annotations

import unittest
from decimal import Decimal

from pricebot.matching import MatchClassification, classify_offer
from pricebot.models import Offer, ProductQuery


class MatchingTests(unittest.TestCase):
    def query(self) -> ProductQuery:
        return ProductQuery(
            "p1", "Luva nitrílica M", "descartáveis", ("luva nitrílica M",),
            brand="Marca X", ean="789123", package="Caixa 100 unidades", model="NX",
            attributes={"tamanho": "M", "material": "nitrilo"},
        )

    def offer(self, **changes) -> Offer:
        values = {
            "provider": "Loja", "query_id": "p1", "title": "Luva nitrílica M",
            "price": Decimal("30"), "url": "https://example.com/p",
            "brand": "Marca X", "ean": "789123", "package": "Caixa 100 unidades",
            "model": "NX", "specifications": {"tamanho": "M", "material": "nitrilo"},
        }
        values.update(changes)
        return Offer(**values)

    def test_exact_requires_identifiers_and_consistent_details(self) -> None:
        result = classify_offer(self.query(), self.offer())
        self.assertEqual(result.classification, MatchClassification.EXACT)

    def test_conflicting_ean_is_never_identical(self) -> None:
        result = classify_offer(self.query(), self.offer(ean="000999"))
        self.assertEqual(result.classification, MatchClassification.SIMILAR)
        self.assertIn("divergência: EAN", result.reasons)

    def test_different_package_is_similar_not_identical(self) -> None:
        result = classify_offer(self.query(), self.offer(package="Caixa 50 unidades"))
        self.assertEqual(result.classification, MatchClassification.SIMILAR)
        self.assertTrue(any("embalagem" in reason for reason in result.reasons))

    def test_probable_without_identifier_needs_multiple_consistent_fields(self) -> None:
        query = ProductQuery("p2", "Máscara tripla", "proteção", ("máscara tripla",),
                             brand="Marca Y", package="Caixa 50 unidades")
        offer = Offer("Loja", "p2", "Máscara tripla", Decimal("12"), "https://example.com/m",
                      brand="Marca Y", package="Caixa 50 unidades")
        self.assertEqual(classify_offer(query, offer).classification, MatchClassification.PROBABLE)

    def test_unrelated_offer_is_not_found(self) -> None:
        result = classify_offer(self.query(), self.offer(title="Cadeira odontológica", ean=None,
                                                         brand=None, package=None, model=None,
                                                         specifications={}))
        self.assertEqual(result.classification, MatchClassification.NOT_FOUND)

    def test_accepts_variations_with_primary_product_word(self) -> None:
        query = ProductQuery("p3", "mascara descartavel", "descartaveis>mascara", ("mascara",))
        offer = Offer(
            "Surya Dental",
            "p3",
            "Mascara com Elastico Tripla com 50un - Fava",
            Decimal("20.99"),
            "https://example.com/mascara",
        )
        result = classify_offer(query, offer)
        self.assertEqual(result.classification, MatchClassification.SIMILAR)

    def test_rejects_variations_without_primary_product_word(self) -> None:
        query = ProductQuery("p3", "mascara descartavel", "descartaveis>mascara", ("mascara",))
        offer = Offer(
            "Surya Dental",
            "p3",
            "Sugador Plastico Descartavel Colorido 40un Max Clean - SSplus",
            Decimal("8.99"),
            "https://example.com/sugador",
        )
        result = classify_offer(query, offer)
        self.assertEqual(result.classification, MatchClassification.NOT_FOUND)

    def test_rejects_facial_mask_for_disposable_mask_query(self) -> None:
        query = ProductQuery("p3", "mascara descartavel", "descartaveis>mascara", ("mascara",))
        offer = Offer(
            "Surya Dental",
            "p3",
            "Mascara Facial Petit - Morelli",
            Decimal("56.50"),
            "https://example.com/facial",
        )
        result = classify_offer(query, offer)
        self.assertEqual(result.classification, MatchClassification.NOT_FOUND)
