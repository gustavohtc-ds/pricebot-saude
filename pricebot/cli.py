from __future__ import annotations

import argparse
import json
import logging
import re
import unicodedata
from datetime import datetime
from pathlib import Path

from .analyzer import AutoSiteAnalyzer
from .config import add_product, add_site, filter_products, filter_sites, load_products, load_sites
from .exporters import (
    export_category_history,
    export_category_table,
    export_comparison_history,
    export_comparative_table,
    export_csv,
    export_json,
    export_offers_csv,
    export_offers_json,
    export_offers_xlsx,
    export_xlsx,
)
from .models import Offer, ProductQuery
from .registry import build_providers
from .service import ComparisonService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Pesquisa e compara preços em provedores configurados.")
    parser.add_argument("--products", default="config/products.json")
    parser.add_argument("--sites", default="config/sites.json")
    parser.add_argument("--output", default="outputs/comparison")
    parser.add_argument(
        "--history-dir",
        default="outputs/historico",
        help="Pasta dos CSVs cumulativos, um arquivo por item.",
    )
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO")
    parser.add_argument("--log-file", default="outputs/pricebot.log")
    parser.add_argument("--analyze-site", help="Analisa um site público e tenta extrair preços visíveis.")
    parser.add_argument("--query", help="Produto/termo usado na análise automática do site.")
    parser.add_argument("--analyze-output", default="outputs/site_analysis.json")
    parser.add_argument("--category-search", help="Busca todos os produtos de uma categoria, ex.: descartaveis>mascara.")
    parser.add_argument("--category-id", default="categoria", help="ID usado nos resultados da busca por categoria.")

    parser.add_argument("--item", help="Produto avulso para pesquisar sem editar config/products.json.")
    parser.add_argument("--only-product", action="append", help="ID de produto cadastrado para pesquisar. Pode repetir.")
    parser.add_argument("--only-site", action="append", help="ID de site cadastrado para pesquisar. Pode repetir.")
    parser.add_argument("--category", default="não informado", help="Categoria do produto avulso/cadastrado.")
    parser.add_argument("--brand", help="Marca esperada do produto.")
    parser.add_argument("--code", help="Código de referência esperado do produto.")
    parser.add_argument("--sku", help="SKU esperado do produto.")
    parser.add_argument("--ean", help="EAN/GTIN esperado do produto.")
    parser.add_argument("--package", help="Embalagem esperada, ex.: 'Caixa com 50 unidades'.")
    parser.add_argument("--model", help="Modelo esperado do produto.")
    parser.add_argument("--terms", help="Termos de busca separados por vírgula.")
    parser.add_argument("--product-id", help="ID usado ao cadastrar um produto.")
    parser.add_argument("--add-product", action="store_true", help="Cadastra o produto em config/products.json.")

    parser.add_argument("--add-site", action="store_true", help="Cadastra um site em config/sites.json.")
    parser.add_argument("--site-id", help="ID usado ao cadastrar um site.")
    parser.add_argument("--site-name", help="Nome do site para cadastro.")
    parser.add_argument("--site-url", help="URL base do site para cadastro.")
    parser.add_argument("--site-adapter", default="scrapers.auto:AutoDiscoveryAdapter", help="Adaptador do site.")
    parser.add_argument("--site-integration", choices=("api", "structured_data", "html"), default="structured_data")
    parser.add_argument("--site-status", choices=("active", "inactive"), default="active")
    parser.add_argument("--api-allowed", action="store_true", help="Permite API pública/autorizada no site cadastrado.")
    return parser


def split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def product_payload_from_args(args: argparse.Namespace) -> dict:
    if not args.product_id:
        raise ValueError("Informe --product-id para cadastrar um produto.")
    if not args.item:
        raise ValueError("Informe --item com o nome do produto.")
    return {
        "id": args.product_id,
        "name": args.item,
        "brand": args.brand,
        "code": args.code,
        "sku": args.sku,
        "ean": args.ean,
        "package": args.package,
        "model": args.model,
        "category": args.category,
        "terms": split_csv(args.terms) or [args.item],
        "specifications": {},
    }


def site_payload_from_args(args: argparse.Namespace) -> dict:
    if not args.site_id:
        raise ValueError("Informe --site-id para cadastrar um site.")
    if not args.site_name:
        raise ValueError("Informe --site-name para cadastrar um site.")
    if not args.site_url:
        raise ValueError("Informe --site-url para cadastrar um site.")
    site_url = AutoSiteAnalyzer._normalize_site_url(args.site_url)
    methods = ["structured_data", "html"]
    if args.api_allowed or args.site_integration == "api":
        methods.insert(0, "api")
    return {
        "id": args.site_id,
        "name": args.site_name,
        "url": site_url,
        "integration_type": args.site_integration,
        "status": args.site_status,
        "adapter": args.site_adapter,
        "settings": {
            "methods": methods,
            "api_allowed": args.api_allowed,
            "timeout_seconds": 20,
            "max_attempts": 2,
            "retry_delay_seconds": 1,
            "max_pages": 6,
        },
    }


def products_from_args(args: argparse.Namespace) -> list[ProductQuery]:
    if not args.item:
        return filter_products(load_products(args.products), args.only_product)
    return [
        ProductQuery(
            id="item-avulso",
            name=args.item,
            category=args.category,
            terms=tuple(split_csv(args.terms) or [args.item]),
            brand=args.brand,
            code=args.code,
            sku=args.sku,
            ean=args.ean,
            package=args.package,
            model=args.model,
        )
    ]


