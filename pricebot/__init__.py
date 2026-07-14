"""Núcleo extensível para pesquisa e comparação de preços."""

from .models import Offer, ProductQuery
from .matching import MatchAssessment, MatchClassification
from .ports import PriceProvider
from .service import ComparisonService

__all__ = ["ComparisonService", "MatchAssessment", "MatchClassification", "Offer", "PriceProvider", "ProductQuery"]
