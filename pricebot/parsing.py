from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from typing import Any, Iterable
from urllib.parse import urljoin, urlparse, urlunparse

from .models import Offer


def parse_brl_price(value: str | int | float | Decimal) -> Decimal:
    """Converte formatos brasileiros e valores JSON sem usar aproximação float."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    text = str(value).strip().replace("R$", "").replace("\u00a0", "").replace(" ", "")
    if not text:
        raise ValueError("Preço não informado")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif text.count(".") > 1:
        text = text.replace(".", "")
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Preço inválido: {value!r}") from exc


def package_quantity(package: str | None) -> int | None:
    if not package:
        return None
    patterns = (
        r"(?:caixa|cx|pacote|pct|embalagem)\s*(?:com\s+)?(\d+)\s*(?:unidades?|unid\.?|un|uds?)\b",
        r"\b(\d+)\s*(?:unidades?|unid\.?|un|uds?)\b",
    )
    normalized = package.lower()
    for pattern in patterns:
        match = re.search(pattern, normalized)
        if match:
            quantity = int(match.group(1))
            return quantity if quantity > 0 else None
    return None


def calculate_unit_price(price: Decimal, package: str | None) -> Decimal | None:
    quantity = package_quantity(package)
    if quantity is None:
        return None
    return (price / quantity).quantize(Decimal("0.01"))


class _JsonLdExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.documents: list[Any] = []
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
        try:
            self.documents.append(json.loads("".join(self._buffer)))
        except json.JSONDecodeError:
            pass


def _walk_jsonld(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, list):
        for item in value:
            yield from _walk_jsonld(item)
    elif isinstance(value, dict):
        kinds = value.get("@type", [])
        kinds = kinds if isinstance(kinds, list) else [kinds]
        if "Product" in kinds:
            yield value
        for item in value.values():
            if isinstance(item, (dict, list)):
                yield from _walk_jsonld(item)


def extract_jsonld_offers(
    html: str,
    provider: str,
    query_id: str,
    page_url: str,
) -> list[Offer]:
    extractor = _JsonLdExtractor()
    extractor.feed(html)
    results: list[Offer] = []
    for document in extractor.documents:
        for product in _walk_jsonld(document):
            raw_offers = product.get("offers") or []
            offers = raw_offers if isinstance(raw_offers, list) else [raw_offers]
            for raw_offer in offers:
                if not isinstance(raw_offer, dict) or raw_offer.get("price") in (None, ""):
                    continue
                try:
                    cash_price = parse_brl_price(raw_offer["price"])
                except ValueError:
                    continue
                installment_price, installment_details, discount_condition = _jsonld_price_specs(raw_offer)
                brand = product.get("brand")
                if isinstance(brand, dict):
                    brand = brand.get("name")
                package = product.get("size") or product.get("package") or _package_from_text(
                    str(product.get("description") or "")
                )
                availability = str(raw_offer.get("availability", ""))
                available = not availability.lower().endswith(("outofstock", "soldout", "discontinued"))
                results.append(Offer(
                    provider=provider,
                    query_id=query_id,
                    title=str(product.get("name") or "não informado"),
                    price=installment_price or cash_price,
                    cash_price=cash_price,
                    installment_price=installment_price,
                    installment_details=installment_details,
                    discount_condition=discount_condition,
                    url=_absolute_product_url(page_url, str(raw_offer.get("url") or product.get("url") or page_url)),
                    currency=str(raw_offer.get("priceCurrency") or "BRL"),
                    brand=str(brand) if brand else None,
                    sku=str(product["sku"]) if product.get("sku") else None,
                    ean=str(product.get("gtin13") or product.get("gtin") or "") or None,
                    model=str(product["model"]) if product.get("model") else None,
                    package=str(package) if package else None,
                    unit_price=calculate_unit_price(cash_price, str(package) if package else None),
                    stock="disponível" if available else "indisponível",
                    available=available,
                    metadata={"source": "json_ld"},
                ))
    return results


def _jsonld_price_specs(raw_offer: dict[str, Any]) -> tuple[Decimal | None, str | None, str | None]:
    specs = raw_offer.get("priceSpecification") or []
    specs = specs if isinstance(specs, list) else [specs]
    installment_price = None
    installment_details = None
    discount_condition = None
    for spec in specs:
        if not isinstance(spec, dict):
            continue
        description = str(spec.get("description") or "")
        component = str(spec.get("priceComponentType") or "")
        try:
            spec_price = parse_brl_price(spec["price"]) if spec.get("price") not in (None, "") else None
        except ValueError:
            spec_price = None
        if "Installment" in component and spec_price is not None:
            installment_price = spec_price
            quantity = spec.get("billingIncrement") or spec.get("eligibleQuantity") or 1
            installment_details = f"{quantity}x de R$ {spec_price}"
        elif description:
            discount_condition = description
    return installment_price, installment_details, discount_condition


def _package_from_text(value: str) -> str | None:
    match = re.search(
        r"(?:caixa|cx|pacote|pct|embalagem)\s*(?:com\s+)?\d+\s*(?:unidades?|un|uds?)",
        value,
        flags=re.IGNORECASE,
    )
    return match.group(0) if match else None


def _absolute_product_url(page_url: str, value: str) -> str:
    value = value.strip()
    if value.startswith("www."):
        return f"https://{value}"
    absolute = urljoin(page_url, value)
    parsed = urlparse(absolute)
    duplicated_host_prefix = f"/{parsed.netloc}/"
    if parsed.netloc and parsed.path.startswith(duplicated_host_prefix):
        parsed = parsed._replace(path=parsed.path[len(parsed.netloc) + 1:])
        return urlunparse(parsed)
    return absolute
