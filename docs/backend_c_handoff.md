# Handoff to the Backend C owner

1 January 2027. Checked against `integration/complete-backend` (ea5824f). All data is synthetic.
**Backend B has not changed any Backend C file.** A tested patch is at the end.

`P3PAY000772` was also checked: it is rightly left as `needs_review` (two payments fit the line). No change.

## Message

> Hi, Backend B testing found three things in Backend C. (1) A later bank statement for another
> period hides an earlier confirmed match. (2) An invoice already paid in the Priority 3 data can
> be recorded again. (3) A second bank debit for the same payment, in a later statement, still
> shows as confirmed. There is a tested patch for all three in `docs/backend_c_handoff.md`.
> Number 3 includes a design choice for you to confirm. Could you review these?

## 1. A later statement hides an earlier match

- File: `app/services/reconciliation_runs.py`, `latest_for`.
- Cause: it takes the newest run that *looked at* the payment. Every payment in the source is
  listed for every run, so an unrelated month's statement returns `unmatched_payment`.
- Runs are not lost: each is stored and readable by `run_id`. There is no per-payment history
  or period filter.
- Reproduce: reconcile a statement holding the payment's debit, then one for another month, then
  `GET /payments/{id}/reconciliation`. `confirmed` is now empty.
- Proposed: use the newest run with a `matched` or `needs_review` entry for the payment, unless
  a newer run's period contains that run's period.
- Limit: run periods are only the first and last line dates, so a newer statement that merely
  contains the older period replaces it even if it is for another account.

## 2. A paid Priority 3 invoice can be recorded again

- File: `app/services/payment_repository.py`, `create`.
- Cause: the unique index `one_active_payment_per_invoice` covers only payments created through
  the API. Priority 3 payments are not in that table.
- Reproduce: `POST /quotes` then `POST /payments` for `P3INV000001` (paid by `P3PAY000001`): 201.
- Proposed: inside the same write transaction, refuse if the Priority 3 data has a payment for
  the invoice that is not FAILED or RETURNED. If that data is not loaded, refuse `P3INV` IDs (503).
- Business rule assumed: one live payment per invoice, as your index already enforces. The
  Priority 3 data has no invoice with two payments. Split payments are not supported today.
- Works already: retry after FAILED is allowed; 8 concurrent requests created 1 payment.
- Not covered by the patch: `inv-t1` and `INV-T1 ` (trailing space) count as different
  invoices from `INV-T1`. Decide how invoice IDs are normalised.

## 3. A second debit across statements is not detected

Reconcile a statement with the payment's debit, then another with a different debit for the same
reference. The result is `matched` again, because each run sees only its own lines.

Proposed: save each matched line's date, amount, reference and description with the run. If a
payment has matched two different sets, return them as `needs_review` with `REFERENCE_DUPLICATE`
(Backend B already scores that code). The same rows uploaded again stay confirmed.

Limits: two real debits identical in all four fields look like a re-upload. Runs saved before
the patch carry no identity and are not compared. Please confirm or change this design.

## Tests

`tests/test_risk_c_dependencies.py` has one test for each of 1, 2 and 3, and a test that the
same debit uploaded twice stays confirmed. Backend C fixed 1, 2 and 3 in `b9eae08`, and the three
strict `xfail` markers were removed with Backend B's approval on 2027-01-02. The tests stay as
regression checks.

## Patch for 1, 2 and 3

