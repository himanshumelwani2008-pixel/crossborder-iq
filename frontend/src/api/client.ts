// The one place the frontend talks to the backend. Requests go to
// VITE_CBIQ_API_BASE_URL (default "/api", the local BFF). No secret is ever sent
// from here: the BFF adds the service key server-side for /risk routes.

import { ApiError, errorFromBody } from "./errors";

const DEFAULT_TIMEOUT_MS = 20000;
const RETRYABLE_STATUS = new Set([502, 503, 504]);

export function apiBase(): string {
  const configured = import.meta.env.VITE_CBIQ_API_BASE_URL as string | undefined;
  return (configured && configured.trim()) || "/api";
}

export interface RequestOptions {
  query?: Record<string, string | number | undefined | null>;
  body?: unknown;
  /** Makes a POST safe to retry; the same key is sent on every attempt. */
  idempotencyKey?: string;
  timeoutMs?: number;
  signal?: AbortSignal;
  /** Extra attempts for safe requests (GET, or POST with an idempotency key). */
  retries?: number;
}

export interface ApiReply<T> {
  data: T;
  status: number;
  headers: Headers;
}

type Fetch = typeof fetch;
let fetcher: Fetch = (...args) => fetch(...args);
let sleep = (ms: number) => new Promise<void>((done) => setTimeout(done, ms));

/** For tests only. */
export function setTransport(next: { fetch?: Fetch; sleep?: (ms: number) => Promise<void> }) {
  if (next.fetch) fetcher = next.fetch;
  if (next.sleep) sleep = next.sleep;
}

export function buildUrl(path: string, query?: RequestOptions["query"]): string {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== "") params.set(name, String(value));
  }
  const text = params.toString();
  return `${apiBase().replace(/\/$/, "")}${path}${text ? `?${text}` : ""}`;
}

async function once<T>(method: "GET" | "POST", path: string, options: RequestOptions): Promise<ApiReply<T>> {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, options.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  const abort = () => controller.abort();
  options.signal?.addEventListener("abort", abort);
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
  let response: Response;
  try {
    response = await fetcher(buildUrl(path, options.query), {
      method, headers, signal: controller.signal, credentials: "same-origin",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    if (timedOut) throw new ApiError({ kind: "timeout", message: "No reply before the time limit." });
    if (options.signal?.aborted) throw new ApiError({ kind: "aborted", message: "Cancelled." });
    throw new ApiError({ kind: "network", message: "Network error: is the demo server running?" });
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener("abort", abort);
  }
  const text = await response.text().catch(() => "");
  let parsed: unknown = undefined;
  const isJson = (response.headers.get("content-type") || "").includes("application/json");
  if (text && isJson) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = undefined;
    }
  }
  if (!response.ok) throw errorFromBody(response.status, parsed);
  if (parsed === undefined) {
    throw new ApiError({
      kind: "invalid_response", status: response.status,
      message: "The reply was not JSON.",
    });
  }
  return { data: parsed as T, status: response.status, headers: response.headers };
}

export async function request<T>(method: "GET" | "POST", path: string, options: RequestOptions = {}): Promise<ApiReply<T>> {
  const safe = method === "GET" || Boolean(options.idempotencyKey);
  const retries = safe ? (options.retries ?? 2) : 0;
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await once<T>(method, path, options);
    } catch (problem) {
      const error = problem as ApiError;
      const transient = error.kind === "network" || error.kind === "timeout"
        || (error.kind === "http" && error.status !== null && RETRYABLE_STATUS.has(error.status));
      if (!transient || attempt >= retries) throw error;
      await sleep(300 * 2 ** attempt);
    }
  }
}

/** Checks the fields a screen relies on, so a malformed reply is an error, not a blank. */
export function expectShape<T>(data: unknown, required: string[], what: string): T {
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    throw new ApiError({ kind: "invalid_response", message: `${what}: the reply is not an object.` });
  }
  const missing = required.filter((name) => !(name in data));
  if (missing.length) {
    throw new ApiError({
      kind: "invalid_response",
      message: `${what}: the reply is missing ${missing.join(", ")}.`,
    });
  }
  return data as T;
}

export function newIdempotencyKey(): string {
  return `ui-${crypto.randomUUID()}`;
}
