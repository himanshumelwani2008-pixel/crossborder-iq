"""Backend C (for owner review): Idempotency-Key on POST /reconciliation-runs. Synthetic."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import db
from tests.test_payment_flow import (  # noqa: F401  (fresh_rates is autouse)
    client, fresh_rates, initiated, latest, line)


def upload(transactions, key=None, source="api"):
    headers = {"Idempotency-Key": key} if key is not None else {}
    return client.post("/reconciliation-runs", headers=headers,
                       json={"payment_source": source, "transactions": transactions})


def runs():
    with db.connect() as connection:
        return connection.execute("SELECT COUNT(*) FROM reconciliation_runs").fetchone()[0]


def test_a_retry_returns_the_saved_run_and_saves_nothing(tmp_path):
    payment = initiated()
    before = runs()
    first = upload([line(payment)], "stmt-1")
    again = upload([line(payment)], "stmt-1")
    assert first.status_code == again.status_code == 201
    assert again.json() == first.json()
    assert "Idempotent-Replayed" not in first.headers
    assert again.headers["Idempotent-Replayed"] == "true"
    assert runs() == before + 1
    view = latest(payment["payment_id"])
    assert [c["bank_line_id"] for c in view["confirmed"]] == ["L1"] and view["candidates"] == []


def test_the_same_key_with_another_statement_is_409():
    payment = initiated()
    assert upload([line(payment)], "stmt-2").status_code == 201
    before = runs()
    refused = upload([line(payment, "L9", debit_inr="5.00")], "stmt-2")
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert runs() == before
    assert upload([line(payment)], "stmt-2", source="mock").status_code == 409  # source counts


def test_without_a_key_each_upload_is_a_new_run():
    payment = initiated()
    before = runs()
    a, b = upload([line(payment)]).json(), upload([line(payment)]).json()
    assert a["run_id"] != b["run_id"] and runs() == before + 2


@pytest.mark.parametrize("key", ["", "has space", "x" * 101, "a/b", "naïve".encode()])
def test_malformed_keys_are_422(key):
    payment = initiated()
    before = runs()
    refused = upload([line(payment)], key)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "INVALID_REQUEST"
    assert runs() == before


def test_concurrent_retries_save_one_run():
    payment = initiated()
    before = runs()
    barrier = threading.Barrier(8)

    def go(_):
        barrier.wait()
        return upload([line(payment)], "stmt-race")

    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(go, range(8)))
    assert {r.status_code for r in replies} == {201}
    assert len({r.json()["run_id"] for r in replies}) == 1
    assert sum(r.headers.get("Idempotent-Replayed") == "true" for r in replies) == 7
    assert runs() == before + 1


def test_the_key_is_kept_with_the_run(tmp_path):
    payment = initiated()
    first = upload([line(payment)], "stmt-kept").json()
    with db.connect() as connection:  # a restart reads the same file
        saved = connection.execute("SELECT run_id FROM run_idempotency WHERE idempotency_key = ?",
                                   ("stmt-kept",)).fetchone()
    assert saved == (first["run_id"],)
    assert client.get(f"/reconciliation-runs/{first['run_id']}").json() == first
