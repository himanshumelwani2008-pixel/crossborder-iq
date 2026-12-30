"""CrossBorder IQ prototype API. Demo datasets are synthetic; external values retain source dates."""
import base64, csv, hashlib, hmac, json, logging, os, secrets, sqlite3, sys, threading, time, xml.etree.ElementTree as ET
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import requests
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import refresh_fx_rates as fx
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT/".env")
except Exception:
    pass

log=logging.getLogger("cbiq")
logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"),format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("urllib3").setLevel("WARNING")
DB=os.getenv("DATABASE_PATH",str(ROOT/"cbiq.db"))
CURRENCIES={"USD","INR","EUR","GBP","SGD","JPY"}
app=FastAPI(title="CrossBorder IQ",version="1.1.0")
app.add_middleware(CORSMiddleware,allow_origins=[x.strip() for x in os.getenv("ALLOWED_ORIGINS","http://localhost:8000").split(",") if x.strip()],allow_methods=["GET","POST"],allow_headers=["Content-Type"],allow_credentials=True)
locks=defaultdict(threading.Lock); failed={}
SESSION_COOKIE="cbiq_session"

def db():
    c=sqlite3.connect(DB,timeout=15)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY,payload TEXT NOT NULL,fetched_at REAL NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS request_windows(client TEXT NOT NULL,minute INTEGER NOT NULL,hits INTEGER NOT NULL,PRIMARY KEY(client,minute))")
    c.execute("CREATE TABLE IF NOT EXISTS audit_events(id INTEGER PRIMARY KEY AUTOINCREMENT,event TEXT NOT NULL,created_at REAL NOT NULL,detail TEXT)")
    return c

def token_for(password):
    secret=os.getenv("CBIQ_SESSION_SECRET","")
    if len(secret)<32: raise HTTPException(503,"Set CBIQ_SESSION_SECRET to a random value of at least 32 characters")
    expiry=int(time.time())+int(os.getenv("SESSION_TTL_SECONDS","28800"))
    payload=f"admin:{expiry}"
    sig=hmac.new(secret.encode(),payload.encode(),hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}:{sig}".encode()).decode().rstrip("=")

def valid_token(token):
    try:
        raw=base64.urlsafe_b64decode(token+"="*((4-len(token)%4)%4)).decode()
        user,exp,sig=raw.split(":",2); payload=f"{user}:{exp}"
        secret=os.getenv("CBIQ_SESSION_SECRET","")
        expected=hmac.new(secret.encode(),payload.encode(),hashlib.sha256).hexdigest()
        return user=="admin" and int(exp)>int(time.time()) and hmac.compare_digest(sig,expected)
    except Exception:return False

def authenticated(req):
    if not os.getenv("CBIQ_ADMIN_PASSWORD"):
        return False
    return valid_token(req.cookies.get(SESSION_COOKIE,""))

