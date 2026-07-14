from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from html import unescape
from html.parser import HTMLParser
from typing import Iterable
from urllib.parse import quote_plus, urljoin, urlparse

from .errors import AccessRestricted
from .http import SafeHttpClient
from .models import Offer, ProductQuery
from .parsing import calculate_unit_price, extract_jsonld_offers, parse_brl_price


PRICE_RE = re.compile(
    r"R\$\s*(?:\d{1,3}(?:\.\d{3})*|\d+)(?:,\d{2})?",
    re.IGNORECASE,
)
PACKAGE_RE = re.compile(
    r"(?:caixa|cx|pacote|pct|embalagem)\s*(?:com\s+)?\d+\s*(?:unidades?|un|uds?)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class DiscoveredSearch:
    url: str
    source: str


@dataclass(frozen=True, slots=True)
class SiteAnalysis:
    site_url: str
    query: str | None
    searched_urls: list[str] = field(default_factory=list)
    discovered_searches: list[DiscoveredSearch] = field(default_factory=list)
    offers: list[Offer] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "site_url": self.site_url,
            "query": self.query or "não informado",
            "searched_urls": self.searched_urls,
            "discovered_searches": [
                {"url": item.url, "source": item.source}
                for item in self.discovered_searches
            ],
            "offers": [offer.to_dict() for offer in self.offers],
            "warnings": self.warnings,
        }


class _DiscoveryParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.forms: list[tuple[str, str | None]] = []
        self.links: list[str] = []
        self._current_form_action: str | None = None
        self._current_form_has_search_input = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): value or "" for key, value in attrs}
        if tag.lower() == "form":
            self._current_form_action = attributes.get("action") or self.base_url
            self._current_form_has_search_input = False
            return
        if tag.lower() == "input" and self._current_form_action:
            name = (attributes.get("name") or "").lower()
            input_type = (attributes.get("type") or "").lower()
            placeholder = (attributes.get("placeholder") or "").lower()
            haystack = f"{name} {input_type} {placeholder}"
            if any(token in haystack for token in ("q", "query", "search", "busca", "termo", "produto")):
                self._current_form_has_search_input = True
                self.forms.append((urljoin(self.base_url, self._current_form_action), name or None))
        if tag.lower() == "a":
            href = attributes.get("href")
            if href:
                self.links.append(urljoin(self.base_url, href))

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "form":
            self._current_form_action = None
            self._current_form_has_search_input = False


