"""Entry point of the CrossBorder IQ backend."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import Response

from app.errors import error
from app.integration import cors, risk
from app.routers import arrivals, payment_catalog, payments, quotes, reconciliation


def create_app() -> FastAPI:
    """Build the application. Backend B's risk routes are mounted only when
    ``CBIQ_RISK_ROUTES=mounted`` (see ``app/integration/risk.py``). Browser
    access from other origins only with ``CBIQ_CORS_ORIGINS`` (see
    ``app/integration/cors.py``)."""
    application = FastAPI(title="CrossBorder IQ API", version="0.1.0")
    cors.add_cors(application)
    application.include_router(payments.router)  # payment tracking endpoints
    application.include_router(reconciliation.router)
    application.include_router(payment_catalog.router)
    application.include_router(quotes.router)
    application.include_router(arrivals.router)
    mounted = risk.mount_requested()
    if mounted:
        risk.mount_risk_routes(application)

    @application.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, problem: RequestValidationError) -> Response:
        """Same error shape everywhere. Field names only: values may be sensitive.

        Mounted risk routes keep Backend B's own 422 body, so mounting does not
        change Backend B's contract."""
        if mounted and risk.is_risk_path(request.url.path):
            return await risk.risk_validation_error(request, problem)
        fields = sorted({str(e["loc"][-1]) for e in problem.errors()})
        return error(422, "INVALID_REQUEST", "Invalid request: " + ", ".join(fields))

    def openapi() -> dict[str, Any]:
        """FastAPI's schema, with each main-application 422 described as the body the
        handler above really sends (``ApiError``), not FastAPI's default."""
        if application.openapi_schema is None:
            schema = get_openapi(title=application.title, version=application.version,
                                 routes=application.routes)
            application.openapi_schema = _describe_validation_errors(schema)
        return application.openapi_schema

    application.openapi = openapi  # type: ignore[method-assign]

    @application.get("/health")
    def health_check() -> dict[str, str]:
        """Report that the server is running."""
        return {"status": "ok"}

    return application


# The application object. Uvicorn (the web server) looks for this name.
_DEFAULT_422 = "#/components/schemas/HTTPValidationError"
_API_ERROR = "#/components/schemas/ApiError"


#: Python 3.11 and 3.13 name HTTP 422 differently; FastAPI copies the name into
#: descriptions, so one fixed text keeps the document identical on both.
_PHRASES = {"Unprocessable Entity": "Unprocessable Content"}


def _describe_validation_errors(schema: dict[str, Any]) -> dict[str, Any]:
    for operations in schema.get("paths", {}).values():
        for operation in operations.values():
            for reply in operation.get("responses", {}).values():
                reply["description"] = _PHRASES.get(reply.get("description"), reply.get("description"))
    for path, operations in schema.get("paths", {}).items():
        if risk.is_risk_path(path):
            # Backend B's routes send FastAPI's default body, and POST /risk/assessments also
            # sends {"detail": "<text>"} for a request it refuses after validation.
            create = operations.get("post", {}) if path == "/risk/assessments" else {}
            body = create.get("responses", {}).get("422", {}).get("content", {}).get(
                "application/json", {})
            if body.get("schema", {}).get("$ref") == _DEFAULT_422:
                body["schema"] = {"anyOf": [{"$ref": _DEFAULT_422},
                                            {"$ref": "#/components/schemas/RiskError"}]}
            continue
        for operation in operations.values():
            content = operation.get("responses", {}).get("422", {}).get("content", {})
            body = content.get("application/json", {}).get("schema", {})
            if body.get("$ref") == _DEFAULT_422:
                body["$ref"] = _API_ERROR
                operation["responses"]["422"]["description"] = "Invalid request (INVALID_REQUEST)"
    components = schema.get("components", {}).get("schemas", {})
    if not any(_DEFAULT_422 in str(ops) for ops in schema.get("paths", {}).values()):
        components.pop("HTTPValidationError", None)
        components.pop("ValidationError", None)
    return schema


app = create_app()
