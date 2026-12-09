#!/usr/bin/env node
/**
 * OnlyWhen Live Exploratory QA Runner (Physical Real-Env + Playwright MCP + File Memory).
 *
 * Launches a completely isolated background `owhen action-server` instance on the physical
 * machine (--home e2e/qa_real_home, --port 18915) so it NEVER touches the user's daily
 * ~/.onlywhen (port 18790), while natively accessing:
 *   - Real local WeChat extraction / plugins (no re-authorization needed)
 *   - Real local LLM CLIs (opencode / codex / claude / gemini)
 *   - Real email IMAP/SMTP credentials (copied read-only from existing local config, redacted in reports)
 *
 * Runs ONE continuous end-to-end user journey from Day-0 empty state all the way through
 * real email, real LLM CLI, real WeChat, signals, memory, pet bubble, sharing, and dark mode,
 * split into 3 fresh-context stages linked by compact external file memory (e2e/explorer_memory/).
 */
import { execFileSync, spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { runImTheater } from "./im_theater.mjs";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const AGENTS_MD_PATH = path.join(ROOT, "AGENTS.md");
const WEB_DIST_DIR = path.join(ROOT, "desktop", "dist");
const VENV_OWHEN = path.join(ROOT, ".venv", "bin", "owhen");
const VENV_PYTHON = path.join(ROOT, ".venv", "bin", "python");
const QA_HOME_DIR = path.join(ROOT, "e2e", "qa_real_home");
const PERSISTENT_MEMORY_DIR = path.join(ROOT, "e2e", "explorer_memory");
const RUNS_DIR = path.join(ROOT, "e2e", "explorer_runs");
const LATEST_REPORT_PATH = path.join(ROOT, "e2e", "explorer_report.md");

function parseArgs(argv) {
  const opts = {
    scope: "all", // all | stage1 | stage2 | stage3
    focus: "",
    freshMemory: false,
    keepHome: false,
    port: Number(process.env.QA_EXPLORER_PORT || 18915),
    model: process.env.QA_EXPLORER_MODEL || "opencode-go/deepseek-v4.1-flash",
    timeoutSec: Number(process.env.QA_EXPLORER_TIMEOUT_SEC || 0),
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--scope" && argv[i + 1]) {
      opts.scope = argv[++i];
    } else if (arg === "--focus" && argv[i + 1]) {
      opts.focus = argv[++i];
    } else if (arg === "--model" && argv[i + 1]) {
      opts.model = argv[++i];
    } else if (arg === "--port" && argv[i + 1]) {
      opts.port = Number(argv[++i]) || 18915;
    } else if (arg === "--timeout-sec" && argv[i + 1]) {
      opts.timeoutSec = Number(argv[++i]) || 0;
    } else if (arg === "--fresh-memory") {
      opts.freshMemory = true;
    } else if (arg === "--keep-home") {
      opts.keepHome = true;
    } else if (arg === "--help" || arg === "-h") {
      console.log(`Usage: node e2e/explore_qa.mjs [options]

Options:
  --scope <all|stage1|stage2|stage3>  Journey stages to run (default: all)
  --focus "<text>"                    Extra focus area while keeping full curiosity
  --fresh-memory                      Reset e2e/explorer_memory before starting
  --keep-home                         Reuse existing e2e/qa_real_home instead of starting Day-0 clean
  --port <number>                     Isolated QA server port (default: 18915, never 18790)
  --model <provider/model>            OpenCode model (default: opencode-go/deepseek-v4.1-flash)
  --timeout-sec <seconds>             Timeout per stage in seconds (default: 0 = unlimited)
`);
      process.exit(0);
    }
  }
  if (opts.port === 18790) {
    throw new Error("Refusing to use port 18790 (reserved for daily OnlyWhen.app).");
  }
  return opts;
}

