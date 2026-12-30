import os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
os.environ["DATABASE_PATH"]=tempfile.mktemp(); os.environ.pop("FRED_API_KEY",None)
os.environ["CBIQ_ADMIN_PASSWORD"]="test-only-password"
os.environ["CBIQ_SESSION_SECRET"]="test-session-secret-which-is-long-enough-1234567890"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import main
from fastapi.testclient import TestClient
c=TestClient(main.app); c.post("/auth/login",json={"password":"test-only-password"}); down=patch.object(main.requests,"get",side_effect=OSError("offline"))
def reset():
    d=main.db()
    with d: d.execute("DELETE FROM cache")
    d.close(); main.failed.clear()
class ApiTests(unittest.TestCase):
    def setUp(self): reset()
    def test_auth_required_and_login(self):
        c.cookies.clear()
        self.assertEqual(c.get("/live/rates").status_code,401)
        self.assertEqual(c.post("/auth/login",json={"password":"wrong"}).status_code,401)
        self.assertEqual(c.post("/auth/login",json={"password":"test-only-password"}).status_code,200)
        self.assertEqual(c.get("/live/rates").status_code,200)
    def test_shared_rate_limit_storage_exists(self):
        d=main.db()
        names={r[0] for r in d.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        d.close()
        self.assertIn("request_windows",names)
    def test_offline_fallback(self):
        with down:
            for u in ("/live/rates","/live/history"): self.assertEqual(c.get(u).json()["status"],"FALLBACK")
            self.assertEqual(c.get("/live/market").json()["vix"]["status"],"FALLBACK")
            self.assertEqual(c.get("/live/rbi-announcements").status_code,503)
    def test_live_then_cached_then_stale(self):
        payload=main.json.loads((main.ROOT/"01_fx_rates/latest_rates_fallback.json").read_text())
        with patch.object(main.fx,"fetch",return_value=payload):
            self.assertEqual([c.get("/live/rates").json()["status"] for _ in range(2)],["LIVE","CACHED"])
        d=main.db()
        with d: d.execute("UPDATE cache SET fetched_at=0")
        d.close()
        with patch.object(main.fx,"fetch",side_effect=OSError):
            r=c.get("/live/rates").json(); self.assertEqual(r["status"],"CACHED"); self.assertIn("warning",r)
    def test_validation(self):
        for u in ("/live/rates?amount=-1","/live/rates?src=XXX","/live/history?days=1"): self.assertEqual(c.get(u).status_code,422)
        self.assertEqual(c.get("/data/secrets").status_code,404)
    def test_datasets_and_health(self):
        for n in main.SETS: self.assertGreater(c.get("/data/"+n).json()["total"],0,n)
        self.assertEqual(c.get("/health").json()["status"],"ok")
    def test_rss_parse(self):
        x=main.parse_rss("<rss><channel><item><title>A</title><link>https://x</link><pubDate>d</pubDate></item></channel></rss>")
        self.assertEqual(x,[{"title":"A","url":"https://x","published":"d"}])
