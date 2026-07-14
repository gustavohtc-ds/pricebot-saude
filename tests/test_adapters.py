from __future__ import annotations

import unittest
from decimal import Decimal
from urllib.error import URLError

from pricebot.adapters import PrioritizedSiteAdapter
from pricebot.errors import AccessRestricted
from pricebot.models import Offer, ProductQuery


class OrderedAdapter(PrioritizedSiteAdapter):
    def __init__(self):
        super().__init__("Loja", {"methods": ["html", "structured_data", "api"], "api_allowed": True})
        self.calls = []

    def search_api(self, query):
        self.calls.append("api")
        return []

    def search_structured_data(self, query):
        self.calls.append("structured_data")
        return [Offer(self.name, query.id, query.name, Decimal("1"), "https://example.com")]

    def search_html(self, query):
        self.calls.append("html")
        return []


class RestrictedAdapter(OrderedAdapter):
    def search_api(self, query):
        self.calls.append("api")
        raise AccessRestricted("CAPTCHA")


class RetryingAdapter(OrderedAdapter):
    def __init__(self):
        super().__init__()
        self.settings["methods"] = ["api"]
        self.max_attempts = 2
        self.retry_delay = 0

    def search_api(self, query):
        self.calls.append("api")
        if len(self.calls) == 1:
            raise URLError("temporário")
        return [Offer(self.name, query.id, query.name, Decimal("1"), "https://example.com")]


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.query = ProductQuery("p", "Produto", "cat", ("produto",))

    def test_uses_safe_priority(self) -> None:
        adapter = OrderedAdapter()
        offers = adapter.search(self.query)
        self.assertEqual(adapter.calls, ["api", "structured_data"])
        self.assertEqual(offers[0].metadata["integration_method"], "structured_data")

    def test_does_not_fallback_after_access_restriction(self) -> None:
        adapter = RestrictedAdapter()
        with self.assertRaises(AccessRestricted):
            adapter.search(self.query)
        self.assertEqual(adapter.calls, ["api"])

    def test_retries_transient_error_moderately(self) -> None:
        adapter = RetryingAdapter()
        self.assertEqual(len(adapter.search(self.query)), 1)
        self.assertEqual(adapter.calls, ["api", "api"])