function sleep(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

function checkHealth(port) {
  const res = spawnSync("curl", ["-sf", `http://127.0.0.1:${port}/health`], {
    encoding: "utf-8",
    timeout: 3000,
  });
  return res.status === 0;
}

function ensureWebDist() {
  if (!fs.existsSync(path.join(WEB_DIST_DIR, "index.html"))) {
    console.log("[explorer] desktop/dist missing; building desktop frontend...");
    const res = spawnSync("npm", ["run", "build"], {
      cwd: path.join(ROOT, "desktop"),
      stdio: "inherit",
    });
    if (res.status !== 0) {
      throw new Error("Failed to build desktop/dist.");
    }
  }
}

/**
 * Read-only extraction of existing local email credentials from config/config.toml + .env.
 * Never printed to stdout; secrets are redacted before writing any final report.
 */
function loadRealEmailCredentials() {
  const py = `
import json, pathlib, tomllib
root = pathlib.Path(${JSON.stringify(ROOT)})
cfg_path = root / "config" / "config.toml"
env_path = root / ".env"
env = {}
if env_path.exists():
    for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")

out = {"available": False}
if cfg_path.exists():
    d = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    mail = d.get("mail") or {}
    imap_pw = env.get(mail.get("imap_password_env") or "TOMCAT_IMAP_PASSWORD", "")
    smtp_pw = env.get(mail.get("smtp_password_env") or "TOMCAT_SMTP_PASSWORD", "") or imap_pw
    email_addr = mail.get("imap_user") or mail.get("smtp_user") or mail.get("account") or ""
    if email_addr and (imap_pw or smtp_pw):
        out = {
            "available": True,
            "email": email_addr,
            "imap_host": mail.get("imap_host") or "",
            "imap_port": mail.get("imap_port") or 993,
            "smtp_host": mail.get("smtp_host") or "",
            "smtp_port": mail.get("smtp_port") or 465,
            "password": imap_pw or smtp_pw,
            "reminder_to": mail.get("email_to") or email_addr,
        }
print(json.dumps(out, ensure_ascii=False))
`;
  const res = spawnSync(VENV_PYTHON, ["-c", py], { encoding: "utf-8", timeout: 10_000 });
  if (res.status !== 0) return { available: false };
  try {
    return JSON.parse((res.stdout || "{}").trim());
  } catch {
    return { available: false };
  }
}

function startIsolatedOwhenServer(opts, serverLogPath) {
  ensureWebDist();

  if (!opts.keepHome) {
    console.log(`[explorer] Preparing fresh Day-0 isolated home at ${QA_HOME_DIR}...`);
    fs.rmSync(QA_HOME_DIR, { recursive: true, force: true });
  }
  fs.mkdirSync(QA_HOME_DIR, { recursive: true });

  const logFd = fs.openSync(serverLogPath, "w");
  const cmd = fs.existsSync(VENV_OWHEN) ? VENV_OWHEN : VENV_PYTHON;
  const args = fs.existsSync(VENV_OWHEN)
    ? ["--home", QA_HOME_DIR, "action-server", "--host", "127.0.0.1", "--port", String(opts.port)]
    : ["-m", "onlywhen.cli", "--home", QA_HOME_DIR, "action-server", "--host", "127.0.0.1", "--port", String(opts.port)];

  console.log(`[explorer] Starting isolated physical-machine owhen server on http://127.0.0.1:${opts.port} ...`);
  const child = spawn(cmd, args, {
    cwd: ROOT,
    env: {
      ...process.env,
      ONLYWHEN_HOME: QA_HOME_DIR,
      TOMCAT_HOME: QA_HOME_DIR,
      ONLYWHEN_WEB_DIST: WEB_DIST_DIR,
    },
    stdio: ["ignore", logFd, logFd],
  });

  let ready = false;
  for (let i = 0; i < 40; i += 1) {
    if (child.exitCode !== null) {
      break;
    }
    if (checkHealth(opts.port)) {
      ready = true;
      break;
    }
    sleep(300);
  }
  if (!ready) {
    try {
      child.kill("SIGTERM");
    } catch {
      // ignore
    }
    const logTail = fs.existsSync(serverLogPath)
      ? fs.readFileSync(serverLogPath, "utf-8").slice(-800)
      : "";
    throw new Error(`Isolated owhen server failed to start on port ${opts.port}.\n${logTail}`);
  }
  console.log(`[explorer] Isolated owhen server ready (pid=${child.pid}, daily ~/.onlywhen untouched).`);
  return { child, logFd };
}

function stopIsolatedOwhenServer(handle) {
  if (!handle) return;
  try {
    if (handle.child && handle.child.exitCode === null) {
      handle.child.kill("SIGTERM");
      sleep(400);
      if (handle.child.exitCode === null) {
        handle.child.kill("SIGKILL");
      }
    }
  } catch {
    // ignore
  }
  try {
    if (typeof handle.logFd === "number") fs.closeSync(handle.logFd);
  } catch {
    // ignore
  }
}

function extractProductStandard() {
  const raw = fs.readFileSync(AGENTS_MD_PATH, "utf-8");
  const lines = raw.split("\n");
  const kept = [];
  let include = true;
  for (const line of lines) {
    if (line.startsWith("## 1. ")) {
      include = false;
    } else if (line.startsWith("## 2. ")) {
      include = true;
    } else if (line.startsWith("## 4. ")) {
      include = false;
    }
    if (include) kept.push(line);
  }
  return kept.join("\n").trim() + "\n";
}

function copyDirRecursive(src, dst) {
  fs.mkdirSync(dst, { recursive: true });
  if (!fs.existsSync(src)) return;
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    const s = path.join(src, entry.name);
    const d = path.join(dst, entry.name);
    if (entry.isDirectory()) {
      copyDirRecursive(s, d);
    } else if (entry.isFile()) {
      fs.copyFileSync(s, d);
    }
  }
}

