"""Gathers inputs, runs the engine and saves the assessment.

It only reads payments and reference data. It never creates payments or
changes their status.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable, Collection
from dataclasses import asdict, fields, replace
from datetime import datetime, timezone
from typing import Optional

from backend.risk_anomaly import AnomalyUnavailable, HttpAnomalyScorer, build_features
from backend.risk_engine import ENGINE_VERSION, AssessmentInput, EngineSettings, evaluate
from backend.risk_history import AssessmentRecord, AssessmentRepository
from backend.risk_bank import Reconciliation, reconcile_locally
from backend.risk_records import PaymentData
from backend.risk_sources import InMemoryPaymentService, ReconciliationSource, PaymentService, PaymentServiceError, ReferenceData


class PaymentNotFound(LookupError):
    pass


def _mask(account: Optional[str]) -> Optional[str]:
    return None if not account else "****" + account[-4:]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


STAGES = ("monitoring", "pre_payment")


def _settings_text(settings: EngineSettings) -> str:
    """A stable description of every setting (sets and mappings sorted)."""
    parts = []
    for item in fields(settings):
        value = getattr(settings, item.name)
        if item.name == "rules":
            value = (sorted(value.required_documents), value.min_history_for_amount_check,
                     value.large_amount_multiplier)
        elif item.name == "weights":
            value = sorted(value.items())
        elif item.name == "floor_checks":
            value = sorted(value)
        parts.append(f"{item.name}={value!r}")
    return ";".join(parts)


class RiskService:
    def __init__(
        self,
        payments: PaymentService,
        reference: ReferenceData,
        repository: AssessmentRepository,
        settings: EngineSettings = EngineSettings(),
        scorer: Optional[HttpAnomalyScorer] = None,
        purpose_codes: Optional[dict[str, str]] = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        new_id: Callable[[], str] = lambda: str(uuid.uuid4()),
        reconciliation: Optional[ReconciliationSource] = None,
    ) -> None:
        #: Without a source, only an in-memory (offline CSV) dataset is
        #: reconciled here, using Backend C's rules.
        self.reconciliation = reconciliation
        self.payments, self.reference, self.repository = payments, reference, repository
        self.settings, self.scorer = settings, scorer
        self.purpose_codes = purpose_codes or {}
        self.clock, self.new_id = clock, new_id
        self._local: Optional[tuple[object, object, dict[str, Reconciliation]]] = None

    def assess(self, payment_id: str, documents: Optional[Collection[str]] = None,
               stage: str = "monitoring", idempotency_key: Optional[str] = None) -> AssessmentRecord:
        """Fetch a payment from the payment service and assess it.

        Raises:
            PaymentNotFound, PaymentServiceError, ValueError.
        """
        if not isinstance(payment_id, str) or not payment_id.strip():
            raise ValueError("payment_id is required.")
        payment = self.payments.get_payment(payment_id)
        if payment is None:
            raise PaymentNotFound(f"Payment {payment_id} was not found.")
        return self.assess_payment(payment, documents, stage, idempotency_key)

    def assess_payment(self, payment: PaymentData,
                       documents: Optional[Collection[str]] = None,
                       stage: str = "monitoring",
                       idempotency_key: Optional[str] = None) -> AssessmentRecord:
        """Assess payment details handed over directly (for example by Backend C).

        ``stage="pre_payment"`` ignores bank lines and settlement, which cannot
        exist before the money is sent.
        """
        if stage not in STAGES:
            raise ValueError(f"stage must be one of {STAGES}.")
        data = self._gather(payment, documents, stage)
        result = evaluate(data, self.settings)
        snapshot = json.dumps({
            "payment": asdict(replace(payment, beneficiary_account=_mask(payment.beneficiary_account))),
            "invoice": asdict(data.invoice) if data.invoice else None,
            "supplier_found": data.supplier is not None,
            "documents": data.documents,
            "invoice_history_count": None if data.invoice_history is None else len(data.invoice_history),
            "payment_history_count": None if data.payment_history is None else len(data.payment_history),
            "reconciliation_run_id":
                None if data.reconciliation is None else data.reconciliation.run_id,
            "anomaly_flag": data.anomaly_flag,
            "stage": stage,
            "as_of": data.as_of,
        }, sort_keys=True, default=str)
        record = AssessmentRecord(
            assessment_id=self.new_id(),
            payment_id=payment.payment_id,
            invoice_id=payment.invoice_id,
            supplier_id=payment.supplier_id,
            risk_score=result.risk_score,
            risk_level=result.risk_level,
            recommendation=result.recommendation,
            risk_factors=result.factors,
            risk_explanation=result.explanation,
            assessment_status="INCOMPLETE" if result.checks_not_run else "COMPLETED",
            checks_not_run=result.checks_not_run,
            data_quality_warnings=result.warnings,
            assessed_at=self.clock(),
            model_version=ENGINE_VERSION,
            settings_fingerprint=_sha(_settings_text(self.settings)),
            input_fingerprint=_sha(repr(data)),
            input_snapshot=snapshot,
            data_confidence=result.data_confidence,
            insufficient_history=result.insufficient_history,
        )
        if idempotency_key is None:
            self.repository.add(record)
        else:  # saved in the same step as the key, so a retry finds this record
            self.repository.add(record, idempotency_key=idempotency_key)
        return record

    def _reconciliation(
        self, payment_id: str, everything: Optional[tuple[PaymentData, ...]]
    ) -> tuple[Optional[Reconciliation], Optional[str]]:
        if self.reconciliation is not None:
            try:
                return self.reconciliation.get(payment_id), None
            except PaymentServiceError as error:
                return None, f"Reconciliation unavailable: {error}"
        lines = self.reference.list_bank_lines()
        if (lines is None or everything is None
                or not isinstance(self.payments, InMemoryPaymentService)):
            return None, "Not reconciled; no bank signals were checked."
        if (self._local is None or self._local[0] is not lines
                or self._local[1] != everything):
            names = {s.supplier_id: s.name for s in self.reference.list_suppliers()}
            self._local = (lines, everything, reconcile_locally(everything, lines, names))
        return self._local[2].get(payment_id), None

    def _gather(self, payment: PaymentData, documents: Optional[Collection[str]],
                stage: str) -> AssessmentInput:
        if documents is not None and isinstance(documents, (str, bytes)):
            raise ValueError("documents must be a list of names.")
        warnings = list(self.reference.warnings())
        invoice = self.reference.get_invoice(payment.invoice_id)
        supplier = self.reference.get_supplier(payment.supplier_id)

        history: Optional[tuple[PaymentData, ...]]
        everything: Optional[tuple[PaymentData, ...]] = None
        try:
            everything = self.payments.list_payments()
        except PaymentServiceError as error:
            history = None
            warnings.append(f"Payment history unavailable: {error}")
        else:
            warnings.extend(getattr(self.payments, "skipped", ()))
            history = tuple(
                p for p in everything
                if p.payment_id != payment.payment_id and (
                    payment.sent_at is None or p.sent_at is None
                    or (p.sent_at, p.payment_id) < (payment.sent_at, payment.payment_id))
            )

        invoices = self.reference.list_invoices()
        # History: invoices dated earlier, plus any already paid before this one.
        # Without payment history, same-day invoices are included as well.
        paid_earlier = {p.invoice_id for p in history or ()}
        invoice_history = tuple(
            i for i in invoices
            if invoice is not None and i.invoice_id != invoice.invoice_id and (
                i.invoice_id in paid_earlier or i.invoice_date < invoice.invoice_date
                or (history is None and i.invoice_date == invoice.invoice_date))
        ) if invoices else None

        countries = None
        if history is not None:
            known = [self.reference.get_supplier(p.supplier_id) for p in history]
            countries = tuple(sorted({s.country for s in known if s and s.country}))

        flag, note = None, None
        if self.scorer is None:
            note = "Anomaly model not configured; rules only."
        elif payment.pricing_approval:
            note = "Anomaly model not called: it would use unconfirmed demo pricing."
        else:
            features = build_features(payment, invoice, supplier,
                                      self.purpose_codes.get(payment.invoice_id))
            if features is None:
                note = "Anomaly model not called: required fields are missing."
            else:
                try:
                    flag = self.scorer.review_flag(features)
                except AnomalyUnavailable as error:
                    note = f"Anomaly model unavailable: {error}"

        record, record_note = None, None
        if stage == "monitoring":
            record, record_note = self._reconciliation(payment.payment_id, everything)

        return AssessmentInput(
            as_of=self.clock().date() if stage == "monitoring" else None,
            payment=payment,
            invoice=invoice,
            supplier=supplier,
            invoice_history=invoice_history,
            payment_history=history,
            documents=None if documents is None else tuple(documents),
            reconciliation=record,
            reconciliation_note=record_note,
            other_supplier_accounts=tuple(
                s.bank_account for s in self.reference.list_suppliers()
                if s.supplier_id != payment.supplier_id and s.bank_account),
            paid_countries=countries,
            anomaly_flag=flag,
            anomaly_note=note,
            data_warnings=tuple(warnings[:20]),
        )
