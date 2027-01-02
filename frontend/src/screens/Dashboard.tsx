import { bffStatus, health, listPayments, pricingStatus } from "../api/endpoints";
import { Inr, Notice, Show } from "../components/common";
import { href } from "../lib/router";
import { useLoad } from "../lib/useAsync";

export function Dashboard() {
  const [server] = useLoad((signal) => health(signal), "health");
  const [proxy] = useLoad((signal) => bffStatus(signal), "bff");
  const [pricing, reloadPricing] = useLoad((signal) => pricingStatus(signal), "pricing");
  const [recent, reloadRecent] = useLoad(
    (signal) => listPayments({ source_generation: "api", limit: 5, offset: 0 }, signal), "recent");

  return (
    <section>
      <h2>Dashboard</h2>
      <Notice>
        Local demo with <strong>synthetic data</strong>. Prices, arrival dates, reconciliation and risk
        results are prototype outputs, not financial advice, and no real money moves.
      </Notice>
      <div className="cards">
        <div className="card">
          <h3>Backend</h3>
          <Show result={server} what="server status">
            {(h) => <p data-testid="backend-status">Reachable: <strong>{h.status}</strong></p>}
          </Show>
        </div>
        <div className="card">
          <h3>Demo proxy</h3>
          <Show result={proxy} what="proxy status">
            {(p) => (
              <p data-testid="risk-config">
                Risk routes: <strong>{p.risk_routes_configured ? "configured" : "not configured"}</strong>.
                {" "}No user login exists; local use only.
              </p>
            )}
          </Show>
        </div>
      </div>

      <h3>Currencies</h3>
      <Show result={pricing} what="pricing status" onRetry={reloadPricing}>
        {(p) => (
          <>
            <p className="muted">
              FX snapshot observed {p.fx_as_of ?? "—"}
              {p.fx_problem && <> · <strong className="bad">{p.fx_problem}</strong></>}. No price is Data-team
              approved (<code>confirmed: {String(p.confirmed)}</code>).
            </p>
            <table data-testid="currency-table">
              <thead><tr><th>Currency</th><th>Quotable now</th><th>Pricing status</th><th>Reason if not</th></tr></thead>
              <tbody>
                {p.currencies.map((c) => (
                  <tr key={c.currency}>
                    <td>{c.currency}</td>
                    <td>{c.quotable ? "yes" : "no"}</td>
                    <td><code>{c.pricing_approval}</code></td>
                    <td>{c.unavailable_code ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </Show>

      <h3>Recent payments created here</h3>
      <Show result={recent} what="payments" onRetry={reloadRecent}
        isEmpty={(page) => page.items.length === 0}
        empty={<>No payments yet. <a href={href("/quotes")}>Compare providers for an invoice</a> to start.</>}>
        {(page) => (
          <table>
            <thead><tr><th>Payment</th><th>Invoice</th><th>Provider</th><th>Status</th><th>Debit</th></tr></thead>
            <tbody>
              {page.items.map((p) => (
                <tr key={p.payment_id}>
                  <td><a href={href(`/payments/${p.payment_id}`)}>{p.payment_id}</a></td>
                  <td>{p.invoice_id}</td><td>{p.provider_name}</td><td>{p.status}</td>
                  <td><Inr value={p.total_debit_inr} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Show>
    </section>
  );
}
