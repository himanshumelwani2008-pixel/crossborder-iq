// Local backend-for-frontend (BFF) for the CrossBorder IQ demo. LOCAL USE ONLY.
//
// The browser calls same-origin /api/...; this Node code forwards the request to
// the FastAPI backend. It is the only place that reads CBIQ_INTERNAL_API_KEY, and
// it adds X-Internal-Key only to /risk/... requests. The key never reaches the
// browser: it is not in any VITE_ variable, not in the bundle, and responses are
// checked so it is never echoed back.
//
// This is not authentication. Anyone who can reach the BFF can use the risk
// routes, so it only listens on a loopback address and checks Host and Origin.
// It must not be exposed publicly without an approved user authentication and
// authorisation design.

import http from "node:http";
import https from "node:https";

export const API_PREFIX = "/api";
const RISK_PREFIX = "/risk/";
const ALLOWED_METHODS = new Set(["GET", "POST"]);
// Only these backend paths are reachable through the BFF.
const ALLOWED_PATHS = [
  /^\/health$/,
  /^\/pricing-status$/,
  /^\/quotes$/,
  /^\/arrival-estimates$/,
  /^\/payments$/,
  /^\/payments\/[^/]+$/,
  /^\/payments\/[^/]+\/status$/,
  /^\/payments\/[^/]+\/reconciliation$/,
  /^\/reconciliation-runs$/,
  /^\/reconciliation-runs\/[^/]+$/,
  /^\/risk\/assessments$/,
  /^\/risk\/assessments\/[^/]+$/,
  /^\/risk\/assessments\/[^/]+\/explanation$/,
  /^\/risk\/(payments|invoices|suppliers)\/[^/]+\/assessments$/,
];
// Request headers the browser may send on. X-Internal-Key, cookies and
// authorization headers are never forwarded.
const FORWARD_REQUEST = ["content-type", "accept", "idempotency-key"];
// Response headers the browser may see.
const FORWARD_RESPONSE = ["content-type", "x-total-count", "idempotent-replayed", "retry-after"];
const MAX_BODY_BYTES = 2 * 1024 * 1024;
const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]", "::1"]);

export function loadConfig(env = process.env) {
  const backend = new URL(env.CBIQ_BACKEND_URL || "http://127.0.0.1:8000");
  if (!["http:", "https:"].includes(backend.protocol)) {
    throw new Error("CBIQ_BACKEND_URL must be an http or https URL");
  }
  const timeoutMs = Number(env.CBIQ_BFF_TIMEOUT_MS || 30000);
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
    throw new Error("CBIQ_BFF_TIMEOUT_MS must be a positive number");
  }
  const key = env.CBIQ_INTERNAL_API_KEY || "";
  return { backend, timeoutMs, key };
}

function hostIsLoopback(value) {
  if (!value) return false;
  let host = value.trim().toLowerCase();
  if (host.startsWith("[")) host = host.slice(0, host.indexOf("]") + 1);
  else host = host.split(":")[0];
  return LOOPBACK.has(host);
}

function send(res, status, code, message) {
  const body = JSON.stringify({ error: { code, message } });
  res.writeHead(status, { "content-type": "application/json", "cache-control": "no-store" });
  res.end(body);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        reject(Object.assign(new Error("too large"), { tooLarge: true }));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => resolve(Buffer.concat(chunks)));
    req.on("error", reject);
  });
}

