from __future__ import annotations

import json
import unittest
from decimal import Decimal

from pricebot.analyzer import AutoSiteAnalyzer
from pricebot.models import ProductQuery
from scrapers.auto import AutoDiscoveryAdapter


class SimulatedResponse:
    def __init__(self, url: str, text: str, content_type: str = "text/html") -> None:
        self.url = url
        self._text = text
        self.content_type = content_type

    def text(self) -> str:
        return self._text


class RoutingHttpClient:
    def __init__(self, responses: dict[str, SimulatedResponse | Exception]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def get(self, url: str, accept: str = "application/json,text/html"):
        self.calls.append(url)
        response = self.responses.get(url)
        if response is None:
            raise ConnectionError(f"sem fixture para {url}")
        if isinstance(response, Exception):
            raise response
        return response

    def post_json(self, url: str, payload: dict, accept: str = "*/*"):
        self.calls.append(url)
        response = self.responses.get(url)
        if response is None:
            raise ConnectionError(f"sem fixture para {url}")
        if isinstance(response, Exception):
            raise response
        return response


class AutoSiteAnalyzerTests(unittest.TestCase):
    def test_rejects_command_text_instead_of_site_url(self) -> None:
        analyzer = AutoSiteAnalyzer(http=RoutingHttpClient({}))
        with self.assertRaises(ValueError):
            analyzer.analyze("python.exe -m pricebot --analyze-site /")

    def test_extracts_json_ld_from_informed_site(self) -> None:
        html = """
        <html><body>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@type": "Product",
          "name": "Luva Nitrílica Azul M",
          "sku": "LUVA-M",
          "brand": {"@type": "Brand", "name": "Safe"},
          "size": "Caixa com 100 unidades",
          "offers": {
            "@type": "Offer",
            "price": "29.90",
            "priceCurrency": "BRL",
            "availability": "https://schema.org/InStock",
            "url": "/luva-m"
          }
        }
        </script>
        </body></html>
        """
        http = RoutingHttpClient({
            "https://loja.test/": SimulatedResponse("https://loja.test/", html),
        })
        analysis = AutoSiteAnalyzer(http=http).analyze("https://loja.test")
        self.assertEqual(len(analysis.offers), 1)
        self.assertEqual(analysis.offers[0].price, Decimal("29.90"))
        self.assertEqual(analysis.offers[0].unit_price, Decimal("0.30"))

    def test_extracts_json_ld_products_nested_in_category_item_list(self) -> None:
        html = """
        <html><body>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@type": "ItemList",
          "itemListElement": [
            {
              "@type": "ListItem",
              "position": 1,
              "item": {
                "@type": "Product",
                "name": "Máscara Descartável Tripla",
                "sku": "M123",
                "category": "Descartáveis > Máscara",
                "offers": {
                  "@type": "Offer",
                  "price": "12.90",
                  "priceCurrency": "BRL",
                  "url": "/mascara-tripla"
                }
              }
            }
          ]
        }
        </script>
        </body></html>
        """
        http = RoutingHttpClient({
            "https://loja.test/descartaveis/mascara.html": SimulatedResponse(
                "https://loja.test/descartaveis/mascara.html",
                html,
            ),
        })
        analysis = AutoSiteAnalyzer(http=http).analyze("https://loja.test/descartaveis/mascara.html")
        self.assertEqual(len(analysis.offers), 1)
        self.assertEqual(analysis.offers[0].title, "Máscara Descartável Tripla")
        self.assertEqual(analysis.offers[0].price, Decimal("12.90"))

    def test_json_ld_product_url_starting_with_www_becomes_absolute(self) -> None:
        html = """
        <script type="application/ld+json">
        {
          "@type": "Product",
          "name": "Máscara Descartável",
          "offers": {
            "@type": "Offer",
            "price": "9.90",
            "url": "www.loja.test/mascara.html"
          }
        }
        </script>
        """
        http = RoutingHttpClient({
            "https://loja.test/categoria.html": SimulatedResponse("https://loja.test/categoria.html", html),
        })
        analysis = AutoSiteAnalyzer(http=http).analyze("https://loja.test/categoria.html")
        self.assertEqual(analysis.offers[0].url, "https://www.loja.test/mascara.html")

    def test_json_ld_product_url_with_duplicated_host_is_normalized(self) -> None:
        html = """
        <script type="application/ld+json">
        {
          "@type": "Product",
          "name": "Máscara Descartável",
          "offers": {
            "@type": "Offer",
            "price": "9.90",
            "url": "https://www.loja.test/www.loja.test/mascara.html"
          }
        }
        </script>
        """
        http = RoutingHttpClient({
            "https://www.loja.test/categoria.html": SimulatedResponse("https://www.loja.test/categoria.html", html),
        })
        analysis = AutoSiteAnalyzer(http=http).analyze("https://www.loja.test/categoria.html")
        self.assertEqual(analysis.offers[0].url, "https://www.loja.test/mascara.html")

    def test_discovers_search_form_and_extracts_visible_card_price(self) -> None:
        home = """
        <form action="/busca">
          <input name="q" placeholder="Buscar produto">
        </form>
        """
        search = """
        <html><body>
          <article>
            <a href="/mascara" title="Máscara Tripla com Elástico">
              Máscara Tripla com Elástico - Embalagem com 50 unidades
            </a>
            <span>R$ 12,50</span>
          </article>
        </body></html>
        """
        http = RoutingHttpClient({
            "https://loja.test/": SimulatedResponse("https://loja.test/", home),
            "https://loja.test/search?q=m%C3%A1scara": ConnectionError("não existe"),
            "https://loja.test/busca?q=m%C3%A1scara": SimulatedResponse("https://loja.test/busca?q=m%C3%A1scara", search),
            "https://loja.test/busca?termo=m%C3%A1scara": ConnectionError("não existe"),
            "https://loja.test/pesquisa?termo=m%C3%A1scara": ConnectionError("não existe"),
            "https://loja.test/catalogsearch/result/?q=m%C3%A1scara": ConnectionError("não existe"),
            "https://loja.test/linx/search/?terms=m%C3%A1scara": ConnectionError("não existe"),
            "https://loja.test/busca?q=m%C3%A1scara": SimulatedResponse("https://loja.test/busca?q=m%C3%A1scara", search),
        })
        analysis = AutoSiteAnalyzer(http=http, max_pages=7).analyze("https://loja.test", "máscara")
        self.assertEqual(len(analysis.offers), 1)
        self.assertEqual(analysis.offers[0].title, "Máscara Tripla com Elástico")
        self.assertEqual(analysis.offers[0].price, Decimal("12.50"))
        self.assertEqual(analysis.offers[0].package, "Embalagem com 50 unidades")

    def test_extracts_public_json_response_without_inventing_missing_fields(self) -> None:
        payload = {
            "items": [
                {
                    "name": "Seringa 5 ml",
                    "price": "R$ 2,35",
                    "url": "/seringa-5ml",
                    "brand": {"name": "Med"},
                }
            ]
        }
        http = RoutingHttpClient({
            "https://api.loja.test/": SimulatedResponse(
                "https://api.loja.test/",
                json.dumps(payload),
                "application/json",
            ),
        })
        offer = AutoSiteAnalyzer(http=http).analyze("https://api.loja.test").offers[0]
        self.assertEqual(offer.brand, "Med")
        self.assertIsNone(offer.package)

    def test_ignores_web_app_manifest_even_when_name_looks_like_product(self) -> None:
        payload = {
            "name": "Máscara Descartável Tripla | Loja",
            "start_url": "/",
            "display": "standalone",
            "theme_color": "#100000",
            "icons": [],
        }
        http = RoutingHttpClient({
            "https://loja.test/manifest.json": SimulatedResponse(
                "https://loja.test/manifest.json",
                json.dumps(payload),
                "application/manifest+json",
            ),
        })

        analysis = AutoSiteAnalyzer(http=http).analyze("https://loja.test/manifest.json")

        self.assertEqual(analysis.offers, [])

    def test_extracts_public_json_commercial_fields(self) -> None:
        payload = {
            "items": [
                {
                    "name": "MÃ¡scara CirÃºrgica Tripla",
                    "cash_price": "R$ 12,50",
                    "installment_price": "R$ 13,90",
                    "installment_details": "2x de R$ 6,95",
                    "discount_condition": "preÃ§o no PIX",
                    "package": "Emb.50un",
                    "stock": "disponÃ­vel",
                    "shipping": "R$ 9,90",
                    "brand": "Safe",
                    "code": "ABC-1",
                    "sku": "SKU-1",
                    "ean": "789",
                    "url": "/mascara",
                }
            ]
        }
        http = RoutingHttpClient({
            "https://api.loja.test/": SimulatedResponse(
                "https://api.loja.test/",
                json.dumps(payload),
                "application/json",
            ),
        })
        offer = AutoSiteAnalyzer(http=http).analyze("https://api.loja.test").offers[0]
        self.assertEqual(offer.cash_price, Decimal("12.50"))
        self.assertEqual(offer.installment_price, Decimal("13.90"))
        self.assertEqual(offer.shipping, Decimal("9.90"))
        self.assertEqual(offer.unit_price, Decimal("0.25"))
        self.assertEqual(offer.code, "ABC-1")
        self.assertEqual(offer.sku, "SKU-1")
        self.assertEqual(offer.ean, "789")

    def test_visible_html_keeps_cash_and_installment_prices_apart(self) -> None:
        html = """
        <article>
          <a href="/mascara" title="MÃ¡scara CirÃºrgica Tripla">MÃ¡scara CirÃºrgica Tripla</a>
          <span>Embalagem com 50un</span>
          <strong>R$ 12,50 no PIX</strong>
          <span>ou 2x de R$ 6,95 sem juros</span>
          <em>em estoque</em>
        </article>
        """
        http = RoutingHttpClient({
            "https://loja.test/mascara.html": SimulatedResponse("https://loja.test/mascara.html", html),
        })
        offer = AutoSiteAnalyzer(http=http).analyze("https://loja.test/mascara.html", "mÃ¡scara").offers[0]
        self.assertEqual(offer.cash_price, Decimal("12.50"))
        self.assertEqual(offer.installment_price, Decimal("6.95"))
        self.assertEqual(offer.package, "Embalagem com 50un")
        self.assertEqual(offer.unit_price, Decimal("0.25"))
        self.assertEqual(offer.stock, "disponÃ­vel")

    def test_visible_html_keeps_nested_product_card_together(self) -> None:
        html = """
        <div class="col-xs-12 product hvr-glow">
          <a href="/produtos/mascara-cirurgica-tripla-50un/" title="Máscara Cirúrgica Tripla 50un">
            <div><p title="Máscara Cirúrgica Tripla 50un">Máscara Cirúrgica Tripla 50un</p></div>
            <div><p>De <del>R$ 49,16</del></p></div>
            <div><p>Por <span>R$ 40,24</span> <span>no pix</span></p></div>
            <div><p>No cartÃ£o em <span>1x de R$ 41,53</span> sem juros</p></div>
          </a>
        </div>
        """
        http = RoutingHttpClient({
            "https://loja.test/busca/?q=mascara": SimulatedResponse("https://loja.test/busca/?q=mascara", html),
        })
        offer = AutoSiteAnalyzer(http=http).analyze("https://loja.test/busca/?q=mascara", "mascara").offers[0]
        self.assertEqual(offer.title, "Máscara Cirúrgica Tripla 50un")
        self.assertEqual(offer.cash_price, Decimal("40.24"))
        self.assertEqual(offer.installment_price, Decimal("41.53"))

    def test_generic_adapter_can_be_registered_without_specific_site_code(self) -> None:
        html = """
        <script type="application/ld+json">
        {"@type":"Product","name":"Avental Hospitalar","offers":{"price":"9.99","url":"/avental"}}
        </script>
        """
        adapter = AutoDiscoveryAdapter("Loja automática", {
            "url": "https://loja.test/",
            "methods": ["structured_data"],
            "max_attempts": 1,
            "max_pages": 1,
        })
        adapter.http = RoutingHttpClient({
            "https://loja.test/": SimulatedResponse("https://loja.test/", html),
        })
        offers = adapter.search(ProductQuery("p", "Avental", "hospitalar", ("avental",)))
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].metadata["integration_method"], "structured_data")

    def test_generic_adapter_uses_configured_category_urls(self) -> None:
        html = """
        <script type="application/ld+json">
        {"@type":"Product","name":"Máscara Descartável","offers":{"price":"9.99","url":"/mascara"}}
        </script>
        """
        adapter = AutoDiscoveryAdapter("Loja automática", {
            "url": "https://loja.test/",
            "methods": ["structured_data"],
            "category_urls": {"mascara": ["/descartaveis/mascara.html"]},
            "max_attempts": 1,
            "max_pages": 1,
        })
        http = RoutingHttpClient({
            "https://loja.test/descartaveis/mascara.html": SimulatedResponse(
                "https://loja.test/descartaveis/mascara.html",
                html,
            ),
        })
        adapter.http = http
        offers = adapter.search_category("descartaveis>mascara", "mascaras")
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].query_id, "mascaras")
        self.assertEqual(http.calls, ["https://loja.test/descartaveis/mascara.html"])

    def test_generic_adapter_prefers_configured_api_for_category_search(self) -> None:
        payload = [{
            "productName": "Mascara Descartavel Tripla 50un",
            "link": "https://loja.test/mascara/p",
            "items": [{
                "itemId": "sku-1",
                "sellers": [{
                    "commertialOffer": {
                        "Price": 6.99,
                        "IsAvailable": True,
                        "AvailableQuantity": 10,
                    },
                }],
            }],
        }]
        adapter = AutoDiscoveryAdapter("Loja VTEX", {
            "url": "https://loja.test/",
            "methods": ["api", "structured_data"],
            "api_allowed": True,
            "vtex_account": "loja",
            "category_urls": {"mascara": ["/descartaveis/mascara.html"]},
            "max_attempts": 1,
        })
        api_url = "https://loja.test/api/catalog_system/pub/products/search/mascara?_from=0&_to=49"
        http = RoutingHttpClient({
            api_url: SimulatedResponse(api_url, json.dumps(payload), "application/json"),
        })
        adapter.http = http

        offers = adapter.search_category("descartaveis>mascara", "mascaras")

        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].query_id, "mascaras")
        self.assertEqual(offers[0].metadata["integration_method"], "api")
        self.assertEqual(http.calls, [api_url])

    def test_generic_adapter_maps_specific_mask_phrase_to_category_url(self) -> None:
        adapter = AutoDiscoveryAdapter("Loja", {
            "url": "https://loja.test/",
            "category_urls": {"mascara": ["/descartaveis/mascara.html"]},
        })
        query = ProductQuery(
            "p",
            "Mascara descartavel tripla",
            "protecao",
            ("mascara cirurgica tripla",),
        )

        self.assertEqual(
            adapter._candidate_category_urls(query),
            ["https://loja.test/descartaveis/mascara.html"],
        )

    def test_generic_adapter_uses_site_specific_category_search_term(self) -> None:
        adapter = AutoDiscoveryAdapter("Loja", {
            "url": "https://loja.test/",
            "category_search_terms": {
                "mascara": ["mascara tripla descartavel"],
            },
        })

        query = adapter._category_query("descartaveis>mascara", "mascaras")

        self.assertEqual(query.name, "mascara tripla descartavel")
        self.assertEqual(query.terms, ("mascara tripla descartavel",))

    def test_generic_adapter_uses_category_urls_for_item_search(self) -> None:
        category_html = """
        <script type="application/ld+json">
        {"@type":"Product","name":"MÃ¡scara DescartÃ¡vel","offers":{"price":"9.99","url":"/mascara"}}
        </script>
        """
        adapter = AutoDiscoveryAdapter("Loja automÃ¡tica", {
            "url": "https://loja.test/",
            "methods": ["structured_data"],
            "category_urls": {"mascara": ["/descartaveis/mascara.html"]},
            "max_attempts": 1,
            "max_pages": 1,
        })
        http = RoutingHttpClient({
            "https://loja.test/": SimulatedResponse("https://loja.test/", "<html></html>"),
            "https://loja.test/descartaveis/mascara.html": SimulatedResponse(
                "https://loja.test/descartaveis/mascara.html",
                category_html,
            ),
        })
        adapter.http = http
        offers = adapter.search(ProductQuery(
            "p",
            "MÃ¡scara descartÃ¡vel",
            "descartaveis>mascara",
            ("mascara descartavel",),
        ))
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].query_id, "p")
        self.assertEqual(http.calls, [
            "https://loja.test/",
            "https://loja.test/",
            "https://loja.test/descartaveis/mascara.html",
        ])

    def test_generic_adapter_extracts_vtex_public_catalog_api(self) -> None:
        payload = [
            {
                "productId": "60657",
                "productName": "MÃ¡scara ElÃ¡stico - SSPlus 50unid",
                "brand": "SS Plus",
                "productReference": "12013",
                "link": "https://loja.test/mascara-elastico/p",
                "categories": ["/DescartÃ¡veis/MÃ¡scara/"],
                "items": [
                    {
                        "itemId": "sku-1",
                        "ean": "789",
                        "sellers": [
                            {
                                "commertialOffer": {
                                    "Price": 8.9,
                                    "IsAvailable": True,
                                    "AvailableQuantity": 12,
                                    "Installments": [
                                        {"NumberOfInstallments": 2, "Value": 4.45}
                                    ],
                                }
                            }
                        ],
                    }
                ],
            }
        ]
        adapter = AutoDiscoveryAdapter("Loja VTEX", {
            "url": "https://loja.test/",
            "methods": ["api"],
            "api_allowed": True,
            "vtex_account": "loja",
            "max_attempts": 1,
        })
        http = RoutingHttpClient({
            "https://loja.test/api/catalog_system/pub/products/search/mascara?_from=0&_to=49": SimulatedResponse(
                "https://loja.test/api/catalog_system/pub/products/search/mascara?_from=0&_to=49",
                json.dumps(payload),
                "application/json",
            ),
        })
        adapter.http = http
        offer = adapter.search(ProductQuery("p", "MÃ¡scara", "descartaveis>mascara", ("mascara",)))[0]
        self.assertEqual(offer.provider, "Loja VTEX")
        self.assertEqual(offer.cash_price, Decimal("8.9"))
        self.assertEqual(offer.installment_price, Decimal("4.45"))
        self.assertEqual(offer.package, "50unid")
        self.assertEqual(offer.unit_price, Decimal("0.18"))
        self.assertEqual(offer.sku, "sku-1")
        self.assertEqual(offer.ean, "789")

    def test_generic_adapter_supports_dedicated_vtex_api_url(self) -> None:
        payload = [{
            "productName": "Mascara Tripla 50un",
            "link": "https://www.loja.test/mascara/p",
            "items": [{
                "sellers": [{
                    "commertialOffer": {
                        "Price": 19.9,
                        "IsAvailable": True,
                        "AvailableQuantity": 2,
                    },
                }],
            }],
        }]
        adapter = AutoDiscoveryAdapter("Loja VTEX", {
            "url": "https://www.loja.test/",
            "vtex_api_url": "https://api.loja.test/",
            "methods": ["api"],
            "api_allowed": True,
            "vtex_account": "loja",
            "max_attempts": 1,
        })
        api_url = "https://api.loja.test/api/catalog_system/pub/products/search/mascara?_from=0&_to=49"
        adapter.http = RoutingHttpClient({
            api_url: SimulatedResponse(api_url, json.dumps(payload), "application/json"),
        })

        offer = adapter.search(ProductQuery("p", "Mascara", "mascara", ("mascara",)))[0]

        self.assertEqual(offer.url, "https://www.loja.test/mascara/p")
        self.assertEqual(adapter.http.calls, [api_url])

    def test_generic_adapter_extracts_magento_graphql_products(self) -> None:
        payload = {
            "data": {
                "products": {
                    "total_count": 1,
                    "items": [
                        {
                            "name": "Mascara Descartavel Tripla com Elastico c/50 Unidades - Protdesc",
                            "sku": "167138000",
                            "url_key": "mascara-tripla-com-elastico-c-50-unidades-protdesc",
                            "stock_status": "IN_STOCK",
                            "price_range": {
                                "minimum_price": {
                                    "regular_price": {"value": 23.99, "currency": "BRL"},
                                    "final_price": {"value": 22.99, "currency": "BRL"},
                                    "discount": {"amount_off": 1, "percent_off": 4.17},
                                }
                            },
                            "small_image": {"url": "https://loja.test/media/produto.jpg"},
                        }
                    ],
                }
            }
        }
        adapter = AutoDiscoveryAdapter("Loja Magento", {
            "url": "https://loja.test/",
            "methods": ["api"],
            "api_allowed": True,
            "magento_graphql": True,
            "max_attempts": 1,
        })
        http = RoutingHttpClient({
            "https://loja.test/graphql": SimulatedResponse(
                "https://loja.test/graphql",
                json.dumps(payload),
                "application/json",
            ),
        })
        adapter.http = http
        offer = adapter.search(ProductQuery("p", "Mascara", "descartaveis>mascara", ("mascara",)))[0]
        self.assertEqual(offer.provider, "Loja Magento")
        self.assertEqual(offer.cash_price, Decimal("22.99"))
        self.assertEqual(offer.list_price, Decimal("23.99"))
        self.assertEqual(offer.package, "50 Unidades")
        self.assertEqual(offer.unit_price, Decimal("0.46"))
        self.assertEqual(offer.sku, "167138000")
        self.assertEqual(offer.metadata["source"], "magento_graphql")


if __name__ == "__main__":
    unittest.main()
