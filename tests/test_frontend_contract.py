"""Frontend-facing contract: the published OpenAPI documents are the real API.

* docs/openapi/*.json must equal what the code generates (regenerate with
  ``python scripts/export_openapi.py``) and be valid OpenAPI 3.1;
* the set of operations is pinned, so a route cannot appear or vanish silently;
* real replies (successes and errors) must be documented for their status and
  validate against the documented schema;
* Backend B's string fields only carry the values listed in docs/frontend_backend_integration.md.

In-process (TestClient). Values are invented.
"""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from openapi_spec_validator import validate

from backend.risk_models import Recommendation, RiskLevel, Severity
from scripts.export_openapi import DEFAULT, WITH_RISK, generate, text
from tests.test_backend_a_risk_mounting import (  # noqa: F401 (fixture)
    KEY, TODAY, assess, environment, mounted, pay, statement)

DEFAULT_OPERATIONS = {
    ("get", "/health"), ("get", "/payments"), ("post", "/payments"), ("get", "/payments/{payment_id}"),
    ("get", "/payments/{payment_id}/reconciliation"), ("get", "/payments/{payment_id}/status"),
    ("post", "/payments/{payment_id}/status"), ("post", "/quotes"), ("post", "/reconcile"),
    ("get", "/arrival-estimates"),
    ("get", "/pricing-status"),
    ("post", "/reconciliation-runs"), ("get", "/reconciliation-runs/{run_id}")}
RISK_OPERATIONS = {
    ("post", "/risk/assessments"), ("get", "/risk/assessments/{assessment_id}"),
    ("get", "/risk/assessments/{assessment_id}/explanation"),
    ("get", "/risk/payments/{payment_id}/assessments"),
    ("get", "/risk/invoices/{invoice_id}/assessments"),
    ("get", "/risk/suppliers/{supplier_id}/assessments")}


@pytest.fixture(scope="module")
def documents():
    return generate()


def operations(document):
    return {(m, p) for p, ops in document["paths"].items() for m in ops}


def test_committed_documents_match_the_code(documents):
    default, with_risk = documents
    assert DEFAULT.read_text(encoding="utf-8") == text(default), "run scripts/export_openapi.py"
    assert WITH_RISK.read_text(encoding="utf-8") == text(with_risk), "run scripts/export_openapi.py"


def test_documents_are_valid_openapi(documents):
    for document in documents:
        validate(document)
        assert document["openapi"].startswith("3.1")


def test_operations_are_exactly_the_published_ones(documents):
    default, with_risk = documents
    assert operations(default) == DEFAULT_OPERATIONS
    assert operations(with_risk) == DEFAULT_OPERATIONS | RISK_OPERATIONS


def test_risk_routes_declare_the_internal_key_and_nothing_else_does(documents):
    _, with_risk = documents
    assert with_risk["components"]["securitySchemes"] == {"InternalKey": {
        "type": "apiKey", "in": "header", "name": "X-Internal-Key",
        "description": with_risk["components"]["securitySchemes"]["InternalKey"]["description"]}}
    for method, path in operations(with_risk):
        operation = with_risk["paths"][path][method]
        if (method, path) in RISK_OPERATIONS:
            assert operation["security"] == [{"InternalKey": []}]
            assert "401" in operation["responses"]
        else:
            assert "security" not in operation


def test_main_application_errors_are_documented_as_the_error_envelope(documents):
    for document in documents:
        for method, path in operations(document):
            if path.startswith("/risk"):
                continue
            for status, reply in document["paths"][path][method]["responses"].items():
                if status.startswith(("4", "5")):
                    ref = reply["content"]["application/json"]["schema"]["$ref"]
                    name = ref.rsplit("/", 1)[1]
                    assert name in {"ApiError", "ErrorResponse", "ArrivalErrorResponse"}, (method, path, status)
                    schemas = document["components"]["schemas"]
                    envelope = schemas[name]
                    assert envelope["required"] == ["error"] and set(envelope["properties"]) == {"error"}
                    detail = schemas[envelope["properties"]["error"]["$ref"].rsplit("/", 1)[1]]
                    assert set(detail["properties"]) == {"code", "message"} == set(detail["required"])


def check(document, method, template, reply):
    """The reply's status is documented for the operation and its body fits the schema."""
    responses = document["paths"][template][method]["responses"]
    status = str(reply.status_code)
    assert status in responses, f"{method.upper()} {template} {status} is not documented"
    schema = responses[status].get("content", {}).get("application/json", {}).get("schema")
    if schema is not None:
        errors = sorted(Draft202012Validator({**schema, "components": document["components"]})
                        .iter_errors(reply.json()), key=str)
        assert not errors, f"{method.upper()} {template} {status}: {errors[0].message}"
    return reply


