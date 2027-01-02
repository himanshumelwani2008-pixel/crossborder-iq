"""Backend A: optional mounting of Backend B's risk routes in the main application.

In-process tests (FastAPI TestClient). They prove routing, access control, the
adapters and contract parity. They do not prove network communication; the
real-server test is ``tests/test_backend_a_two_servers.py``. All values are invented.
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.integration import risk
from app.loaders import priority3
from app.main import create_app
from app.services import payment_store
from backend.risk_api import create_app as create_risk_app
from backend.risk_history import InMemoryAssessmentRepository
from backend.risk_service import RiskService
from backend.risk_sources import (
    HttpPaymentService, HttpReconciliationSource, InMemoryPaymentService, InMemoryReferenceData)
from tests.test_end_to_end import ACCOUNT, reference_data
from tests.test_priority3 import write as write_priority3
from tests.test_quotes import write_rates

KEY = "test-internal-key"
IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date().isoformat()
#: Backend B's router, as defined in backend/risk_api.py build_router.
RISK_ROUTES = {
    ("POST", "/risk/assessments"),
    ("GET", "/risk/assessments/{assessment_id}"),
    ("GET", "/risk/assessments/{assessment_id}/explanation"),
    ("GET", "/risk/payments/{payment_id}/assessments"),
    ("GET", "/risk/invoices/{invoice_id}/assessments"),
    ("GET", "/risk/suppliers/{supplier_id}/assessments"),
}
#: The main application's routes before this change (none removed or renamed).
MAIN_ROUTES = {
    ("GET", "/health"), ("POST", "/payments"), ("GET", "/payments"),
    ("GET", "/payments/{payment_id}"), ("GET", "/payments/{payment_id}/reconciliation"),
    ("GET", "/payments/{payment_id}/status"), ("POST", "/payments/{payment_id}/status"),
    ("POST", "/quotes"), ("POST", "/reconcile"), ("POST", "/reconciliation-runs"),
    ("GET", "/reconciliation-runs/{run_id}"), ("GET", "/arrival-estimates"),
    ("GET", "/pricing-status"),
}


@pytest.fixture(autouse=True)
def environment(monkeypatch, tmp_path):
    write_rates(tmp_path / "fx.json")
    reference_data(tmp_path / "data")
    monkeypatch.setenv("CBIQ_FX_RATES_FILE", str(tmp_path / "fx.json"))
    monkeypatch.delenv("CBIQ_FX_MAX_AGE_HOURS", raising=False)
    for name in ("CBIQ_RISK_ROUTES", "CBIQ_INTERNAL_API_KEY", "CBIQ_DATA_PREFIX",
                 "CBIQ_BACKEND_C_URL", "CBIQ_SCORE_URL", "CBIQ_SCORE_PASSWORD", "CBIQ_CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CBIQ_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr("app.loaders.priority3.current_dataset", lambda: None)
    payment_store.reset()


def mounted(monkeypatch, key=KEY):
    monkeypatch.setenv("CBIQ_RISK_ROUTES", "mounted")
    if key:
        monkeypatch.setenv("CBIQ_INTERNAL_API_KEY", key)
    return TestClient(create_app())


def routes(client):
    paths = client.get("/openapi.json").json()["paths"]
    return {(method.upper(), path) for path, operations in paths.items() for method in operations}


def pay(client, number, steps=("INITIATED", "PROCESSING", "COMPLETED")):
    quote = client.post("/quotes", json={
        "invoice_id": f"INV-E{number}", "amount": f"{number}000.00", "currency": "USD"}).json()
    created = client.post("/payments", json={
        "quote_id": quote["quote_id"], "quote_digest": quote["quote_digest"],
        "invoice_id": f"INV-E{number}", "supplier_id": "SUP-E",
        "supplier_name": "Invented Supplier", "amount": f"{number}000.00", "currency": "USD",
        "provider_id": quote["cheapest_provider_id"], "beneficiary_account": ACCOUNT})
    assert created.status_code == 201, created.text
    for status in steps:
        assert client.post(f"/payments/{created.json()['payment_id']}/status",
                           json={"status": status}).status_code == 200
    return created.json()


def statement(client, *lines):
    response = client.post("/reconciliation-runs", json={"payment_source": "api", "transactions": [
        {"bank_line_id": f"L{n}", "value_date": TODAY, "description": "Invented Supplier", **line}
        for n, line in enumerate(lines, start=1)]})
    assert response.status_code == 201, response.text
    return response.json()


def assess(client, payment_id, key=KEY):
    return client.post("/risk/assessments", json={"payment_id": payment_id},
                       headers={"X-Internal-Key": key} if key else {})


# --- configuration ---------------------------------------------------------------

def test_default_is_unchanged_and_has_no_risk_routes():
    client = TestClient(create_app())
    assert routes(client) == MAIN_ROUTES
    assert client.post("/risk/assessments", json={"payment_id": "X"}).status_code == 404


@pytest.mark.parametrize("value", ["yes", "true", "1", "Mounted", " mounted"])
def test_an_unsupported_value_is_refused(monkeypatch, value):
    monkeypatch.setenv("CBIQ_RISK_ROUTES", value)
    with pytest.raises(risk.RiskMountError, match="CBIQ_RISK_ROUTES"):
        create_app()


def test_empty_value_means_not_mounted(monkeypatch):
    monkeypatch.setenv("CBIQ_RISK_ROUTES", "")
    assert routes(TestClient(create_app())) == MAIN_ROUTES


def test_mounting_without_the_internal_key_is_refused(monkeypatch):
    monkeypatch.setenv("CBIQ_RISK_ROUTES", "mounted")
    with pytest.raises(risk.RiskMountError, match="CBIQ_INTERNAL_API_KEY"):
        create_app()


def test_mounting_without_reference_data_is_refused(monkeypatch):
    monkeypatch.delenv("CBIQ_DATA_DIR")
    monkeypatch.setenv("CBIQ_RISK_ROUTES", "mounted")
    monkeypatch.setenv("CBIQ_INTERNAL_API_KEY", KEY)
    with pytest.raises(risk.RiskMountError, match="CBIQ_DATA_DIR"):
        create_app()


def test_unreadable_reference_data_is_refused(monkeypatch, tmp_path):
    monkeypatch.setenv("CBIQ_DATA_DIR", str(tmp_path / "missing"))
    monkeypatch.setenv("CBIQ_RISK_ROUTES", "mounted")
    monkeypatch.setenv("CBIQ_INTERNAL_API_KEY", KEY)
    with pytest.raises(risk.RiskMountError, match="reference data"):
        create_app()


# --- routes, access control and error contract ------------------------------------

def test_all_six_routes_are_mounted_and_nothing_else_changes(monkeypatch):
    client = mounted(monkeypatch)
    paths = list(client.get("/openapi.json").json()["paths"])
    assert len(paths) == len(set(paths))
    assert routes(client) == MAIN_ROUTES | RISK_ROUTES


def concrete(path):
    return (path.replace("{assessment_id}", "A-1").replace("{payment_id}", "PAY-1")
            .replace("{invoice_id}", "INV-1").replace("{supplier_id}", "SUP-1"))


@pytest.mark.parametrize("method, path", sorted(RISK_ROUTES))
@pytest.mark.parametrize("key", [None, "", "wrong-key", KEY + "x", KEY.upper()])
def test_every_risk_route_needs_the_exact_key(monkeypatch, method, path, key):
    client = mounted(monkeypatch)
    headers = {} if key is None else {"X-Internal-Key": key}
    response = client.request(method, concrete(path), headers=headers,
                              json={"payment_id": "PAY-1"} if method == "POST" else None)
    assert response.status_code == 401
    assert response.json() == {"detail": "A valid X-Internal-Key header is required."}


def test_the_key_is_checked_before_the_request_body(monkeypatch):
    client = mounted(monkeypatch)
    response = client.post("/risk/assessments", json={"stage": "bad", "unknown": 1})
    assert response.status_code == 401


def test_existing_routes_need_no_new_key(monkeypatch):
    client = mounted(monkeypatch)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/payments").status_code == 200
    assert client.post("/quotes", json={
        "invoice_id": "INV-E1", "amount": "1000.00", "currency": "USD"}).status_code == 200


def test_main_app_422_shape_is_unchanged_when_mounted(monkeypatch):
    client = mounted(monkeypatch)
    response = client.post("/reconcile", json={"transactions": "bad"})
    assert response.json() == {"error": {"code": "INVALID_REQUEST",
                                         "message": "Invalid request: transactions"}}


@pytest.mark.parametrize("method, path, body", [
    ("POST", "/risk/assessments", {"payment_id": "PAY-1", "stage": "bad"}),
    ("POST", "/risk/assessments", {"payment_id": "PAY-1", "payment": {}}),
    ("POST", "/risk/assessments", {}),
    ("POST", "/risk/assessments", {"payment_id": "PAY-NONE"}),
    ("GET", "/risk/assessments/none", None),
    ("GET", "/risk/assessments/none/explanation", None),
    ("GET", "/risk/payments/PAY-NONE/assessments", None),
])
def test_mounted_replies_match_backend_b_standalone(monkeypatch, method, path, body):
    """Mounting must not change Backend B's documented status codes or bodies."""
    standalone = TestClient(create_risk_app(RiskService(
        InMemoryPaymentService([]), InMemoryReferenceData(), InMemoryAssessmentRepository())))
    client = mounted(monkeypatch)
    expected = standalone.request(method, path, json=body)
    actual = client.request(method, path, json=body, headers={"X-Internal-Key": KEY})
    assert (actual.status_code, actual.json()) == (expected.status_code, expected.json())


