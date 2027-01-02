"""Evidence kept across reconciliation runs (design: docs/backend_c_handoff.md).

Saved runs are never changed or deleted. These rules sit on top of them:

* Two statement rows are the SAME debit when date, amount, reference and
  description agree. Line IDs may be renumbered between uploads.
* A payment that has a confirmed debit and then shows another readable debit
  with its reference (different date, amount, reference or text), or its
  reference on two lines of one statement, is no longer presented as
  confirmed. Both are shown for review with REFERENCE_DUPLICATE. The first
  confirmation stays in its saved run.
* After a confirmation, a later row that only raises doubt keeps the
  confirmation (Option A, 2027-01-02 brief, for Backend C owner review). The
  row is listed beside it under ``candidates`` with its own codes. Rows that
  raise doubt: one that carries the payment's reference but cannot be read
  (non-INR, unreadable amount or date); one with a blank or unknown reference
  that fits only this payment; and one that cannot be compared with a
  confirmation saved without line contents (POSSIBLE_REPEAT_UPLOAD).
* A debit that already confirmed one payment cannot confirm another.
* A rejected upload that named a payment stays visible for that payment.

Runs saved before this module kept no line contents. Nothing read from them can
prove that a later row is the same debit, so it goes to review.
"""

import json
import re
import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.services import payment_repository
from app.services.reconciliation import normalise_reference, parse_amount, parse_date, problem

# A usable row with one of these methods names the payment by its reference.
_BY_REFERENCE = {"exact_reference", "reference_conflict", "duplicate_reference", "invalid_data"}
_KINDS = {"matched": "confirmed", "needs_review": "candidate", "unmatched_payment": "unmatched"}

_MESSAGES = {
    "REFERENCE_DUPLICATE": "Different bank debits carry this payment's reference",
    "POSSIBLE_REPEAT_UPLOAD": "Cannot tell whether this is the earlier debit sent again",
    "LINE_ALREADY_USED": "This debit may already have confirmed another payment",
}

Identity = dict[str, Any]


def identity(line: dict[str, Any]) -> Identity | None:
    """None when the row is not a readable INR debit."""
    amount, _ = parse_amount(line.get("debit_inr"))
    day, _ = parse_date(line.get("value_date"))
    if amount is None or day is None or str(line.get("currency", "INR") or "").strip().upper() != "INR":
        return None
    reference = str(line.get("reference") or "").strip()
    text = " ".join(str(line.get("description") or "").upper().split())
    bare = re.sub(re.escape(reference.upper()), " ", text) if reference else text
    return {"date": day.isoformat(), "amount": str(amount.normalize()),
            "reference": normalise_reference(reference), "text": text,
            "bare_text": " ".join(bare.split())}


def identities(transactions: list[dict[str, Any]]) -> list[Identity | None]:
    """In statement order, which is also the order of the line results."""
    return [identity(t) for t in transactions]


def relation(new: Identity, old: Identity) -> str:
    """``same``, ``different`` or ``unsure`` (an old run without line contents)."""
    if old.get("legacy") and new.get("legacy"):
        if (new["days"], new["difference"]) != (old["days"], old["difference"]):
            return "different"
        return "same" if new["line"] == old["line"] else "unsure"
    if new.get("legacy"):
        new, old = old, new
    if old.get("legacy"):
        if old["date"] is not None and (new["date"], new["amount"]) != (old["date"], old["amount"]):
            return "different"
        return "unsure"
    keys = ("date", "amount", "reference", "text")
    return "same" if all(new[k] == old[k] for k in keys) else "different"


def _could_reuse(new: Identity, used: Identity) -> bool:
    """Could ``new`` be the debit that confirmed some other payment?"""
    if not used.get("legacy"):  # the reference may have been edited, so ignore it
        return all(new[k] == used[k] for k in ("date", "amount", "bare_text"))
    if used["date"] is not None:
        return (new["date"], new["amount"]) == (used["date"], used["amount"])
    first, last = used["from"], used["to"]
    return first is None or last is None or first <= new["date"] <= last


