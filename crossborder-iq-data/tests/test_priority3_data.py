import csv, json, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
D=ROOT/"10_priority3_synthetic_data"
def rows(name):
    with (D/name).open(newline="",encoding="utf-8") as f:return list(csv.DictReader(f))
class Priority3DataTests(unittest.TestCase):
    def test_5000_payments(self): self.assertEqual(len(rows("priority3_payments.csv")),5000)
    def test_keys_unique(self):
        p=rows("priority3_payments.csv"); self.assertEqual(len({x["payment_id"] for x in p}),len(p))
    def test_all_payment_labels_exist(self):
        p={x["payment_id"] for x in rows("priority3_payments.csv")}; l={x["payment_id"] for x in rows("priority3_anomaly_labels.csv")}; self.assertEqual(p,l)
    def test_synthetic_tokens_only(self):
        self.assertTrue(all(x["beneficiary_account"].startswith("SYNTH-") for x in rows("priority3_supplier_master.csv")))
    def test_labels_are_separate(self): self.assertNotIn("is_anomaly",rows("priority3_payments.csv")[0])
if __name__=="__main__": unittest.main()
