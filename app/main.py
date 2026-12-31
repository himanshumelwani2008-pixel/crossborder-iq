"""Entry point of the CrossBorder IQ backend."""

from fastapi import FastAPI

from app.routers import payment_catalog, payments, quotes, reconciliation

# The application object. Uvicorn (the web server) looks for this name.
app = FastAPI(title="CrossBorder IQ API", version="0.1.0")
app.include_router(payments.router)  # payment tracking endpoints
app.include_router(reconciliation.router)
app.include_router(payment_catalog.router)
app.include_router(quotes.router)


@app.get("/health")
def health_check():
    """Report that the server is running."""
    return {"status": "ok"}
