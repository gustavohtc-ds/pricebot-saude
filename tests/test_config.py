from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pricebot.config import add_product, add_site, filter_products, filter_sites, load_products, load_sites


class ConfigTests(unittest.TestCase):
    def write_json(self, directory: str, name: str, payload: object) -> Path:
        path = Path(directory, name)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_loads_full_product_registration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_json(directory, "products.json", [{
                "id": "p1", "name": "Seringa", "category": "hospitalar",
                "brand": "Marca", "code": "C1", "sku": "S1", "ean": "789",
                "package": "100 unidades", "specifications": {"volume": "5 ml"},
            }])
            product = load_products(path)[0]
            self.assertEqual(product.ean, "789")
            self.assertEqual(product.package, "100 unidades")
            self.assertEqual(product.attributes["volume"], "5 ml")

    def test_validates_site_integration_type(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_json(directory, "sites.json", [{
                "name": "Loja", "url": "https://example.com",
                "integration_type": "fax", "status": "inactive",
            }])
            with self.assertRaises(ValueError):
                load_sites(path)

    def test_filters_products_and_sites_by_id(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            products_path = self.write_json(directory, "products.json", [
                {"id": "p1", "name": "Produto 1", "category": "cat"},
                {"id": "p2", "name": "Produto 2", "category": "cat"},
            ])
            products = load_products(products_path)
            sites = [
                {"id": "s1", "name": "Site 1", "url": "https://one.example", "integration_type": "html", "status": "active"},
                {"id": "s2", "name": "Site 2", "url": "https://two.example", "integration_type": "html", "status": "inactive"},
            ]

            self.assertEqual([item.id for item in filter_products(products, ["p2"])], ["p2"])
            self.assertEqual([item["id"] for item in filter_sites(sites, ["s1"])], ["s1"])

    def test_adds_product_and_site_to_json_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            products_path = self.write_json(directory, "products.json", [])
            sites_path = self.write_json(directory, "sites.json", [])

            add_product(products_path, {"id": "p1", "name": "Produto", "category": "cat"})
            add_site(sites_path, {
                "id": "s1",
                "name": "Site",
                "url": "https://example.com",
                "integration_type": "html",
                "status": "inactive",
                "adapter": None,
                "settings": {},
            })

            self.assertEqual(load_products(products_path)[0].id, "p1")
            self.assertEqual(load_sites(sites_path)[0]["id"], "s1")


if __name__ == "__main__":
    unittest.main()
