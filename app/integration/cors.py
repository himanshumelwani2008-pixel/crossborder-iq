"""Browser access (CORS) for a separate frontend. Backend A wiring only.

Off by default: with ``CBIQ_CORS_ORIGINS`` unset or empty, no CORS headers are
sent, so browsers allow only same-origin calls. Set it to a comma-separated list
of exact origins (``scheme://host[:port]``), for example
``http://localhost:5173,https://app.example.test``. There is no built-in
production origin: each deployment names its own.

Rules, checked at startup (a bad value stops the server):

* ``*`` is refused. Every origin must be listed.
* An origin has an ``http`` or ``https`` scheme, a host and no path, query,
  fragment or user information.
* Credentials (cookies) are not allowed: the project has no browser login.
* Browsers may send only ``Content-Type``. ``X-Internal-Key`` is a server-only
  service key and is deliberately not allowed, so a browser page cannot call
  the mounted ``/risk`` routes directly.
"""

import os
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

ORIGINS_ENV_VAR = "CBIQ_CORS_ORIGINS"
ALLOWED_METHODS = ("GET", "POST")
ALLOWED_HEADERS = ("Content-Type",)
MAX_AGE_SECONDS = 600


class CorsConfigError(RuntimeError):
    """CBIQ_CORS_ORIGINS cannot be used."""


def _origin(value: str) -> str:
    text = value.strip()
    if text == "*":
        raise CorsConfigError(f"{ORIGINS_ENV_VAR} may not contain '*'; list each frontend origin.")
    try:
        parts = urlsplit(text)
        port = parts.port  # raises ValueError for a bad port
    except ValueError as problem:
        raise CorsConfigError(f"{ORIGINS_ENV_VAR}: not an origin: {text!r}") from problem
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.path not in ("",) or parts.query
            or parts.fragment or text != text.rstrip("/") or not text.isascii()):
        raise CorsConfigError(
            f"{ORIGINS_ENV_VAR}: {text!r} must be scheme://host[:port] with http or https "
            "and nothing after the host.")
    host = parts.hostname
    return f"{parts.scheme}://{host}" + (f":{port}" if port is not None else "")


def allowed_origins() -> list[str]:
    """The configured origins, normalised and without duplicates; [] when unset."""
    raw = os.environ.get(ORIGINS_ENV_VAR, "")
    found: list[str] = []
    for item in raw.split(","):
        if not item.strip():
            continue
        origin = _origin(item)
        if origin not in found:
            found.append(origin)
    return found


def add_cors(app: FastAPI) -> list[str]:
    """Add CORS handling when origins are configured. Returns the origins used."""
    origins = allowed_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=origins, allow_credentials=False,
            allow_methods=list(ALLOWED_METHODS), allow_headers=list(ALLOWED_HEADERS),
            max_age=MAX_AGE_SECONDS)
    return origins
