from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import Enum

from .models import Offer, ProductQuery


class MatchClassification(str, Enum):
    """Nível de confiança de que uma oferta representa o item procurado."""

    EXACT = "exact_match"
    PROBABLE = "probable_match"
    SIMILAR = "similar_product"
    NOT_FOUND = "not_found"


@dataclass(frozen=True, slots=True)
class MatchAssessment:
    provider: str
    query_id: str
    classification: MatchClassification
    score: float
    reasons: tuple[str, ...]
    offer: Offer | None = None


def normalize(value: str | None) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(char for char in text if not unicodedata.combining(char)).lower()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def same(left: str | None, right: str | None) -> bool:
    return bool(left and right and normalize(left) == normalize(right))


def classify_offer(query: ProductQuery, offer: Offer) -> MatchAssessment:
    """Compara identificadores e atributos sem confundir similar com idêntico."""

    reasons: list[str] = []
    score = 0.0
    conflicts: list[str] = []
    compared: list[str] = []
    matched: list[str] = []

    identifier_pairs = (
        ("EAN", query.ean, offer.ean),
        ("código", query.code, offer.code),
        ("SKU", query.sku, offer.sku),
    )
    identifier_match = False
    for label, expected, actual in identifier_pairs:
        if expected and actual:
            compared.append(label)
            if same(expected, actual):
                identifier_match = True
                matched.append(label)
            else:
                conflicts.append(label)

    title_score = SequenceMatcher(None, normalize(query.name), normalize(offer.title)).ratio()
    query_word_list = normalize(query.name).split()
    query_tokens = set(query_word_list)
    offer_tokens = set(normalize(offer.title).split())
    token_overlap = len(query_tokens & offer_tokens) / max(1, len(query_tokens | offer_tokens))
    primary_token_match = bool(query_word_list and query_word_list[0] in offer_tokens)
    score += title_score * 0.45
    reasons.append(f"similaridade do nome: {title_score:.0%}")
    if identifier_match:
        score += 0.35
        reasons.append("identificador confirmado: " + ", ".join(matched))

    fields = (
        ("marca", query.brand, offer.brand, 0.10),
        ("modelo", query.model, offer.model, 0.10),
        ("embalagem", query.package, offer.package, 0.10),
    )
    for label, expected, actual, weight in fields:
        if expected and actual:
            compared.append(label)
            if same(expected, actual):
                matched.append(label)
                score += weight
            else:
                conflicts.append(label)
                score -= weight

    requested_specs = {normalize(key): normalize(value) for key, value in query.attributes.items()}
    offered_specs = {normalize(key): normalize(value) for key, value in offer.specifications.items()}
    spec_compared = set(requested_specs) & set(offered_specs)
    spec_matches = {key for key in spec_compared if requested_specs[key] == offered_specs[key]}
    spec_conflicts = spec_compared - spec_matches
    if spec_compared:
        compared.append("especificações")
        ratio = len(spec_matches) / len(spec_compared)
        score += 0.10 * ratio
        if spec_matches:
            matched.append("especificações")
        if spec_conflicts:
            conflicts.append("especificações")

    protective_mask_terms = {"descartavel", "cirurgica", "cirurgico"}
    protective_offer_terms = {"descartavel", "cirurgica", "cirurgico", "tripla", "elastico", "tiras", "filtro", "pff2"}
    if query_tokens & protective_mask_terms and "mascara" in query_tokens:
        if "facial" in offer_tokens and not (offer_tokens & protective_offer_terms):
            conflicts.append("tipo de mascara")

    score = max(0.0, min(1.0, score))
    if conflicts:
        reasons.append("divergência: " + ", ".join(conflicts))
    if matched:
        reasons.append("campos compatíveis: " + ", ".join(dict.fromkeys(matched)))

    requested_details = [
        label for label, value in (
            ("marca", query.brand), ("modelo", query.model), ("embalagem", query.package)
        ) if value
    ]
    if query.attributes:
        requested_details.append("especificações")
    complete_details = all(label in compared and label not in conflicts for label in requested_details)

    hard_conflict = "tipo de mascara" in conflicts

    if hard_conflict:
        classification = MatchClassification.NOT_FOUND
    elif identifier_match and not conflicts and complete_details:
        classification = MatchClassification.EXACT
    elif not conflicts and score >= 0.65 and title_score >= 0.60:
        classification = MatchClassification.PROBABLE
    elif (
        identifier_match
        or title_score >= 0.65
        or (title_score >= 0.35 and (token_overlap >= 0.25 or primary_token_match))
    ):
        classification = MatchClassification.SIMILAR
    else:
        classification = MatchClassification.NOT_FOUND

    return MatchAssessment(offer.provider, query.id, classification, round(score, 4), tuple(reasons), offer)


def not_found(provider: str, query_id: str) -> MatchAssessment:
    return MatchAssessment(provider, query_id, MatchClassification.NOT_FOUND, 0.0, ("nenhuma oferta compatível",))