@app.middleware("http")
async def security_middleware(req:Request,nxt):
    path=req.url.path
    if path not in ("/health","/auth/login","/auth/logout","/auth/me","/") and not authenticated(req):
        return JSONResponse({"detail":"Authentication required. Sign in to CrossBorder IQ."},401)
    client=req.client.host if req.client else "unknown"
    minute=int(time.time()//60)
    limit=max(10,int(os.getenv("RATE_LIMIT","120")))
    c=db()
    try:
        with c:
            row=c.execute("SELECT hits FROM request_windows WHERE client=? AND minute=?",(client,minute)).fetchone()
            hits=row[0] if row else 0
            if hits>=limit:return JSONResponse({"detail":"Too many requests. Retry next minute."},429)
            c.execute("INSERT INTO request_windows(client,minute,hits) VALUES(?,?,1) ON CONFLICT(client,minute) DO UPDATE SET hits=hits+1",(client,minute))
            c.execute("DELETE FROM request_windows WHERE minute<?",(minute-2,))
    finally:c.close()
    return await nxt(req)

class LoginBody(BaseModel):
    password:str=Field(min_length=1,max_length=256)

@app.post("/auth/login")
def login(body:LoginBody):
    configured=os.getenv("CBIQ_ADMIN_PASSWORD")
    if not configured:
        raise HTTPException(503,"Authentication is not configured. Set CBIQ_ADMIN_PASSWORD and CBIQ_SESSION_SECRET.")
    if not hmac.compare_digest(body.password.encode(),configured.encode()):
        raise HTTPException(401,"Invalid password")
    token=token_for(body.password)
    c=db()
    with c:c.execute("INSERT INTO audit_events(event,created_at,detail) VALUES(?,?,?)",("login",time.time(),"admin session created"))
    c.close()
    secure=os.getenv("COOKIE_SECURE","false").lower()=="true"
    response=JSONResponse({"authenticated":True,"expires_in":int(os.getenv("SESSION_TTL_SECONDS","28800"))})
    response.set_cookie(SESSION_COOKIE,token,httponly=True,secure=secure,samesite="strict",max_age=int(os.getenv("SESSION_TTL_SECONDS","28800")),path="/")
    return response

@app.get("/auth/me")
def auth_me(request:Request):
    return {"authenticated":authenticated(request)}

@app.post("/auth/logout")
def logout():
    response=JSONResponse({"authenticated":False})
    response.delete_cookie(SESSION_COOKIE,path="/",httponly=True,samesite="strict")
    return response

def resolve(key,ttl,fetch,fallback=None):
    """LIVE means fetched in this request; CACHED means last successful DB value; FALLBACK is bundled snapshot."""
    with locks[key]:
        c=db(); row=c.execute("SELECT payload,fetched_at FROM cache WHERE key=?",(key,)).fetchone(); now=time.time()
        try:
            if row and now-row[1]<ttl:
                return {"status":"CACHED","fetched_at":row[1],"data":json.loads(row[0])}
            if now-failed.get(key,0)>60:
                try:
                    data=fetch()
                    with c:c.execute("REPLACE INTO cache VALUES(?,?,?)",(key,json.dumps(data),now))
                    failed.pop(key,None)
                    return {"status":"LIVE","fetched_at":now,"data":data}
                except Exception as e:
                    failed[key]=now
                    log.warning("refresh failed key=%s type=%s",key,type(e).__name__)
            if row:return {"status":"CACHED","fetched_at":row[1],"data":json.loads(row[0]),"warning":"Refresh failed; saved observation may be stale"}
            if fallback:return {"status":"FALLBACK","fetched_at":None,"data":fallback(),"warning":"Bundled snapshot; not live"}
            raise HTTPException(503,"Source unavailable and no saved data")
        finally:c.close()

def get(url,**params):
    r=requests.get(url,params=params or None,timeout=(4,12),headers={"User-Agent":"CrossBorderIQ/1.1 (+data provenance)"})
    r.raise_for_status()
    return r

def read(path):
    with (ROOT/path).open(newline="",encoding="utf-8") as f:return list(csv.DictReader(f))

@app.get("/health")
def health():
    c=db(); c.execute("SELECT 1"); c.close()
    return {"status":"ok","authentication_configured":bool(os.getenv("CBIQ_ADMIN_PASSWORD")),
      "fred_key_configured":bool(os.getenv("FRED_API_KEY")),"database":"sqlite-wal","rate_limit_storage":"sqlite-shared"}

@app.get("/live/rates")
def rates(amount:float=Query(1,gt=0,le=1e12),src:str=Query("USD",pattern="^(USD|INR|EUR|GBP|SGD|JPY)$"),dst:str=Query("INR",pattern="^(USD|INR|EUR|GBP|SGD|JPY)$")):
    r=resolve("rates",3600,lambda:fx.fetch(["USD","EUR","GBP","SGD","JPY"]),
        lambda:json.loads((ROOT/"01_fx_rates/latest_rates_fallback.json").read_text(encoding="utf-8")))
    q=r["data"]["rates"]
    inr=lambda cur:1.0 if cur=="INR" else float(q[cur+"_INR"]["value"])
    used=[q[cur+"_INR"]["as_of"] for cur in (src,dst) if cur!="INR"] or [v["as_of"] for v in q.values()]
    obs=min(used)
    r["conversion"]={"amount":amount,"from":src,"to":dst,"result":round(amount*inr(src)/inr(dst),4),"rate":round(inr(src)/inr(dst),10),"as_of":obs,
      "rate_type":"ECB reference rate; not an executable payment quote"}
    r["as_of"]=obs
    r["stale"]=(date.today()-date.fromisoformat(obs)).days>5
    return r

@app.get("/live/history")
def history(currency:str=Query("USD",pattern="^(USD|EUR|GBP|SGD|JPY)$"),days:int=Query(90,ge=7,le=1825)):
    def live():
        start=(date.today()-timedelta(days=days)).isoformat()
        quotes="INR" if currency=="EUR" else f"INR,{currency}"
        rows=get(fx.API,base="EUR",quotes=quotes,**{"from":start}).json()
        by=defaultdict(dict)
        for x in rows:
            if x.get("base")=="EUR" and isinstance(x.get("rate"),(int,float)) and x["rate"]>0:by[x["date"]][x["quote"]]=float(x["rate"])
        out=[]
        for d,v in sorted(by.items()):
            if "INR" in v and (currency=="EUR" or v.get(currency,0)>0):
                out.append({"date":d,"value":round(v["INR"]/(1 if currency=="EUR" else v[currency]),8)})
        if not out:raise ValueError("Frankfurter returned no overlapping EUR pivot observations")
        return out
    def old():
        rows=read("01_fx_rates/fx_inr_per_unit_daily.csv")
        start=(date.today()-timedelta(days=days)).isoformat()
        return [{"date":x["date"],"value":float(x[currency])} for x in rows if x["date"]>=start and x.get(currency)]
    return resolve(f"history:{currency}:{days}",21600,live,old)

SERIES={"brent":("DCOILBRENTEU","brent_usd_per_barrel"),"usd_broad_index":("DTWEXBGS","usd_broad_index"),"vix":("VIXCLS","vix_close"),"us_10y":("DGS10","us_treasury_10y_pct")}
@app.get("/live/market")
def market():
    out={}
    for name,(sid,col) in SERIES.items():
        def live(sid=sid):
            key=os.getenv("FRED_API_KEY")
            if not key:raise RuntimeError("FRED_API_KEY is not configured")
            obs=get("https://api.stlouisfed.org/fred/series/observations",series_id=sid,api_key=key,file_type="json",sort_order="desc",limit=30).json()["observations"]
            o=next((x for x in obs if x.get("value") not in (None,".")),None)
            if not o:raise ValueError("No non-missing FRED observations")
            return {"value":float(o["value"]),"as_of":o["date"],"source":f"FRED {sid}","source_url":f"https://fred.stlouisfed.org/series/{sid}"}
        def old(col=col):
            x=next(x for x in reversed(read("02_market_drivers/market_drivers_daily.csv")) if x.get(col))
            return {"value":float(x[col]),"as_of":x["date"],"source":"Bundled historical dataset (not live)","source_url":""}
        out[name]=resolve("fred:"+sid,21600,live,old)
    return out

@app.get("/market/intelligence")
def intelligence(limit:int=Query(20,ge=5,le=100)):
    corr=read("02_market_drivers/market_driver_correlation_summary.csv")
    rows=read("02_market_drivers/market_intelligence_features_daily.csv")
    unusual=[r for r in rows if r.get("unusual_move_flag")=="1"]
    unusual=sorted(unusual,key=lambda x:x["date"],reverse=True)[:limit]
    return {"correlations":corr,"unusual_days":unusual,"total_unusual_days":len([r for r in rows if r.get("unusual_move_flag")=="1"]),
      "methodology":"Precomputed descriptive correlations and historical z-score flags from bundled dataset. Not causal or predictive advice."}

FEEDS=[("press_releases",os.getenv("RBI_PRESS_RSS","https://rbi.org.in/pressreleases_rss.xml")),
       ("notifications",os.getenv("RBI_NOTIFICATION_RSS","https://rbi.org.in/notifications_rss.xml"))]
def parse_rss(xml):
    root=ET.fromstring(xml); items=[]
    for i in root.iter():
        if i.tag.split("}")[-1].lower()=="item":
            def child(name):
                x=next((c for c in list(i) if c.tag.split("}")[-1].lower()==name.lower()),None)
                return (x.text or "").strip() if x is not None else ""
            title=child("title"); url=child("link"); pub=child("pubDate")
            if title:items.append({"title":title,"url":url,"published":pub})
    return items

@app.get("/live/rbi-announcements")
def rbi():
    got=[]; errors=[]
    for label,url in FEEDS:
        def live(url=url):
            items=parse_rss(get(url).content)
            if not items:raise ValueError("Official RSS feed returned no items")
            return items
        try:got.append({"feed":label,**resolve("rbi:"+label,1800,live)})
        except HTTPException as e:errors.append({"feed":label,"error":e.detail})
    if not got:raise HTTPException(503,{"message":"RBI feeds unavailable and no saved announcements","errors":errors})
    seen={i["url"] or i["title"]:i for g in got for i in g["data"]}
    status="LIVE" if all(g["status"]=="LIVE" for g in got) else "CACHED"
    return {"status":status,"partial":len(got)<len(FEEDS),"feeds":[{"name":g["feed"],"status":g["status"],"fetched_at":g["fetched_at"]} for g in got],
      "errors":errors,"data":list(seen.values()),"official_feed_directory":"https://www.rbi.org.in/Scripts/rss.aspx"}

P3="10_priority3_synthetic_data/priority3_"; P4="11_priority4_reconciliation_ml/priority4_"
SETS={"payments":P3+"payments.csv","anomalies":P4+"ml_holdout_scores.csv","reconciliation":P4+"reconciliation_results.csv",
 "compliance":"06_compliance/fema_trade_rules_2026_v2.csv","purpose-codes":"06_compliance/rbi_business_payment_purpose_codes_2026.csv",
 "receipt-purpose-codes":"06_compliance/rbi_business_receipt_purpose_codes_2026.csv",
 "gst-valuation":"06_compliance/gst_rule34_fx_valuation.csv","compliance-checklist":"06_compliance/compliance_checklist_v2.yaml"}
@app.get("/data/{name}")
def data(name:str,q:str=Query("",max_length=80),limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0)):
    if name not in SETS:raise HTTPException(404,"Unknown dataset")
    path=ROOT/SETS[name]
    if path.suffix==".yaml":
        return {"synthetic":False,"content":path.read_text(encoding="utf-8"),"total":1,"rows":[]}
    rows=read(SETS[name])
    if name=="anomalies":rows=sorted((x for x in rows if x["predicted_flag"]=="1"),key=lambda x:-float(x["anomaly_score"]))
    if q:rows=[x for x in rows if q.lower() in " ".join(x.values()).lower()]
    return {"synthetic":name in {"payments","anomalies","reconciliation"},"total":len(rows),"rows":rows[offset:offset+limit]}

