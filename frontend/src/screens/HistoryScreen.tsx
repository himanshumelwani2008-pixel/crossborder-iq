import { useState } from "react";

import { assessmentHistory, listPayments, type HistoryScope } from "../api/endpoints";
import { Field, Inr, Pager, Show } from "../components/common";
import { href, navigate, type Route } from "../lib/router";
import { useLoad } from "../lib/useAsync";

const STATUSES = ["", "CREATED", "INITIATED", "PROCESSING", "COMPLETED", "FAILED", "RETURNED"];
const PAGE = 10;

function PaymentHistory({ route }: { route: Route }) {
  const p = route.params;
  const filters = {
    status: p.get("status") || undefined, supplier_id: p.get("supplier") || undefined,
    invoice_id: p.get("invoice_id") || undefined, source_generation: p.get("source") || "api",
    limit: PAGE, offset: Number(p.get("poff") || 0),
  };
  const [draft, setDraft] = useState({ status: filters.status ?? "", supplier: filters.supplier_id ?? "", invoice: filters.invoice_id ?? "", source: filters.source_generation });
  const [page, reload] = useLoad((signal) => listPayments(filters, signal), JSON.stringify(filters));
  const go = (changes: Record<string, string | undefined>) => {
    const next: Record<string, string | undefined> = {};
    p.forEach((v, k) => { next[k] = v; });
    navigate("/history", { ...next, ...changes });
  };
  return (
    <div>
      <h3>Payments</h3>
      <form className="form inline" onSubmit={(e) => {
        e.preventDefault();
        go({ status: draft.status || undefined, supplier: draft.supplier || undefined, invoice_id: draft.invoice || undefined, source: draft.source, poff: undefined });
      }}>
        <Field label="Status"><select name="status" value={draft.status} onChange={(e) => setDraft({ ...draft, status: e.target.value })}>{STATUSES.map((s) => <option key={s} value={s}>{s || "any"}</option>)}</select></Field>
        <Field label="Supplier ID"><input name="supplier" value={draft.supplier} onChange={(e) => setDraft({ ...draft, supplier: e.target.value })} /></Field>
        <Field label="Invoice ID"><input name="invoice" value={draft.invoice} onChange={(e) => setDraft({ ...draft, invoice: e.target.value })} /></Field>
        <Field label="Source"><select name="source" value={draft.source} onChange={(e) => setDraft({ ...draft, source: e.target.value })}>
          <option value="api">created here (api)</option><option value="priority3">Priority 3 synthetic</option><option value="mock">mock</option></select></Field>
        <button type="submit">Filter</button>
      </form>
      <Show result={page} what="payments" onRetry={reload} isEmpty={(d) => d.items.length === 0} empty="No payments match these filters.">
        {(d) => (
          <>
            <table data-testid="payment-history">
              <thead><tr><th>Payment</th><th>Invoice</th><th>Supplier</th><th>Provider</th><th>Status</th><th>Amount</th><th>Debit</th></tr></thead>
              <tbody>{d.items.map((x) => (
                <tr key={x.payment_id}>
                  <td>{x.source_generation === "api" ? <a href={href(`/payments/${x.payment_id}`)}>{x.payment_id}</a> : x.payment_id}</td>
                  <td>{x.invoice_id}</td><td>{x.supplier_id}</td><td>{x.provider_name}</td><td>{x.status}</td>
                  <td>{x.amount} {x.currency}</td><td><Inr value={x.total_debit_inr} /></td>
                </tr>))}</tbody>
            </table>
            <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={(o) => go({ poff: String(o) })} />
          </>
        )}
      </Show>
    </div>
  );
}

function AssessmentHistory({ route }: { route: Route }) {
  const p = route.params;
  const scope = (p.get("scope") as HistoryScope) || "payments";
  const id = p.get("id") || p.get("payment") || "";
  const offset = Number(p.get("aoff") || 0);
  const [draft, setDraft] = useState({ scope, id });
  const [page, reload] = useLoad(id ? (signal) => assessmentHistory(scope, id, PAGE, offset, signal) : null, `${scope}|${id}|${offset}`);
  return (
    <div>
      <h3>Risk assessments</h3>
      <form className="form inline" onSubmit={(e) => { e.preventDefault(); navigate("/history", { scope: draft.scope, id: draft.id.trim() }); }}>
        <Field label="By"><select name="scope" value={draft.scope} onChange={(e) => setDraft({ ...draft, scope: e.target.value as HistoryScope })}>
          <option value="payments">payment</option><option value="invoices">invoice</option><option value="suppliers">supplier</option></select></Field>
        <Field label="ID"><input name="history_id" value={draft.id} onChange={(e) => setDraft({ ...draft, id: e.target.value })} /></Field>
        <button type="submit">Show</button>
      </form>
      {!id && <p className="empty">Enter a payment, invoice or supplier ID.</p>}
      <Show result={page} what="assessments" onRetry={reload} isEmpty={(d) => d.items.length === 0} empty="No assessments recorded for this ID.">
        {(d) => (
          <>
            <table data-testid="assessment-history">
              <thead><tr><th>Assessed</th><th>Assessment</th><th>Payment</th><th>Score</th><th>Level</th><th>Recommendation</th></tr></thead>
              <tbody>{d.items.map((a) => (
                <tr key={a.assessment_id}>
                  <td>{new Date(a.assessed_at).toLocaleString()}</td>
                  <td><a href={href(`/risk/assessments/${a.assessment_id}`)}>{a.assessment_id}</a></td>
                  <td>{a.payment_id}</td><td>{a.risk_score}</td><td>{a.risk_level}</td><td>{a.recommendation}</td>
                </tr>))}</tbody>
            </table>
            <Pager total={d.total} limit={d.limit} offset={d.offset}
              onChange={(o) => navigate("/history", { scope, id, aoff: String(o) })} />
          </>
        )}
      </Show>
    </div>
  );
}

export function HistoryScreen({ route }: { route: Route }) {
  return (
    <section>
      <h2>Assessment and payment history</h2>
      <p className="muted">Oldest first, as saved. Nothing here is edited or deleted.</p>
      <AssessmentHistory route={route} />
      <PaymentHistory route={route} />
    </section>
  );
}
