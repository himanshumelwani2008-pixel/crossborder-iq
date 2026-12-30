#!/usr/bin/env python3
"""Generate deterministic, fully synthetic cross-border payment data.
No customer, bank-account, or personal data is sourced from real people.
Run: python scripts/generate_priority3_data.py --rows 5000 --seed 20261226
"""
import argparse, csv, random
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "10_priority3_synthetic_data"
COUNTRIES = [
    ("US","USD",92.0),("DE","EUR",100.0),("GB","GBP",117.0),
    ("SG","SGD",69.0),("JP","JPY",0.62),("CA","CAD",67.0),
    ("AU","AUD",60.0),("AE","AED",25.0)
]
PROVIDERS = [
    ("BANK","Bank reference route",2.2,3.5,0.0040),
    ("PROV_A","Provider A (hypothetical)",1.2,2.0,0.0020),
    ("PROV_B","Provider B (hypothetical)",1.6,2.8,0.0028),
    ("PROV_C","Provider C (hypothetical)",1.0,4.5,0.0016),
]
SUPPLIERS = [
    ("SUP%04d" % i, "Synthetic Supplier %04d" % i, *COUNTRIES[(i-1)%len(COUNTRIES)][:2],
     "SYNTH-%s-%06d" % (COUNTRIES[(i-1)%len(COUNTRIES)][0], i))
    for i in range(1,81)
]
PURPOSES = ["S0102","S0101","S0802","S0803","S1006","S1004"]
ANOMALIES = ["duplicate","unusual_amount","new_country","changed_account",
             "delayed_settlement","fee_outlier","reference_mismatch"]

def write_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as f:
        w=csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--rows", type=int, default=5000)
    p.add_argument("--seed", type=int, default=20261226)
    a=p.parse_args()
    if a.rows < 100: raise SystemExit("--rows must be at least 100")
    rng=random.Random(a.seed)
    OUT.mkdir(parents=True, exist_ok=True)
    suppliers={s[0]:s for s in SUPPLIERS}
    payment_rows=[]; invoice_rows=[]; bank_rows=[]; labels=[]
    start=date(2026,1,1)
    # Assign anomaly types to a stratified, known subset. This is benchmark ground truth.
    anomaly_n=max(1, round(a.rows*0.08))
    anomaly_indices=set(rng.sample(range(a.rows), anomaly_n))
    anomaly_cycle=iter([ANOMALIES[i%len(ANOMALIES)] for i in range(anomaly_n)])
    used_refs=set()
    for i in range(a.rows):
        pid=f"P3PAY{i+1:06d}"; iid=f"P3INV{i+1:06d}"
        supplier_id=rng.choice(list(suppliers))
        sid,name,country,currency,account=suppliers[supplier_id]
        provider_id,provider_name,fee_pct,delay_max,markup=rng.choice(PROVIDERS)
        ccy=next(x for x in COUNTRIES if x[0]==country)
        fx=ccy[2]*(1+rng.uniform(-0.025,0.025))
        amount=round(rng.uniform(500,25000),2)
        anomaly=next(anomaly_cycle) if i in anomaly_indices else "none"
        ref=f"P3REF{i+1:07d}"
        beneficiary=account
        if anomaly=="unusual_amount": amount=round(amount*rng.uniform(5.0,8.0),2)
        if anomaly=="changed_account": beneficiary=f"SYNTH-{country}-{rng.randint(900000,999999)}"
        if anomaly=="duplicate" and payment_rows:
            prior=rng.choice(payment_rows)
            supplier_id=prior["supplier_id"]; sid,name,country,currency,account=suppliers[supplier_id]
            amount=float(prior["amount"]); ccy=next(x for x in COUNTRIES if x[0]==country)
            fx=float(prior["mid_market_rate"]); beneficiary=prior["beneficiary_account"]
        sent=start+timedelta(days=rng.randrange(330))
        sent_at=datetime.combine(sent, datetime.min.time()).replace(hour=rng.randrange(9,17), minute=rng.choice([0,15,30,45]))
        processing=sent
        fee=round(amount*fx*fee_pct/100,2)
        if anomaly=="fee_outlier": fee=round(fee*4.5,2)
        markup_cost=round(amount*fx*markup,2)
        total_cost=round(fee+markup_cost,2)
        total_debit=round(amount*fx+total_cost,2)
        delay=max(1,round(rng.uniform(1,delay_max)))
        if anomaly=="delayed_settlement": delay=rng.randint(9,16)
        credited=sent+timedelta(days=delay)
        status="credited"
        if anomaly=="delayed_settlement" and i%2==0: status="processing"; credited_date=""
        else: credited_date=credited.isoformat()
        if anomaly=="reference_mismatch": ref=f"WRONG-{ref}"
        invoice_rows.append({"invoice_id":iid,"invoice_number":f"SYNINV-{i+1:06d}","supplier_id":supplier_id,
            "issue_date":(sent-timedelta(days=rng.randint(1,30))).isoformat(),
            "due_date":(sent+timedelta(days=rng.randint(15,60))).isoformat(),
            "amount":f"{amount:.2f}","currency":currency,"purpose_code":rng.choice(PURPOSES)})
        payment_rows.append({"payment_id":pid,"invoice_id":iid,"supplier_id":supplier_id,"provider_id":provider_id,
            "reference":ref,"sent_at_ist":sent_at.strftime("%Y-%m-%d %H:%M"),"processing_start_date":processing.isoformat(),
            "amount":f"{amount:.2f}","currency":currency,"mid_market_rate":f"{fx:.6f}","fx_markup_cost_inr":f"{markup_cost:.2f}",
            "fees_incl_gst_inr":f"{fee:.2f}","total_cost_inr":f"{total_cost:.2f}","total_debit_inr":f"{total_debit:.2f}",
            "beneficiary_account":beneficiary,"status":status,"credited_date":credited_date,
            "business_days_to_arrive":str(delay)})
        # One synthetic bank statement row per transaction; reference may be missing/mismatched.
        bank_ref=ref
        if anomaly=="reference_mismatch": bank_ref=f"UNRELATED-{i+1:07d}"
        if anomaly=="duplicate" and i%2==0: bank_ref=""
        bank_rows.append({"bank_line_id":f"P3BSL{i+1:06d}","value_date":(sent+timedelta(days=min(delay,5))).isoformat(),
            "description":f"OUTWARD REMITTANCE {name} {bank_ref}".strip(),"reference":bank_ref,
            "debit_inr":f"{total_debit*(1+rng.uniform(-0.001,0.001)):.2f}"})
        labels.append({"payment_id":pid,"is_anomaly":int(anomaly!="none"),"anomaly_type":anomaly,
            "ground_truth_reason":("Normal synthetic transaction" if anomaly=="none" else f"Planted {anomaly} scenario")})
    write_csv(OUT/"priority3_payments.csv",payment_rows,list(payment_rows[0]))
    write_csv(OUT/"priority3_invoices.csv",invoice_rows,list(invoice_rows[0]))
    write_csv(OUT/"priority3_bank_statement.csv",bank_rows,list(bank_rows[0]))
    write_csv(OUT/"priority3_anomaly_labels.csv",labels,list(labels[0]))
    write_csv(OUT/"priority3_supplier_master.csv",
        [{"supplier_id":s[0],"supplier_name":s[1],"country":s[2],"currency":s[3],"beneficiary_account":s[4]} for s in SUPPLIERS],
        ["supplier_id","supplier_name","country","currency","beneficiary_account"])
    print(f"Generated {a.rows} transactions; {anomaly_n} labelled anomaly scenarios; seed={a.seed}")

if __name__=="__main__": main()
