#!/usr/bin/env python3
"""Refresh external CrossBorder IQ data snapshots.

FX uses the ECB-specific Frankfurter provider endpoint. FRED requires FRED_API_KEY.
RBI feeds are official RSS feeds. Each source is isolated: one failure does not
prevent the other sources from being saved. Existing snapshots are not replaced
by empty/error responses.
"""
from __future__ import annotations
import csv, json, os, sys, time, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
import requests

ROOT=Path(__file__).resolve().parents[1]
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env')
except ImportError:
    pass
OUT=ROOT/'12_live_data'
OUT.mkdir(exist_ok=True)
UA='CrossBorderIQ-live-data/1.0 (source-attributed research project)'
TIMEOUT=(5,20)

def now(): return datetime.now(timezone.utc).isoformat()
def save(name,obj):
    p=OUT/name
    p.write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    return p

def refresh_fx():
    url='https://api.frankfurter.dev/v2/providers/ECB/rates'
    currencies=['USD','INR','GBP','SGD','JPY','CNY','AUD','CAD','CHF','HKD','THB','MYR','KRW']
    r=requests.get(url,params={'base':'EUR','quotes':','.join(currencies)},headers={'User-Agent':UA},timeout=TIMEOUT)
    r.raise_for_status(); rows=r.json()
    by={x['quote']:x for x in rows if x.get('base')=='EUR' and isinstance(x.get('rate'),(int,float)) and x['rate']>0}
    if 'INR' not in by: raise ValueError('ECB response omitted INR')
    eur_inr=float(by['INR']['rate']); fetched=now(); asof=min(x['date'] for x in by.values())
    rates={}
    for c in currencies:
        if c=='INR': continue
        if c not in by: continue
        v=eur_inr if c=='EUR' else eur_inr/float(by[c]['rate'])
        pair=f'{c}_INR'
        rates[pair]={'name':pair,'value':round(v,10),'as_of':asof,'fetched_at':fetched,
          'source':'European Central Bank via Frankfurter provider=ECB','source_url':'https://frankfurter.dev/', 'status':'live','rate_type':'reference_rate'}
    if not rates: raise ValueError('No usable ECB cross rates')
    obj={'schema_version':1,'base':'INR','quote_convention':'INR per 1 unit of foreign currency','rates':rates,
      'source':'European Central Bank via Frankfurter provider=ECB','source_url':'https://frankfurter.dev/',
      'as_of':asof,'fetched_at':fetched,'status':'live','rate_type':'reference_rate',
      'note':'Reference rates only; not executable provider quotes.'}
    save('fx_latest.json',obj); save('fx_last_good.json',obj)
    return {'status':'LIVE','as_of':asof,'count':len(rates),'file':'12_live_data/fx_latest.json'}

FRED_SERIES={'brent':'DCOILBRENTEU','usd_broad_index':'DTWEXBGS','vix':'VIXCLS','us_10y':'DGS10'}
def refresh_fred():
    key=os.getenv('FRED_API_KEY')
    if not key: return {'status':'BLOCKED','reason':'FRED_API_KEY is not configured','required_env':'FRED_API_KEY'}
    out={}; fetched=now()
    for label,sid in FRED_SERIES.items():
        r=requests.get('https://api.stlouisfed.org/fred/series/observations',params={'series_id':sid,'api_key':key,'file_type':'json','sort_order':'desc','limit':30},headers={'User-Agent':UA},timeout=TIMEOUT)
        r.raise_for_status(); observations=r.json().get('observations',[])
        row=next((x for x in observations if x.get('value') not in (None,'','.')),None)
        if row is None: raise ValueError(f'No non-missing FRED observation for {sid}')
        out[label]={'series_id':sid,'value':float(row['value']),'as_of':row['date'],'fetched_at':fetched,
          'source':'Federal Reserve Bank of St. Louis FRED','source_url':f'https://fred.stlouisfed.org/series/{sid}','status':'live'}
    obj={'status':'live','fetched_at':fetched,'source':'FRED API','observations':out}
    save('fred_latest.json',obj)
    return {'status':'LIVE','count':len(out),'file':'12_live_data/fred_latest.json'}

def parse_rss(xml_bytes):
    root=ET.fromstring(xml_bytes); out=[]
    for item in root.iter():
        if item.tag.split('}')[-1].lower()!='item': continue
        d={c.tag.split('}')[-1].lower():(c.text or '').strip() for c in list(item)}
        if d.get('title'):
            out.append({'title':d.get('title'),'url':d.get('link'),'published':d.get('pubdate') or d.get('published'),'summary':d.get('description')})
    return out

def refresh_rbi():
    feeds={'press_releases':os.getenv('RBI_PRESS_RSS','https://rbi.org.in/pressreleases_rss.xml'),
           'notifications':os.getenv('RBI_NOTIFICATION_RSS','https://rbi.org.in/notifications_rss.xml')}
    result={'status':'live','fetched_at':now(),'source':'Reserve Bank of India official RSS','directory':'https://www.rbi.org.in/Scripts/rss.aspx','feeds':{},'items':[]}
    errors=[]
    for label,url in feeds.items():
        try:
            r=requests.get(url,headers={'User-Agent':UA},timeout=TIMEOUT); r.raise_for_status()
            items=parse_rss(r.content)
            if not items: raise ValueError('Feed returned no RSS items')
            result['feeds'][label]={'status':'live','url':url,'count':len(items)}
            result['items'].extend(items)
        except Exception as e:
            errors.append({'feed':label,'url':url,'error':str(e)})
            result['feeds'][label]={'status':'error','url':url}
    dedup={x.get('url') or x['title']:x for x in result['items']}
    result['items']=list(dedup.values()); result['errors']=errors
    if not result['items']: result['status']='unavailable'
    elif errors: result['status']='partial'
    save('rbi_announcements_latest.json',result)
    return {'status':result['status'].upper(),'count':len(result['items']),'errors':errors,'file':'12_live_data/rbi_announcements_latest.json'}

def main():
    results={}
    for name,fn in [('fx',refresh_fx),('fred',refresh_fred),('rbi',refresh_rbi)]:
        try: results[name]=fn()
        except Exception as e: results[name]={'status':'ERROR','error':str(e)}
    results['checked_at']=now(); save('refresh_report.json',results)
    print(json.dumps(results,indent=2))
    # FX is core to this project. FRED may be blocked until the owner adds a key.
    return 0 if results['fx']['status']=='LIVE' else 2
if __name__=='__main__': sys.exit(main())
