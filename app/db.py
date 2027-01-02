"""SQLite storage (standard library). Holds saved quotes, created payments and reconciliation runs.

Set CBIQ_DB_PATH to choose the file. The default is ``data/crossborder.db``.
"""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

ENV_VAR = "CBIQ_DB_PATH"
DEFAULT_PATH = Path(__file__).resolve().parents[1] / "data" / "crossborder.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    invoice_id TEXT NOT NULL,
    reference TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    beneficiary_account TEXT,
    body TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_payment_per_invoice
    ON payments (invoice_id) WHERE status NOT IN ('FAILED', 'RETURNED');
CREATE TABLE IF NOT EXISTS quotes (
    quote_id TEXT PRIMARY KEY,
    body TEXT NOT NULL,
    digest TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS quotes_are_immutable BEFORE UPDATE ON quotes
    BEGIN SELECT RAISE(ABORT, 'saved quotes cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS quotes_are_kept BEFORE DELETE ON quotes
    BEGIN SELECT RAISE(ABORT, 'saved quotes cannot be deleted'); END;
CREATE TABLE IF NOT EXISTS quote_uses (
    quote_id TEXT PRIMARY KEY REFERENCES quotes (quote_id),
    payment_id TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS reconciliation_runs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL UNIQUE,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS run_payments (
    seq INTEGER NOT NULL REFERENCES reconciliation_runs (seq),
    payment_id TEXT NOT NULL,
    PRIMARY KEY (payment_id, seq)
);
CREATE TABLE IF NOT EXISTS payment_evidence (
    seq INTEGER NOT NULL REFERENCES reconciliation_runs (seq),
    payment_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    by_reference INTEGER NOT NULL,
    identity TEXT,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS evidence_by_payment ON payment_evidence (payment_id, seq);
CREATE INDEX IF NOT EXISTS evidence_confirmed_debit ON payment_evidence (
    json_extract(identity, '$.date'), json_extract(identity, '$.amount'))
    WHERE kind = 'confirmed';
CREATE TABLE IF NOT EXISTS indexed_runs (seq INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS run_idempotency (
    idempotency_key TEXT PRIMARY KEY,
    request_fingerprint TEXT NOT NULL,
    run_id TEXT NOT NULL UNIQUE REFERENCES reconciliation_runs (run_id)
);
"""


@contextmanager
def connect(write: bool = False) -> Iterator[sqlite3.Connection]:
    """One connection and one transaction. ``write`` takes the write lock first."""
    path = Path(os.getenv(ENV_VAR) or DEFAULT_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    try:
        connection.executescript(_SCHEMA)
        connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield connection
        except BaseException:
            connection.execute("ROLLBACK")
            raise
        connection.execute("COMMIT")
    finally:
        connection.close()
