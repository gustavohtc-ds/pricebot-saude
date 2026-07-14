from __future__ import annotations

import json
import unittest
from decimal import Decimal
from pathlib import Path
from urllib.error import URLError

from pricebot.adapters import PrioritizedSiteAdapter
from pricebot.models import Offer, ProductQuery
from pricebot.parsing import (
    calculate_unit_price,
    extract_jsonld_offers,
    package_quantity,
    parse_brl_price,
)
from pricebot.service import ComparisonService


FIXTURES = Path(__file__).with_name("fixtures")


class SimulatedResponse:
    def __init__(self, text: str) -> None:
        self._text = text

    def text(self) -> str:
        return self._text


class SimulatedHttpClient:
    def __init__(self, responses) -> None:
        self.responses = list(responses)
        self.calls = 0

    def get(self, url: str, accept: str = "application/json,text/html") -> SimulatedResponse:
        response = self.responses[self.calls]
        self.calls += 1
        if isinstance(response, Exception):
            raise response
        return SimulatedResponse(response)


class SimulatedJsonLdAdapter(PrioritizedSiteAdapter):
    def search_structured_data(self, query):
        response = self.http.get(self.settings["url"])
        return extract_jsonld_offers(response.text(), self.name, query.id, self.settings["url"])


class SimulatedApiAdapter(PrioritizedSiteAdapter):
    def search_api(self, query):
        payload = json.loads(self.http.get(self.settings["url"]).text())
        offers = []
        for item in payload["items"]:
            cash = parse_brl_price(item["cash_price"])
            package = item.get("package")
            offers.append(Offer(
                self.name, query.id, item["name"], cash, item["url"],
                cash_price=cash,
                installment_price=parse_brl_price(item["installment_price"]),
                installment_details=item.get("installment_details"),
                discount_condition=item.get("discount_condition"),
                package=package,
                unit_price=calculate_unit_price(cash, package),
                stock=item.get("stock"),
                shipping=parse_brl_price(item["shipping"]) if item.get("shipping") else None,
            ))
        return offers


class ParsingTests(unittest.TestCase):
    def read(self, name: str) -> str:
        return (FIXTURES / name).read_text(encoding="utf-8")

    def test_brazilian_prices_without_float_rounding(self) -> None:
        self.assertEqual(parse_brl_price("R$ 1.234,56"), Decimal("1234.56"))
        self.assertEqual(parse_brl_price("19,90"), Decimal("19.90"))
        self.assertEqual(parse_brl_price(24.9), Decimal("24.9"))

    def test_package_quantity_and_unit_price(self) -> None:
        self.assertEqual(package_quantity("Caixa com 100 unidades"), 100)
        self.assertEqual(calculate_unit_price(Decimal("24.90"), "Caixa com 100 unidades"),
                         Decimal("0.25"))
        self.assertIsNone(calculate_unit_price(Decimal("24.90"), "embalagem não informada"))

    def test_extracts_available_structured_offer(self) -> None:
        offers = extract_jsonld_offers(self.read("product_page.html"), "Loja", "p1",
                                       "https://example.test/busca")
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].price, Decimal("1234.56"))
        self.assertEqual(offers[0].unit_price, Decimal("12.35"))
        self.assertEqual(offers[0].ean, "7891234567890")
        self.assertTrue(offers[0].available)

    def test_jsonld_extracts_installment_discount_and_package_from_description(self) -> None:
        html = """
        <script type="application/ld+json">
        {
          "@type": "Product",
          "name": "MÃ¡scara CirÃºrgica Tripla",
          "description": "Embalagem com 50un",
          "offers": {
            "@type": "Offer",
            "price": "12.50",
            "priceCurrency": "BRL",
            "priceSpecification": [
              {
                "@type": "UnitPriceSpecification",
                "priceComponentType": "https://schema.org/Installment",
                "price": "13.90",
                "billingIncrement": 2
              },
              {
                "@type": "PriceSpecification",
                "price": "12.50",
                "description": "preÃ§o Ã  vista no PIX"
              }
            ]
          }
        }
        </script>
        """
        offer = extract_jsonld_offers(html, "Loja", "p1", "https://example.test")[0]
        self.assertEqual(offer.cash_price, Decimal("12.50"))
        self.assertEqual(offer.installment_price, Decimal("13.90"))
        self.assertEqual(offer.installment_details, "2x de R$ 13.90")
        self.assertIn("PIX", offer.discount_condition)
        self.assertEqual(offer.package, "Embalagem com 50un")
        self.assertEqual(offer.unit_price, Decimal("0.25"))

    def test_unavailable_product_becomes_not_found(self) -> None:
        adapter = SimulatedJsonLdAdapter("Loja", {
            "url": "https://example.test/busca", "methods": ["structured_data"],
            "max_attempts": 1,
        })
        adapter.http = SimulatedHttpClient([self.read("unavailable_page.html")])
        query = ProductQuery("p1", "Máscara Tripla", "proteção", ("máscara tripla",))
        result = ComparisonService([adapter]).compare([query])
        self.assertEqual(result.offers, [])
        self.assertEqual(result.assessments[0].classification.value, "not_found")

    def test_conditional_discount_and_unknown_shipping_from_api(self) -> None:
        adapter = SimulatedApiAdapter("API", {
            "url": "https://api.example.test", "methods": ["api"], "api_allowed": True,
            "max_attempts": 1,
        })
        adapter.http = SimulatedHttpClient([self.read("api_response.json")])
        offer = adapter.search(ProductQuery("p", "Seringa 5 ml", "hospitalar", ("seringa",)))[0]
        self.assertEqual(offer.cash_price, Decimal("24.90"))
        self.assertEqual(offer.installment_price, Decimal("27.00"))
        self.assertIn("PIX", offer.discount_condition)
        self.assertIsNone(offer.shipping)
        self.assertEqual(offer.unit_price, Decimal("0.25"))

    def test_changed_page_returns_no_invented_offer(self) -> None:
        offers = extract_jsonld_offers(self.read("changed_page.html"), "Loja", "p1",
                                       "https://example.test")
        self.assertEqual(offers, [])

    def test_connection_failure_retries_then_other_site_continues(self) -> None:
        failing = SimulatedJsonLdAdapter("Falha", {
            "url": "https://down.example.test", "methods": ["structured_data"],
            "max_attempts": 2, "retry_delay_seconds": 0,
        })
        failing.http = SimulatedHttpClient([URLError("sem conexão"), URLError("sem conexão")])
        healthy = SimulatedJsonLdAdapter("Saudável", {
            "url": "https://ok.example.test", "methods": ["structured_data"],
            "max_attempts": 1,
        })
        healthy.http = SimulatedHttpClient([self.read("product_page.html")])
        query = ProductQuery("p1", "Luva Nitrílica M", "descartáveis", ("luva",))
        result = ComparisonService([failing, healthy]).compare([query])
        self.assertEqual(failing.http.calls, 2)
        self.assertTrue(any(offer.provider == "Saudável" for offer in result.offers))
        self.assertTrue(any(failure.provider == "Falha" for failure in result.failures))
