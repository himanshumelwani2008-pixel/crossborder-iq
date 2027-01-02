"""Evidence across runs. Synthetic data; all values invented."""

import json

import pytest

from app import db
from app.services import reconciliation_evidence as evidence
from app.services import reconciliation_runs
from backend.risk_bank import from_view
from backend.risk_history import InMemoryAssessmentRepository
from backend.risk_service import RiskService
from backend.risk_sources import (
    HttpPaymentService, HttpReconciliationSource, InMemoryReferenceData)
from tests.test_risk_engine import base, evaluate, payment as risk_payment
from tests.test_payment_flow import (  # noqa: F401  (fresh_rates is autouse)
    client, create, fresh_rates, initiated, latest, line, move, quoted, run)


def second_payment(invoice_id="INV-E2"):
    made = create(quoted(invoice_id=invoice_id), invoice_id=invoice_id).json()
    move(made["payment_id"], "INITIATED")
    return client.get(f"/payments/{made['payment_id']}").json()


def codes(view):
    return {p["code"] for item in view["candidates"] for p in item["problems"]}


def confirmed(payment):
    return [r["bank_line_id"] for r in latest(payment["payment_id"])["confirmed"]]


def as_before_upgrade():
    """Runs exist, but no evidence rows: what the a4ac531 code leaves behind."""
    with db.connect(write=True) as connection:
        connection.execute("DELETE FROM payment_evidence")
        connection.execute("DELETE FROM indexed_runs")


def test_first_debit_is_confirmed():
    payment = initiated()
    saved = run([line(payment)])
    assert saved["summary"]["matched"] == 1 and confirmed(payment) == ["L1"]
    assert latest(payment["payment_id"])["candidates"] == []


def test_second_debit_removes_confirmation_and_keeps_the_original():
    payment = initiated()
    first = run([line(payment, "L1")])
    second = run([line(payment, "L2", description="SECOND REMITTANCE Invented Supplier")])
    assert second["summary"]["matched"] == 0
    view = latest(payment["payment_id"])
    assert view["confirmed"] == []
    assert {c["bank_line_id"] for c in view["candidates"]} == {"L1", "L2"}
    assert all("REFERENCE_DUPLICATE" in [p["code"] for p in c["problems"]]
               for c in view["candidates"])
    assert client.get(f"/reconciliation-runs/{first['run_id']}").json() == first
    run([line(payment, "L1")])  # sending the first debit again must not clear it
    assert confirmed(payment) == []


def test_second_debit_with_another_amount_is_also_a_conflict():
    payment = initiated()
    run([line(payment, "L1")])
    run([line(payment, "L2", debit_inr="5.00")])
    assert confirmed(payment) == []
    assert {"REFERENCE_DUPLICATE", "AMOUNT_MISMATCH"} <= codes(latest(payment["payment_id"]))


def test_one_debit_cannot_confirm_two_payments():
    first, other = initiated(), second_payment()
    run([line(first, "L1")])
    saved = run([line(other, "NEW-ID")])  # same date, amount and description
    assert saved["summary"]["matched"] == 0
    assert "LINE_ALREADY_USED" in codes(latest(other["payment_id"]))
    assert confirmed(other) == [] and confirmed(first) == ["L1"]


def test_two_debits_in_one_statement_can_confirm_two_payments_and_be_resent():
    first, other = initiated(), second_payment()
    statement = [line(first, "L1"), line(other, "L2")]
    assert run(statement)["summary"]["matched"] == 2
    assert run(statement)["summary"]["matched"] == 2
    assert confirmed(first) == ["L1"] and confirmed(other) == ["L2"]


def test_resent_statement_stays_confirmed_even_with_new_line_ids():
    payment = initiated()
    run([line(payment, "L1")])
    assert run([line(payment, "L1-AGAIN")])["summary"]["matched"] == 1
    assert confirmed(payment) == ["L1"]


