"""The one error shape every endpoint uses: {"error": {"code", "message"}}."""

from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel


class ApiErrorDetail(BaseModel):
    code: str
    message: str


class ApiError(BaseModel):
    error: ApiErrorDetail


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content={"error": {"code": code, "message": message}})


def documented(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI entries for the error statuses a route can return."""
    return {status: {"model": ApiError} for status in statuses}
