import { afterEach, describe, expect, it, vi } from "vitest";

import { buildUrl, request, setTransport } from "./client";
import { ApiError, errorFromBody, headline } from "./errors";

function json(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });
}

afterEach(() => setTransport({ fetch: (...a) => fetch(...a), sleep: (ms) => new Promise((r) => setTimeout(r, ms)) }));

describe("error envelopes", () => {
  it("reads the main application's {error:{code,message}}", () => {
    const e = errorFromBody(409, { error: { code: "QUOTE_ALREADY_USED", message: "used" } });
    expect([e.status, e.code, e.message, e.envelope]).toEqual([409, "QUOTE_ALREADY_USED", "used", "error"]);
  });
  it("reads Backend B's {detail: text}", () => {
    const e = errorFromBody(404, { detail: "Assessment X not found." });
    expect([e.code, e.message, e.envelope]).toEqual([null, "Assessment X not found.", "problem"]);
  });
  it("reads FastAPI validation lists", () => {
    const e = errorFromBody(422, { detail: [{ loc: ["body", "payment_id"], msg: "too long", type: "x" }] });
    expect(e.envelope).toBe("validation");
    expect(e.fields).toEqual([{ field: "payment_id", message: "too long" }]);
    expect(e.message).toBe("payment_id: too long");
  });
  it("does not guess for an unknown body", () => {
    const e = errorFromBody(500, "<html>");
    expect([e.code, e.message]).toEqual([null, "Request failed (500)"]);
  });
  it.each([400, 401, 403, 404, 409, 422, 502, 503])("has a headline for %i", (status) => {
    expect(headline(errorFromBody(status, undefined))).not.toMatch(/Request failed/);
  });
});

describe("request", () => {
  it("never sends X-Internal-Key and uses the configured base", async () => {
    const seen: RequestInit[] = [];
    setTransport({ fetch: async (_url, init) => { seen.push(init!); return json(200, { ok: true }); } });
    await request("POST", "/risk/assessments", { body: { payment_id: "P" }, idempotencyKey: "k-1" });
    const headers = seen[0]!.headers as Record<string, string>;
    expect(Object.keys(headers).map((h) => h.toLowerCase())).not.toContain("x-internal-key");
    expect(headers["Idempotency-Key"]).toBe("k-1");
    expect(buildUrl("/payments", { limit: 5, status: undefined })).toBe("/api/payments?limit=5");
  });

  it("retries a GET on 503 and succeeds", async () => {
    const replies = [json(503, { error: { code: "DATA_ERROR", message: "x" } }), json(200, { a: 1 })];
    const fetchMock = vi.fn(async () => replies.shift()!);
    setTransport({ fetch: fetchMock, sleep: async () => undefined });
    await expect(request("GET", "/health")).resolves.toMatchObject({ data: { a: 1 } });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("never retries a POST without an idempotency key", async () => {
    const fetchMock = vi.fn(async () => json(503, { error: { code: "X", message: "down" } }));
    setTransport({ fetch: fetchMock, sleep: async () => undefined });
    await expect(request("POST", "/quotes", { body: {} })).rejects.toMatchObject({ status: 503, code: "X" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("retries a keyed POST with the same key", async () => {
    const keys: string[] = [];
    let n = 0;
    setTransport({
      sleep: async () => undefined,
      fetch: async (_u, init) => {
        keys.push((init!.headers as Record<string, string>)["Idempotency-Key"]!);
        n += 1;
        if (n === 1) throw new TypeError("network");
        return json(201, { run_id: "R" }, { "Idempotent-Replayed": "true" });
      },
    });
    const reply = await request("POST", "/reconciliation-runs", { body: {}, idempotencyKey: "same" });
    expect(keys).toEqual(["same", "same"]);
    expect(reply.headers.get("Idempotent-Replayed")).toBe("true");
  });

  it("does not retry 4xx", async () => {
    const fetchMock = vi.fn(async () => json(404, { detail: "missing" }));
    setTransport({ fetch: fetchMock, sleep: async () => undefined });
    await expect(request("GET", "/x")).rejects.toMatchObject({ status: 404, envelope: "problem" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("reports a timeout", async () => {
    setTransport({
      sleep: async () => undefined,
      fetch: (_u, init) => new Promise((_resolve, reject) => {
        init!.signal!.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      }),
    });
    const error = await request("GET", "/slow", { timeoutMs: 10, retries: 0 }).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.kind).toBe("timeout");
  });

  it("treats a non-JSON success as an invalid response", async () => {
    setTransport({ fetch: async () => new Response("<html>", { status: 200, headers: { "content-type": "text/html" } }) });
    await expect(request("GET", "/health")).rejects.toMatchObject({ kind: "invalid_response" });
  });

  it("treats malformed JSON as an invalid response", async () => {
    setTransport({ fetch: async () => new Response("{oops", { status: 200, headers: { "content-type": "application/json" } }) });
    await expect(request("GET", "/health")).rejects.toMatchObject({ kind: "invalid_response" });
  });
});
