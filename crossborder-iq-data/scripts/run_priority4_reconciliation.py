#!/usr/bin/env python3
"""One-to-one reconciliation with amount/date guardrails and auditable review outcomes."""
import csv, json
from pathlib import Path
from collections import defaultdict
from datetime import date

ROOT=Path(__file__).resolve().parents[1]
D=ROOT/"10_priority3_synthetic_data"
OUT=ROOT/"11_priority4_reconciliation_ml"
AMOUNT_ABS_TOLERANCE_INR=1.00
AMOUNT_REL_TOLERANCE=0.001
DATE_TOLERANCE_DAYS=7

def read(name):
    with (D/name).open(newline="",encoding="utf-8") as f:
        return list(csv.DictReader(f))
def norm(s):
    return "".join(c for c in (s or "").upper() if c.isalnum())
def amount_tol(a,b):
    return max(AMOUNT_ABS_TOLERANCE_INR, max(abs(a),abs(b))*AMOUNT_REL_TOLERANCE)
def day_delta(a,b):
    try: return abs((date.fromisoformat(a)-date.fromisoformat(b)).days)
    except Exception: return None

def main():
    payments=read("priority3_payments.csv")
    bank=read("priority3_bank_statement.csv")
    by_ref=defaultdict(list)
    for p in payments:
        if norm(p["reference"]): by_ref[norm(p["reference"])].append(p)
    used=set(); results=[]
    for b in bank:
        bref=norm(b.get("reference",""))
        ba=float(b["debit_inr"])
        candidates=[p for p in by_ref.get(bref,[]) if p["payment_id"] not in used] if bref else []
        chosen=None; method="none"; status="needs_review"; reason="No unique candidate; manual review required"
        if len(candidates)==1:
            p=candidates[0]
            pa=float(p["total_debit_inr"]); diff=abs(ba-pa); tol=amount_tol(ba,pa)
            delta=day_delta(b["value_date"],p.get("credited_date",""))
            if diff<=tol and (delta is None or delta<=DATE_TOLERANCE_DAYS):
                chosen=p; method="exact_reference_amount_date"; status="matched"
                reason="Reference, debit amount tolerance and date window all passed"
            else:
                method="reference_conflict"
                reason=f"Reference matched but amount/date guardrail failed (difference INR {diff:.2f}, tolerance INR {tol:.2f}, date_delta_days={delta})"
        elif len(candidates)>1:
            reason="Reference maps to multiple unused payments; human review required"
            method="ambiguous_reference"
        else:
            # Fallback candidate requires both amount tolerance and a credible date window.
            possible=[]
            for p in payments:
                if p["payment_id"] in used: continue
                pa=float(p["total_debit_inr"]); diff=abs(ba-pa); tol=amount_tol(ba,pa)
                delta=day_delta(b["value_date"],p.get("credited_date",""))
                if diff<=tol and (delta is None or delta<=DATE_TOLERANCE_DAYS):
                    possible.append((p,diff,delta,tol))
            if len(possible)==1:
                p,diff,delta,tol=possible[0]
                chosen=p; method="amount_date_suggestion"; status="needs_review"
                reason="Unique amount/date candidate; suggestion only, human confirmation required"
            elif len(possible)>1:
                method="ambiguous_amount_date"; reason="Multiple amount/date candidates; human review required"
        if chosen and status=="matched":
            used.add(chosen["payment_id"])
        elif chosen and status=="needs_review":
            # Keep suggested candidate visible but do not consume it as a confirmed match.
            pass
        results.append({
            "bank_line_id":b["bank_line_id"],"payment_id":chosen["payment_id"] if chosen else "",
            "match_status":status,"match_method":method,
            "confidence_band":"high" if status=="matched" else ("medium" if chosen else "low"),
            "reason":reason,"bank_reference":b.get("reference",""),
            "payment_reference":chosen["reference"] if chosen else "",
            "bank_debit_inr":b["debit_inr"],
            "payment_total_debit_inr":chosen["total_debit_inr"] if chosen else "",
            "amount_difference_inr":round(abs(ba-float(chosen["total_debit_inr"])),2) if chosen else "",
            "value_date":b["value_date"],
            "payment_credited_date":chosen.get("credited_date","") if chosen else ""
        })
    confirmed={r["payment_id"] for r in results if r["match_status"]=="matched" and r["payment_id"]}
    for p in payments:
        if p["payment_id"] not in confirmed:
            results.append({"bank_line_id":"","payment_id":p["payment_id"],"match_status":"unmatched_payment",
                "match_method":"none","confidence_band":"low","reason":"No confirmed bank statement match",
                "bank_reference":"","payment_reference":p["reference"],"bank_debit_inr":"",
                "payment_total_debit_inr":p["total_debit_inr"],"amount_difference_inr":"",
                "value_date":"","payment_credited_date":p.get("credited_date","")})
    out=OUT/"priority4_reconciliation_results.csv"
    with out.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(results[0]));w.writeheader();w.writerows(results)
    summary={"bank_lines":len(bank),"payment_rows":len(payments),
      "matched_bank_lines":sum(r["match_status"]=="matched" for r in results),
      "needs_review_bank_lines":sum(r["match_status"]=="needs_review" for r in results),
      "unmatched_payments":sum(r["match_status"]=="unmatched_payment" for r in results),
      "amount_absolute_tolerance_inr":AMOUNT_ABS_TOLERANCE_INR,
      "amount_relative_tolerance":AMOUNT_REL_TOLERANCE,
      "date_tolerance_days":DATE_TOLERANCE_DAYS,
      "policy":"One-to-one confirmed matches require normalized reference, amount tolerance and date window. Amount/date-only suggestions remain needs_review and are not consumed.",
      "warning":"Synthetic demo only. All amount/date suggestions require human confirmation; no accounting entry is auto-approved."}
    (OUT/"priority4_reconciliation_summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
