"""Entry point of the CrossBorder IQ backend."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError

from app.errors import error
from app.integration import risk
from app.routers import payment_catalog, payments, quotes, reconciliation


def create_app() -> FastAPI:
    """Build the application. Backend B's risk routes are mounted only when
    ``CBIQ_RISK_ROUTES=mounted`` (see ``app/integration/risk.py``)."""
    application = FastAPI(title="CrossBorder IQ API", version="0.1.0")
    application.include_router(payments.router)  # payment tracking endpoints
    application.include_router(reconciliation.router)
    application.include_router(payment_catalog.router)
    application.include_router(quotes.router)
    mounted = risk.mount_requested()
    if mounted:
        risk.mount_risk_routes(application)

    @application.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, problem: RequestValidationError):
        """Same error shape everywhere. Field names only: values may be sensitive.

        Mounted risk routes keep Backend B's own 422 body, so mounting does not
        change Backend B's contract."""
        if mounted and risk.is_risk_path(request.url.path):
            return await risk.risk_validation_error(request, problem)
        fields = sorted({str(e["loc"][-1]) for e in problem.errors()})
        return error(422, "INVALID_REQUEST", "Invalid request: " + ", ".join(fields))

    @application.get("/health")
    def health_check():
        """Report that the server is running."""
        return {"status": "ok"}

    return application


# The application object. Uvicorn (the web server) looks for this name.
app = create_app()
