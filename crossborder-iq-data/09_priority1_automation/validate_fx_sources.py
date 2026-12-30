#!/usr/bin/env python3
"""Compare daily USD/INR reference series and flag data-quality divergence."""
import argparse
from pathlib import Path
import pandas as pd

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--frankfurter", default="01_fx_rates/fx_inr_per_unit_daily.csv")
    p.add_argument("--fred", default="01_fx_rates/usd_inr_fed_h10_daily.csv")
    p.add_argument("--threshold-pct", type=float, default=0.50)
    a=p.parse_args()
    f=pd.read_csv(a.frankfurter,parse_dates=["date"])[["date","USD"]].rename(columns={"USD":"frankfurter_usd_inr"})
    d=pd.read_csv(a.fred,parse_dates=["date"])
    m=f.merge(d,on="date",how="inner").dropna()
    m["difference_pct"]=(m.frankfurter_usd_inr-m.usd_inr_fed).abs()/m.usd_inr_fed.abs()*100
    m["alert"]=m.difference_pct>a.threshold_pct
    print({"shared_rows":len(m),"mean_abs_diff_pct":m.difference_pct.mean(),
           "median_abs_diff_pct":m.difference_pct.median(),"max_abs_diff_pct":m.difference_pct.max(),
           "alerts":int(m.alert.sum()),"threshold_pct":a.threshold_pct})
    out=Path("01_fx_rates/fx_provider_comparison_daily.csv")
    m.to_csv(out,index=False)
    print("Wrote",out)
if __name__=="__main__": main()
