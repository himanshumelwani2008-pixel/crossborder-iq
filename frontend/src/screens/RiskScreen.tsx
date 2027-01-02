import { useState } from "react";

import { assessPayment, getAssessment, getExplanation, type Assessment } from "../api/endpoints";
import { newIdempotencyKey } from "../api/client";
import { ErrorPanel, Field, Notice, Show } from "../components/common";
import { href, navigate, type Route } from "../lib/router";
import { useAction, useLoad } from "../lib/useAsync";

export function AssessmentView({ a }: { a: Assessment }) {
  const [explanation, reload] = useLoad((signal) => getExplanation(a.assessment_id, signal), a.assessment_id);
  return (
    <div data-testid="assessment">
      <dl className="facts">
        <dt>Assessment</dt><dd><code data-testid="assessment-id">{a.assessment_id}</code> · {new Date(a.assessed_at).toLocaleString()}</dd>
        <dt>Score</dt><dd data-testid="risk-score"><strong>{a.risk_score}</strong> / 100</dd>
        <dt>Level</dt><dd data-testid="risk-level"><span className={`tag level-${a.risk_level}`}>{a.risk_level}</span></dd>
        <dt>Recommendation</dt><dd data-testid="recommendation">{a.recommendation}</dd>
        <dt>Status</dt><dd>{a.assessment_status} · data confidence {a.data_confidence}</dd>
        <dt>Model</dt><dd><code>{a.model_version}</code></dd>
      </dl>
      <h3>Factors</h3>
      {a.risk_factors.length === 0 ? <p className="empty">No risk factors were raised.</p> : (
        <table data-testid="factors">
          <thead><tr><th>Code</th><th>Severity</th><th>Points</th><th>Reason</th><th>Recommended action</th></tr></thead>
          <tbody>{a.risk_factors.map((f, i) => (
            <tr key={`${f.code}-${i}`}><td><code>{f.code}</code></td><td>{f.severity}</td><td>{f.points}</td><td>{f.reason}</td><td>{f.recommended_action}</td></tr>
          ))}</tbody>
        </table>
      )}
      {a.checks_not_run.length > 0 && (<><h4>Checks not run</h4><ul>{a.checks_not_run.map((c, i) => <li key={i}>{c}</li>)}</ul></>)}
      {a.data_quality_warnings.length > 0 && (<><h4>Data warnings</h4><ul>{a.data_quality_warnings.map((c, i) => <li key={i}>{c}</li>)}</ul></>)}
      <h3>Explanation</h3>
      <Show result={explanation} what="explanation" onRetry={reload}>
        {(e) => <p data-testid="explanation" className="explanation">{e.risk_explanation}</p>}
      </Show>
      <p className="muted">A risk score prioritises human review. It is not a fraud finding and does not approve or block a payment.</p>
    </div>
  );
}

export function RiskScreen({ route }: { route: Route }) {
  const paymentId = route.params.get("payment") || "";
  const [draftId, setDraftId] = useState(paymentId);
  const [stage, setStage] = useState<"monitoring" | "pre_payment">("monitoring");
  // Kept until a request succeeds, so a retry after a failure cannot assess twice.
  const [key, setKey] = useState(newIdempotencyKey);
  const [result, run] = useAction(assessPayment);

  return (
    <section>
      <h2>Risk assessment</h2>
      <Notice>Backend B's rule-based review score on synthetic data. Each new assessment is kept in the history.</Notice>
      <form className="form" onSubmit={async (e) => {
        e.preventDefault();
        if (!draftId.trim()) return;
        if (draftId.trim() !== paymentId) navigate("/risk", { payment: draftId.trim() });
        if (await run(draftId.trim(), stage, key)) setKey(newIdempotencyKey());
      }}>
        <Field label="Payment ID"><input name="payment_id" required value={draftId} onChange={(e) => setDraftId(e.target.value)} /></Field>
        <Field label="Stage">
          <select name="stage" value={stage} onChange={(e) => setStage(e.target.value as typeof stage)}>
            <option value="monitoring">monitoring (after sending)</option>
            <option value="pre_payment">pre_payment (before sending)</option>
          </select>
        </Field>
        <button className="primary" type="submit" disabled={result.state === "loading"}>
          {result.state === "loading" ? "Assessing…" : "Run a new assessment"}
        </button>
      </form>
      {result.state === "failed" && <ErrorPanel error={result.error} />}
      {result.state === "done" && (
        <>
          {result.data.replayed && <p className="muted">This was a retry; the saved assessment is shown.</p>}
          <AssessmentView a={result.data.assessment} />
          <p><a href={href("/history", { payment: result.data.assessment.payment_id })}>Assessment history for this payment</a></p>
        </>
      )}
    </section>
  );
}

export function AssessmentScreen({ assessmentId }: { assessmentId: string }) {
  const [result, reload] = useLoad((signal) => getAssessment(assessmentId, signal), assessmentId);
  return (
    <section>
      <h2>Assessment</h2>
      <Show result={result} what="assessment" onRetry={reload}>{(a) => <AssessmentView a={a} />}</Show>
    </section>
  );
}

