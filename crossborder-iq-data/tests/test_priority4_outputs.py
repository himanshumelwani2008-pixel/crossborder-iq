import csv,json,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
D=ROOT/"11_priority4_reconciliation_ml"
class Priority4Tests(unittest.TestCase):
 def test_reconciliation_summary_exists(self):
  x=json.loads((D/"priority4_reconciliation_summary.json").read_text());self.assertEqual(x["bank_lines"],5000)
 def test_reconciliation_output_exists(self):
  with (D/"priority4_reconciliation_results.csv").open(newline="") as f: rows=list(csv.DictReader(f))
  self.assertGreaterEqual(len(rows),5000)
 def test_ml_metrics_exist(self):
  x=json.loads((D/"priority4_ml_metrics.json").read_text());self.assertEqual(x["holdout_rows"],1500);self.assertIn("average_precision_pr_auc",x)
 def test_confirmed_reference_matches_pass_amount_guardrail(self):
  with (D/"priority4_reconciliation_results.csv").open(newline="") as f: rows=list(csv.DictReader(f))
  matched=[r for r in rows if r["match_status"]=="matched"]
  self.assertTrue(matched)
  for r in matched:
   diff=abs(float(r["bank_debit_inr"])-float(r["payment_total_debit_inr"]))
   tol=max(1.0,max(abs(float(r["bank_debit_inr"])),abs(float(r["payment_total_debit_inr"])))*0.001)
   self.assertLessEqual(diff,tol+1e-8)
   self.assertEqual(r["match_method"],"exact_reference_amount_date")
 def test_scores_are_bounded(self):
  with (D/"priority4_ml_holdout_scores.csv").open(newline="") as f: rows=list(csv.DictReader(f))
  self.assertTrue(all(0<=float(r["anomaly_score"])<=1 for r in rows))
if __name__=="__main__":unittest.main()
