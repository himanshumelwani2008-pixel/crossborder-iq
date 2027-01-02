import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test, type Page, type Request } from "@playwright/test";

const KEY = process.env.CBIQ_E2E_KEY!;

/** Records every browser request and reply, to prove the key never crosses. */
function watch(page: Page) {
  const requests: Request[] = [];
  const bodies: string[] = [];
  page.on("request", (r) => requests.push(r));
  page.on("response", async (r) => {
    try { bodies.push(await r.text()); } catch { /* redirects have no body */ }
  });
  return { requests, bodies };
}

function todayIst(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}

async function quoteAndPay(page: Page, invoiceId: string, provider = "PROV_A") {
  await page.goto("/#/quotes");
  await page.getByLabel("Invoice ID").fill(invoiceId);
  await page.getByLabel("Invoice amount").fill("1000.00");
  await page.locator('select[name="currency"]').selectOption("USD");
  await page.getByRole("button", { name: "Compare providers" }).click();
  await expect(page.getByTestId("quote-table").locator("tbody tr")).toHaveCount(4);
  await page.locator(`tr[data-provider="${provider}"]`).getByRole("button").click();
  await expect(page.getByRole("heading", { name: "Create a payment" })).toBeVisible();
  await page.getByLabel("Supplier ID").fill("SUP-E2E-1");
  await page.getByLabel("Supplier name").fill("Invented Supplier");
  await page.getByRole("button", { name: "Create payment" }).click();
  await expect(page.getByTestId("payment-status")).toHaveText("CREATED");
  return decodeURIComponent(new URL(page.url()).hash.replace("#/payments/", ""));
}

