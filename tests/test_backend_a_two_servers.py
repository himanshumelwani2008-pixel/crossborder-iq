"""Backend A: the main application over real HTTP (uvicorn), risk routes mounted and not.

Real processes and sockets, not TestClient. All values are invented.
"""

import os
import subprocess
import sys

import httpx
import pytest

from tests.test_end_to_end import ACCOUNT, KEY, ROOT, TODAY_IST, free_port, reference_data, serve
from tests.test_quotes import write_rates


def environment(folder, **extra):
    base = {k: v for k, v in os.environ.items() if not k.startswith("CBIQ_")}
    return base | {"PYTHONDONTWRITEBYTECODE": "1", "CBIQ_DB_PATH": str(folder / "a.db"),
                   "CBIQ_FX_RATES_FILE": str(folder / "fx.json"),
                   "CBIQ_DATA_DIR": str(folder / "data")} | extra


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    folder = tmp_path_factory.mktemp("two-servers")
    write_rates(folder / "fx.json")
    reference_data(folder / "data")
    return folder


@pytest.fixture(scope="module")
def main_mounted(folder):
    port = free_port()
    process = serve("app.main:app", port, environment(
        folder, CBIQ_RISK_ROUTES="mounted", CBIQ_INTERNAL_API_KEY=KEY))
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as client:
            yield client
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_quote_payment_reconciliation_and_risk_over_http(main_mounted):
    c, headers = main_mounted, {"X-Internal-Key": KEY}
    quote = c.post("/quotes", json={"invoice_id": "INV-E1", "amount": "1000.00",
                                    "currency": "USD"}).json()
    created = c.post("/payments", json={
        "quote_id": quote["quote_id"], "quote_digest": quote["quote_digest"],
        "invoice_id": "INV-E1", "supplier_id": "SUP-E", "supplier_name": "Invented Supplier",
        "amount": "1000.00", "currency": "USD", "provider_id": quote["cheapest_provider_id"],
        "beneficiary_account": ACCOUNT})
    assert created.status_code == 201, created.text
    payment = created.json()
    for status in ("INITIATED", "PROCESSING", "COMPLETED"):
        assert c.post(f"/payments/{payment['payment_id']}/status",
                      json={"status": status}).status_code == 200
    run = c.post("/reconciliation-runs", json={"payment_source": "api", "transactions": [
        {"bank_line_id": "L1", "value_date": TODAY_IST, "debit_inr": "1.00",
         "reference": payment["reference"], "description": "Invented Supplier"}]})
    assert run.status_code == 201, run.text

    assert c.post("/risk/assessments", json={"payment_id": payment["payment_id"]}).status_code == 401
    assert c.post("/risk/assessments", json={"payment_id": payment["payment_id"]},
                  headers={"X-Internal-Key": "wrong"}).status_code == 401
    response = c.post("/risk/assessments", json={"payment_id": payment["payment_id"]},
                      headers=headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert [(f["code"], f["points"]) for f in body["risk_factors"]
            if f["code"].startswith("BANK_")] == [("BANK_AMOUNT_MISMATCH", 40)]
    assert ACCOUNT not in response.text
    assert c.get(f"/risk/assessments/{body['assessment_id']}", headers=headers).status_code == 200
    assert c.get("/health").json() == {"status": "ok"}


def test_openapi_lists_the_six_risk_routes_once(main_mounted):
    paths = main_mounted.get("/openapi.json").json()["paths"]
    assert sorted(p for p in paths if p.startswith("/risk")) == [
        "/risk/assessments", "/risk/assessments/{assessment_id}",
        "/risk/assessments/{assessment_id}/explanation",
        "/risk/invoices/{invoice_id}/assessments", "/risk/payments/{payment_id}/assessments",
        "/risk/suppliers/{supplier_id}/assessments"]


def test_default_server_has_no_risk_routes(folder):
    port = free_port()
    process = serve("app.main:app", port, environment(folder))
    try:
        response = httpx.post(f"http://127.0.0.1:{port}/risk/assessments",
                              json={"payment_id": "X"}, headers={"X-Internal-Key": KEY}, timeout=30)
        assert response.status_code == 404
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_server_refuses_to_start_mounted_without_a_key(folder):
    result = subprocess.run(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(free_port())],
        cwd=ROOT, env=environment(folder, CBIQ_RISK_ROUTES="mounted"),
        capture_output=True, text=True, timeout=60)
    assert result.returncode != 0
    assert "CBIQ_INTERNAL_API_KEY" in result.stderr