class AutoSiteAnalyzer:
    """Analisa um site público e extrai ofertas visíveis sem adaptador específico.

    O algoritmo é propositalmente conservador:
    1. usa dados estruturados quando o próprio site os expõe;
    2. descobre formulários/rotas públicas de busca;
    3. tenta extrair cartões HTML com preço visível;
    4. interrompe em login, CAPTCHA, HTTP 401/403/429 ou bloqueio detectado.
    """

    COMMON_SEARCH_PATHS = (
        "/search?q={query}",
        "/busca?q={query}",
        "/busca?termo={query}",
        "/pesquisa?termo={query}",
        "/catalogsearch/result/?q={query}",
        "/linx/search/?terms={query}",
    )

    def __init__(
        self,
        http: SafeHttpClient | None = None,
        provider_name: str = "Análise automática",
        max_pages: int = 6,
    ) -> None:
        self.http = http or SafeHttpClient()
        self.provider_name = provider_name
        self.max_pages = max(1, min(max_pages, 20))

    def analyze(self, site_url: str, query: str | None = None) -> SiteAnalysis:
        normalized_url = self._normalize_site_url(site_url)
        warnings: list[str] = []
        searched_urls: list[str] = []
        discovered = self._discover_searches(normalized_url, query, warnings)
        candidate_urls = [normalized_url]
        candidate_urls.extend(item.url for item in discovered)
        offers: list[Offer] = []
        product_query = ProductQuery(
            id="auto",
            name=query or normalized_url,
            category="não informado",
            terms=(query,) if query else (normalized_url,),
        )

        for url in self._dedupe(candidate_urls)[: self.max_pages]:
            try:
                response = self.http.get(url, accept="text/html")
            except AccessRestricted:
                raise
            except Exception as exc:  # noqa: BLE001 - falha por página não deve abortar o site todo
                warnings.append(f"Falha ao consultar {url}: {exc}")
                continue
            searched_urls.append(response.url)
            body = response.text()
            extracted = self._extract_from_response(
                body=body,
                page_url=response.url,
                content_type=getattr(response, "content_type", "text/html"),
                query=product_query,
            )
            offers.extend(extracted)

        return SiteAnalysis(
            site_url=normalized_url,
            query=query,
            searched_urls=searched_urls,
            discovered_searches=discovered,
            offers=self._dedupe_offers(offers),
            warnings=warnings,
        )

    def _discover_searches(
        self,
        site_url: str,
        query: str | None,
        warnings: list[str],
    ) -> list[DiscoveredSearch]:
        if not query:
            return []
        searches: list[DiscoveredSearch] = []
        encoded = quote_plus(query)
        for path in self.COMMON_SEARCH_PATHS:
            searches.append(DiscoveredSearch(urljoin(site_url, path.format(query=encoded)), "rota comum"))
        try:
            home = self.http.get(site_url, accept="text/html")
        except AccessRestricted:
            raise
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Não foi possível analisar a página inicial: {exc}")
            return searches
        parser = _DiscoveryParser(site_url)
        parser.feed(home.text())
        for action, field_name in parser.forms:
            separator = "&" if "?" in action else "?"
            field = field_name or "q"
            searches.append(DiscoveredSearch(f"{action}{separator}{field}={encoded}", "formulário de busca"))
        for link in parser.links:
            lowered = link.lower()
            if any(token in lowered for token in ("search", "busca", "pesquisa")):
                separator = "&" if "?" in link else "?"
                searches.append(DiscoveredSearch(f"{link}{separator}q={encoded}", "link de busca"))
        return list(self._dedupe_searches(searches))

    def _extract_from_response(
        self,
        body: str,
        page_url: str,
        content_type: str,
        query: ProductQuery,
    ) -> list[Offer]:
        normalized_content_type = content_type.lower()
        if "manifest" in normalized_content_type:
            return []
        if "json" in normalized_content_type:
            offers = self._extract_from_json(body, page_url, query)
            if offers:
                return offers
        offers = extract_jsonld_offers(body, self.provider_name, query.id, page_url)
        if offers:
            return offers
        return self._extract_from_visible_html(body, page_url, query)

    def _extract_from_json(self, body: str, page_url: str, query: ProductQuery) -> list[Offer]:
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return []
        offers: list[Offer] = []
        for item in self._walk_json(payload):
            if not isinstance(item, dict):
                continue
            cash_value = self._first_present(
                item,
                ("cash_price", "preco_a_vista", "preco_pix", "salePrice", "sale_price", "preco_venda", "price", "preco"),
            )
            installment_value = self._first_present(
                item,
                ("installment_price", "preco_parcelado", "parcel_price", "regularPrice", "listPrice"),
            )
            title = self._first_present(item, ("name", "nome", "title", "produto", "description"))
            if cash_value in (None, "") or not title:
                continue
            try:
                cash_price = parse_brl_price(cash_value)
            except ValueError:
                continue
            installment_price = self._optional_price(installment_value)
            package = self._first_present(item, ("package", "embalagem", "size", "description"))
            url = self._first_present(item, ("url", "link", "productUrl", "href")) or page_url
            availability = self._first_present(item, ("stock", "estoque", "availability", "available", "isAvailable"))
            shipping = self._optional_price(self._first_present(item, ("shipping", "frete")))
            available = self._is_available(availability)
            offers.append(Offer(
                provider=self.provider_name,
                query_id=query.id,
                title=str(title),
                price=installment_price or cash_price,
                cash_price=cash_price,
                installment_price=installment_price,
                installment_details=self._string_or_none(
                    self._first_present(item, ("installment_details", "parcelamento", "installments"))
                ),
                discount_condition=self._string_or_none(
                    self._first_present(item, ("discount_condition", "condicao_desconto", "discount"))
                ),
                url=urljoin(page_url, str(url)),
                brand=self._string_or_none(self._first_present(item, ("brand", "marca"))),
                code=self._string_or_none(self._first_present(item, ("codigo", "code", "reference"))),
                sku=self._string_or_none(self._first_present(item, ("sku", "SKU"))),
                ean=self._string_or_none(self._first_present(item, ("ean", "gtin", "gtin13", "barcode"))),
                package=self._string_or_none(package),
                unit_price=calculate_unit_price(cash_price, str(package) if package else None),
                shipping=shipping,
                stock=self._string_or_none(availability),
                available=available,
                metadata={"source": "auto_json"},
            ))
        return offers

    def _extract_from_visible_html(self, body: str, page_url: str, query: ProductQuery) -> list[Offer]:
        text = re.sub(r"<script[\s\S]*?</script>", " ", body, flags=re.IGNORECASE)
        text = re.sub(r"<style[\s\S]*?</style>", " ", text, flags=re.IGNORECASE)
        chunks = self._product_blocks(text)
        chunks.extend(re.split(r"</(?:article|li|div|section)>", text, flags=re.IGNORECASE))
        offers: list[Offer] = []
        for chunk in chunks:
            if "R$" not in chunk:
                continue
            price_match = PRICE_RE.search(chunk)
            if not price_match:
                continue
            visible = self._clean_html(chunk)
            if query.terms[0] and not self._is_relevant(visible, query.terms[0]):
                continue
            prices = self._price_fields_from_visible(visible)
            if prices is None:
                continue
            price, list_price, cash_price, installment_price, installment_details, discount_condition = prices
            title = self._title_from_chunk(chunk, visible)
            package_match = PACKAGE_RE.search(visible)
            package = package_match.group(0) if package_match else None
            href = self._href_from_chunk(chunk) or page_url
            stock = self._stock_from_text(visible)
            offers.append(Offer(
                provider=self.provider_name,
                query_id=query.id,
                title=title,
                price=price,
                list_price=list_price,
                cash_price=cash_price,
                installment_price=installment_price,
                installment_details=installment_details,
                discount_condition=discount_condition,
                url=urljoin(page_url, href),
                package=package,
                unit_price=calculate_unit_price(cash_price, package),
                stock=stock,
                available=self._is_available(stock),
                metadata={"source": "auto_html"},
            ))
        return offers

    @staticmethod
    def _product_blocks(html: str) -> list[str]:
        starts = [
            match.start()
            for match in re.finditer(
                r"<(?:article|li|div|section)\b[^>]*class=[\"'](?:[^\"']*\s)?product(?:\s[^\"']*)?[\"']",
                html,
                flags=re.IGNORECASE,
            )
        ]
        if not starts:
            return []
        starts.append(len(html))
        return [html[starts[index]:starts[index + 1]] for index in range(len(starts) - 1)]

    @staticmethod
    def _normalize_site_url(site_url: str) -> str:
        site_url = site_url.strip()
        if not site_url or any(char.isspace() for char in site_url):
            raise ValueError("Informe uma URL válida, ex.: https://www.site.com.br/")
        parsed = urlparse(site_url)
        if not parsed.scheme:
            site_url = f"https://{site_url}"
            parsed = urlparse(site_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Informe uma URL válida, ex.: https://www.site.com.br/")
        if parsed.path in ("", "/") and not parsed.query and not site_url.endswith("/"):
            return f"{site_url}/"
        return site_url

    @staticmethod
    def _clean_html(value: str) -> str:
        without_tags = re.sub(r"<[^>]+>", " ", value)
        return re.sub(r"\s+", " ", unescape(without_tags)).strip()

    @staticmethod
    def _href_from_chunk(chunk: str) -> str | None:
        match = re.search(r'href=["\']([^"\']+)["\']', chunk, flags=re.IGNORECASE)
        return unescape(match.group(1)) if match else None

    @staticmethod
    def _title_from_chunk(chunk: str, visible: str) -> str:
        title_match = re.search(
            r"(?:title|aria-label)=['\"]([^'\"]+)['\"]",
            chunk,
            flags=re.IGNORECASE,
        )
        if title_match:
            return unescape(title_match.group(1)).strip()
        price_match = PRICE_RE.search(visible)
        title = visible[: price_match.start()].strip(" -|") if price_match else visible
        return title[:180] or "não informado"

    @staticmethod
    def _price_fields_from_visible(
        visible: str,
    ) -> tuple[Decimal, Decimal | None, Decimal, Decimal | None, str | None, str | None] | None:
        matches = list(PRICE_RE.finditer(visible))
        parsed: list[tuple[re.Match[str], Decimal]] = []
        for match in matches:
            try:
                parsed.append((match, parse_brl_price(match.group(0))))
            except ValueError:
                continue
        if not parsed:
            return None

        cash_price = None
        list_price = None
        installment_price = None
        discount_condition = None
        installment_details = None
        for match, value in parsed:
            context = visible[max(0, match.start() - 70): match.end() + 70].lower()
            before = visible[max(0, match.start() - 30): match.start()].lower()
            if re.search(r"\b\d+\s*x\s*(?:de)?\s*$|parcela\s*$|parcelado\s*$", before):
                installment_price = installment_price or value
                detail = re.search(
                    r"\b\d+\s*x\s*(?:de\s*)?R\$\s*(?:\d{1,3}(?:\.\d{3})*|\d+)(?:,\d{2})?",
                    context,
                )
                installment_details = installment_details or (detail.group(0) if detail else None)
                continue
            if re.search(r"\bde\s*$", before):
                list_price = list_price or value
                continue
            if any(token in context for token in ("pix", "à vista", "a vista", "boleto", "desconto")):
                cash_price = cash_price or value
                discount_condition = discount_condition or visible[max(0, match.start() - 40): match.end() + 40].strip()

        cash_price = cash_price or parsed[0][1]
        if list_price == cash_price:
            list_price = None
        return installment_price or cash_price, list_price, cash_price, installment_price, installment_details, discount_condition

    @staticmethod
    def _stock_from_text(text: str) -> str | None:
        lowered = text.lower()
        if any(token in lowered for token in ("indispon", "fora de estoque", "esgotado")):
            return "indisponÃ­vel"
        if any(token in lowered for token in ("dispon", "em estoque", "pronta entrega")):
            return "disponÃ­vel"
        return None

    @staticmethod
    def _is_relevant(text: str, query: str) -> bool:
        normalized_query = AutoSiteAnalyzer._normalize_text(query)
        words = [word for word in re.findall(r"\w{3,}", normalized_query) if not word.isdigit()]
        if not words:
            return True
        lowered = AutoSiteAnalyzer._normalize_text(text)
        return any(word in lowered for word in words)

    @staticmethod
    def _normalize_text(value: str) -> str:
        normalized = unicodedata.normalize("NFKD", value or "")
        return "".join(char for char in normalized if not unicodedata.combining(char)).lower()

    @staticmethod
    def _first_present(item: dict, keys: Iterable[str]):
        for key in keys:
            if key in item and item[key] not in (None, ""):
                value = item[key]
                if isinstance(value, dict):
                    return value.get("name") or value.get("nome") or value.get("value")
                return value
        return None

    @staticmethod
    def _optional_price(value) -> Decimal | None:
        if value in (None, ""):
            return None
        try:
            return parse_brl_price(value)
        except ValueError:
            return None

    @staticmethod
    def _is_available(value) -> bool:
        if value in (None, ""):
            return True
        if isinstance(value, bool):
            return value
        lowered = str(value).lower()
        return not any(token in lowered for token in ("indispon", "fora de estoque", "outofstock", "soldout", "esgotado"))

    @staticmethod
    def _string_or_none(value) -> str | None:
        return str(value) if value not in (None, "") else None

    @classmethod
    def _walk_json(cls, value):
        if isinstance(value, list):
            for item in value:
                yield from cls._walk_json(item)
        elif isinstance(value, dict):
            yield value
            for item in value.values():
                yield from cls._walk_json(item)

    @staticmethod
    def _dedupe(values: Iterable[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for value in values:
            if value not in seen:
                seen.add(value)
                result.append(value)
        return result

    @staticmethod
    def _dedupe_searches(values: Iterable[DiscoveredSearch]) -> Iterable[DiscoveredSearch]:
        seen: set[str] = set()
        for value in values:
            if value.url in seen:
                continue
            seen.add(value.url)
            yield value

    @staticmethod
    def _dedupe_offers(offers: Iterable[Offer]) -> list[Offer]:
        seen: set[tuple[str, str, Decimal]] = set()
        result: list[Offer] = []
        for offer in offers:
            key = (offer.title.lower(), offer.url, offer.price)
            if key in seen:
                continue
            seen.add(key)
            result.append(offer)
        return result