function initMemoryDir(memoryDir) {
  fs.mkdirSync(path.join(memoryDir, "findings"), { recursive: true });

  const memoryIndex = path.join(memoryDir, "MEMORY.md");
  if (!fs.existsSync(memoryIndex)) {
    fs.writeFileSync(
      memoryIndex,
      `# OnlyWhen 活体测试员记忆仪表盘

> 保持精简（< 150 行）。只记旅程进度、已验证规律、跨业务关联疑点与发现索引，绝不记页面瞬时状态或任何密码。

## 持续用户旅程进度
- Stage 1 (Day-0 冷启动 → 真实邮箱闭环): 未开始
- Stage 2 (真实 LLM CLI + 真实微信 + 跨业务联动): 未开始
- Stage 3 (设备共享 + 深色模式 + 破坏性收尾): 未开始

## 已确认的高频陷阱 / 跨业务规律
（暂无）

## 待下一阶段核查的疑点
（暂无）

## 发现索引
（每发现一个真实问题，在 \`memory/findings/<阶段>-<编号>-<短名>.md\` 新建独立文件并在此补一行索引）
`,
      "utf-8"
    );
  }

  const mapPath = path.join(memoryDir, "map.md");
  if (!fs.existsSync(mapPath)) {
    fs.writeFileSync(
      mapPath,
      `# OnlyWhen 全流程探索覆盖地图

> 标记格式：[ ] 未探索 | [~] 初步看过 | [x] 已深度折腾（含交互/刷新/报错检查）

## 阶段一：Day-0 新用户与真实邮箱
- [ ] 首次欢迎引导弹窗（选择本机/关闭/重进）
- [ ] Day-0 空态巡检（信号、长期记忆、通道、插件市场、引擎、设置）
- [ ] 未就绪死路检查（未配置共享时的设备连接入口）
- [ ] 邮箱表单边界（空提交 / 错误密码提示）
- [ ] 真实邮箱收件箱配置（真连 IMAP 验证并添加 + F5 持久化）
- [ ] 真实提醒邮箱配置（添加 + 预览样式 + 开关 + F5 持久化）

## 阶段二：真实 LLM CLI、真实微信与跨业务联动
- [ ] 引擎目录扫描本机真实 CLI（opencode / codex / claude 等）
- [ ] 切换真实引擎与模型 + F5 持久化
- [ ] 桌面气泡真实 AI 对话（发消息 → 等真实模型回复 → 刷新/上下文检查）
- [ ] 插件市场搜索与安装真实微信插件
- [ ] 微信通道真实状态 / 真实聊天记录接入 / 账号开关与暂停
- [ ] 长期记忆编辑 / 脏状态按钮 / F5 持久化 + 与信号/气泡联动
- [ ] 信号列表 / 转待办 / 归档 / 与已配邮箱和微信的联动状态

## 阶段三：设备共享、深色模式与破坏性收尾
- [ ] 设备共享开关 / 连接码展示 / 顶栏切换设备交互
- [ ] 深色模式全页面巡检（所有 Tab + 弹窗 + 下拉 + 右下角气泡）
- [ ] 跨页 toast 残留检查 & 写操作连点竞态检查
- [ ] 窄视口（1024x768）排版、换行、溢出检查
- [ ] 微信插件彻底卸载后侧栏/页面/状态零残留验证
`,
      "utf-8"
    );
  }
}

function setupIsolatedWorkspace(runDir, emailCreds) {
  const workspaceDir = path.join(runDir, "workspace");
  const workspaceScreenshotsDir = path.join(workspaceDir, "screenshots");
  fs.mkdirSync(workspaceScreenshotsDir, { recursive: true });

  execFileSync("git", ["init", "-q"], { cwd: workspaceDir });

  const opencodeConfig = {
    mcp: {
      servers: {
        playwright: {
          type: "local",
          command: [
            "npx",
            "-y",
            "@playwright/mcp",
            "--headless",
            "--isolated",
            "--viewport-size",
            "1440x900",
            "--image-responses",
            "omit",
            "--test-id-attribute",
            "data-e2e",
            "--output-dir",
            workspaceScreenshotsDir,
          ],
        },
      },
    },
    agents: {
      build: {
        permissions: [
          { action: "*", resource: "*", effect: "allow" },
          { action: "shell", resource: "*", effect: "deny" },
          { action: "bash", resource: "*", effect: "deny" },
          { action: "webfetch", resource: "*", effect: "deny" },
          { action: "websearch", resource: "*", effect: "deny" },
          { action: "external_directory", resource: "*", effect: "deny" },
        ],
      },
    },
  };
  fs.writeFileSync(
    path.join(workspaceDir, "opencode.json"),
    JSON.stringify(opencodeConfig, null, 2) + "\n",
    "utf-8"
  );

  fs.writeFileSync(
    path.join(workspaceDir, "PRODUCT_STANDARD.md"),
    extractProductStandard(),
    "utf-8"
  );

  if (emailCreds && emailCreds.available) {
    fs.writeFileSync(
      path.join(workspaceDir, "TEST_CREDENTIALS.json"),
      JSON.stringify(
        {
          note: "仅用于填入邮箱配置表单进行真实连接测试；严禁将 password 明文写入任何报告、记忆或截图说明中！",
          ...emailCreds,
        },
        null,
        2
      ) + "\n",
      "utf-8"
    );
  }

  return workspaceDir;
}

