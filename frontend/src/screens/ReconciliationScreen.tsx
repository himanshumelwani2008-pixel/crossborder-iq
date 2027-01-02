import { useState } from "react";

import { paymentReconciliation, uploadStatement, type BankTransaction, type ReconciliationResult } from "../api/endpoints";
import { newIdempotencyKey } from "../api/client";
import { ErrorPanel, Field, Inr, Notice, Show } from "../components/common";
import { parseStatement, STATEMENT_COLUMNS } from "../lib/csv";
import { navigate, type Route } from "../lib/router";
import { useAction, useLoad } from "../lib/useAsync";

function Results({ rows, testId }: { rows: ReconciliationResult[]; testId: string }) {
  if (!rows.length) return <p className="empty" data-testid={`${testId}-empty`}>None.</p>;
  return (
    <table data-testid={testId}>
      <thead><tr><th>Bank line</th><th>Result</th><th>Method</th><th>Difference</th><th>Days</th><th>Problems</th><th>Explanation</th></tr></thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={`${r.bank_line_id}-${i}`} data-line={r.bank_line_id ?? ""}>
            <td>{r.bank_line_id ?? "—"}</td><td>{r.result}</td><td>{r.method}</td>
            <td><Inr value={r.amount_difference_inr} /></td><td>{r.days_after_initiation ?? "—"}</td>
            <td>{r.problems.map((p) => <span key={p.code + p.field} className="tag warn" title={p.message}>{p.code}</span>)}</td>
            <td className="small">{r.explanation}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ReconciliationScreen({ route }: { route: Route }) {
  const paymentId = route.params.get("payment") || "";
  const [draftId, setDraftId] = useState(paymentId);
  const [lines, setLines] = useState<BankTransaction[]>([]);
  const [fileProblems, setFileProblems] = useState<string[]>([]);
  // One key per chosen statement: pressing Upload again (a retry) replays the same run.
  const [key, setKey] = useState(newIdempotencyKey);
  const [upload, send] = useAction(uploadStatement);
  const [view, reload] = useLoad(paymentId ? (signal) => paymentReconciliation(paymentId, signal) : null, paymentId);

  const onFile = async (file: File | undefined) => {
    if (!file) return;
    const parsed = parseStatement(await file.text());
    setLines(parsed.transactions);
    setFileProblems(parsed.problems);
    setKey(newIdempotencyKey());
  };

  return (
    <section>
      <h2>Reconciliation</h2>
      <Notice>Rules <code>c-rules-1.1</code> are provisional (amount within the larger of INR 1 or 0.1%, debit 0 to 5 days after initiation).</Notice>
      <h3>Upload a bank statement</h3>
      <p className="muted">CSV with a header row: {STATEMENT_COLUMNS.join(", ")}. Amounts in INR; missing currency means INR.</p>
      <form className="form" onSubmit={async (e) => {
        e.preventDefault();
        if (await send(lines, key)) reload();
      }}>
        <Field label="Statement file"><input name="statement" type="file" accept=".csv,text/csv" onChange={(e) => void onFile(e.target.files?.[0])} /></Field>
        <button className="primary" type="submit" disabled={!lines.length || upload.state === "loading"}>
          {upload.state === "loading" ? "Uploading…" : `Upload ${lines.length} line${lines.length === 1 ? "" : "s"}`}
        </button>
      </form>
      {fileProblems.map((p) => <p key={p} className="bad">{p}</p>)}
      <Show result={upload} what="reconciliation run">
        {({ run, replayed }) => (
          <div data-testid="run-result">
            <p>
              Run <code data-testid="run-id">{run.run_id}</code> {replayed ? "(already saved: this upload was a retry)" : "saved"}.
              {" "}Matched {run.summary.matched ?? 0}, needs review {run.summary.needs_review ?? 0},
              {" "}unmatched bank lines {run.summary.unmatched_bank_transaction ?? 0}.
            </p>
            <Results rows={run.results.filter((r) => r.bank_line_id)} testId="run-results" />
          </div>
        )}
      </Show>

      <h3>Standing position for one payment</h3>
      <form className="form inline" onSubmit={(e) => { e.preventDefault(); navigate("/reconciliation", { payment: draftId.trim() }); }}>
        <Field label="Payment ID"><input name="payment_id" value={draftId} onChange={(e) => setDraftId(e.target.value)} /></Field>
        <button type="submit">Show</button>
      </form>
      {!paymentId && <p className="empty">Enter a payment ID.</p>}
      <Show result={view} what="reconciliation" onRetry={reload}>
        {(v) => v.reconciliation === null ? (
          <p className="empty" data-testid="recon-none">No reconciliation run has included this payment yet.</p>
        ) : (
          <div data-testid="recon-view">
            <p className="muted">From every saved run up to <code>{v.reconciliation.run_id}</code>; statement {v.reconciliation.statement_from ?? "?"} to {v.reconciliation.statement_to ?? "?"}.</p>
            <h4>Confirmed</h4><Results rows={v.reconciliation.confirmed} testId="recon-confirmed" />
            <h4>For review</h4><Results rows={v.reconciliation.candidates} testId="recon-candidates" />
            <h4>Unmatched</h4><Results rows={v.reconciliation.unmatched} testId="recon-unmatched" />
          </div>
        )}
      </Show>
      {upload.state === "failed" && <ErrorPanel error={upload.error} />}
    </section>
  );
}
