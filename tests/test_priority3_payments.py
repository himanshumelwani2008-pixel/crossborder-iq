"""Priority 3 invoice checks at payment creation. Synthetic data; all values invented."""

import json
import sqlite3
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app import db
from app.loaders import priority3
from app.services import payment_repository, reconciliation_evidence as evidence
from app.services.tracking import PaymentStatus
from tests.test_payment_flow import (  # noqa: F401  (fresh_rates is autouse)
    client, create, fresh_rates, initiated, latest, line, quoted, run)


@pytest.fixture
def data(monkeypatch):
    """P3INV000001 is already paid in the files; P3INV000002 is not."""
    entry = priority3.Invoice("SUP0001", "Trusted Supplier", Decimal("1000.00"), "USD")
    found = SimpleNamespace(
        payments={"P3PAY000001": SimpleNamespace(
            invoice_id="P3INV000001", status=PaymentStatus.COMPLETED)},
        invoices={"P3INV000001": entry, "P3INV000002": entry})
    monkeypatch.setattr(priority3, "current_dataset", lambda: found)
    return found


def pay(invoice_id, supplier_id="SUP0001", amount="1000.00"):
    quote = quoted(invoice_id=invoice_id, amount=amount)
    return create(quote, invoice_id=invoice_id, supplier_id=supplier_id, amount=amount)


def refused(response):
    return response.status_code, response.json()["error"]["code"]


def test_identity_comes_from_the_data_files(data):
    made = pay("p3inv-000002").json()
    assert (made["invoice_id"], made["supplier_name"]) == ("P3INV000002", "Trusted Supplier")


@pytest.mark.parametrize("variant", [
    "P3INV000001", "p3inv000001", "P3INV000001 ", "P3INV-000001", "P3INV\u200b000001",
    "\uff303INV000001"])
def test_variants_of_a_paid_invoice_are_refused(data, variant):
    assert refused(pay(variant)) == (409, "DUPLICATE_PAYMENT")


def test_second_live_payment_for_one_invoice_is_refused(data):
    assert pay("P3INV000002").status_code == 201
    assert refused(pay("p3inv 000002")) == (409, "DUPLICATE_PAYMENT")


@pytest.mark.parametrize("changes, expected", [
    ({"supplier_id": "SUP9999"}, (409, "SUPPLIER_MISMATCH")),
    ({"amount": "999.99"}, (409, "INVOICE_AMOUNT_MISMATCH")),
])
def test_values_must_match_the_invoice(data, changes, expected):
    assert refused(pay("P3INV000002", **changes)) == expected
    assert payment_repository.every() == []


def test_currency_must_match_the_invoice(data):
    data.invoices["P3INV000002"] = priority3.Invoice(
        "SUP0001", "Trusted Supplier", Decimal("1000.00"), "EUR")
    assert refused(pay("P3INV000002")) == (409, "INVOICE_CURRENCY_MISMATCH")


def test_unknown_invoice_is_refused(data):
    assert refused(pay("P3INV999999")) == (422, "UNKNOWN_INVOICE")


def test_without_the_data_files_nothing_is_recorded(monkeypatch):
    monkeypatch.setattr(priority3, "current_dataset", lambda: None)
    assert refused(pay("P3INV000002")) == (503, "DATA_UNAVAILABLE")
    assert payment_repository.every() == []


def test_other_invoice_numbers_behave_as_before():
    assert pay("INV-X", "SUP-A").status_code == 201
    assert refused(pay("INV-X", "SUP-B")) == (409, "DUPLICATE_PAYMENT")  # undecided rule
    assert pay("inv-x", "SUP-B").status_code == 201


def test_interrupted_upgrade_leaves_the_database_ready_to_retry(monkeypatch):
    payment = initiated()
    run([line(payment)])
    with db.connect(write=True) as connection:
        connection.execute("DELETE FROM payment_evidence")
        connection.execute("DELETE FROM indexed_runs")

    def fail(*args):
        raise sqlite3.OperationalError("interrupted")

    with monkeypatch.context() as patched:  # undo() would also drop the test database
        patched.setattr(evidence, "_legacy_identity", fail)
        with pytest.raises(sqlite3.OperationalError):
            latest(payment["payment_id"])
    with db.connect() as connection:
        assert evidence.needs_indexing(connection)
        assert connection.execute("SELECT count(*) FROM reconciliation_runs").fetchone()[0] == 1
    assert len(latest(payment["payment_id"])["confirmed"]) == 1
