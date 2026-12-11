import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const FRESH_URL = process.env.E2E_FRESH_URL || "http://127.0.0.1:18899";
const VETERAN_URL = process.env.E2E_VETERAN_URL || "http://127.0.0.1:18900";
const SHOT_DIR = path.resolve("e2e/screenshots");
const AUDIT_PATH = path.resolve("e2e/interaction_audit.json");
const frozenEngineCheck = process.argv[2] === "--frozen-engine";

const auditLog = [];
const discoveredE2E = new Set();
const coveredE2E = new Set();

async function auditLayoutGeometry(page, viewName) {
  const issues = await page.evaluate(() => {
    const out = [];
    if (document.documentElement.scrollWidth > window.innerWidth + 2) {
      out.push(`HORIZONTAL_OVERFLOW: scrollWidth=${document.documentElement.scrollWidth} > innerWidth=${window.innerWidth}`);
    }
    const selectors = ".tag, .pill, .mode-opt, button.btn";
    for (const el of document.querySelectorAll(selectors)) {
      const style = getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden") continue;
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;
      const txt = (el.textContent || "").trim();
      if (!txt || txt.includes("\n")) continue;
      if (rect.height > 38) {
        out.push(`UNEXPECTED_WRAP: <${el.tagName.toLowerCase()} class="${el.className}"> "${txt.slice(0, 20)}" height=${Math.round(rect.height)}px width=${Math.round(rect.width)}px`);
      }
    }
    return out;
  });
  const e2eIds = await page.evaluate(() =>
    Array.from(document.querySelectorAll("[data-e2e]"))
      .filter((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
      })
      .map((el) => el.getAttribute("data-e2e"))
      .filter(Boolean)
  );
  for (const id of e2eIds) discoveredE2E.add(id);
  assert(issues.length === 0, `Layout Geometry Audit failed on [${viewName}]: ${issues.join("; ")}`);
}

function assert(cond, msg) {
  if (!cond) throw new Error(`ASSERTION FAILED: ${msg}`);
}

async function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function verifyFrozenEngineAfterReplacement(binaryPath) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "onlywhen-frozen-e2e-"));
  const executable = path.join(home, process.platform === "win32" ? "owhen-engine.exe" : "owhen-engine");
  fs.copyFileSync(binaryPath, executable);
  fs.writeFileSync(path.join(home, "config.toml"), "[mail]\naction_port = 0\n");
  const child = spawn(executable, ["--home", home, "start", "--foreground", "--host", "127.0.0.1", "--desktop-owned"], {
    env: { ...process.env, ONLYWHEN_SANDBOX_MODE: "1" },
    stdio: ["pipe", "ignore", "pipe"],
  });
  let spawnError;
  child.on("error", (error) => { spawnError = error; });
  let stderr = "";
  child.stderr.setEncoding("utf8").on("data", (chunk) => { stderr = (stderr + chunk).slice(-2000); });
  const closed = new Promise((resolve) => child.once("close", (code) => resolve(code)));
  try {
    const runtime = path.join(home, "runtime.json");
    for (let attempt = 0; attempt < 100 && !fs.existsSync(runtime); attempt++) {
      if (spawnError) throw spawnError;
      assert(child.exitCode === null, `Frozen engine exited during startup (${child.exitCode})\n${stderr}`);
      await sleep(100);
    }
    assert(fs.existsSync(runtime), "Frozen engine never advertised a listening address");
    const { base_url: baseUrl } = JSON.parse(fs.readFileSync(runtime, "utf8"));
    const health = await fetch(`${baseUrl}/health`, { signal: AbortSignal.timeout(5000) });
    assert(health.ok, `Frozen engine health returned ${health.status}`);

    if (process.platform !== "win32") {
      // Replace the path without touching the running process, as rebuilding the app does on macOS.
      const replacement = path.join(home, "replacement");
      fs.writeFileSync(replacement, "replacement executable");
      fs.renameSync(replacement, executable);
    }
    const status = await fetch(`${baseUrl}/api/harnesses/upgrade/status?name=opencode`, {
      signal: AbortSignal.timeout(5000),
    });
    const body = await status.json();
    assert(status.ok && body.status === "idle", `Frozen engine upgrade status returned ${status.status}: ${body.error || body.status}`);

    // Closing this pipe is the same release operation as quitting the desktop app.
    child.stdin.end();
    for (let attempt = 0; attempt < 50 && child.exitCode === null; attempt++) await sleep(100);
    assert(child.exitCode === 0, `Frozen engine did not exit cleanly after desktop closed stdin (${child.exitCode})`);
    assert(!fs.existsSync(runtime), "Frozen engine left stale runtime metadata after exit");
    const stillListening = await fetch(`${baseUrl}/health`, { signal: AbortSignal.timeout(500) }).then(
      () => true,
      (error) => {
        if (error.cause?.code === "ECONNREFUSED") return false;
        throw error;
      },
    );
    assert(!stillListening, "Frozen engine left an HTTP listener after the desktop exited");
    console.log("  ✓ Bundled engine serves the upgrade route and releases its port on desktop exit");
  } finally {
    child.kill();
    await closed;
    fs.rmSync(home, { recursive: true, force: true });
  }

  // Also verify detached background `start` (parent exits -> child must keep its own _MEI dir for lazy imports).
  const bgHome = fs.mkdtempSync(path.join(os.tmpdir(), "onlywhen-frozen-bg-"));
  const bgPort = 18931;
  try {
    fs.writeFileSync(path.join(bgHome, "config.toml"), "[mail]\naction_port = 0\n");
    const env = { ...process.env, ONLYWHEN_SANDBOX_MODE: "1" };
    const startRes = spawnSync(binaryPath, ["--home", bgHome, "start", "--host", "127.0.0.1", "--port", String(bgPort)], {
      env,
      encoding: "utf8",
      timeout: 30000,
    });
    assert(startRes.status === 0, `Detached frozen start failed (${startRes.status}): ${startRes.stdout}\n${startRes.stderr}`);
    const bgStatus = await fetch(`http://127.0.0.1:${bgPort}/api/harnesses/upgrade/status?name=opencode`, {
      signal: AbortSignal.timeout(5000),
    });
    const bgBody = await bgStatus.json();
    assert(
      bgStatus.ok && bgBody.status === "idle",
      `Detached frozen engine lazy-import route returned ${bgStatus.status}: ${bgBody.error || bgBody.status}`,
    );
    console.log("  ✓ Detached frozen `start` preserves child _MEI context for lazy imports");
  } finally {
    spawnSync(binaryPath, ["--home", bgHome, "stop"], { encoding: "utf8", timeout: 10000 });
    fs.rmSync(bgHome, { recursive: true, force: true });
  }
}

/**
 * Dynamic Interaction Probe:
 * Wraps clicks on buttons/switches under simulated POST latency to detect:
 * 1) DEAD_BUTTON (no API call, no DOM change, no toast)
 * 2) MISSING_LOADING_STATE (in-flight POST > 400ms with no disabled/syncing indicator)
 * 3) STUCK_DISABLED (control stays permanently disabled after request settles)
 */
