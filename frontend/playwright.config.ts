// Browser tests against REAL servers: the FastAPI backend (risk routes mounted),
// the built frontend behind the local BFF, a BFF pointed at a stopped backend
// (real 502) and a BFF with a wrong service key (real 401). Synthetic data only.
import { randomBytes } from "node:crypto";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { defineConfig } from "@playwright/test";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const data = process.env.CBIQ_DEMO_DATA || join(root, "local-data", "unofficial-8e11df9");
process.env.CBIQ_E2E_KEY ||= randomBytes(24).toString("base64url");
process.env.CBIQ_E2E_STATE ||= mkdtempSync(join(tmpdir(), "cbiq-e2e-"));
const key = process.env.CBIQ_E2E_KEY;
const state = process.env.CBIQ_E2E_STATE;
const python = process.env.PYTHON || "python3";
const BACKEND = 8100;

const backendEnv = {
  ...process.env as Record<string, string>,
  CBIQ_INTERNAL_API_KEY: key,
  CBIQ_RISK_ROUTES: "mounted",
  CBIQ_DATA_DIR: join(data, "10_priority3_synthetic_data"),
  CBIQ_DATA_PREFIX: "priority3_",
  CBIQ_PRIORITY3_DIR: join(data, "10_priority3_synthetic_data"),
  CBIQ_FX_RATES_FILE: join(data, "12_live_data", "fx_latest.json"),
  CBIQ_ARRIVAL_HISTORY_FILE: join(data, "07_synthetic_demo_data", "payments.csv"),
  CBIQ_DB_PATH: join(state, "crossborder.db"),
  CBIQ_RISK_DB_PATH: join(state, "risk.db"),
  CBIQ_CORS_ORIGINS: "",
};

function bff(port: number, env: Record<string, string>) {
  return {
    command: "node server/bff.mjs",
    url: `http://127.0.0.1:${port}/bff/status`,
    reuseExistingServer: false,
    env: { PATH: process.env.PATH ?? "", CBIQ_BFF_PORT: String(port), CBIQ_BFF_TIMEOUT_MS: "8000", ...env },
  };
}

export default defineConfig({
  testDir: "e2e",
  workers: 1,
  timeout: 60_000,
  reporter: [["list"]],
  use: { baseURL: "http://127.0.0.1:4180", trace: "off" },
  webServer: [
    {
      command: `${python} -m uvicorn app.main:app --host 127.0.0.1 --port ${BACKEND}`,
      cwd: root,
      url: `http://127.0.0.1:${BACKEND}/health`,
      env: backendEnv,
      reuseExistingServer: false,
    },
    bff(4180, { CBIQ_BACKEND_URL: `http://127.0.0.1:${BACKEND}`, CBIQ_INTERNAL_API_KEY: key }),
    bff(4181, { CBIQ_BACKEND_URL: "http://127.0.0.1:9", CBIQ_INTERNAL_API_KEY: key }),
    bff(4182, { CBIQ_BACKEND_URL: `http://127.0.0.1:${BACKEND}`, CBIQ_INTERNAL_API_KEY: "wrong-key" }),
  ],
});
