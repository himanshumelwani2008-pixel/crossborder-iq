"""Saved quotes, so that POST /payments records exactly what POST /quotes returned.

A saved quote holds the whole response: invoice ID, amount and currency, the
FX rates with their observation date, Backend A's pricing status, every
provider's ID, name and full cost breakdown, and when it was created and
expires. It is stored once and never changed: there is no update path, and
SQLite triggers refuse UPDATE and DELETE. ``quote_digest`` (SHA-256 of the
record) lets payment creation detect a record that changed anyway. It is an
integrity check, not a signature: someone able to write the database could
recompute it.

The validity window is a PROTOTYPE PLACEHOLDER (15 minutes unless
CBIQ_QUOTE_TTL_SECONDS says otherwise). It is not a business, Data-team or
regulatory rule, and a saved quote is not a guarantee that a payment will
cost this amount. All data is synthetic.
"""

import hashlib
import json
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app import db
from app.schemas.quotes import QuoteBody, QuoteResponse

TTL_ENV_VAR = "CBIQ_QUOTE_TTL_SECONDS"
#: Prototype placeholder, configurable; not a confirmed policy.
DEFAULT_TTL = timedelta(minutes=15)


class QuoteStoreConfigError(Exception):
    """CBIQ_QUOTE_TTL_SECONDS is set to something unusable."""


class QuoteRejected(Exception):
    """A saved quote cannot be used for this payment."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def now() -> datetime:
    """The clock, replaceable in tests."""
    return datetime.now(timezone.utc)


def ttl() -> timedelta:
    raw = os.getenv(TTL_ENV_VAR)
    if raw is None or raw == "":
        return DEFAULT_TTL
    if not raw.isdigit() or int(raw) <= 0:
        raise QuoteStoreConfigError(f"{TTL_ENV_VAR} must be a whole number of seconds above zero.")
    return timedelta(seconds=int(raw))


def digest(record: dict[str, Any]) -> str:
    """SHA-256 of the record as canonical JSON (sorted keys, no spaces)."""
    text = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def save(body: QuoteBody) -> QuoteResponse:
    """Store ``body`` unchanged with an ID and validity window; return it as saved."""
    created = now()
    record: dict[str, Any] = body.model_dump(mode="json")
    record |= {"quote_id": "QTE-" + uuid.uuid4().hex.upper(),
               "created_at": created.isoformat(),
               "expires_at": (created + ttl()).isoformat()}
    checksum = digest(record)
    with db.connect(write=True) as connection:
        connection.execute("INSERT INTO quotes (quote_id, body, digest) VALUES (?, ?, ?)",
                           (record["quote_id"], json.dumps(record), checksum))
    return QuoteResponse.model_validate({**record, "quote_digest": checksum})


def load(connection: sqlite3.Connection, quote_id: str) -> QuoteResponse:
    """The saved quote, after checking that the record is unchanged.

    Raises QuoteRejected: QUOTE_NOT_FOUND or QUOTE_INTEGRITY_FAILED.
    """
    row = connection.execute(
        "SELECT body, digest FROM quotes WHERE quote_id = ?", (quote_id,)).fetchone()
    if row is None:
        raise QuoteRejected(404, "QUOTE_NOT_FOUND", f"Quote {quote_id} does not exist")
    try:
        record = json.loads(row[0])
        unchanged = isinstance(record, dict) and digest(record) == row[1]
    except ValueError:
        unchanged = False
    if not unchanged or record.get("quote_id") != quote_id:
        raise QuoteRejected(409, "QUOTE_INTEGRITY_FAILED",
                            "The saved quote has changed since it was issued")
    return QuoteResponse.model_validate({**record, "quote_digest": row[1]})


def mark_used(connection: sqlite3.Connection, quote_id: str, payment_id: str) -> None:
    """One payment per quote. Raises QuoteRejected QUOTE_ALREADY_USED."""
    try:
        connection.execute("INSERT INTO quote_uses (quote_id, payment_id) VALUES (?, ?)",
                           (quote_id, payment_id))
    except sqlite3.IntegrityError:
        raise QuoteRejected(409, "QUOTE_ALREADY_USED",
                            "This quote has already been used for a payment") from None
