"""Real network tests against Frankfurter (ECB) and RBI. Run with CBIQ_LIVE_TESTS=1."""
import os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("DATABASE_PATH",tempfile.mktemp())
os.environ.setdefault("CBIQ_ADMIN_PASSWORD","test-only-password")
os.environ.setdefault("CBIQ_SESSION_SECRET","test-session-secret-which-is-long-enough-1234567890")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import main
from fastapi.testclient import TestClient

@unittest.skipUnless(os.getenv("CBIQ_LIVE_TESTS")=="1","set CBIQ_LIVE_TESTS=1 to call real services")
class LiveIntegrationTests(unittest.TestCase):
    def setUp(self):
        # Fresh database so every response must be LIVE, not a saved value.
        p=patch.object(main,"DB",tempfile.mktemp()); p.start(); self.addCleanup(p.stop)
        main.failed.clear()
        self.c=TestClient(main.app)
        self.c.post("/auth/login",json={"password":os.environ["CBIQ_ADMIN_PASSWORD"]})
    def test_rates(self):
        r=self.c.get("/live/rates?amount=100&src=USD&dst=INR").json()
        self.assertEqual(r["status"],"LIVE"); self.assertFalse(r["stale"])
        self.assertGreater(r["conversion"]["result"],0)
    def test_history_every_currency(self):
        for cur in ("USD","EUR","GBP","SGD","JPY"):
            r=self.c.get(f"/live/history?currency={cur}&days=30").json()
            self.assertEqual(r["status"],"LIVE",cur)
            self.assertGreater(len(r["data"]),10,cur)
    def test_rbi_feeds(self):
        r=self.c.get("/live/rbi-announcements").json()
        self.assertEqual(r["status"],"LIVE"); self.assertFalse(r["partial"])
        self.assertTrue(all(x["title"] and x["url"].startswith("https://") for x in r["data"]))