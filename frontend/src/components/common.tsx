import type { ReactNode } from "react";

import { ApiError, headline } from "../api/errors";
import type { AsyncState } from "../lib/useAsync";

export function ErrorPanel({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  return (
    <div className="error-panel" role="alert" data-testid="error-panel"
      data-status={error.status ?? ""} data-code={error.code ?? ""} data-kind={error.kind}>
      <strong>{headline(error)}</strong>
      <div className="error-detail">
        {error.status !== null && <span className="tag">HTTP {error.status}</span>}
        {error.code && <span className="tag">{error.code}</span>}
        <span>{error.message}</span>
      </div>
      {error.fields.length > 0 && (
        <ul>{error.fields.map((f, i) => <li key={i}><code>{f.field || "request"}</code>: {f.message}</li>)}</ul>
      )}
      {onRetry && <button type="button" onClick={onRetry}>Try again</button>}
    </div>
  );
}

export function Loading({ what }: { what: string }) {
  return <p className="muted" role="status" aria-live="polite">Loading {what}…</p>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty" data-testid="empty">{children}</p>;
}

/** Renders loading, error, empty and data states for one request. */
export function Show<T>({ result, what, onRetry, isEmpty, empty, children }: {
  result: AsyncState<T>;
  what: string;
  onRetry?: () => void;
  isEmpty?: (data: T) => boolean;
  empty?: ReactNode;
  children: (data: T) => ReactNode;
}) {
  if (result.state === "idle") return null;
  if (result.state === "loading") return <Loading what={what} />;
  if (result.state === "failed") return <ErrorPanel error={result.error} onRetry={onRetry} />;
  if (isEmpty?.(result.data)) return <Empty>{empty ?? `No ${what} found.`}</Empty>;
  return <>{children(result.data)}</>;
}

export function Inr({ value }: { value: string | null | undefined }) {
  if (value === null || value === undefined || value === "") return <span className="muted">—</span>;
  return <span className="money">₹{value}</span>;
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small className="muted">{hint}</small>}
    </label>
  );
}

export function Pager({ total, limit, offset, onChange }: {
  total: number; limit: number; offset: number; onChange: (offset: number) => void;
}) {
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + limit, total);
  return (
    <div className="pager" data-testid="pager">
      <button type="button" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>Previous</button>
      <span>{first}–{last} of {total}</span>
      <button type="button" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>Next</button>
    </div>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return <div className="notice">{children}</div>;
}
