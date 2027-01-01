"""Where Backend B reads payments and reference data from.

``PaymentService`` is Backend C's side. ``ReferenceData`` covers suppliers,
invoices and bank lines, which have no agreed owner yet. Both are read-only.

``HttpPaymentService`` and ``HttpReconciliationSource`` call Backend C
(see docs/backend_b_integration.md).
"""

from __future__ import annotations

import csv
import http.client
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Optional, Protocol, cast

from backend.risk_bank import Reconciliation, from_view
from backend.risk_models import InvoiceRecord
from backend.risk_records import BankLine, PaymentData, SupplierData


class PaymentServiceError(Exception):
    """Base class for problems with the payment service."""


class PaymentServiceUnavailable(PaymentServiceError):
    """The service could not be reached or failed."""


class InvalidPaymentResponse(PaymentServiceError):
    """The service answered with data Backend B cannot trust."""


class PaymentService(Protocol):
    def get_payment(self, payment_id: str) -> Optional[PaymentData]: ...
    def list_payments(self) -> tuple[PaymentData, ...]: ...


class ReferenceData(Protocol):
    def get_supplier(self, supplier_id: str) -> Optional[SupplierData]: ...
    def list_suppliers(self) -> tuple[SupplierData, ...]: ...
    def get_invoice(self, invoice_id: str) -> Optional[InvoiceRecord]: ...
    def list_invoices(self) -> tuple[InvoiceRecord, ...]: ...
    def list_bank_lines(self) -> Optional[tuple[BankLine, ...]]: ...
    def warnings(self) -> tuple[str, ...]: ...


class ReconciliationSource(Protocol):
    def get(self, payment_id: str) -> Optional[Reconciliation]:
        """None when the payment has not been reconciled."""


IST = timezone(timedelta(hours=5, minutes=30))


class InMemoryPaymentService:
    """Stand-in for Backend C in tests and demos."""

    def __init__(self, payments: Iterable[PaymentData] = ()) -> None:
        self._payments: dict[str, PaymentData] = {}
        for payment in payments:
            if payment.payment_id in self._payments:
                raise ValueError(f"Duplicate payment_id: {payment.payment_id}.")
            self._payments[payment.payment_id] = payment

    def get_payment(self, payment_id: str) -> Optional[PaymentData]:
        return self._payments.get(payment_id)

    def list_payments(self) -> tuple[PaymentData, ...]:
        return tuple(self._payments.values())


class InMemoryReferenceData:
    def __init__(
        self,
        suppliers: Iterable[SupplierData] = (),
        invoices: Iterable[InvoiceRecord] = (),
        bank_lines: Optional[Iterable[BankLine]] = None,
        warnings: Iterable[str] = (),
    ) -> None:
        self._suppliers = {s.supplier_id: s for s in suppliers}
        self._invoices = {i.invoice_id: i for i in invoices}
        self._bank = None if bank_lines is None else tuple(bank_lines)
        self._warnings = tuple(warnings)

    def get_supplier(self, supplier_id: str) -> Optional[SupplierData]:
        return self._suppliers.get(supplier_id)

    def list_suppliers(self) -> tuple[SupplierData, ...]:
        return tuple(self._suppliers.values())

    def get_invoice(self, invoice_id: str) -> Optional[InvoiceRecord]:
        return self._invoices.get(invoice_id)

    def list_invoices(self) -> tuple[InvoiceRecord, ...]:
        return tuple(self._invoices.values())

    def list_bank_lines(self) -> Optional[tuple[BankLine, ...]]:
        return self._bank

    def warnings(self) -> tuple[str, ...]:
        return self._warnings


# --- Data team CSV files (read only) ---------------------------------------

_DECIMALS = ("total_debit_inr", "mid_market_rate", "fx_markup_cost_inr",
             "fees_incl_gst_inr", "total_cost_inr")


def _instant(value: str) -> datetime:
    """A time without a zone is the Data team's sent_at_ist, so it is IST."""
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=IST)


