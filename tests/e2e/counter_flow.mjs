// End-to-end walk of the "Balcão" page against a running CIVIS app.
//
// Usage (app running on 8601, API keys in .env):
//   PLAYWRIGHT_MODULE=<path to node_modules/playwright> node tests/e2e/counter_flow.mjs [outDir]
//
// Flow: kiosk prints a preferential ticket -> counter calls the next ticket
// (preferential first) -> serve it by chat -> chat opens with the ticket chip.
// Saves a screenshot per step; exits non-zero when a step's marker is missing.

import { createRequire } from "node:module";
import path from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

const BASE_URL = process.env.CIVIS_URL || "http://127.0.0.1:8601/";
const OUT_DIR = process.argv[2] || ".";

async function shot(page, name) {
  const file = path.join(OUT_DIR, `${name}.png`);
  await page.screenshot({ path: file, fullPage: false });
  console.log(`saved ${file}`);
}

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1500, height: 1250 } });
let failed = false;
try {
  await page.goto(`${BASE_URL}counter`, { waitUntil: "networkidle" });
  await page.locator(".civis-panel").waitFor({ timeout: 30_000 });

  await page.getByText("Preferencial", { exact: true }).click();
  await page.locator(".st-key-kiosk_take button").first().click();
  await page.locator(".civis-ticket").waitFor({ timeout: 15_000 });
  await page.waitForTimeout(700);
  await shot(page, "01_ticket_printed");

  await page.locator(".st-key-counter_call_next button").first().click();
  await page.locator(".civis-serving").waitFor({ timeout: 15_000 });
  await page.waitForTimeout(800);
  const called = (await page.locator(".civis-serving-code").first().textContent()).trim();
  const panel = (await page.locator(".civis-panel-code").first().textContent()).trim();
  if (called !== panel) throw new Error(`panel shows ${panel} but counter serves ${called}`);
  if (!called.startsWith("P-")) throw new Error(`expected a preferential ticket first, got ${called}`);
  await shot(page, "02_ticket_called");

  await page.locator(".st-key-counter_serve_chat button").first().click();
  await page.locator(".civis-chat-head").waitFor({ timeout: 30_000 });
  const chip = (await page.locator(".civis-ticket-chip").first().textContent()).trim();
  if (!chip.includes(called)) throw new Error(`chat header chip ${chip} does not carry ${called}`);
  await shot(page, "03_chat_with_ticket");
} catch (error) {
  failed = true;
  console.error("E2E step failed:", error.message);
  await shot(page, "99_failure");
} finally {
  await browser.close();
}
process.exit(failed ? 1 : 0);
