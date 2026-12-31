# Integration review: `integration/complete-backend` (1 January 2027)

Reviewer: Backend A owner. Base reviewed: `b914e15` (the reported HEAD). The completion
report was checked against the code, not assumed. All data is synthetic. Corrections below
are on this branch only; **nothing was pushed or merged** pending review.

## Critical findings

1. **AED, AUD and CAD were enabled as "Data-approved" (commit `bbe9c7e`).** No explicit
   written Data-team approval exists for any currency. `bbe9c7e` added
   `DATA_APPROVED_CURRENCIES = ("AED", "AUD", "CAD")`, priced them, returned
   `confirmed: true`, and edited Backend A's tests to expect it. **Corrected.**
2. **USD and JPY were blocked by default** behind Backend C's own `CBIQ_DEMO_MODE` /
   `CONFIRMATION_PENDING` gate, which is a second, conflicting pricing policy outside
   Backend A. **Corrected:** the API defers to Backend A; the switch is removed.
3. **A 72-hour FX age rule was presented as a Data rule.** No Data or project decision
   sets a maximum FX age or update frequency. **Corrected:** no age limit by default;
   configurable only.
4. **`POST /payments` priced the invoice again** instead of using the quote returned by
   `POST /quotes`. **Corrected:** quotes are saved immutably and payments are built from
   them.
5. **Risk regression (demo precision 0.933 to 0.304).** Caused by integration commit
   `840539e`, which also edited a Backend B test. **Not changed:** fix proposed for
   Backend B's review.
6. **An invoice already paid in Priority 3 can be recorded again.** Reproduced.
   **Not changed:** fix proposed for Backend C's review.

## Currency policy after correction (Backend A, `backend/provider_configs.py`)

| Currency | Pricing | `pricing_approval` | Explicit Data approval |
|---|---|---|---|
| USD, JPY | enabled: existing project-supported behaviour | `project_supported_unconfirmed` | none |
| EUR | enabled; quotes need an approved EUR rate with the snapshot's date | `project_supported_unconfirmed` | none |
| GBP, SGD | disabled until explicit Data confirmation | `pending_data_confirmation` | none |
| AED, AUD, CAD | disabled until explicit written Data approval | `pending_written_approval` | none |

There is no "approved" status. `RouteQuotes.pricing_approval` is set on every result, so
direct library callers cannot mistake a quote for an approved one. Historical synthetic
payments that match the calculation are consistency evidence, not approval.

## FX policy status (`backend/fx_snapshot.py`)

Kept: INR per one unit, live status only, ECB source, one observation date for every rate,
no cached or fallback substitution, no AED rate, `Decimal` parsing. Removed: the hard-coded
72-hour `MAX_AGE`. Now `load_fx_snapshot(..., max_age=None)` applies no age limit and
reports `freshness_policy: "not_established"`; the API enforces a limit only if
`CBIQ_FX_MAX_AGE_HOURS` is set. There is no default threshold. The 2026-12-28 snapshot is
therefore no longer refused for its age; quotes show its `as_of` date.

## Pricing gate (Task 3)

Every payment-creating or payment-changing route was inspected: `POST /quotes`,
`POST /payments`, `POST /payments/{id}/status`, `POST /reconcile`,
`POST /reconciliation-runs`. Only the first two involve pricing.

* `POST /quotes`: Backend A's `PRICING_ENABLED_CURRENCIES` is checked before any rate is
  read; then `quote_invoice_routes` applies the same policy again. Disabled currencies get
  `PRICING_NOT_APPROVED` with or without rates, and with the old demo switch set.
* `POST /payments`: needs a saved quote, which only exists for priced currencies; Backend
  A's policy is checked again at payment time (`QUOTE_UNAVAILABLE` if it changed).
* Status and reconciliation routes do not price and cannot create a payment.
* Backend C's quote code contains no currency list (tested).

## Quote locking (Task 4)

