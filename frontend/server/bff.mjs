// Standalone local server: serves the built frontend (dist/) and the /api proxy.
// Usage: CBIQ_INTERNAL_API_KEY=... CBIQ_BACKEND_URL=http://127.0.0.1:8000 node server/bff.mjs
import { createReadStream, existsSync, statSync } from "node:fs";
import http from "node:http";
import { extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { createProxy, loadConfig, statusHandler } from "./proxy.mjs";

const here = fileURLToPath(new URL(".", import.meta.url));
const dist = resolve(here, "..", "dist");
const host = process.env.CBIQ_BFF_HOST || "127.0.0.1";
const port = Number(process.env.CBIQ_BFF_PORT || 4173);
if (!["127.0.0.1", "localhost", "::1"].includes(host)) {
  console.error("Refusing to listen on a non-loopback address: the demo proxy has no authentication.");
  process.exit(2);
}
if (!existsSync(join(dist, "index.html"))) {
  console.error("dist/index.html is missing: run `npm run build` first.");
  process.exit(2);
}
const config = loadConfig();
const proxy = createProxy(config);
const status = statusHandler(config);
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".json": "application/json", ".ico": "image/x-icon" };

function serveStatic(req, res) {
  const path = decodeURIComponent(new URL(req.url || "/", "http://local").pathname);
  let file = normalize(join(dist, path));
  if (!file.startsWith(dist)) { res.writeHead(403); return res.end(); }
  if (!existsSync(file) || statSync(file).isDirectory()) file = join(dist, "index.html");
  if (file.endsWith(".map")) { res.writeHead(404); return res.end(); }  // no source maps served
  res.writeHead(200, {
    "content-type": TYPES[extname(file)] || "application/octet-stream",
    "x-content-type-options": "nosniff",
    "content-security-policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
  });
  createReadStream(file).pipe(res);
}

http.createServer((req, res) => {
  status(req, res, () => proxy(req, res, () => serveStatic(req, res)));
}).listen(port, host, () => {
  console.log(`CrossBorder IQ demo on http://${host}:${port} (backend ${config.backend.origin}; ` +
    `risk routes ${config.key ? "configured" : "NOT configured"}). Local use only.`);
});
