from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any


@dataclass(frozen=True, slots=True)
class ProductQuery:
    id: str
    name: str
    category: str
    terms: tuple[str, ...]
    brand: str | None = None
    code: str | None = None
    sku: str | None = None
    ean: str | None = None
    package: str | None = None
    model: str | None = None
    attributes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Offer:
    provider: str
    query_id: str
    title: str
    price: Decimal
    url: str
    currency: str = "BRL"
    list_price: Decimal | None = None
    cash_price: Decimal | None = None
    installment_price: Decimal | None = None
    installment_details: str | None = None
    discount_condition: str | None = None
    unit_price: Decimal | None = None
    shipping: Decimal | None = None
    brand: str | None = None
    code: str | None = None
    sku: str | None = None
    ean: str | None = None
    model: str | None = None
    package: str | None = None
    specifications: dict[str, str] = field(default_factory=dict)
    stock: str | None = None
    available: bool = True
    collected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def total_price(self) -> Decimal:
        base_price = self.cash_price if self.cash_price is not None else self.price
        return base_price + (self.shipping or Decimal("0"))

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        for key in ("price", "list_price", "cash_price", "installment_price", "unit_price", "shipping"):
            if data[key] is not None:
                data[key] = str(data[key])
        data["total_price"] = str(self.total_price)
        data["collected_at"] = self.collected_at.isoformat()
        data = {key: ("não informado" if value is None else value) for key, value in data.items()}
        return data

    def with_metadata(self, metadata: dict[str, Any]) -> "Offer":
        return replace(self, metadata=metadata)
