"""Small synthetic ledger for deterministic protocol and failure-path tests."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

from monthly import generate, prepare
from retail_ledger.agent import ask
from retail_ledger.ingest import ingest


class BriefTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "fixture.csv"
        path.write_text(
            "InvoiceNo,Quantity,InvoiceDate,UnitPrice,Country\n"
            "A,1,2024-01-01,8,UK\nB,1,2024-02-10,10,UK\n"
            "C,-1,2024-02-29,1,FR|DE\n",
            encoding="utf8",
        )
        self.db = path.with_suffix(".sqlite")
        ingest(path, self.db)

    @unittest.skipUnless(
        importlib.util.find_spec("mcp"), "Install .[mcp] for the stdio exchange"
    )
    async def test_real_mcp_client_on_fixture(self):
        text = await generate(self.db, "2024-02")
        self.assertIn("£9.00", text)
        self.assertIn("冲减额 按国家前3", text)
        self.assertIn(r"FR\|DE", text)

    async def test_missing_history_stops_after_first_query(self):
        questions = []

        async def run(q):
            questions.append(q)
            return ask(self.db, q)

        with self.assertRaises(ValueError):
            await prepare("2024-01", run)
        self.assertEqual(len(questions), 1)

    async def test_source_change_is_rejected(self):
        async def run(q):
            result = ask(self.db, q)
            if "发票数" in q:
                result["source_sha256"] = "another"
            return result

        with self.assertRaisesRegex(ValueError, "ledger changed"):
            await prepare("2024-02", run)