/** Returns an (req, res, next) handler for /api/... requests. */
export function createProxy(config = loadConfig()) {
  const { backend, timeoutMs, key } = config;
  const client = backend.protocol === "https:" ? https : http;

  return async function proxy(req, res, next) {
    const url = new URL(req.url || "/", "http://local");
    if (url.pathname !== API_PREFIX && !url.pathname.startsWith(API_PREFIX + "/")) {
      if (next) return next();
      return send(res, 404, "NOT_FOUND", "Not found");
    }
    // DNS-rebinding and cross-site protection for a loopback-only service.
    if (!hostIsLoopback(req.headers.host)) {
      return send(res, 403, "BFF_FORBIDDEN_HOST", "The demo proxy only answers loopback hosts.");
    }
    const origin = req.headers.origin;
    if (origin !== undefined) {
      let ok = false;
      try {
        const parsed = new URL(origin);
        ok = parsed.host === req.headers.host && hostIsLoopback(parsed.host);
      } catch {
        ok = false;
      }
      if (!ok) return send(res, 403, "BFF_FORBIDDEN_ORIGIN", "Cross-origin requests are refused.");
    }
    const method = (req.method || "GET").toUpperCase();
    if (!ALLOWED_METHODS.has(method)) {
      return send(res, 405, "BFF_METHOD_NOT_ALLOWED", `${method} is not allowed.`);
    }
    const path = url.pathname.slice(API_PREFIX.length) || "/";
    if (!ALLOWED_PATHS.some((pattern) => pattern.test(path))) {
      return send(res, 404, "BFF_ROUTE_NOT_ALLOWED", "This backend path is not available here.");
    }
    const isRisk = path.startsWith(RISK_PREFIX);
    if (isRisk && !key) {
      return send(res, 503, "BFF_NOT_CONFIGURED",
        "The demo proxy has no CBIQ_INTERNAL_API_KEY, so risk routes are unavailable.");
    }

    let body;
    try {
      body = method === "POST" ? await readBody(req) : undefined;
    } catch (problem) {
      if (problem && problem.tooLarge) return send(res, 413, "BFF_BODY_TOO_LARGE", "Request body too large.");
      return send(res, 400, "BFF_BAD_REQUEST", "The request body could not be read.");
    }

    const headers = {};
    for (const name of FORWARD_REQUEST) {
      const value = req.headers[name];
      if (typeof value === "string") headers[name] = value;
    }
    if (isRisk) headers["x-internal-key"] = key;
    if (body) headers["content-length"] = String(body.length);

    const target = new URL(backend.pathname.replace(/\/$/, "") + path + url.search, backend);
    const upstream = client.request(target, { method, headers, timeout: timeoutMs }, (reply) => {
      const chunks = [];
      reply.on("data", (chunk) => chunks.push(chunk));
      reply.on("end", () => {
        const payload = Buffer.concat(chunks);
        if (key && payload.includes(key)) {
          // Defence in depth: never let the server key reach the browser.
          return send(res, 502, "BFF_UNSAFE_RESPONSE", "The backend reply was withheld.");
        }
        const out = { "cache-control": "no-store" };
        for (const name of FORWARD_RESPONSE) {
          const value = reply.headers[name];
          if (value !== undefined) out[name] = value;
        }
        res.writeHead(reply.statusCode || 502, out);
        res.end(payload);
      });
      reply.on("error", () => send(res, 502, "BFF_UPSTREAM_ERROR", "The backend reply was cut off."));
    });
    upstream.on("timeout", () => {
      upstream.destroy(Object.assign(new Error("timeout"), { timedOut: true }));
    });
    upstream.on("error", (problem) => {
      if (res.headersSent) return;
      if (problem && problem.timedOut) {
        return send(res, 504, "BFF_UPSTREAM_TIMEOUT", "The backend did not answer in time.");
      }
      return send(res, 502, "BFF_UPSTREAM_UNAVAILABLE", "The backend is not reachable.");
    });
    if (body) upstream.end(body);
    else upstream.end();
  };
}

/** The BFF's own status, without the key: whether the risk routes can be used. */
export function statusHandler(config) {
  return function status(req, res, next) {
    if ((req.url || "").split("?")[0] !== "/bff/status") return next ? next() : undefined;
    res.writeHead(200, { "content-type": "application/json", "cache-control": "no-store" });
    res.end(JSON.stringify({
      risk_routes_configured: Boolean(config.key),
      authentication: "none",
      note: "Local demo proxy. Not production-secure; do not expose it publicly.",
    }));
  };
}
