"""Read-only loader for the Data team's SYNTHETIC Priority 3 files.

Nothing is repaired or recalculated. If a file breaks a rule, loading stops
with a message naming the file, row and field.

Set CBIQ_PRIORITY3_DIR to the folder holding the four CSV files.
The payment ``beneficiary_account`` is kept apart from the payment objects
and is only shown to callers holding the internal key. Legacy data sets are rejected by their ID prefixes.
"""

import csv
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from app.schemas.canonical import HistoryEntry, Payment
from app.services.tracking import PaymentStatus

ENV_VAR = "CBIQ_PRIORITY3_DIR"
DEFAULT_DIR = Path(__file__).resolve().parents[2] / "crossborder-iq-data" / "10_priority3_synthetic_data"
IST = timezone(timedelta(hours=5, minutes=30))

COLUMNS = {
    "priority3_payments.csv": (
        "payment_id invoice_id supplier_id provider_id reference sent_at_ist "
        "processing_start_date amount currency mid_market_rate fx_markup_cost_inr "
        "fees_incl_gst_inr total_cost_inr total_debit_inr status credited_date"),
    "priority3_invoices.csv": "invoice_id supplier_id amount currency",
    "priority3_bank_statement.csv": "bank_line_id value_date description reference debit_inr",
    "priority3_supplier_master.csv": "supplier_id supplier_name",
}
STATUS_MAP = {"credited": PaymentStatus.COMPLETED, "processing": PaymentStatus.PROCESSING}


class DataError(Exception):
    """A Priority 3 file is missing or inconsistent."""


@dataclass(frozen=True)
class BankLine:
    """An ACTUAL (synthetic) bank debit. Not exposed by any endpoint yet."""

    bank_line_id: str
    value_date: date  # bank statement entry date
    description: str
    reference: str | None
    debit_inr: Decimal


@dataclass(frozen=True)
class Invoice:
    """What the Data team's invoice and supplier files say about one invoice."""

    supplier_id: str
    supplier_name: str
    amount: Decimal
    currency: str


@dataclass(frozen=True)
class Dataset:
    payments: dict[str, Payment]
    bank_lines: tuple[BankLine, ...]
    accounts: dict[str, str]  # payment_id -> beneficiary account, never logged
    invoices: dict[str, Invoice] = field(default_factory=dict)  # by invoice_id


def _read(folder, name):
    path = folder / name
    if not path.is_file():
        raise DataError(f"{name} is missing")
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            missing = set(COLUMNS[name].split()) - set(reader.fieldnames or [])
            if missing:
                raise DataError(f"{name} lacks columns: {', '.join(sorted(missing))}")
            return list(reader)
    except (OSError, UnicodeDecodeError, csv.Error):
        raise DataError(f"{name} could not be read") from None


class _Row:
    """Checked access to one CSV row."""

    def __init__(self, name, number, data):
        self.where, self.data = f"{name} row {number}", data

    def fail(self, field, problem):
        raise DataError(f"{self.where}: {field} {problem}")

    def text(self, field, required=True):
        value = self.data[field]
        if value is None or value == "":
            if required:
                self.fail(field, "is blank")
            return None
        return value  # kept exactly as written

    def money(self, field, allow_zero=False):
        try:
            value = Decimal(self.text(field))
        except InvalidOperation:
            self.fail(field, "is not a number")
        if not value.is_finite() or value < 0 or (value == 0 and not allow_zero):
            self.fail(field, "is not a valid amount")
        return value

    def day(self, field, required=True):
        value = self.text(field, required)
        if value is None:
            return None
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            try:
                return date.fromisoformat(value)
            except ValueError:
                pass
        self.fail(field, "is not a YYYY-MM-DD date")

    def sent_at(self):
        try:
            return datetime.strptime(self.text("sent_at_ist"), "%Y-%m-%d %H:%M").replace(tzinfo=IST)
        except ValueError:
            self.fail("sent_at_ist", "is not YYYY-MM-DD HH:MM")


def _index(folder, name, key, pattern):
    rows = {}
    for number, data in enumerate(_read(folder, name), start=2):
        row = _Row(name, number, data)
        value = row.text(key)
        if not re.fullmatch(pattern, value):
            row.fail(key, "does not have the Priority 3 format")
        if value in rows:
            row.fail(key, "is duplicated")
        rows[value] = row
    return rows


