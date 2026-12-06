// End-to-end walk of the voice booth with a fake microphone (real STT/LLM/TTS).
//
// Usage (voice gateway on 8602, API keys in .env):
//   PLAYWRIGHT_MODULE=<path to node_modules/playwright> \
//     node tests/e2e/voice_flow.mjs <clerk.wav> [outDir]
// clerk.wav: 16-bit PCM WAV of a clerk talking, padded with silence; Chrome
// loops it as the microphone. The booth must transcribe it, the persona must
// answer with audio, react out loud to the issued certificate, say goodbye
// when the service is ended and the booth must evaluate on its own. Costs a few cents.

import { createRequire } from "node:module";
import path from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

const VOICE_URL = process.env.CIVIS_VOICE_URL || "http://127.0.0.1:8602";
const SCENARIO_ID = "certificate_duplicate_confused_v1";
const FAKE_MIC_WAV = process.argv[2];
const OUT_DIR = process.argv[3] || ".";
const TURN_TIMEOUT_MS = 90_000;
const JUDGE_TIMEOUT_MS = 180_000;

if (!FAKE_MIC_WAV) {
  console.error("usage: node tests/e2e/voice_flow.mjs <clerk.wav> [outDir]");
  process.exit(2);
}

async function shot(page, name) {
  const file = path.join(OUT_DIR, `${name}.png`);
  await page.screenshot({ path: file, fullPage: false });
  console.log(`saved ${file}`);
}

// Waits for a new, finished persona bubble and returns its text.
async function waitForPersonaBubble(page, previousCount) {
  await page.waitForFunction(
    (n) => document.querySelectorAll(".bubble.persona:not(.live)").length > n,
    previousCount,
    { timeout: TURN_TIMEOUT_MS },
  );
  const texts = await page.locator(".bubble.persona:not(.live) .text").allTextContents();
  return texts[texts.length - 1].trim();
}

const browser = await chromium.launch({
  args: [
    "--use-fake-ui-for-media-stream",
    "--use-fake-device-for-media-stream",
    `--use-file-for-fake-audio-capture=${FAKE_MIC_WAV}`,
    "--autoplay-policy=no-user-gesture-required",
  ],
});
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
await context.grantPermissions(["microphone"], { origin: VOICE_URL });
const page = await context.newPage();
const received = { audioFrames: 0 };
page.on("websocket", (ws) => ws.on("framereceived", (frame) => {
  if (typeof frame.payload !== "string") received.audioFrames += 1;
}));

let failed = false;
try {
  await page.goto(`${VOICE_URL}/voz/${SCENARIO_ID}?ticket=P-001`, { waitUntil: "networkidle" });
  await shot(page, "01_booth_idle");
  await page.locator("#startBtn").click();

  await page.locator(".bubble.agent").first().waitFor({ timeout: TURN_TIMEOUT_MS });
  const heard = (await page.locator(".bubble.agent .text").first().textContent()).trim();
  console.log(`STT heard: ${heard}`);
  if (!/nome/i.test(heard)) throw new Error(`transcription looks wrong: ${heard}`);

  await page.waitForFunction(
    () => document.querySelector(".bubble.persona:not(.live) .text")?.textContent.trim().length > 0,
    null,
    { timeout: TURN_TIMEOUT_MS },
  );
  await page.waitForTimeout(2500);
  const reply = (await page.locator(".bubble.persona .text").first().textContent()).trim();
  console.log(`persona said: ${reply}`);
  console.log(`audio frames received: ${received.audioFrames}`);
  if (received.audioFrames < 1) throw new Error("persona reply arrived without any audio");
  await shot(page, "02_first_turn");

  // Both facts were spoken (date in words included), so issuing must unlock.
  const issue = page.locator(".action-btn", { hasText: "Emitir 2ª via" });
  if (await issue.isDisabled()) throw new Error("certificate action still locked after the facts were said");
  let before = await page.locator(".bubble.persona").count();
  let framesBefore = received.audioFrames;
  await issue.click();
  await page.locator("#docBody .civis-paper").waitFor({ timeout: 20_000 });
  await page.waitForTimeout(600);
  await shot(page, "03_certificate");
  await page.locator("#docClose").click();
  // No clerk line needed: the persona reacts out loud to the hand-over.
  console.log(`reaction to certificate: ${await waitForPersonaBubble(page, before)}`);
  if (received.audioFrames <= framesBefore) throw new Error("reaction arrived without audio");
  const latencyChip = (await page.locator("#latencyChip").textContent()).trim();
  console.log(`latency chip: ${latencyChip}`);
  await shot(page, "04_reaction");

  // Ending the service: goodbye out loud, then the booth evaluates by itself.
  before = await page.locator(".bubble.persona").count();
  await page.locator(".action-btn", { hasText: "Encerrar atendimento" }).click();
  console.log(`goodbye: ${await waitForPersonaBubble(page, before)}`);
  await page.locator(".verdict-ring").waitFor({ timeout: JUDGE_TIMEOUT_MS });
  await page.waitForTimeout(800);
  await shot(page, "05_verdict_auto");
} catch (error) {
  failed = true;
  console.error("E2E step failed:", error.message);
  await shot(page, "99_failure");
} finally {
  await browser.close();
}
process.exit(failed ? 1 : 0);