# --- Backend C evidence through the mounted routes -------------------------------

def test_quote_to_assessment_in_one_application(monkeypatch):
    client = mounted(monkeypatch)
    first, second = pay(client, 1), pay(client, 2)

    body = assess(client, first["payment_id"]).json()
    assert not [f for f in body["risk_factors"] if f["code"].startswith("BANK_")]
    assert any("Not reconciled" in w for w in body["data_quality_warnings"])
    assert ACCOUNT not in str(body)

    statement(client, {"debit_inr": first["total_debit_inr"], "reference": first["reference"]},
              {"debit_inr": "1.00", "reference": second["reference"]})
    matched = assess(client, first["payment_id"])
    assert matched.status_code == 201
    assert not [f for f in matched.json()["risk_factors"] if f["code"].startswith("BANK_")]

    mismatch = assess(client, second["payment_id"]).json()
    bank = [f for f in mismatch["risk_factors"] if f["code"].startswith("BANK_")]
    assert [(f["code"], f["points"]) for f in bank] == [("BANK_AMOUNT_MISMATCH", 40)]
    assert any(e.startswith("reconciliation_run:") for e in bank[0]["evidence"])

    made = mismatch["assessment_id"]
    headers = {"X-Internal-Key": KEY}
    assert client.get(f"/risk/assessments/{made}", headers=headers).json() == mismatch
    assert client.get(f"/risk/assessments/{made}/explanation",
                      headers=headers).json()["assessment_id"] == made
    for path in (f"/risk/payments/{second['payment_id']}/assessments",
                 "/risk/invoices/INV-E2/assessments", "/risk/suppliers/SUP-E/assessments"):
        history = client.get(path, headers=headers)
        assert history.status_code == 200 and made in [a["assessment_id"] for a in history.json()]