def _payment(row, invoices, suppliers):
    invoice_id, supplier_id = row.text("invoice_id"), row.text("supplier_id")
    if invoice_id not in invoices:
        row.fail("invoice_id", "is not in the invoice file")
    if supplier_id not in suppliers:
        row.fail("supplier_id", "is not in the supplier file")
    invoice = invoices[invoice_id]
    if invoice.text("supplier_id") != supplier_id:
        row.fail("supplier_id", "differs from the invoice")
    if invoice.money("amount") != row.money("amount"):
        row.fail("amount", "differs from the invoice")
    if invoice.text("currency") != row.text("currency"):
        row.fail("currency", "differs from the invoice")

    source_status = row.text("status")
    if source_status not in STATUS_MAP:
        row.fail("status", "is not credited or processing")
    sent = row.sent_at()
    started = row.day("processing_start_date")
    credited = row.day("credited_date", required=False)
    if (source_status == "credited") != (credited is not None):
        row.fail("credited_date", "does not agree with status")
    if started < sent.date() or (credited and credited < started):
        row.fail("processing_start_date", "is out of order with the other dates")

    history = [
        HistoryEntry(status=PaymentStatus.INITIATED, changed_at=sent, changed_on=sent.date()),
        HistoryEntry(status=PaymentStatus.PROCESSING, changed_at=None, changed_on=started),
    ]
    if credited:
        history.append(HistoryEntry(status=PaymentStatus.COMPLETED, changed_at=None, changed_on=credited))

    return Payment(
        payment_id=row.text("payment_id"),
        source_generation="priority3",
        invoice_id=invoice_id,
        supplier_id=supplier_id,
        supplier_name=suppliers[supplier_id].text("supplier_name"),
        provider_id=row.text("provider_id"),
        provider_name=None,  # the four canonical files have no provider names
        reference=row.text("reference"),
        amount=row.money("amount"),
        currency=row.text("currency"),
        mid_market_rate=row.money("mid_market_rate"),
        fx_markup_cost_inr=row.money("fx_markup_cost_inr", allow_zero=True),
        fees_incl_gst_inr=row.money("fees_incl_gst_inr", allow_zero=True),
        total_cost_inr=row.money("total_cost_inr", allow_zero=True),
        total_debit_inr=row.money("total_debit_inr"),  # as given, never recomputed
        expected_debit_source="priority3_synthetic_estimate",
        status=STATUS_MAP[source_status],
        sent_at=sent,
        processing_start_date=started,
        credited_date=credited,
        is_mock=True,
        history=history,
    )


def load(folder: Path) -> Dataset:
    suppliers = _index(folder, "priority3_supplier_master.csv", "supplier_id", r"SUP\d{4}")
    invoices = _index(folder, "priority3_invoices.csv", "invoice_id", r"P3INV\d+")
    payments = _index(folder, "priority3_payments.csv", "payment_id", r"P3PAY\d+")
    bank = _index(folder, "priority3_bank_statement.csv", "bank_line_id", r"P3BSL\d+")
    return Dataset(
        payments={key: _payment(row, invoices, suppliers) for key, row in payments.items()},
        bank_lines=tuple(
            BankLine(key, row.day("value_date"), row.text("description"),
                     row.text("reference", required=False), row.money("debit_inr"))
            for key, row in bank.items()
        ),
        accounts={key: row.data["beneficiary_account"] for key, row in payments.items()
                  if row.data.get("beneficiary_account")},
        # An invoice with an unknown supplier is left out, so it cannot be paid.
        invoices={key: Invoice(row.text("supplier_id"),
                               suppliers[row.text("supplier_id")].text("supplier_name"),
                               row.money("amount"), row.text("currency"))
                  for key, row in invoices.items() if row.text("supplier_id") in suppliers},
    )


@lru_cache(maxsize=4)
def _cached(folder: str) -> Dataset:
    return load(Path(folder))


def current_dataset() -> Dataset | None:
    """None if no Priority 3 folder is set up. Restart to reload changed files."""
    configured = os.getenv(ENV_VAR)
    if configured:
        if not Path(configured).is_dir():
            raise DataError(f"{ENV_VAR} does not point to a folder")
        return _cached(configured)
    return _cached(str(DEFAULT_DIR)) if DEFAULT_DIR.is_dir() else None
