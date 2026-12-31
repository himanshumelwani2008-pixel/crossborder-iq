"""Milestone 1: canonical payment model, Priority 3 loader and GET endpoints.

The fixtures are small invented files in the Priority 3 layout, so these
tests do not need the Data team's folder. Set CBIQ_REAL_PRIORITY3_DIR to
also check the real files.
"""

import csv
import os
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.loaders import priority3
from app.main import app
from app.services import payment_store

client = TestClient(app)


def payment(number, **changes):
    row = {
        "payment_id": f"P3PAY90000{number}", "invoice_id": f"P3INV90000{number}",
        "supplier_id": f"SUP000{1 if number < 3 else 2}", "provider_id": "PROV_A",
        "reference": f"P3REF90000{number}", "sent_at_ist": "2026-01-07 10:00",
        "processing_start_date": "2026-01-08", "amount": "1000.10",
        "currency": "USD", "mid_market_rate": "93.433215",
        "fx_markup_cost_inr": "10.00", "fees_incl_gst_inr": "20.00",
        "total_cost_inr": "30.00",
        "total_debit_inr": "99999.99",  # deliberately not amount * rate + cost
        "beneficiary_account": "SECRET-ACCOUNT-123", "status": "credited",
        "credited_date": "2026-01-10",
    }
    row.update(changes)
    return row


