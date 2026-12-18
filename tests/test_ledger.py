import csv
import tempfile
import unittest
from pathlib import Path

from retail_ledger.agent import ask
from retail_ledger.ingest import FIELDS, ingest


class LedgerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "fixture.csv"
        self.db = Path(tmp.name) / "ledger.db"
        with self.source.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(FIELDS)
            w.writerows(
                [
                    ("inv1", 1, "2024-01-01", "0", "UK"),
                    ("inv2", 2, "2024-02-03", "1.25", "UK"),
                    ("inv2", 1, "2024-02-10", "0.005", "UK"),
                    ("inv3", -1, "2024-02-29", "0.005", "DE"),
                    ("inv4", 1, "2024-03-31", "2", "DE"),
                    ("inv5", 1, "2024-05-05", "1", "DE"),
                ]
            )
        ingest(self.source, self.db)

    def test_round_and_cancel(self):
        self.assertEqual(ask(self.db, "2024-2 净销售额")["current"]["value"], 250)
        self.assertEqual(ask(self.db, "2024年2月冲减额")["current"]["value"], 1)

    def test_distinct(self):
        self.assertEqual(ask(self.db, "2024-02 发票数")["current"]["value"], 2)

    def test_rank(self):
        self.assertEqual(
            ask(self.db, "2024-02 净销售额 按国家前1")["ranking"], [("UK", 251)]
        )

    def test_delta(self):
        x = ask(self.db, "2024-03 净销售额 环比")
        self.assertEqual(x["change_pct"], -20)
        self.assertEqual(sum(v for _, v in x["drivers"]) + x["other_delta"], x["delta"])

    def test_zero_base(self):
        result = ask(self.db, "2024-02 净销售额 环比")
        self.assertIsNone(result["change_pct"])
        self.assertIn("变化 £2.50", result["answer"])

    def test_active_days_distinct_from_calendar_coverage(self):
        result = ask(self.db, "2024-02 净销售额 环比")
        self.assertEqual(result["current"]["active_days"], 3)
        self.assertEqual(result["current"]["calendar_days"], 29)
        self.assertEqual(result["previous"]["calendar_days"], 31)

    def test_incomplete_baseline(self):
        self.assertEqual(
            ask(self.db, "2024-01 净销量 环比")["status"], "insufficient_data"
        )

    def test_bridge(self):
        x = ask(self.db, "2024-03 净销售额 为什么变化")
        self.assertEqual(x["bridge"], dict(positive_effect=-51, reduction_effect=1))
        self.assertEqual(sum(x["bridge"].values()), x["delta"])

    def test_partial_and_empty(self):
        for m in ("04", "05"):
            self.assertEqual(
                ask(self.db, "2024-" + m + " 净销量")["status"], "insufficient_data"
            )

    def test_untrusted(self):
        for text in [
            "DELETE FROM ledger",
            "2024-02 发票数;DROP TABLE ledger",
            "2024-02 净销量 按国家前0",
            "2024-13 净销量",
            "2024-02 发票数 按国家前3",
        ]:
            self.assertEqual(ask(self.db, text)["status"], "clarify")

    def test_atomic_failure(self):
        with self.source.open("a") as f:
            f.write("bad,data\n")
        target = self.db.with_suffix(".new")
        with self.assertRaises(ValueError):
            ingest(self.source, target)
        self.assertFalse(target.exists())

    def test_duplicate_or_shifted_columns(self):
        header = ",".join(FIELDS)
        for suffix, row in [
            (",UnitPrice", "a,1,2024-01-01,1,UK,2"),
            ("", "a,1,2024-01-01,1,UK,unexpected"),
        ]:
            with self.subTest(suffix=suffix):
                self.source.write_text(f"{header}{suffix}\n{row}\n", encoding="utf8")
                with self.assertRaises(ValueError):
                    ingest(self.source, self.db.with_suffix(".new"))

    def test_malformed_values(self):
        for row in [
            ("  ", 1, "2024-01-01", 1, "UK"),
            ("a", 1, "2024-01-01", 1, "UK\nfoo"),
            ("a", 1, "2024-01-01", "NaN", "UK"),
            ("a", "1e999999999", "2024-01-01", 1, "UK"),
            ("a", "-Infinity", "2024-01-01", 1, "UK"),
            ("a", 1, "2024-02-30", 1, "UK"),
        ]:
            with self.subTest(row=row):
                with self.source.open("w", newline="") as f:
                    csv.writer(f).writerows([FIELDS, row])
                with self.assertRaisesRegex(ValueError, "row 2"):
                    ingest(self.source, self.db.with_suffix(".new"))

    def test_aggregate_overflow(self):
        with self.source.open("w", newline="") as f:
            row = ("a", 1, "2024-01-01", "50000000000000000", "UK")
            csv.writer(f).writerows([FIELDS, row, row])
        with self.assertRaisesRegex(ValueError, "row 3"):
            ingest(self.source, self.db.with_suffix(".new"))

    def test_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            ingest(self.source, self.db)
