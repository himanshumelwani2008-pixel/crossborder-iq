"""Durable risk assessment history in SQLite (Backend B).

Same contract as ``InMemoryAssessmentRepository``:

* append-only: an assessment is written once and never changed or deleted;
* history is returned oldest first (the order assessments were saved);
* ``assessment_id`` is unique.

It survives restarts, and several worker processes can share one file (SQLite
locking; each write is one transaction). Only Backend B's own table is used;
the file is separate from Backend C's database unless configured otherwise.

Idempotency keys (``POST /risk/assessments`` with ``Idempotency-Key``) are kept
in a second table, written in the same transaction as the assessment they
name. No retention limit is applied: none has been decided, so nothing is
deleted.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from backend.risk_engine import RiskFactor
from backend.risk_history import AssessmentRecord, IdempotencyConflict
from backend.risk_models import Recommendation, RiskLevel, Severity

ENV_VAR = "CBIQ_RISK_DB_PATH"

#: A reservation older than this (the request died mid-assessment) may be taken over.
STALE_RESERVATION_SECONDS = 60.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS risk_assessments (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    assessment_id TEXT NOT NULL UNIQUE,
    payment_id TEXT NOT NULL,
    invoice_id TEXT NOT NULL,
    supplier_id TEXT NOT NULL,
    record TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS risk_assessments_payment ON risk_assessments (payment_id, seq);
CREATE INDEX IF NOT EXISTS risk_assessments_invoice ON risk_assessments (invoice_id, seq);
CREATE INDEX IF NOT EXISTS risk_assessments_supplier ON risk_assessments (supplier_id, seq);
CREATE TABLE IF NOT EXISTS risk_idempotency (
    idempotency_key TEXT PRIMARY KEY,
    request_fingerprint TEXT NOT NULL,
    assessment_id TEXT REFERENCES risk_assessments (assessment_id),
    reserved_at REAL NOT NULL
);
"""


def _dump(record: AssessmentRecord) -> str:
    data = asdict(record)
    data["assessed_at"] = record.assessed_at.isoformat()
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def _load(text: str) -> AssessmentRecord:
    data: dict[str, Any] = json.loads(text)
    data["assessed_at"] = datetime.fromisoformat(data["assessed_at"])
    data["risk_level"] = RiskLevel(data["risk_level"])
    data["recommendation"] = Recommendation(data["recommendation"])
    data["risk_factors"] = tuple(
        RiskFactor(**{**f, "severity": Severity(f["severity"]), "evidence": tuple(f["evidence"])})
        for f in data["risk_factors"])
    for name in ("checks_not_run", "data_quality_warnings", "insufficient_history"):
        data[name] = tuple(data[name])
    return AssessmentRecord(**data)


class SqliteAssessmentRepository:
    """Append-only assessment history in one SQLite file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if self.path.parent and not self.path.parent.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        with self._connect() as connection:
            connection.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        connection: Optional[sqlite3.Connection] = getattr(self._local, "connection", None)
        if connection is None:
            connection = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=30000")
            self._local.connection = connection
        return connection

    # --- AssessmentRepository ------------------------------------------------

    def add(self, record: AssessmentRecord, idempotency_key: Optional[str] = None) -> None:
        connection = self._connect()
        connection.execute("BEGIN IMMEDIATE")
        try:
            try:
                connection.execute(
                    "INSERT INTO risk_assessments (assessment_id, payment_id, invoice_id,"
                    " supplier_id, record) VALUES (?, ?, ?, ?, ?)",
                    (record.assessment_id, record.payment_id, record.invoice_id,
                     record.supplier_id, _dump(record)))
            except sqlite3.IntegrityError:
                raise ValueError(
                    "assessment_id already exists; history is never overwritten.") from None
            if idempotency_key is not None:
                claimed = connection.execute(
                    "UPDATE risk_idempotency SET assessment_id = ? WHERE idempotency_key = ?"
                    " AND assessment_id IS NULL", (record.assessment_id, idempotency_key))
                if claimed.rowcount != 1:
                    # Another request saved under this key first (after a takeover), or
                    # the key was released: never let one key name two assessments.
                    raise IdempotencyConflict(
                        "Idempotency-Key is no longer reserved for this request; nothing was saved.")
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise

    def get(self, assessment_id: str) -> Optional[AssessmentRecord]:
        row = self._connect().execute(
            "SELECT record FROM risk_assessments WHERE assessment_id = ?",
            (assessment_id,)).fetchone()
        return None if row is None else _load(row[0])

    def _where(self, column: str, value: str) -> tuple[AssessmentRecord, ...]:
        assert column in {"payment_id", "invoice_id", "supplier_id"}
        rows = self._connect().execute(
            f"SELECT record FROM risk_assessments WHERE {column} = ? ORDER BY seq",  # noqa: S608
            (value,)).fetchall()
        return tuple(_load(r[0]) for r in rows)

    def by_payment(self, payment_id: str) -> tuple[AssessmentRecord, ...]:
        return self._where("payment_id", payment_id)

    def by_invoice(self, invoice_id: str) -> tuple[AssessmentRecord, ...]:
        return self._where("invoice_id", invoice_id)

    def by_supplier(self, supplier_id: str) -> tuple[AssessmentRecord, ...]:
        return self._where("supplier_id", supplier_id)

    # --- Idempotency ---------------------------------------------------------

    def reserve(self, key: str, fingerprint: str) -> Optional[str]:
        """Claim ``key`` for a new assessment, or return the assessment it already names.

        Raises IdempotencyConflict if the key was used for a different request,
        or another request with it is still being assessed.
        """
        connection = self._connect()
        connection.execute("BEGIN IMMEDIATE")
        try:
            row = connection.execute(
                "SELECT request_fingerprint, assessment_id, reserved_at FROM risk_idempotency"
                " WHERE idempotency_key = ?", (key,)).fetchone()
            now = time.time()
            if row is None:
                connection.execute(
                    "INSERT INTO risk_idempotency (idempotency_key, request_fingerprint,"
                    " assessment_id, reserved_at) VALUES (?, ?, NULL, ?)", (key, fingerprint, now))
                result: Optional[str] = None
            elif row[0] != fingerprint:
                raise IdempotencyConflict("Idempotency-Key was already used for a different request.")
            elif row[1] is not None:
                result = str(row[1])
            elif now - float(row[2]) < STALE_RESERVATION_SECONDS:
                raise IdempotencyConflict(
                    "A request with this Idempotency-Key is still being assessed. Retry shortly.")
            else:  # the earlier attempt died before saving anything
                connection.execute("UPDATE risk_idempotency SET reserved_at = ? WHERE"
                                   " idempotency_key = ?", (now, key))
                result = None
            connection.execute("COMMIT")
            return result
        except BaseException:
            connection.execute("ROLLBACK")
            raise

    def release(self, key: str) -> None:
        """Forget an unfinished reservation (the assessment failed; nothing was saved)."""
        self._connect().execute(
            "DELETE FROM risk_idempotency WHERE idempotency_key = ? AND assessment_id IS NULL",
            (key,))