def test_a_later_unrelated_statement_does_not_hide_the_match():
    payment = initiated()
    run([line(payment)])
    run([line(payment, "X1", reference="OTHER", debit_inr="5.00")])
    assert confirmed(payment) == ["L1"]


def test_upgrade_keeps_the_confirmation_and_old_runs():
    payment = initiated()
    first = run([line(payment)])
    as_before_upgrade()
    assert confirmed(payment) == ["L1"]
    assert client.get(f"/reconciliation-runs/{first['run_id']}").json() == first
    with db.connect() as connection:
        assert not evidence.needs_indexing(connection)
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_second_debit_after_upgrade_is_not_confirmed():
    payment = initiated()
    run([line(payment, "L1")])
    as_before_upgrade()
    assert run([line(payment, "L2", debit_inr="5.00")])["summary"]["matched"] == 0
    assert confirmed(payment) == [] and "REFERENCE_DUPLICATE" in codes(latest(payment["payment_id"]))


def test_unverifiable_history_keeps_the_confirmation_and_goes_to_review():
    """Option A: a row that cannot be compared raises doubt; it does not disprove."""
    payment = initiated()
    run([line(payment)])
    as_before_upgrade()
    assert run([line(payment)])["summary"]["matched"] == 0  # cannot prove it is a re-upload
    assert confirmed(payment) == ["L1"]
    assert "POSSIBLE_REPEAT_UPLOAD" in codes(latest(payment["payment_id"]))
    assert bank_result(payment["payment_id"])[0] == 30  # unresolved: the floor holds


@pytest.mark.parametrize("change, code, kept", [
    ({"amount_difference_inr": "9.00"}, "REFERENCE_DUPLICATE", []),        # provably another debit
    ({"bank_line_id": "L2"}, "POSSIBLE_REPEAT_UPLOAD", ["L1"]),            # renumbered, or another
])
def test_two_old_confirmations_conflict_after_upgrade(change, code, kept):
    payment = initiated()
    run([line(payment, "L1")])
    as_before_upgrade()  # the old code confirmed a second row without complaint
    with db.connect(write=True) as connection:
        seq, body = connection.execute("SELECT seq, body FROM reconciliation_runs").fetchone()
        again = json.loads(body)
        again["results"][0].update(change)
        new = connection.execute("INSERT INTO reconciliation_runs (run_id, body) VALUES (?, ?)",
                                 ("RUN-OLD2", json.dumps(again))).lastrowid
        connection.execute("INSERT INTO run_payments VALUES (?, ?)", (new, payment["payment_id"]))
    assert confirmed(payment) == kept
    assert code in codes(latest(payment["payment_id"]))


def test_debit_confirmed_before_upgrade_cannot_pay_another_payment():
    first = initiated()
    run([line(first)])
    as_before_upgrade()
    other = second_payment()
    assert run([line(other, "Z9", description="edited text")])["summary"]["matched"] == 0
    assert "LINE_ALREADY_USED" in codes(latest(other["payment_id"]))


def test_unrebuildable_old_run_blocks_other_matches_in_its_period():
    first = initiated()
    run([line(first)])
    as_before_upgrade()
    with db.connect(write=True) as connection:
        connection.execute("UPDATE reconciliation_runs SET body = "
                           "json_set(body, '$.payment_source', 'priority3')")
    assert run([line(second_payment(), "L2")])["summary"]["matched"] == 0


def test_rejected_upload_warning_survives_later_runs():
    payment = initiated()
    run([line(payment, "L1"), line(payment, "L1")])
    run([line(payment, "L1")])
    run([line(payment, "X1", reference="OTHER", debit_inr="5.00")])
    assert confirmed(payment) == ["L1"]
    assert "BANK_LINE_ID_DUPLICATE" in codes(latest(payment["payment_id"]))


