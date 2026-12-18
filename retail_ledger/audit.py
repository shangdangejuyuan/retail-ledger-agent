"""Cross-check SQLite answers by independently scanning the source workbook."""

import hashlib
import io
import json
import sqlite3
import sys
import zipfile
from collections import Counter, defaultdict
from contextlib import closing
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from openpyxl import load_workbook

from .agent import ask
from .ingest import SHA


def audit(source, database):
    payload = Path(source).read_bytes()
    if hashlib.sha256(payload).hexdigest() != SHA:
        raise ValueError("audit requires the pinned UCI archive")
    boundary = ask(database, "2011-12 净销售额")
    if boundary["source_sha256"] != SHA:
        raise ValueError("ledger and audit inputs have different sources")
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        sheet = load_workbook(
            io.BytesIO(z.read("Online Retail.xlsx")), read_only=True, data_only=True
        )
    totals = defaultdict(Counter)
    invoices = defaultdict(set)
    reduced = Counter()
    rows = 0
    try:
        for invoice, _, _, qty, dt, price, _, country in sheet.active.iter_rows(
            min_row=2, values_only=True
        ):
            rows += 1
            key = dt.strftime("%Y-%m")
            amount = (Decimal(str(price)) * qty).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            totals[key][country] += int(amount * 100)
            invoices[key].add(str(invoice))
            reduced[key] += max(0, -int(amount * 100))
    finally:
        sheet.close()
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        if db.execute("SELECT count(*) FROM ledger").fetchone()[0] != rows:
            raise ValueError("source row count differs from ledger")
    matches = []
    for month in sorted(totals):
        if month == "2011-12":
            if boundary["status"] != "insufficient_data":
                raise ValueError("incomplete month was accepted")
            continue
        result = ask(database, month + " 净销售额")
        tests = {
            "净销售额": (sum(totals[month].values()), result["current"]["value"]),
            "发票数": (
                len(invoices[month]),
                ask(database, month + " 发票数")["current"]["value"],
            ),
            "冲减额": (
                reduced[month],
                ask(database, month + " 冲减额")["current"]["value"],
            ),
            "前3": (
                sorted(totals[month].items(), key=lambda x: (-x[1], x[0]))[:3],
                ask(database, month + " 净销售额 按国家前3")["ranking"],
            ),
        }
        for metric, (reference, observed) in tests.items():
            if reference != observed:
                raise ValueError((month, metric, reference, observed))
        matches.append(
            dict(month=month, matched=list(tests), net_pence=tests["净销售额"][0])
        )
    return dict(
        source_rows=rows,
        matched_checks=sum(len(m["matched"]) for m in matches),
        months=matches,
        answer=ask(database, "2011-11 净销售额 为什么变化"),
        boundary=boundary,
    )


if __name__ == "__main__":
    print(json.dumps(audit(*sys.argv[1:]), ensure_ascii=False, indent=2))