def test_unknown_payment_is_404_not_an_empty_assessment(monkeypatch):
    client = mounted(monkeypatch)
    assert assess(client, "PAY-NONE").status_code == 404


def test_priority3_not_loaded_is_503_not_404(monkeypatch):
    client = mounted(monkeypatch)
    response = assess(client, "P3PAY000001")
    assert response.status_code == 503
    assert "No assessment was made" in response.json()["detail"]


def test_unreadable_priority3_data_is_503(monkeypatch):
    client = mounted(monkeypatch)

    def broken():
        raise priority3.DataError("broken file")
    monkeypatch.setattr("app.loaders.priority3.current_dataset", broken)
    assert assess(client, "PAY-ANY").status_code == 503


def test_legacy_mock_payment_cannot_be_assessed(monkeypatch):
    """C's mock payments 1-3 have no invoice or amount. B refuses them (422), as over HTTP."""
    client = mounted(monkeypatch)
    assert assess(client, "1").status_code == 422


# --- adapters give Backend B exactly what Backend C's HTTP API gives --------------

def keyed_fetch(client):
    def get(url, timeout):
        response = client.get(url.removeprefix("http://c"), headers={"X-Internal-Key": KEY})
        return response.status_code, response.content
    return get


def test_adapters_match_backend_b_http_clients(monkeypatch, tmp_path):
    priority3._cached.cache_clear()
    monkeypatch.undo()  # real Priority 3 loader for this test
    folder = tmp_path / "p3"
    folder.mkdir()
    write_priority3(folder)
    write_rates(tmp_path / "fx.json")
    monkeypatch.setenv(priority3.ENV_VAR, str(folder))
    monkeypatch.setenv("CBIQ_DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setenv("CBIQ_FX_RATES_FILE", str(tmp_path / "fx.json"))
    monkeypatch.setenv("CBIQ_INTERNAL_API_KEY", KEY)
    monkeypatch.delenv("CBIQ_RISK_ROUTES", raising=False)
    payment_store.reset()
    client = TestClient(create_app())
    created = pay(client, 1)
    statement(client, {"debit_inr": "1.00", "reference": created["reference"]})
    try:
        http_payments = HttpPaymentService("http://c", fetch=keyed_fetch(client))
        http_recon = HttpReconciliationSource("http://c", fetch=keyed_fetch(client))
        local_payments = risk.CatalogPaymentService()
        local_recon = risk.CatalogReconciliationSource()

        assert local_payments.list_payments() == http_payments.list_payments()
        assert local_payments.skipped == http_payments.skipped
        assert local_payments.list_payments()  # not vacuous: API and Priority 3 payments
        for payment in http_payments.list_payments():
            assert local_payments.get_payment(payment.payment_id) == payment
            assert local_recon.get(payment.payment_id) == http_recon.get(payment.payment_id)
        assert local_recon.get(created["payment_id"]).candidates
        assert local_payments.get_payment("PAY-NONE") is None is http_payments.get_payment("PAY-NONE")
        assert local_recon.get("PAY-NONE") is None is http_recon.get("PAY-NONE")
    finally:
        priority3._cached.cache_clear()


def view(codes, result="needs_review", method="reference_conflict"):
    return {"run_id": "RUN-1", "created_at": "2027-01-01T00:00:00Z", "rules_version": "c-rules-x",
            "statement_from": TODAY, "statement_to": TODAY, "confirmed": [], "unmatched": [],
            "candidates": [{
                "result": result, "method": method, "explanation": "invented",
                "bank_line_id": "L1", "payment_id": None, "candidate_payment_ids": ["{id}"],
                "amount_difference_inr": "0.00", "days_after_initiation": 0, "name_score": 100,
                "problems": [{"code": c, "message": "invented", "field": "reference"}
                             for c in codes]}]}


def with_payment(v, payment_id):
    v["candidates"][0]["candidate_payment_ids"] = [payment_id]
    return v


@pytest.mark.parametrize("codes", [
    ["LINE_ALREADY_USED"], ["POSSIBLE_REPEAT_UPLOAD"],
    ["LINE_ALREADY_USED", "POSSIBLE_REPEAT_UPLOAD"], ["SOME_FUTURE_CODE"]])
def test_new_and_unknown_problem_codes_are_kept_and_prove_no_duplicate(monkeypatch, codes):
    """Codes Backend A does not know are passed on unchanged. None of them alone is
    scored as a confirmed duplicate: Backend B's own rules decide (here: under review)."""
    client = mounted(monkeypatch)
    payment = pay(client, 3)
    monkeypatch.setattr("app.services.reconciliation_runs.latest_for",
                        lambda pid, *_: with_payment(view(codes), pid))
    seen = risk.CatalogReconciliationSource().get(payment["payment_id"])
    assert [p["code"] for p in seen.candidates[0]["problems"]] == codes

    body = assess(client, payment["payment_id"]).json()
    codes_in_factors = {f["code"] for f in body["risk_factors"]}
    assert "BANK_DUPLICATE_REFERENCE" not in codes_in_factors
    assert not {c for c in codes_in_factors if c.startswith("BANK_")}
    warning = next(w for w in body["data_quality_warnings"] if "needs review" in w)
    assert all(code in warning for code in codes)
    assert "reconciliation" in body["checks_not_run"]


@pytest.mark.parametrize("bad", [
    lambda v: v["candidates"][0]["problems"][0].update(code=7),
    lambda v: v["candidates"][0]["problems"][0].update(code=""),
    lambda v: v["candidates"][0]["problems"][0].pop("code"),
    lambda v: v["candidates"][0].update(result="matched"),
    lambda v: v["candidates"][0].update(candidate_payment_ids=["PAY-OTHER"]),
    lambda v: v.pop("run_id"),
])
def test_untrustworthy_evidence_is_refused_not_repaired(monkeypatch, bad):
    """The adapter refuses the view (InvalidPaymentResponse). Backend B's own service
    then treats reconciliation as unavailable, as it does over HTTP: not checked,
    no bank factor and no confirmation built from the bad view."""
    client = mounted(monkeypatch)
    payment = pay(client, 4)

    def broken(pid, *_):
        v = with_payment(view(["AMOUNT_MISMATCH"]), pid)
        bad(v)
        return v
    monkeypatch.setattr("app.services.reconciliation_runs.latest_for", broken)
    with pytest.raises(risk.InvalidPaymentResponse):
        risk.CatalogReconciliationSource().get(payment["payment_id"])
    body = assess(client, payment["payment_id"]).json()
    assert "reconciliation" in body["checks_not_run"]
    assert any("Reconciliation unavailable: Invalid reconciliation from Backend C." in w
               for w in body["data_quality_warnings"] + body["checks_not_run"])
    assert not [f for f in body["risk_factors"] if f["code"].startswith("BANK_")]


def test_missing_evidence_is_never_a_confirmation(monkeypatch):
    client = mounted(monkeypatch)
    payment = pay(client, 5)
    monkeypatch.setattr("app.services.reconciliation_runs.latest_for", lambda pid, *_: None)
    body = assess(client, payment["payment_id"]).json()
    assert "reconciliation" in body["checks_not_run"]
    assert any("Not reconciled" in w for w in body["data_quality_warnings"])
