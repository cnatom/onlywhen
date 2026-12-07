import { invoke } from "@tauri-apps/api/core";

const DEFAULT_SERVER = "http://127.0.0.1:18790";

function getServerUrl(): string {
  return (localStorage.getItem("ow_server_url") || DEFAULT_SERVER).replace(/\/+$/, "");
}
function getServerToken(): string {
  return localStorage.getItem("ow_server_token") || "";
}

async function api<T = any>(path: string, body?: Record<string, unknown>): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getServerToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  const opts: RequestInit = { headers };
  if (body !== undefined) {
    opts.method = "POST";
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(`${getServerUrl()}${path}`, opts);
  const data = await res.json();
  if (!res.ok || data.ok === false) throw new Error(data.error || `HTTP ${res.status}`);
  return data as T;
}

function toast(msg: string) {
  const el = document.getElementById("toast")!;
  el.textContent = msg;
  el.classList.add("show");
  window.setTimeout(() => el.classList.remove("show"), 2200);
}

function esc(s: unknown): string {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c] || c)
  );
}

// Sidebar tab switching
document.querySelectorAll<HTMLButtonElement>(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => {
    const tab = btn.dataset.tab!;
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${tab}`));
  });
});

// Mode segmented control
const modeSilent = document.getElementById("mode-silent")!;
const modeComp = document.getElementById("mode-companion")!;
async function setPetMode(mode: "silent" | "companion") {
  try {
    await api("/api/pet/mode", { mode });
    modeSilent.classList.toggle("active", mode === "silent");
    modeComp.classList.toggle("active", mode === "companion");
    document.getElementById("status-title")!.textContent =
      mode === "companion" ? "话痨陪聊中" : "正在安静守护";
    toast(mode === "companion" ? "已切换到话痨模式" : "已切换到静默守护");
  } catch (e: any) {
    toast(e.message);
  }
}
modeSilent.addEventListener("click", () => setPetMode("silent"));
modeComp.addEventListener("click", () => setPetMode("companion"));

// Friendly labels for normal users
const OUTPUT_LABELS: Record<string, { title: string; sub: string }> = {
  pet: { title: "桌面小气泡", sub: "在屏幕角落弹出简短气泡提醒" },
  email: { title: "邮箱提醒", sub: "将重要事项整理成邮件卡片发送" },
  weixin: { title: "微信提醒", sub: "通过外部微信桥接发送消息" },
  html: { title: "本地记录", sub: "保存所有重要记录供随时回看" },
  telegram: { title: "Telegram", sub: "同步推送到 Telegram" },
  webhook: { title: "Webhook", sub: "推送到自定义接口" },
};

const INPUT_LABELS: Record<string, { title: string; sub: string }> = {
  wechat: { title: "微信", sub: "监听微信新消息并沉淀长期记忆" },
  email: { title: "邮箱", sub: "监听收件箱与你的邮件回复" },
};

async function loadAll() {
  const dot = document.getElementById("conn-dot")!;
  const lbl = document.getElementById("conn-label")!;
  const isRemote = getServerUrl() !== DEFAULT_SERVER;

  try {
    const [overview, outsData, harData, petMeta] = await Promise.all([
      api("/api/overview"),
      api("/api/outputs"),
      api("/api/harnesses"),
      api("/api/pet/pets"),
    ]);

    dot.classList.add("ok");
    const link = overview.link || {};
    if (link.paired && link.role === "companion") {
      lbl.textContent = "已连远程大脑（中继）";
    } else if (isRemote) {
      lbl.textContent = "远程电脑";
    } else {
      lbl.textContent = "本机运行";
    }

    const mode = petMeta.mode === "companion" ? "companion" : "silent";
    modeSilent.classList.toggle("active", mode === "silent");
    modeComp.classList.toggle("active", mode === "companion");
    document.getElementById("status-title")!.textContent =
      mode === "companion" ? "话痨陪聊中" : "正在安静守护";

    const decisions: any[] = overview.decisions || [];
    const silentOnes = decisions.filter((d) => d.decision === "silent");
    const spokenOnes = decisions.filter((d) => d.decision === "speak");
    const loops: any[] = overview.loops || [];

    document.getElementById("status-sub")!.textContent =
      `已替你过滤 ${silentOnes.length} 条杂音，留出 ${loops.length + spokenOnes.length} 件值得看的事。`;
    document.getElementById("silent-summary")!.textContent =
      `查看替我挡掉的消息 (${silentOnes.length})`;

    // Today cards (loops + spoken decisions)
    const todayEl = document.getElementById("today-list")!;
    const cards: string[] = [];
    for (const l of loops) {
      cards.push(`
        <div class="signal-card">
          <div class="signal-title">${esc(l.what)}</div>
          <div class="signal-body">${esc(l.who ? `相关人：${l.who}` : "待办提醒")}${l.due ? ` · 截止 ${esc(l.due)}` : ""}</div>
          <div class="signal-actions">
            <button class="apple-btn primary" data-close-loop="${esc(l.id)}">已完成</button>
            <button class="apple-btn" data-snooze-loop="${esc(l.id)}">明天再说</button>
          </div>
        </div>`);
    }
    for (const d of spokenOnes.slice(0, 8)) {
      cards.push(`
        <div class="signal-card">
          <div class="signal-title">${esc(d.message_subject || "重要提醒")}</div>
          <div class="signal-body">${esc(d.reason || "")}</div>
          <div class="signal-actions">
            <button class="apple-btn" data-vote-id="${esc(d.id)}" data-vote="helpful">有用</button>
            <button class="apple-btn ghost" data-vote-id="${esc(d.id)}" data-vote="noisy">以后少提醒这类</button>
          </div>
        </div>`);
    }
    todayEl.innerHTML = cards.length
      ? cards.join("")
      : `<div class="empty-state">此刻一切安静，没有需要你操心的事。</div>`;

    // Bind Today actions
    todayEl.querySelectorAll<HTMLButtonElement>("[data-close-loop]").forEach((b) =>
      b.addEventListener("click", async () => {
        await api("/api/loops/close", { id: b.dataset.closeLoop });
        toast("已标记完成");
        loadAll();
      })
    );
    todayEl.querySelectorAll<HTMLButtonElement>("[data-snooze-loop]").forEach((b) =>
      b.addEventListener("click", async () => {
        await api("/api/loops/snooze", { id: b.dataset.snoozeLoop, hours: 24 });
        toast("已延后至明天");
        loadAll();
      })
    );
    todayEl.querySelectorAll<HTMLButtonElement>("[data-vote-id]").forEach((b) =>
      b.addEventListener("click", async () => {
        await api("/api/decisions/feedback", { decision_id: b.dataset.voteId, vote: b.dataset.vote });
        toast(b.dataset.vote === "noisy" ? "记住了，以后这类会更安静" : "感谢反馈");
        loadAll();
      })
    );

    // Silent disclosure list
    const sEl = document.getElementById("silent-list")!;
    sEl.innerHTML = silentOnes.length
      ? silentOnes.slice(0, 15).map((d) => `
          <div class="group-row">
            <div>
              <div class="row-title">${esc(d.message_subject || d.trigger_kind || "已静默")}</div>
              <div class="row-sub">${esc(d.reason || "无需打扰")}</div>
            </div>
          </div>`).join("")
      : `<div class="group-row"><div class="row-sub">暂无已过滤记录</div></div>`;

    // Inputs
    const inEl = document.getElementById("list-inputs")!;
    inEl.innerHTML = (outsData.inputs || []).map((inp: any) => {
      const meta = INPUT_LABELS[inp.name] || { title: inp.label || inp.name, sub: "外部输入源" };
      return `
        <div class="group-row">
          <div>
            <div class="row-title">${esc(meta.title)}</div>
            <div class="row-sub">${esc(meta.sub)}</div>
          </div>
          <label class="apple-switch">
            <input type="checkbox" data-in-sw="${esc(inp.name)}" ${inp.enabled ? "checked" : ""}>
            <span class="apple-slider"></span>
          </label>
        </div>`;
    }).join("");
    inEl.querySelectorAll<HTMLInputElement>("[data-in-sw]").forEach((cb) =>
      cb.addEventListener("change", async () => {
        await api("/api/inputs/toggle", { name: cb.dataset.inSw, enabled: cb.checked });
        toast(cb.checked ? "已开启" : "已关闭");
      })
    );

    // Outputs (show pet, email, weixin, html cleanly)
    const outEl = document.getElementById("list-outputs")!;
    const primaryNames = ["pet", "email", "weixin", "html"];
    const sortedOuts = (outsData.outputs || [])
      .filter((o: any) => primaryNames.includes(o.name) || o.configured)
      .sort((a: any, b: any) => primaryNames.indexOf(a.name) - primaryNames.indexOf(b.name));
    outEl.innerHTML = sortedOuts.map((o: any) => {
      const meta = OUTPUT_LABELS[o.name] || { title: o.label, sub: "" };
      return `
        <div class="group-row">
          <div>
            <div class="row-title">${esc(meta.title)}</div>
            <div class="row-sub">${esc(meta.sub)}</div>
          </div>
          <label class="apple-switch">
            <input type="checkbox" data-out-sw="${esc(o.name)}" ${o.enabled ? "checked" : ""}>
            <span class="apple-slider"></span>
          </label>
        </div>`;
    }).join("");
    outEl.querySelectorAll<HTMLInputElement>("[data-out-sw]").forEach((cb) =>
      cb.addEventListener("change", async () => {
        await api("/api/outputs/toggle", { name: cb.dataset.outSw, enabled: cb.checked });
        if (cb.dataset.outSw === "pet") {
          try { await invoke("set_pet_visible", { visible: cb.checked }); } catch {}
        }
        toast(cb.checked ? "已开启" : "已关闭");
      })
    );

    // Harnesses (human-friendly brain picker)
    const harEl = document.getElementById("list-harnesses")!;
    harEl.innerHTML = (harData.harnesses || []).map((h: any) => {
      const active = h.name === harData.active;
      const status = h.installed ? (h.authenticated ? "已就绪" : "需要登录") : "未安装";
      return `
        <div class="group-row" style="cursor:pointer;" data-use-har="${esc(h.name)}">
          <div>
            <div class="row-title">${esc(h.label)}</div>
            <div class="row-sub">${esc(status)}</div>
          </div>
          <div>${active ? '<span class="check-mark">✓</span>' : ""}</div>
        </div>`;
    }).join("");
    harEl.querySelectorAll<HTMLElement>("[data-use-har]").forEach((row) =>
      row.addEventListener("click", async () => {
        await api("/api/harnesses/use", { provider: row.dataset.useHar });
        toast("已切换判断大脑");
        loadAll();
      })
    );

    // Memory
    (document.getElementById("mem-text") as HTMLTextAreaElement).value = overview.memory || "";
  } catch {
    dot.classList.remove("ok");
    lbl.textContent = "未连接到后台服务";
    document.getElementById("status-sub")!.textContent =
      "请确认本机 OnlyWhen 后台已启动（owhen action-server），或在「记忆与设置」中配置远程地址。";
  }
}

document.getElementById("btn-save-mem")!.addEventListener("click", async () => {
  try {
    const content = (document.getElementById("mem-text") as HTMLTextAreaElement).value;
    await api("/api/memory", { content });
    toast("已保存记忆");
  } catch (e: any) {
    toast(e.message);
  }
});

// Pet window toggle
const petToggle = document.getElementById("toggle-pet-win") as HTMLInputElement;
invoke<boolean>("get_pet_visible").then((v) => { petToggle.checked = v; }).catch(() => {});
petToggle.addEventListener("change", () => {
  invoke("set_pet_visible", { visible: petToggle.checked }).catch(() => {});
});

// Remote connection settings
const srvUrlInput = document.getElementById("srv-url") as HTMLInputElement;
const srvTokInput = document.getElementById("srv-token") as HTMLInputElement;
srvUrlInput.value = getServerUrl();
srvTokInput.value = getServerToken();

document.getElementById("btn-save-conn")!.addEventListener("click", () => {
  localStorage.setItem("ow_server_url", srvUrlInput.value.trim() || DEFAULT_SERVER);
  localStorage.setItem("ow_server_token", srvTokInput.value.trim());
  toast("已保存连接地址");
  loadAll();
});
document.getElementById("btn-reset-conn")!.addEventListener("click", () => {
  localStorage.removeItem("ow_server_url");
  localStorage.removeItem("ow_server_token");
  srvUrlInput.value = DEFAULT_SERVER;
  srvTokInput.value = "";
  toast("已恢复本机连接");
  loadAll();
});

loadAll();
window.setInterval(loadAll, 15000);
