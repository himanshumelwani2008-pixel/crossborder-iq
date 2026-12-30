"""Entry point of the CrossBorder IQ backend."""

from fastapi import FastAPI

from app.routers import payments, reconciliation

# The application object. Uvicorn (the web server) looks for this name.
app = FastAPI(title="CrossBorder IQ API", version="0.1.0")
app.include_router(payments.router)  # payment tracking endpoints
app.include_router(reconciliation.router)


@app.get("/health")
def health_check():
    """Report that the server is running."""
    return {"status": "ok"}