def payment_from_mapping(row: Mapping[str, Any]) -> PaymentData:
    """Build PaymentData from text or JSON fields. Raises ValueError."""
    def text(name: str) -> Optional[str]:
        value = row.get(name)
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise ValueError(f"{name} must be text.")
        return value.strip()

    def number(name: str) -> Optional[Decimal]:
        value = row.get(name)
        if value is None or value == "":
            return None
        if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
            raise ValueError(f"{name} must be a number.")
        try:
            return Decimal(value)
        except InvalidOperation:
            raise ValueError(f"{name} is not a number.") from None

    sent = text("sent_at") or text("sent_at_ist")
    credited = text("credited_date")
    return PaymentData(
        credited_date=date.fromisoformat(credited) if credited else None,
        # PaymentData rejects a missing required value with ValueError.
        payment_id=cast(str, text("payment_id")), invoice_id=cast(str, text("invoice_id")),
        supplier_id=cast(str, text("supplier_id")), amount=cast(Decimal, number("amount")),
        currency=cast(str, text("currency")), reference=text("reference"),
        beneficiary_account=text("beneficiary_account"),
        sent_at=_instant(sent) if sent else None,
        status=text("status"), provider_id=text("provider_id"),
        pricing_approval=text("pricing_approval"),
        **{name: number(name) for name in _DECIMALS},
    )


