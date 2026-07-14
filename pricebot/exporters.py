from __future__ import annotations

import csv
import json
import re
import unicodedata
import zipfile
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.sax.saxutils import escape

from .matching import MatchAssessment
from .models import Offer
from .service import ComparisonResult

MISSING = "nÃ£o informado"
CSV_DELIMITER = ";"
NUMERIC_FIELDS = {
    "match_score",
    "preco",
    "preco_original",
    "preco_a_vista",
    "preco_parcelado",
    "preco_unitario",
    "frete",
}


def assessment_to_dict(assessment: MatchAssessment) -> dict:
    return {
        "query_id": assessment.query_id,
        "provider": assessment.provider,
        "classification": assessment.classification.value,
        "match_score": assessment.score,
        "match_reasons": list(assessment.reasons),
        "offer": assessment.offer.to_dict() if assessment.offer else None,
    }


def export_json(result: ComparisonResult, path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "results": [assessment_to_dict(item) for item in result.assessments],
        "failures": [asdict(failure) for failure in result.failures],
    }
    destination.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _csv_row(assessment: MatchAssessment) -> dict:
    offer = assessment.offer.to_dict() if assessment.offer else {}
    missing = "não informado"
    return {
        "query_id": assessment.query_id,
        "classification": assessment.classification.value,
        "match_score": assessment.score,
        "match_reasons": " | ".join(assessment.reasons),
        "produto": offer.get("title", missing),
        "site": assessment.provider,
        "preco": offer.get("price", missing),
        "preco_original": offer.get("list_price", missing),
        "preco_a_vista": offer.get("cash_price", missing),
        "preco_parcelado": offer.get("installment_price", missing),
        "parcelamento": offer.get("installment_details", missing),
        "condicao_desconto": offer.get("discount_condition", missing),
        "embalagem": offer.get("package", missing),
        "preco_unitario": offer.get("unit_price", missing),
        "estoque": offer.get("stock", missing),
        "frete": offer.get("shipping", missing),
        "url_direta": offer.get("url", missing),
        "data_consulta": offer.get("collected_at", missing),
        "moeda": offer.get("currency", missing),
        "marca": offer.get("brand", missing),
        "codigo": offer.get("code", missing),
        "sku": offer.get("sku", missing),
        "ean": offer.get("ean", missing),
        "modelo": offer.get("model", missing),
        "especificacoes": json.dumps(offer.get("specifications", {}), ensure_ascii=False),
    }


def export_csv(result: ComparisonResult, path: str | Path) -> None:
    rows = [_csv_row(item) for item in result.assessments]
    fields = _comparison_fields(result)
    _write_csv(rows, fields, path)


def _comparison_fields(result: ComparisonResult) -> list[str]:
    if result.assessments:
        return list(_csv_row(result.assessments[0]).keys())
    return [
        "query_id", "classification", "match_score", "match_reasons", "produto", "site",
        "preco", "preco_original", "preco_a_vista", "preco_parcelado", "parcelamento", "condicao_desconto",
        "embalagem", "preco_unitario", "estoque", "frete", "url_direta", "data_consulta",
        "moeda", "marca", "codigo", "sku", "ean", "modelo", "especificacoes",
    ]


def _write_csv(rows: list[dict], fields: list[str], path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields, delimiter=CSV_DELIMITER)
        writer.writeheader()
        writer.writerows(_excel_csv_rows(rows, fields))


