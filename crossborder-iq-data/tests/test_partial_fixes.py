import os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("DATABASE_PATH",tempfile.mktemp())
os.environ.setdefault("CBIQ_ADMIN_PASSWORD","test-only-password")
os.environ.setdefault("CBIQ_SESSION_SECRET","test-session-secret-which-is-long-enough-1234567890")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import main
from fastapi.testclient import TestClient
PAY={"amount":21086.79,"mid_market_rate":93.43,"fx_markup_cost_inr":7880.83,"fees_incl_gst_inr":43344.54,"total_cost_inr":51225.37,
     "cost_ratio":0.025,"send_hour":10,"currency":"USD","country":"US","provider_id":"BANK","purpose_code":"S1006"}
class PartialFixTests(unittest.TestCase):
    def setUp(self):
        self.c=TestClient(main.app)
        self.c.post("/auth/login",json={"password":os.environ["CBIQ_ADMIN_PASSWORD"]})
    def test_score_endpoint_with_stub_model(self):
        with patch.object(main,"score_rows",return_value=([0.9],0.338)):
            r=self.c.post("/score",json=PAY)
        self.assertEqual(r.status_code,200)
        self.assertTrue(r.json()["review_flag"])
    def test_score_reports_unavailable_libraries(self):
        with patch.object(main,"score_rows",side_effect=ImportError):
            self.assertEqual(self.c.post("/score",json=PAY).status_code,503)
    def test_score_validates_input(self):
        self.assertEqual(self.c.post("/score",json={**PAY,"send_hour":99}).status_code,422)
    def test_score_needs_login(self):
        self.assertEqual(TestClient(main.app).post("/score",json=PAY).status_code,401)
    def test_non_ascii_password_is_rejected_cleanly(self):
        self.assertEqual(self.c.post("/auth/login",json={"password":"pÃ¤ssword"}).status_code,401)