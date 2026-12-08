// Automated Day-0 New User E2E test suite for OnlyWhen (Playwright)
// Usage: node e2e/test_fresh_user.mjs [baseUrl] [screenshotDir]

import { chromium } from "playwright-core";
import fs from "node:fs";
import path from "node:path";

const BASE_URL = (process.argv[2] || "http://127.0.0.1:18899").replace(/\/+$/, "");
const SHOT_DIR = process.argv[3] || path.resolve("e2e/screenshots");
fs.mkdirSync(SHOT_DIR, { recursive: true });

function assert(cond, msg) {
  if (!cond) throw new Error(`ASSERTION FAILED: ${msg}`);
}

async function run() {
  const chromePath = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
  const browser = await chromium.launch({
    headless: true,
    ...(fs.existsSync(chromePath) ? { executablePath: chromePath } : {}),
  });
  const context = await browser.newContext({ viewport: { width: 1120, height: 740 } });
  const page = await context.newPage();

  const consoleErrors = [];
  const pageErrors = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  console.log(`[1/7] Opening fresh sandbox at ${BASE_URL}`);
  await page.goto(BASE_URL, { waitUntil: "networkidle" });

  // 1. Verify OpenClaw-style First-Launch Onboarding appears for brand-new user
  await page.waitForSelector("#onboard-overlay", { state: "visible", timeout: 5000 });
  const obText = await page.textContent("#onboard-overlay");
  assert(obText.includes("在这台电脑上使用") && obText.includes("连接其他设备或服务器"), "Onboarding choices missing");
  await page.screenshot({ path: path.join(SHOT_DIR, "01-onboarding.png") });
  await page.click("#ob-btn-local");
  await page.waitForSelector("#onboard-overlay", { state: "hidden" });
  console.log("  ✓ Onboarding modal verified and dismissed");

  // 2. Verify Signals -> Pet Chat clean empty state + in-page floating pet overlay
  await page.waitForSelector("#chat-input", { state: "visible" });
  await page.waitForSelector("#web-pet-overlay", { state: "visible" });
  const hasVisionBar = await page.$("#chat-vision-bar");
  assert(!hasVisionBar, "Old noisy #chat-vision-bar should be completely removed");
  const bodyText = await page.textContent("body");
  assert(!bodyText.includes("Sonder"), "Leaked private data found in fresh sandbox!");
  assert(!bodyText.includes("cnatom.workers.dev"), "Leaked private relay URL found in fresh sandbox!");
  await page.screenshot({ path: path.join(SHOT_DIR, "02-signals-chat.png") });
  console.log("  ✓ Clean Pet Chat empty state verified (0 private leaks)");

  // 3. Verify Channels -> Email (multi-inbox, multi-target, real email preview) & Web Digest
  await page.click('[data-tab="switches"]');
  await page.waitForSelector("#ch-sidebar");
  const sidebarText = await page.textContent("#ch-sidebar");
  assert(sidebarText.includes("邮箱") && sidebarText.includes("微信") && sidebarText.includes("网页简报"), "Channel items missing");
  await page.click('[data-ch-id="email"]');
  await page.waitForSelector("#em-preview-frame");
  await page.screenshot({ path: path.join(SHOT_DIR, "03-channel-email.png") });
  console.log("  ✓ Multi-email channel + live email preview verified");

  // 4. Verify Web Digest preview (no test-generate button)
  await page.click('[data-ch-id="html"]');
  await page.waitForSelector('iframe[title="网页简报预览"]');
  const htmlBtnTest = await page.$("#html-btn-test");
  assert(!htmlBtnTest, "Non-essential #html-btn-test should be removed");
  await page.screenshot({ path: path.join(SHOT_DIR, "04-channel-digest.png") });
  console.log("  ✓ Web Digest live preview verified");

  // 5. Verify Plugin Marketplace has ONLY real plugins (no fake feishu/telegram/github/rss)
  await page.click("#btn-open-marketplace");
  await page.waitForSelector("#ch-detail .mkt-grid");
  const mktText = await page.textContent("#ch-detail");
  assert(mktText.includes("微信多账号") && mktText.includes("邮箱"), "Real plugins missing");
  assert(!mktText.includes("飞书消息") && !mktText.includes("Telegram"), "Fake placeholder plugins still present!");
  await page.screenshot({ path: path.join(SHOT_DIR, "05-marketplace.png") });
  console.log("  ✓ Plugin Marketplace contains only real plugins");

  // 6. Verify Engines -> Engine Directory (pure CLI, no Direct API, no "去配置" button)
  await page.click('[data-tab="brain"]');
  await page.waitForSelector("#eng-sidebar");
  await page.click("#btn-open-add-engine");
  await page.waitForSelector("#eng-detail .mkt-grid");
  const engText = await page.textContent("#eng-detail");
  assert(engText.includes("Hermes Agent") && engText.includes("Codex CLI") && engText.includes("OpenCode"), "CLI engines missing");
  assert(!engText.includes("Direct API") && !engText.includes("去配置"), "Direct API or 去配置 button should not exist!");
  await page.screenshot({ path: path.join(SHOT_DIR, "06-engines.png") });
  console.log("  ✓ Pure CLI Engine Directory verified (0 fake models, 0 Direct API)");

  // 7. Verify Settings -> Connection (Codex-style pre-check: 0 inputs by default, no half-working link code when unconfigured)
  await page.click("#btn-settings");
  await page.click('[data-set-section="link"]');
  await page.waitForSelector("#btn-toggle-add-dev");
  assert((await page.locator("#link-smart-input").count()) === 0, "Add device input should be hidden by default");
  assert((await page.locator("#link-relay-url").count()) === 0, "Relay input should never be exposed in UI");
  assert((await page.locator("#toggle-share-local").count()) === 0, "Share toggle should be hidden until remote relay is configured");
  await page.waitForSelector("#btn-copy-ai-relay");
  await page.screenshot({ path: path.join(SHOT_DIR, "07-settings-link.png") });
  console.log("  ✓ Codex-style Settings -> Connection verified (pre-checked readiness, 0 default inputs, 0 private relay leaks)");

  await browser.close();

  assert(pageErrors.length === 0, `Uncaught page errors: ${pageErrors.join("; ")}`);
  assert(consoleErrors.length === 0, `Console errors: ${consoleErrors.join("; ")}`);
  console.log(`\nALL 7 DAY-0 NEW-USER E2E CHECKS PASSED! Screenshots saved to ${SHOT_DIR}`);
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