def _decimal(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation:
        raise ValueError(f"not a number: {value!r}") from None


def _read(path: Path, build: Callable[[dict], Any], key: str, warnings: list[str]) -> list:
    """Read a CSV. Bad or repeated rows are skipped and reported, never guessed."""
    records: dict[str, Any] = {}
    repeated: set[str] = set()
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for number, row in enumerate(csv.DictReader(handle), start=2):
            try:
                record = build(row)
            except (ValueError, KeyError, TypeError) as error:
                warnings.append(f"{path.name} line {number} rejected: {error}")
                continue
            identifier = getattr(record, key)
            if identifier in records:
                repeated.add(identifier)
            records[identifier] = record
    for identifier in sorted(repeated):
        warnings.append(f"{path.name}: {key} {identifier} is repeated; all copies ignored.")
        del records[identifier]
    return list(records.values())


def load_dataset(folder: Path, prefix: str = "") -> tuple[InMemoryPaymentService, InMemoryReferenceData]:
    """Load one Data team folder without changing it.

    ``prefix`` is ``""`` for ``07_synthetic_demo_data`` and ``"priority3_"``
    for ``10_priority3_synthetic_data``.
    """
    folder = Path(folder)
    warnings: list[str] = []
    master = folder / f"{prefix}supplier_master.csv"
    if not master.exists():
        master = folder / f"{prefix}suppliers.csv"
    suppliers = _read(master, lambda r: SupplierData(
        r["supplier_id"], r.get("name") or r.get("supplier_name"), r.get("country"),
        r.get("currency"), r.get("bank_account") or r.get("beneficiary_account")),
        "supplier_id", warnings)
    invoices = _read(folder / f"{prefix}invoices.csv", lambda r: InvoiceRecord(
        r["invoice_id"], r["supplier_id"], r["invoice_number"], _decimal(r["amount"]),
        r["currency"], date.fromisoformat(r["issue_date"])), "invoice_id", warnings)
    payments = _read(folder / f"{prefix}payments.csv", payment_from_mapping,
                     "payment_id", warnings)
    bank_path = folder / f"{prefix}bank_statement.csv"
    bank = None
    if bank_path.exists():
        bank = _read(bank_path, lambda r: BankLine(
            r.get("line_id") or r["bank_line_id"], date.fromisoformat(r["value_date"]),
            _decimal(r["debit_inr"]), r.get("reference") or "",
            r.get("description") or "", r.get("currency") or "INR"), "line_id", warnings)
    return (InMemoryPaymentService(payments),
            InMemoryReferenceData(suppliers, invoices, bank, warnings))


def load_purpose_codes(invoices_file: Path) -> dict[str, str]:
    """invoice_id -> purpose_code, needed only by the scoring model."""
    with Path(invoices_file).open(encoding="utf-8-sig", newline="") as handle:
        return {r["invoice_id"]: r["purpose_code"] for r in csv.DictReader(handle)
                if r.get("invoice_id") and r.get("purpose_code")}


# --- Backend C over HTTP (proposed contract) --------------------------------

Fetch = Callable[[str, float], tuple[int, bytes]]


def _fetch(url: str, timeout: float) -> tuple[int, bytes]:
    key = os.getenv("CBIQ_INTERNAL_API_KEY")  # lets C include the beneficiary account
    request = urllib.request.Request(url, headers={"X-Internal-Key": key} if key else {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(5_000_000)
    except urllib.error.HTTPError as error:
        return error.code, b""


class HttpPaymentService:
    """GET {base}/payments/{payment_id} and the paged GET {base}/payments."""

    def __init__(self, base_url: str, timeout: float = 5.0, fetch: Fetch = _fetch) -> None:
        if urllib.parse.urlparse(base_url).scheme not in ("http", "https"):
            raise ValueError("The Backend C URL must start with http:// or https://.")
        self._base, self._timeout, self._fetch = base_url.rstrip("/"), timeout, fetch
        self.skipped: tuple[str, ...] = ()

    def _get(self, path: str) -> Optional[Any]:
        try:
            status, body = self._fetch(self._base + path, self._timeout)
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise PaymentServiceUnavailable(
                f"Backend C unreachable ({type(error).__name__}).") from None
        if status == 404:
            return None
        if status != 200:
            raise PaymentServiceUnavailable(f"Backend C returned HTTP {status}.")
        try:
            return json.loads(body, parse_float=Decimal)
        except ValueError:
            raise InvalidPaymentResponse("Backend C did not return valid JSON.") from None

    @staticmethod
    def _parse(row: Any) -> PaymentData:
        try:
            return payment_from_mapping(row)
        except (ValueError, TypeError, AttributeError) as error:
            raise InvalidPaymentResponse(f"Invalid payment from Backend C: {error}") from None

    def get_payment(self, payment_id: str) -> Optional[PaymentData]:
        row = self._get("/payments/" + urllib.parse.quote(payment_id, safe=""))
        if row is None:
            return None
        # A real record that simply has no invoice or amount (C's legacy mocks).
        if isinstance(row, dict) and row.get("payment_id") == payment_id and self._lacks_identity(row):
            raise ValueError(f"Payment {payment_id} has no invoice, supplier, amount or "
                             "currency, so it cannot be assessed.")
        payment = self._parse(row)
        if payment.payment_id != payment_id:
            raise InvalidPaymentResponse("Backend C returned a different payment_id.")
        return payment

    def list_payments(self) -> tuple[PaymentData, ...]:
        """Every assessable payment. Records without the identifiers risk
        needs (C's legacy mocks) are left out and reported in ``skipped``."""
        rows: list[Any] = []
        while True:
            page = self._get(f"/payments?limit=200&offset={len(rows)}")
            if not isinstance(page, dict) or not isinstance(page.get("items"), list):
                raise InvalidPaymentResponse("Backend C payment list must be a page object.")
            rows.extend(page["items"])
            total = page.get("total")
            if not isinstance(total, int):
                raise InvalidPaymentResponse("Backend C payment page has no total.")
            if len(rows) >= total or not page["items"]:
                break
        usable = [row for row in rows if not self._lacks_identity(row)]
        missing = len(rows) - len(usable)
        self.skipped = (
            (f"{missing} payment(s) without invoice, supplier, amount or currency "
             "were left out of history.",) if missing else ())
        return tuple(self._parse(row) for row in usable)

    @staticmethod
    def _lacks_identity(row: Any) -> bool:
        return isinstance(row, dict) and any(
            row.get(name) is None for name in ("invoice_id", "supplier_id", "amount", "currency"))


class HttpReconciliationSource:
    """GET {base}/payments/{payment_id}/reconciliation."""

    def __init__(self, base_url: str, timeout: float = 5.0, fetch: Fetch = _fetch) -> None:
        self._http = HttpPaymentService(base_url, timeout, fetch)

    def get(self, payment_id: str) -> Optional[Reconciliation]:
        path = "/payments/" + urllib.parse.quote(payment_id, safe="") + "/reconciliation"
        body = self._http._get(path)
        if body is None:
            return None
        try:
            if body["payment_id"] != payment_id:
                raise ValueError("different payment_id")
            view = body["reconciliation"]
            return None if view is None else from_view(view, payment_id)
        except (KeyError, TypeError, ValueError):
            raise InvalidPaymentResponse("Invalid reconciliation from Backend C.") from None