def _append_csv(rows: list[dict], fields: list[str], path: str | Path) -> None:
    """Acrescenta linhas a um CSV sem repetir o cabecalho existente."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    has_content = destination.exists() and destination.stat().st_size > 0
    encoding = "utf-8" if has_content else "utf-8-sig"
    with destination.open("a", newline="", encoding=encoding) as file:
        writer = csv.DictWriter(file, fieldnames=fields, delimiter=CSV_DELIMITER)
        if not has_content:
            writer.writeheader()
        writer.writerows(_excel_csv_rows(rows, fields))


def _excel_csv_rows(rows: list[dict], fields: list[str]) -> list[dict]:
    """Formata somente numeros decimais para o padrao aceito pelo Excel pt-BR."""
    return [
        {
            field: _excel_decimal(row.get(field)) if field in NUMERIC_FIELDS else row.get(field)
            for field in fields
        }
        for row in rows
    ]


def _excel_decimal(value):
    if value in (None, "", MISSING):
        return value
    try:
        number = Decimal(str(value).replace(",", "."))
    except (InvalidOperation, ValueError):
        return value
    return format(number, "f").replace(".", ",")


def _history_name(item_id: str, item_name: str) -> str:
    source = item_name if item_id == "item-avulso" else item_id
    normalized = unicodedata.normalize("NFKD", source or item_id)
    ascii_name = "".join(char for char in normalized if not unicodedata.combining(char))
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", ascii_name).strip("_").lower()
    return slug or "item"


def _history_prefix(searched_at: datetime, item_id: str, item_name: str, status: str, error: str = "") -> dict:
    local_time = searched_at.astimezone()
    return {
        "pesquisa_id": local_time.isoformat(timespec="seconds"),
        "data_pesquisa": local_time.date().isoformat(),
        "hora_pesquisa": local_time.strftime("%H:%M:%S"),
        "item_id": item_id,
        "item_pesquisado": item_name,
        "status_pesquisa": status,
        "erro": error or MISSING,
    }


def export_comparison_history(
    result: ComparisonResult,
    directory: str | Path,
    searched_at: datetime,
) -> list[Path]:
    """Mantem um CSV cumulativo e independente para cada produto pesquisado."""
    history_dir = Path(directory)
    paths: list[Path] = []
    failures = {(failure.query_id, failure.provider): failure.error for failure in result.failures}
    comparison_fields = _comparison_fields(result)
    prefix_fields = [
        "pesquisa_id", "data_pesquisa", "hora_pesquisa", "item_id", "item_pesquisado",
        "status_pesquisa", "erro",
    ]
    for query in result.queries:
        assessments = [item for item in result.assessments if item.query_id == query.id]
        rows = []
        for assessment in assessments:
            status = "encontrado" if assessment.offer else "nao_encontrado"
            row = _history_prefix(
                searched_at,
                query.id,
                query.name,
                status,
                failures.get((query.id, assessment.provider), ""),
            )
            row.update(_csv_row(assessment))
            rows.append(row)
        if not rows:
            row = _history_prefix(searched_at, query.id, query.name, "nao_encontrado")
            row.update({field: MISSING for field in comparison_fields})
            row["query_id"] = query.id
            rows.append(row)
        path = history_dir / f"{_history_name(query.id, query.name)}.csv"
        _append_csv(rows, prefix_fields + comparison_fields, path)
        paths.append(path)
    return paths


def _column_name(index: int) -> str:
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _numeric_value(value) -> str | None:
    if value in (None, "", MISSING):
        return None
    try:
        number = Decimal(str(value).replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    return format(number, "f")


def _xlsx_cell(value, field: str, row: int, column: int) -> str:
    ref = f"{_column_name(column)}{row}"
    numeric = _numeric_value(value) if field in NUMERIC_FIELDS else None
    if numeric is not None:
        return f'<c r="{ref}"><v>{numeric}</v></c>'
    text = "" if value is None else str(value)
    return f'<c r="{ref}" t="inlineStr"><is><t>{escape(text)}</t></is></c>'


def _write_xlsx(rows: list[dict], fields: list[str], path: str | Path, sheet_name: str) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    all_rows = [dict(zip(fields, fields))] + rows
    max_row = max(1, len(all_rows))
    max_col = max(1, len(fields))
    dimension = f"A1:{_column_name(max_col)}{max_row}"
    sheet_rows = []
    for row_index, row in enumerate(all_rows, start=1):
        cells = "".join(
            _xlsx_cell(row.get(field, ""), field, row_index, column_index)
            for column_index, field in enumerate(fields, start=1)
        )
        sheet_rows.append(f'<row r="{row_index}">{cells}</row>')
    widths = "".join(
        f'<col min="{index}" max="{index}" width="{min(max(len(field) + 4, 12), 36)}" customWidth="1"/>'
        for index, field in enumerate(fields, start=1)
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<dimension ref="{dimension}"/><sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        '</sheetView></sheetViews>'
        f'<cols>{widths}</cols><sheetData>{"".join(sheet_rows)}</sheetData>'
        f'<autoFilter ref="{dimension}"/></worksheet>'
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>'
        ))
        archive.writestr("_rels/.rels", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>'
        ))
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/></Relationships>'
        ))
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def export_xlsx(result: ComparisonResult, path: str | Path) -> None:
    rows = [_csv_row(item) for item in result.assessments]
    _write_xlsx(rows, _comparison_fields(result), path, "Comparativo")


def comparative_table(result: ComparisonResult) -> str:
    query_names = {query.id: query.name for query in result.queries}
    lines = [
        "| Produto | Classificação | Melhor site | Preço à vista | Frete | Total | URL |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for query_id, assessment in result.best_by_product().items():
        if assessment is None or assessment.offer is None:
            lines.append(f"| {query_names[query_id]} | não encontrado | — | — | — | — | — |")
            continue
        offer = assessment.offer
        cash = offer.cash_price if offer.cash_price is not None else offer.price
        shipping = str(offer.shipping) if offer.shipping is not None else "não visível"
        lines.append(
            f"| {query_names[query_id]} | {assessment.classification.value} | {offer.provider} | "
            f"{cash} {offer.currency} | {shipping} | {offer.total_price} {offer.currency} | {offer.url} |"
        )
    return "\n".join(lines)


def export_comparative_table(result: ComparisonResult, path: str | Path) -> str:
    table = comparative_table(result)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(table + "\n", encoding="utf-8")
    return table


def export_offers_json(offers: list[Offer], path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {"offers": [offer.to_dict() for offer in offers]}
    destination.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _offer_row(offer: Offer) -> dict:
    data = offer.to_dict()
    return {
        "produto": data["title"],
        "site": data["provider"],
        "preco": data["price"],
        "preco_original": data["list_price"],
        "preco_a_vista": data["cash_price"],
        "preco_parcelado": data["installment_price"],
        "parcelamento": data["installment_details"],
        "condicao_desconto": data["discount_condition"],
        "embalagem": data["package"],
        "preco_unitario": data["unit_price"],
        "estoque": data["stock"],
        "frete": data["shipping"],
        "url_direta": data["url"],
        "data_consulta": data["collected_at"],
        "moeda": data["currency"],
        "marca": data["brand"],
        "codigo": data["code"],
        "sku": data["sku"],
        "ean": data["ean"],
        "modelo": data["model"],
        "categoria": data["specifications"].get("categoria", "não informado")
        if isinstance(data["specifications"], dict)
        else "não informado",
    }


def export_offers_csv(offers: list[Offer], path: str | Path) -> None:
    fields = list(_offer_row(offers[0]).keys()) if offers else [
        "produto", "site", "preco", "preco_original", "preco_a_vista", "preco_parcelado", "parcelamento",
        "condicao_desconto", "embalagem", "preco_unitario", "estoque", "frete",
        "url_direta", "data_consulta", "moeda", "marca", "codigo", "sku", "ean",
        "modelo", "categoria",
    ]
    _write_csv([_offer_row(offer) for offer in offers], fields, path)


def export_offers_xlsx(offers: list[Offer], path: str | Path) -> None:
    fields = list(_offer_row(offers[0]).keys()) if offers else [
        "produto", "site", "preco", "preco_original", "preco_a_vista", "preco_parcelado", "parcelamento",
        "condicao_desconto", "embalagem", "preco_unitario", "estoque", "frete",
        "url_direta", "data_consulta", "moeda", "marca", "codigo", "sku", "ean",
        "modelo", "categoria",
    ]
    _write_xlsx([_offer_row(offer) for offer in offers], fields, path, "Ofertas")


def export_category_history(
    offers: list[Offer],
    directory: str | Path,
    category_id: str,
    category_name: str,
    searched_at: datetime,
    failures: list[tuple[str, str]] | None = None,
) -> Path:
    """Mantem todas as coletas de uma categoria no mesmo CSV."""
    offer_fields = list(_offer_row(offers[0]).keys()) if offers else [
        "produto", "site", "preco", "preco_original", "preco_a_vista", "preco_parcelado",
        "parcelamento", "condicao_desconto", "embalagem", "preco_unitario", "estoque", "frete",
        "url_direta", "data_consulta", "moeda", "marca", "codigo", "sku", "ean", "modelo", "categoria",
    ]
    prefix_fields = [
        "pesquisa_id", "data_pesquisa", "hora_pesquisa", "item_id", "item_pesquisado",
        "status_pesquisa", "erro",
    ]
    rows = []
    for offer in offers:
        row = _history_prefix(searched_at, category_id, category_name, "encontrado")
        row.update(_offer_row(offer))
        rows.append(row)
    for provider, error in failures or []:
        row = _history_prefix(searched_at, category_id, category_name, "erro", error)
        row.update({field: MISSING for field in offer_fields})
        row["site"] = provider
        rows.append(row)
    if not rows:
        row = _history_prefix(searched_at, category_id, category_name, "nao_encontrado")
        row.update({field: MISSING for field in offer_fields})
        rows.append(row)
    path = Path(directory) / f"{_history_name(category_id, category_name)}.csv"
    _append_csv(rows, prefix_fields + offer_fields, path)
    return path


def category_table(offers: list[Offer]) -> str:
    lines = [
        "| Produto | Site | Preço à vista | Embalagem | Unitário | Estoque | URL |",
        "|---|---|---:|---|---:|---|---|",
    ]
    for offer in sorted(offers, key=lambda item: (item.total_price, item.title.lower())):
        cash = offer.cash_price if offer.cash_price is not None else offer.price
        unit = str(offer.unit_price) if offer.unit_price is not None else "não informado"
        package = offer.package or "não informado"
        stock = offer.stock or "não informado"
        lines.append(
            f"| {offer.title} | {offer.provider} | {cash} {offer.currency} | "
            f"{package} | {unit} | {stock} | {offer.url} |"
        )
    return "\n".join(lines)


def export_category_table(offers: list[Offer], path: str | Path) -> str:
    table = category_table(offers)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(table + "\n", encoding="utf-8")
    return table
