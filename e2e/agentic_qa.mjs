/**
 * Agentic Exploratory QA Runner powered by opencode-go/deepseek-v4.1-flash (multimodal).
 *
 * Combines:
 * 1) Dynamic Interaction Probe logs (e2e/interaction_audit.json) to detect dead buttons,
 *    missing loading states, and stuck disabled controls;
 * 2) Real Light + Dark mode screenshots from Day-0 Fresh and Veteran sandboxes;
 * 3) AGENTS.md product philosophy & copywriting standard.
 */
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(".");
const SHOT_DIR = path.join(ROOT, "e2e/screenshots");
const AUDIT_PATH = path.join(ROOT, "e2e/interaction_audit.json");
const REPORT_PATH = path.join(ROOT, "e2e/qa_report.md");
const AGENTS_MD = fs.readFileSync(path.join(ROOT, "AGENTS.md"), "utf-8");
const MODEL = process.env.QA_MODEL || "opencode-go/deepseek-v4.1-flash";

function loadAuditSummary() {
  if (!fs.existsSync(AUDIT_PATH)) return "（未找到动态交互探针日志）";
  try {
    const items = JSON.parse(fs.readFileSync(AUDIT_PATH, "utf-8"));
    return items
      .map(
        (x) =>
          `- [${x.verdict}] ${x.label} | APIs=${x.requests.map((r) => `${r.method} ${r.url}`).join(",") || "none"} | loading=${x.sawLoading} | domChanged=${x.domChanged} | stuckDisabled=${x.stuckDisabled}`
      )
      .join("\n");
  } catch {
    return "（探针日志解析失败）";
  }
}

function runVisionAudit(batchTitle, files, personaContext, includeAuditLog = false) {
  const existing = files
    .map((f) => path.join(SHOT_DIR, f))
    .filter((p) => fs.existsSync(p));
  if (!existing.length) return `（跳过：未找到 ${batchTitle} 截图）`;

  const promptParts = [
    `你是一位极其挑剔的桌面端产品 QA 评审员，正在对 OnlyWhen 桌面端进行「${batchTitle}」多模态 + 动态交互联合走查。`,
    "重要：只基于附带的截图与下方提供的规范/日志直接评审输出，禁止调用任何文件搜索或终端工具。",
    `用户画像：${personaContext}`,
    "",
    "请严格对照下方项目产品规范（AGENTS.md）审视附带的真实界面截图：",
    "```markdown",
    AGENTS_MD.trim(),
    "```",
  ];

  if (includeAuditLog) {
    promptParts.push(
      "",
      "以下是本轮自动化动态交互探针（650-700ms 模拟延迟下）的真实点击记录，请一并检查是否有遗漏的加载态或交互风险：",
      "```text",
      loadAuditSummary(),
      "```"
    );
  }

  promptParts.push(
    "",
    "请只输出真实、具体、可执行的发现，按以下格式输出（如果某级别无问题就写「无」）：",
    "- **P0（功能/状态/布局缺陷）**",
    "- **P1（违背产品规范）**",
    "- **P2（可继续做减法的打磨建议，最多 3 条）**",
    "",
    "要求：用简洁中文，直接点出具体截图名和具体控件/文案，不要客套或夸奖。"
  );

  const args = ["run", "-m", MODEL, "--archived"];
  for (const imgPath of existing) args.push("-f", imgPath);
  args.push(promptParts.join("\n"));

  console.log(`[agentic-qa] Auditing ${batchTitle} (${existing.length} screenshots) via ${MODEL}...`);
  const res = spawnSync("opencode", args, {
    cwd: SHOT_DIR,
    encoding: "utf-8",
    timeout: 120_000,
    maxBuffer: 10 * 1024 * 1024,
  });

  if (res.status !== 0) {
    const err = (res.stderr || res.stdout || "unknown error").trim();
    return `> 评审调用失败（exit=${res.status}）：${err.slice(0, 400)}`;
  }
  return (res.stdout || "").trim() || "（模型未返回内容）";
}

function main() {
  const batches = [
    {
      title: "新用户首屏与通道（Day-0）",
      persona: "第一次安装打开 OnlyWhen 的全新用户，空数据、0 配置",
      files: [
        "fresh-01-onboarding.png",
        "fresh-02-memory-empty.png",
        "fresh-03-email-empty.png",
        "fresh-04-wechat.png",
      ],
      includeAuditLog: false,
    },
    {
      title: "新用户插件市场、引擎与连接（Day-0）",
      persona: "第一次探索插件、引擎目录和设备连接的新用户",
      files: [
        "fresh-05-marketplace.png",
        "fresh-06-engines.png",
        "fresh-07-settings-link.png",
      ],
      includeAuditLog: false,
    },
    {
      title: "老用户全工作流、深色模式与动态交互探针（Veteran）",
      persona: "已积累信号、记忆、多邮箱与已配置共享的老用户（含深色模式与交互探针日志）",
      files: [
        "veteran-01-signals.png",
        "veteran-02-active-signals.png",
        "veteran-03-email-list.png",
        "veteran-04-settings-share.png",
        "veteran-05-host-selector.png",
        "veteran-06-dark-mode.png",
      ],
      includeAuditLog: true,
    },
  ];

  const sections = [
    `# OnlyWhen Agentic QA 体检报告（含动态交互探针）`,
    "",
    `- **生成时间**：${new Date().toISOString()}`,
    `- **多模态评审模型**：\`${MODEL}\``,
    `- **动态交互探针日志**：\`e2e/interaction_audit.json\``,
    "",
  ];

  for (const b of batches) {
    const out = runVisionAudit(b.title, b.files, b.persona, b.includeAuditLog);
    sections.push(`## ${b.title}`, "", out, "");
  }

  fs.writeFileSync(REPORT_PATH, sections.join("\n"), "utf-8");
  console.log(`\n[agentic-qa] Report written to ${REPORT_PATH}`);
}

main();
