from __future__ import annotations

import unittest
from decimal import Decimal

from pricebot.models import Offer, ProductQuery
from pricebot.ports import PriceProvider
from pricebot.service import ComparisonService
from pricebot.errors import AccessRestricted


class FakeProvider(PriceProvider):
    def search(self, query: ProductQuery) -> list[Offer]:
        price = Decimal(self.settings["price"])
        return [Offer(self.name, query.id, query.name, price, "https://example.com/item")]


class BrokenProvider(PriceProvider):
    def search(self, query: ProductQuery) -> list[Offer]:
        raise RuntimeError("indisponível")


class RestrictedProvider(PriceProvider):
    def __init__(self, name="Bloqueada"):
        super().__init__(name)
        self.calls = 0

    def search(self, query: ProductQuery) -> list[Offer]:
        self.calls += 1
        raise AccessRestricted("CAPTCHA")


class ComparisonServiceTests(unittest.TestCase):
    def test_compares_by_total_price_and_isolates_failures(self) -> None:
        query = ProductQuery("p1", "Produto", "categoria", ("produto",))
        providers = [
            FakeProvider("Loja B", {"price": "12.00"}),
            BrokenProvider("Loja fora"),
            FakeProvider("Loja A", {"price": "10.00"}),
        ]
        result = ComparisonService(providers).compare([query])
        self.assertEqual([offer.provider for offer in result.offers], ["Loja A", "Loja B"])
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(result.failures[0].provider, "Loja fora")

    def test_access_restriction_stops_that_site_but_not_the_next(self) -> None:
        queries = [
            ProductQuery("p1", "Produto 1", "cat", ("produto 1",)),
            ProductQuery("p2", "Produto 2", "cat", ("produto 2",)),
        ]
        restricted = RestrictedProvider()
        healthy = FakeProvider("Saudável", {"price": "9.00"})
        result = ComparisonService([restricted, healthy]).compare(queries)
        self.assertEqual(restricted.calls, 1)
        self.assertEqual(len([item for item in result.offers if item.provider == "Saudável"]), 2)
        self.assertEqual(result.failures[0].kind, "access_restricted")


if __name__ == "__main__":
    unittest.main()
