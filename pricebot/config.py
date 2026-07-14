from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import ProductQuery


VALID_INTEGRATIONS = {"api", "structured_data", "html"}
VALID_SITE_STATUS = {"active", "inactive"}


def read_json(path: str | Path) -> Any:
    with Path(path).open(encoding="utf-8") as file:
        return json.load(file)


def write_json(path: str | Path, payload: Any) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_products(path: str | Path) -> list[ProductQuery]:
    products = read_json(path)
    return [
        ProductQuery(
            id=item["id"],
            name=item["name"],
            category=item["category"],
            terms=tuple(item.get("terms") or [item["name"]]),
            brand=item.get("brand"),
            code=item.get("code"),
            sku=item.get("sku"),
            ean=item.get("ean"),
            package=item.get("package"),
            model=item.get("model"),
            attributes=item.get("specifications", {}),
        )
        for item in products
    ]


def filter_products(products: list[ProductQuery], selected_ids: list[str] | None) -> list[ProductQuery]:
    if not selected_ids:
        return products
    wanted = set(selected_ids)
    found = {product.id for product in products if product.id in wanted}
    missing = sorted(wanted - found)
    if missing:
        raise ValueError(f"Produto(s) não cadastrado(s): {', '.join(missing)}")
    return [product for product in products if product.id in wanted]


def add_product(path: str | Path, product: dict[str, Any]) -> dict[str, Any]:
    products = read_json(path)
    if any(item["id"] == product["id"] for item in products):
        raise ValueError(f"Produto já cadastrado: {product['id']}")
    products.append(product)
    write_json(path, products)
    return product


def validate_sites(sites: list[dict[str, Any]]) -> None:
    for site in sites:
        missing = {"name", "url", "integration_type", "status"} - site.keys()
        if missing:
            raise ValueError(f"Site sem campos obrigatórios: {', '.join(sorted(missing))}")
        if site["integration_type"] not in VALID_INTEGRATIONS:
            raise ValueError(f"Tipo de integração inválido: {site['integration_type']}")
        if site["status"] not in VALID_SITE_STATUS:
            raise ValueError(f"Status de site inválido: {site['status']}")


def load_sites(path: str | Path) -> list[dict[str, Any]]:
    sites = read_json(path)
    validate_sites(sites)
    return sites


def filter_sites(sites: list[dict[str, Any]], selected_ids: list[str] | None) -> list[dict[str, Any]]:
    if not selected_ids:
        return sites
    wanted = set(selected_ids)
    found = {site.get("id") for site in sites if site.get("id") in wanted}
    missing = sorted(wanted - found)
    if missing:
        raise ValueError(f"Site(s) não cadastrado(s): {', '.join(missing)}")
    return [site for site in sites if site.get("id") in wanted]


def add_site(path: str | Path, site: dict[str, Any]) -> dict[str, Any]:
    sites = read_json(path)
    if any(item.get("id") == site["id"] for item in sites):
        raise ValueError(f"Site já cadastrado: {site['id']}")
    updated = sites + [site]
    validate_sites(updated)
    write_json(path, updated)
    return site