def _code(relations: set[str]) -> str:
    return "REFERENCE_DUPLICATE" if "different" in relations else "POSSIBLE_REPEAT_UPLOAD"


def _for_review(result: dict[str, Any], payment_id: str, code: str) -> dict[str, Any]:
    """A copy of ``result`` as a review candidate for one payment."""
    item = dict(result)
    ids = item["candidate_payment_ids"] if item["result"] == "needs_review" else [payment_id]
    item.update(result="needs_review", payment_id=None, candidate_payment_ids=ids,
                method="duplicate_reference", explanation=_MESSAGES[code])
    if code not in {p["code"] for p in item["problems"]}:
        item["problems"] = item["problems"] + [problem(code, _MESSAGES[code], "reference")]
    return item


def _codes(result: dict[str, Any]) -> set[str]:
    return {p["code"] for p in result["problems"]}


def _fits_only(connection: sqlite3.Connection, row: dict[str, Any]) -> bool:
    """Is a blank or unknown reference row a plausible second debit of this payment?"""
    payment_id, line = row["payment_id"], row["identity"]
    # A row that may belong to a payment still awaiting its debit is left to that one.
    for other in row["result"]["candidate_payment_ids"]:
        if connection.execute(
                "SELECT 1 FROM payment_evidence WHERE payment_id = ? AND kind = 'confirmed'",
                (str(other),)).fetchone() is None:
            return False
    if line is None:
        return True
    # Another payment's own debit sent again without its reference is not ours.
    owners = {r["payment_id"] for r in _rows(
        connection, "kind = 'confirmed' AND json_extract(identity, '$.date') = ? "
        "AND json_extract(identity, '$.amount') = ?", line["date"], line["amount"])
        if not r["identity"].get("legacy") and _could_reuse(line, r["identity"])}
    return not owners or payment_id in owners


def _conflicts(connection: sqlite3.Connection, rows: list[dict[str, Any]]
               ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], str]:
    """What contradicts the first confirmation in ``rows`` (one payment's evidence).

    Returns (other readable debits that prove a second debit, later rows that
    prove one without being comparable, rows that only raise doubt, the code
    to put on the debits). Only the first two withdraw the confirmation.
    """
    first = next(r for r in rows if r["kind"] == "confirmed")
    debits = [r for r in rows if r["by_reference"] and r["kind"] != "unmatched"]
    # A confirmation without any identity cannot be compared with anything later.
    others = ([r for r in debits
               if r["identity"] and relation(r["identity"], first["identity"]) != "same"]
              if first["identity"] else [r for r in debits if r["identity"] and r is not first])
    later = [r for r in rows if r["seq"] > first["seq"] and r["kind"] == "candidate"
             and r not in others]
    unverified = [r for r in later if (
        # unusable: non-INR, unreadable amount or date
        (r["by_reference"] and r["identity"] is None)
        # the reference is on two lines of one statement, even if they look alike
        or "REFERENCE_DUPLICATE" in _codes(r["result"])
        # blank or unknown reference, fitting this payment
        or (not r["by_reference"] and _fits_only(connection, r)))]
    # Proof of a second debit: a readable debit that differs from the confirmed
    # one, or the reference on two lines of one statement.
    proved = ([r for r in others if relation(r["identity"], first["identity"]) == "different"]
              if first["identity"] else [])
    repeated = [r for r in unverified if "REFERENCE_DUPLICATE" in _codes(r["result"])]
    # A debit that cannot be compared with the confirmation is shown for review as a
    # possible repeat upload; unusable rows are already for review and keep their codes.
    doubt = [dict(r, result=_for_review(r["result"], r["payment_id"], "POSSIBLE_REPEAT_UPLOAD"))
             for r in others if r not in proved]
    doubt += [r for r in unverified if r not in repeated]
    relations = {"different"} if proved or repeated else set()
    return proved, repeated, doubt, _code(relations)


