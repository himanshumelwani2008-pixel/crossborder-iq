// @vitest-environment node
import http from "node:http";

import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { createProxy, loadConfig, statusHandler } from "./proxy.mjs";

const KEY = "test-only-key-9f3a";
let backend, backendUrl, seen = [];

function listen(server) {
  return new Promise((done) => server.listen(0, "127.0.0.1", () => done(server.address().port)));
}

function start(env) {
  const config = loadConfig({ CBIQ_BACKEND_URL: backendUrl, CBIQ_BFF_TIMEOUT_MS: "300", ...env });
  const proxy = createProxy(config);
  const status = statusHandler(config);
  const server = http.createServer((req, res) => status(req, res, () => proxy(req, res)));
  return listen(server).then((port) => ({ server, port }));
}

function call(port, path, { method = "GET", headers = {}, body } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: "127.0.0.1", port, path, method, headers: { host: `127.0.0.1:${port}`, ...headers } }, (res) => {
      let text = "";
      res.on("data", (c) => { text += c; });
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, text, json: () => JSON.parse(text) }));
    });
    req.on("error", reject);
    if (body) req.end(body); else req.end();
  });
}

beforeAll(async () => {
  backend = http.createServer((req, res) => {
    let body = "";
    req.on("data", (c) => { body += c; });
    req.on("end", () => {
      seen.push({ url: req.url, method: req.method, headers: req.headers, body });
      if (req.url === "/slow") return; // never answers
      if (req.url.startsWith("/risk/assessments/ECHO")) {
        res.writeHead(200, { "content-type": "application/json" });
        return res.end(JSON.stringify({ leaked: req.headers["x-internal-key"] }));
      }
      res.writeHead(200, { "content-type": "application/json", "x-total-count": "3", "set-cookie": "a=b", "x-internal-key": "nope" });
      res.end(JSON.stringify({ ok: true }));
    });
  });
  backendUrl = `http://127.0.0.1:${await listen(backend)}`;
});
afterAll(() => backend.close());

describe("local BFF", () => {
  it("adds the key only to /risk routes and drops anything the browser sends", async () => {
    const { server, port } = await start({ CBIQ_INTERNAL_API_KEY: KEY });
    seen = [];
    await call(port, "/api/payments?limit=5", { headers: { "x-internal-key": "from-browser", cookie: "s=1", authorization: "Bearer x" } });
    await call(port, "/api/risk/assessments", { method: "POST", headers: { "content-type": "application/json", "idempotency-key": "k1", "x-internal-key": "from-browser" }, body: "{}" });
    server.close();
    expect(seen[0].url).toBe("/payments?limit=5");
    expect(seen[0].headers["x-internal-key"]).toBeUndefined();
    expect(seen[0].headers.cookie).toBeUndefined();
    expect(seen[0].headers.authorization).toBeUndefined();
    expect(seen[1].headers["x-internal-key"]).toBe(KEY);
    expect(seen[1].headers["idempotency-key"]).toBe("k1");
    expect(seen[1].body).toBe("{}");
  });

  it("forwards only safe response headers", async () => {
    const { server, port } = await start({ CBIQ_INTERNAL_API_KEY: KEY });
    const reply = await call(port, "/api/health");
    server.close();
    expect(reply.headers["x-total-count"]).toBe("3");
    expect(reply.headers["set-cookie"]).toBeUndefined();
    expect(reply.headers["x-internal-key"]).toBeUndefined();
  });

  it("withholds a reply that contains the key", async () => {
    const { server, port } = await start({ CBIQ_INTERNAL_API_KEY: KEY });
    const reply = await call(port, "/api/risk/assessments/ECHO");
    server.close();
    expect(reply.status).toBe(502);
    expect(reply.text).not.toContain(KEY);
    expect(reply.json().error.code).toBe("BFF_UNSAFE_RESPONSE");
  });

  it("refuses risk routes without a configured key, and reports only a boolean", async () => {
    const { server, port } = await start({ CBIQ_INTERNAL_API_KEY: "" });
    const risk = await call(port, "/api/risk/assessments", { method: "POST", body: "{}" });
    const status = await call(port, "/bff/status");
    server.close();
    expect([risk.status, risk.json().error.code]).toEqual([503, "BFF_NOT_CONFIGURED"]);
    expect(status.json().risk_routes_configured).toBe(false);
  });

  it("never reveals the key in its status", async () => {
    const { server, port } = await start({ CBIQ_INTERNAL_API_KEY: KEY });
    const status = await call(port, "/bff/status");
    server.close();
    expect(status.text).not.toContain(KEY);
    expect(status.json().risk_routes_configured).toBe(true);
  });

  it.each([
    ["/api/docs", "GET", 404, "BFF_ROUTE_NOT_ALLOWED"],
    ["/api/openapi.json", "GET", 404, "BFF_ROUTE_NOT_ALLOWED"],
    ["/api/payments/P1", "DELETE", 405, "BFF_METHOD_NOT_ALLOWED"],
    ["/api/../payments", "GET", 404, "NOT_FOUND"],  // normalised outside /api: not forwarded
  ])("refuses %s %s", async (path, method, status, code) => {
    const { server, port } = await start({ CBIQ_INTERNAL_API_KEY: KEY });
    const reply = await call(port, path, { method });
    server.close();
    expect([reply.status, reply.json().error.code]).toEqual([status, code]);
  });

  it("refuses other hosts (DNS rebinding) and other origins", async () => {
    const { server, port } = await start({ CBIQ_INTERNAL_API_KEY: KEY });
    const host = await call(port, "/api/health", { headers: { host: "evil.example:80" } });
    const origin = await call(port, "/api/risk/assessments", { method: "POST", body: "{}", headers: { origin: "http://evil.example" } });
    const same = await call(port, "/api/health", { headers: { origin: `http://127.0.0.1:${port}` } });
    server.close();
    expect(host.json().error.code).toBe("BFF_FORBIDDEN_HOST");
    expect(origin.json().error.code).toBe("BFF_FORBIDDEN_ORIGIN");
    expect(same.status).toBe(200);
  });

  it("maps a backend that is down to 502 and a silent one to 504", async () => {
    const down = await start({ CBIQ_BACKEND_URL: "http://127.0.0.1:1" });
    const a = await call(down.port, "/api/health");
    down.server.close();
    expect([a.status, a.json().error.code]).toEqual([502, "BFF_UPSTREAM_UNAVAILABLE"]);

    const silent = http.createServer(() => {});  // accepts, never answers
    const silentUrl = `http://127.0.0.1:${await listen(silent)}`;
    const slow = await start({ CBIQ_BACKEND_URL: silentUrl, CBIQ_BFF_TIMEOUT_MS: "200" });
    const b = await call(slow.port, "/api/health");
    slow.server.close();
    silent.closeAllConnections();
    silent.close();
    expect([b.status, b.json().error.code]).toEqual([504, "BFF_UPSTREAM_TIMEOUT"]);
  });

  it("rejects bad configuration", () => {
    expect(() => loadConfig({ CBIQ_BACKEND_URL: "ftp://x" })).toThrow();
    expect(() => loadConfig({ CBIQ_BFF_TIMEOUT_MS: "-1" })).toThrow();
  });
});