async function clickWithAudit(page, locator, label, opts = {}) {
  const { expectWrite = false, checkLoading = true, allowRemoved = false, inputLocator = null } = opts;
  const e2eKey = await locator.getAttribute("data-e2e", { timeout: 150 }).catch(() => null);
  const reqs = [];
  const onReq = (req) => {
    if (req.url().includes("/api/")) reqs.push({ method: req.method(), url: new URL(req.url()).pathname });
  };
  page.on("request", onReq);

  const beforeSnap = await page.evaluate(
    () => `${document.documentElement.getAttribute("data-theme") || ""}|${document.body.innerHTML}`
  );

  await locator.click();
  await sleep(160);

  // Check in-flight loading state while simulated POST latency is active
  let sawLoading = false;
  try {
    const checkTarget = inputLocator || locator;
    const isDis = await checkTarget.isDisabled({ timeout: 200 }).catch(() => false);
    const txt = (await locator.textContent({ timeout: 200 }).catch(() => "")) || "";
    const hasSyncTag = (await page.locator(".sw-sync-tag").count()) > 0;
    const hasLoadingTxt = /中…|\.\.\.|同步中|保存中|删除中|处理中|扫描中|验证中|连接中|检测中/.test(txt);
    sawLoading = isDis || hasSyncTag || hasLoadingTxt;
  } catch {
    sawLoading = false;
  }

  // Wait for simulated latency + settlement
  if (expectWrite) {
    await sleep(900);
  } else {
    await sleep(150);
  }
  page.off("request", onReq);

  const afterSnap = await page.evaluate(
    () => `${document.documentElement.getAttribute("data-theme") || ""}|${document.body.innerHTML}`
  );
  const toastTxt = (await page.locator("#toast.show").textContent({ timeout: 150 }).catch(() => "")) || "";
  const domChanged = beforeSnap !== afterSnap || toastTxt.length > 0;

  let stuckDisabled = false;
  if (!allowRemoved) {
    const checkTarget = inputLocator || locator;
    for (let i = 0; i < 12; i++) {
      const exists = (await checkTarget.count().catch(() => 0)) > 0;
      if (!exists || opts.expectDisabledAfter) {
        stuckDisabled = false;
        break;
      }
      stuckDisabled = await checkTarget.isDisabled({ timeout: 200 }).catch(() => false);
      if (!stuckDisabled) break;
      await sleep(200);
    }
  }

  const hasPost = reqs.some((r) => r.method === "POST");
  let verdict = "PASS";
  if (!hasPost && !domChanged && reqs.length === 0) {
    verdict = "DEAD_BUTTON";
  } else if (expectWrite && checkLoading && hasPost && !sawLoading) {
    verdict = "MISSING_LOADING_STATE";
  } else if (stuckDisabled) {
    verdict = "STUCK_DISABLED";
  }

  const entry = {
    label,
    e2e: e2eKey || undefined,
    requests: reqs,
    sawLoading,
    domChanged,
    stuckDisabled,
    toast: toastTxt.trim(),
    verdict,
  };
  auditLog.push(entry);
  if (verdict === "PASS" && e2eKey) coveredE2E.add(e2eKey);
  assert(verdict === "PASS", `Interaction Probe failed on [${label}]: ${JSON.stringify(entry)}`);
  return entry;
}

