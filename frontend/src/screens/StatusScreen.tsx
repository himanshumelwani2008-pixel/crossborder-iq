import { bffStatus, health } from "../api/endpoints";
import { Show } from "../components/common";
import { useLoad } from "../lib/useAsync";

const MEANINGS: [string, string][] = [
  ["400", "The request was not accepted as sent."],
  ["401", "Risk routes: the demo proxy's service key is missing or wrong. There is no user login."],
  ["403", "The demo proxy refused the request (wrong host or another site's page)."],
  ["404", "The record or route does not exist."],
  ["409", "Conflicts with saved state: quote already used, a status change that is not allowed, or an Idempotency-Key reused with another request."],
  ["422", "Input is not valid. Shown as the backend's message or a per-field list."],
  ["502", "A backend service gave an unusable reply."],
  ["503", "A service or data set is not available (for example pricing not approved for a currency, FX snapshot unreadable, risk routes not configured)."],
  ["504 / timeout", "No reply in time. Safe requests (reads and keyed uploads or assessments) are retried automatically."],
  ["Invalid reply", "The reply was not JSON or lacked fields the screen needs; nothing is guessed."],
];

export function StatusScreen() {
  const [server, reloadServer] = useLoad((signal) => health(signal), "health");
  const [proxy, reloadProxy] = useLoad((signal) => bffStatus(signal), "bff");
  return (
    <section>
      <h2>Service status and error handling</h2>
      <h3>Backend</h3>
      <Show result={server} what="backend status" onRetry={reloadServer}>{(h) => <p>Backend answered: <code>{JSON.stringify(h)}</code></p>}</Show>
      <h3>Demo proxy</h3>
      <Show result={proxy} what="proxy status" onRetry={reloadProxy}>
        {(p) => <p>Risk routes {p.risk_routes_configured ? "configured" : "not configured"}; authentication: <code>{p.authentication}</code>. {p.note}</p>}
      </Show>
      <h3>What errors mean</h3>
      <p className="muted">The backend has two error formats, shown as they arrive: <code>{"{error: {code, message}}"}</code> and <code>{"{detail}"}</code> (risk routes and field validation).</p>
      <table><tbody>{MEANINGS.map(([code, text]) => <tr key={code}><th>{code}</th><td>{text}</td></tr>)}</tbody></table>
    </section>
  );
}
