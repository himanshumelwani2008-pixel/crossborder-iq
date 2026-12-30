#!/usr/bin/env python3
"""Validate Priority 3 CSV integrity, referential integrity and label separation."""
import csv, json
from pathlib import Path
D=Path(__file__).resolve().parents[1]/"10_priority3_synthetic_data"
def read(n):
    with (D/n).open(newline="",encoding="utf-8") as f:return list(csv.DictReader(f))
p=read("priority3_payments.csv"); i=read("priority3_invoices.csv"); s=read("priority3_supplier_master.csv"); b=read("priority3_bank_statement.csv"); l=read("priority3_anomaly_labels.csv")
assert len(p)==len(i)==len(b)==len(l)==5000
assert len({r["payment_id"] for r in p})==len(p)
assert len({r["invoice_id"] for r in i})==len(i)
assert len({r["supplier_id"] for r in s})==len(s)
assert {r["invoice_id"] for r in p}=={r["invoice_id"] for r in i}
assert {r["supplier_id"] for r in p}.issubset({r["supplier_id"] for r in s})
assert {r["payment_id"] for r in p}=={r["payment_id"] for r in l}
assert all(float(r["amount"])>0 and float(r["total_debit_inr"])>0 for r in p)
counts={}
for r in l: counts[r["anomaly_type"]]=counts.get(r["anomaly_type"],0)+1
report={"status":"PASS","payments":len(p),"invoices":len(i),"bank_statement_rows":len(b),"suppliers":len(s),"label_counts":counts,"checks":["row counts","unique keys","invoice and supplier foreign keys","label coverage","positive amounts and debits"]}
(D/"priority3_validation_report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
print(json.dumps(report,indent=2))
