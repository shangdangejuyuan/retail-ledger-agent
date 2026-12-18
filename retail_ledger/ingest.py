"""Publish a new ledger only after the whole input has validated."""

from __future__ import annotations

import csv
import hashlib
import sqlite3
import tempfile
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

URL = "https://archive.ics.uci.edu/static/public/352/online+retail.zip"
SHA = "f5385cbb54bbebf7196389109c6b0621faab0c304e3702548165e71c84aede8b"
FIELDS = ["InvoiceNo", "Quantity", "InvoiceDate", "UnitPrice", "Country"]
MAX_INT = (1 << 63) - 1


def download(dest):
    with urlopen(URL, timeout=90) as response:
        data = response.read(40_000_000)
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError(
            "UCI archive changed. Check the source before updating the checksum."
        )
    with open(dest, "xb") as f:
        f.write(data)


def records(src):
    if src.suffix.lower() == ".csv":
        with src.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, strict=True)
            headers = reader.fieldnames or []
            if len(headers) != len(set(headers)):
                raise ValueError("duplicate CSV header")
            if not set(FIELDS) <= set(headers):
                raise ValueError("required CSV fields: " + ",".join(FIELDS))
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError(
                        f"inconsistent CSV column count at line {reader.line_num}"
                    )
                yield [row[k] for k in FIELDS]
    else:
        from openpyxl import load_workbook

        if hashlib.sha256(src.read_bytes()).hexdigest() != SHA:
            raise ValueError("expected the pinned UCI Online Retail archive")
        with ZipFile(src) as archive:
            book = load_workbook(
                BytesIO(archive.read("Online Retail.xlsx")),
                read_only=True,
                data_only=True,
            )
            try:
                raw = book.active.values
                headers = list(next(raw))
                ix = [headers.index(k) for k in FIELDS]
                for row in raw:
                    yield [row[j] for j in ix]
            finally:
                book.close()


def clean(src):
    total_units = total_pence = 0
    for i, (inv, qty, date, price, country) in enumerate(records(src), 2):
        try:
            invoice = "" if inv is None else str(inv).strip()
            market = "" if country is None else str(country).strip()
            if not all(
                s and len(s) <= 128 and s.isprintable() for s in (invoice, market)
            ):
                raise ValueError
            date = date if isinstance(date, datetime) else datetime.fromisoformat(date)
            units = Decimal(str(qty))
            unit_price = Decimal(str(price))
            # Check the exponent before converting an untrusted decimal to int.
            if (
                not units.is_finite()
                or not unit_price.is_finite()
                or units.copy_abs() > MAX_INT
                or units != units.to_integral_value()
            ):
                raise ValueError
            # The dataset includes fractional pennies and accounting adjustments.
            pennies = (units * unit_price * 100).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
            # Bound every possible partial SQLite SUM, including positive-only bridges.
            total_units += abs(int(units))
            total_pence += abs(int(pennies))
            if max(total_units, total_pence) > MAX_INT:
                raise ValueError
            yield date.date().isoformat(), market, invoice, int(units), int(pennies)
        except (ValueError, TypeError, ArithmeticError) as err:
            raise ValueError(f"invalid source row {i}") from err


def ingest(src, dest):
    src, dest = Path(src), Path(dest)
    if dest.exists():
        raise FileExistsError("Choose a new ledger path")
    digest = hashlib.sha256()
    with src.open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            digest.update(block)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        path = Path(tmp) / "staged.sqlite"
        db = sqlite3.connect(path)
        try:
            db.execute(
                "CREATE TABLE ledger(day TEXT, country TEXT, invoice TEXT, units INTEGER, cents INTEGER)"
            )
            db.executemany("INSERT INTO ledger VALUES(?,?,?,?,?)", clean(src))
            db.execute("CREATE INDEX period ON ledger(day,country)")
            n, start, end = db.execute(
                "SELECT count(*),min(day),max(day) FROM ledger"
            ).fetchone()
            if not n:
                raise ValueError("empty input")
            db.execute(
                "CREATE TABLE provenance(sha TEXT, n INTEGER, first TEXT, last TEXT)"
            )
            db.execute(
                "INSERT INTO provenance VALUES(?,?,?,?)",
                (digest.hexdigest(), n, start, end),
            )
            db.commit()
        finally:
            db.close()
        # Hard link publishes atomically and refuses concurrent overwrites.
        dest.hardlink_to(path)
    return dict(rows=n, first=start, last=end, sha256=digest.hexdigest())