class NewPayment(BaseModel):
    amount:float=Field(gt=0,allow_inf_nan=False)
    mid_market_rate:float=Field(gt=0,allow_inf_nan=False)
    fx_markup_cost_inr:float=Field(ge=0,allow_inf_nan=False)
    fees_incl_gst_inr:float=Field(ge=0,allow_inf_nan=False)
    total_cost_inr:float=Field(ge=0,allow_inf_nan=False)
    cost_ratio:float=Field(ge=0,allow_inf_nan=False)
    send_hour:int=Field(ge=0,le=23)
    currency:str=Field(min_length=3,max_length=3)
    country:str=Field(min_length=2,max_length=40)
    provider_id:str=Field(min_length=1,max_length=40)
    purpose_code:str=Field(min_length=1,max_length=12)

def score_rows(rows):
    # Imported on demand so the data routes work even if the ML libraries cannot load.
    import score_new_payments
    return score_new_payments.score_rows(rows)

@app.post("/score")
def score(payment:NewPayment):
    try:
        scores,threshold=score_rows([payment.model_dump()])
    except (ImportError,OSError) as e:
        log.warning("scoring unavailable type=%s",type(e).__name__)
        raise HTTPException(503,"Scoring unavailable: the ML libraries or model file could not be loaded on this machine")
    return {"anomaly_score":round(scores[0],6),"threshold":threshold,"review_flag":scores[0]>=threshold,
      "warning":"Synthetic demo model only; human review required."}

@app.get("/")
def index():return FileResponse(ROOT/"frontend/index.html")
