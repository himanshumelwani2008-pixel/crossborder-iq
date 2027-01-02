"""Backend B: durable history, Idempotency-Key, paging, OpenAPI values. Synthetic data."""

import multiprocessing
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from backend import risk_history_sqlite
from backend.risk_api import create_app, repository_from_env
from backend.risk_engine import evaluate
from backend.risk_history import IdempotencyConflict, InMemoryAssessmentRepository
from backend.risk_history_sqlite import SqliteAssessmentRepository
from backend.risk_models import Recommendation, RiskLevel, Severity
from backend.risk_records import PaymentData
from backend.risk_service import RiskService
from backend.risk_sources import InMemoryPaymentService, InMemoryReferenceData

PAYMENTS = [PaymentData("P1", "I1", "S1", D("100"), "USD"),
            PaymentData("P2", "I1", "S1", D("200"), "USD"),
            PaymentData("P3", "I9", "S2", D("300"), "USD")]


def service(repository):
    return RiskService(InMemoryPaymentService(PAYMENTS), InMemoryReferenceData(), repository)


def api(repository):
    return TestClient(create_app(service(repository)))


@pytest.fixture(params=["memory", "sqlite"])
def repository(request, tmp_path):
    if request.param == "memory":
        return InMemoryAssessmentRepository()
    return SqliteAssessmentRepository(tmp_path / "risk.db")


# --- Durable history -----------------------------------------------------------


def test_sqlite_round_trip_is_exact(tmp_path):
    repo = SqliteAssessmentRepository(tmp_path / "risk.db")
    record = service(repo).assess("P1", ["invoice"])
    again = repo.get(record.assessment_id)
    assert again == record
    assert isinstance(again.risk_level, RiskLevel) and isinstance(again.recommendation, Recommendation)
    assert all(isinstance(f.severity, Severity) for f in again.risk_factors)


def test_history_survives_a_restart(tmp_path):
    first = service(SqliteAssessmentRepository(tmp_path / "risk.db")).assess("P1")
    reopened = SqliteAssessmentRepository(tmp_path / "risk.db")  # a new process would do this
    assert reopened.get(first.assessment_id) == first
    assert reopened.by_payment("P1") == (first,)


def test_history_is_append_only(repository):
    record = service(repository).assess("P1")
    with pytest.raises(ValueError, match="never overwritten"):
        repository.add(record)
    assert repository.by_payment("P1") == (record,)


def test_a_reassessment_is_a_new_record_and_the_old_one_is_unchanged(repository):
    svc = service(repository)
    old = svc.assess("P1")
    new = svc.assess("P1", ["invoice"])
    assert old.assessment_id != new.assessment_id
    assert repository.by_payment("P1") == (old, new)  # oldest first
    assert repository.get(old.assessment_id) == old


def test_history_filters_do_not_leak(repository):
    svc = service(repository)
    one, two, three = svc.assess("P1"), svc.assess("P2"), svc.assess("P3")
    assert repository.by_payment("P1") == (one,)
    assert repository.by_invoice("I1") == (one, two)
    assert repository.by_supplier("S2") == (three,)
    assert repository.by_payment("nope") == () and repository.get("nope") is None


def test_sqlite_schema_is_created_once_and_keeps_data(tmp_path):
    path = tmp_path / "risk.db"
    record = service(SqliteAssessmentRepository(path)).assess("P1")
    SqliteAssessmentRepository(path)  # schema creation runs again
    tables = {r[0] for r in sqlite3.connect(path).execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"risk_assessments", "risk_idempotency"} <= tables
    assert SqliteAssessmentRepository(path).get(record.assessment_id) == record


def test_parallel_threads_each_save_one_record(tmp_path):
    repo = SqliteAssessmentRepository(tmp_path / "risk.db")
    svc = service(repo)
    with ThreadPoolExecutor(8) as pool:
        ids = list(pool.map(lambda _: svc.assess("P1").assessment_id, range(40)))
    assert len(set(ids)) == 40
    # Thread order is not defined, so compare as sets: every one saved, none lost.
    assert sorted(r.assessment_id for r in repo.by_payment("P1")) == sorted(ids)


def _assess_in_process(path: str, count: int) -> None:
    svc = service(SqliteAssessmentRepository(path))
    for _ in range(count):
        svc.assess("P1")


def test_separate_processes_share_one_history(tmp_path):
    path = str(tmp_path / "risk.db")
    SqliteAssessmentRepository(path)
    context = multiprocessing.get_context("spawn")
    workers = [context.Process(target=_assess_in_process, args=(path, 10)) for _ in range(3)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)
        assert worker.exitcode == 0
    records = SqliteAssessmentRepository(path).by_payment("P1")
    assert len(records) == 30 and len({r.assessment_id for r in records}) == 30