def _rows(connection: sqlite3.Connection, where: str, *values: Any) -> list[dict[str, Any]]:
    found = connection.execute(
        "SELECT seq, payment_id, kind, by_reference, identity, result FROM payment_evidence "
        f"WHERE {where} ORDER BY seq, rowid", values).fetchall()
    return [{"seq": s, "payment_id": p, "kind": k, "by_reference": bool(b),
             "identity": json.loads(i) if i else None, "result": json.loads(r)}
            for s, p, k, b, i, r in found]


def record(connection: sqlite3.Connection, seq: int, results: list[dict[str, Any]],
           found: list[Identity | None]) -> None:
    """Index one saved run. ``found`` lines up with the first ``len(found)`` results."""
    rows = []
    for index, result in enumerate(results):
        kind = _KINDS.get(result["result"])
        if kind is None:
            continue
        ids = (result["candidate_payment_ids"] if kind == "candidate"
               else [result["payment_id"]])
        line = found[index] if index < len(found) else None
        rows += [(seq, str(payment_id), kind, int(result["method"] in _BY_REFERENCE),
                  json.dumps(line) if line else None, json.dumps(result, default=str))
                 for payment_id in ids]
    connection.executemany("INSERT INTO payment_evidence VALUES (?, ?, ?, ?, ?, ?)", rows)
    connection.execute("INSERT INTO indexed_runs VALUES (?)", (seq,))


def _legacy_identity(connection: sqlite3.Connection, run: dict[str, Any],
                     result: dict[str, Any]) -> Identity | None:
    """What can still be known about a debit from a run without line contents."""
    difference, days = result.get("amount_difference_inr"), result.get("days_after_initiation")
    if result.get("bank_line_id") is None or difference is None or days is None:
        return None
    known: Identity = {"legacy": True, "line": result["bank_line_id"], "days": days,
                       "difference": str(Decimal(str(difference)).normalize()),
                       "date": None, "amount": None,
                       "from": run.get("statement_from"), "to": run.get("statement_to")}
    # Only payments stored here cannot have changed since the run.
    if run.get("payment_source") != "api" or result["result"] != "matched":
        return known
    row = connection.execute("SELECT body FROM payments WHERE payment_id = ?",
                             (str(result["payment_id"]),)).fetchone()
    if row is None:
        return known
    payment = payment_repository._load(row[0])
    sent = next((e.changed_on for e in payment.history if e.status.value == "INITIATED"), None)
    if sent is not None and payment.total_debit_inr is not None:
        known["date"] = (date.fromisoformat(str(sent)) + timedelta(days=int(days))).isoformat()
        known["amount"] = str((payment.total_debit_inr + Decimal(str(difference))).normalize())
    return known


def needs_indexing(connection: sqlite3.Connection) -> bool:
    return connection.execute(
        "SELECT 1 FROM reconciliation_runs WHERE seq NOT IN (SELECT seq FROM indexed_runs)"
    ).fetchone() is not None


def index_old_runs(connection: sqlite3.Connection) -> None:
    """Index runs saved without evidence. Call while holding the write lock."""
    old = connection.execute(
        "SELECT seq, body FROM reconciliation_runs "
        "WHERE seq NOT IN (SELECT seq FROM indexed_runs) ORDER BY seq").fetchall()
    for seq, body in old:
        run = json.loads(body)
        results = run["results"]
        record(connection, seq, results,
               [_legacy_identity(connection, run, r) for r in results])


