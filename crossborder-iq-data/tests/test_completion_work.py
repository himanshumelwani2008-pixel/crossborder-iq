import csv, json, os, tempfile, unittest, subprocess, sys
from pathlib import Path
from fastapi.testclient import TestClient
ROOT=Path(__file__).resolve().parents[1]
os.environ.setdefault("DATABASE_PATH",tempfile.mktemp())
os.environ.setdefault("CBIQ_ADMIN_PASSWORD","test-only-password")
os.environ.setdefault("CBIQ_SESSION_SECRET","test-session-secret-which-is-long-enough-1234567890")
import sys
sys.path.insert(0,str(ROOT/"backend"))
import main
class CompletionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client=TestClient(main.app)
        cls.client.post("/auth/login",json={"password":os.environ["CBIQ_ADMIN_PASSWORD"]})
    def test_market_intelligence_endpoint(self):
        r=self.client.get("/market/intelligence?limit=10")
        self.assertEqual(r.status_code,200)
        d=r.json(); self.assertTrue(d["correlations"]); self.assertLessEqual(len(d["unusual_days"]),10)
    def test_priority2_receipt_and_gst_routes(self):
        for name in ("receipt-purpose-codes","gst-valuation","compliance-checklist"):
            r=self.client.get("/data/"+name)
            self.assertEqual(r.status_code,200,name)
    def test_fred_endpoint_with_mocked_response(self):
        from unittest.mock import patch, Mock
        os.environ["FRED_API_KEY"]="test-key"
        d=main.db()
        with d:
            for sid in ("DCOILBRENTEU","DTWEXBGS","VIXCLS","DGS10"):
                d.execute("DELETE FROM cache WHERE key=?",("fred:"+sid,))
        d.close()
        response=Mock(); response.raise_for_status.return_value=None
        response.json.return_value={"observations":[{"date":"2026-12-24","value":"4.25"}]}
        with patch.object(main,"get",return_value=response):
            result=self.client.get("/live/market")
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()["brent"]["status"],"LIVE")
        self.assertEqual(result.json()["brent"]["data"]["value"],4.25)
        os.environ.pop("FRED_API_KEY",None)
    def test_rbi_fetch_with_mocked_feed(self):
        from unittest.mock import patch, Mock
        d=main.db()
        with d:
            for name,_ in main.FEEDS:d.execute("DELETE FROM cache WHERE key=?",("rbi:"+name,))
        d.close()
        response=Mock(); response.raise_for_status.return_value=None
        response.content=b"<rss><channel><item><title>Official notice</title><link>https://rbi.org.in/notice</link><pubDate>Mon, 28 Dec 2026 00:00:00 GMT</pubDate></item></channel></rss>"
        with patch.object(main,"get",return_value=response):
            result=self.client.get("/live/rbi-announcements")
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()["status"],"LIVE")
        self.assertTrue(any(x["title"]=="Official notice" for x in result.json()["data"]))
    def test_rbi_feed_urls_are_official_domain(self):
        self.assertTrue(all(u.startswith("https://rbi.org.in/") for _,u in main.FEEDS))
    def test_live_history_with_mocked_frankfurter_response(self):
        from unittest.mock import patch, Mock
        payload=[{"date":"2026-12-22","base":"EUR","quote":"INR","rate":100.0},
                 {"date":"2026-12-22","base":"EUR","quote":"USD","rate":1.25}]
        response=Mock(); response.raise_for_status.return_value=None; response.json.return_value=payload
        with patch.object(main,"get",return_value=response):
            result=self.client.get("/live/history?currency=USD&days=30")
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()["status"],"LIVE")
        self.assertAlmostEqual(result.json()["data"][0]["value"],80.0)
    def test_new_payment_scoring_cli(self):
        result=subprocess.run([sys.executable,str(ROOT/"scripts/score_new_payments.py"),
            "--input",str(ROOT/"examples/new_payment_scoring_template.csv"),
            "--output",str(ROOT/"examples/test_scored_output.csv")],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        with (ROOT/"examples/test_scored_output.csv").open(newline="") as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),1)
        self.assertGreaterEqual(float(rows[0]["anomaly_score"]),0)
        self.assertLessEqual(float(rows[0]["anomaly_score"]),1)
    def test_login_me(self):
        self.assertTrue(self.client.get("/auth/me").json()["authenticated"])
if __name__=="__main__":unittest.main()
