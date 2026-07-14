from __future__ import annotations

import logging
import time
from urllib.error import HTTPError, URLError

from .errors import StrategyNotSupported
from .errors import AccessRestricted
from .http import SafeHttpClient
from .models import Offer, ProductQuery
from .ports import PriceProvider


class PrioritizedSiteAdapter(PriceProvider):
    """Base de adaptador com prioridade API, dados estruturados e HTML."""

    PRIORITY = ("api", "structured_data", "html")

    def __init__(self, name, settings=None) -> None:
        super().__init__(name, settings)
        self.logger = logging.getLogger(f"pricebot.site.{name}")
        self.timeout = max(1.0, min(float(self.settings.get("timeout_seconds", 20)), 120.0))
        self.max_attempts = max(1, min(int(self.settings.get("max_attempts", 2)), 3))
        self.retry_delay = max(0.0, min(float(self.settings.get("retry_delay_seconds", 1)), 10.0))
        self.http = SafeHttpClient(
            user_agent=str(self.settings.get("user_agent") or SafeHttpClient.DEFAULT_USER_AGENT),
            timeout=self.timeout,
            transport=str(self.settings.get("http_transport") or "urllib"),
        )

    def search(self, query: ProductQuery) -> list[Offer]:
        configured = self.settings.get("methods") or [self.settings.get("integration_type", "html")]
        methods = [method for method in self.PRIORITY if method in configured]
        last_error: Exception | None = None
        for method in methods:
            if method == "api" and not self.settings.get("api_allowed", False):
                continue
            try:
                offers = self._run_with_retries(method, query)
            except StrategyNotSupported:
                continue
            except AccessRestricted:
                raise
            except Exception as exc:
                self.logger.error("Método %s falhou para %s: %s", method, query.id, exc)
                last_error = exc
                continue
            if offers:
                return [self._tag_method(offer, method) for offer in offers]
        if last_error is not None:
            raise last_error
        return []

    def _run_with_retries(self, method: str, query: ProductQuery) -> list[Offer]:
        operation = getattr(self, f"search_{method}")
        for attempt in range(1, self.max_attempts + 1):
            try:
                self.logger.info("Consulta %s/%s via %s (tentativa %s/%s)",
                                 self.name, query.id, method, attempt, self.max_attempts)
                return operation(query)
            except (AccessRestricted, StrategyNotSupported):
                raise
            except Exception as exc:
                if not self._is_transient(exc) or attempt == self.max_attempts:
                    raise
                self.logger.warning("Falha transitória em %s/%s: %s", self.name, query.id, exc)
                time.sleep(self.retry_delay * attempt)
        return []

    @staticmethod
    def _is_transient(error: Exception) -> bool:
        if isinstance(error, HTTPError):
            return 500 <= error.code < 600
        return isinstance(error, (TimeoutError, ConnectionError, URLError))

    def _tag_method(self, offer: Offer, method: str) -> Offer:
        metadata = dict(offer.metadata)
        metadata["integration_method"] = method
        return offer.with_metadata(metadata)

    def search_api(self, query: ProductQuery) -> list[Offer]:
        raise StrategyNotSupported(f"{self.name}: API não implementada")

    def search_structured_data(self, query: ProductQuery) -> list[Offer]:
        raise StrategyNotSupported(f"{self.name}: dados estruturados não implementados")

    def search_html(self, query: ProductQuery) -> list[Offer]:
        raise StrategyNotSupported(f"{self.name}: HTML não implementado")
