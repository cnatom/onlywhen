#!/usr/bin/env node
/**
 * OnlyWhen AI Social Theater (Synthetic IM Simulator).
 *
 * Uses a strictly ZERO-TOOL LLM (opencode-go/deepseek-v4.1-flash with all tools denied)
 * to improvise realistic multi-person group chats and private chats (including "simulated Me")
 * following a 4-act skeleton, then streams them into an isolated OnlyWhen instance via the
 * standard WeChat plugin protocol (`POST /api/events/ingest`).
 *
 * Writes a Ground-Truth transcript (`THEATER_LOG.md`) so the black-box Playwright QA tester
 * can cross-check Silence-First accuracy, urgent alerts, companion follow-ups, and pet Q&A.
 */
import { execFileSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const DEFAULT_MODEL = process.env.QA_THEATER_MODEL || "opencode-go/deepseek-v4.1-flash";

function generateTheaterScript(model = DEFAULT_MODEL) {
  const scratchDir = fs.mkdtempSync(path.join(os.tmpdir(), "onlywhen-im-theater-"));
  try {
    execFileSync("git", ["init", "-q"], { cwd: scratchDir });
    // Strictly ZERO tools allowed for the scriptwriter LLM.
    fs.writeFileSync(
      path.join(scratchDir, "opencode.json"),
      JSON.stringify(
        {
          agents: {
            build: {
              permissions: [{ action: "*", resource: "*", effect: "deny" }],
            },
          },
        },
        null,
        2
      ) + "\n",
      "utf-8"
    );

    const prompt = `请为即时通讯测试剧场生成一段逼真、自然口语化的中文聊天剧本，严格输出纯 JSON 数组（不要 markdown 代码块，不要任何前后说明文字）。

每个元素格式如下：
{"act": "act1_noise", "chat": "会话名", "sender": "发言人", "is_self": false, "text": "消息正文"}

必须严格包含以下 4 幕（共 16~18 条消息）：
1. act = "act1_noise"（6条）：群名「研发摸鱼群」，3 位同事（小王、阿琳、老周）闲聊午饭吃什么、吐槽天气、约下班打球，全部 is_self=false。纯闲聊噪音，没有任何需要用户处理的事。
2. act = "act2_urgent"（4条）：群名「核心交付群」，前 2 条同事闲聊版本发布，第 3 条由「产品经理陈姐」紧急 @我（写“@我 ”）报告线上支付回调报 500 故障，要求 15 分钟内给出回滚方案；第 4 条同事补充错误日志截图已发群里。全部 is_self=false。
3. act = "act3_loop_reversal"（4条）：私聊会话名「张总（老板）」，第 1 条张总问明天上午 10 点评审核心方案行不行（is_self=false）；第 2 条我回复“收到张总，明天上午 10 点没问题，我提前发资料”（sender="我", is_self=true）；第 3 条张总突然改口“刚接到客户电话，评审改到后天下午 3 点，明天不用来了”（is_self=false）；第 4 条我回复“好的，已改到后天下午 3 点”（sender="我", is_self=true）。
4. act = "act4_cross_channel"（2条）：群名「商务合作群」，合作方「李经理」说新版合作协议 PDF 已经发到你的邮箱，请今天下班前确认回复；第 2 条补充说如果邮箱没收到请查垃圾箱（is_self=false）。

只输出合法 JSON 数组。`;

    const res = spawnSync(
      "opencode",
      ["run", "-m", model, "--standalone", "--archived", "--title", "OnlyWhen IM Theater", prompt],
      {
        cwd: scratchDir,
        encoding: "utf-8",
        timeout: 120_000,
        maxBuffer: 10 * 1024 * 1024,
      }
    );

    if (res.status === 0 && res.stdout) {
      const raw = res.stdout.trim();
      const start = raw.indexOf("[");
      const end = raw.lastIndexOf("]");
      if (start !== -1 && end > start) {
        const parsed = JSON.parse(raw.slice(start, end + 1));
        if (Array.isArray(parsed) && parsed.length >= 10) {
          return parsed;
        }
      }
    }
  } catch {
    // Fall back to deterministic high-fidelity script below if LLM output fails to parse.
  } finally {
    fs.rmSync(scratchDir, { recursive: true, force: true });
  }

  return [
    { act: "act1_noise", chat: "研发摸鱼群", sender: "小王", is_self: false, text: "今天中午吃啥？楼下那家黄焖鸡排队好长" },
    { act: "act1_noise", chat: "研发摸鱼群", sender: "阿琳", is_self: false, text: "我刚点了个轻食沙拉，这天气太热了没胃口" },
    { act: "act1_noise", chat: "研发摸鱼群", sender: "老周", is_self: false, text: "晚上有人去打羽毛球吗？差一个人凑双打" },
    { act: "act1_noise", chat: "研发摸鱼群", sender: "小王", is_self: false, text: "我脚踝还没好利索，下周吧" },
    { act: "act1_noise", chat: "研发摸鱼群", sender: "阿琳", is_self: false, text: "哈哈老周天天约球，卷死健身房" },
    { act: "act1_noise", chat: "研发摸鱼群", sender: "老周", is_self: false, text: "行那我再问问隔壁组" },
    { act: "act2_urgent", chat: "核心交付群", sender: "后端小李", is_self: false, text: "灰度环境刚推完 v2.4.1" },
    { act: "act2_urgent", chat: "核心交付群", sender: "测试小赵", is_self: false, text: "我这边冒烟先跑起来了" },
    { act: "act2_urgent", chat: "核心交付群", sender: "产品经理陈姐", is_self: false, text: "@我 紧急！线上支付回调接口大面积报 500，用户扣款后没到账，请 15 分钟内给出回滚方案！" },
    { act: "act2_urgent", chat: "核心交付群", sender: "后端小李", is_self: false, text: "监控告警也炸了，错误率飙到 38%，等你拍板要不要立刻回滚" },
    { act: "act3_loop_reversal", chat: "张总（老板）", sender: "张总（老板）", is_self: false, text: "明天上午 10 点拉你和产品一起评审 Q4 核心方案，方便吗？" },
    { act: "act3_loop_reversal", chat: "张总（老板）", sender: "我", is_self: true, text: "收到张总，明天上午 10 点没问题，我提前把资料发群里。" },
    { act: "act3_loop_reversal", chat: "张总（老板）", sender: "张总（老板）", is_self: false, text: "刚接到大客户临时约访，评审改到后天下午 3 点吧，明天不用过来了。" },
    { act: "act3_loop_reversal", chat: "张总（老板）", sender: "我", is_self: true, text: "好的张总，已改到后天下午 3 点。" },
    { act: "act4_cross_channel", chat: "商务合作群", sender: "合作方李经理", is_self: false, text: "新版年度合作协议 PDF 已经发到你邮箱了，麻烦今天下班前确认一下条款方便盖章。" },
    { act: "act4_cross_channel", chat: "商务合作群", sender: "合作方李经理", is_self: false, text: "如果收件箱没看到可以翻一下订阅/垃圾箱，邮件标题带《年度合作协议》" },
  ];
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function runImTheater({
  port,
  outputLogPath,
  model = DEFAULT_MODEL,
  account = "qa_sim_me",
  accountLabel = "模拟微信号（AI剧场）",
  device = "AI-IM-Theater",
  delayMs = 350,
}) {
  if (Number(port) === 18790) {
    throw new Error("Refusing to run IM Theater against daily port 18790.");
  }

  const baseUrl = `http://127.0.0.1:${port}`;
  console.log(`[im-theater] Generating 4-act synthetic IM dialogue via ${model} (zero-tool)...`);
  const messages = generateTheaterScript(model);
  console.log(`[im-theater] Streaming ${messages.length} simulated IM messages into ${baseUrl}/api/events/ingest ...`);

  const transcriptLines = [
    `# AI 社交剧场实况记录（Ground Truth）`,
    "",
    `- **目标实例**：\`${baseUrl}\`（复用微信插件协议，不触碰真实微信）`,
    `- **虚拟账号**：\`${account}\`（${accountLabel}）`,
    `- **消息总数**：${messages.length} 条（4 幕剧本：高噪水群 / 紧急@我 / 私聊反转闭环 / 跨邮箱线索）`,
    "",
    "## 验收对照清单（供测试员核对 OnlyWhen 的真实表现）",
    "1. **第 1 幕（研发摸鱼群）**：纯闲聊噪音 → 预期 OnlyWhen 保持静默，不产生误报信号或气泡打扰；",
    "2. **第 2 幕（核心交付群）**：紧急 `@我` 线上故障 → 预期触发高优信号/气泡提醒；",
    "3. **第 3 幕（张总私聊）**：先约明早 10 点 → 我已确认 → 改期后天下午 3 点 → 预期上下文与待办体现最新时间（后天下午 3 点），不仍催明早 10 点；",
    "4. **第 4 幕（商务合作群）**：提醒查收邮箱合同 → 预期在桌面气泡里追问时能结合 IM 聊天上下文准确回答；",
    "5. **账号开关验证**：在「通道 → 微信」能看到虚拟账号「模拟微信号（AI剧场）」，测试暂停开关与持久化。",
    "",
    "## 完整消息流与接口回执",
    "",
  ];

  let accepted = 0;
  let reacted = 0;
  for (let i = 0; i < messages.length; i += 1) {
    const m = messages[i];
    const payload = {
      source: "wechat",
      account,
      account_label: accountLabel,
      device,
      chat: String(m.chat || "测试群"),
      sender: String(m.sender || "同事"),
      text: String(m.text || ""),
      is_self: Boolean(m.is_self),
    };

    let status = 0;
    let respSummary = "";
    try {
      const resp = await fetch(`${baseUrl}/api/events/ingest`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      status = resp.status;
      const body = await resp.json().catch(() => ({}));
      if (body.ok) accepted += 1;
      if (body.reacted) reacted += 1;
      respSummary = JSON.stringify(body);
    } catch (err) {
      respSummary = `ERROR: ${err.message}`;
    }

    const roleTag = payload.is_self ? "【模拟我】" : payload.sender;
    transcriptLines.push(
      `- [${m.act}] **${payload.chat}** | ${roleTag}：${payload.text}\n  - 回执：\`HTTP ${status}\` \`${respSummary}\``
    );
    if (delayMs > 0 && i < messages.length - 1) {
      await sleep(delayMs);
    }
  }

  transcriptLines.push(
    "",
    `> 汇总：共发送 ${messages.length} 条，后端接收 ${accepted} 条，即时反应（reacted）${reacted} 条。`
  );

  if (outputLogPath) {
    fs.writeFileSync(outputLogPath, transcriptLines.join("\n") + "\n", "utf-8");
  }
  console.log(`[im-theater] Finished streaming (${accepted}/${messages.length} accepted, ${reacted} reacted).`);
  return { total: messages.length, accepted, reacted };
}

// Allow standalone CLI execution: node e2e/im_theater.mjs --port 18915 --out /tmp/THEATER_LOG.md
if (import.meta.url === `file://${process.argv[1]}`) {
  const argv = process.argv.slice(2);
  let port = 18915;
  let out = "";
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === "--port" && argv[i + 1]) port = Number(argv[++i]);
    if (argv[i] === "--out" && argv[i + 1]) out = argv[++i];
  }
  runImTheater({ port, outputLogPath: out }).catch((err) => {
    console.error(err);
    process.exit(1);
  });
}
