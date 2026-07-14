from __future__ import annotations

from importlib import import_module
from typing import Any, Iterable, Mapping

from .ports import PriceProvider


def load_object(path: str) -> type[PriceProvider]:
    """Importa uma classe de adaptador escrita no formato ``modulo:Classe``."""

    module_name, separator, class_name = path.partition(":")
    if not separator:
        raise ValueError(f"Adaptador inválido '{path}'. Use modulo:Classe.")
    candidate = getattr(import_module(module_name), class_name)
    if not isinstance(candidate, type) or not issubclass(candidate, PriceProvider):
        raise TypeError(f"{path} não implementa PriceProvider.")
    return candidate


def build_providers(configs: Iterable[Mapping[str, Any]]) -> list[PriceProvider]:
    """Cria somente os provedores marcados como ativos na configuração."""

    providers: list[PriceProvider] = []
    for config in configs:
        if config.get("status") != "active":
            continue
        if not config.get("adapter"):
            raise ValueError(f"Site ativo '{config['name']}' não possui um adaptador configurado.")
        adapter = load_object(str(config["adapter"]))
        settings = dict(config.get("settings", {}))
        settings.update({"url": config["url"], "integration_type": config["integration_type"]})
        providers.append(adapter(str(config["name"]), settings))
    return providers
