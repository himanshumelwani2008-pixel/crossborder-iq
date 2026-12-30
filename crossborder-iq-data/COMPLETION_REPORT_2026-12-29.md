# Partial-work completion report - 29 December 2026

19 of 23 tasks done. FRED (blocked) and Deployment (pending) were skipped.

This report supersedes FINAL_REMAINING_WORK_COMPLETION_REPORT.md and EXTERNAL_CHECK_STATUS.json dated 28 December. The MANIFEST_*.json hashes were not regenerated.

## Still open

- **Priority 2: Check GST Rule 34 against an official source** (Not done). CBIC current page needs JavaScript; its older page shows outdated wording. Open CBIC Rule 34 in your browser and compare.
- **Priority 4: Make model scores reproducible** (Needs check on your PC). Fixed random seed is in the code; Windows blocked NumPy here. Run train_priority4_anomaly_model.py twice and compare.
- **Priority 4: Improve recall** (Done earlier, not re-checked). Saved results: recall 0.42 (was 0.25), precision 0.20 (was 0.62). Decide if the lower precision is acceptable.
- **Priority 4: Score new payments in the app** (Needs check on your PC). Added Score payment tab and /score API; tested with a stand-in model only. Open the tab on a PC where NumPy loads.

## Fixed or added

- frontend/index.html: blank page after sign-in; possible crash when switching tabs; filter box losing focus; unreadable error messages; new Score payment tab.
- backend/main.py: POST /score; non-ASCII password no longer causes a server error.
- scripts: scoring logic reusable by the API; live-check and refresh scripts read .env; history check uses the same ECB endpoint as the app; audit wrapper works without activating a virtual environment.
- requirements.txt: python-dotenv pinned.
- tests/test_partial_fixes.py and tests/test_live_integration.py added. Set CBIQ_LIVE_TESTS=1 to run the real-network tests.

## Test result

35 passed, 1 failed. The failure is test_new_payment_scoring_cli: Windows Application Control blocked a NumPy file on this machine, so no ML code ran.