def test_environment_selects_the_store(monkeypatch, tmp_path):
    monkeypatch.delenv(risk_history_sqlite.ENV_VAR, raising=False)
    assert isinstance(repository_from_env(), InMemoryAssessmentRepository)
    monkeypatch.setenv(risk_history_sqlite.ENV_VAR, str(tmp_path / "x" / "risk.db"))
    assert isinstance(repository_from_env(), SqliteAssessmentRepository)
    assert (tmp_path / "x" / "risk.db").exists()


# --- Idempotency-Key -----------------------------------------------------------


def post(client, body, key=None):
    headers = {"Idempotency-Key": key} if key is not None else {}
    return client.post("/risk/assessments", json=body, headers=headers)


def test_a_retry_with_the_same_key_returns_the_same_assessment(repository):
    client = api(repository)
    first = post(client, {"payment_id": "P1"}, "retry-1")
    second = post(client, {"payment_id": "P1"}, "retry-1")
    assert first.status_code == second.status_code == 201
    assert second.json() == first.json()
    assert "Idempotent-Replayed" not in first.headers
    assert second.headers["Idempotent-Replayed"] == "true"
    assert len(repository.by_payment("P1")) == 1


def test_the_same_key_with_a_different_body_is_409(repository):
    client = api(repository)
    assert post(client, {"payment_id": "P1"}, "k").status_code == 201
    refused = post(client, {"payment_id": "P2"}, "k")
    assert refused.status_code == 409 and "different request" in refused.json()["detail"]
    refused = post(client, {"payment_id": "P1", "stage": "pre_payment"}, "k")
    assert refused.status_code == 409
    assert repository.by_payment("P2") == ()


def test_without_a_key_each_request_is_a_new_assessment(repository):
    client = api(repository)
    ids = {post(client, {"payment_id": "P1"}).json()["assessment_id"] for _ in range(3)}
    assert len(ids) == 3 and len(repository.by_payment("P1")) == 3


def test_a_new_key_is_an_intentional_reassessment(repository):
    client = api(repository)
    a = post(client, {"payment_id": "P1"}, "first").json()
    b = post(client, {"payment_id": "P1"}, "second").json()
    assert a["assessment_id"] != b["assessment_id"]


def test_a_failed_request_does_not_use_up_its_key(repository):
    payments = InMemoryPaymentService([])
    client = TestClient(create_app(RiskService(payments, InMemoryReferenceData(), repository)))
    assert post(client, {"payment_id": "P1"}, "k").status_code == 404
    payments_now = InMemoryPaymentService(PAYMENTS)
    client = TestClient(create_app(RiskService(payments_now, InMemoryReferenceData(), repository)))
    assert post(client, {"payment_id": "P1"}, "k").status_code == 201


@pytest.mark.parametrize("key", ["", "has space", "x" * 101, "naïve".encode(), "a/b"])
def test_malformed_keys_are_refused(repository, key):
    assert post(api(repository), {"payment_id": "P1"}, key).status_code == 422
    assert repository.by_payment("P1") == ()


def test_concurrent_retries_make_one_assessment(tmp_path):
    repo = SqliteAssessmentRepository(tmp_path / "risk.db")
    client = api(repo)
    barrier = threading.Barrier(8)

    def go(_):
        barrier.wait()
        return post(client, {"payment_id": "P1"}, "same")

    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(go, range(8)))
    made = {r.json()["assessment_id"] for r in replies if r.status_code == 201}
    assert len(made) == 1 and len(repo.by_payment("P1")) == 1
    # A retry that raced the first one is told to try again, never given a new record.
    assert {r.status_code for r in replies} <= {201, 409}


def test_a_key_survives_a_restart(tmp_path):
    path = tmp_path / "risk.db"
    first = post(api(SqliteAssessmentRepository(path)), {"payment_id": "P1"}, "k").json()
    again = post(api(SqliteAssessmentRepository(path)), {"payment_id": "P1"}, "k")
    assert again.json() == first and again.headers["Idempotent-Replayed"] == "true"


def test_an_abandoned_reservation_can_be_taken_over(tmp_path, monkeypatch):
    repo = SqliteAssessmentRepository(tmp_path / "risk.db")
    assert repo.reserve("k", "f") is None  # a request that died before saving
    with pytest.raises(IdempotencyConflict, match="still being assessed"):
        repo.reserve("k", "f")
    later = time.time() + risk_history_sqlite.STALE_RESERVATION_SECONDS + 1
    monkeypatch.setattr(risk_history_sqlite.time, "time", lambda: later)
    assert repo.reserve("k", "f") is None


def test_a_slow_request_cannot_save_a_second_record_after_a_takeover(tmp_path, monkeypatch):
    """A reservation taken over after 60 s: whichever request saves second is refused,
    so one key never names two assessments."""
    repo = SqliteAssessmentRepository(tmp_path / "risk.db")
    svc = service(repo)
    assert repo.reserve("k", "f") is None            # request A starts, then stalls
    later = time.time() + risk_history_sqlite.STALE_RESERVATION_SECONDS + 1
    monkeypatch.setattr(risk_history_sqlite.time, "time", lambda: later)
    assert repo.reserve("k", "f") is None            # retry B takes the key over
    kept = svc.assess("P1", idempotency_key="k")     # B saves
    with pytest.raises(IdempotencyConflict):
        svc.assess("P1", idempotency_key="k")        # A finally finishes: refused
    assert repo.by_payment("P1") == (kept,)
    assert repo.reserve("k", "f") == kept.assessment_id