`app/services/quote_store.py` saves each `POST /quotes` response unchanged: quote ID,
invoice ID, amount, currency, every provider's ID, name and full breakdown, FX rates and
observation date, pricing status, `created_at`, `expires_at`, and `quote_digest`
(SHA-256 of the record). SQLite triggers refuse UPDATE and DELETE. `POST /payments` takes
`quote_id` and `quote_digest`, copies the saved amounts and never prices again. Refusals:
`QUOTE_NOT_FOUND`, `QUOTE_INTEGRITY_FAILED`, `QUOTE_MISMATCH`, `QUOTE_EXPIRED`,
`QUOTE_UNAVAILABLE`, `UNKNOWN_PROVIDER`, `QUOTE_ALREADY_USED`. Tested in
`tests/test_quote_locking.py` (21 tests), including a rate change between quote and
payment, and pricing code that raises if called during payment creation.

Not claimed: the 15-minute validity (`CBIQ_QUOTE_TTL_SECONDS`) is a prototype placeholder
needing a project decision; the digest is an integrity check, not a signature; no payment
guarantee is offered.

## Arrival estimator endpoint (Task 5): not implemented

No endpoint exists, and no requirement for one was found in this repository, the Data
team's `HACKATHON_BRIEF.md`, `APP_GUIDE.md` or `README.md` (which lists `05_calendars` only
as "public holidays for arrival estimates"). The absence looks intentional
(`backend_a_integration.md` said "library only"). Minimum contract if the team wants it:

```http
POST /arrival-estimates
{"provider_id": "PROV_B", "initiated_at": "2027-01-04T10:30:00+05:30", "corridor": "IN-US"}
```

Response: `status` (`estimated`, `insufficient_data`, `error`), `earliest_arrival`,
`expected_arrival`, `latest_arrival`, `sample_count`, `data_quality`
(`high`/`medium`/`low`/`none`), `warnings`, `explanation`. Open inputs before it can be
built: an agreed settlement-history source (`SettlementObservation` records), per-provider
cut-off time, time zone, business days and holidays (`ProviderArrivalConfig`), and whether
the frontend needs it at all.

## Risk regression (Task 6): proposal for Backend B

Reproduce: `python -m backend.risk_evaluate <crossborder-iq-data>` (reference archive).

| Code | Demo monitoring TP / FP | Precision | Priority 3 monitoring TP / FP |
|---|---|---|---|
| Backend B as imported (`c482452`) | 14 / 1 | 0.933 | 300 / 52 |
| Integrated (`b914e15`) | 14 / 32 | 0.304 | 299 / 52 |
| Integrated + proposed fix | 14 / 1 | 0.933 | 299 / 52 |

Pre-payment results are identical in all three, so the regression is entirely in bank
signals. Of the 32 demo false alarms, 31 are `BANK_AMOUNT_MISMATCH` on lines the Data
team's answer key marks "matched, reference present", with gaps from 0.100% to 0.198%.

Cause: before integration, Backend B judged bank amounts with its own
`bank_amount_tolerance = 0.25%`. Commit `840539e` replaced B's matcher with Backend C's
reconciliation, which flags any gap above max(INR 1, 0.1%), and turned every such
`AMOUNT_MISMATCH` into a risk factor. B's setting is still defined and validated but no
longer read. The same commit changed B's own test so that an 83,200 vs 83,000 debit
(0.24%) is a mismatch, where B's suite had it as no signal.

Proposed fix, **for Backend B's owner to accept or reject**: keep consuming Backend C's
reconciliation, but raise `BANK_AMOUNT_MISMATCH` only when the gap also exceeds B's own
`bank_amount_tolerance`; otherwise record a data-quality warning. Backend C's
reconciliation result (needs review at 0.1%) is unchanged. With it, the one B test edited
by `840539e` fails, which is the expected sign that B's original behaviour returns; that
test would revert to B's original expectation. Which tolerance is right is a Data / Backend
C / Backend B decision; nothing here decides it.

