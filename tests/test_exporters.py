from __future__ import annotations

import tempfile
import unittest
import csv
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from pricebot.exporters import comparative_table, export_comparison_history, export_csv, export_json
from pricebot.matching import MatchAssessment, MatchClassification
from pricebot.models import Offer, ProductQuery
from pricebot.service import ComparisonResult


class ExporterTests(unittest.TestCase):
    def test_history_appends_searches_to_one_file_per_item(self) -> None:
        query = ProductQuery("produto-teste", "Produto teste", "cat", ("produto",))
        offer = Offer("Loja", query.id, "Produto", Decimal("10"), "https://item")
        assessment = MatchAssessment("Loja", query.id, MatchClassification.PROBABLE, .8, (), offer)
        result = ComparisonResult([offer], [], [assessment], [query])
        with tempfile.TemporaryDirectory() as directory:
            first = datetime(2026, 7, 13, 10, 0, tzinfo=timezone.utc)
            second = datetime(2026, 7, 14, 10, 0, tzinfo=timezone.utc)
            paths = export_comparison_history(result, directory, first)
            export_comparison_history(result, directory, second)

            with paths[0].open(encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file, delimiter=";"))
            self.assertEqual(len(rows), 2)
            self.assertNotEqual(rows[0]["data_pesquisa"], rows[1]["data_pesquisa"])
            self.assertEqual(rows[0]["item_id"], "produto-teste")
            self.assertEqual(rows[0]["status_pesquisa"], "encontrado")
            self.assertEqual(rows[0]["preco"], "10")
            self.assertEqual(rows[0]["match_score"], "0,8")

    def test_best_table_prefers_exact_over_cheaper_similar_product(self) -> None:
        query = ProductQuery("p", "Produto", "cat", ("produto",), ean="1")
        exact = Offer("Loja certa", "p", "Produto", Decimal("10"), "https://exact", ean="1")
        similar = Offer("Loja similar", "p", "Produto", Decimal("2"), "https://similar", ean="2")
        result = ComparisonResult(
            [exact, similar], [],
            [
                MatchAssessment("Loja certa", "p", MatchClassification.EXACT, 1, (), exact),
                MatchAssessment("Loja similar", "p", MatchClassification.SIMILAR, .5, (), similar),
            ],
            [query],
        )
        table = comparative_table(result)
        self.assertIn("Loja certa", table)
        self.assertNotIn("Loja similar", table)

    def test_best_table_uses_similar_product_when_no_stronger_match_exists(self) -> None:
        query = ProductQuery("p", "Máscara cirúrgica tripla", "cat", ("mascara",))
        similar = Offer("Cremer", "p", "Máscara Descartável Tripla", Decimal("5.90"), "https://similar")
        result = ComparisonResult(
            [similar], [],
            [MatchAssessment("Cremer", "p", MatchClassification.SIMILAR, .5, (), similar)],
            [query],
        )
        table = comparative_table(result)
        self.assertIn("Cremer", table)
        self.assertIn("similar_product", table)
        self.assertNotIn("não encontrado", table)

    def test_exports_missing_values_as_not_informed(self) -> None:
        query = ProductQuery("p", "Produto", "cat", ("produto",))
        offer = Offer("Loja", "p", "Produto", Decimal("10"), "https://item")
        assessment = MatchAssessment("Loja", "p", MatchClassification.PROBABLE, .8, (), offer)
        result = ComparisonResult([offer], [], [assessment], [query])
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory, "result.csv")
            json_path = Path(directory, "result.json")
            export_csv(result, csv_path)
            export_json(result, json_path)
            self.assertIn("não informado", csv_path.read_text(encoding="utf-8-sig"))
            self.assertIn("não informado", json_path.read_text(encoding="utf-8"))
