"""Measure response times of the whole backend over real HTTP. Synthetic data only.

    python scripts/measure_performance.py

Starts one uvicorn process (one worker, risk routes mounted) on a free local port with a
temporary database and invented FX rates and reference data, then times: quotes, payment
creation, statement uploads of 100 / 1,000 / 10,000 lines (10,000 is the request limit),
risk assessments, and quotes sent by 10 clients at once. Prints milliseconds.

The project has no performance requirement (no SLA); these are measurements, not targets.
"""

import os
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_end_to_end import free_port, reference_data  # noqa: E402
from tests.test_quotes import write_rates  # noqa: E402

KEY = "measurement-only"


def timed(call):
    start = time.perf_counter()
    reply = call()
    return (time.perf_counter() - start) * 1000, reply


def summary(name, samples):
    samples = sorted(samples)
    p95 = samples[max(0, round(0.95 * len(samples)) - 1)]
    print(f"{name:44} n={len(samples):4}  median {statistics.median(samples):8.1f}  "
          f"p95 {p95:8.1f}  max {samples[-1]:8.1f}")


def main():
    folder = Path(tempfile.mkdtemp())
    write_rates(folder / "fx.json")
    reference_data(folder / "data")
    env = {k: v for k, v in os.environ.items() if not k.startswith("CBIQ_")} | {
        "PYTHONDONTWRITEBYTECODE": "1", "CBIQ_DB_PATH": str(folder / "p.db"),
        "CBIQ_FX_RATES_FILE": str(folder / "fx.json"), "CBIQ_DATA_DIR": str(folder / "data"),
        "CBIQ_RISK_ROUTES": "mounted", "CBIQ_INTERNAL_API_KEY": KEY}
    port = free_port()
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port),
                               "--log-level", "warning"], cwd=ROOT, env=env)
    try:
        c = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=300)
        for _ in range(100):
            try:
                c.get("/health")
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        print(f"Python {sys.version.split()[0]}, one uvicorn worker, SQLite at {folder}")

        summary("POST /quotes", [timed(lambda: c.post("/quotes", json={
            "invoice_id": f"INV-Q{n}", "amount": "1234.56", "currency": "USD"}))[0] for n in range(200)])

        created, payments = [], []
        for n in range(100):
            q = c.post("/quotes", json={"invoice_id": f"INV-P{n}", "amount": "1000.00",
                                        "currency": "USD"}).json()
            ms, reply = timed(lambda: c.post("/payments", json={
                "quote_id": q["quote_id"], "quote_digest": q["quote_digest"],
                "invoice_id": f"INV-P{n}", "supplier_id": "SUP-E", "supplier_name": "Invented Supplier",
                "amount": "1000.00", "currency": "USD", "provider_id": q["cheapest_provider_id"]}))
            assert reply.status_code == 201, reply.text
            created.append(ms)
            payments.append(reply.json())
        summary("POST /payments", created)
        for p in payments:
            for status in ("INITIATED", "PROCESSING", "COMPLETED"):
                c.post(f"/payments/{p['payment_id']}/status", json={"status": status})
        today = c.get(f"/payments/{payments[0]['payment_id']}").json()["sent_at"][:10]

        for size in (100, 1_000, 10_000):
            lines = [{"bank_line_id": f"S{size}-{n}", "value_date": today,
                      "debit_inr": f"{1000 + n}.00", "reference": f"UNKNOWN-{n}",
                      "description": f"OUTWARD REMITTANCE {n}"} for n in range(size)]
            lines[0] = {**lines[0], "reference": payments[0]["reference"],
                        "debit_inr": payments[0]["total_debit_inr"]}
            ms, reply = timed(lambda: c.post("/reconciliation-runs", json={
                "payment_source": "api", "transactions": lines}))
            assert reply.status_code == 201, reply.text[:300]
            summary(f"POST /reconciliation-runs ({size} lines)", [ms])

        summary("POST /risk/assessments", [timed(lambda: c.post(
            "/risk/assessments", json={"payment_id": p["payment_id"]},
            headers={"X-Internal-Key": KEY}))[0] for p in payments[:50]])
        summary("GET /risk/payments/{id}/assessments", [timed(lambda: c.get(
            f"/risk/payments/{p['payment_id']}/assessments",
            headers={"X-Internal-Key": KEY}))[0] for p in payments[:50]])

        start = time.perf_counter()
        with ThreadPoolExecutor(10) as pool:
            results = list(pool.map(lambda n: timed(lambda: c.post("/quotes", json={
                "invoice_id": f"INV-C{n}", "amount": "99.00", "currency": "USD"})), range(200)))
        wall = time.perf_counter() - start
        assert all(r.status_code == 200 for _, r in results)
        summary("POST /quotes, 10 clients at once", [ms for ms, _ in results])
        print(f"{'  throughput':44} {len(results) / wall:.0f} requests/second")
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    main()
