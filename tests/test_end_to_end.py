"""Quote, payment, status, saved reconciliation and risk, over two real servers.

Every value is invented. Backend C and Backend B run as separate processes and
talk over HTTP, as they would in a demonstration.
"""

import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from tests.test_quotes import write_rates

ROOT = Path(__file__).resolve().parents[1]
KEY = "test-internal-key"
ACCOUNT = "TEST-ACCOUNT-9"
TODAY_IST = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def serve(target, port, env, *options):
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", target, "--port", str(port), *options],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(150):
        try:
            httpx.get(f"http://127.0.0.1:{port}/openapi.json", timeout=1)
            return process
        except httpx.HTTPError:
            time.sleep(0.1)
    process.kill()
    raise RuntimeError(f"{target} did not start")


def reference_data(folder):
    folder.mkdir()
    (folder / "suppliers.csv").write_text(
        "supplier_id,name,country,currency,bank_account\n"
        f"SUP-E,Invented Supplier,AU,AUD,{ACCOUNT}\n", encoding="utf-8")
    (folder / "invoices.csv").write_text(
        "invoice_id,supplier_id,invoice_number,amount,currency,issue_date\n"
        + "".join(f"INV-E{n},SUP-E,N-{n},{n}000.00,AUD,2026-01-0{n}\n" for n in (1, 2)),
        encoding="utf-8")
    (folder / "payments.csv").write_text(
        "payment_id,invoice_id,supplier_id,amount,currency\n", encoding="utf-8")


@pytest.fixture(scope="module")
def servers(tmp_path_factory):
    folder = tmp_path_factory.mktemp("e2e")
    write_rates(folder / "fx.json")
    reference_data(folder / "data")
    base = {k: v for k, v in os.environ.items() if not k.startswith("CBIQ_")}
    base |= {"PYTHONDONTWRITEBYTECODE": "1", "CBIQ_INTERNAL_API_KEY": KEY}
    c_port, b_port = free_port(), free_port()
    c_env = base | {"CBIQ_DB_PATH": str(folder / "c.db"),
                    "CBIQ_FX_RATES_FILE": str(folder / "fx.json"),
                    "CBIQ_PRIORITY3_DIR": str(folder / "data")}
    # An empty Priority 3 folder would be an error, so point C at none.
    del c_env["CBIQ_PRIORITY3_DIR"]
    b_env = base | {"CBIQ_DATA_DIR": str(folder / "data"),
                    "CBIQ_BACKEND_C_URL": f"http://127.0.0.1:{c_port}"}
    running = [serve("app.main:app", c_port, c_env)]
    try:
        running.append(serve("backend.risk_api:create_app", b_port, b_env, "--factory"))
        with httpx.Client(base_url=f"http://127.0.0.1:{c_port}", timeout=30) as c, \
                httpx.Client(base_url=f"http://127.0.0.1:{b_port}", timeout=30) as b:
            yield c, b
    finally:
        for process in running:
            process.terminate()
            process.wait(timeout=10)


def pay(c, number):
    quote = c.post("/quotes", json={
        "invoice_id": f"INV-E{number}", "amount": f"{number}000.00", "currency": "USD"})
    assert quote.status_code == 200, quote.text
    saved = quote.json()
    created = c.post("/payments", json={
        "quote_id": saved["quote_id"], "quote_digest": saved["quote_digest"],
        "invoice_id": f"INV-E{number}", "supplier_id": "SUP-E",
        "supplier_name": "Invented Supplier", "amount": f"{number}000.00", "currency": "USD",
        "provider_id": saved["cheapest_provider_id"], "beneficiary_account": ACCOUNT})
    assert created.status_code == 201, created.text
    cheapest = saved["quotes"][0]
    assert created.json()["total_debit_inr"] == cheapest["total_rupee_outlay"]
    assert created.json()["quote_id"] == saved["quote_id"]
    payment_id = created.json()["payment_id"]
    for status in ("INITIATED", "PROCESSING", "COMPLETED"):
        assert c.post(f"/payments/{payment_id}/status", json={"status": status}).status_code == 200
    return created.json()


def assess(b, payment_id):
    response = b.post("/risk/assessments", json={"payment_id": payment_id})
    assert response.status_code in (200, 201), response.text
    body = response.json()
    assert ACCOUNT not in response.text
    return body, {f["code"] for f in body["risk_factors"] if f["code"].startswith("BANK_")}


def test_quote_to_risk_assessment(servers):
    c, b = servers
    first, second = pay(c, 1), pay(c, 2)

    body, bank = assess(b, first["payment_id"])
    assert bank == set() and any("Not reconciled" in w for w in body["data_quality_warnings"])

    def line(number, payment, amount):
        return {"bank_line_id": f"L{number}", "value_date": TODAY_IST, "debit_inr": amount,
                "reference": payment["reference"], "description": "Invented Supplier"}

    run = c.post("/reconciliation-runs", json={
        "payment_source": "api",
        "transactions": [line(1, first, first["total_debit_inr"]), line(2, second, "1.00")]})
    assert run.status_code == 201, run.text
    assert run.json()["summary"]["matched"] == 1

    assert assess(b, first["payment_id"])[1] == set()
    assert assess(b, second["payment_id"])[1] == {"BANK_AMOUNT_MISMATCH"}


def test_unknown_payment_is_404_from_the_risk_service(servers):
    _, b = servers
    assert b.post("/risk/assessments", json={"payment_id": "PAY-NONE"}).status_code == 404