def search_category(providers, category_path: str, category_id: str):
    offers = []
    failures = []
    fallback_query = ProductQuery(
        id=category_id,
        name=category_path,
        category=category_path,
        terms=(category_path,),
    )
    for provider in providers:
        try:
            operation = getattr(provider, "search_category", None)
            found = operation(category_path, category_id) if operation else provider.search(fallback_query)
            offers.extend(offer for offer in found if offer.available and category_offer_matches(category_path, offer))
        except Exception as exc:  # noqa: BLE001 - uma loja com falha não deve parar as demais
            failures.append((provider.name, str(exc)))
    offers.sort(key=lambda offer: (offer.total_price, offer.title.lower(), offer.provider))
    return offers, failures


def category_offer_matches(category_path: str, offer: Offer) -> bool:
    category_key = _category_key(category_path)
    if category_key != "mascara":
        return True
    if offer.url.lower().split("?", 1)[0].endswith("/manifest.json"):
        return False
    title = _category_key(offer.title)
    include_terms = (
        "mascara descartavel",
        "mascara cirurgica",
        "mascara tripla",
        "descartavel tripla",
        "tripla descartavel",
        "com elastico",
        "com tiras",
        "clip nasal",
        "clipe nasal",
        "mascara de tecido",
        "mascara antiviral",
        "pff2",
        "respirador facial",
    )
    exclude_terms = (
        "capilar",
        "cabelo",
        "hidroplastica",
        "phallebeauty",
        "eudora",
        "siage",
        "salon line",
        "espacador",
        "escudo facial",
        "protetor facial",
        "lupa",
    )
    return "mascara" in title and any(term in title for term in include_terms) and not any(
        term in title for term in exclude_terms
    )


def _category_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    without_accents = "".join(char for char in normalized if not unicodedata.combining(char))
    key = re.sub(r"\s+", " ", without_accents.strip().lower()).replace(">", " ")
    aliases = {
        "mascaras": "mascara",
        "descartaveis mascara": "mascara",
        "descartaveis mascaras": "mascara",
        "mascaras descartaveis": "mascara",
        "mascara descartavel": "mascara",
    }
    return aliases.get(key, key)


def main() -> int:
    args = build_parser().parse_args()
    searched_at = datetime.now().astimezone()
    log_path = Path(args.log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(log_path, encoding="utf-8")],
    )
    try:
        if args.add_product:
            product = add_product(args.products, product_payload_from_args(args))
            print(f"Produto cadastrado: {product['id']} - {product['name']}")
            return 0

        if args.add_site:
            site = add_site(args.sites, site_payload_from_args(args))
            print(f"Site cadastrado: {site['id']} - {site['name']}")
            return 0
    except ValueError as exc:
        print(f"Erro: {exc}")
        return 2

    if args.analyze_site:
        try:
            analysis = AutoSiteAnalyzer().analyze(args.analyze_site, args.query)
        except ValueError as exc:
            print(f"Erro: {exc}")
            return 2
        output = Path(args.analyze_output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(analysis.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        history_path = export_category_history(
            analysis.offers,
            args.history_dir,
            "item-avulso",
            args.query or args.analyze_site,
            searched_at,
        )
        print(f"Historico atualizado: {history_path}")
        print(f"Análise concluída: {len(analysis.offers)} ofertas em {output}.")
        for offer in analysis.offers[:10]:
            print(f"- {offer.title}: R$ {offer.price} ({offer.url})")
        return 0

    try:
        providers = build_providers(filter_sites(load_sites(args.sites), args.only_site))
        if args.category_search:
            offers, failures = search_category(providers, args.category_search, args.category_id)
            output = Path(args.output)
            export_offers_json(offers, output.with_suffix(".json"))
            export_offers_csv(offers, output.with_suffix(".csv"))
            export_offers_xlsx(offers, output.with_suffix(".xlsx"))
            history_path = export_category_history(
                offers, args.history_dir, args.category_id, args.category_search, searched_at, failures
            )
            table = export_category_table(offers, output.with_suffix(".md"))
            print(f"Historico atualizado: {history_path}")
            print(f"Concluído: {len(offers)} ofertas de categoria; {len(failures)} falhas.")
            for provider, error in failures:
                print(f"- Falha em {provider}: {error}")
            print(table)
            return 0
        products = products_from_args(args)
    except ValueError as exc:
        print(f"Erro: {exc}")
        return 2
    if not providers:
        print("Nenhum site habilitado. Adicione um adaptador em config/sites.json.")
        return 0

    result = ComparisonService(providers).compare(products)
    output = Path(args.output)
    export_json(result, output.with_suffix(".json"))
    export_csv(result, output.with_suffix(".csv"))
    export_xlsx(result, output.with_suffix(".xlsx"))
    history_paths = export_comparison_history(result, args.history_dir, searched_at)
    table = export_comparative_table(result, output.with_suffix(".md"))
    print(f"Historico atualizado: {', '.join(str(path) for path in history_paths)}")
    print(f"Concluído: {len(result.offers)} ofertas; {len(result.failures)} falhas.")
    print(table)
    return 0
