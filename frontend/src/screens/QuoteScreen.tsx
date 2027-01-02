import { useState } from "react";

import { createQuote, pricingStatus, type Quote } from "../api/endpoints";
import { ErrorPanel, Field, Inr, Notice, Show } from "../components/common";
import { href, navigate } from "../lib/router";
import { saveSelection } from "../lib/session";
import { useAction, useLoad } from "../lib/useAsync";

export function QuoteScreen() {
  const [invoiceId, setInvoiceId] = useState("");
  const [amount, setAmount] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [pricing] = useLoad((signal) => pricingStatus(signal), "pricing");
  const [quote, submit] = useAction(createQuote);

  const choose = (q: Quote, providerId: string) => {
    saveSelection({ quote: q, providerId });
    navigate("/payments/new");
  };

  return (
    <section>
      <h2>Invoice and quote comparison</h2>
      <form className="form" onSubmit={(e) => {
        e.preventDefault();
        void submit({ invoice_id: invoiceId.trim(), amount: amount.trim(), currency });
      }}>
        <Field label="Invoice ID"><input name="invoice_id" required value={invoiceId} onChange={(e) => setInvoiceId(e.target.value)} /></Field>
        <Field label="Invoice amount" hint="In the invoice currency, e.g. 1000.00">
          <input name="amount" required inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </Field>
        <Field label="Currency">
          <select name="currency" value={currency} onChange={(e) => setCurrency(e.target.value)}>
            {pricing.state === "done"
              ? pricing.data.currencies.map((c) => (
                <option key={c.currency} value={c.currency}>
                  {c.currency}{c.quotable ? "" : ` (unavailable: ${c.unavailable_code ?? "not quotable"})`}
                </option>))
              : <option value={currency}>{currency}</option>}
          </select>
        </Field>
        <button className="primary" type="submit" disabled={quote.state === "loading"}>
          {quote.state === "loading" ? "Comparing…" : "Compare providers"}
        </button>
      </form>
      {pricing.state === "failed" && <ErrorPanel error={pricing.error} />}

      <Show result={quote} what="quotes">
        {(q) => (
          <div data-testid="quote-result">
            <Notice>
              Quote <code>{q.quote_id}</code> saved; usable until {new Date(q.expires_at).toLocaleString()}.
              Pricing status <code>{q.pricing_approval}</code> (not Data-team approved).
              FX: {q.currency}/INR {q.fx.invoice_inr_rate}, observed {q.fx.as_of} from {q.fx.source}.
              {q.fx.freshness_policy === "not_established" && <> No FX age limit is set, so the rate's age was <strong>not checked</strong>.</>}
            </Notice>
            <table data-testid="quote-table">
              <thead>
                <tr><th>Rank</th><th>Provider</th><th>FX markup</th><th>Fees incl. GST</th><th>Extra cost</th>
                  <th>Total INR outlay</th><th>True cost %</th><th></th></tr>
              </thead>
              <tbody>
                {q.quotes.map((p) => (
                  <tr key={p.provider_id} data-provider={p.provider_id}>
                    <td>{p.rank}{p.provider_id === q.cheapest_provider_id && <span className="tag good">cheapest</span>}</td>
                    <td>{p.provider_name}</td>
                    <td><Inr value={p.fx_markup_cost_inr} /></td>
                    <td><Inr value={p.total_fee_cost_inr} /></td>
                    <td><Inr value={p.total_additional_cost_inr} /></td>
                    <td><strong><Inr value={p.total_rupee_outlay} /></strong></td>
                    <td>{p.true_cost_percentage}%</td>
                    <td><button type="button" onClick={() => choose(q, p.provider_id)}>Pay with {p.provider_id}</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p><a href={href("/arrivals", { currency: q.currency })}>Estimate arrival dates for {q.currency}</a></p>
          </div>
        )}
      </Show>
    </section>
  );
}
