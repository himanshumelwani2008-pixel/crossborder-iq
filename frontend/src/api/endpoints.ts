// Typed calls for each backend route used by the UI. Types come from the
// generated OpenAPI file (src/api/schema.d.ts, `npm run gen:api`).

import { expectShape, request } from "./client";
import type { components } from "./schema";

type S = components["schemas"];
export type Quote = S["QuoteResponse"];
export type ProviderQuote = S["ProviderQuoteOut"];
export type PricingStatus = S["PricingStatus"];
export type ArrivalEstimates = S["ArrivalEstimates"];
export type Payment = S["Payment"];
export type PaymentCreate = S["PaymentCreate"];
export type PaymentPage = S["PaymentPage"];
export type PaymentStatus = S["PaymentStatus"];
export type PaymentStatusResponse = S["PaymentStatusResponse"];
export type BankTransaction = S["BankTransaction"];
export type Run = S["Run"];
export type ReconciliationResult = S["ReconciliationResult"];
export type PaymentReconciliationResponse = S["PaymentReconciliationResponse"];
export type Assessment = S["AssessmentOut"];
export type Explanation = S["ExplanationOut"];
export type Factor = S["FactorOut"];

export interface Health {
  status: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export async function health(signal?: AbortSignal) {
  const { data } = await request<Health>("GET", "/health", { signal, retries: 0, timeoutMs: 5000 });
  return expectShape<Health>(data, ["status"], "Health");
}

export interface BffStatus {
  risk_routes_configured: boolean;
  authentication: string;
  note: string;
}

export async function bffStatus(signal?: AbortSignal): Promise<BffStatus> {
  const response = await fetch("/bff/status", { signal });
  if (!response.ok) throw new Error(`BFF status ${response.status}`);
  return expectShape<BffStatus>(await response.json(), ["risk_routes_configured"], "BFF status");
}

export async function pricingStatus(signal?: AbortSignal) {
  const { data } = await request<PricingStatus>("GET", "/pricing-status", { signal });
  return expectShape<PricingStatus>(data, ["currencies", "providers", "confirmed"], "Pricing status");
}

export async function createQuote(body: S["QuoteRequest"]) {
  // Not retried: each POST /quotes saves a new quote.
  const { data } = await request<Quote>("POST", "/quotes", { body });
  return expectShape<Quote>(data, ["quote_id", "quote_digest", "quotes", "fx", "expires_at"], "Quote");
}

export async function arrivalEstimates(currency: string, initiatedAt?: string, signal?: AbortSignal) {
  const { data } = await request<ArrivalEstimates>("GET", "/arrival-estimates", {
    query: { currency, initiated_at: initiatedAt }, signal,
  });
  return expectShape<ArrivalEstimates>(data, ["results", "guaranteed", "calendar_note"], "Arrival estimates");
}

export async function createPayment(body: PaymentCreate) {
  // Not retried automatically: the backend refuses a second payment for the same
  // quote (409 QUOTE_ALREADY_USED), so a retry is never silent.
  const { data } = await request<Payment>("POST", "/payments", { body });
  return expectShape<Payment>(data, ["payment_id", "status", "history"], "Payment");
}

export async function getPayment(paymentId: string, signal?: AbortSignal) {
  const { data } = await request<Payment>("GET", `/payments/${encodeURIComponent(paymentId)}`, { signal });
  return expectShape<Payment>(data, ["payment_id", "status", "history"], "Payment");
}

export interface PaymentFilters {
  status?: string;
  supplier_id?: string;
  invoice_id?: string;
  source_generation?: string;
  limit: number;
  offset: number;
}

export async function listPayments(filters: PaymentFilters, signal?: AbortSignal) {
  const { data } = await request<PaymentPage>("GET", "/payments", { query: { ...filters }, signal });
  return expectShape<PaymentPage>(data, ["items", "total", "limit", "offset"], "Payment list");
}

export async function changeStatus(paymentId: string, status: PaymentStatus, reason?: string) {
  const { data } = await request<PaymentStatusResponse>(
    "POST", `/payments/${encodeURIComponent(paymentId)}/status`,
    { body: { status, reason: reason || null } });
  return expectShape<PaymentStatusResponse>(data, ["status", "history"], "Status change");
}

export async function uploadStatement(transactions: BankTransaction[], idempotencyKey: string) {
  const { data, headers } = await request<Run>("POST", "/reconciliation-runs", {
    body: { payment_source: "api", transactions }, idempotencyKey,
  });
  return {
    run: expectShape<Run>(data, ["run_id", "summary", "results"], "Reconciliation run"),
    replayed: headers.get("Idempotent-Replayed") === "true",
  };
}

export async function paymentReconciliation(paymentId: string, signal?: AbortSignal) {
  const { data } = await request<PaymentReconciliationResponse>(
    "GET", `/payments/${encodeURIComponent(paymentId)}/reconciliation`, { signal });
  return expectShape<PaymentReconciliationResponse>(data, ["payment_id", "reconciliation"], "Reconciliation");
}

export async function assessPayment(paymentId: string, stage: "monitoring" | "pre_payment", idempotencyKey: string) {
  const { data, headers } = await request<Assessment>("POST", "/risk/assessments", {
    body: { payment_id: paymentId, stage }, idempotencyKey,
  });
  return {
    assessment: expectShape<Assessment>(
      data, ["assessment_id", "risk_score", "risk_level", "recommendation", "risk_factors"], "Assessment"),
    replayed: headers.get("Idempotent-Replayed") === "true",
  };
}

export async function getAssessment(assessmentId: string, signal?: AbortSignal) {
  const { data } = await request<Assessment>(
    "GET", `/risk/assessments/${encodeURIComponent(assessmentId)}`, { signal });
  return expectShape<Assessment>(data, ["assessment_id", "risk_score"], "Assessment");
}

export async function getExplanation(assessmentId: string, signal?: AbortSignal) {
  const { data } = await request<Explanation>(
    "GET", `/risk/assessments/${encodeURIComponent(assessmentId)}/explanation`, { signal });
  return expectShape<Explanation>(data, ["risk_explanation", "risk_factors"], "Explanation");
}

export type HistoryScope = "payments" | "invoices" | "suppliers";

export async function assessmentHistory(scope: HistoryScope, id: string, limit: number, offset: number,
  signal?: AbortSignal): Promise<Page<Assessment>> {
  const { data, headers } = await request<Assessment[]>(
    "GET", `/risk/${scope}/${encodeURIComponent(id)}/assessments`, { query: { limit, offset }, signal });
  if (!Array.isArray(data)) {
    throw expectShape(data, ["__array__"], "Assessment history");
  }
  const total = Number(headers.get("X-Total-Count"));
  return { items: data, total: Number.isFinite(total) ? total : data.length, limit, offset };
}
