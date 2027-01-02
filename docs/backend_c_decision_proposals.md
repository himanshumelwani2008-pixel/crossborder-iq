# Backend C: decisions and contract proposals (not implemented)

Date: 2027-01-02, branch `fullstack/completion`. C2–C7 and C9 each need a decision from
the owner named: **nothing in those sections is approved or built**, and the safe interim
behaviour is what the code does today. C1 (Option A) and C8 are built and approved by
Backend C (reported by the project coordinator, 2027-01-02).

## C2. Matching window: 0–5 days or 0–7 days

| | Evidence |
|---|---|
| Code | `Settings.max_days_after_initiation = 5`, since `9e03fd2`; docs say "provisional" |
| Brief | says 0–7 was approved; no written approval has been found |
| Data script | `scripts/run_priority4_reconciliation.py` allows ±7 days around `credited_date` (another reference point) |

Behaviour today, pinned by `tests/test_backend_c_matching_contract.py` (days after initiation):

| Day | With reference | Without reference |
|---|---|---|
| −1 | review, `DATE_OUT_OF_WINDOW` | unmatched |
| 0, 5 | matched | suggestion only |
| 6, 7, 8 | review, `DATE_OUT_OF_WINDOW` | unmatched |

To change it: set the value, change the rows for days 6 and 7 in that test, and update
`docs/backend_c.md`. It is not changed here: **owner Backend C, decision required.**

## C4. `LINE_ALREADY_USED` false positives (`_could_reuse`)

`_could_reuse` compares date, amount and description but deliberately ignores the reference,
because the reference on a re-sent row may have been edited. So two debits with *different*
references, the same amount and date, and the same text go to review. No wrong confirmation
is produced; the cost is extra reviews. Fixing it safely needs an authoritative
bank-transaction identity (register D9: source field, uniqueness scope, behaviour across
uploads). **Owners: Data + Backend C.** Unchanged.

## C5. Resolving a review: proposed `POST /payments/{payment_id}/reconciliation/resolutions`

Not built: it needs authorisation (P1/P2) to mean anything. The proposal, for Backend C and
the project lead:

| Part | Proposal |
|---|---|
| Body | `{"run_id", "bank_line_id", "decision": "confirm" \| "reject" \| "same_debit_as", "same_as_bank_line_id"?, "note"}` |
| Rules | A resolution is appended, never edits a run. It applies only to a line that is a candidate for this payment. `confirm` is refused while another confirmed debit stands (`409 CONFLICTING_CONFIRMATION`). |
| Replies | `201` with the updated standing view; `404 NOT_FOUND`; `409 NOT_A_CANDIDATE`; `422 INVALID_REQUEST`; `401/403` once authentication exists |
| Audit | who (needs P1), when, previous view, note |
| Idempotency | `Idempotency-Key`, same contract as uploads |
| Backend B | resolved candidates leave `candidates`; B needs to approve how a resolved line is scored |

## C6. Held payments

No workflow exists, and **none is invented here**. The app records statuses reported by a
provider; nothing releases, rejects or reverses money. Decisions needed: who may release,
what evidence is required, how a reversal is recorded, and what the audit trail holds.
**Owner: project lead + Backend C.**

## C7. Upload authorisation

`POST /reconciliation-runs` and `POST /reconcile` are open to anyone who reaches the server.
Interim safeguard: the demo binds to loopback, and the demo proxy refuses other hosts and
origins. Needs P1/P2 (user identity and ownership). **Owner: project lead.**

## C8. Upload `Idempotency-Key`: implemented and approved

Implemented on `fullstack/completion` (commit `608bae0`), following the contract in the
earlier brief:
- the same key and body return the same run;
- another body is `409 IDEMPOTENCY_KEY_REUSED`;
- concurrent retries save one run;
- the key is persisted with the run.

Approved by Backend C (coordinator, 2027-01-02). No retention period for keys was decided;
they are kept with the run.

## C9. Error contracts

Unchanged: `{"error": {"code", "message"}}` for C routes, with the new code
`IDEMPOTENCY_KEY_REUSED`. Whether `503 DATA_ERROR` is part of the contract is still register
item C11.