def test_a_save_under_a_released_key_is_refused(repository):
    repository.reserve("k", "f")
    repository.release("k")                          # e.g. another attempt failed and let go
    with pytest.raises(IdempotencyConflict):
        service(repository).assess("P1", idempotency_key="k")
    assert repository.by_payment("P1") == ()


def test_a_refused_save_is_a_409_not_a_500(tmp_path, monkeypatch):
    repo = SqliteAssessmentRepository(tmp_path / "risk.db")
    client = api(repo)
    real_reserve = repo.reserve

    def reserve_then_lose_the_key(key, fingerprint):
        found = real_reserve(key, fingerprint)
        repo.release(key)                            # the key is gone before the save
        return found

    monkeypatch.setattr(repo, "reserve", reserve_then_lose_the_key)
    reply = client.post("/risk/assessments", json={"payment_id": "P1"},
                        headers={"Idempotency-Key": "k"})
    assert reply.status_code == 409 and "detail" in reply.json()
    assert repo.by_payment("P1") == ()


# --- Paging --------------------------------------------------------------------


def test_history_pages_keep_order_and_report_the_total(repository):
    client = api(repository)
    ids = [post(client, {"payment_id": "P1"}).json()["assessment_id"] for _ in range(5)]
    whole = client.get("/risk/payments/P1/assessments")
    assert [a["assessment_id"] for a in whole.json()] == ids and whole.headers["X-Total-Count"] == "5"
    page = client.get("/risk/payments/P1/assessments?limit=2&offset=2")
    assert [a["assessment_id"] for a in page.json()] == ids[2:4]
    assert page.headers["X-Total-Count"] == "5"
    assert client.get("/risk/invoices/I1/assessments?offset=9").json() == []
    for bad in ("limit=0", "limit=201", "offset=-1", "limit=x"):
        assert client.get(f"/risk/suppliers/S1/assessments?{bad}").status_code == 422


# --- OpenAPI values ------------------------------------------------------------


def test_standalone_openapi_lists_backend_b_values_and_errors():
    schema = api(InMemoryAssessmentRepository()).get("/openapi.json").json()
    parts = schema["components"]["schemas"]
    assert set(parts["RiskLevel"]["enum"]) == {v.value for v in RiskLevel}
    assert set(parts["Recommendation"]["enum"]) == {v.value for v in Recommendation}
    assert set(parts["Severity"]["enum"]) == {v.value for v in Severity}
    out = parts["AssessmentOut"]["properties"]
    assert set(out["assessment_status"]["enum"]) == {"COMPLETED", "INCOMPLETE"}
    assert set(out["data_confidence"]["enum"]) == {"HIGH", "MEDIUM", "LOW"}
    create = schema["paths"]["/risk/assessments"]["post"]
    assert set(create["responses"]) >= {"201", "404", "409", "422", "502", "503"}
    bodies = create["responses"]["422"]["content"]["application/json"]["schema"]["anyOf"]
    assert {b["$ref"].rsplit("/", 1)[1] for b in bodies} == {"HTTPValidationError", "ProblemDetail"}
    params = {p["name"] for p in create["parameters"]}
    assert "Idempotency-Key" in params


def test_the_text_422_is_what_the_document_says():
    reply = post(api(InMemoryAssessmentRepository()), {"payment_id": "P1", "payment": {}})
    assert reply.status_code == 422 and isinstance(reply.json()["detail"], str)


# --- A second duplicate-reference line is evidence, not extra points ------------


def test_two_duplicate_reference_lines_count_once_and_both_stay_visible():
    """The engine lists each bank line as evidence but counts a group's weight once."""
    from datetime import date

    from backend.risk_bank import Reconciliation
    from tests.test_risk_engine import base

    def item(line_id):
        return {"result": "needs_review", "method": "duplicate_reference", "bank_line_id": line_id,
                "candidate_payment_ids": ["P9"], "payment_id": None,
                "problems": [{"code": "REFERENCE_DUPLICATE"}]}
    rec = Reconciliation("R", "c", date(2026, 6, 1), date(2026, 6, 30),
                         candidates=(item("L1"), item("L2")))
    result = evaluate(base(reconciliation=rec, as_of=date(2026, 6, 30)))
    dup = [f for f in result.factors if f.code == "BANK_DUPLICATE_REFERENCE"]
    assert [f.points for f in dup] == [50, 0]
    assert "bank_line:L1" in dup[0].evidence and "bank_line:L2" in dup[1].evidence
    assert result.risk_score == 50