def test_real_replies_match_the_documents(monkeypatch, documents, tmp_path):
    _, doc = documents
    c = mounted(monkeypatch)
    h = {"X-Internal-Key": KEY}

    from app.services import arrivals
    from tests.test_backend_a_arrivals import write as write_history
    monkeypatch.setenv(arrivals.HISTORY_ENV_VAR, str(tmp_path / "absent.csv"))
    check(doc, "get", "/arrival-estimates", c.get("/arrival-estimates?currency=USD"))  # 503
    write_history(tmp_path / "history.csv")
    monkeypatch.setenv(arrivals.HISTORY_ENV_VAR, str(tmp_path / "history.csv"))
    check(doc, "get", "/arrival-estimates",
          c.get("/arrival-estimates?currency=USD&initiated_at=2026-01-07T10:00:00%2B05:30"))
    check(doc, "get", "/arrival-estimates", c.get("/arrival-estimates?currency=AED"))
    check(doc, "get", "/arrival-estimates", c.get("/arrival-estimates?currency=usd"))

    check(doc, "get", "/health", c.get("/health"))
    quote = check(doc, "post", "/quotes", c.post("/quotes", json={
        "invoice_id": "INV-E7", "amount": "7000.00", "currency": "USD"})).json()
    check(doc, "post", "/quotes", c.post("/quotes", json={"invoice_id": "I", "amount": "１", "currency": "USD"}))
    check(doc, "post", "/quotes", c.post("/quotes", json={"invoice_id": "I", "amount": "1", "currency": "XXX"}))
    check(doc, "post", "/quotes", c.post("/quotes", json={"invoice_id": "I", "amount": "1", "currency": "GBP"}))
    check(doc, "post", "/quotes", c.post("/quotes", json={"invoice_id": "I", "amount": "1", "currency": "EUR"}))

    payment = pay(c, 1)
    pid = payment["payment_id"]
    check(doc, "post", "/payments", c.post("/payments", json={**{
        "quote_id": quote["quote_id"], "quote_digest": quote["quote_digest"], "invoice_id": "INV-E1",
        "supplier_id": "SUP-E", "supplier_name": "Invented Supplier", "amount": "7000.00",
        "currency": "USD", "provider_id": quote["cheapest_provider_id"]}}))  # refused
    check(doc, "post", "/payments", c.post("/payments", json={"quote_id": "nope"}))
    check(doc, "get", "/payments", c.get("/payments"))
    check(doc, "get", "/payments", c.get("/payments?limit=999"))
    check(doc, "get", "/payments/{payment_id}", c.get(f"/payments/{pid}"))
    check(doc, "get", "/payments/{payment_id}", c.get("/payments/NOPE"))
    check(doc, "get", "/payments/{payment_id}/status", c.get(f"/payments/{pid}/status"))
    check(doc, "post", "/payments/{payment_id}/status",
          c.post(f"/payments/{pid}/status", json={"status": "CREATED"}))
    check(doc, "post", "/payments/{payment_id}/status", c.post(f"/payments/{pid}/status", json={}))
    check(doc, "get", "/payments/{payment_id}/reconciliation", c.get(f"/payments/{pid}/reconciliation"))

    run = statement(c, {"debit_inr": "1.00", "reference": payment["reference"]})
    check(doc, "get", "/reconciliation-runs/{run_id}", c.get(f"/reconciliation-runs/{run['run_id']}"))
    check(doc, "get", "/reconciliation-runs/{run_id}", c.get("/reconciliation-runs/NOPE"))
    check(doc, "post", "/reconciliation-runs", c.post("/reconciliation-runs", json={"transactions": "x"}))
    check(doc, "get", "/payments/{payment_id}/reconciliation", c.get(f"/payments/{pid}/reconciliation"))
    check(doc, "post", "/reconcile", c.post("/reconcile", json={"payments": [], "transactions": []}))
    check(doc, "post", "/reconcile", c.post("/reconcile", json={}))

    check(doc, "post", "/risk/assessments", c.post("/risk/assessments", json={"payment_id": pid}))
    check(doc, "post", "/risk/assessments", c.post("/risk/assessments", json={}, headers=h))
    check(doc, "post", "/risk/assessments", c.post("/risk/assessments", json={"payment_id": "NOPE"}, headers=h))
    record = check(doc, "post", "/risk/assessments", assess(c, pid)).json()
    aid = record["assessment_id"]
    check(doc, "get", "/risk/assessments/{assessment_id}", c.get(f"/risk/assessments/{aid}", headers=h))
    check(doc, "get", "/risk/assessments/{assessment_id}", c.get("/risk/assessments/NOPE", headers=h))
    check(doc, "get", "/risk/assessments/{assessment_id}/explanation",
          c.get(f"/risk/assessments/{aid}/explanation", headers=h))
    for template, value in (("/risk/payments/{payment_id}/assessments", pid),
                            ("/risk/invoices/{invoice_id}/assessments", record["invoice_id"]),
                            ("/risk/suppliers/{supplier_id}/assessments", record["supplier_id"])):
        path = template.replace(template[template.index("{"):template.index("}") + 1], value)
        history = check(doc, "get", template, c.get(path, headers=h)).json()
        assert [a["assessment_id"] for a in history] == [aid]

    # Backend B's plain-string fields, with the values the integration guide lists.
    assert record["risk_level"] in set(RiskLevel)
    assert record["recommendation"] in set(Recommendation)
    assert record["assessment_status"] in {"COMPLETED", "INCOMPLETE"}
    assert record["data_confidence"] in {"HIGH", "MEDIUM", "LOW"}
    assert {f["severity"] for f in record["risk_factors"]} <= set(Severity)


def test_listed_backend_b_values_are_backend_b_s():
    assert set(RiskLevel) == {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
    assert set(Recommendation) == {
        "CONTINUE_STANDARD_CHECKS", "REVIEW_REQUIRED", "MANUAL_REVIEW_BEFORE_PAYMENT"}
    assert set(Severity) == {"LOW", "MEDIUM", "HIGH", "UNKNOWN"}


def test_problem_codes_published_to_the_frontend(documents):
    codes = documents[0]["components"]["schemas"]["Problem"]["properties"]["code"]["enum"]
    assert {"REFERENCE_DUPLICATE", "LINE_ALREADY_USED", "POSSIBLE_REPEAT_UPLOAD"} <= set(codes)
    assert len(codes) == 15


def test_documents_contain_no_secret_or_local_path():
    for path in (DEFAULT, WITH_RISK):
        body = path.read_text(encoding="utf-8")
        assert "placeholder" not in body and "/tmp" not in body and "/home/" not in body
        json.loads(body)


def test_tests_run_from_the_repository_root():
    assert Path("scripts/export_openapi.py").is_file()
