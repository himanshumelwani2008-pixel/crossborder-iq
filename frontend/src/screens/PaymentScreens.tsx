import { useState } from "react";

import { changeStatus, createPayment, getPayment, type PaymentStatus } from "../api/endpoints";
import { ErrorPanel, Field, Inr, Notice, Show } from "../components/common";
import { href, navigate } from "../lib/router";
import { clearSelection, loadSelection } from "../lib/session";
import { useAction, useLoad } from "../lib/useAsync";

// Display hint only (docs/backend_c.md); the backend decides and answers 409 otherwise.
const NEXT: Record<PaymentStatus, PaymentStatus[]> = {
  CREATED: ["INITIATED", "FAILED"],
  INITIATED: ["PROCESSING", "FAILED"],
  PROCESSING: ["COMPLETED", "FAILED", "RETURNED"],
  COMPLETED: ["RETURNED"],
  FAILED: [],
  RETURNED: [],
};
const NEEDS_REASON = new Set<PaymentStatus>(["FAILED", "RETURNED"]);

export function CreatePaymentScreen() {
  const selection = loadSelection();
  const [supplierId, setSupplierId] = useState("");
  const [supplierName, setSupplierName] = useState("");
  const [account, setAccount] = useState("");
  const [created, submit] = useAction(createPayment);

  if (!selection) {
    return (
      <section>
        <h2>Create a payment</h2>
        <p className="empty">Choose a provider on the <a href={href("/quotes")}>quote comparison</a> screen first.</p>
      </section>
    );
  }
  const { quote, providerId } = selection;
  const route = quote.quotes.find((q) => q.provider_id === providerId);
  return (
    <section>
      <h2>Create a payment</h2>
      <Notice>
        From quote <code>{quote.quote_id}</code>: invoice {quote.invoice_id}, {quote.amount} {quote.currency} via{" "}
        <strong>{route?.provider_name ?? providerId}</strong>, total INR outlay <Inr value={route?.total_rupee_outlay} />.
        The backend checks the quote and its digest; amounts are never re-priced here.
      </Notice>
      <form className="form" onSubmit={async (e) => {
        e.preventDefault();
        const payment = await submit({
          quote_id: quote.quote_id, quote_digest: quote.quote_digest, invoice_id: quote.invoice_id,
          amount: quote.amount, currency: quote.currency, provider_id: providerId,
          supplier_id: supplierId.trim(), supplier_name: supplierName.trim(),
          beneficiary_account: account.trim() || null,
        });
        if (payment) {
          clearSelection();
          navigate(`/payments/${payment.payment_id}`);
        }
      }}>
        <Field label="Supplier ID"><input name="supplier_id" required value={supplierId} onChange={(e) => setSupplierId(e.target.value)} /></Field>
        <Field label="Supplier name"><input name="supplier_name" required value={supplierName} onChange={(e) => setSupplierName(e.target.value)} /></Field>
        <Field label="Beneficiary account (optional)" hint="Synthetic test value only. Stored unencrypted in the local database.">
          <input name="beneficiary_account" value={account} onChange={(e) => setAccount(e.target.value)} autoComplete="off" />
        </Field>
        <button className="primary" type="submit" disabled={created.state === "loading"}>
          {created.state === "loading" ? "Creating…" : "Create payment"}
        </button>
      </form>
      {created.state === "failed" && <ErrorPanel error={created.error} />}
    </section>
  );
}

export function PaymentDetailScreen({ paymentId }: { paymentId: string }) {
  const [payment, reload] = useLoad((signal) => getPayment(paymentId, signal), paymentId);
  const [reason, setReason] = useState("");
  const [change, run] = useAction(changeStatus);

  const move = async (status: PaymentStatus) => {
    if (await run(paymentId, status, NEEDS_REASON.has(status) ? reason : undefined)) {
      setReason("");
      reload();
    }
  };

  return (
    <section>
      <h2>Payment {paymentId}</h2>
      <Show result={payment} what="payment" onRetry={reload}>
        {(p) => (
          <div data-testid="payment-detail">
            <dl className="facts">
              <dt>Status</dt><dd data-testid="payment-status"><strong>{p.status}</strong></dd>
              <dt>Invoice</dt><dd>{p.invoice_id}</dd>
              <dt>Supplier</dt><dd>{p.supplier_name} ({p.supplier_id})</dd>
              <dt>Provider</dt><dd>{p.provider_name}</dd>
              <dt>Amount</dt><dd>{p.amount} {p.currency}</dd>
              <dt>Expected bank debit</dt><dd data-testid="total-debit"><Inr value={p.total_debit_inr} /> <small className="muted">{p.expected_debit_source}</small></dd>
              <dt>Bank reference</dt><dd data-testid="payment-reference"><code>{p.reference}</code></dd>
              <dt>Quote</dt><dd><code>{p.quote_id}</code> · {p.pricing_approval}</dd>
            </dl>
            <h3>Status history</h3>
            <ol className="history" data-testid="status-history">
              {p.history.map((h, i) => (
                <li key={i}><strong>{h.status}</strong> on {h.changed_at ? new Date(h.changed_at).toLocaleString() : h.changed_on}{h.reason ? ` — ${h.reason}` : ""}</li>
              ))}
            </ol>
            {p.source_generation === "api" && NEXT[p.status].length > 0 && (
              <div className="actions">
                <h3>Record a status change</h3>
                <p className="muted">Records what happened at the provider; it does not move money or release a held payment.</p>
                <Field label="Reason (required for FAILED and RETURNED)">
                  <input name="reason" value={reason} onChange={(e) => setReason(e.target.value)} />
                </Field>
                <div className="row">
                  {NEXT[p.status].map((s) => (
                    <button key={s} type="button" disabled={change.state === "loading"} onClick={() => void move(s)}>Mark {s}</button>
                  ))}
                </div>
              </div>
            )}
            {p.source_generation !== "api" && <p className="muted">This record is read only ({p.source_generation}).</p>}
            {change.state === "failed" && <ErrorPanel error={change.error} />}
            <p className="row">
              <a href={href("/reconciliation", { payment: p.payment_id })}>Reconciliation</a>
              <a href={href("/risk", { payment: p.payment_id })}>Risk assessment</a>
              <a href={href("/history", { payment: p.payment_id, invoice: p.invoice_id ?? undefined })}>History</a>
            </p>
          </div>
        )}
      </Show>
    </section>
  );
}