def write(folder, payments=None, drop=()):
    payments = payments or [
        payment(1), payment(2, status="processing", credited_date=""), payment(3)]
    files = {
        "priority3_payments.csv": payments,
        "priority3_invoices.csv": [
            {"invoice_id": f"P3INV90000{n}", "supplier_id": f"SUP000{1 if n < 3 else 2}",
             "amount": "1000.10", "currency": "USD"} for n in (1, 2, 3)],
        "priority3_bank_statement.csv": [
            {"bank_line_id": "P3BSL900001", "value_date": "2026-01-11",
             "description": "OUTWARD REMITTANCE Test", "reference": "",
             "debit_inr": "100000.55"}],
        "priority3_supplier_master.csv": [
            {"supplier_id": f"SUP000{n}", "supplier_name": f"Test Supplier {n}",
             "beneficiary_account": "SECRET-ACCOUNT-123"} for n in (1, 2)],
    }
    for name, rows in files.items():
        if name in drop:
            continue
        with (folder / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    payment_store.reset()
    priority3._cached.cache_clear()
    monkeypatch.setattr(priority3, "DEFAULT_DIR", tmp_path / "absent")
    monkeypatch.delenv(priority3.ENV_VAR, raising=False)


@pytest.fixture
def data(monkeypatch, tmp_path):
    write(tmp_path)
    monkeypatch.setenv(priority3.ENV_VAR, str(tmp_path))
    return tmp_path


def get(path):
    return client.get(path)


def ids(response):
    return [p["payment_id"] for p in response.json()["items"]]


def test_ids_are_strings_kept_exactly(data):
    body = get("/payments/P3PAY900001").json()
    assert (body["payment_id"], body["invoice_id"], body["supplier_id"]) == (
        "P3PAY900001", "P3INV900001", "SUP0001")
    assert get("/payments/1").json()["payment_id"] == "1"


def test_source_generation(data):
    assert get("/payments/P3PAY900001").json()["source_generation"] == "priority3"
    assert get("/payments/1").json()["source_generation"] == "mock"


def test_money_is_exact_text_and_not_recalculated(data):
    body = get("/payments/P3PAY900001").json()
    assert body["amount"] == "1000.10"
    assert body["mid_market_rate"] == "93.433215"
    assert body["expected_debit_inr"] == "99999.99"
    assert body["expected_debit_source"] == "priority3_synthetic_estimate"
    loaded = priority3.current_dataset()
    assert loaded.payments["P3PAY900001"].amount == Decimal("1000.10")
    assert loaded.bank_lines[0].debit_inr == Decimal("100000.55")


def test_bank_debit_and_account_numbers_are_not_exposed(data):
    for path in ["/payments", "/payments/P3PAY900001"]:
        text = get(path).text
        assert "SECRET-ACCOUNT" not in text and "beneficiary" not in text
        assert "100000.55" not in text and "value_date" not in text


def test_provider_fields(data):
    body = get("/payments/P3PAY900001").json()
    assert (body["provider_id"], body["provider_name"]) == ("PROV_A", None)


def test_imported_history_invents_no_times(data):
    body = get("/payments/P3PAY900001").json()
    assert [(h["status"], h["changed_at"], h["changed_on"]) for h in body["history"]] == [
        ("INITIATED", "2026-01-07T10:00:00+05:30", "2026-01-07"),
        ("PROCESSING", None, "2026-01-08"),
        ("COMPLETED", None, "2026-01-10"),
    ]
    assert body["sent_at"] == "2026-01-07T10:00:00+05:30"
    assert body["credited_date"] == "2026-01-10"


def test_processing_payment_has_null_credit_date(data):
    body = get("/payments/P3PAY900002").json()
    assert body["status"] == "PROCESSING" and body["credited_date"] is None
    assert [h["status"] for h in body["history"]] == ["INITIATED", "PROCESSING"]


def test_missing_mock_values_are_null_not_zero():
    body = get("/payments/1").json()
    for field in ["amount", "currency", "total_cost_inr", "sent_at", "invoice_id"]:
        assert body[field] is None


def test_mock_record_follows_tracking():
    client.post("/payments/1/status", json={"status": "INITIATED"})
    body = get("/payments/1").json()
    assert body["status"] == "INITIATED" and body["sent_at"].endswith("+05:30")


def test_list_order_total_and_no_history(data):
    response = get("/payments")
    assert response.json()["total"] == 6
    assert response.json()["priority3_status"] == "loaded"
    assert ids(response) == ["1", "2", "3", "P3PAY900001", "P3PAY900002", "P3PAY900003"]
    assert "history" not in response.json()["items"][0]


@pytest.mark.parametrize("query, expected", [
    ("status=COMPLETED", ["3", "P3PAY900001", "P3PAY900003"]),
    ("supplier_id=SUP0002", ["P3PAY900003"]),
    ("invoice_id=P3INV900002", ["P3PAY900002"]),
    ("source_generation=mock", ["1", "2", "3"]),
    ("source_generation=priority3&status=PROCESSING", ["P3PAY900002"]),
    ("supplier_id=sup0002", []),
])
def test_filters(data, query, expected):
    response = get(f"/payments?{query}")
    assert ids(response) == expected
    assert response.json()["total"] == len(expected)


def test_pagination(data):
    response = get("/payments?limit=2&offset=2")
    assert ids(response) == ["3", "P3PAY900001"]
    assert (response.json()["total"], response.json()["limit"], response.json()["offset"]) == (6, 2, 2)
    assert ids(get("/payments?offset=100")) == []


@pytest.mark.parametrize("query", [
    "limit=0", "limit=201", "offset=-1", "status=DONE",
    "source_generation=legacy", "suplier_id=SUP0001",
])
def test_bad_query_is_rejected(data, query):
    assert get(f"/payments?{query}").status_code == 422


@pytest.mark.parametrize("payment_id", ["P3PAY999999", "p3pay900001", "PAY0001", "01"])
def test_missing_record_is_404(data, payment_id):
    response = get(f"/payments/{payment_id}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_without_priority3_data_nothing_is_hidden():
    body = get("/payments").json()
    assert body["priority3_status"] == "not_configured" and body["total"] == 3
    assert get("/payments/P3PAY000001").status_code == 503
    assert get("/payments?source_generation=priority3").status_code == 503
    assert get("/payments/99").status_code == 404


@pytest.mark.parametrize("bad_rows, words", [
    ([payment(1), payment(1)], "is duplicated"),
    ([payment(1, payment_id="PAY0001")], "Priority 3 format"),
    ([payment(1, invoice_id="P3INV999999")], "not in the invoice file"),
    ([payment(1, supplier_id="SUP9999")], "not in the supplier file"),
    ([payment(1, amount="1.00")], "differs from the invoice"),
    ([payment(1, total_debit_inr="")], "total_debit_inr is blank"),
    ([payment(1, total_debit_inr="abc")], "not a number"),
    ([payment(1, credited_date="")], "does not agree with status"),
    ([payment(1, credited_date="2026-13-01")], "YYYY-MM-DD"),
    ([payment(1, status="done")], "not credited or processing"),
    ([payment(1, processing_start_date="2026-01-01")], "out of order"),
])
def test_inconsistent_data_is_reported_not_fixed(data, bad_rows, words):
    write(data, payments=bad_rows)
    response = get("/payments")
    assert response.status_code == 503
    assert words in response.json()["error"]["message"]
    assert get("/health").status_code == 200


def test_missing_file_and_missing_column(monkeypatch, tmp_path):
    monkeypatch.setenv(priority3.ENV_VAR, str(tmp_path))
    write(tmp_path, drop=("priority3_invoices.csv",))
    assert "is missing" in get("/payments").json()["error"]["message"]
    row = payment(1)
    del row["total_debit_inr"]
    write(tmp_path, payments=[row])
    assert "lacks columns: total_debit_inr" in get("/payments").json()["error"]["message"]


def test_loader_does_not_change_the_files(data):
    before = {p.name: p.read_bytes() for p in data.iterdir()}
    get("/payments")
    assert {p.name: p.read_bytes() for p in data.iterdir()} == before


@pytest.mark.skipif(not os.getenv("CBIQ_REAL_PRIORITY3_DIR"), reason="real files not provided")
def test_real_priority3_files():
    loaded = priority3.load(Path(os.environ["CBIQ_REAL_PRIORITY3_DIR"]))
    assert len(loaded.payments) == len(loaded.bank_lines) == 5000
    assert sum(p.status.value == "PROCESSING" for p in loaded.payments.values()) == 32
    first = loaded.payments["P3PAY000001"]
    assert str(first.expected_debit_inr) == "2021431.95"
    assert first.supplier_id == "SUP0057"
