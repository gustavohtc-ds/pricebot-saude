from __future__ import annotations

import json
import unittest
from decimal import Decimal

from pricebot.models import ProductQuery
from scrapers.cremer import CremerAdapter


class SimulatedResponse:
    def __init__(self, text: str) -> None:
        self._text = text

    def text(self) -> str:
        return self._text


class RoutingHttpClient:
    def __init__(self, product_html: str) -> None:
        self.product_html = product_html
        self.calls: list[str] = []

    def get(self, url: str, accept: str = "application/json,text/html"):
        self.calls.append(url)
        if "searches.smarthint.co" in url:
            return SimulatedResponse(json.dumps({
                "Products": [
                    {
                        "Title": "Máscara Descartável Tripla com Elástico e Clip Nasal - SSPlus",
                        "Link": "//www.dentalcremer.com.br/mascara-cirurgica-descartavel-ssplus-dc26643.html",
                        "Description": "Embalagem com 50 unidades. Com elástico.",
                        "Price": 5.9,
                        "SalePrice": 5.9,
                        "Availability": "in stock",
                        "Brand": "Ssplus",
                        "Sku": "DC26643",
                        "ProductId": "174346",
                        "ProductType": "Descartáveis>Máscara",
                        "Installment": "1",
                        "InstallmentAmount": 5.9,
                    }
                ]
            }))
        return SimulatedResponse(self.product_html)


class CategoryHttpClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, url: str, accept: str = "application/json,text/html"):
        self.calls.append(url)
        if "from=0" in url:
            return SimulatedResponse(json.dumps({
                "Products": [
                    {
                        "Title": "Máscara Cirúrgica Descartável - Teste",
                        "Link": "//www.dentalcremer.com.br/mascara-teste.html",
                        "Description": "Embalagem com 50 unidades.",
                        "Price": 12.9,
                        "SalePrice": 12.9,
                        "Availability": "in stock",
                        "Brand": "Teste",
                        "Sku": "T123",
                        "ProductId": "1",
                        "ProductType": "Descartáveis>Máscara",
                    }
                ]
            }))
        return SimulatedResponse(json.dumps({"Products": []}))


class CremerAdapterTests(unittest.TestCase):
    def test_searches_smarthint_and_enriches_from_product_jsonld(self) -> None:
        product_html = """
        <script type="application/ld+json">
        {
          "@context": "https://schema.org/",
          "@type": "ProductGroup",
          "name": "Máscara Descartável Tripla com Elástico e Clip Nasal - SSPlus",
          "sku": "DC26643",
          "category": "Máscara",
          "description": "Embalagem com 50 unidades. Com elástico.",
          "url": "https://www.dentalcremer.com.br/mascara-cirurgica-descartavel-ssplus-dc26643.html",
          "brand": {"@type": "Brand", "name": "SSPLUS"},
          "hasVariant": {
            "2": {
              "@type": "Product",
              "sku": "333077",
              "name": "Máscara Cirúrgica Descartável Branca - SSPlus",
              "url": "https://www.dentalcremer.com.br/mascara-cirurgica-descartavel-ssplus-dc26643.html?color=Branco",
              "color": "Branco",
              "offers": [{
                "@type": "Offer",
                "url": "https://www.dentalcremer.com.br/mascara-cirurgica-descartavel-ssplus-dc26643.html?color=Branco",
                "availability": "https://schema.org/InStock",
                "price": "5.72",
                "priceCurrency": "BRL",
                "priceSpecification": [
                  {
                    "@type": "UnitPriceSpecification",
                    "priceComponentType": "https://schema.org/Installment",
                    "price": "5.90",
                    "priceCurrency": "BRL",
                    "billingIncrement": 1
                  },
                  {
                    "@type": "PriceSpecification",
                    "price": "5.72",
                    "priceCurrency": "BRL",
                    "description": "Preço à vista no PIX com desconto"
                  }
                ]
              }]
            }
          }
        }
        </script>
        """
        adapter = CremerAdapter("Cremer", {
            "url": "https://www.dentalcremer.com.br/",
            "methods": ["api"],
            "api_allowed": True,
            "max_attempts": 1,
        })
        adapter.http = RoutingHttpClient(product_html)
        query = ProductQuery(
            "mascara",
            "Máscara cirúrgica tripla",
            "proteção",
            ("máscara cirúrgica tripla",),
            package="Caixa com 50 unidades",
        )

        offer = adapter.search(query)[0]

        self.assertEqual(offer.cash_price, Decimal("5.72"))
        self.assertEqual(offer.installment_price, Decimal("5.90"))
        self.assertIn("PIX", offer.discount_condition)
        self.assertEqual(offer.brand, "SSPLUS")
        self.assertEqual(offer.sku, "DC26643")
        self.assertEqual(offer.unit_price, Decimal("0.11"))
        self.assertEqual(offer.stock, "disponível")

    def test_searches_all_products_in_category(self) -> None:
        adapter = CremerAdapter("Cremer", {
            "url": "https://www.dentalcremer.com.br/",
            "methods": ["api"],
            "api_allowed": True,
            "page_size": 10,
            "max_pages": 2,
            "detail_limit": 0,
            "max_attempts": 1,
        })
        http = CategoryHttpClient()
        adapter.http = http

        offers = adapter.search_category("mascara", "mascaras")

        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].query_id, "mascaras")
        self.assertEqual(offers[0].title, "Máscara Cirúrgica Descartável - Teste")
        self.assertIn("filter=categoria%3ADescart", http.calls[0])
        self.assertIn("%3EM", http.calls[0])
        self.assertIn("size=50", http.calls[0])
        self.assertIn("from=0", http.calls[0])
        self.assertIn("term=", http.calls[0])


if __name__ == "__main__":
    unittest.main()
