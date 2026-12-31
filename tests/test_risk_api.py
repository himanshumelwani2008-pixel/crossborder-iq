"""API tests. Skipped if FastAPI is not installed. Synthetic data."""

from decimal import Decimal as D

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from backend.risk_api import create_app  # noqa: E402
from backend.risk_history import InMemoryAssessmentRepository  # noqa: E402
from backend.risk_records import PaymentData  # noqa: E402
from backend.risk_service import RiskService  # noqa: E402
from backend.risk_sources import (  # noqa: E402
    InMemoryPaymentService, InMemoryReferenceData, InvalidPaymentResponse,
    PaymentServiceUnavailable,
)

PAY = PaymentData("P1", "I1", "S1", D("100"), "USD")


def client(payments=None):
    service = RiskService(payments or InMemoryPaymentService([PAY]),
                          InMemoryReferenceData(), InMemoryAssessmentRepository())
    return TestClient(create_app(service))


def test_create_read_and_history():
    api = client()
    made = api.post("/risk/assessments", json={"payment_id": "P1"})
    assert made.status_code == 201
    body = made.json()
    key = body["assessment_id"]
    assert api.get(f"/risk/assessments/{key}").json() == body
    assert api.get(f"/risk/assessments/{key}/explanation").json()["risk_factors"]
    for path in ("payments/P1", "invoices/I1", "suppliers/S1"):
        assert api.get(f"/risk/{path}/assessments").json() == [body]
    assert api.get("/risk/payments/none/assessments").json() == []


def test_inline_payment():
    row = {"payment_id": "X", "invoice_id": "I", "supplier_id": "S",
           "amount": "5", "currency": "USD"}
    assert client().post("/risk/assessments", json={"payment": row}).status_code == 201


@pytest.mark.parametrize("body, status", [
    ({}, 422), ({"payment_id": ""}, 422), ({"payment_id": "nope"}, 404),
    ({"payment_id": "P1", "payment": {}}, 422), ({"payment": {"amount": 1.5}}, 422),
    ({"payment_id": "P1", "surprise": 1}, 422),
])
def test_errors(body, status):
    assert client().post("/risk/assessments", json=body).status_code == status


def test_unknown_assessment():
    assert client().get("/risk/assessments/none").status_code == 404


@pytest.mark.parametrize("error, status", [
    (PaymentServiceUnavailable("down"), 503), (InvalidPaymentResponse("bad"), 502),
])
def test_backend_c_problems(error, status):
    class Broken(InMemoryPaymentService):
        def get_payment(self, payment_id):
            raise error
    response = client(Broken()).post("/risk/assessments", json={"payment_id": "P1"})
    assert response.status_code == status
    assert "No assessment was made" in response.json()["detail"]


def test_stage_and_confidence_fields():
    api = client()
    body = api.post("/risk/assessments", json={"payment_id": "P1", "stage": "pre_payment"}).json()
    assert body["data_confidence"] == "LOW" and body["insufficient_history"] == []
    assert "amount" in body["checks_not_run"]
    key = body["assessment_id"]
    assert api.get(f"/risk/assessments/{key}/explanation").json()["data_confidence"] == "LOW"
    bad = api.post("/risk/assessments", json={"payment_id": "P1", "stage": "later"})
    assert bad.status_code == 422
