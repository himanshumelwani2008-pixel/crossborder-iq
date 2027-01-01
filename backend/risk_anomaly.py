"""Client for the Data team's scoring app (``POST /auth/login``, ``POST /score``).

Contract read from ``crossborder-iq-data/backend/main.py`` on branch
``upload/crossborder-iq-2026-12-29``. The model is trained on synthetic data
only. This client is tested against a fake server, not the running app.

Settings come from the environment: CBIQ_SCORE_URL, CBIQ_SCORE_PASSWORD.
"""

from __future__ import annotations

import http.cookiejar
import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any, Optional

from backend.risk_models import InvoiceRecord
from backend.risk_records import PaymentData, SupplierData


class AnomalyUnavailable(Exception):
    """The score could not be obtained. Never treated as 'normal'."""


def build_features(
    payment: PaymentData, invoice: Optional[InvoiceRecord],
    supplier: Optional[SupplierData], purpose_code: Optional[str],
) -> Optional[dict[str, Any]]:
    """The 11 request fields, or None if any is missing (nothing is invented).

    ``cost_ratio`` is total_cost_inr / max(1, total_debit_inr), matching the
    Data team's training script.
    """
    # Named one by one (not in a tuple) so the type checker sees that none is None.
    rate, markup = payment.mid_market_rate, payment.fx_markup_cost_inr
    fees, cost, debit = payment.fees_incl_gst_inr, payment.total_cost_inr, payment.total_debit_inr
    sent_at = payment.sent_at
    if (rate is None or markup is None or fees is None or cost is None or debit is None
            or sent_at is None or payment.provider_id in (None, "")
            or supplier is None or supplier.country in (None, "")
            or purpose_code in (None, "") or invoice is None):
        return None
    return {
        "amount": float(payment.amount),
        "mid_market_rate": float(rate),
        "fx_markup_cost_inr": float(markup),
        "fees_incl_gst_inr": float(fees),
        "total_cost_inr": float(cost),
        "cost_ratio": float(cost) / max(1.0, float(debit)),
        "send_hour": sent_at.hour,
        "currency": payment.currency,
        "country": supplier.country,
        "provider_id": payment.provider_id,
        "purpose_code": purpose_code,
    }


Post = Callable[[str, dict[str, Any]], tuple[int, bytes]]


class HttpAnomalyScorer:
    def __init__(self, base_url: str, password: str, timeout: float = 5.0,
                 post: Optional[Post] = None) -> None:
        if urllib.parse.urlparse(base_url).scheme not in ("http", "https"):
            raise ValueError("The score URL must start with http:// or https://.")
        self._base, self._password = base_url.rstrip("/"), password
        self._timeout = timeout
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self._post = post or self._send

    @classmethod
    def from_env(cls) -> Optional["HttpAnomalyScorer"]:
        url, password = os.getenv("CBIQ_SCORE_URL"), os.getenv("CBIQ_SCORE_PASSWORD")
        return cls(url, password) if url and password else None

    def _send(self, path: str, body: dict[str, Any]) -> tuple[int, bytes]:
        request = urllib.request.Request(
            self._base + path, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                return response.status, response.read(100_000)
        except urllib.error.HTTPError as error:
            return error.code, b""

    def review_flag(self, features: dict[str, Any]) -> bool:
        try:
            status, body = self._post("/score", features)
            if status == 401:
                login, _ = self._post("/auth/login", {"password": self._password})
                if login != 200:
                    raise AnomalyUnavailable("Scoring login failed.")
                status, body = self._post("/score", features)
            if status != 200:
                raise AnomalyUnavailable(f"Scoring returned HTTP {status}.")
            answer = json.loads(body)
            score, flag = answer["anomaly_score"], answer["review_flag"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise AnomalyUnavailable(f"Scoring failed ({type(error).__name__}).") from None
        if (not isinstance(flag, bool) or isinstance(score, bool)
                or not isinstance(score, (int, float))
                or not math.isfinite(score) or not 0 <= score <= 1):
            raise AnomalyUnavailable("Scoring returned an invalid response.")
        return flag
