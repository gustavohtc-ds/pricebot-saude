from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import logging
from typing import Iterable

from .models import Offer, ProductQuery
from .matching import MatchAssessment, MatchClassification, classify_offer, not_found
from .ports import PriceProvider
from .errors import AccessRestricted


MATCH_PRIORITY = {
    MatchClassification.EXACT: 0,
    MatchClassification.PROBABLE: 1,
    MatchClassification.SIMILAR: 2,
    MatchClassification.NOT_FOUND: 3,
}


@dataclass(slots=True)
class SearchFailure:
    """Falha isolada em uma combinação de loja e produto."""

    provider: str
    query_id: str
    error: str
    kind: str = "adapter_error"


@dataclass(slots=True)
class ComparisonResult:
    """Ofertas, avaliações e falhas produzidas por uma pesquisa completa."""

    offers: list[Offer]
    failures: list[SearchFailure] = field(default_factory=list)
    assessments: list[MatchAssessment] = field(default_factory=list)
    queries: list[ProductQuery] = field(default_factory=list)

    def by_product(self, include_similar: bool = True) -> dict[str, list[Offer]]:
        grouped: dict[str, list[Offer]] = defaultdict(list)
        accepted = {MatchClassification.EXACT, MatchClassification.PROBABLE}
        if include_similar:
            accepted.add(MatchClassification.SIMILAR)
        for assessment in self.assessments:
            if assessment.offer and assessment.classification in accepted:
                grouped[assessment.query_id].append(assessment.offer)
        return {key: sorted(value, key=lambda item: item.total_price) for key, value in grouped.items()}

    def best_by_product(self) -> dict[str, MatchAssessment | None]:
        """Retorna a avaliação mais confiável e barata de cada produto."""

        result: dict[str, MatchAssessment | None] = {query.id: None for query in self.queries}
        accepted = {key: value for key, value in MATCH_PRIORITY.items() if key != MatchClassification.NOT_FOUND}
        for assessment in self.assessments:
            if not assessment.offer or assessment.classification not in accepted:
                continue
            current = result.get(assessment.query_id)
            current_key = (
                accepted[current.classification],
                current.offer.total_price,
            ) if current and current.offer else None
            candidate_key = (accepted[assessment.classification], assessment.offer.total_price)
            if current_key is None or candidate_key < current_key:
                result[assessment.query_id] = assessment
        return result


class ComparisonService:
    """Coordena as lojas sem permitir que uma falha interrompa toda a busca."""

    def __init__(self, providers: Iterable[PriceProvider]) -> None:
        self.providers = list(providers)

    def compare(self, queries: Iterable[ProductQuery]) -> ComparisonResult:
        logger = logging.getLogger("pricebot.orchestrator")
        offers: list[Offer] = []
        failures: list[SearchFailure] = []
        assessments: list[MatchAssessment] = []
        query_list = list(queries)
        for provider in self.providers:
            logger.info("Iniciando site: %s (%s produtos)", provider.name, len(query_list))
            for query_index, query in enumerate(query_list):
                try:
                    found = provider.search(query)
                    available = [offer for offer in found if offer.available]
                    classified = [classify_offer(query, offer) for offer in available]
                    relevant = [item for item in classified if item.classification != MatchClassification.NOT_FOUND]
                    if relevant:
                        assessments.extend(relevant)
                        offers.extend(item.offer for item in relevant if item.offer)
                    else:
                        assessments.append(not_found(provider.name, query.id))
                    logger.info("Site %s, produto %s: %s oferta(s) relevante(s)",
                                provider.name, query.id, len(relevant))
                except AccessRestricted as exc:
                    logger.warning("Site %s interrompido para %s: %s", provider.name, query.id, exc)
                    failures.append(SearchFailure(provider.name, query.id, str(exc), "access_restricted"))
                    assessments.append(not_found(provider.name, query.id))
                    for remaining in query_list[query_index + 1:]:
                        assessments.append(not_found(provider.name, remaining.id))
                    break
                except Exception as exc:  # um site indisponível não interrompe os demais
                    logger.exception("Falha no site %s para %s", provider.name, query.id)
                    failures.append(SearchFailure(provider.name, query.id, str(exc)))
                    assessments.append(not_found(provider.name, query.id))
        assessments.sort(
            key=lambda item: (
                item.query_id,
                MATCH_PRIORITY[item.classification],
                item.offer.total_price if item.offer else float("inf"),
                item.provider,
            )
        )
        offers.sort(key=lambda item: (item.query_id, item.total_price, item.provider))
        return ComparisonResult(offers, failures, assessments, query_list)
