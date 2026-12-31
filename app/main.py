"""Entry point of the CrossBorder IQ backend."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError

from app.errors import error
from app.routers import payment_catalog, payments, quotes, reconciliation

# The application object. Uvicorn (the web server) looks for this name.
app = FastAPI(title="CrossBorder IQ API", version="0.1.0")
app.include_router(payments.router)  # payment tracking endpoints
app.include_router(reconciliation.router)
app.include_router(payment_catalog.router)
app.include_router(quotes.router)


@app.exception_handler(RequestValidationError)
def invalid_request(request: Request, problem: RequestValidationError):
    """Same error shape everywhere. Field names only: values may be sensitive."""
    fields = sorted({str(e["loc"][-1]) for e in problem.errors()})
    return error(422, "INVALID_REQUEST", "Invalid request: " + ", ".join(fields))


@app.get("/health")
def health_check():
    """Report that the server is running."""
    return {"status": "ok"}