function buildStagePrompt(stage, opts, hasEmailCreds) {
  const baseUrl = `http://127.0.0.1:${opts.port}`;
  const focusBlock = opts.focus
    ? `\n## 本次特别关注方向\n在完成全流程好奇探索的同时，重点折腾：${opts.focus}\n`
    : "";
  const credsHint = hasEmailCreds
    ? "工作区里有 `TEST_CREDENTIALS.json`（包含真实邮箱地址、IMAP/SMTP 与授权码），可直接读取并填入界面测试真实收发；**严禁在任何 finding、MEMORY.md 或回复中泄露密码明文**。"
    : "未检测到本地真实邮箱凭据，请测邮箱空表单/错密码等边界行为并记录。";

  return `你是一位对软件充满无穷好奇心的专业黑盒测试人员，正在使用 Playwright MCP 真实操作运行在物理机隔离实例上的 OnlyWhen（\`${baseUrl}\`）。
注意：这是一个**从 Day-0 新用户一路成长为全功能老用户的单一持续旅程**，你的每个真实配置都会保留到后续操作，专门用来抓**跨业务联动 Bug**！

## 极速高覆盖执行协议（必须严格遵守！）
1. **禁止“一次推理只点一个按钮”！必须用 \`execute\` 批量连招**：
   - 在单次 \`execute\` 调用里，连续编排 **5~10 个 Playwright 动作**（例如：点击多个 Tab / 填表 / 提交 / 等待网络响应 / 刷新 / 采集 DOM 状态、toast、console 错误与 network 请求），一次性返回一个紧凑的结构化 JSON 摘要！
   - 目标：本阶段在 **6~12 次模型轮次内完成 40~80+ 次真实浏览器交互**，信息采集完整且不拖沓。
2. **截图策略（高信噪比，不浪费轮次）**：
   - 平时导航和断言全部用 \`browser_snapshot\` / \`browser_evaluate\` 打包采集；
   - 仅在关键页面、深色模式或抓到视觉/功能异常现场时，调用 \`browser_take_screenshot\` 存到 \`screenshots/${stage.id}-<nn>-<slug>.png\`，再用 \`Read\` 亲眼复核视觉细节。
3. **纯黑盒 + 先读记忆**：
   - 绝不查找或读取项目源码。
   - 开工前**先用 1 轮读完** \`memory/MEMORY.md\`、\`memory/map.md\`、\`PRODUCT_STANDARD.md\`${hasEmailCreds ? "（本阶段如涉及邮箱也读 \`TEST_CREDENTIALS.json\`）" : ""}。
4. **好奇心与跨业务验证反射**：
   - 见门就推、见钮就按，不走过场；
   - 每个写操作必验三件事：提交瞬间有没有 loading/禁用、切页后 toast/草稿有没有残留串台、\`F5\` 刷新后后端状态有没有回弹；
   - 每次大操作后调用 \`browser_console_messages\` + \`browser_network_requests\` 抓静默 4xx/5xx、JS 报错或假成功；
   - **安全红线**：绝不向外部微信好友/群聊发消息，只做本地真实记录接入/状态/开关/卸载验证；邮件只发给 \`TEST_CREDENTIALS.json\` 里的 \`reminder_to\`。
5. **轻量文件记忆与“发现即落盘”**：
   - 只记屏幕上看不出来的东西（进度、跨业务陷阱、验证结论），绝不抄流水账。
   - **一缺陷一文件**：每批探索发现问题后，**立刻**写入 \`memory/findings/${stage.id}-<nn>-<slug>.md\`（含严重级 P0/P1/P2、复现步骤、预期 vs 实际、截图路径、Console/Network 证据、违背的规范条目），同一个点最多深挖 2 次就落盘继续往后测。
   - 本阶段结束前更新 \`memory/map.md\` 和 \`memory/MEMORY.md\`（保持 < 150 行，写清留给下一阶段的跨业务线索）。
   - ${credsHint}
${focusBlock}
## 本阶段任务：${stage.title}
- 目标地址：\`${baseUrl}\`
- 本阶段必须打穿的业务闭环：
${stage.mission}

现在开始：先读取记忆与规范文件，然后用高频批量 \`execute\` 连招把本阶段业务彻底摸透，边发现边落盘 \`memory/findings/\`，最后更新 \`memory/map.md\` 与 \`memory/MEMORY.md\` 并给出简洁小结。`;
}

