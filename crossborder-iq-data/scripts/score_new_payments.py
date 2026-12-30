#!/usr/bin/env python3
"""Score fresh payment rows with the trained Priority 4 model. Input must use the documented synthetic/demo schema."""
import argparse,csv,json,pickle
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
MODEL=ROOT/"11_priority4_reconciliation_ml/priority4_model_bundle.pkl"
FEATURES=["amount","mid_market_rate","fx_markup_cost_inr","fees_incl_gst_inr","total_cost_inr","cost_ratio","send_hour","currency","country","provider_id","purpose_code"]
NUM=["amount","mid_market_rate","fx_markup_cost_inr","fees_incl_gst_inr","total_cost_inr","cost_ratio","send_hour"]
CAT=["currency","country","provider_id","purpose_code"]
def score_rows(rows):
    """Return (scores, threshold) for payment dicts that contain every FEATURES key."""
    with MODEL.open("rb") as f: bundle=pickle.load(f)
    data=[{k:(float(r[k]) if k in NUM else r[k]) for k in FEATURES} for r in rows]
    scores=bundle["model"].predict_proba(pd.DataFrame(data)[FEATURES])[:,1]
    return [float(s) for s in scores],float(bundle["threshold"])

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--input",required=True,help="CSV of new payment rows with the required fields")
    ap.add_argument("--output",default="priority4_new_payment_scores.csv")
    args=ap.parse_args()
    if not MODEL.exists(): raise SystemExit("Model bundle missing; run scripts/train_priority4_anomaly_model.py first")
    rows=list(csv.DictReader(open(args.input,newline="",encoding="utf-8")))
    required=set(FEATURES)
    missing=required-set(rows[0]) if rows else required
    if not rows or missing: raise SystemExit("Input CSV is empty or missing required columns: "+", ".join(sorted(missing)))
    scores,threshold=score_rows(rows)
    with open(args.output,"w",newline="",encoding="utf-8") as f:
        w=csv.writer(f);w.writerow(["payment_id","anomaly_score","threshold","review_flag","review_reason"])
        for r,s in zip(rows,scores):
            flag=int(float(s)>=threshold)
            w.writerow([r.get("payment_id",""),round(float(s),6),threshold,flag,
                "Model score crossed review threshold; human review required" if flag else "Below review threshold; not proof of safety"])
    print(json.dumps({"scored_rows":len(rows),"threshold":threshold,"output":args.output,
      "warning":"Synthetic/demo model only. Scores are prioritisation aids, not fraud determinations or automatic payment decisions."},indent=2))
if __name__=="__main__": main()