```diff
--- a/app/services/reconciliation_runs.py
+++ b/app/services/reconciliation_runs.py
@@ -5,6 +5,7 @@
 import uuid
 from collections import Counter
 from datetime import datetime, timezone
+from decimal import Decimal
 from typing import Any

 from app import db
@@ -13,7 +14,7 @@
 from app.services import payment_repository
 from app.services.payment_records import current_records
 from app.services.reconciliation import (
-    RULES_VERSION, PaymentRecord, parse_date, reconcile)
+    RULES_VERSION, PaymentRecord, normalise_reference, parse_amount, parse_date, reconcile)

 logger = logging.getLogger(__name__)

@@ -45,6 +46,15 @@
     return [_record(dataset.payments[key]) for key in sorted(dataset.payments)]


+def _identity(line: dict[str, Any]) -> list[str]:
+    """What makes two statement rows the same debit. Line IDs may be renumbered."""
+    amount, _ = parse_amount(line.get("debit_inr"))
+    day, _ = parse_date(line.get("value_date"))
+    words = " ".join(str(line.get("description") or "").upper().split())
+    return [str(day), str(amount.quantize(Decimal("0.01")) if amount else None),
+            normalise_reference(line.get("reference")), words]
+
+
 def create(source: str, transactions: list[dict[str, Any]]) -> dict[str, Any]:
     payments = records(source)
     results = reconcile(payments, transactions)
@@ -62,6 +72,10 @@
         "summary": {name: counts[name] for name in RESULT_TYPES},
         "results": results,
     }
+    by_id = {t["bank_line_id"]: t for t in transactions}
+    for item in results:
+        if item["result"] == "matched":
+            item["line_identity"] = _identity(by_id[item["bank_line_id"]])
     body = json.dumps(run, default=str)  # Decimal amounts are kept as text
     with db.connect(write=True) as connection:
         seq = connection.execute(
@@ -83,23 +97,65 @@
     return found


+def _contains(outer: dict[str, Any], inner: dict[str, Any]) -> bool:
+    ends = [outer["statement_from"], inner["statement_from"],
+            inner["statement_to"], outer["statement_to"]]
+    return all(ends) and ends == sorted(ends)
+
+
+def _distinct_debits(rows: list[Any], payment_id: str) -> list[dict[str, Any]]:
+    found: dict[tuple[str, ...], dict[str, Any]] = {}
+    for row in reversed(rows):
+        for r in json.loads(row[0])["results"]:
+            if (r["result"] == "matched" and r["payment_id"] == payment_id
+                    and "line_identity" in r):  # runs saved earlier carry none
+                found.setdefault(tuple(r["line_identity"]), r)
+    return list(found.values())
+
+
 def latest_for(payment_id: str) -> dict[str, Any] | None:
-    """The newest run that looked at this payment, cut down to that payment."""
+    """The newest run with evidence about this payment, cut down to that payment.
+
+    A later statement for another period says nothing about an earlier debit.
+    A newer run replaces the evidence only if its period contains that run's.
+    """
     with db.connect() as connection:
-        row = connection.execute(
+        rows = connection.execute(
             "SELECT r.body FROM run_payments p JOIN reconciliation_runs r ON r.seq = p.seq "
-            "WHERE p.payment_id = ? ORDER BY p.seq DESC LIMIT 1", (payment_id,)).fetchone()
-    if row is None:
+            "WHERE p.payment_id = ? ORDER BY p.seq DESC", (payment_id,)).fetchall()
+    if not rows:
         return None
-    run = json.loads(row[0])
+    newer: list[dict[str, Any]] = []
+    for row in rows:
+        run = json.loads(row[0])
+        if any((r["result"] == "matched" and r["payment_id"] == payment_id)
+               or (r["result"] == "needs_review" and payment_id in r["candidate_payment_ids"])
+               for r in run["results"]):
+            run = next((n for n in reversed(newer) if _contains(n, run)), run)
+            break
+        newer.append(run)
+    else:
+        run = newer[0]
     view = {k: run[k] for k in (
         "run_id", "created_at", "rules_version", "statement_from", "statement_to")}
     results = run["results"]
     view["confirmed"] = [r for r in results
                          if r["result"] == "matched" and r["payment_id"] == payment_id]
+    debits = _distinct_debits(rows, payment_id)
+    if len(debits) > 1:  # matched once in each of two statements: a person must look
+        view["confirmed"] = []
     view["unmatched"] = [r for r in results
                          if r["result"] == "unmatched_payment" and r["payment_id"] == payment_id]
     view["candidates"] = [r for r in results
                           if r["result"] == "needs_review"
                           and payment_id in r["candidate_payment_ids"]]
+    if len(debits) > 1:
+        view["unmatched"] = []
+        view["candidates"] = [
+            {**r, "result": "needs_review", "payment_id": None,
+             "candidate_payment_ids": [payment_id],
+             "explanation": "Different bank debits were matched to this payment in separate runs",
+             "problems": [{"code": "REFERENCE_DUPLICATE", "field": "reference",
+                           "message": "more than one distinct debit for this payment"}]}
+            for r in debits]
     return view
--- a/app/services/payment_repository.py
+++ b/app/services/payment_repository.py
@@ -10,6 +10,7 @@
 from typing import Any

 from app import db
+from app.loaders import priority3
 from app.loaders.priority3 import IST
 from app.schemas.canonical import HistoryEntry, Payment
 from app.schemas.payment import PaymentCreate
@@ -67,6 +68,21 @@
                                 f"{saved.currency} pricing is not available any more")


+def _priority3_conflict(invoice_id: str) -> None:
+    """Refuse an invoice that already has a live Priority 3 payment. Read-only."""
+    dataset = priority3.current_dataset()
+    if dataset is None:
+        if invoice_id.startswith("P3INV"):
+            raise quotes.QuoteError(503, "DATA_UNAVAILABLE",
+                                    "Priority 3 data is not loaded, so this invoice cannot be checked")
+        return
+    for payment in dataset.payments.values():
+        if (payment.invoice_id == invoice_id
+                and payment.status not in {PaymentStatus.FAILED, PaymentStatus.RETURNED}):
+            raise Conflict("DUPLICATE_PAYMENT",
+                           f"This invoice already has payment {payment.payment_id}")
+
+
 def create(request: PaymentCreate) -> Payment:
     """Record a payment from the saved quote the caller names. Nothing is priced again.

@@ -79,6 +95,7 @@
         with db.connect(write=True) as connection:
             saved = quote_store.load(connection, request.quote_id)
             _check_quote(saved, request)
+            _priority3_conflict(saved.invoice_id)
             route = next((r for r in saved.quotes if r.provider_id == request.provider_id), None)
             if route is None:
                 raise quotes.QuoteError(422, "UNKNOWN_PROVIDER", "provider_id is not in the quote")
```