def apply_earlier_runs(connection: sqlite3.Connection, results: list[dict[str, Any]],
                       found: list[Identity | None]) -> None:
    """Send to review any line that earlier runs contradict. Edits ``results``."""
    used = [(r["payment_id"], r["identity"])
            for r in _rows(connection, "kind = 'confirmed'") if r["identity"]]
    for index, line in enumerate(found):
        result = results[index]
        if line is None or result["result"] != "matched":
            continue  # other results are already for review
        payment_id = str(result["payment_id"])
        rows = _rows(connection, "payment_id = ?", payment_id)
        earlier = [r for r in rows if r["by_reference"] and r["identity"]]
        seen = {relation(line, r["identity"]) for r in earlier}
        was_confirmed = any(r["kind"] == "confirmed" for r in rows)
        if seen - {"same"}:
            results[index] = _for_review(result, payment_id, _code(seen))
        elif was_confirmed:
            others, unverified, _, code = _conflicts(connection, rows)
            if others or unverified:  # a standing conflict is not cleared by re-sending
                results[index] = _for_review(result, payment_id, code)
        elif any(other != payment_id and _could_reuse(line, debit) for other, debit in used):
            results[index] = _for_review(result, payment_id, "LINE_ALREADY_USED")


def view_of(connection: sqlite3.Connection, payment_id: str,
            sent_on: str | None) -> tuple[int, dict[str, list]] | None:
    """(run to quote for metadata, confirmed/unmatched/candidates), or None."""
    seen_by = [row[0] for row in connection.execute(
        "SELECT seq FROM run_payments WHERE payment_id = ? ORDER BY seq", (payment_id,))]
    if not seen_by:
        return None
    rows = _rows(connection, "payment_id = ?", payment_id)

    def distinct(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return list({json.dumps([r["identity"], r["result"]["bank_line_id"],
                                 r["result"]["method"], sorted(_codes(r["result"]))]):
                     r["result"] for r in items}.values())

    confirmed = [r for r in rows if r["kind"] == "confirmed"]
    candidates = [r for r in rows if r["kind"] == "candidate"]
    rejected = [r for r in candidates if r["result"]["method"] == "invalid_data"]
    if confirmed:
        first = confirmed[0]
        others, unverified, doubt, code = _conflicts(connection, rows)
        if not others and not unverified:
            # Doubtful rows keep their own codes beside the confirmation they do not disprove.
            beside = doubt + [r for r in rejected if r not in doubt]
            latest = max([first, *doubt], key=lambda r: r["seq"])
            return latest["seq"], {"confirmed": [first["result"]], "unmatched": [],
                                   "candidates": distinct(beside)}
        conflict = [dict(r, result=_for_review(r["result"], payment_id, code))
                    for r in [first, *others]]
        # Unverifiable rows keep their own codes, so a reader sees what is wrong with them.
        conflict += unverified + doubt
        conflict += [r for r in rejected if r not in others and r not in unverified
                     and r not in doubt]
        latest = max(others + unverified, key=lambda r: r["seq"])
        return latest["seq"], {"confirmed": [], "unmatched": [],
                               "candidates": distinct(conflict)}
    if candidates:
        # Suggestions carry no reference, so only the newest run's are current.
        newest = max((r["seq"] for r in candidates if not r["by_reference"]), default=None)
        current = [r for r in candidates if r["by_reference"] or r["seq"] == newest]
        return candidates[-1]["seq"], {"confirmed": [], "unmatched": [],
                                       "candidates": distinct(current)}
    # Nothing found anywhere: quote the newest statement covering the send date.
    chosen = seen_by[-1]
    if sent_on:
        marks = ",".join("?" * len(seen_by))
        covering = connection.execute(
            f"SELECT seq FROM reconciliation_runs WHERE seq IN ({marks}) "
            "AND json_extract(body, '$.statement_from') <= ? "
            "AND json_extract(body, '$.statement_to') >= ? ORDER BY seq DESC LIMIT 1",
            (*seen_by, sent_on, sent_on)).fetchone()
        chosen = covering[0] if covering else chosen
    missing = [r["result"] for r in rows if r["kind"] == "unmatched" and r["seq"] == chosen]
    return chosen, {"confirmed": [], "unmatched": missing, "candidates": []}
