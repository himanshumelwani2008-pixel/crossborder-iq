import { Dashboard } from "./screens/Dashboard";
import { ArrivalScreen } from "./screens/ArrivalScreen";
import { HistoryScreen } from "./screens/HistoryScreen";
import { CreatePaymentScreen, PaymentDetailScreen } from "./screens/PaymentScreens";
import { QuoteScreen } from "./screens/QuoteScreen";
import { ReconciliationScreen } from "./screens/ReconciliationScreen";
import { AssessmentScreen, RiskScreen } from "./screens/RiskScreen";
import { StatusScreen } from "./screens/StatusScreen";
import { href, useRoute, type Route } from "./lib/router";

const NAV: [string, string][] = [
  ["/", "Dashboard"], ["/quotes", "Compare quotes"], ["/arrivals", "Arrival"], ["/payments/new", "Payment"],
  ["/reconciliation", "Reconciliation"], ["/risk", "Risk"], ["/history", "History"], ["/status", "Status & errors"],
];

function Screen({ route }: { route: Route }) {
  const path = route.path;
  if (path === "/") return <Dashboard />;
  if (path === "/quotes") return <QuoteScreen />;
  if (path === "/arrivals") return <ArrivalScreen route={route} />;
  if (path === "/payments/new") return <CreatePaymentScreen />;
  const payment = path.match(/^\/payments\/([^/]+)$/);
  if (payment?.[1]) return <PaymentDetailScreen key={payment[1]} paymentId={decodeURIComponent(payment[1])} />;
  if (path === "/reconciliation") return <ReconciliationScreen key={route.params.get("payment") ?? ""} route={route} />;
  if (path === "/risk") return <RiskScreen route={route} />;
  const assessment = path.match(/^\/risk\/assessments\/([^/]+)$/);
  if (assessment?.[1]) return <AssessmentScreen assessmentId={decodeURIComponent(assessment[1])} />;
  if (path === "/history") return <HistoryScreen route={route} />;
  if (path === "/status") return <StatusScreen />;
  return <p className="empty">This page does not exist. <a href={href("/")}>Go to the dashboard</a>.</p>;
}

export default function App() {
  const route = useRoute();
  const active = (target: string) =>
    target === "/" ? route.path === "/" : route.path === target || route.path.startsWith(`${target}/`);
  return (
    <>
      <header className="top">
        <div>
          <div className="brand">CrossBorder IQ</div>
          <div className="muted">Local demo · synthetic data · no login</div>
        </div>
      </header>
      <nav className="tabs" aria-label="Screens">
        {NAV.map(([target, label]) => (
          <a key={target} href={href(target)} aria-current={active(target) ? "page" : undefined}>{label}</a>
        ))}
      </nav>
      <main><Screen route={route} /></main>
    </>
  );
}
