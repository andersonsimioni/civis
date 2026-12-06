// End-to-end walk of the live chat against a running CIVIS app (real LLMs).
//
// Usage (app already running, API keys in .env):
//   streamlit run src/civis/web/app.py --server.port 8601 --server.address 127.0.0.1
//   PLAYWRIGHT_MODULE=<path to node_modules/playwright> node tests/e2e/live_chat_flow.mjs [outDir]
//
// Flow: landing -> start the confused-citizen scenario -> two clerk turns that
// collect the facts -> issue the certificate (persona reacts on its own) ->
// follow-up question -> end the service (goodbye, input closes) -> verdict.
// Saves one screenshot per step and exits non-zero if a step's marker is missing.
// Costs a few cents of API per run (persona + judge calls).

import { createRequire } from "node:module";
import path from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

const BASE_URL = process.env.CIVIS_URL || "http://127.0.0.1:8601/";
const OUT_DIR = process.argv[2] || ".";
const SCENARIO_ID = "certificate_duplicate_confused_v1";
const LLM_TURN_TIMEOUT_MS = 90_000;
const JUDGE_TIMEOUT_MS = 180_000;

const CLERK_TURNS = [
  "Bom dia, Dona Iracema! Em que posso ajudar?",
  "Claro. Para a segunda via, me diga seu nome completo, a data de nascimento, " +
    "a cidade onde nasceu e o nome completo da sua mãe, por favor.",
];
const FOLLOW_UP = "Prontinho, Dona Iracema. Posso ajudar em mais alguma coisa?";

async function shot(page, name) {
  const file = path.join(OUT_DIR, `${name}.png`);
  await page.screenshot({ path: file, fullPage: false });
  console.log(`saved ${file}`);
}

// Text of every persona bubble on screen (clerk = 🧑‍💼, counter actions = 🏛️).
const NON_PERSONA_AVATARS = ["🧑‍💼", "🏛️"];

async function personaReplies(page) {
  return page.locator('[data-testid="stChatMessage"]').evaluateAll((nodes, skip) =>
    nodes
      .filter((n) => {
        const avatar = n.querySelector('[data-testid^="stChatMessageAvatar"]')?.textContent || "";
        return !skip.some((emoji) => avatar.includes(emoji));
      })
      .map((n) => n.innerText.trim())
      .filter(Boolean), NON_PERSONA_AVATARS);
}

async function waitForNewPersonaReply(page, previousCount) {
  const deadline = Date.now() + LLM_TURN_TIMEOUT_MS;
  while (Date.now() < deadline) {
    const replies = await personaReplies(page);
    if (replies.length > previousCount) {
      await page.waitForTimeout(2500); // let the stream finish and the rerun settle
      const settled = await personaReplies(page);
      return settled[settled.length - 1].replace(/\s+/g, " ");
    }
    await page.waitForTimeout(500);
  }
  throw new Error("persona did not react in time");
}

async function sendClerkTurn(page, text, turnNumber) {
  const input = page.locator('[data-testid="stChatInputTextArea"]');
  await input.fill(text);
  await input.press("Enter");
  // The header reads "turno N de M" only after the persona reply has fully
  // streamed and been saved. Sending earlier would abort that stream.
  await page.waitForFunction(
    (n) => (document.querySelector(".civis-chat-sub")?.textContent || "").includes(`turno ${n} de`),
    turnNumber,
    { timeout: LLM_TURN_TIMEOUT_MS },
  );
  await page.waitForTimeout(1000);
}

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
let failed = false;
try {
  await page.goto(BASE_URL, { waitUntil: "networkidle" });
  await page.locator(`.st-key-start_${SCENARIO_ID} button`).first().click();
  await page.locator(".civis-chat-head").waitFor({ timeout: 30_000 });
  await shot(page, "01_chat_open");

  for (let i = 0; i < CLERK_TURNS.length; i += 1) {
    await sendClerkTurn(page, CLERK_TURNS[i], i + 1);
  }
  await shot(page, "02_chat_turns");

  // .first(): during a rerun Streamlit briefly renders the stale button next to the new one.
  const issue = page.locator(".st-key-action_issue_certificate_copy button").first();
  if (!(await issue.isEnabled())) {
    throw new Error("issue button still locked (persona did not reveal every fact)");
  }
  let before = await personaReplies(page);
  await issue.click();
  await page.locator(".civis-paper").first().waitFor({ timeout: 30_000 });
  // The persona reacts to the hand-over on its own, without a clerk line.
  const reaction = await waitForNewPersonaReply(page, before.length);
  console.log(`reaction to certificate: ${reaction}`);
  await shot(page, "03_certificate_reaction");

  before = await personaReplies(page);
  await sendClerkTurn(page, FOLLOW_UP, CLERK_TURNS.length + 1);
  console.log(`reply after hand-over: ${await waitForNewPersonaReply(page, before.length)}`);

  before = await personaReplies(page);
  await page.locator(".st-key-action_end_service button").first().click();
  console.log(`goodbye: ${await waitForNewPersonaReply(page, before.length)}`);
  await page.locator(".civis-closed-card").waitFor({ timeout: LLM_TURN_TIMEOUT_MS });
  if (await page.locator('[data-testid="stChatInputTextArea"]').count()) {
    throw new Error("chat input still open after closing the service");
  }
  await shot(page, "04_service_closed");

  await page.locator(".st-key-closed_finalize button").first().click();
  await page.getByText("Sessão finalizada").first().waitFor({ timeout: JUDGE_TIMEOUT_MS });
  await page.waitForTimeout(2000);
  await shot(page, "05_verdict");
} catch (error) {
  failed = true;
  console.error("E2E step failed:", error.message);
  await shot(page, "99_failure");
} finally {
  await browser.close();
}
process.exit(failed ? 1 : 0);
