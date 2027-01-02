"""Whole backend over real HTTP (uvicorn processes, sockets). Synthetic values.

Complements tests/test_end_to_end.py (Backend C and Backend B as two services) with:
Backend C stopping while Backend B runs, restart persistence, and concurrent writes.
"""

import os
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from tests.test_end_to_end import KEY, TODAY_IST, free_port, reference_data, serve
from tests.test_quotes import write_rates


def base_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith("CBIQ_")}
    return env | {"PYTHONDONTWRITEBYTECODE": "1", "CBIQ_INTERNAL_API_KEY": KEY}


@pytest.fixture
def folder(tmp_path):
    write_rates(tmp_path / "fx.json")
    reference_data(tmp_path / "data")
    return tmp_path


def c_env(folder):
    return base_env() | {"CBIQ_DB_PATH": str(folder / "c.db"),
                         "CBIQ_FX_RATES_FILE": str(folder / "fx.json")}


def stop(process):
    process.terminate()
    process.wait(timeout=10)


def quote(c, invoice, amount="1000.00"):
    reply = c.post("/quotes", json={"invoice_id": invoice, "amount": amount, "currency": "USD"})
    assert reply.status_code == 200, reply.text
    return reply.json()


def payment_body(q, invoice, amount="1000.00"):
    return {"quote_id": q["quote_id"], "quote_digest": q["quote_digest"], "invoice_id": invoice,
            "supplier_id": "SUP-E", "supplier_name": "Invented Supplier", "amount": amount,
            "currency": "USD", "provider_id": q["cheapest_provider_id"]}


def sent_payment(c, invoice):
    made = c.post("/payments", json=payment_body(quote(c, invoice), invoice))
    assert made.status_code == 201, made.text
    pid = made.json()["payment_id"]
    for status in ("INITIATED", "PROCESSING", "COMPLETED"):
        assert c.post(f"/payments/{pid}/status", json={"status": status}).status_code == 200
    return c.get(f"/payments/{pid}").json()


def upload(c, payment, line_id="L1", debit=None):
    return c.post("/reconciliation-runs", json={"payment_source": "api", "transactions": [{
        "bank_line_id": line_id, "value_date": TODAY_IST,
        "debit_inr": debit or payment["total_debit_inr"], "reference": payment["reference"],
        "description": "OUTWARD REMITTANCE Invented Supplier"}]})


def test_backend_c_stopping_never_becomes_confirmation(folder):
    c_port, b_port = free_port(), free_port()
    c_process = serve("app.main:app", c_port, c_env(folder))
    b_process = serve("backend.risk_api:create_app", b_port, base_env() | {
        "CBIQ_DATA_DIR": str(folder / "data"),
        "CBIQ_BACKEND_C_URL": f"http://127.0.0.1:{c_port}/"}, "--factory")
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{c_port}", timeout=30) as c, \
                httpx.Client(base_url=f"http://127.0.0.1:{b_port}", timeout=30) as b:
            payment = sent_payment(c, "INV-E1")
            assert upload(c, payment).status_code == 201
            first = b.post("/risk/assessments", json={"payment_id": payment["payment_id"]})
            assert first.status_code == 201, first.text
            assert "reconciliation" not in first.json()["checks_not_run"]

            stop(c_process)
            down = b.post("/risk/assessments", json={"payment_id": payment["payment_id"]})
            assert down.status_code == 503, down.text
            # The earlier assessment stays readable; nothing new was recorded.
            history = b.get(f"/risk/payments/{payment['payment_id']}/assessments").json()
            assert [a["assessment_id"] for a in history] == [first.json()["assessment_id"]]
    finally:
        for process in (c_process, b_process):
            if process.poll() is None:
                stop(process)


def test_data_survives_a_restart(folder):
    port = free_port()
    process = serve("app.main:app", port, c_env(folder))
    url = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(base_url=url, timeout=30) as c:
            payment = sent_payment(c, "INV-E1")
            run = upload(c, payment).json()
            before = (c.get(f"/payments/{payment['payment_id']}").json(),
                      c.get(f"/reconciliation-runs/{run['run_id']}").json(),
                      c.get(f"/payments/{payment['payment_id']}/reconciliation").json())
        stop(process)
        process = serve("app.main:app", port, c_env(folder))
        with httpx.Client(base_url=url, timeout=30) as c:
            after = (c.get(f"/payments/{payment['payment_id']}").json(),
                     c.get(f"/reconciliation-runs/{run['run_id']}").json(),
                     c.get(f"/payments/{payment['payment_id']}/reconciliation").json())
            assert after == before
            assert after[2]["reconciliation"]["confirmed"]
            # Still refused after the restart: the invoice already has a payment.
            again = c.post("/payments", json=payment_body(quote(c, "INV-E1"), "INV-E1"))
            assert again.status_code == 409 and again.json()["error"]["code"] == "DUPLICATE_PAYMENT"
    finally:
        stop(process)