function getStages(scope) {
  const all = [
    {
      id: "stage1",
      title: "Stage 1 — Day-0 新用户冷启动 → 真实邮箱全链路",
      mission: `1. 打开首页体验 Day-0 欢迎引导弹窗（点选「在这台电脑上使用」并观察结果）；
2. 用批量连招快速巡检 Day-0 所有空态页面（信号、长期记忆、通道、插件市场、引擎目录、常规与外观、设备与连接），抓未就绪死路按钮、技术黑话、空表单直接保存等；
3. 在「通道 → 邮箱」先测边界（空表单提交、错密码提交，看错误提示是否友好还是暴露 HTTP 状态码）；
4. 填入 \`TEST_CREDENTIALS.json\` 中的真实邮箱与授权码，点击「验证并添加」测试真实 IMAP/SMTP 连接，添加提醒邮箱、展开预览邮件样式、切开关、按 F5 刷新确认真实持久化。`,
    },
    {
      id: "stage2",
      title: "Stage 2 — 真实 LLM CLI + AI 社交剧场（微信协议）+ 跨业务联动",
      mission: `1. 进入「引擎」页，点击重新扫描，查看物理机上真实检测到的 LLM CLI（如 opencode / codex / claude 等），切换可用引擎与模型，按 F5 刷新确认持久化；
2. 如果工作区存在 \`THEATER_LOG.md\`（AI 社交剧场已通过微信插件协议灌入的 4 幕多人群聊与私聊），**先读取 \`THEATER_LOG.md\`**，再核对 OnlyWhen 的真实表现：
   - 第 1 幕「研发摸鱼群」高噪水群是否做到 0 误报静默？
   - 第 2 幕「核心交付群」紧急 @我 线上支付故障是否触发了高优信号或提醒？
   - 第 3 幕「张总（老板）」先约明早 10 点 → 我确认 → 改期后天下午 3 点，信号/待办/跟进上下文是否准确体现最新时间？
   - 第 4 幕「商务合作群」提醒查收邮箱合同，跨通道语义是否可见？
3. 展开右下角「桌面气泡」，发送真实追问（如“刚才核心交付群有什么紧急故障？张总把评审改到什么时候了？我已配好的邮箱状态如何？”），等待真实 LLM CLI 回复，检查回复是否准确融合了剧场聊天与邮箱配置；
4. 进入「插件市场 / 通道 → 微信」，检查虚拟账号「模拟微信号（AI剧场）」状态、账号暂停开关、F5 持久化；进入「长期记忆」编辑保存并验证脏状态与持久化。`,
    },
    {
      id: "stage3",
      title: "Stage 3 — 设备共享、深色模式与破坏性收尾",
      mission: `1. 检查 \`memory/map.md\` 中所有尚未勾选 \`[x]\` 的区域优先补测；
2. 进入「设置 → 设备与连接」，测试共享开关、连接码展示、顶栏设备切换下拉、连接新设备弹窗（含乱码输入与取消重开草稿检查）；
3. 切换到**深色模式**，批量巡逻并截图核查所有核心页面（信号、记忆、邮箱通道、微信通道、插件市场、引擎、设置、弹窗与右下角桌面气泡），专抓深色穿帮、对比度与按钮换行；
4. 调窄视口（1024x768）抽查排版溢出；测试写操作快速连点竞态 & 跨页 toast 残留；
5. 最后尝试彻底卸载微信插件并刷新，验证侧栏、通道与插件市场是否干干净净零残留。`,
    },
  ];

  if (scope === "all") return all;
  const wanted = scope.split(",").map((s) => s.trim()).filter(Boolean);
  const matched = all.filter((s) => wanted.includes(s.id));
  if (!matched.length) {
    throw new Error(`Unknown --scope "${scope}". Expected one of: all, stage1, stage2, stage3 (or comma-separated).`);
  }
  return matched;
}

// High-contrast palette tuned for LIGHT background terminals.
const ANSI = {
  reset: "\x1b[0m",
  bold: "\x1b[1m",
  dim: "\x1b[2m",
  italic: "\x1b[3m",
  red: "\x1b[38;5;160m",        // deep crimson
  green: "\x1b[38;5;28m",       // deep forest green
  amber: "\x1b[38;5;130m",      // deep burnt orange / amber
  blue: "\x1b[38;5;25m",        // deep navy blue
  indigo: "\x1b[38;5;54m",      // deep indigo
  magenta: "\x1b[38;5;125m",    // deep magenta
  teal: "\x1b[38;5;24m",        // deep teal
  slate: "\x1b[38;5;242m",      // readable dark slate gray (for thinking)
};