async function runFreshPersona(browser) {
  console.log(`\n=== [Persona 1] Day-0 Fresh User (${FRESH_URL}) ===`);
  const context = await browser.newContext({ viewport: { width: 1200, height: 800 } });
  const page = await context.newPage();
  page.on("dialog", (d) => {
    d.dismiss().catch(() => {});
    throw new Error(`Forbidden native browser dialog triggered: ${d.type()} - ${d.message()}`);
  });
  const pageErrors = [];
  const consoleErrors = [];
  page.on("pageerror", (e) => pageErrors.push(String(e)));
  page.on("console", (m) => {
    if (m.type() === "error") consoleErrors.push(m.text());
  });

  // Inject realistic 650ms latency on POST /api/* write endpoints (never intercept SSE /stream!)
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    if (req.url().includes("/stream") || req.method() !== "POST") {
      await route.fallback();
      return;
    }
    await sleep(650);
    await route.continue();
  });

  await page.goto(FRESH_URL, { waitUntil: "networkidle" });

  // 1. First-launch onboarding (verify clean copy + close button)
  await page.waitForSelector("#onboard-overlay", { state: "visible", timeout: 5000 });
  const obText = await page.textContent("#onboard-overlay");
  assert(obText.includes("在这台电脑上使用") && obText.includes("连接其他设备"), "Onboarding choices missing");
  assert(!obText.includes("后端") && !obText.includes("CLI"), "Banned technical terms still in onboarding!");
  assert((await page.locator("#ob-btn-close").count()) === 1, "Onboarding close button missing");
  await page.screenshot({ path: path.join(SHOT_DIR, "fresh-01-onboarding.png") });
  await clickWithAudit(page, page.locator("#ob-btn-local"), "Fresh: 完成新手引导（本机使用）");
  await page.waitForSelector("#onboard-overlay", { state: "hidden", timeout: 3000 });
  console.log("  ✓ Onboarding clean copy & close button verified");

  // 1.5. Proactive Pet Chat Onboarding: animated visual demo ([安静 | 实时]) + in-chat operation cards
  await page.waitForSelector(".ob-demo-card", { state: "visible", timeout: 5000 });
  await auditLayoutGeometry(page, "Fresh: 宠物对话主动演示卡（安静态）");
  await clickWithAudit(page, page.locator('[data-e2e="ob.demo-try-companion"]'), "Fresh: 演示卡切换实时伴聊");
  await page.waitForFunction(() => document.body.innerText.includes("实时伴聊"), { timeout: 3000 });
  await auditLayoutGeometry(page, "Fresh: 宠物对话主动演示卡（实时态）");
  await clickWithAudit(page, page.locator('[data-e2e="ob.demo-silent"]'), "Fresh: 演示卡切回安静模式");
  await clickWithAudit(page, page.locator('[data-e2e="ob.demo-companion"]'), "Fresh: 演示卡再次切到实时模式");
  await clickWithAudit(page, page.locator('[data-e2e="ob.start-setup"]'), "Fresh: 展开对话内起步配置卡");
  await page.waitForSelector(".ob-hub-card", { state: "visible", timeout: 3000 });
  await auditLayoutGeometry(page, "Fresh: 对话内起步配置卡");
  if (await page.locator('[data-e2e="ob.open-engine"]').isVisible()) {
    await clickWithAudit(page, page.locator('[data-e2e="ob.open-engine"]'), "Fresh: 展开对话内引擎卡");
  }
  await clickWithAudit(page, page.locator('[data-e2e="ob.open-im"]'), "Fresh: 展开推荐 IM 插件卡");
  await page.waitForSelector('[data-e2e="ob.im-select"]', { state: "visible", timeout: 5000 });
  await clickWithAudit(page, page.locator('[data-e2e="ob.im-select"]').first(), "Fresh: 选择推荐的 IM 插件");
  await page.waitForSelector('[data-e2e="ob.im-install"]', { state: "visible", timeout: 3000 });
  await clickWithAudit(page, page.locator('[data-e2e="ob.im-install"]'), "Fresh: 在对话内手动安装 IM 插件", { expectWrite: true, allowRemoved: true });
  await page.waitForSelector(".ob-plugin-frame", { state: "visible", timeout: 8000 });
  await auditLayoutGeometry(page, "Fresh: 对话内插件配置界面");
  // Uninstall via API so Step 4 still tests Day-0 clean marketplace install/uninstall
  await page.request.post(`${FRESH_URL}/api/plugins/marketplace/uninstall`, { data: { id: "wechat" } });

  await clickWithAudit(page, page.locator('[data-e2e="ob.open-inbox"]'), "Fresh: 展开对话内收件箱表单");
  await page.waitForSelector("#ob-inbox-form", { state: "visible", timeout: 3000 });
  await clickWithAudit(page, page.locator('[data-e2e="ob.inbox-submit"]'), "Fresh: 校验对话内收件箱必填项");
  await page.waitForFunction(() => (document.getElementById("ob-em-probe")?.textContent || "").includes("有效的邮箱地址"), { timeout: 3000 });

  await clickWithAudit(page, page.locator('[data-e2e="ob.open-target"]'), "Fresh: 展开对话内提醒邮箱表单");
  await page.waitForSelector("#ob-target-form", { state: "visible", timeout: 3000 });
  await clickWithAudit(page, page.locator('[data-e2e="ob.target-submit"]'), "Fresh: 校验对话内提醒邮箱必填项");
  await page.waitForFunction(() => (document.getElementById("ob-tg-probe")?.textContent || "").includes("有效的接收邮箱地址"), { timeout: 3000 });

  await clickWithAudit(page, page.locator('[data-e2e="ob.open-memory"]'), "Fresh: 展开对话内关注重点卡");
  await page.waitForSelector('[data-e2e="ob.memory-chip"]', { state: "visible", timeout: 3000 });
  await clickWithAudit(page, page.locator('[data-e2e="ob.memory-chip"]').first(), "Fresh: 切换关注重点标签");
  await clickWithAudit(page, page.locator('[data-e2e="ob.memory-submit"]'), "Fresh: 保存对话内关注重点", { expectWrite: true, allowRemoved: true });
  await page.waitForFunction(() => document.body.innerText.includes("已保存长期记忆"), { timeout: 5000 });
  // Restore empty memory so Step 2 still verifies fresh empty memory
  await page.request.post(`${FRESH_URL}/api/memory`, { data: { content: "" } });

  await clickWithAudit(page, page.locator("#ob-btn-finish"), "Fresh: 完成并关闭宠物引导");
  await page.waitForSelector(".ob-demo-card", { state: "hidden", timeout: 3000 });
  console.log("  ✓ Proactive Pet Chat onboarding demo & inline setup cards verified");

  // 2. Signals & Memory (empty state + dirty-check disabled save button)
  const feedText = await page.textContent("body");
  assert(!feedText.includes("cnatom") && !feedText.includes("mujintengsh"), "Private data leaked into fresh sandbox!");
  await page.click('[data-tab="memory"]');
  await page.waitForSelector("#mem-text");
  assert((await page.inputValue("#mem-text")).trim() === "", "Fresh memory should be empty");
  assert(await page.locator("#btn-save-mem").isDisabled(), "Save button must be disabled when memory is unchanged");
  await page.screenshot({ path: path.join(SHOT_DIR, "fresh-02-memory-empty.png") });
  console.log("  ✓ Memory empty state & dirty-check verified");

  // 3. Channels -> Email (pre-checked switches hidden, no false green dot, auto domain detect, add target with loading)
  await page.click('[data-tab="switches"]');
  await page.waitForSelector("#ch-sidebar");
  const chSideText = await page.textContent("#ch-sidebar");
  assert(!chSideText.includes("网页简报"), "Removed HTML digest should not appear");
  assert(!chSideText.includes("已启用"), "Misleading '已启用' group header should be removed");
  await page.click('[data-ch-id="email"]');
  await page.waitForSelector("#btn-toggle-add-inbox");
  assert((await page.locator("#em-sw-in").count()) === 0, "Inbox master switch must be hidden when empty");
  assert((await page.locator("#em-sw-out").count()) === 0, "Target master switch must be hidden when empty");
  await page.screenshot({ path: path.join(SHOT_DIR, "fresh-03-email-empty.png") });

  await clickWithAudit(page, page.locator("#btn-toggle-add-inbox"), "Fresh: 展开添加收件箱");
  await page.fill("#em-addr", "alice@corp.invalid");
  await page.fill("#em-pass", "sandbox-password");
  assert(!(await page.locator("#em-custom-fields").isVisible()), "Unknown domains must start with automatic setup");
  assert(!(await page.locator("#em-manual-toggle").isVisible()), "Manual setup should appear after lookup fails");
  await auditLayoutGeometry(page, "Fresh: 自动添加收件箱");
  coveredE2E.add("email.inbox-address");
  coveredE2E.add("email.inbox-password");
  const inboxRequests = [];
  const captureInbox = (req) => {
    if (req.method() === "POST" && req.url().endsWith("/api/channels/email/inboxes/add")) {
      inboxRequests.push(req.postDataJSON());
    }
  };
  page.on("request", captureInbox);
  await clickWithAudit(page, page.locator("#em-btn-save-inbox"), "Fresh: 自动查找收件箱设置", { expectWrite: true });
  await page.locator("#em-manual-toggle").waitFor({ state: "visible" });
  assert(inboxRequests.length === 1 && !inboxRequests[0].imap_host, "Automatic setup sent manual server fields");
  await clickWithAudit(page, page.locator("#em-manual-toggle"), "Fresh: 发现失败后展开手动设置");
  await page.fill("#em-imap-host", "imap.corp.invalid");
  await page.selectOption("#em-imap-security", "starttls");
  assert(await page.inputValue("#em-imap-port") === "143", "STARTTLS must choose the standard port");
  await page.fill("#em-imap-port", "1143");
  await page.fill("#em-imap-user", "alice");
  await auditLayoutGeometry(page, "Fresh: 手动收件箱设置");
  for (const key of ["server", "port", "encryption", "login-name"]) coveredE2E.add(`email.inbox-${key}`);
  await clickWithAudit(page, page.locator("#em-btn-save-inbox"), "Fresh: 验证手动收件箱设置", { expectWrite: true });
  page.off("request", captureInbox);
  const manualInbox = inboxRequests[1];
  assert(manualInbox?.imap_host === "imap.corp.invalid" && manualInbox.imap_user === "alice"
    && manualInbox.imap_security === "starttls" && manualInbox.imap_port === 1143, "Manual settings did not reach the backend");
  const { email: savedEmail } = await (await page.request.get(`${FRESH_URL}/api/channels/config`)).json();
  assert(savedEmail.inboxes.length === 0, "Failed mailbox verification wrote an inbox");
  await clickWithAudit(page, page.locator("#em-btn-cancel-inbox"), "Fresh: 取消添加收件箱");
  await clickWithAudit(page, page.locator("#btn-toggle-add-inbox"), "Fresh: 重新打开收件箱表单");
  assert(await page.inputValue("#em-pass") === "", "Cancel must clear the password");
  await clickWithAudit(page, page.locator("#em-btn-cancel-inbox"), "Fresh: 关闭收件箱表单");

  await clickWithAudit(page, page.locator("#btn-toggle-add-target"), "Fresh: 展开添加提醒邮箱");
  await page.fill("#tg-email", "newuser@icloud.com");
  await clickWithAudit(page, page.locator("#em-btn-save-target"), "Fresh: 保存提醒邮箱", { expectWrite: true, allowRemoved: true });
  await page.waitForFunction(() => document.body.innerText.includes("newuser@icloud.com"), { timeout: 5000 });
  assert((await page.locator("#em-sw-out").count()) === 1, "Target master switch should appear after adding first target");
  console.log("  ✓ Email pre-check, domain auto-detect, and add target loading verified");

  // 4. Strict plugin isolation: Day-0 fresh user has NO WeChat installed by default; install -> inspect -> uninstall cleanly
  assert((await page.locator('[data-ch-id="wechat"]').count()) === 0, "WeChat must be uninstalled by default for fresh users");
  await page.click("#btn-open-marketplace");
  await page.waitForSelector("#ch-detail .mkt-grid");
  assert((await page.locator("#mkt-search-in").count()) === 0, "Search bar should be hidden when <= 4 plugins");
  await page.screenshot({ path: path.join(SHOT_DIR, "fresh-05-marketplace.png") });
  await clickWithAudit(page, page.locator('[data-mkt-install="wechat"]'), "Fresh: 安装微信插件", {
    expectWrite: true,
    allowRemoved: true,
  });
  await page.waitForSelector('[data-ch-id="wechat"]', { timeout: 5000 });
  await page.click('[data-ch-id="wechat"]');
  const wxFrame = page.frameLocator("iframe.md-plugin-frame");
  await wxFrame.locator("#add-skill-panel.open").waitFor({ state: "visible", timeout: 5000 });
  assert(!(await wxFrame.locator("#sw-input-wrap").isVisible()), "WeChat master switch must be hidden when 0 accounts");
  assert((await wxFrame.locator("#ingest-url").count()) === 0, "Ingest URL box must be removed");
  await page.screenshot({ path: path.join(SHOT_DIR, "fresh-04-wechat.png") });
  // Uninstall from INSIDE the WeChat plugin iframe (inline two-step confirm, no window.confirm)
  const wxUninstBtn = wxFrame.locator("#btn-uninstall-wechat");
  await wxUninstBtn.click();
  await wxFrame.locator('#btn-uninstall-wechat:has-text("确认卸载？")').waitFor({ state: "visible", timeout: 3000 });
  await wxUninstBtn.click();
  await page.waitForFunction(() => !document.querySelector('[data-ch-id="wechat"]'), null, { timeout: 6000 });
  // Fail-closed L1 gate: ingesting WeChat events while plugin is uninstalled MUST be ignored
  const uninstIngest = await (
    await page.request.post(`${FRESH_URL}/api/events/ingest`, {
      data: { source: "wechat", account: "work", chat: "测试群", sender: "张三", text: "卸载后不应收到" },
    })
  ).json();
  assert(
    uninstIngest.ignored === true && uninstIngest.reason === "plugin_not_installed",
    `Uninstalled WeChat plugin must reject ingest, got: ${JSON.stringify(uninstIngest)}`
  );
  await page.click("#btn-open-marketplace");
  await page.waitForSelector('[data-mkt-install="wechat"]', { timeout: 5000 });
  console.log("  ✓ Day-0 default-uninstalled WeChat, install -> zero-click AI prompt -> inline uninstall & fail-closed ingest verified");

  // 5. Engines -> Engine Directory (no raw pip/npm install commands, refresh loading state)
  await page.click('[data-tab="brain"]');
  await page.waitForSelector("#eng-sidebar");
  await page.click("#btn-open-add-engine");
  await page.waitForSelector("#eng-detail .mkt-grid");
  const engText = await page.textContent("#eng-detail");
  assert(!engText.includes("pip install") && !engText.includes("npm install"), "Raw CLI install commands should not be exposed");
  await clickWithAudit(page, page.locator("#btn-eng-refresh-all"), "Fresh: 引擎目录重新扫描", { expectWrite: true });
  await page.screenshot({ path: path.join(SHOT_DIR, "fresh-06-engines.png") });
  console.log("  ✓ Engine Directory clean UI & refresh loading verified");

  // 6. Settings -> Connections (0 inputs by default, no premature "重新检测", progressive reveal after copy)
  await page.click("#btn-settings");
  await page.click('[data-set-section="link"]');
  await page.waitForSelector("#btn-toggle-add-dev");
  assert((await page.locator("#link-smart-input").count()) === 0, "Add device input hidden by default");
  assert((await page.locator("#toggle-share-local").count()) === 0, "Share toggle hidden when unconfigured");
  assert((await page.locator("#btn-recheck-share").count()) === 0, "Recheck button should stay hidden until user copies AI setup prompt");
  await page.screenshot({ path: path.join(SHOT_DIR, "fresh-07-settings-link.png") });

  await clickWithAudit(page, page.locator("#btn-toggle-add-dev"), "Fresh: 展开连接新设备");
  await page.fill("#link-smart-input", "invalid-code");
  await clickWithAudit(page, page.locator("#btn-submit-add-dev"), "Fresh: 提交无效连接码提示");
  await clickWithAudit(page, page.locator("#btn-cancel-add-dev"), "Fresh: 取消连接新设备");
  console.log("  ✓ Settings -> Connections pre-check & smart input verified");

  // The browser uses a published host port. Only the Docker runner skips its container-side loopback probe.
  if (process.env.E2E_SKIP_DIRECT_PROBE === "1") {
    await page.route(`${FRESH_URL}/api/hosts/add`, (route) =>
      route.fallback({ postData: { ...route.request().postDataJSON(), skip_probe: true } })
    );
  }
  const localOverview = await (await page.request.get(`${FRESH_URL}/api/overview`)).json();
  const remoteOverview = await (await page.request.get(`${VETERAN_URL}/api/overview`)).json();
  try {
    await page.click("#btn-toggle-add-dev");
    await page.fill("#link-smart-input", VETERAN_URL);
    await clickWithAudit(page, page.locator("#btn-submit-add-dev"), "Fresh: 切换到另一台测试设备", {
      expectWrite: true, allowRemoved: true,
    });
    await page.waitForFunction((url) => document.querySelector("#conn-label")?.textContent === url, VETERAN_URL);
    const hosts = await (await page.request.get(`${FRESH_URL}/api/hosts`)).json();
    const remoteId = hosts.active_host_id;
    assert(remoteId !== "local", "Direct host selection did not persist locally");

    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForFunction((url) => document.querySelector("#conn-label")?.textContent === url, VETERAN_URL);
    await page.click('[data-tab="memory"]');
    await page.waitForFunction((memory) => document.querySelector("#mem-text")?.value === memory, remoteOverview.memory);
    const marker = "QA · 仅写入远程测试设备";
    await page.fill("#mem-text", marker);
    const saved = page.waitForResponse((r) => r.url() === `${VETERAN_URL}/api/memory` && r.request().method() === "POST");
    await page.click("#btn-save-mem");
    assert((await saved).ok(), "Remote memory write failed");
    assert((await (await page.request.get(`${VETERAN_URL}/api/overview`)).json()).memory === marker, "Remote write missing");
    assert((await (await page.request.get(`${FRESH_URL}/api/overview`)).json()).memory === localOverview.memory, "Remote write changed local memory");

    await page.click('[data-tab="switches"]');
    await page.click('[data-ch-id="email"]');
    await page.click("#btn-toggle-add-inbox");
    await page.fill("#em-addr", "remote@corp.invalid");
    await page.fill("#em-pass", "sandbox-password");
    const remoteInbox = page.waitForResponse((r) => r.url().endsWith("/api/channels/email/inboxes/add"));
    await page.click("#em-btn-save-inbox");
    assert((await remoteInbox).url().startsWith(VETERAN_URL), "Inbox discovery must run on the selected device");
    await page.locator("#em-manual-toggle").waitFor({ state: "visible" });
    await page.click("#em-btn-cancel-inbox");

    await page.click("#btn-settings");
    await page.click('[data-set-section="link"]');
    await auditLayoutGeometry(page, "Fresh: 直连设备列表");
    await clickWithAudit(page, page.locator(`[data-edit-host="${remoteId}"]`), "Fresh: 展开远程设备编辑面板");
    assert(
      (await page.locator("#edit-host-link-uri").getAttribute("type")) === "password",
      "Host link code should be masked by default"
    );
    await clickWithAudit(page, page.locator("#btn-toggle-host-link"), "Fresh: 显示远程设备连接地址");
    assert(
      (await page.locator("#edit-host-link-uri").getAttribute("type")) === "text" &&
        (await page.locator("#edit-host-link-uri").inputValue()) === VETERAN_URL,
      "Revealed host link should match the saved direct URL"
    );
    await clickWithAudit(page, page.locator("#btn-copy-host-link"), "Fresh: 复制远程设备连接地址");
    await page.fill("#edit-host-name", "测试远程设备");
    await clickWithAudit(page, page.locator("#btn-save-host-name"), "Fresh: 保存远程设备名称", {
      expectWrite: true,
      allowRemoved: true,
    });
    await page.waitForFunction(() => document.querySelector("#conn-label")?.textContent === "测试远程设备");
    await page.click(`[data-edit-host="${remoteId}"]`);
    const rmHostBtn = page.locator(`[data-rm-host="${remoteId}"]`);
    await rmHostBtn.click();
    await rmHostBtn.click();
    await page.waitForFunction(() => document.querySelector("#conn-label")?.textContent.startsWith("本机"));
    await clickWithAudit(page, page.locator('[data-edit-host="local"]'), "Fresh: 展开本机编辑面板");
    await page.fill("#edit-host-name", "我的主力机");
    await clickWithAudit(page, page.locator("#btn-save-host-name"), "Fresh: 保存本机名称", {
      expectWrite: true,
      allowRemoved: true,
    });
    await page.waitForFunction(() => document.querySelector("#conn-label")?.textContent === "我的主力机");
    await page.click('[data-edit-host="local"]');
    await page.fill("#edit-host-name", "本机");
    await page.click("#btn-save-host-name");
    await page.waitForFunction(() => document.querySelector("#conn-label")?.textContent === "本机");
    await page.click('[data-tab="memory"]');
    await page.waitForFunction((memory) => document.querySelector("#mem-text")?.value === memory, localOverview.memory);
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => document.querySelector("#conn-label")?.textContent.startsWith("本机"));
    const removed = await (await page.request.get(`${FRESH_URL}/api/hosts`)).json();
    assert(removed.active_host_id === "local" && !removed.hosts.some((host) => host.id === remoteId), "Removing current remote device did not restore local selection");
    console.log("  ✓ Direct device identity, remote-only write, reload and removal fallback verified");
  } finally {
    await page.request.post(`${VETERAN_URL}/api/memory`, { data: { content: remoteOverview.memory } });
  }

  await context.close();
  assert(pageErrors.length === 0, `Fresh page errors: ${pageErrors.join("; ")}`);
  assert(consoleErrors.length === 0, `Fresh console errors: ${consoleErrors.join("; ")}`);
}

