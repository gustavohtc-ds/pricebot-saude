from __future__ import annotations

import csv
import tempfile
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path

from pricebot.exporters import export_csv, export_xlsx
from pricebot.matching import MatchAssessment, MatchClassification
from pricebot.models import Offer, ProductQuery
from pricebot.service import ComparisonResult


class ExcelExportTests(unittest.TestCase):
    def test_csv_uses_excel_friendly_delimiter_and_xlsx_is_created(self) -> None:
        query = ProductQuery("p", "Produto", "cat", ("produto",))
        offer = Offer(
            "Loja",
            "p",
            "Produto",
            Decimal("10.50"),
            "https://item",
            cash_price=Decimal("10.50"),
        )
        assessment = MatchAssessment("Loja", "p", MatchClassification.PROBABLE, .8, (), offer)
        result = ComparisonResult([offer], [], [assessment], [query])
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory, "result.csv")
            xlsx_path = Path(directory, "result.xlsx")
            export_csv(result, csv_path)
            export_xlsx(result, xlsx_path)

            first_line = csv_path.read_text(encoding="utf-8-sig").splitlines()[0]
            self.assertIn("query_id;classification;match_score", first_line)
            with csv_path.open(encoding="utf-8-sig", newline="") as file:
                row = next(csv.DictReader(file, delimiter=";"))
            self.assertEqual(row["match_score"], "0,8")
            self.assertEqual(row["preco"], "10,50")
            self.assertEqual(row["preco_a_vista"], "10,50")
            with zipfile.ZipFile(xlsx_path) as archive:
                self.assertIn("xl/worksheets/sheet1.xml", archive.namelist())
