"""Write the backend's OpenAPI documents to docs/openapi/ (run from the repository root).

    python scripts/export_openapi.py

Two documents, because the risk routes are optional:

* crossborder-iq.json: the default application (CBIQ_RISK_ROUTES unset);
* crossborder-iq-with-risk.json: with CBIQ_RISK_ROUTES=mounted.

Generated from the code with placeholder settings (a temporary reference-data folder and a
placeholder key that is not written anywhere). tests/test_frontend_contract.py fails if a
committed document differs from the code.
"""

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "openapi"
DEFAULT, WITH_RISK = OUT / "crossborder-iq.json", OUT / "crossborder-iq-with-risk.json"


def _reference_data(folder: Path) -> None:
    folder.mkdir()
    (folder / "suppliers.csv").write_text(
        "supplier_id,name,country,currency,bank_account\n", encoding="utf-8")
    (folder / "invoices.csv").write_text(
        "invoice_id,supplier_id,invoice_number,amount,currency,issue_date\n", encoding="utf-8")
    (folder / "payments.csv").write_text(
        "payment_id,invoice_id,supplier_id,amount,currency\n", encoding="utf-8")


def generate() -> tuple[dict[str, Any], dict[str, Any]]:
    """Both documents, built in this process with a clean CBIQ_* environment."""
    sys.path.insert(0, str(ROOT))
    from app.main import create_app

    saved = {k: v for k, v in os.environ.items() if k.startswith("CBIQ_")}
    try:
        for name in saved:
            del os.environ[name]
        default = create_app().openapi()
        with tempfile.TemporaryDirectory() as folder:
            _reference_data(Path(folder) / "data")
            os.environ.update(CBIQ_RISK_ROUTES="mounted", CBIQ_INTERNAL_API_KEY="placeholder",
                              CBIQ_DATA_DIR=str(Path(folder) / "data"))
            with_risk = create_app().openapi()
    finally:
        for name in [k for k in os.environ if k.startswith("CBIQ_")]:
            del os.environ[name]
        os.environ.update(saved)
    return default, with_risk


def text(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    default, with_risk = generate()
    DEFAULT.write_text(text(default), encoding="utf-8")
    WITH_RISK.write_text(text(with_risk), encoding="utf-8")
    print(f"wrote {DEFAULT.relative_to(ROOT)} and {WITH_RISK.relative_to(ROOT)}")