async function runVeteranPersona(browser) {
  console.log(`\n=== [Persona 2] Veteran User + Full Button Probe + Dark Mode (${VETERAN_URL}) ===`);
  const context = await browser.newContext({ viewport: { width: 1200, height: 800 } });
  const page = await context.newPage();
  page.on("dialog", (d) => {
    d.dismiss().catch(() => {});
    throw new Error(`Forbidden native browser dialog triggered: ${d.type()} - ${d.message()}`);
  });
  const pageErrors = [];
  const consoleErrors = [];
  const unexpectedHttpErrors = [];
  let allowHttpFault = false;
  page.on("pageerror", (e) => pageErrors.push(String(e)));
  page.on("console", (m) => {
    if (m.type() === "error" && !allowHttpFault && !m.text().includes("504")) consoleErrors.push(m.text());
  });
  page.on("response", (res) => {
    if (!allowHttpFault && res.status() >= 400 && res.url().includes("/api/")) {
      unexpectedHttpErrors.push(`${res.status()} ${res.url()}`);
    }
  });

  let injectToggleFault = false;
  let injectInboxAddFault = false;
  let inboxAddAttempts = 0;
  let injectWechatSaveFault = false;
  let injectHarnessModelFault = false;
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    if (req.url().includes("/stream") || req.method() !== "POST") {
      await route.fallback();
      return;
    }
    await sleep(700);
    if (injectInboxAddFault && req.url().endsWith("/api/channels/email/inboxes/add")) {
      inboxAddAttempts++;
      await route.fulfill({
        status: 504,
        contentType: "application/json",
        body: JSON.stringify({ ok: false, error: "远程设备无响应，请确认对方在线" }),
      });
      return;
    }
    if (injectToggleFault && req.url().includes("/api/channels/email/inboxes/toggle")) {
      await route.fulfill({
        status: 504,
        contentType: "application/json",
        body: JSON.stringify({ ok: false, error: "远程设备无响应，请确认对方在线" }),
      });
      return;
    }
    if (injectWechatSaveFault && req.url().includes("/api/plugins/wechat/accounts/save")) {
      await route.fulfill({
        status: 504,
        contentType: "application/json",
        body: JSON.stringify({ ok: false, error: "模拟远端设备无响应 (504)" }),
      });
      return;
    }
    if (injectHarnessModelFault && req.url().includes("/api/harnesses/model")) {
      await route.fulfill({
        status: 504,
        contentType: "application/json",
        body: JSON.stringify({ ok: false, error: "远程设备无响应，模型切换未生效 (504)" }),
      });
      return;
    }
    await route.continue();
  });

  // Do NOT pre-set localStorage: verify veteran user automatically skips onboarding!
  await page.goto(VETERAN_URL, { waitUntil: "networkidle" });
  await sleep(900);
  assert(!(await page.locator("#onboard-overlay").isVisible()), "Veteran user with existing data must auto-skip onboarding!");
  await page.screenshot({ path: path.join(SHOT_DIR, "veteran-01-signals.png") });
  console.log("  ✓ Veteran auto-skips onboarding");

  // 1. Signals full workflow: expand card -> ack with loading -> check archived -> restore -> silent/all tabs
  await page.click('[data-feed-nav="active"]');
  await page.waitForFunction(() => document.body.innerText.includes("Q4 版本发布时间确认"), { timeout: 5000 });
  await page.locator(".sig-row").first().click();
  await page.screenshot({ path: path.join(SHOT_DIR, "veteran-02-active-signals.png") });
  await clickWithAudit(page, page.locator('[data-ack-id="dec_demo_urgent_1"]'), "Veteran: 信号标为已读", {
    expectWrite: true,
    allowRemoved: true,
  });
  await page.click('[data-feed-nav="done"]');
  await page.waitForFunction(() => document.body.innerText.includes("Q4 版本发布时间确认"), { timeout: 5000 });
  await page.click('[data-feed-nav="silent"]');
  await page.waitForFunction(() => document.body.innerText.includes("周末徒步群"), { timeout: 5000 });
  await page.click('[data-feed-nav="all"]');
  console.log("  ✓ Signals expand, ack loading, archive & silent tabs verified");

  // 2. Memory edit -> verify save button enables -> save with loading -> re-disables & persists
  await page.click('[data-tab="memory"]');
  await page.waitForSelector("#mem-text");
  assert(await page.locator("#btn-save-mem").isDisabled(), "Memory save button should start disabled");
  const origMem = await page.inputValue("#mem-text");
  await page.fill("#mem-text", `${origMem}\n- E2E 持久化验证通过`);
  assert(!(await page.locator("#btn-save-mem").isDisabled()), "Memory save button must enable on edit");
  await clickWithAudit(page, page.locator("#btn-save-mem"), "Veteran: 保存长期记忆", {
    expectWrite: true,
    expectDisabledAfter: true,
  });
  assert(await page.locator("#btn-save-mem").isDisabled(), "Memory save button must re-disable after save");
  await page.reload({ waitUntil: "networkidle" });
  await page.click('[data-tab="memory"]');
  assert((await page.inputValue("#mem-text")).includes("E2E 持久化验证通过"), "Memory edit did not persist");
  console.log("  ✓ Memory dirty-check, loading state & persistence verified");

  // 3. Email switches (loading + dot sync + 504 rollback + delete + preview expand)
  await page.click('[data-tab="switches"]');
  await page.click('[data-ch-id="email"]');
  await page.waitForSelector('label.sw:has([data-inbox-sw="inbox:icloud_demo"])');
  await page.screenshot({ path: path.join(SHOT_DIR, "veteran-03-email-list.png") });

  await page.click("#btn-toggle-add-inbox");
  await page.fill("#em-addr", "retry@corp.invalid");
  await page.fill("#em-pass", "sandbox-password");
  allowHttpFault = true;
  injectInboxAddFault = true;
  await page.locator("#em-btn-save-inbox").evaluate((button) => {
    button.click();
    button.click();
  });
  assert(await page.locator("#em-btn-save-inbox").isDisabled(), "Inbox submit must lock immediately");
  await page.waitForFunction(() => document.querySelector("#em-probe")?.textContent.includes("远程设备无响应"));
  assert(inboxAddAttempts === 1, "Double-clicking submitted twice");
  assert(!(await page.locator("#em-btn-save-inbox").isDisabled()), "Inbox submit must recover after 504");
  assert(await page.inputValue("#em-addr") === "retry@corp.invalid", "The form must retain the draft after 504");
  assert(!(await page.locator(".kv-row", { hasText: "retry@corp.invalid" }).count()), "504 created an inbox in the view");
  await page.click("#em-btn-cancel-inbox");
  injectInboxAddFault = false;
  allowHttpFault = false;

  const targetRow = page.locator(".kv-row", { has: page.locator('[data-inbox-sw="inbox:icloud_demo"]') });
  const swLabel = targetRow.locator("label.sw");
  const swInput = targetRow.locator('[data-inbox-sw="inbox:icloud_demo"]');
  const dot = targetRow.locator(".md-dot");

  await clickWithAudit(page, swLabel, "Veteran: 关闭个人收件箱开关", { expectWrite: true, inputLocator: swInput });
  assert(!(await swInput.isChecked()), "Switch should be OFF");
  assert((await dot.getAttribute("class")).includes("off"), "Dot must turn gray");

  await clickWithAudit(page, swLabel, "Veteran: 重新开启个人收件箱开关", { expectWrite: true, inputLocator: swInput });
  assert(await swInput.isChecked(), "Switch should be ON");
  assert((await dot.getAttribute("class")).includes("online"), "Dot must turn green");

  allowHttpFault = true;
  injectToggleFault = true;
  await swLabel.click();
  await targetRow.locator(".sw-sync-tag").waitFor({ state: "hidden", timeout: 5000 });
  assert(await swInput.isChecked(), "Switch MUST roll back on 504!");
  injectToggleFault = false;
  allowHttpFault = false;

  const delInboxBtn = targetRow.locator('[data-inbox-del="inbox:icloud_demo"]');
  await delInboxBtn.click();
  await clickWithAudit(page, delInboxBtn, "Veteran: 删除个人收件箱", {
    expectWrite: true,
    allowRemoved: true,
  });
  await page.waitForFunction(() => !document.body.innerText.includes("demo@icloud.com"), { timeout: 5000 });

  await clickWithAudit(page, page.locator('[data-e2e="email.preview"]'), "Veteran: 展开提醒邮件预览");
  await page.waitForSelector("#em-preview-frame[src]");
  await page.evaluate(() => {
    window.qaEmailPreview = document.querySelector("#em-preview-frame");
    window.qaEmailForm = document.querySelector("#btn-toggle-add-inbox");
  });
  await page.waitForFunction(() => document.querySelector("#btn-toggle-add-inbox") !== window.qaEmailForm, null, { timeout: 18000 });
  assert(await page.locator("#em-preview-frame").isVisible(), "Email preview collapsed on background refresh");
  assert(await page.evaluate(() => document.querySelector("#em-preview-frame") === window.qaEmailPreview), "Email preview was remounted on background refresh");
  await auditLayoutGeometry(page, "Veteran: 邮件预览");
  console.log("  ✓ Email toggle, 504 rollback, delete loading & preview verified");

  // 4. WeChat veteran full-control & persistence audit inside iframe (anti-fake-toggle + backend effect + reload + 504 rollback)
  await page.click('[data-ch-id="wechat"]');
  let wxFrame = page.frameLocator("iframe.md-plugin-frame");
  await wxFrame.locator("#sw-input-wrap").waitFor({ state: "visible", timeout: 5000 });
  assert((await wxFrame.locator("#ed-device").count()) === 0, "WeChat rename editor must not have a device input");

  // 4a. Control Coverage Gate: verify every expected visible interactive control in WeChat plugin is accounted for
  const wxControls = await wxFrame.locator("button:visible, input[type='checkbox']").evaluateAll((els) =>
    els.map((el) => el.id || el.getAttribute("data-toggle") || el.getAttribute("data-rename") || el.getAttribute("data-del") || el.textContent?.trim())
  );
  assert(wxControls.includes("sw-input") && wxControls.includes("btn-add-acct") && wxControls.includes("wx_work_demo"), `Unexpected WeChat controls: ${JSON.stringify(wxControls)}`);

  // 4b. Single-account pause toggle -> verify stays OFF -> verify backend ingest truly ignores -> verify survives full page.reload()!
  const wxToggleInput = wxFrame.locator('input[data-toggle="wx_work_demo"]');
  const wxToggleLabel = wxFrame.locator('label.sw:has(input[data-toggle="wx_work_demo"])');
  assert(await wxToggleInput.isChecked(), "WeChat work account should start enabled");
  await wxToggleLabel.click();
  await sleep(1100);
  assert(!(await wxToggleInput.isChecked()), "WeChat work account toggle snapped back to ON after pause!");

  // Backend real effect check: ingest for paused account MUST be ignored
  const ingestRes = await page.request.post(`${VETERAN_URL}/api/events/ingest`, {
    data: {
      source: "wechat",
      account: "wx_work_demo",
      chat: "测试群",
      sender: "同事",
      text: "请确认今天下午会议时间",
    },
  });
  const ingestBody = await ingestRes.json();
  assert(ingestBody.ok === true && ingestBody.ignored === true, `Paused WeChat account did NOT ignore ingest: ${JSON.stringify(ingestBody)}`);

  // Full page reload persistence check (anti-snap-back!)
  await page.reload({ waitUntil: "networkidle" });
  await page.click('[data-tab="switches"]');
  await page.click('[data-ch-id="wechat"]');
  wxFrame = page.frameLocator("iframe.md-plugin-frame");
  await wxFrame.locator('input[data-toggle="wx_work_demo"]').waitFor({ state: "attached", timeout: 5000 });
  assert(!(await wxFrame.locator('input[data-toggle="wx_work_demo"]').isChecked()), "WeChat pause state LOST after page.reload()!");

  // 504 fault injection on WeChat toggle -> must roll back to OFF
  allowHttpFault = true;
  injectWechatSaveFault = true;
  await wxFrame.locator('label.sw:has(input[data-toggle="wx_work_demo"])').click();
  await sleep(1100);
  assert(!(await wxFrame.locator('input[data-toggle="wx_work_demo"]').isChecked()), "WeChat toggle MUST roll back to OFF on 504!");
  injectWechatSaveFault = false;
  allowHttpFault = false;

  // Re-enable work account and verify persistence
  await wxFrame.locator('label.sw:has(input[data-toggle="wx_work_demo"])').click();
  await sleep(1100);
  assert(await wxFrame.locator('input[data-toggle="wx_work_demo"]').isChecked(), "WeChat toggle failed to re-enable!");

  // 4c. Rename-only flow & persistence
  await wxFrame.locator('[data-rename="wx_work_demo"]').click();
  await wxFrame.locator("#ed-label").fill("工作微信");
  await wxFrame.locator("#btn-ed-save").click();
  await wxFrame.locator("#acct-editor").waitFor({ state: "hidden", timeout: 5000 });
  await sleep(900);
  const wxBodyText = await wxFrame.locator("#accounts").textContent();
  assert(wxBodyText && wxBodyText.includes("工作微信"), "Renamed WeChat account label did not persist!");
  console.log("  ✓ WeChat full-control gate, pause persistence, backend ingest block, 504 rollback & rename verified");

  await page.click('[data-tab="feed"]');
  await page.click('[data-feed-nav="active"]');
  const ingestWechat = async (id, text, isSelf = false) => (await page.request.post(`${VETERAN_URL}/api/events/ingest`, {
    data: { source: "wechat", account: "wx_work_demo", chat: "QA 紧急场景", sender: "同事", ev_key: id, text, is_self: isSelf },
  })).json();
  for (const [id, text, isSelf] of [
    ["qa-silence", "中午吃什么？"], ["qa-mention", "@我 中午一起吃饭？"], ["qa-self", "@我 紧急！请自查", true],
  ]) {
    const result = await ingestWechat(id, text, isSelf);
    assert(result.enqueued && !result.reacted, `Unexpected alert from ${id}`);
  }
  const urgentText = "@我 紧急！支付回调 500，请在 15 分钟内给出回滚方案";
  const urgent = await ingestWechat("qa-urgent", urgentText);
  assert(urgent.enqueued && urgent.reacted && urgent.pet_mode === "silent", "Urgent mention did not trigger in quiet mode");
  const urgentSignal = page.locator("#feed-list").getByText(urgentText, { exact: true });
  await urgentSignal.waitFor({ state: "visible", timeout: 4000 });
  const repeated = await ingestWechat("qa-urgent", urgentText);
  assert(!repeated.enqueued && !repeated.reacted, "Retried message triggered a second alert");
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.click('[data-feed-nav="active"]');
  await urgentSignal.waitFor({ state: "visible", timeout: 4000 });
  assert((await urgentSignal.count()) === 1, "Urgent alert did not persist exactly once");
  console.log("  ✓ Quiet mode ignores noise and shows a single urgent signal immediately and after reload");

  // 4d. Marketplace layout geometry audit (catches wrapped tags like 已/安/装!)
  await page.click('[data-tab="switches"]');
  await page.click("#btn-open-marketplace");
  await page.waitForSelector("#ch-detail .mkt-grid");
  await auditLayoutGeometry(page, "Veteran: 插件市场");

  // 4e. Engine tab FULL interactive & persistence audit (no custom model input! select model, reasoning, reload, 504 rollback, upgrade, remote device-auth, refresh, switch, opencode config-auth)
  await page.click('[data-tab="brain"]');
  await page.waitForSelector('[data-pick-model="gpt-6.1-sol"]', { timeout: 5000 });
  assert((await page.locator("#eng-in-model").count()) === 0, "Redundant custom model input must be removed!");
  await auditLayoutGeometry(page, "Veteran: 引擎详情 (Codex)");

  // Switch model to gpt-6.1-sol -> verify loading + active class + reload persistence!
  await clickWithAudit(page, page.locator('[data-pick-model="gpt-6.1-sol"]'), "Veteran: 切换模型 gpt-6.1-sol", {
    expectWrite: true,
    allowRemoved: true,
  });
  await page.waitForSelector('[data-pick-model="gpt-6.1-sol"].active', { timeout: 5000 });

  // Switch reasoning to medium -> verify loading + active class
  await clickWithAudit(page, page.locator('[data-pick-reason="medium"]'), "Veteran: 切换推理强度 medium", {
    expectWrite: true,
    allowRemoved: true,
  });
  await page.waitForSelector('[data-pick-reason="medium"].active', { timeout: 5000 });

  // Reload and assert BOTH model and reasoning persisted!
  await page.reload({ waitUntil: "networkidle" });
  await page.click('[data-tab="brain"]');
  await page.waitForSelector('[data-pick-model="gpt-6.1-sol"].active', { timeout: 5000 });
  await page.waitForSelector('[data-pick-reason="medium"].active', { timeout: 5000 });

  // 504 fault injection on model switch -> must stay on gpt-6.1-sol!
  allowHttpFault = true;
  injectHarnessModelFault = true;
  await page.click('[data-pick-model="gpt-5.6-luna"]');
  await sleep(1000);
  assert(await page.locator('[data-pick-model="gpt-6.1-sol"].active').isVisible(), "Model switch MUST stay on gpt-6.1-sol after 504!");
  injectHarnessModelFault = false;
  allowHttpFault = false;

  // Upgrade engine button (auto-detected outdated 0.147.0 < 0.174.0!)
  const upgTxt = await page.textContent("#eng-btn-upgrade");
  assert(upgTxt && upgTxt.includes("0.174.0"), `Expected outdated upgrade badge '0.174.0', got: ${upgTxt}`);
  await clickWithAudit(page, page.locator("#eng-btn-upgrade"), "Veteran: 升级 Codex 引擎", {
    expectWrite: true,
    allowRemoved: true,
  });
  await page.waitForSelector("#eng-btn-upgrade:not(:disabled)", { timeout: 6000 });

  // Remote Device-Code OAuth login panel for Codex (verify current account + persistent state across engine switches!)
  const acctTxt = await page.textContent("#eng-account-label");
  assert(acctTxt && acctTxt.includes("demo@example.com") && acctTxt.includes("Plus"), `Current account not displayed: ${acctTxt}`);
  await clickWithAudit(page, page.locator("#eng-btn-login"), "Veteran: 发起 Codex 远程登录", {
    expectWrite: true,
    expectDisabledAfter: true,
  });
  await page.waitForSelector("#eng-device-auth-box", { state: "visible", timeout: 5000 });
  assert((await page.textContent("#eng-auth-code")).includes("DEMO-8421"), "Device auth code not displayed!");
  assert((await page.textContent("#eng-auth-url-txt")).includes("https://auth.openai.com/codex/device"), "Auth URL not displayed!");
  await clickWithAudit(page, page.locator("#eng-btn-open-auth-url"), "Veteran: 复制验证码并打开登录");
  assert((await page.textContent("#eng-btn-open-auth-url")).includes("已打开浏览器"), "Open auth button did not update status!");
  // Switch away to OpenCode and back to Codex -> login panel & code MUST persist!
  await page.click('[data-eng-id="opencode"]');
  await page.click('[data-eng-id="codex"]');
  await page.waitForSelector("#eng-device-auth-box", { state: "visible", timeout: 5000 });
  assert((await page.textContent("#eng-auth-code")).includes("DEMO-8421"), "Device auth code lost after tab switch!");
  await page.click("#eng-btn-close-auth");
  await sleep(300);

  // Refresh models button
  await clickWithAudit(page, page.locator("#eng-btn-refresh"), "Veteran: 引擎刷新模型", {
    expectWrite: true,
    allowRemoved: true,
  });
  await page.waitForSelector("#eng-btn-refresh:not(:disabled)", { timeout: 6000 });

  // Switch active engine to OpenCode -> test config-auth toggle + switch active
  await page.click('[data-eng-id="opencode"]');
  await page.waitForSelector("#eng-btn-use", { timeout: 5000 });
  await auditLayoutGeometry(page, "Veteran: 引擎详情 (OpenCode)");
  await clickWithAudit(page, page.locator("#eng-btn-cfg-auth"), "Veteran: 展开 OpenCode 账号配置");
  await page.waitForSelector("#eng-api-auth-box", { state: "visible", timeout: 3000 });
  await page.click("#eng-btn-cancel-api-auth");
  await clickWithAudit(page, page.locator("#eng-btn-use"), "Veteran: 切换当前引擎为 OpenCode", {
    expectWrite: true,
    allowRemoved: true,
  });
  await page.waitForSelector("#eng-detail .tag.ok", { timeout: 5000 });
  console.log("  ✓ Engine full workflow (no custom input, model, reasoning, reload, 504 rollback, upgrade, device-auth, refresh, opencode auth, switch) verified");

  // 5. Settings: General (Dark Mode!) + Desktop Pet + Connections (verify toast cleared on tab switch!)
  await page.click("#btn-settings");
  assert(!(await page.locator("#toast.show").isVisible()), "Toast must clear immediately on tab switch!");
  await page.click('[data-set-section="general"]');
  await page.waitForSelector('[data-theme-pick="dark"]');
  await clickWithAudit(page, page.locator('[data-theme-pick="dark"]'), "Veteran: 切换深色外观");
  await sleep(250);
  await page.screenshot({ path: path.join(SHOT_DIR, "veteran-06-dark-mode.png") });
  await page.click('[data-set-section="link"]');
  await auditLayoutGeometry(page, "Veteran: 深色设备连接");
  const ratio = await page.locator("#btn-toggle-add-dev").evaluate((el) => {
    const luminance = (color) => {
      const rgb = color.match(/\d+/g).slice(0, 3).map((v) => Number(v) / 255);
      return rgb.map((v) => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
        .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
    };
    const { color, backgroundColor } = getComputedStyle(el);
    const levels = [luminance(color), luminance(backgroundColor)];
    return (Math.max(...levels) + 0.05) / (Math.min(...levels) + 0.05);
  });
  assert(ratio >= 4.5, `Dark mode primary button contrast too low: ${ratio}`);
  console.log(`  ✓ Dark primary button contrast ${ratio.toFixed(2)}:1`);
  await page.click('[data-set-section="general"]');
  await clickWithAudit(page, page.locator('[data-theme-pick="system"]'), "Veteran: 恢复跟随系统外观");
  await clickWithAudit(page, page.locator('[data-e2e="settings.check-update"]'), "Veteran: 检查应用更新");
  await page.waitForSelector('[data-e2e="settings.check-update"]:not(:disabled)', { timeout: 5000 });

  await page.click('[data-set-section="pet"]');
  await page.waitForSelector("#set-mode-comp");
  await clickWithAudit(page, page.locator("#set-mode-comp"), "Veteran: 设置页切至实时模式", { expectWrite: true });
  await clickWithAudit(page, page.locator("#set-mode-silent"), "Veteran: 设置页切回安静模式", { expectWrite: true });

  await page.click('[data-set-section="link"]');
  await page.waitForSelector("label.sw:has(#toggle-share-local)");
  await clickWithAudit(page, page.locator("label.sw:has(#toggle-share-local)"), "Veteran: 开启共享并生成连接码", {
    expectWrite: true,
    inputLocator: page.locator("#toggle-share-local"),
  });
  await page.waitForFunction(
    () => (document.getElementById("link-generated-uri")?.value || "").startsWith("onlywhen://link?"),
    { timeout: 5000 }
  );
  await page.screenshot({ path: path.join(SHOT_DIR, "veteran-04-settings-share.png") });

  // 6. Topbar host selector
  await clickWithAudit(page, page.locator("#conn-chip"), "Veteran: 打开顶栏设备切换菜单");
  await page.waitForSelector("#host-menu.open");
  await page.screenshot({ path: path.join(SHOT_DIR, "veteran-05-host-selector.png") });
  console.log("  ✓ Settings (General/Dark/Pet/Link) & Topbar verified");

  await context.close();
  assert(pageErrors.length === 0, `Veteran page errors: ${pageErrors.join("; ")}`);
  assert(consoleErrors.length === 0, `Veteran console errors: ${consoleErrors.join("; ")}`);
  assert(unexpectedHttpErrors.length === 0, `Veteran unexpected HTTP errors: ${unexpectedHttpErrors.join("; ")}`);
}

