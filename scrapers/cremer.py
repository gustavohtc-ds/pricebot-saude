from __future__ import annotations

import json
import re
import unicodedata
from decimal import Decimal
from html import unescape
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen
from uuid import uuid4

from pricebot.adapters import PrioritizedSiteAdapter
from pricebot.errors import AccessRestricted
from pricebot.models import Offer, ProductQuery
from pricebot.parsing import calculate_unit_price, parse_brl_price


class _JsonLdScripts(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.documents: list[dict | list] = []
        self._capturing = False
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): (value or "").lower() for key, value in attrs}
        if tag.lower() == "script" and attributes.get("type") == "application/ld+json":
            self._capturing = True
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._capturing:
            self._buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "script" or not self._capturing:
            return
        self._capturing = False
        raw = unescape("".join(self._buffer).strip())
        try:
            self.documents.append(json.loads(raw))
        except json.JSONDecodeError:
            return


class CremerAdapter(PrioritizedSiteAdapter):
    """Adaptador da Dental Cremer usando busca pública SmartHint e JSON-LD."""

    DEFAULT_SEARCH_ENDPOINT = "https://searches.smarthint.co/v3/Search/GetPrimarySearch"
    DEFAULT_SHCODE = "SH-743969"
    CATEGORY_ALIASES = {
        "mascara": "Descartáveis>Máscara",
        "mascaras": "Descartáveis>Máscara",
        "descartaveis mascara": "Descartáveis>Máscara",
        "descartaveis mascaras": "Descartáveis>Máscara",
        "descartaveis>mascara": "Descartáveis>Máscara",
        "descartaveis>mascaras": "Descartáveis>Máscara",
    }
    CATEGORY_REFERERS = {
        "Descartáveis>Máscara": "https://www.dentalcremer.com.br/descartaveis/mascara.html",
    }

    def search_api(self, query: ProductQuery) -> list[Offer]:
        return self._search_api(query, category_filter=None)

    def search_category(self, category_path: str, query_id: str = "categoria") -> list[Offer]:
        category_path = self._category_filter(category_path)
        query = ProductQuery(
            id=query_id,
            name=category_path,
            category=category_path,
            terms=(category_path,),
        )
        return self._search_api(query, category_filter=category_path)

    def _search_api(self, query: ProductQuery, category_filter: str | None) -> list[Offer]:
        endpoint = str(self.settings.get("search_endpoint") or self.DEFAULT_SEARCH_ENDPOINT)
        if category_filter:
            page_size = int(self.settings.get("category_page_size", 50))
        else:
            page_size = int(self.settings.get("page_size", 8))
        detail_limit = int(self.settings.get("detail_limit", 3))
        if category_filter:
            max_pages = int(self.settings.get("category_max_pages", 20))
        else:
            max_pages = int(self.settings.get("max_pages", 1))
        page_size = max(1, min(page_size, 50))
        max_pages = max(1, min(max_pages, 20))
        session = str(uuid4())
        items: list[dict] = []
        seen_items: set[str] = set()
        for page in range(max_pages):
            params = {
                "shcode": self.settings.get("shcode") or self.DEFAULT_SHCODE,
                "size": page_size,
                "session": session,
                "searchSort": 0,
                "term": "" if category_filter else self._search_term(query),
            }
            if category_filter:
                params["filter"] = f"categoria:{category_filter}"
                params["from"] = page * page_size
            search_url = f"{endpoint}?{urlencode(params)}"
            referer = self.CATEGORY_REFERERS.get(
                category_filter,
                urljoin(str(self.settings.get("url")), f"linx/search/?terms={params['term']}"),
            )
            payload = json.loads(self._get_text(
                search_url,
                accept="application/json,text/plain,*/*",
                referer=referer,
            ))
            page_items = self._items_from_payload(payload)
            new_items = []
            for item in page_items:
                key = str(item.get("ProductId") or item.get("Sku") or item.get("Link") or item)
                if key in seen_items:
                    continue
                seen_items.add(key)
                new_items.append(item)
            items.extend(new_items)
            if not category_filter or len(page_items) < page_size or not new_items:
                break
        offers = [self._offer_from_search_item(item, query) for item in items]

        enriched: list[Offer] = []
        for index, offer in enumerate(offers):
            if index >= detail_limit:
                enriched.append(offer)
                continue
            try:
                enriched.append(self._enrich_from_product_page(offer, query))
            except AccessRestricted:
                raise
            except Exception as exc:  # noqa: BLE001 - detalhe não deve perder oferta de busca
                self.logger.warning("Não foi possível detalhar %s: %s", offer.url, exc)
                enriched.append(offer)
        return enriched

    @staticmethod
    def _search_term(query: ProductQuery) -> str:
        term = query.terms[0] if query.terms else query.name
        normalized = unicodedata.normalize("NFKD", term)
        without_accents = "".join(char for char in normalized if not unicodedata.combining(char))
        return re.sub(r"\s+", " ", without_accents).strip()

    @classmethod
    def _category_filter(cls, value: str) -> str:
        normalized = unicodedata.normalize("NFKD", value or "")
        without_accents = "".join(char for char in normalized if not unicodedata.combining(char))
        key = re.sub(r"\s+", " ", without_accents.strip().lower())
        key = key.replace(" > ", ">").replace(" >", ">").replace("> ", ">")
        return cls.CATEGORY_ALIASES.get(key, value)

    @staticmethod
    def _items_from_payload(payload) -> list[dict]:
        if isinstance(payload, dict):
            for key in ("Products", "products", "Items", "items", "Results", "results"):
                value = payload.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
            for value in payload.values():
                if isinstance(value, list) and value and isinstance(value[0], dict):
                    return value
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        return []

    def _offer_from_search_item(self, item: dict, query: ProductQuery) -> Offer:
        title = str(item.get("Title") or item.get("Name") or item.get("name") or "não informado")
        price_value = item.get("SalePrice") or item.get("Price") or item.get("price")
        price = parse_brl_price(price_value)
        package = self._package_from_text(str(item.get("Description") or ""))
        installment_price = self._optional_price(item.get("InstallmentAmount"))
        installments = item.get("Installment")
        availability = str(item.get("Availability") or "")
        available = "out" not in availability.lower()
        url = self._absolute_url(str(item.get("Link") or item.get("Url") or item.get("Id") or ""))
        return Offer(
            provider=self.name,
            query_id=query.id,
            title=title,
            price=installment_price or price,
            cash_price=price,
            installment_price=installment_price,
            installment_details=self._installment_details(installments, installment_price),
            url=url,
            brand=self._string_or_none(item.get("Brand")),
            code=self._string_or_none(item.get("Sku")),
            sku=self._string_or_none(item.get("Sku")),
            package=package,
            unit_price=calculate_unit_price(price, package),
            stock="disponível" if available else "indisponível",
            available=available,
            specifications={
                "categoria": str(item.get("ProductType"))
                for _ in [0]
                if item.get("ProductType")
            },
            metadata={"source": "cremer_smarthint", "product_id": item.get("ProductId")},
        )

    def _enrich_from_product_page(self, fallback: Offer, query: ProductQuery) -> Offer:
        html = self._get_text(fallback.url, accept="text/html,*/*", referer=str(self.settings.get("url")))
        list_price = self._list_price_from_html(html)
        for document in self._jsonld_documents(html):
            detail = self._offer_from_product_group(document, fallback, query, list_price)
            if detail:
                return detail
        return fallback

    def _get_text(self, url: str, accept: str, referer: str) -> str:
        """Baixa páginas públicas da Cremer com cabeçalhos usuais de navegador.

        Não contorna login, CAPTCHA ou bloqueio: se o servidor responder com
        401/403/429 ou marcadores de bloqueio, a coleta é interrompida.
        """
        if not hasattr(self.http, "user_agent"):
            return self.http.get(url, accept=accept).text()
        request = Request(url, headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0 Safari/537.36"
            ),
            "Accept": accept,
            "Referer": referer,
        })
        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = response.read()
                final_url = response.geturl()
        except HTTPError as exc:
            if exc.code in {401, 403, 429}:
                raise AccessRestricted(f"Acesso interrompido pelo servidor (HTTP {exc.code}).") from exc
            raise
        lowered = body[:250_000].lower()
        if "/login" in final_url.lower() or any(
            marker in lowered
            for marker in (b"captcha", b"cf-chl-", b"access denied", b"acesso negado")
        ):
            raise AccessRestricted("Acesso exige login, CAPTCHA ou foi bloqueado; coleta interrompida.")
        return body.decode("utf-8", errors="replace")

    def _offer_from_product_group(
        self,
        document,
        fallback: Offer,
        query: ProductQuery,
        list_price: Decimal | None = None,
    ) -> Offer | None:
        groups = list(self._walk_product_groups(document))
        for group in groups:
            brand = self._brand_name(group.get("brand")) or fallback.brand
            group_sku = self._string_or_none(group.get("sku")) or fallback.sku
            description = str(group.get("description") or "")
            package = self._package_from_text(description) or fallback.package
            variants = self._variants(group.get("hasVariant")) or [group]
            variant = variants[0]
            offers = variant.get("offers") or []
            raw_offer = offers[0] if isinstance(offers, list) and offers else offers
            if not isinstance(raw_offer, dict) or raw_offer.get("price") in (None, ""):
                continue
            cash_price = parse_brl_price(raw_offer["price"])
            installment_price, installment_details, discount_condition = self._price_specs(raw_offer)
            availability = str(raw_offer.get("availability") or "")
            available = not availability.lower().endswith(("outofstock", "soldout", "discontinued"))
            url = str(raw_offer.get("url") or variant.get("url") or group.get("url") or fallback.url)
            specifications = {
                key: str(value)
                for key, value in {
                    "categoria": group.get("category"),
                    "cor": variant.get("color"),
                    "descrição": description,
                }.items()
                if value
            }
            return Offer(
                provider=self.name,
                query_id=query.id,
                title=str(group.get("name") or variant.get("name") or fallback.title),
                price=installment_price or cash_price,
                list_price=list_price if list_price and list_price != cash_price else fallback.list_price,
                cash_price=cash_price,
                installment_price=installment_price,
                installment_details=installment_details,
                discount_condition=discount_condition,
                url=urljoin(fallback.url, url),
                brand=brand,
                code=group_sku,
                sku=group_sku,
                package=package,
                unit_price=calculate_unit_price(cash_price, package),
                stock="disponível" if available else "indisponível",
                available=available,
                specifications=specifications,
                metadata={
                    **fallback.metadata,
                    "source": "cremer_product_jsonld",
                    "variant_sku": variant.get("sku"),
                },
            )
        return None

    @staticmethod
    def _list_price_from_html(html: str) -> Decimal | None:
        patterns = (
            r'"product"\s*:\s*\{[^{}]*"price"\s*:\s*"([^"]+)"',
            r'"prices"\s*:\s*\{[^;]*?"price"\s*:\s*"([^"]+)"',
        )
        for pattern in patterns:
            match = re.search(pattern, html, flags=re.IGNORECASE)
            if not match:
                continue
            try:
                return parse_brl_price(match.group(1))
            except ValueError:
                continue
        return None

    @staticmethod
    def _jsonld_documents(html: str) -> list[dict | list]:
        parser = _JsonLdScripts()
        parser.feed(html)
        return parser.documents

    @classmethod
    def _walk_product_groups(cls, value):
        if isinstance(value, list):
            for item in value:
                yield from cls._walk_product_groups(item)
        elif isinstance(value, dict):
            kind = value.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if "ProductGroup" in kinds or "Product" in kinds:
                yield value
            if "@graph" in value:
                yield from cls._walk_product_groups(value["@graph"])

    @staticmethod
    def _variants(value) -> list[dict]:
        if isinstance(value, dict):
            if value.get("@type"):
                return [value]
            return [item for item in value.values() if isinstance(item, dict)]
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        return []

    @staticmethod
    def _price_specs(raw_offer: dict) -> tuple[Decimal | None, str | None, str | None]:
        specs = raw_offer.get("priceSpecification") or []
        specs = specs if isinstance(specs, list) else [specs]
        installment_price = None
        installment_details = None
        discount_condition = None
        for spec in specs:
            if not isinstance(spec, dict):
                continue
            description = str(spec.get("description") or "")
            price = CremerAdapter._optional_price(spec.get("price"))
            component = str(spec.get("priceComponentType") or "")
            if "Installment" in component and price is not None:
                installment_price = price
                quantity = spec.get("billingIncrement") or 1
                installment_details = f"{quantity}x de R$ {price}"
            if description:
                discount_condition = description
        return installment_price, installment_details, discount_condition

    def _absolute_url(self, value: str) -> str:
        if value.startswith("//"):
            return f"https:{value}"
        return urljoin(str(self.settings.get("url") or "https://www.dentalcremer.com.br/"), value)

    @staticmethod
    def _package_from_text(value: str) -> str | None:
        match = re.search(
            r"(?:caixa|cx|pacote|pct|embalagem)\s+(?:com\s+)?\d+\s*(?:unidades?|un|uds?)",
            value,
            flags=re.IGNORECASE,
        )
        return match.group(0) if match else None

    @staticmethod
    def _brand_name(value) -> str | None:
        if isinstance(value, dict):
            return CremerAdapter._string_or_none(value.get("name"))
        return CremerAdapter._string_or_none(value)

    @staticmethod
    def _optional_price(value) -> Decimal | None:
        if value in (None, ""):
            return None
        try:
            return parse_brl_price(value)
        except ValueError:
            return None

    @staticmethod
    def _installment_details(installments, amount: Decimal | None) -> str | None:
        if not installments or amount is None:
            return None
        return f"{installments}x de R$ {amount}"

    @staticmethod
    def _string_or_none(value) -> str | None:
        return str(value) if value not in (None, "") else None