def test_two_debits_sharing_a_line_id_do_not_leave_one_confirmed():
    payment = initiated()
    run([line(payment, "L1"), line(payment, "L1", debit_inr="5.00")])
    assert run([line(payment, "L1")])["summary"]["matched"] == 0
    assert confirmed(payment) == []


def fetch(url, timeout):
    response = client.get(url.removeprefix("http://c"))
    return response.status_code, response.content


def test_unchanged_backend_b_reads_and_scores_the_second_debit():
    payment = initiated()
    pid = payment["payment_id"]
    run([line(payment, "L1")])
    run([line(payment, "L2", description="SECOND REMITTANCE Invented Supplier")])
    facts = from_view(latest(pid), pid)
    assert not facts.confirmed and len(facts.candidates) == 2
    assert HttpReconciliationSource("http://c", fetch=fetch).get(pid) == facts
    service = RiskService(HttpPaymentService("http://c", fetch=fetch), InMemoryReferenceData(),
                          InMemoryAssessmentRepository(),
                          reconciliation=HttpReconciliationSource("http://c", fetch=fetch))
    assert "BANK_DUPLICATE_REFERENCE" in {f.code for f in service.assess(pid).risk_factors}


def test_only_the_newest_suggestion_is_shown():
    payment = initiated()
    run([line(payment, "S1", reference=None)])
    run([line(payment, "S2", reference=None)])
    assert [c["bank_line_id"] for c in latest(payment["payment_id"])["candidates"]] == ["S2"]


def test_rejected_upload_warning_survives_a_conflict():
    payment = initiated()
    run([line(payment, "L1"), line(payment, "L1")])
    run([line(payment, "L1")])
    assert confirmed(payment) == ["L1"]
    run([line(payment, "L2", debit_inr="5.00")])
    assert confirmed(payment) == []
    assert {"BANK_LINE_ID_DUPLICATE", "REFERENCE_DUPLICATE"} <= codes(latest(payment["payment_id"]))


def test_rows_without_a_currency_field_are_still_compared():
    payment = initiated()
    run([line(payment, "L1")])
    row = line(payment, "L2", description="SECOND REMITTANCE Invented Supplier")
    assert "currency" not in row
    assert reconciliation_runs.create("api", [row])["summary"]["matched"] == 0


def bank_result(payment_id):
    """What Backend B's unchanged engine makes of the bank evidence alone."""
    rec = from_view(latest(payment_id), payment_id)
    result = evaluate(base(payment=risk_payment(status="processing"), reconciliation=rec))
    return result.risk_score, sorted(f.code for f in result.factors)


@pytest.mark.parametrize("change, code, scored", [
    ({"currency": "USD"}, "CURRENCY_NOT_INR", (40, ["BANK_CURRENCY_MISMATCH"])),
    ({"debit_inr": "abc"}, "AMOUNT_INVALID", (30, [])),
    ({"debit_inr": ""}, "AMOUNT_INVALID", (30, [])),
    ({"debit_inr": "-5"}, "AMOUNT_INVALID", (30, [])),
    ({"value_date": "31-31-2026"}, "DATE_INVALID", (30, [])),
    ({"reference": ""}, "REFERENCE_MISSING", (30, ["BANK_POSSIBLE_MATCH"])),
    ({"reference": "ZZZ"}, "REFERENCE_NOT_ON_PAYMENT", (30, ["BANK_REFERENCE_MISMATCH"])),
])
def test_unverifiable_later_row_keeps_the_confirmation(change, code, scored):
    """Option A: the confirmation stays; the doubtful row is listed beside it with its code.

    Backend B's score is the same as when the confirmation was withdrawn: the row is
    still under review and the unresolved floor applies.
    """
    payment = initiated()
    pid = payment["payment_id"]
    first = run([line(payment, "L1")])
    run([line(payment, "L2", **change)])
    view = latest(pid)
    assert confirmed(payment) == ["L1"]
    assert [c["bank_line_id"] for c in view["candidates"]] == ["L2"]
    assert code in codes(view) and "POSSIBLE_REPEAT_UPLOAD" not in codes(view)
    assert "REFERENCE_DUPLICATE" not in codes(view)  # doubt is not proof of a second debit
    assert bank_result(pid) == scored
    assert client.get(f"/reconciliation-runs/{first['run_id']}").json() == first
    again = run([line(payment, "L1")])  # the same debit again: still confirmed, doubt kept
    assert again["summary"]["matched"] == 1 and confirmed(payment) == ["L1"]
    assert code in codes(latest(pid))
    run([line(payment, "X", reference="OTHER", debit_inr="5.00")])
    assert confirmed(payment) == ["L1"] and code in codes(latest(pid))