async function main() {
  if (frozenEngineCheck) {
    assert(process.argv[3], "--frozen-engine requires a path to the bundled engine");
    await verifyFrozenEngineAfterReplacement(process.argv[3]);
    return;
  }
  fs.mkdirSync(SHOT_DIR, { recursive: true });
  const { chromium } = await import("playwright-core");
  const browser = await chromium.launch({
    headless: true,
    executablePath:
      process.env.CHROME_PATH ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  });
  try {
    await runFreshPersona(browser);
    await runVeteranPersona(browser);
    const uncovered = Array.from(discoveredE2E).filter((id) => !coveredE2E.has(id));
    assert(
      uncovered.length === 0,
      `E2E CONTRACT COVERAGE GATE FAILED — uncovered [data-e2e] controls: ${uncovered.join(", ")}`
    );
    fs.writeFileSync(AUDIT_PATH, JSON.stringify(auditLog, null, 2), "utf-8");
    const passed = auditLog.filter((x) => x.verdict === "PASS").length;
    console.log(`\nALL STRICT E2E, GEOMETRY & CONTRACT GATES PASSED! (${passed}/${auditLog.length} audited clicks, ${discoveredE2E.size - uncovered.length}/${discoveredE2E.size} discovered data-e2e contracts)`);
    console.log(`Audit log: ${AUDIT_PATH}`);
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  if (!frozenEngineCheck) fs.writeFileSync(AUDIT_PATH, JSON.stringify(auditLog, null, 2), "utf-8");
  console.error(err);
  process.exit(1);
});
