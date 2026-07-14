from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Mapping

from .models import Offer, ProductQuery


class PriceProvider(ABC):
    """Contrato que todo adaptador de site deve implementar."""

    def __init__(self, name: str, settings: Mapping[str, Any] | None = None) -> None:
        self.name = name
        self.settings = dict(settings or {})

    @abstractmethod
    def search(self, query: ProductQuery) -> list[Offer]:
        """Retorna ofertas normalizadas para um produto."""