test("invoice → quotes → arrival → payment → status → statement → reconciliation → risk → explanation → history", async ({ page }) => {
  const seen = watch(page);

  await page.goto("/");
  await expect(page.getByTestId("backend-status")).toContainText("ok");
  await expect(page.getByTestId("risk-config")).toContainText("configured");
  await expect(page.getByTestId("currency-table")).toContainText("PRICING_NOT_APPROVED");

  // Quotes for a new invoice: four providers, ranked, cheapest marked.
  await page.goto("/#/quotes");
  await page.getByLabel("Invoice ID").fill("INV-E2E-1");
  await page.getByLabel("Invoice amount").fill("1000.00");
  await page.getByRole("button", { name: "Compare providers" }).click();
  const rows = page.getByTestId("quote-table").locator("tbody tr");
  await expect(rows).toHaveCount(4);
  await expect(rows.first()).toContainText("cheapest");
  await expect(page.getByTestId("quote-result")).toContainText("not checked");

  // Arrival estimates for the same currency, from the synthetic history.
  await page.getByRole("link", { name: /Estimate arrival dates for USD/ }).click();
  await expect(page.getByTestId("arrival-table").locator("tbody tr")).toHaveCount(4);
  await expect(page.getByTestId("arrival-result")).toContainText("not a delivery promise");
  await page.goBack();

  // Payment from the chosen quote, then tracked through a status change.
  await page.getByLabel("Invoice ID").fill("INV-E2E-1");
  await page.getByLabel("Invoice amount").fill("1000.00");
  await page.getByRole("button", { name: "Compare providers" }).click();
  await page.locator('tr[data-provider="PROV_A"]').getByRole("button").click();
  await page.getByLabel("Supplier ID").fill("SUP-E2E-1");
  await page.getByLabel("Supplier name").fill("Invented Supplier");
  await page.getByRole("button", { name: "Create payment" }).click();
  await expect(page.getByTestId("payment-status")).toHaveText("CREATED");
  const paymentId = decodeURIComponent(new URL(page.url()).hash.replace("#/payments/", ""));
  await page.getByRole("button", { name: "Mark INITIATED" }).click();
  await expect(page.getByTestId("payment-status")).toHaveText("INITIATED");
  await expect(page.getByTestId("status-history").locator("li")).toHaveCount(2);
  const reference = (await page.getByTestId("payment-reference").innerText()).trim();
  const debit = (await page.getByTestId("total-debit").locator(".money").innerText()).replace("₹", "").trim();

  // A bank statement with this payment's debit, uploaded as a CSV file.
  await page.getByTestId("payment-detail").getByRole("link", { name: "Reconciliation" }).click();
  const csv = `bank_line_id,value_date,debit_inr,reference,description\nL1,${todayIst()},${debit},${reference},OUTWARD REMITTANCE Invented Supplier\n`;
  await page.getByLabel("Statement file").setInputFiles({ name: "statement.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await page.getByRole("button", { name: "Upload 1 line" }).click();
  await expect(page.getByTestId("run-result")).toContainText("Matched 1");
  const runId = await page.getByTestId("run-id").innerText();
  await expect(page.getByTestId("recon-confirmed")).toContainText("L1");
  await expect(page.getByTestId("recon-candidates-empty")).toBeVisible();
  // Pressing Upload again is a retry with the same Idempotency-Key: the saved run comes back.
  await page.getByRole("button", { name: "Upload 1 line" }).click();
  await expect(page.getByTestId("run-result")).toContainText("already saved");
  await expect(page.getByTestId("run-id")).toHaveText(runId);

  // Risk assessment and its explanation.
  await page.goto(`/#/risk?payment=${paymentId}`);
  await page.getByRole("button", { name: "Run a new assessment" }).click();
  await expect(page.getByTestId("risk-score")).toBeVisible();
  await expect(page.getByTestId("risk-level")).toHaveText(/LOW|MEDIUM|HIGH|CRITICAL/);
  await expect(page.getByTestId("explanation")).toContainText("Risk score");
  // An intentional second assessment is a new record.
  await page.getByRole("button", { name: "Run a new assessment" }).click();
  await expect(page.getByTestId("assessment-id")).toBeVisible();

  // History, from the durable store, paged with X-Total-Count.
  await page.getByRole("link", { name: "Assessment history for this payment" }).click();
  await expect(page.getByTestId("assessment-history").locator("tbody tr")).toHaveCount(2);
  await expect(page.getByTestId("pager").first()).toContainText("1–2 of 2");
  await expect(page.getByTestId("payment-history")).toContainText(paymentId);

  // The service key never reached the browser, in either direction.
  for (const r of seen.requests) {
    expect(Object.keys(await r.allHeaders()).map((h) => h.toLowerCase())).not.toContain("x-internal-key");
    expect(r.url()).not.toContain(KEY);
    expect(r.postData() ?? "").not.toContain(KEY);
  }
  for (const body of seen.bodies) expect(body).not.toContain(KEY);
  expect(seen.requests.some((r) => r.url().includes("/api/risk/assessments"))).toBe(true);
});

test("the built bundle holds no key and no source maps", async () => {
  const dist = resolve(dirname(fileURLToPath(import.meta.url)), "..", "dist");
  const files = readdirSync(join(dist, "assets"));
  expect(files.some((f) => f.endsWith(".map"))).toBe(false);
  for (const f of files) {
    const text = readFileSync(join(dist, "assets", f), "utf8");
    expect(text).not.toContain(KEY);
    expect(text).not.toContain("CBIQ_INTERNAL_API_KEY");
  }
});

test.describe("failures are shown, not hidden", () => {
  test("503 pricing not approved and 422 invalid amount", async ({ page }) => {
    await page.goto("/#/quotes");
    await page.getByLabel("Invoice ID").fill("INV-E2E-F1");
    await page.getByLabel("Invoice amount").fill("100");
    await page.locator('select[name="currency"]').selectOption("GBP");
    await page.getByRole("button", { name: "Compare providers" }).click();
    const panel = page.getByTestId("error-panel");
    await expect(panel).toHaveAttribute("data-status", "503");
    await expect(panel).toHaveAttribute("data-code", "PRICING_NOT_APPROVED");
    await page.locator('select[name="currency"]').selectOption("USD");
    await page.getByLabel("Invoice amount").fill("abc");
    await page.getByRole("button", { name: "Compare providers" }).click();
    await expect(panel).toHaveAttribute("data-status", "422");
    await expect(panel).toHaveAttribute("data-code", "INVALID_REQUEST");
  });

  test("EUR has no rate in this snapshot: 503 FX_RATE_UNAVAILABLE, nothing substituted", async ({ page }) => {
    await page.goto("/#/quotes");
    await page.getByLabel("Invoice ID").fill("INV-E2E-F2");
    await page.getByLabel("Invoice amount").fill("100");
    await page.locator('select[name="currency"]').selectOption("EUR");
    await page.getByRole("button", { name: "Compare providers" }).click();
    await expect(page.getByTestId("error-panel")).toHaveAttribute("data-code", "FX_RATE_UNAVAILABLE");
    await expect(page.getByTestId("quote-table")).toHaveCount(0);
  });

  test("404 in both error formats", async ({ page }) => {
    await page.goto("/#/payments/PAY-DOES-NOT-EXIST");
    await expect(page.getByTestId("error-panel")).toHaveAttribute("data-status", "404");
    await expect(page.getByTestId("error-panel")).toHaveAttribute("data-code", "NOT_FOUND");
    await page.goto("/#/risk?payment=PAY-DOES-NOT-EXIST");
    await page.getByRole("button", { name: "Run a new assessment" }).click();
    const panel = page.getByTestId("error-panel");
    await expect(panel).toHaveAttribute("data-status", "404");
    await expect(panel).toHaveAttribute("data-code", "");
    await expect(panel).toContainText("was not found");
  });

  test("422 reason required, 409 duplicate payment and 409 quote already used", async ({ page }) => {
    const paymentId = await quoteAndPay(page, "INV-E2E-F3");
    const used = await page.evaluate(async (id) => {
      const payment = await (await fetch(`/api/payments/${id}`)).json();
      const fresh = await (await fetch("/api/quotes", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ invoice_id: "INV-E2E-F3", amount: "1000.00", currency: "USD" }) })).json();
      return { quoteId: payment.quote_id, fresh };
    }, paymentId);
    await page.goto("/#/payments/" + paymentId);
    await page.getByRole("button", { name: "Mark FAILED" }).click();
    await expect(page.getByTestId("error-panel")).toHaveAttribute("data-status", "422");
    await expect(page.getByTestId("error-panel")).toHaveAttribute("data-code", "REASON_REQUIRED");
    await expect(page.getByTestId("payment-status")).toHaveText("CREATED");

    // A new quote for an invoice that already has a live payment.
    await page.evaluate((q) => sessionStorage.setItem("cbiq.selected", JSON.stringify({ quote: q, providerId: "PROV_A" })), used.fresh);
    await page.goto("/#/payments/new");
    await page.getByLabel("Supplier ID").fill("SUP-E2E-1");
    await page.getByLabel("Supplier name").fill("Invented Supplier");
    await page.getByRole("button", { name: "Create payment" }).click();
    const panel = page.getByTestId("error-panel");
    await expect(panel).toHaveAttribute("data-status", "409");
    await expect(panel).toHaveAttribute("data-code", "DUPLICATE_PAYMENT");

    // The quote already used by the first payment, for another invoice's flow.
    const reused = await page.evaluate(async (id) => {
      const payment = await (await fetch(`/api/payments/${id}`)).json();
      const r = await fetch("/api/payments", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ quote_id: payment.quote_id, quote_digest: "0".repeat(64), invoice_id: payment.invoice_id,
          supplier_id: "SUP-E2E-1", supplier_name: "Invented Supplier", amount: payment.amount, currency: payment.currency,
          provider_id: payment.provider_id }) });
      return { status: r.status, body: await r.json() };
    }, paymentId);
    expect(reused.status).toBe(409);
    expect(typeof reused.body.error.code).toBe("string");
  });

  test("409 when an upload key is reused for another statement", async ({ request }) => {
    const body = (line: string) => ({ payment_source: "api", transactions: [{ bank_line_id: line, value_date: todayIst(), debit_inr: "1.00", reference: "NONE" }] });
    const first = await request.post("/api/reconciliation-runs", { data: body("A"), headers: { "Idempotency-Key": "e2e-reuse" } });
    expect(first.status()).toBe(201);
    const again = await request.post("/api/reconciliation-runs", { data: body("B"), headers: { "Idempotency-Key": "e2e-reuse" } });
    expect(again.status()).toBe(409);
    expect((await again.json()).error.code).toBe("IDEMPOTENCY_KEY_REUSED");
  });

  test("403 from the proxy for another site's page", async ({ request }) => {
    const reply = await request.post("/api/risk/assessments", { data: { payment_id: "P3PAY000001" }, headers: { Origin: "http://evil.example" } });
    expect(reply.status()).toBe(403);
    expect((await reply.json()).error.code).toBe("BFF_FORBIDDEN_ORIGIN");
  });

  test("502 when the backend is down (real stopped upstream)", async ({ page }) => {
    await page.goto("http://127.0.0.1:4181/#/");
    const panel = page.getByTestId("error-panel").first();
    await expect(panel).toHaveAttribute("data-status", "502");
    await expect(panel).toHaveAttribute("data-code", "BFF_UPSTREAM_UNAVAILABLE");
  });

  test("401 when the proxy's service key is wrong", async ({ page }) => {
    await page.goto("http://127.0.0.1:4182/#/risk?payment=P3PAY000001");
    await page.getByRole("button", { name: "Run a new assessment" }).click();
    const panel = page.getByTestId("error-panel");
    await expect(panel).toHaveAttribute("data-status", "401");
    await expect(panel).toContainText("X-Internal-Key");
  });

  test("timeout, 503 and an invalid reply, simulated in the browser", async ({ page }) => {
    await page.route("**/api/pricing-status", (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<html>" }));
    await page.route("**/api/payments?*", (route) => route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ error: { code: "DATA_ERROR", message: "Priority 3 files unreadable" } }) }));
    await page.route("**/api/health", () => { /* never answered: the client times out */ });
    await page.goto("/");
    await expect(page.locator('[data-testid="error-panel"][data-kind="invalid_response"]')).toBeVisible();
    await expect(page.locator('[data-testid="error-panel"][data-code="DATA_ERROR"]')).toBeVisible();
    await expect(page.locator('[data-testid="error-panel"][data-kind="timeout"]')).toBeVisible({ timeout: 20_000 });
  });

  test("empty states, not invented rows", async ({ page }) => {
    await page.goto("/#/history?scope=suppliers&id=SUP-NOBODY");
    await expect(page.getByText("No assessments recorded for this ID.")).toBeVisible();
    await page.goto("/#/reconciliation?payment=P3PAY000001");
    await expect(page.getByTestId("recon-none")).toBeVisible();
  });
});
