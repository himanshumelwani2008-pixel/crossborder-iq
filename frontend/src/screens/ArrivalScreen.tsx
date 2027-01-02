import { useState } from "react";

import { arrivalEstimates, pricingStatus } from "../api/endpoints";
import { Field, Notice, Show } from "../components/common";
import { navigate, type Route } from "../lib/router";
import { useLoad } from "../lib/useAsync";

/** "2026-01-07T10:00" from a datetime-local input, with the browser's offset. */
function withOffset(local: string): string | undefined {
  if (!local) return undefined;
  const date = new Date(local);
  if (Number.isNaN(date.getTime())) return undefined;
  const minutes = -date.getTimezoneOffset();
  const sign = minutes >= 0 ? "+" : "-";
  const abs = Math.abs(minutes);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${local.length === 16 ? `${local}:00` : local}${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
}

export function ArrivalScreen({ route }: { route: Route }) {
  const currency = route.params.get("currency") || "USD";
  const start = route.params.get("start") || "";
  const [draftCurrency, setDraftCurrency] = useState(currency);
  const [draftStart, setDraftStart] = useState(start);
  // The supported currencies come from the backend, not a list kept here.
  const [pricing] = useLoad((signal) => pricingStatus(signal), "pricing");
  const currencies = pricing.state === "done" ? pricing.data.currencies.map((c) => c.currency) : [currency];
  const [result, reload] = useLoad(
    (signal) => arrivalEstimates(currency, withOffset(start), signal), `${currency}|${start}`);

  return (
    <section>
      <h2>Arrival estimation</h2>
      <form className="form" onSubmit={(e) => {
        e.preventDefault();
        navigate("/arrivals", { currency: draftCurrency, start: draftStart || undefined });
      }}>
        <Field label="Currency">
          <select name="currency" value={draftCurrency} onChange={(e) => setDraftCurrency(e.target.value)}>
            {currencies.map((c) => <option key={c}>{c}</option>)}
          </select>
        </Field>
        <Field label="Payment start (your local time)" hint="Leave empty for now.">
          <input name="initiated_at" type="datetime-local" value={draftStart} onChange={(e) => setDraftStart(e.target.value)} />
        </Field>
        <button className="primary" type="submit">Estimate</button>
      </form>
      <Show result={result} what="arrival estimates" onRetry={reload}>
        {(a) => (
          <div data-testid="arrival-result">
            <Notice>
              Estimates from synthetic settlement history ({a.history_source}); <strong>not a delivery promise</strong>
              {" "}(<code>guaranteed: {String(a.guaranteed)}</code>). {a.calendar_note}
              {" "}Cut-offs use {a.provider_timezone}.
            </Notice>
            <table data-testid="arrival-table">
              <thead><tr><th>Provider</th><th>Status</th><th>Processing from</th><th>Earliest</th><th>Expected</th>
                <th>Latest</th><th>Samples</th><th>Quality</th><th>Notes</th></tr></thead>
              <tbody>
                {a.results.map((r) => (
                  <tr key={r.provider_id} data-provider={r.provider_id}>
                    <td>{r.provider_name}{r.provider_id === a.earliest_expected_provider_id && <span className="tag good">earliest</span>}</td>
                    <td>{r.status}</td>
                    <td>{r.processing_date ?? "—"}</td>
                    <td>{r.earliest_arrival ?? "—"}</td>
                    <td>{r.expected_arrival ?? "—"}</td>
                    <td>{r.latest_arrival ?? "—"}</td>
                    <td>{r.sample_count}</td>
                    <td>{r.data_quality ?? "—"}</td>
                    <td className="small">{[r.error, ...r.warnings].filter(Boolean).join(" ") || r.explanation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Show>
    </section>
  );
}