def test_same_debit_listed_twice_in_a_later_statement_is_not_confirmed():
    payment = initiated()
    run([line(payment, "L1")])
    run([line(payment, "L1"), line(payment, "L2")])
    assert confirmed(payment) == [] and "REFERENCE_DUPLICATE" in codes(latest(payment["payment_id"]))


@pytest.mark.parametrize("change", [
    {"reference": "OTHER", "debit_inr": "5.00"},               # unrelated debit
    {"reference": "OTHER", "currency": "USD"},                 # unusable, not ours
    {"reference": "", "currency": "USD"},                      # unusable, names nobody
    {"reference": "", "description": "SALARY BATCH"},          # another name
])
def test_unrelated_later_rows_keep_the_confirmation(change):
    payment = initiated()
    run([line(payment, "L1")])
    run([line(payment, "X", **change)])
    assert confirmed(payment) == ["L1"]


def test_a_bad_row_for_one_payment_leaves_the_other_confirmed():
    first, other = initiated(), second_payment()
    run([line(first, "L1"), line(other, "L2")])
    run([line(first, "L3", currency="USD"), line(other, "L2")])
    assert confirmed(first) == ["L1"] and confirmed(other) == ["L2"]
    assert "CURRENCY_NOT_INR" in codes(latest(first["payment_id"]))
    assert codes(latest(other["payment_id"])) == set()


def test_blank_reference_row_for_a_payment_still_waiting_keeps_the_confirmation():
    first = initiated()
    run([line(first, "L1")])
    waiting = second_payment()
    run([line(waiting, "W", reference="")])
    assert confirmed(first) == ["L1"]
    assert latest(waiting["payment_id"])["candidates"]


def test_another_payments_debit_resent_without_reference_keeps_the_confirmation():
    first, other = initiated(), second_payment()
    run([line(first, "L1", description="REMITTANCE Invented Supplier A"),
         line(other, "L2", description="REMITTANCE Invented Supplier B")])
    run([line(other, "L2", reference="", description="REMITTANCE Invented Supplier B")])
    assert confirmed(first) == ["L1"]


def test_backend_b_sees_rows_listed_beside_a_confirmation():
    """A confirmation alone scores nothing; with a row beside it, the floor holds."""
    payment = initiated()
    pid = payment["payment_id"]
    run([line(payment, "L1")])
    assert bank_result(pid) == (0, [])
    run([line(payment, "L2", debit_inr="abc")])
    rec = from_view(latest(pid), pid)
    assert rec.confirmed and rec.candidates
    result = evaluate(base(payment=risk_payment(status="processing"), reconciliation=rec))
    assert result.risk_score == 30
    assert any("confirmed bank debit exists" in w for w in result.warnings)
    assert any("AMOUNT_INVALID" in w for w in result.warnings)


def test_a_genuine_second_debit_still_removes_the_confirmation():
    """Proof of another debit (readable, same reference, different contents) is not doubt."""
    payment = initiated()
    run([line(payment, "L1")])
    run([line(payment, "L2", debit_inr="5.00")])
    assert confirmed(payment) == [] and "REFERENCE_DUPLICATE" in codes(latest(payment["payment_id"]))
    assert "BANK_DUPLICATE_REFERENCE" in bank_result(payment["payment_id"])[1]
