from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import replace
from decimal import Decimal
from urllib.parse import quote, urljoin

from pricebot.adapters import PrioritizedSiteAdapter
from pricebot.analyzer import AutoSiteAnalyzer
from pricebot.errors import StrategyNotSupported
from pricebot.models import ProductQuery, Offer
from pricebot.parsing import calculate_unit_price, parse_brl_price


class AutoDiscoveryAdapter(PrioritizedSiteAdapter):
    """Adaptador genérico para sites que expõem preços em páginas públicas.

    Ele não substitui adaptadores específicos, mas ajuda a cadastrar sites novos
    quando ainda não existe integração dedicada.
    """

    def search_api(self, query: ProductQuery) -> list[Offer]:
        if self.settings.get("magento_graphql"):
            return self._search_magento_graphql(query)
        if not self.settings.get("vtex_account"):
            raise StrategyNotSupported(f"{self.name}: API genÃ©rica nÃ£o configurada")
        return self._search_vtex_public_api(query)

    def search_structured_data(self, query: ProductQuery) -> list[Offer]:
        analyzer = AutoSiteAnalyzer(
            http=self.http,
            provider_name=self.name,
            max_pages=int(self.settings.get("max_pages", 6)),
        )
        term = self._search_term(query)
        offers = self._accepted_offers(analyzer.analyze(str(self.settings["url"]), term).offers, query.id)
        for url in self._candidate_category_urls(query):
            offers.extend(self._accepted_offers(analyzer.analyze(url).offers, query.id))
        return self._dedupe_offers(offers)

    def search_html(self, query: ProductQuery) -> list[Offer]:
        return self.search_structured_data(query)

    def _search_vtex_public_api(self, query: ProductQuery) -> list[Offer]:
        base_url = str(self.settings.get("url") or "")
        api_base_url = str(self.settings.get("vtex_api_url") or base_url)
        term = quote(self._search_term(query))
        url = urljoin(api_base_url, f"/api/catalog_system/pub/products/search/{term}?_from=0&_to=49")
        response = self.http.get(url, accept="application/json")
        try:
            payload = json.loads(response.text())
        except json.JSONDecodeError:
            return []
        if not isinstance(payload, list):
            return []
        offers = [
            offer
            for item in payload
            if isinstance(item, dict)
            for offer in [self._offer_from_vtex_product(item, query)]
            if offer is not None
        ]
        return self._dedupe_offers(offers)

    def _offer_from_vtex_product(self, product: dict, query: ProductQuery) -> Offer | None:
        title = str(product.get("productName") or product.get("productTitle") or "")
        if not title:
            return None
        items = product.get("items")
        item = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
        sellers = item.get("sellers") if isinstance(item, dict) else None
        seller = sellers[0] if isinstance(sellers, list) and sellers and isinstance(sellers[0], dict) else {}
        commercial = seller.get("commertialOffer") if isinstance(seller, dict) else {}
        if not isinstance(commercial, dict):
            return None
        price_value = commercial.get("Price") or commercial.get("spotPrice") or commercial.get("ListPrice")
        if price_value in (None, "", 0):
            return None
        try:
            cash_price = parse_brl_price(price_value)
        except ValueError:
            return None
        list_price = self._optional_price(commercial.get("ListPrice"))
        installment_price, installment_details = self._vtex_installment(commercial)
        package = self._package_from_text(" ".join(
            str(value)
            for value in (title, product.get("description"), item.get("name") if isinstance(item, dict) else None)
            if value
        ))
        available_quantity = commercial.get("AvailableQuantity")
        available = bool(commercial.get("IsAvailable", True)) and available_quantity != 0
        product_url = str(product.get("link") or product.get("linkText") or "")
        if product_url and not product_url.startswith(("http://", "https://")):
            product_url = urljoin(base_url := str(self.settings.get("url") or ""), f"/{product_url}/p")
        categories = product.get("categories") if isinstance(product.get("categories"), list) else []
        return Offer(
            provider=self.name,
            query_id=query.id,
            title=title,
            price=installment_price or cash_price,
            list_price=list_price if list_price and list_price != cash_price else None,
            cash_price=cash_price,
            installment_price=installment_price,
            installment_details=installment_details,
            url=product_url or str(self.settings.get("url") or ""),
            brand=self._string_or_none(product.get("brand")),
            code=self._string_or_none(product.get("productReference") or product.get("productReferenceCode")),
            sku=self._string_or_none(item.get("itemId") if isinstance(item, dict) else None),
            ean=self._string_or_none(item.get("ean") if isinstance(item, dict) else None),
            package=package,
            unit_price=calculate_unit_price(cash_price, package),
            stock="disponível" if available else "indisponível",
            available=available,
            specifications={"categoria": categories[0]} if categories else {},
            metadata={"source": "vtex_catalog_api", "product_id": product.get("productId")},
        )

    def _search_magento_graphql(self, query: ProductQuery) -> list[Offer]:
        offers: list[Offer] = []
        for term in self._magento_search_terms(query):
            offers.extend(self._search_magento_graphql_term(query, term))
        return self._dedupe_offers(offers)

    def _search_magento_graphql_term(self, query: ProductQuery, term: str) -> list[Offer]:
        graphql = str(self.settings.get("graphql_endpoint") or urljoin(str(self.settings.get("url") or ""), "/graphql"))
        page_size = int(self.settings.get("page_size", 24))
        payload = {
            "query": (
                "query SearchProducts($search: String!, $pageSize: Int!) { "
                "products(search: $search, pageSize: $pageSize) { "
                "total_count items { name sku url_key stock_status "
                "price_range { minimum_price { regular_price { value currency } "
                "final_price { value currency } discount { amount_off percent_off } } } "
                "small_image { url label } } } }"
            ),
            "variables": {"search": term, "pageSize": page_size},
        }
        response = self.http.post_json(graphql, payload, accept="*/*")
        try:
            payload = json.loads(response.text())
        except json.JSONDecodeError:
            return []
        products = payload.get("data", {}).get("products", {}) if isinstance(payload, dict) else {}
        items = products.get("items") if isinstance(products, dict) else None
        if not isinstance(items, list):
            return []
        offers = [
            offer
            for item in items
            if isinstance(item, dict)
            for offer in [self._offer_from_magento_product(item, query)]
            if offer is not None
        ]
        return self._dedupe_offers(offers)

    def _magento_search_terms(self, query: ProductQuery) -> list[str]:
        candidates = [query.name, *query.terms, self._category_key(query.category)]
        terms: list[str] = []
        seen: set[str] = set()
        for candidate in candidates:
            term = re.sub(r"\s+", " ", str(candidate or "").strip())
            if not term or term in seen:
                continue
            seen.add(term)
            terms.append(term)
        return terms or [self._search_term(query)]

    def _offer_from_magento_product(self, product: dict, query: ProductQuery) -> Offer | None:
        title = str(product.get("name") or "")
        if not title:
            return None
        price_info = product.get("price_range", {}).get("minimum_price", {})
        regular_price = self._optional_price(price_info.get("regular_price", {}).get("value"))
        final_price = self._optional_price(price_info.get("final_price", {}).get("value"))
        if final_price is None:
            return None
        package = self._package_from_text(title)
        base_url = str(self.settings.get("url") or "")
        url_key = str(product.get("url_key") or "")
        product_url = urljoin(base_url, f"/{url_key}.html") if url_key else base_url
        stock_status = str(product.get("stock_status") or "")
        available = stock_status.upper() in {"", "AVAILABLE", "IN_STOCK"}
        discount = price_info.get("discount", {}) if isinstance(price_info.get("discount"), dict) else {}
        discount_condition = f"{discount.get('percent_off')}% off" if discount.get("percent_off") else None
        image = product.get("small_image")
        return Offer(
            provider=self.name,
            query_id=query.id,
            title=title,
            price=final_price,
            list_price=regular_price if regular_price and regular_price != final_price else None,
            cash_price=final_price,
            url=product_url,
            code=self._string_or_none(product.get("sku")),
            sku=self._string_or_none(product.get("sku")),
            package=package,
            unit_price=calculate_unit_price(final_price, package),
            stock="disponivel" if available else "indisponivel",
            available=available,
            discount_condition=discount_condition,
            metadata={
                "source": "magento_graphql",
                "image": image.get("url") if isinstance(image, dict) else None,
            },
        )

    def search_category(self, category_path: str, query_id: str = "categoria") -> list[Offer]:
        category_query = self._category_query(category_path, query_id)
        configured_methods = self.settings.get("methods") or []
        if "api" in configured_methods and self.settings.get("api_allowed", False):
            offers = self.search(category_query)
            if offers:
                return self._dedupe_offers([
                    offer for offer in offers
                    if offer.available
                ])

        urls = self._category_urls(category_path)
        if not urls:
            return self.search_structured_data(category_query)

        analyzer = AutoSiteAnalyzer(
            http=self.http,
            provider_name=self.name,
            max_pages=int(self.settings.get("category_max_pages", self.settings.get("max_pages", 6))),
        )
        offers: list[Offer] = []
        seen: set[tuple[str, str]] = set()
        for url in urls:
            analysis = analyzer.analyze(url)
            for offer in analysis.offers:
                if offer.metadata.get("source") not in {"json_ld", "auto_json", "auto_html"}:
                    continue
                key = (offer.title.lower(), offer.url)
                if key in seen:
                    continue
                seen.add(key)
                offers.append(replace(offer, query_id=query_id))
        return offers

    def _category_query(self, category_path: str, query_id: str) -> ProductQuery:
        search_term = self._category_key(category_path)
        configured_terms = self.settings.get("category_search_terms", {})
        raw_terms = configured_terms.get(search_term, []) if isinstance(configured_terms, dict) else []
        if isinstance(raw_terms, str):
            raw_terms = [raw_terms]
        terms = tuple(str(term).strip() for term in raw_terms if str(term).strip())
        terms = terms or (search_term,)
        return ProductQuery(
            id=query_id,
            name=terms[0],
            category=category_path,
            terms=terms,
        )

    @staticmethod
    def _search_term(query: ProductQuery) -> str:
        return query.terms[0] if query.terms else query.name

    @staticmethod
    def _vtex_installment(commercial: dict):
        installments = commercial.get("Installments")
        if not isinstance(installments, list) or not installments:
            return None, None
        best = max(
            (item for item in installments if isinstance(item, dict)),
            key=lambda item: int(item.get("NumberOfInstallments") or 0),
            default=None,
        )
        if not best:
            return None, None
        try:
            price = parse_brl_price(best.get("Value"))
        except ValueError:
            return None, None
        quantity = best.get("NumberOfInstallments") or 1
        return price, f"{quantity}x de R$ {price}"

    @staticmethod
    def _package_from_text(value: str) -> str | None:
        match = re.search(
            r"(?:caixa|cx|pacote|pct|embalagem)\s*(?:com\s+)?\d+\s*(?:unidades?|un|uds?)|\bc?/?\s*\d+\s*(?:unidades?|un|unid\.?|uds?)\b",
            value,
            flags=re.IGNORECASE,
        )
        if not match:
            return None
        package = match.group(0).strip()
        return re.sub(r"^c/\s*", "", package, flags=re.IGNORECASE)

    @staticmethod
    def _string_or_none(value) -> str | None:
        return str(value) if value not in (None, "") else None

    @staticmethod
    def _optional_price(value) -> Decimal | None:
        if value in (None, ""):
            return None
        try:
            return parse_brl_price(value)
        except ValueError:
            return None

    def _candidate_category_urls(self, query: ProductQuery) -> list[str]:
        candidates = [query.category, query.name, *query.terms]
        urls: list[str] = []
        seen: set[str] = set()
        for candidate in candidates:
            for url in self._category_urls(candidate):
                if url in seen:
                    continue
                seen.add(url)
                urls.append(url)
        return urls

    @staticmethod
    def _accepted_offers(offers: list[Offer], query_id: str) -> list[Offer]:
        return [
            replace(offer, query_id=query_id)
            for offer in offers
            if offer.metadata.get("source") in {"json_ld", "auto_json", "auto_html"}
        ]

    @staticmethod
    def _dedupe_offers(offers: list[Offer]) -> list[Offer]:
        result: list[Offer] = []
        seen: set[tuple[str, str]] = set()
        for offer in offers:
            key = (offer.title.lower(), offer.url)
            if key in seen:
                continue
            seen.add(key)
            result.append(offer)
        return result

    def _category_urls(self, category_path: str) -> list[str]:
        configured = self.settings.get("category_urls", {})
        key = self._category_key(category_path)
        raw_urls = []
        if isinstance(configured, dict):
            raw_urls = configured.get(key) or configured.get(category_path) or []
        elif isinstance(configured, list):
            raw_urls = configured
        elif isinstance(configured, str):
            raw_urls = [configured]
        if isinstance(raw_urls, str):
            raw_urls = [raw_urls]
        base_url = str(self.settings.get("url") or "")
        return [urljoin(base_url, str(url)) for url in raw_urls]

    @staticmethod
    def _category_key(value: str) -> str:
        normalized = unicodedata.normalize("NFKD", value or "")
        without_accents = "".join(char for char in normalized if not unicodedata.combining(char))
        key = re.sub(r"\s+", " ", without_accents.strip().lower())
        key = key.replace(" > ", ">").replace(" >", ">").replace("> ", ">")
        aliases = {
            "mascaras": "mascara",
            "descartaveis mascara": "mascara",
            "descartaveis mascaras": "mascara",
            "descartaveis>mascara": "mascara",
            "descartaveis>mascaras": "mascara",
        }
        if key in aliases:
            return aliases[key]
        if "mascara" in key and any(
            qualifier in key
            for qualifier in ("descartavel", "cirurgica", "tripla", "hospitalar", "pff2")
        ):
            return "mascara"
        return key
