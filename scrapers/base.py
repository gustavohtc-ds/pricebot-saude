"""Compatibilidade: prefira importar ``pricebot.ports.PriceProvider``."""

from pricebot.ports import PriceProvider

SiteScraper = PriceProvider

__all__ = ["PriceProvider", "SiteScraper"]
