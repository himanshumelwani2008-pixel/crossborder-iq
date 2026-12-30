#!/usr/bin/env python3
"""Run real external-service checks locally. Never prints API keys or full secret-bearing URLs."""
import json, os, sys
from datetime import datetime, timezone
import requests
ROOT=__import__("pathlib").Path(__file__).resolve().parents[1]
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT/".env")
except ImportError:
    pass
def check(name,fn):
    try:
        data=fn()
        return {"service":name,"status":"PASS","detail":data}
    except Exception as e:
        return {"service":name,"status":"BLOCKED" if "FRED_API_KEY" in str(e) else "FAIL","detail":f"{type(e).__name__}: {e}"}
def main():
    results=[]
    def fx():
        u="https://api.frankfurter.dev/v2/providers/ecb/rates"
        r=requests.get(u,params={"base":"EUR","quotes":"INR,USD,GBP,SGD,JPY"},timeout=15);r.raise_for_status()
        rows=r.json(); found={x.get("quote") for x in rows}
        missing={"INR","USD","GBP","SGD","JPY"}-found
        if missing:raise ValueError("Missing required ECB quotes: "+",".join(sorted(missing)))
        return {"rows":len(rows),"quotes":sorted(found),"latest_observation":max(x["date"] for x in rows)}
    results.append(check("Frankfurter ECB provider",fx))
    def history():
        r=requests.get("https://api.frankfurter.dev/v2/providers/ecb/rates",params={"base":"EUR","quotes":"INR,USD","from":"2026-11-01","to":"2026-11-15"},timeout=15);r.raise_for_status()
        rows=r.json()
        if not rows:raise ValueError("Historical query returned no observations")
        return {"rows":len(rows),"first":rows[0]["date"],"last":rows[-1]["date"]}
    results.append(check("Frankfurter history",history))
    def fred():
        key=os.getenv("FRED_API_KEY")
        if not key:raise RuntimeError("FRED_API_KEY is missing; set it in .env")
        ids=["DCOILBRENTEU","DTWEXBGS","VIXCLS","DGS10"]
        out={}
        for sid in ids:
            r=requests.get("https://api.stlouisfed.org/fred/series/observations",params={"series_id":sid,"api_key":key,"file_type":"json","sort_order":"desc","limit":30},timeout=15);r.raise_for_status()
            obs=r.json().get("observations",[])
            item=next((x for x in obs if x.get("value") not in (None,".")),None)
            if not item:raise ValueError("No nonmissing observation for "+sid)
            out[sid]={"date":item["date"],"value":item["value"]}
        return out
    results.append(check("FRED API",fred))
    for name,url in [("RBI Press Releases","https://rbi.org.in/pressreleases_rss.xml"),("RBI Notifications","https://rbi.org.in/notifications_rss.xml")]:
        def rss(url=url):
            r=requests.get(url,timeout=15,headers={"User-Agent":"CrossBorderIQ/1.1"});r.raise_for_status()
            import xml.etree.ElementTree as ET
            items=[x for x in ET.fromstring(r.content).iter() if x.tag.split("}")[-1].lower()=="item"]
            if not items:raise ValueError("No RSS items parsed")
            return {"http_status":r.status_code,"items":len(items)}
        results.append(check(name,rss))
    report={"checked_at":datetime.now(timezone.utc).isoformat(),"results":results,
      "overall":"PASS" if all(x["status"]=="PASS" for x in results) else "INCOMPLETE"}
    path=ROOT/"LIVE_SERVICE_CHECK_REPORT.json";path.write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
    return 0 if report["overall"]=="PASS" else 2
if __name__=="__main__":sys.exit(main())
