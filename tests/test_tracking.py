"""Automatic checks for payment tracking and the health check."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import payment_store

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_payments():
    """Give every test the original mock payments."""
    payment_store.reset()


def move(payment_id, status, reason=None):
    body = {"status": status}
    if reason is not None:
        body["reason"] = reason
    return client.post(f"/payments/{payment_id}/status", json=body)


def read(payment_id):
    return client.get(f"/payments/{payment_id}/status")


def test_health_check_still_works():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_read_status_and_history():
    body = read(2).json()
    assert body["status"] == "PROCESSING"
    assert body["is_mock"] is True
    assert [e["status"] for e in body["history"]] == [
        "CREATED", "INITIATED", "PROCESSING",
    ]


def test_full_successful_path():
    for status in ["INITIATED", "PROCESSING", "COMPLETED"]:
        assert move(1, status).status_code == 200
    body = read(1).json()
    assert body["status"] == "COMPLETED"
    assert [e["status"] for e in body["history"]] == [
        "CREATED", "INITIATED", "PROCESSING", "COMPLETED",
    ]
    assert all(e["changed_at"].endswith("Z") for e in body["history"])


@pytest.mark.parametrize("payment_id, new_status", [
    (1, "FAILED"),     # from CREATED
    (2, "FAILED"),     # from PROCESSING
    (2, "RETURNED"),   # from PROCESSING
    (3, "RETURNED"),   # from COMPLETED
])
def test_failed_and_returned(payment_id, new_status):
    response = move(payment_id, new_status, "Simulated reason")
    assert response.status_code == 200
    assert response.json()["status"] == new_status
    assert response.json()["history"][-1]["reason"] == "Simulated reason"


def test_failed_from_initiated():
    move(1, "INITIATED")
    assert move(1, "FAILED", "Simulated reason").status_code == 200


@pytest.mark.parametrize("payment_id, new_status", [
    (1, "COMPLETED"),    # skips steps
    (3, "PROCESSING"),   # goes backwards
    (2, "PROCESSING"),   # same status again
])
def test_refused_change_keeps_history(payment_id, new_status):
    before = read(payment_id).json()
    response = move(payment_id, new_status)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TRANSITION_NOT_ALLOWED"
    assert read(payment_id).json() == before


@pytest.mark.parametrize("final_status", ["FAILED", "RETURNED"])
def test_nothing_follows_a_final_status(final_status):
    move(2, final_status, "Simulated reason")
    for status in ["CREATED", "INITIATED", "PROCESSING", "COMPLETED", "FAILED", "RETURNED"]:
        assert move(2, status, "Simulated reason").status_code == 409


@pytest.mark.parametrize("new_status", ["FAILED", "RETURNED"])
@pytest.mark.parametrize("reason", [None, "   "])
def test_missing_reason(new_status, reason):
    before = read(2).json()
    response = move(2, new_status, reason)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "REASON_REQUIRED"
    assert read(2).json() == before


def test_unknown_payment():
    for response in [read(99), move(99, "INITIATED")]:
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"


def test_unknown_status_name():
    assert move(1, "LOST").status_code == 422


def test_missing_status_field():
    assert client.post("/payments/1/status", json={}).status_code == 422
