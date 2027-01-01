"""Backend A: browser access (CORS) for a separate frontend. In-process; values invented."""

import pytest
from fastapi.testclient import TestClient

from app.integration import cors
from app.main import create_app
from tests.test_backend_a_risk_mounting import KEY, environment, mounted  # noqa: F401 (fixture)

FRONTEND = "http://localhost:5173"
OTHER = "https://unlisted.example.test"


def client(monkeypatch, origins):
    monkeypatch.setenv(cors.ORIGINS_ENV_VAR, origins)
    return TestClient(create_app())


def preflight(c, path, origin=FRONTEND, method="POST", headers="content-type"):
    return c.options(path, headers={"Origin": origin, "Access-Control-Request-Method": method,
                                    "Access-Control-Request-Headers": headers})


def test_off_by_default_no_cors_headers(monkeypatch):
    monkeypatch.delenv(cors.ORIGINS_ENV_VAR, raising=False)
    c = TestClient(create_app())
    reply = c.get("/health", headers={"Origin": FRONTEND})
    assert reply.status_code == 200 and "access-control-allow-origin" not in reply.headers
    assert "access-control-allow-origin" not in preflight(c, "/quotes").headers


def test_empty_value_means_off(monkeypatch):
    assert cors.add_cors(TestClient(create_app()).app) == []
    c = client(monkeypatch, " , ")
    assert "access-control-allow-origin" not in c.get("/health", headers={"Origin": FRONTEND}).headers


def test_listed_origin_preflight(monkeypatch):
    reply = preflight(client(monkeypatch, FRONTEND), "/quotes")
    assert reply.status_code == 200
    assert reply.headers["access-control-allow-origin"] == FRONTEND
    assert "access-control-allow-credentials" not in reply.headers
    assert set(reply.headers["access-control-allow-methods"].split(", ")) == {"GET", "POST"}
    allowed = set(reply.headers["access-control-allow-headers"].lower().split(", "))
    # Starlette always adds the CORS-safelisted headers, which browsers allow anyway.
    assert allowed == {"content-type", "accept", "accept-language", "content-language"}
    assert "x-internal-key" not in allowed and "authorization" not in allowed
    assert reply.headers["access-control-max-age"] == "600"


def test_unlisted_origin_is_refused(monkeypatch):
    c = client(monkeypatch, FRONTEND)
    reply = preflight(c, "/quotes", origin=OTHER)
    assert reply.status_code == 400 and "access-control-allow-origin" not in reply.headers
    assert "access-control-allow-origin" not in c.get("/health", headers={"Origin": OTHER}).headers


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH"])
def test_other_methods_are_refused(monkeypatch, method):
    assert preflight(client(monkeypatch, FRONTEND), "/quotes", method=method).status_code == 400


@pytest.mark.parametrize("header", ["x-internal-key", "authorization", "content-type, x-internal-key"])
def test_browser_may_not_send_the_internal_key_or_other_headers(monkeypatch, header):
    reply = preflight(client(monkeypatch, FRONTEND), "/quotes", headers=header)
    assert reply.status_code == 400


def test_mounted_risk_routes_cannot_be_called_from_a_browser_with_the_key(monkeypatch):
    monkeypatch.setenv(cors.ORIGINS_ENV_VAR, FRONTEND)
    c = mounted(monkeypatch)
    assert preflight(c, "/risk/assessments", headers="content-type, x-internal-key").status_code == 400


def test_errors_are_readable_by_the_listed_frontend(monkeypatch):
    c = client(monkeypatch, FRONTEND)
    reply = c.post("/quotes", json={"invoice_id": "I", "amount": "x", "currency": "USD"},
                   headers={"Origin": FRONTEND})
    assert reply.status_code == 422 and reply.json()["error"]["code"] == "INVALID_REQUEST"
    assert reply.headers["access-control-allow-origin"] == FRONTEND
    missing = c.get("/payments/NOPE", headers={"Origin": FRONTEND})
    assert missing.status_code == 404 and missing.headers["access-control-allow-origin"] == FRONTEND


def test_several_origins_normalised_and_deduplicated(monkeypatch):
    monkeypatch.setenv(cors.ORIGINS_ENV_VAR,
                       " http://localhost:5173 ,HTTPS://App.Example.Test:8443,http://localhost:5173")
    assert cors.allowed_origins() == [FRONTEND, "https://app.example.test:8443"]
    c = TestClient(create_app())
    reply = preflight(c, "/quotes", origin="https://app.example.test:8443")
    assert reply.headers["access-control-allow-origin"] == "https://app.example.test:8443"


@pytest.mark.parametrize("value", [
    "*", "http://localhost:5173,*", "localhost:5173", "ftp://host", "http://", "http://host/",
    "http://host/app", "http://host?x=1", "http://host#f", "http://user:pw@host",
    "http://host:99999", "http://host:port", "http://hóst", "null"])
def test_bad_origins_stop_startup(monkeypatch, value):
    monkeypatch.setenv(cors.ORIGINS_ENV_VAR, value)
    with pytest.raises(cors.CorsConfigError):
        create_app()
