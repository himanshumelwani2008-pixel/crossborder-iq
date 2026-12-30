#!/usr/bin/env python3
"""Train a reproducible Random Forest baseline, tune recall-oriented threshold on train-only validation, and persist a scorer."""
import csv,json,pickle
from pathlib import Path
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder,StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import precision_score,recall_score,f1_score,confusion_matrix,classification_report,average_precision_score,roc_auc_score

ROOT=Path(__file__).resolve().parents[1]
D=ROOT/"10_priority3_synthetic_data"; OUT=ROOT/"11_priority4_reconciliation_ml"
NUM=["amount","mid_market_rate","fx_markup_cost_inr","fees_incl_gst_inr","total_cost_inr","cost_ratio","send_hour"]
CAT=["currency","country","provider_id","purpose_code"]
FEATURES=NUM+CAT

def load_rows():
    payments=list(csv.DictReader((D/"priority3_payments.csv").open(newline="",encoding="utf-8")))
    suppliers={r["supplier_id"]:r for r in csv.DictReader((D/"priority3_supplier_master.csv").open(newline="",encoding="utf-8"))}
    invoices={r["invoice_id"]:r for r in csv.DictReader((D/"priority3_invoices.csv").open(newline="",encoding="utf-8"))}
    labels={r["payment_id"]:int(r["is_anomaly"]) for r in csv.DictReader((D/"priority3_anomaly_labels.csv").open(newline="",encoding="utf-8"))}
    rows=[]
    for p in payments:
        s=suppliers[p["supplier_id"]]; inv=invoices[p["invoice_id"]]
        rows.append({"payment_id":p["payment_id"],"sent_at_ist":p["sent_at_ist"],
          "amount":float(p["amount"]),"mid_market_rate":float(p["mid_market_rate"]),
          "fx_markup_cost_inr":float(p["fx_markup_cost_inr"]),"fees_incl_gst_inr":float(p["fees_incl_gst_inr"]),
          "total_cost_inr":float(p["total_cost_inr"]),
          "cost_ratio":float(p["total_cost_inr"])/max(1,float(p["total_debit_inr"])),
          "currency":p["currency"],"country":s["country"],"provider_id":p["provider_id"],
          "purpose_code":inv["purpose_code"],"send_hour":int(p["sent_at_ist"][11:13]),
          "label":labels[p["payment_id"]]})
    return sorted(rows,key=lambda r:r["sent_at_ist"])

def make_model():
    pre=ColumnTransformer([
      ("num",Pipeline([("impute",SimpleImputer(strategy="median")),("scale",StandardScaler())]),NUM),
      ("cat",Pipeline([("impute",SimpleImputer(strategy="most_frequent")),("onehot",OneHotEncoder(handle_unknown="ignore"))]),CAT)])
    return Pipeline([("prep",pre),("rf",RandomForestClassifier(n_estimators=400,max_depth=10,min_samples_leaf=2,
        class_weight="balanced_subsample",random_state=20261228,n_jobs=-1))])

def frame(rows):
    return pd.DataFrame([{k:r[k] for k in FEATURES} for r in rows])
def best_recall_threshold(y,p):
    # Prefer recall, with precision floor to avoid an unusably noisy alert stream.
    candidates=sorted(set([0.05,0.1,0.15,0.2,0.25,0.3,0.35,0.4,0.45,0.5]+[round(float(x),3) for x in p]))
    valid=[]
    for t in candidates:
        pred=(p>=t).astype(int)
        pr=precision_score(y,pred,zero_division=0); rc=recall_score(y,pred,zero_division=0)
        if pr>=0.15: valid.append((rc,pr,t))
    return max(valid)[2] if valid else 0.5

def main():
    rows=load_rows(); n=len(rows); train_end=int(n*.70); train=rows[:train_end]; test=rows[train_end:]
    val_start=int(len(train)*.80); fit_rows=train[:val_start]; val_rows=train[val_start:]
    model=make_model()
    model.fit(frame(fit_rows),[r["label"] for r in fit_rows])
    val_prob=model.predict_proba(frame(val_rows))[:,1]
    threshold=best_recall_threshold([r["label"] for r in val_rows],val_prob)
    # Refit on all chronological training rows after threshold selection.
    model=make_model(); model.fit(frame(train),[r["label"] for r in train])
    prob=model.predict_proba(frame(test))[:,1]; pred=(prob>=threshold).astype(int); y=[r["label"] for r in test]
    cm=confusion_matrix(y,pred,labels=[0,1]).tolist()
    metrics={"model":"RandomForestClassifier sklearn Pipeline",
      "dataset":"synthetic Priority 3 only","split":"chronological by sent_at_ist; first 70% train, final 30% holdout",
      "train_rows":len(train),"holdout_rows":len(test),"threshold_selection":"train-only chronological validation tail; maximise recall subject to precision >= 0.15",
      "selected_threshold":round(float(threshold),4),"precision":round(float(precision_score(y,pred,zero_division=0)),4),
      "recall":round(float(recall_score(y,pred,zero_division=0)),4),"f1":round(float(f1_score(y,pred,zero_division=0)),4),
      "average_precision_pr_auc":round(float(average_precision_score(y,prob)),4),
      "roc_auc":round(float(roc_auc_score(y,prob)),4),"confusion_matrix_labels_0_1":cm,
      "features":FEATURES,"excluded_post_outcome_fields":["status","credited_date","business_days_to_arrive","bank statement fields","anomaly_type","is_anomaly"],
      "limitations":["Synthetic planted labels only; not real-world fraud performance.","Threshold is tuned only on synthetic training validation; human review required.","Do not use as an automated financial decision or payment block."]}
    (OUT/"priority4_ml_metrics.json").write_text(json.dumps(metrics,indent=2),encoding="utf-8")
    (OUT/"priority4_ml_classification_report.json").write_text(json.dumps(classification_report(y,pred,output_dict=True,zero_division=0),indent=2),encoding="utf-8")
    with (OUT/"priority4_ml_holdout_scores.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.writer(f);w.writerow(["payment_id","anomaly_score","predicted_flag","actual_synthetic_label"])
        for r,pr,flag,actual in zip(test,prob,pred,y):w.writerow([r["payment_id"],round(float(pr),6),int(flag),actual])
    names=model.named_steps["prep"].get_feature_names_out(); imp=model.named_steps["rf"].feature_importances_; agg={}
    for name,val in zip(names,imp):
        group=name.split("__",1)[0].replace("num","numeric").replace("cat","categorical")
        agg[group]=agg.get(group,0)+float(val)
    with (OUT/"priority4_feature_importance.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.writer(f);w.writerow(["feature_group","importance"])
        w.writerows(sorted(((k,round(v,6)) for k,v in agg.items()),key=lambda x:-x[1]))
    with (OUT/"priority4_model_bundle.pkl").open("wb") as f:pickle.dump({"model":model,"threshold":threshold,"features":FEATURES},f)
    print(json.dumps(metrics,indent=2))
if __name__=="__main__":main()