```diff
diff --git a/backend/risk_engine.py b/backend/risk_engine.py
index b603669..737f3af 100644
--- a/backend/risk_engine.py
+++ b/backend/risk_engine.py
@@ -399,6 +399,12 @@ def _check_bank(data: AssessmentInput, c: _Collector) -> None:
             c.add("BANK_CURRENCY_MISMATCH", "A bank line with this reference is not in INR.",
                   "Check the statement line.", *refs(item))
         elif item["method"] == "reference_conflict" and "AMOUNT_MISMATCH" in codes:
+            gap = item.get("amount_difference_inr")
+            expected = payment.total_debit_inr
+            if (gap is not None and expected is not None and abs(Decimal(str(gap)))
+                    <= max(Decimal("1"), expected * c.settings.bank_amount_tolerance)):
+                c.warnings.append("Reconciliation amount gap is within the risk tolerance.")
+                continue
             c.add("BANK_AMOUNT_MISMATCH",
                   f"Bank debit differs from the estimated outlay by INR "
                   f"{item.get('amount_difference_inr')}.", "Reconcile the difference.", *refs(item))
```

The remaining Priority 3 difference (300 vs 299 true positives) is separate and small; not
investigated further.

## Duplicate payment protection (Task 7): proposal for Backend C

Reproduced on the reference data: `P3INV000001` (Priority 3 payment `P3PAY000001`,
COMPLETED) was accepted again by `POST /payments` with 201. The SQLite unique index only
covers API-created payments.

Proposed fix, **for Backend C's owner**: inside the payment's write transaction, look up the
invoice in the loaded Priority 3 dataset (read-only) and refuse with `DUPLICATE_PAYMENT` if
it has a payment that is not FAILED or RETURNED; if Priority 3 data is not loaded, refuse a
`P3INV…` invoice with 503 rather than allow it unchecked. Tested in a scratch copy: the
P3INV000001 case returns 409, all 1155 tests still pass, and the Priority 3 CSV checksums
are unchanged.

```diff
--- a/b/app/services/payment_repository.py	2026-12-31 21:50:53.097923515 +0000
+++ b/app/services/payment_repository.py	2026-12-31 21:50:53.109537623 +0000
@@ -9,6 +9,7 @@
 from typing import Any

 from app import db
+from app.loaders import priority3
 from app.loaders.priority3 import IST
 from app.schemas.canonical import HistoryEntry, Payment
 from app.schemas.payment import PaymentCreate
@@ -65,6 +66,27 @@
                                 f"{saved.currency} pricing is not available any more")


+_SETTLED_OR_ACTIVE_EXCLUDED = {PaymentStatus.FAILED, PaymentStatus.RETURNED}
+
+
+def _priority3_conflict(invoice_id: str) -> None:
+    """Refuse an invoice that already has a live Priority 3 payment. Read-only.
+
+    If the Priority 3 data is not loaded, a P3 invoice ID cannot be checked,
+    so it is refused rather than allowed.
+    """
+    dataset = priority3.current_dataset()
+    if dataset is None:
+        if invoice_id.startswith("P3INV"):
+            raise quotes.QuoteError(503, "DATA_UNAVAILABLE",
+                                    "Priority 3 data is not loaded, so this invoice cannot be checked")
+        return
+    for payment in dataset.payments.values():
+        if payment.invoice_id == invoice_id and payment.status not in _SETTLED_OR_ACTIVE_EXCLUDED:
+            raise Conflict("DUPLICATE_PAYMENT",
+                           f"This invoice already has Priority 3 payment {payment.payment_id}")
+
+
 def create(request: PaymentCreate) -> Payment:
     """Record a payment from the saved quote the caller names. Nothing is priced again.

@@ -77,6 +99,7 @@
         with db.connect(write=True) as connection:
             saved = quote_store.load(connection, request.quote_id)
             _check_quote(saved, request)
+            _priority3_conflict(saved.invoice_id)
             route = next((r for r in saved.quotes if r.provider_id == request.provider_id), None)
             if route is None:
                 raise quotes.QuoteError(422, "UNKNOWN_PROVIDER", "provider_id is not in the quote")
```

## Still open (Data team / owners)

* Explicit pricing confirmation for GBP and SGD; explicit written approval for AED, AUD, CAD.
* An approved EUR rate with the snapshot's observation date; an approved AED source.
* A maximum FX age and update frequency, if any.
* Quote validity window.
* Backend B: bank tolerance proposal. Backend C: Priority 3 duplicate proposal.
* Official Data package checksum, still never verified; Priority 3 provider equivalence.
