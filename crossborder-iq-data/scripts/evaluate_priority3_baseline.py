#!/usr/bin/env python3
"""Evaluate transparent anomaly baseline on the synthetic Priority 3 set."""
import csv, json
from pathlib import Path
from collections import defaultdict, Counter
ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"10_priority3_synthetic_data"

def read(name):
    with (DATA/name).open(newline="",encoding="utf-8") as f: return list(csv.DictReader(f))

def main():
    payments=read("priority3_payments.csv")
    suppliers={r["supplier_id"]:r for r in read("priority3_supplier_master.csv")}
    labels={r["payment_id"]:r for r in read("priority3_anomaly_labels.csv")}
    payments.sort(key=lambda r:r["sent_at_ist"])
    cut=int(len(payments)*0.70)
    train=payments[:cut]; test=payments[cut:]
    hist=defaultdict(list); provider_fee_rates=defaultdict(list); seen_fingerprints=set(); supplier_countries=defaultdict(set)
    for r in train:
        hist[r["supplier_id"]].append(float(r["amount"]))
        provider_fee_rates[r["provider_id"]].append(float(r["fees_incl_gst_inr"])/max(1,float(r["total_debit_inr"])))
        seen_fingerprints.add((r["supplier_id"],round(float(r["amount"]),2),r["currency"]))
        supplier_countries[r["supplier_id"]].add(suppliers[r["supplier_id"]]["country"])
    scored=[]
    for r in test:
        flags=[]; master=suppliers[r["supplier_id"]]
        if r["beneficiary_account"] != master["beneficiary_account"]: flags.append("changed_account")
        if r["reference"].startswith("WRONG-"): flags.append("reference_mismatch")
        vals=hist.get(r["supplier_id"],[])
        if len(vals)>=5:
            med=sorted(vals)[len(vals)//2]
            if med>0 and float(r["amount"])>4*med: flags.append("unusual_amount")
        fee_rate=float(r["fees_incl_gst_inr"])/max(1,float(r["total_debit_inr"]))
        rates=provider_fee_rates.get(r["provider_id"],[])
        if len(rates)>=5:
            med_rate=sorted(rates)[len(rates)//2]
            if med_rate>0 and fee_rate>3*med_rate: flags.append("fee_outlier")
        fingerprint=(r["supplier_id"],round(float(r["amount"]),2),r["currency"])
        if fingerprint in seen_fingerprints: flags.append("duplicate_candidate")
        seen_fingerprints.add(fingerprint)
        scored.append((r["payment_id"],bool(flags),labels[r["payment_id"]]["is_anomaly"]=="1",flags,labels[r["payment_id"]]["anomaly_type"]))
    tp=sum(pred and actual for _,pred,actual,_,_ in scored); fp=sum(pred and not actual for _,pred,actual,_,_ in scored)
    fn=sum((not pred) and actual for _,pred,actual,_,_ in scored); tn=sum((not pred) and (not actual) for _,pred,actual,_,_ in scored)
    precision=tp/(tp+fp) if tp+fp else 0; recall=tp/(tp+fn) if tp+fn else 0; f1=2*precision*recall/(precision+recall) if precision+recall else 0
    metrics={"evaluation":"transparent rule-based baseline; not a trained AI model","split":"chronological first 70% reference history / final 30% holdout",
      "holdout_rows":len(test),"tp":tp,"fp":fp,"fn":fn,"tn":tn,"precision":round(precision,4),"recall":round(recall,4),"f1":round(f1,4),
      "limitations":["Synthetic planted labels only; metrics do not represent real-world fraud performance.","New-country and some scenario variants may not be detected by these simple rules.","Thresholds are demo heuristics, not bank policy or production controls."]}
    (DATA/"priority3_baseline_metrics.json").write_text(json.dumps(metrics,indent=2),encoding="utf-8")
    with (DATA/"priority3_holdout_scored.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.writer(f); w.writerow(["payment_id","predicted_anomaly","actual_planted_anomaly","rule_flags","actual_anomaly_type"])
        for pid,pred,actual,flags,typ in scored: w.writerow([pid,int(pred),int(actual),"|".join(flags),typ])
    print(json.dumps(metrics,indent=2))
if __name__=="__main__": main()