function stripAnsi(s) {
  return s.replace(/\x1b\[[0-9;]*m/g, "");
}

/**
 * Render a crisp native PNG inline using Kitty Graphics Protocol
 * (natively supported by Herdr's Ghostty terminal core: herdr::kitty_graphics).
 */
function renderInlineScreenshot(pngPath, cols = 72, rows = 22) {
  let b64;
  try {
    b64 = fs.readFileSync(pngPath).toString("base64");
  } catch {
    return "";
  }
  const chunkSize = 4096;
  const parts = [];
  for (let i = 0; i < b64.length; i += chunkSize) {
    const chunk = b64.slice(i, i + chunkSize);
    const more = i + chunkSize < b64.length ? 1 : 0;
    if (i === 0) {
      parts.push(`\x1b_Ga=T,f=100,q=2,c=${cols},r=${rows},m=${more};${chunk}\x1b\\`);
    } else {
      parts.push(`\x1b_Gm=${more};${chunk}\x1b\\`);
    }
  }
  return parts.join("");
}

function printStageBanner(title) {
  const width = 66;
  const line = "═".repeat(width);
  console.log(
    `\n${ANSI.bold}${ANSI.blue}╔${line}╗\n║  🔍 ${title}\n╚${line}╝${ANSI.reset}\n`
  );
}

function createPrettyLinePrinter() {
  let buf = "";
  let inThinking = false;

  const formatLine = (rawLine) => {
    const clean = stripAnsi(rawLine);
    const trimmed = clean.trim();

    if (!trimmed) {
      return "";
    }
    if (trimmed.startsWith("> build ·") || trimmed.startsWith("> ")) {
      inThinking = false;
      return `\n${ANSI.bold}${ANSI.blue}━━ 🤖 ${trimmed.replace(/^>\s*/, "")} ━━${ANSI.reset}`;
    }
    if (/^Thinking:/i.test(trimmed)) {
      inThinking = true;
      const rest = trimmed.replace(/^Thinking:\s*/i, "");
      return `${ANSI.bold}${ANSI.indigo}💭 Thinking:${ANSI.reset}${rest ? ` ${ANSI.italic}${ANSI.slate}${rest}${ANSI.reset}` : ""}`;
    }
    if (trimmed.startsWith("⚙ execute")) {
      inThinking = false;
      const isShot = trimmed.includes("browser_take_screenshot");
      const preview = trimmed.length > 180 ? trimmed.slice(0, 180) + " …" : trimmed;
      if (isShot) {
        return `${ANSI.bold}${ANSI.teal}📸 ${preview}${ANSI.reset}`;
      }
      return `${ANSI.amber}⚡ ${preview}${ANSI.reset}`;
    }
    if (trimmed.startsWith("→ Read")) {
      inThinking = false;
      return `${ANSI.teal}📖 ${trimmed}${ANSI.reset}`;
    }
    if (trimmed.startsWith("← Write") || trimmed.startsWith("← Edit") || trimmed.startsWith("✎")) {
      inThinking = false;
      if (trimmed.includes("memory/findings/")) {
        return `${ANSI.bold}${ANSI.magenta}🐛 NEW FINDING  ${trimmed}${ANSI.reset}`;
      }
      if (trimmed.includes("memory/")) {
        return `${ANSI.bold}${ANSI.green}🧠 MEMORY       ${trimmed}${ANSI.reset}`;
      }
      return `${ANSI.green}✍️  ${trimmed}${ANSI.reset}`;
    }
    if (trimmed.startsWith("$ ") || trimmed.startsWith("✱ ")) {
      inThinking = false;
      return `${ANSI.amber}🔧 ${trimmed}${ANSI.reset}`;
    }
    if (trimmed.startsWith("! retrying") || /^Error:/i.test(trimmed)) {
      inThinking = false;
      return `${ANSI.bold}${ANSI.red}⚠️  ${trimmed}${ANSI.reset}`;
    }
    if (inThinking) {
      return `${ANSI.italic}${ANSI.slate}   │ ${clean}${ANSI.reset}`;
    }
    // Use default terminal foreground (dark on light terminals) for crisp readability.
    return clean;
  };

  return {
    write(chunk) {
      buf += chunk;
      const lines = buf.split("\n");
      buf = lines.pop() ?? "";
      for (const line of lines) {
        process.stdout.write(formatLine(line) + "\n");
      }
    },
    flush() {
      if (buf) {
        process.stdout.write(formatLine(buf) + "\n");
        buf = "";
      }
    },
  };
}

function startScreenshotPreviewWatcher(screenshotsDir) {
  const seen = new Map();
  if (fs.existsSync(screenshotsDir)) {
    for (const f of fs.readdirSync(screenshotsDir)) {
      if (f.endsWith(".png")) {
        try {
          seen.set(f, fs.statSync(path.join(screenshotsDir, f)).mtimeMs);
        } catch {
          // ignore
        }
      }
    }
  }

  const timer = setInterval(() => {
    if (!fs.existsSync(screenshotsDir)) return;
    let files = [];
    try {
      files = fs.readdirSync(screenshotsDir).filter((f) => f.endsWith(".png")).sort();
    } catch {
      return;
    }
    for (const f of files) {
      const full = path.join(screenshotsDir, f);
      let stat;
      try {
        stat = fs.statSync(full);
      } catch {
        continue;
      }
      if (stat.size < 1000) continue;
      const prev = seen.get(f);
      if (prev && Math.abs(prev - stat.mtimeMs) < 50) continue;
      seen.set(f, stat.mtimeMs);
      const art = renderInlineScreenshot(full, 68);
      if (art) {
        process.stdout.write(
          `\n${ANSI.bold}${ANSI.teal}┌─ 🖼️  实时截图预览: ${f} (${(stat.size / 1024).toFixed(1)} KB) ─┐${ANSI.reset}\n${art}\n${ANSI.teal}└${"─".repeat(52)}┘${ANSI.reset}\n\n`
        );
      }
    }
  }, 1500);

  return () => clearInterval(timer);
}

function runStage(stage, workspaceDir, logsDir, opts, hasEmailCreds) {
  return new Promise((resolve) => {
    printStageBanner(stage.title);
    const prompt = buildStagePrompt(stage, opts, hasEmailCreds);
    const started = Date.now();
    fs.mkdirSync(logsDir, { recursive: true });
    const logStream = fs.createWriteStream(path.join(logsDir, `${stage.id}.log`), { flags: "w" });
    const printer = createPrettyLinePrinter();
    const stopShotWatcher = startScreenshotPreviewWatcher(path.join(workspaceDir, "screenshots"));

    const child = spawn(
      "opencode",
      [
        "run",
        "-m",
        opts.model,
        "--standalone",
        "--archived",
        "--auto",
        "--thinking",
        "--title",
        `OnlyWhen QA Explorer - ${stage.id}`,
        prompt,
      ],
      {
        cwd: workspaceDir,
        stdio: ["ignore", "pipe", "pipe"],
      }
    );

    let stdout = "";
    let stderr = "";
    let timedOut = false;
    let timer = null;
    if (opts.timeoutSec > 0) {
      timer = setTimeout(() => {
        timedOut = true;
        try {
          child.kill("SIGTERM");
        } catch {
          // ignore
        }
      }, opts.timeoutSec * 1000);
    }

    child.stdout.on("data", (chunk) => {
      const s = chunk.toString("utf-8");
      stdout += s;
      printer.write(s);
      logStream.write(stripAnsi(s));
    });
    child.stderr.on("data", (chunk) => {
      const s = chunk.toString("utf-8");
      stderr += s;
      printer.write(s);
      logStream.write(stripAnsi(s));
    });

    child.on("close", (code) => {
      if (timer) clearTimeout(timer);
      stopShotWatcher();
      printer.flush();
      logStream.end();
      const elapsedSec = ((Date.now() - started) / 1000).toFixed(1);
      const pwActionCount = (stdout.match(/tools\.playwright\.browser_/g) || []).length;
      const status = code ?? (timedOut ? 143 : 1);

      if (status !== 0) {
        const errText = (stderr || stdout || "unknown error").trim();
        console.error(
          `\n${ANSI.bold}${ANSI.red}✖ [${stage.id}] exited with code ${status} (${elapsedSec}s, ~${pwActionCount} playwright calls)${ANSI.reset}`
        );
        resolve({
          ok: false,
          elapsedSec,
          pwActionCount,
          summary: `> 本阶段异常退出（exit=${status}，耗时 ${elapsedSec}s，约 ${pwActionCount} 次 Playwright 操作，详见 \`logs/${stage.id}.log\`）：\n> ${errText.slice(-800).replace(/\n/g, "\n> ")}`,
        });
        return;
      }

      console.log(
        `\n${ANSI.bold}${ANSI.green}✔ [${stage.id}] Finished in ${elapsedSec}s (~${pwActionCount} Playwright operations)${ANSI.reset}`
      );
      resolve({
        ok: true,
        elapsedSec,
        pwActionCount,
        summary: stdout.trim(),
      });
    });
  });
}

function syncMemoryBack(workspaceMemoryDir, persistentMemoryDir) {
  fs.rmSync(persistentMemoryDir, { recursive: true, force: true });
  copyDirRecursive(workspaceMemoryDir, persistentMemoryDir);
}

function redactSecrets(text, secrets) {
  let out = text;
  for (const s of secrets) {
    if (s && s.length >= 4) {
      out = out.split(s).join("[REDACTED]");
    }
  }
  return out;
}

function compileReport(runId, opts, stageResults, memoryDir, screenshotsDir, reportPath, secrets) {
  const readOrEmpty = (p) => (fs.existsSync(p) ? fs.readFileSync(p, "utf-8").trim() : "（空）");
  const findingsDir = path.join(memoryDir, "findings");
  const findingFiles = fs.existsSync(findingsDir)
    ? fs
        .readdirSync(findingsDir)
        .filter((f) => f.endsWith(".md"))
        .sort()
    : [];

  const screenshots = fs.existsSync(screenshotsDir)
    ? fs
        .readdirSync(screenshotsDir)
        .filter((f) => /\.(png|jpg|jpeg|webp)$/i.test(f))
        .sort()
    : [];

  const totalPwActions = stageResults.reduce((acc, r) => acc + (r.pwActionCount || 0), 0);

  const sections = [
    `# OnlyWhen 物理机全真活体探索 QA 报告`,
    "",
    `- **Run ID**：\`${runId}\``,
    `- **生成时间**：${new Date().toISOString()}`,
    `- **探索模型**：\`${opts.model}\``,
    `- **运行实例**：物理机独立隔离实例 \`http://127.0.0.1:${opts.port}\`（\`--home e2e/qa_real_home\`，未触碰 \`~/.onlywhen\`）`,
    `- **探索范围**：\`${opts.scope}\`${opts.focus ? `（重点关注：${opts.focus}）` : ""}`,
    `- **累计 Playwright 操作数**：约 **${totalPwActions}** 次`,
    `- **证据截图目录**：\`e2e/explorer_runs/${runId}/screenshots/\`（共 ${screenshots.length} 张）`,
    `- **持久化记忆目录**：\`e2e/explorer_memory/\``,
    `- **累计独立缺陷单**：${findingFiles.length} 条`,
    "",
    "---",
    "",
    "## 一、独立缺陷单（Findings）",
    "",
  ];

  if (!findingFiles.length) {
    sections.push("（本轮未记录任何独立缺陷单）", "");
  } else {
    for (const file of findingFiles) {
      const content = readOrEmpty(path.join(findingsDir, file));
      sections.push(`### \`findings/${file}\``, "", content, "", "---", "");
    }
  }

  sections.push(
    "## 二、测试员记忆仪表盘（MEMORY.md）",
    "",
    readOrEmpty(path.join(memoryDir, "MEMORY.md")),
    "",
    "---",
    "",
    "## 三、探索覆盖地图（map.md）",
    "",
    readOrEmpty(path.join(memoryDir, "map.md")),
    "",
    "---",
    "",
    "## 四、各阶段执行摘要",
    ""
  );

  for (const r of stageResults) {
    sections.push(
      `### ${r.title}（${r.ok ? "成功" : "异常"}，${r.elapsedSec}s，约 ${r.pwActionCount} 次操作）`,
      "",
      r.summary || "（无输出）",
      ""
    );
  }

  const finalText = redactSecrets(sections.join("\n"), secrets);
  fs.writeFileSync(reportPath, finalText, "utf-8");
  fs.writeFileSync(LATEST_REPORT_PATH, finalText, "utf-8");

  // Also redact any accidental secret leak in persisted memory files.
  if (secrets.length) {
    for (const rel of ["MEMORY.md", "map.md"]) {
      const p = path.join(memoryDir, rel);
      if (fs.existsSync(p)) {
        fs.writeFileSync(p, redactSecrets(fs.readFileSync(p, "utf-8"), secrets), "utf-8");
      }
    }
    for (const f of findingFiles) {
      const p = path.join(findingsDir, f);
      fs.writeFileSync(p, redactSecrets(fs.readFileSync(p, "utf-8"), secrets), "utf-8");
    }
  }

  return {
    findingCount: findingFiles.length,
    screenshotCount: screenshots.length,
    totalPwActions,
  };
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const stages = getStages(opts.scope);

  if (opts.freshMemory) {
    console.log("[explorer] Resetting persistent explorer memory (--fresh-memory)...");
    fs.rmSync(PERSISTENT_MEMORY_DIR, { recursive: true, force: true });
  }
  initMemoryDir(PERSISTENT_MEMORY_DIR);

  const emailCreds = loadRealEmailCredentials();
  const secrets = emailCreds.password ? [emailCreds.password] : [];
  console.log(
    `[explorer] Real email credentials detected: ${emailCreds.available ? "YES (copied read-only, will be redacted in reports)" : "NO"}`
  );

  const runId = new Date().toISOString().replace(/[:.]/g, "-");
  const runDir = path.join(RUNS_DIR, runId);
  const screenshotsDir = path.join(runDir, "screenshots");
  const logsDir = path.join(runDir, "logs");
  fs.mkdirSync(logsDir, { recursive: true });

  const serverHandle = startIsolatedOwhenServer(opts, path.join(logsDir, "owhen-server.log"));

  const cleanup = () => stopIsolatedOwhenServer(serverHandle);
  process.on("SIGINT", () => {
    cleanup();
    process.exit(130);
  });
  process.on("SIGTERM", () => {
    cleanup();
    process.exit(143);
  });

  try {
    const workspaceDir = setupIsolatedWorkspace(runDir, emailCreds);
    const workspaceMemoryDir = path.join(workspaceDir, "memory");
    const workspaceScreenshotsDir = path.join(workspaceDir, "screenshots");

    copyDirRecursive(PERSISTENT_MEMORY_DIR, workspaceMemoryDir);

    const stageResults = [];
    for (const stage of stages) {
      if (stage.id === "stage2") {
        // Ensure WeChat plugin is installed in the isolated instance before streaming the AI IM Theater.
        try {
          await fetch(`http://127.0.0.1:${opts.port}/api/plugins/install`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ id: "wechat" }),
          });
        } catch {
          // ignore if already installed
        }
        await runImTheater({
          port: opts.port,
          outputLogPath: path.join(workspaceDir, "THEATER_LOG.md"),
          model: opts.model,
        });
      }
      const res = await runStage(stage, workspaceDir, logsDir, opts, Boolean(emailCreds.available));
      stageResults.push({ ...stage, ...res });
      syncMemoryBack(workspaceMemoryDir, PERSISTENT_MEMORY_DIR);
      copyDirRecursive(workspaceScreenshotsDir, screenshotsDir);
    }

    // Remove ephemeral TEST_CREDENTIALS.json from scratch workspace after run completes.
    fs.rmSync(path.join(workspaceDir, "TEST_CREDENTIALS.json"), { force: true });

    const runReportPath = path.join(runDir, "report.md");
    const stats = compileReport(
      runId,
      opts,
      stageResults,
      PERSISTENT_MEMORY_DIR,
      screenshotsDir,
      runReportPath,
      secrets
    );

    console.log(`\n[explorer] Done!`);
    console.log(
      `[explorer] Playwright ops: ~${stats.totalPwActions} | Findings: ${stats.findingCount} | Screenshots: ${stats.screenshotCount}`
    );
    console.log(`[explorer] Latest report: ${LATEST_REPORT_PATH}`);
    console.log(`[explorer] Run archive:   ${runDir}`);
  } finally {
    cleanup();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