def test_concurrent_writes(folder):
    port = free_port()
    process = serve("app.main:app", port, c_env(folder), "--workers", "2")
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60) as c:
            # Ten simultaneous payments for one invoice: exactly one is created.
            quotes = [quote(c, "INV-RACE") for _ in range(10)]
            with ThreadPoolExecutor(10) as pool:
                replies = list(pool.map(
                    lambda q: c.post("/payments", json=payment_body(q, "INV-RACE")), quotes))
            codes = sorted(r.status_code for r in replies)
            assert codes == [201] + [409] * 9, [r.text for r in replies]
            assert {r.json()["error"]["code"] for r in replies if r.status_code == 409} == {
                "DUPLICATE_PAYMENT"}

            # One quote used by ten simultaneous requests: used once.
            q = quote(c, "INV-ONCE")
            with ThreadPoolExecutor(10) as pool:
                replies = list(pool.map(
                    lambda _: c.post("/payments", json=payment_body(q, "INV-ONCE")), range(10)))
            assert sorted(r.status_code for r in replies).count(201) == 1

            # Twelve simultaneous statement uploads: all saved, each with its own run.
            payment = sent_payment(c, "INV-UP")
            with ThreadPoolExecutor(12) as pool:
                runs = list(pool.map(lambda n: upload(c, payment, f"L{n}"), range(12)))
            assert [r.status_code for r in runs] == [201] * 12, [r.text for r in runs]
            ids = {r.json()["run_id"] for r in runs}
            assert len(ids) == 12
            for run_id in ids:
                assert c.get(f"/reconciliation-runs/{run_id}").status_code == 200
            # The same debit sent twelve times is still one confirmed debit.
            view = c.get(f"/payments/{payment['payment_id']}/reconciliation").json()["reconciliation"]
            assert len(view["confirmed"]) == 1 and view["candidates"] == []
    finally:
        stop(process)


def test_risk_history_is_durable_and_shared_by_workers(folder):
    """Mounted risk routes with CBIQ_RISK_DB_PATH: two worker processes, then a restart."""
    port = free_port()
    env = c_env(folder) | {"CBIQ_RISK_ROUTES": "mounted", "CBIQ_DATA_DIR": str(folder / "data"),
                           "CBIQ_RISK_DB_PATH": str(folder / "risk.db")}
    headers = {"X-Internal-Key": KEY}
    process = serve("app.main:app", port, env, "--workers", "2")
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as c:
            payment = sent_payment(c, "INV-E1")
            pid = payment["payment_id"]
            assert upload(c, payment).status_code == 201

            def assess(key):
                return c.post("/risk/assessments", json={"payment_id": pid},
                              headers=headers | ({"Idempotency-Key": key} if key else {}))

            with ThreadPoolExecutor(8) as pool:  # spread over both workers
                made = [r.json()["assessment_id"] for r in pool.map(assess, [None] * 8)]
                retried = list(pool.map(assess, ["same-key"] * 8))
            assert all(r.status_code in (201, 409) for r in retried)
            kept = {r.json()["assessment_id"] for r in retried if r.status_code == 201}
            assert len(kept) == 1
            replay = assess("same-key")
            assert replay.headers["Idempotent-Replayed"] == "true"
            history = c.get(f"/risk/payments/{pid}/assessments", headers=headers)
            assert history.headers["X-Total-Count"] == "9"
            before = history.json()
            assert set(made) | kept == {a["assessment_id"] for a in before}
    finally:
        stop(process)
    process = serve("app.main:app", port, env)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as c:
            after = c.get(f"/risk/payments/{pid}/assessments", headers=headers).json()
            assert after == before
            one = c.get(f"/risk/assessments/{before[0]['assessment_id']}/explanation",
                        headers=headers)
            assert one.status_code == 200
    finally:
        stop(process)


def test_statement_retries_save_one_run_across_workers_and_restarts(folder):
    port = free_port()
    env = c_env(folder)
    process = serve("app.main:app", port, env, "--workers", "2")
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as c:
            payment = sent_payment(c, "INV-E1")
            body = {"payment_source": "api", "transactions": [{
                "bank_line_id": "L1", "value_date": TODAY_IST,
                "debit_inr": payment["total_debit_inr"], "reference": payment["reference"],
                "description": "OUTWARD REMITTANCE Invented Supplier"}]}

            def send(_):
                return c.post("/reconciliation-runs", json=body,
                              headers={"Idempotency-Key": "stmt-http"})

            with ThreadPoolExecutor(8) as pool:
                replies = list(pool.map(send, range(8)))
            assert {r.status_code for r in replies} == {201}
            ids = {r.json()["run_id"] for r in replies}
            assert len(ids) == 1
    finally:
        stop(process)
    process = serve("app.main:app", port, env)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as c:
            again = c.post("/reconciliation-runs", json=body, headers={"Idempotency-Key": "stmt-http"})
            assert again.status_code == 201 and again.json()["run_id"] in ids
            assert again.headers["Idempotent-Replayed"] == "true"
            view = c.get(f"/payments/{payment['payment_id']}/reconciliation").json()
            assert [x["bank_line_id"] for x in view["reconciliation"]["confirmed"]] == ["L1"]
    finally:
        stop(process)
