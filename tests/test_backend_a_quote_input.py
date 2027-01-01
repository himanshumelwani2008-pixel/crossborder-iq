"""Backend A: POST /quotes accepts amounts in ASCII digits only. All values invented.

``\\d`` in the former pattern also matched other scripts' digits, and Decimal reads
"１０００" as 1000, so a full-width amount used to be priced (HTTP 200).
"""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import quotes as quote_service
from tests.test_quotes import write_rates

client = TestClient(app)


@pytest.fixture(autouse=True)
def rates(monkeypatch, tmp_path):
    write_rates(tmp_path / "fx.json")
    monkeypatch.setenv(quote_service.FX_ENV_VAR, str(tmp_path / "fx.json"))
    monkeypatch.delenv(quote_service.FX_MAX_AGE_ENV_VAR, raising=False)


def quote(amount):
    return client.post("/quotes", json={"invoice_id": "INV-D1", "amount": amount, "currency": "USD"})


@pytest.mark.parametrize("amount", [
    "１０００",          # full-width digits
    "١٠٠٠",            # Arabic-Indic digits
    "۱۰۰۰",            # extended Arabic-Indic digits
    "१०००",            # Devanagari digits
    "1000.５0",         # one full-width digit in the fraction
    "𝟏𝟎𝟎𝟎",             # mathematical bold digits
])
def test_non_ascii_digits_are_refused(amount):
    response = quote(amount)
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "INVALID_REQUEST",
                                         "message": "Invalid request: amount"}}


@pytest.mark.parametrize("amount", ["1000", "1000.00", "0.00000001", "9999999999999.99999999"])
def test_ascii_amounts_still_work(amount):
    response = quote(amount)
    assert response.status_code == 200, response.text
    assert Decimal(response.json()["amount"]) == Decimal(amount)


@pytest.mark.parametrize("amount", ["10000000000000", "1.123456789", "1e3", "-1", "+1", " 1", "1 ", ""])
def test_length_and_format_limits_are_unchanged(amount):
    assert quote(amount).status_code == 422
