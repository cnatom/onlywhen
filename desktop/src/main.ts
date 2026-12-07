import { invoke } from "@tauri-apps/api/core";

const DEFAULT_SERVER = "http://127.0.0.1:18790";

const ICONS = {
  mail: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/></svg>`,
  plugin: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>`,
  cpu: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>`,
  globe: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>`,
};

type ThemePref = "system" | "light" | "dark";
type SettingSection = "general" | "pet" | "link";
type FeedNav = "chat" | "active" | "silent" | "all";

let currentTab = "feed";
let activeFeedNav: FeedNav = "chat";
let activeChannelId = "";
let mountedPluginKey = "";
let activeSettingSection: SettingSection = "general";
let activeLinkSubTab: "join" | "init" | "direct" = "join";

let cachedOverview: any = null;
let cachedOutsData: any = null;
let cachedPetMode: "silent" | "companion" = "silent";
let cachedPetVisible = true;
let cachedEmailCfg: any = null;
let petMessages: any[] = [];
let petThinking = false;
let chatStream: EventSource | null = null;

function getServerUrl(): string {
  return (localStorage.getItem("ow_server_url") || DEFAULT_SERVER).replace(/\/+$/, "");
}
function getServerToken(): string {
  return localStorage.getItem("ow_server_token") || "";
}
function getTheme(): ThemePref {
  const v = localStorage.getItem("ow_theme");
  return v === "light" || v === "dark" ? v : "system";
}
function applyTheme(t: ThemePref) {
  localStorage.setItem("ow_theme", t);
  if (t === "light" || t === "dark") {
    document.documentElement.setAttribute("data-theme", t);
  } else {
    document.documentElement.removeAttribute("data-theme");
  }
  const frame = document.querySelector<HTMLIFrameElement>(".md-plugin-frame");
  try {
    frame?.contentWindow?.postMessage({ type: "onlywhen:theme", theme: t }, "*");
  } catch {}
}
applyTheme(getTheme());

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
  window.setTimeout(() => el.classList.remove("show"), 2000);
}

function esc(s: unknown): string {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c] || c)
  );
}

// Navigation: topbar tabs + settings button + connection chip
const stageEl = document.getElementById("main-stage")!;
const settingsBtn = document.getElementById("btn-settings")!;

function switchView(tab: string) {
  currentTab = tab;
  document.querySelectorAll<HTMLButtonElement>(".tab-pill").forEach((b) =>
    b.classList.toggle("active", b.dataset.tab === tab)
  );
  settingsBtn.classList.toggle("active", tab === "settings");
  document.querySelectorAll<HTMLElement>(".pane").forEach((p) =>
    p.classList.toggle("active", p.id === `pane-${tab}`)
  );
  stageEl.classList.toggle("split-mode", tab === "feed" || tab === "switches" || tab === "settings");
  if (tab === "settings") renderSettingsDetail();
  if (tab === "switches" && cachedOutsData) renderChannelsView(cachedOutsData);
  if (tab === "feed" && cachedOverview) renderFeed(cachedOverview);
}

document.querySelectorAll<HTMLButtonElement>(".tab-pill").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.tab!));
});

settingsBtn.addEventListener("click", () => {
  switchView("settings");
});

document.getElementById("conn-chip")!.addEventListener("click", () => {
  activeSettingSection = "link";
  updateSettingsSidebar();
  switchView("settings");
});

// Feed left sidebar navigation (Pet Chat / Active / Silent / All)
document.querySelectorAll<HTMLButtonElement>("[data-feed-nav]").forEach((btn) => {
  btn.addEventListener("click", () => {
    activeFeedNav = (btn.dataset.feedNav as FeedNav) || "chat";
    document.querySelectorAll("[data-feed-nav]").forEach((b) => b.classList.toggle("active", b === btn));
    if (cachedOverview) renderFeed(cachedOverview);
  });
});

// Core Desktop Pet Mode switch (topbar + settings synced)
const modeSilent = document.getElementById("mode-silent")!;
const modeComp = document.getElementById("mode-companion")!;
async function setPetMode(mode: "silent" | "companion") {
  const prev = cachedPetMode;
  cachedPetMode = mode;
  modeSilent.classList.toggle("active", mode === "silent");
  modeComp.classList.toggle("active", mode === "companion");
  if (currentTab === "settings" && activeSettingSection === "pet") renderSettingsDetail();
  toast(mode === "companion" ? "已切至实时模式" : "已切至安静模式");
  try {
    await api("/api/pet/mode", { mode });
  } catch (e: any) {
    cachedPetMode = prev;
    modeSilent.classList.toggle("active", prev === "silent");
    modeComp.classList.toggle("active", prev === "companion");
    if (currentTab === "settings" && activeSettingSection === "pet") renderSettingsDetail();
    toast(e.message);
  }
}
modeSilent.addEventListener("click", () => setPetMode("silent"));
modeComp.addEventListener("click", () => setPetMode("companion"));

// Core Pet window toggle button in topbar
const petBtn = document.getElementById("btn-pet-toggle")!;
invoke<boolean>("get_pet_visible")
  .then((v) => {
    cachedPetVisible = v;
    petBtn.classList.toggle("active", v);
  })
  .catch(() => {});

async function setPetVisible(next: boolean) {
  cachedPetVisible = next;
  petBtn.classList.toggle("active", next);
  try {
    await invoke("set_pet_visible", { visible: next });
  } catch {}
  try {
    await api("/api/outputs/toggle", { name: "pet", enabled: next });
  } catch {}
}

petBtn.addEventListener("click", () => {
  setPetVisible(!petBtn.classList.contains("active"));
});

document.getElementById("btn-refresh")!.addEventListener("click", () => {
  mountedPluginKey = "";
  loadAll();
  toast("已刷新");
});

// Listen for toast / refresh notifications from plugin iframes
window.addEventListener("message", (ev) => {
  const data = ev.data;
  if (data && typeof data === "object" && data.type === "onlywhen:toast") {
    if (data.message) toast(String(data.message));
    if (data.refresh) loadAll();
  }
});

// =========================================================================
// 1. 信号 (Master-Detail: ChatGPT-style Pet Chat + Generic Signals/Loops)
// =========================================================================
function fmtTime(ts: number): string {
  if (!ts) return "";
  try {
    const d = new Date(ts * 1000);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

function mergePetMessages(incoming: any[]) {
  const map = new Map<string, any>();
  for (const m of petMessages) {
    if (m && m.id) map.set(String(m.id), m);
  }
  for (const m of incoming || []) {
    if (m && m.id) map.set(String(m.id), m);
  }
  petMessages = Array.from(map.values())
    .sort((a, b) => Number(a.ts || 0) - Number(b.ts || 0))
    .slice(-120);
}

function renderPetChat(scrollToBottom = false) {
  const detail = document.getElementById("feed-detail")!;
  const existingInput = detail.querySelector<HTMLTextAreaElement>("#chat-input");
  const draftText = existingInput ? existingInput.value : "";
  const wasFocused = existingInput && document.activeElement === existingInput;

  const msgHtml = petMessages.length
    ? petMessages
        .map((m) => {
          const tStr = fmtTime(Number(m.ts || 0));
          if (m.role === "user") {
            return `<div class="msg-row user">
              <div class="msg-user-bubble">${esc(m.text)}</div>
              ${tStr ? `<div class="msg-meta">${esc(tStr)}</div>` : ""}
            </div>`;
          }
          const q = m.quote;
          let quoteHtml = "";
          if (q && typeof q === "object" && (q.snippet || q.context)) {
            const meta = [q.source_label || q.source, q.context, q.sender].filter(Boolean).join(" · ");
            quoteHtml = `<div class="quote-card" title="点击展开或收起原文">
              <div class="quote-meta"><span>↳</span><span>${esc(meta)}</span></div>
              ${q.snippet ? `<div class="quote-text">${esc(q.snippet)}</div>` : ""}
            </div>`;
          }
          return `<div class="msg-row pet">
            <div class="msg-pet-wrap">
              ${quoteHtml}
              <div class="msg-pet-text">${esc(m.text)}</div>
              ${tStr ? `<div class="msg-meta">${esc(tStr)}</div>` : ""}
            </div>
          </div>`;
        })
        .join("")
    : `<div class="chat-empty">
        <div class="chat-empty-title">和你的桌面宠物聊聊</div>
        <div>监听到的重要消息会带引用出现在这里，你也可以随时发消息或直接回复悬浮气泡。</div>
      </div>`;

  const thinkingHtml = petThinking ? `<div class="msg-row pet"><div class="msg-thinking">思考中…</div></div>` : "";

  detail.innerHTML = `
    <div class="chat-shell">
      <div class="chat-scroll" id="chat-scroll">
        <div class="chat-thread">
          ${msgHtml}
          ${thinkingHtml}
        </div>
      </div>
      <div class="chat-composer-wrap">
        <form class="chat-composer" id="chat-form">
          <textarea class="chat-input" id="chat-input" rows="1" placeholder="给宠物发消息…（Enter 发送，Shift+Enter 换行）"></textarea>
          <button class="chat-send-btn" type="submit" title="发送">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 19V5M5 12l7-7 7 7"/></svg>
          </button>
        </form>
      </div>
    </div>
  `;

  detail.querySelectorAll<HTMLElement>(".quote-card").forEach((card) =>
    card.addEventListener("click", () => card.classList.toggle("expanded"))
  );

  const input = document.getElementById("chat-input") as HTMLTextAreaElement;
  if (draftText) input.value = draftText;
  if (wasFocused) input.focus();

  const submitReply = async () => {
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    const optId = `pm_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
    mergePetMessages([{ id: optId, role: "user", text, ts: Date.now() / 1000 }]);
    petThinking = true;
    renderPetChat(true);
    try {
      await api("/api/pet/reply", { text, msg_id: optId });
    } catch (e: any) {
      petThinking = false;
      toast(e.message);
      renderPetChat(true);
    }
  };

  document.getElementById("chat-form")!.addEventListener("submit", (e) => {
    e.preventDefault();
    submitReply();
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      submitReply();
    }
  });

  if (scrollToBottom || petMessages.length > 0) {
    const sc = document.getElementById("chat-scroll");
    if (sc) sc.scrollTop = sc.scrollHeight;
  }
}

function connectPetChatStream() {
  if (chatStream) {
    try { chatStream.close(); } catch {}
    chatStream = null;
  }
  const es = new EventSource(`${getServerUrl()}/api/pet/stream`);
  chatStream = es;
  es.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === "bubble" && msg.text) {
        petThinking = false;
        mergePetMessages([
          {
            id: msg.msg_id || `pm_sse_${Math.round((msg.ts || Date.now() / 1000) * 1000)}`,
            role: "pet",
            text: msg.text,
            title: msg.title || "OnlyWhen",
            ts: msg.ts || Date.now() / 1000,
            quote: msg.quote || null,
          },
        ]);
        if (currentTab === "feed" && activeFeedNav === "chat") renderPetChat(true);
      } else if (msg.type === "chat" && msg.message) {
        mergePetMessages([msg.message]);
        if (msg.message.role === "user") petThinking = true;
        if (currentTab === "feed" && activeFeedNav === "chat") renderPetChat(true);
      }
    } catch {}
  };
  es.onerror = () => {
    es.close();
    chatStream = null;
    window.setTimeout(connectPetChatStream, 3500);
  };
}

function renderFeed(overview: any) {
  const loops: any[] = overview.loops || [];
  const decisions: any[] = overview.decisions || [];
  const spoken = decisions.filter((d) => d.decision === "speak");
  const spokenActive = spoken.filter((d) => !d.acknowledged);
  const silent = decisions.filter((d) => d.decision === "silent");

  const activeCount = loops.length + spokenActive.length;
  document.getElementById("badge-feed")!.textContent = String(activeCount);
  document.getElementById("cnt-active")!.textContent = String(activeCount);
  document.getElementById("cnt-silent")!.textContent = String(silent.length);
  document.getElementById("cnt-all")!.textContent = String(loops.length + decisions.length);

  if (Array.isArray(overview.pet_messages)) {
    mergePetMessages(overview.pet_messages);
  }

  if (activeFeedNav === "chat") {
    renderPetChat(false);
    return;
  }

  const rows: string[] = [];
  if (activeFeedNav === "active" || activeFeedNav === "all") {
    for (const l of loops) {
      rows.push(`
        <div class="sig-row">
          <div class="sig-main">
            <div class="sig-head">
              <span class="tag blue">待办</span>
              <span class="sig-title">${esc(l.what)}</span>
            </div>
            <div class="sig-desc">${esc(l.who || "我")}${l.due ? ` · 截止 ${esc(l.due)}` : ""}</div>
          </div>
          <div class="sig-acts">
            <button class="btn sm primary" data-close-loop="${esc(l.id)}">完成</button>
            <button class="btn sm" data-snooze-loop="${esc(l.id)}">明天</button>
          </div>
        </div>`);
    }
    const listToShow = activeFeedNav === "active" ? spokenActive : spoken;
    for (const d of listToShow) {
      const isAck = Boolean(d.acknowledged);
      const subj = d.message_subject || "重要提醒";
      rows.push(`
        <div class="sig-row">
          <div class="sig-main">
            <div class="sig-head">
              <span class="tag ${isAck ? "" : "ok"}">${esc(d.trigger_kind || "signal")}</span>
              ${isAck ? `<span class="tag">已读</span>` : ""}
              <span class="sig-title">${esc(subj)}</span>
            </div>
            <div class="sig-desc">${esc(d.reason || "")}</div>
          </div>
          ${
            isAck
              ? ""
              : `<div class="sig-acts">
            <button class="btn sm" data-ack-id="${esc(d.id)}">已读</button>
            <button class="btn sm" data-toloop-id="${esc(d.id)}" data-toloop-what="${esc(subj)}" data-toloop-who="${esc(d.trigger_kind || "")}">转待办</button>
          </div>`
          }
        </div>`);
    }
  }
  if (activeFeedNav === "silent" || activeFeedNav === "all") {
    for (const d of silent) {
      rows.push(`
        <div class="sig-row">
          <div class="sig-main">
            <div class="sig-head">
              <span class="tag">已静默</span>
              <span class="sig-title">${esc(d.message_subject || d.trigger_kind || "信号")}</span>
            </div>
            <div class="sig-desc">${esc(d.reason || "无需打扰，已沉淀入记忆")}</div>
          </div>
        </div>`);
    }
  }

  const titleMap: Record<string, string> = {
    active: "待处理信号与待办",
    silent: "已静默记录",
    all: "全部信号记录",
  };
  const detail = document.getElementById("feed-detail")!;
  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head" style="margin-bottom:14px;">
        <div>
          <div class="detail-title">${titleMap[activeFeedNav] || "信号"}</div>
          <div class="detail-sub">已过滤 ${silent.length} 条噪音 · 保留 ${activeCount} 条待关注</div>
        </div>
      </div>
      <div class="list-grid" id="feed-list">${rows.length ? rows.join("") : `<div class="empty">当前分类下暂无记录</div>`}</div>
    </div>
  `;

  const el = document.getElementById("feed-list")!;

  el.querySelectorAll<HTMLButtonElement>("[data-close-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.closeLoop!;
      if (cachedOverview) {
        cachedOverview.loops = (cachedOverview.loops || []).filter((x: any) => String(x.id) !== id);
        renderFeed(cachedOverview);
      }
      toast("已完成");
      try {
        await api("/api/loops/close", { id });
      } catch (e: any) {
        toast(e.message);
        loadAll();
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-snooze-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.snoozeLoop!;
      if (cachedOverview) {
        cachedOverview.loops = (cachedOverview.loops || []).filter((x: any) => String(x.id) !== id);
        renderFeed(cachedOverview);
      }
      toast("已延后 24h");
      try {
        await api("/api/loops/snooze", { id, hours: 24 });
      } catch (e: any) {
        toast(e.message);
        loadAll();
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-ack-id]").forEach((b) =>
    b.addEventListener("click", async () => {
      const decId = b.dataset.ackId!;
      if (cachedOverview) {
        for (const d of cachedOverview.decisions || []) {
          if (String(d.id) === decId) d.acknowledged = true;
        }
        renderFeed(cachedOverview);
      }
      toast("已标为已读");
      try {
        await api("/api/decisions/ack", { decision_id: decId });
      } catch (e: any) {
        toast(e.message);
        loadAll();
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-toloop-id]").forEach((b) =>
    b.addEventListener("click", async () => {
      const decId = b.dataset.toloopId!;
      const what = b.dataset.toloopWhat || "";
      const who = b.dataset.toloopWho || "";
      if (cachedOverview) {
        for (const d of cachedOverview.decisions || []) {
          if (String(d.id) === decId) d.acknowledged = true;
        }
        cachedOverview.loops = [
          { id: `opt-${decId}`, who: who || "我", what, due: null },
          ...(cachedOverview.loops || []),
        ];
        renderFeed(cachedOverview);
      }
      toast("已转为待办");
      try {
        await api("/api/decisions/to-loop", { decision_id: decId, what, who });
      } catch (e: any) {
        toast(e.message);
        loadAll();
      }
    })
  );
}

// =========================================================================
// 2. 通道 (Master-Detail: Generic Plugin Host + Built-in Email & HTML Archive)
// =========================================================================
function dotClassForInput(inp: any): string {
  if (!inp.enabled) return "off";
  const accts: any[] = inp.accounts || [];
  if (accts.some((a) => a.status === "online")) return "online";
  if (accts.some((a) => a.status === "idle")) return "idle";
  return accts.length ? "online" : "off";
}

function renderChannelsView(outsData: any) {
  const inputsList: any[] = outsData.inputs || [];
  const outputsList: any[] = outsData.outputs || [];
  const htmlOut = outputsList.find((o) => o.name === "html");

  const sidebar = document.getElementById("ch-sidebar")!;
  if (!activeChannelId || (!inputsList.some((x) => x.name === activeChannelId) && activeChannelId !== "html")) {
    activeChannelId = inputsList[0]?.name || (htmlOut ? "html" : "");
  }

  const pluginItems = inputsList
    .map((inp) => {
      const icon = inp.name === "email" ? ICONS.mail : ICONS.plugin;
      const dotCls = dotClassForInput(inp);
      return `<button class="md-item ${activeChannelId === inp.name ? "active" : ""}" data-ch-id="${esc(inp.name)}" type="button">
        <span class="md-icon">${icon}</span>
        <span class="md-label">${esc(inp.label || inp.name)}</span>
        <span class="md-dot ${dotCls}"></span>
      </button>`;
    })
    .join("");

  const archiveSection = htmlOut
    ? `<div class="md-group">本地归档</div>
       <button class="md-item ${activeChannelId === "html" ? "active" : ""}" data-ch-id="html" type="button">
         <span class="md-icon">${ICONS.globe}</span>
         <span class="md-label">本地记录流</span>
         <span class="md-dot ${htmlOut.enabled ? "online" : "off"}"></span>
       </button>`
    : "";

  sidebar.innerHTML = `
    <div class="md-head">通道</div>
    <div class="md-group">消息插件</div>
    ${pluginItems}
    ${archiveSection}
  `;

  sidebar.querySelectorAll<HTMLButtonElement>("[data-ch-id]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const nextId = btn.dataset.chId!;
      if (nextId !== activeChannelId) {
        activeChannelId = nextId;
        mountedPluginKey = "";
        renderChannelsView(outsData);
      }
    })
  );

  renderChannelDetail(inputsList, outputsList);
}

async function renderChannelDetail(inputsList: any[], outputsList: any[]) {
  const detail = document.getElementById("ch-detail")!;
  const inp = inputsList.find((x) => x.name === activeChannelId);

  // Case A: Any plugin providing its own UI (generic host — zero plugin-specific branching)
  if (inp?.has_ui && inp.ui_url) {
    const key = `${inp.name}:${inp.ui_url}`;
    if (mountedPluginKey === key && detail.querySelector("iframe.md-plugin-frame")) {
      return;
    }
    mountedPluginKey = key;
    const src = `${getServerUrl()}${inp.ui_url}?theme=${encodeURIComponent(getTheme())}`;
    detail.innerHTML = `<iframe class="md-plugin-frame" src="${esc(src)}" title="${esc(inp.label || inp.name)}"></iframe>`;
    return;
  }

  mountedPluginKey = "";

  // Case B: Built-in Email channel (unified Input IMAP + Output SMTP)
  if (inp && inp.name === "email") {
    const emailOut = outputsList.find((o) => o.name === "email");
    const accts: any[] = inp.accounts || [];
    if (!cachedEmailCfg) {
      try {
        cachedEmailCfg = await api("/api/channels/config");
      } catch {}
    }
    const presets: Record<string, any> = cachedEmailCfg?.mail_presets || {};
    const curEmail = cachedEmailCfg?.email || {};
    const presetOpts = Object.entries(presets)
      .map(([k, v]: [string, any]) => `<option value="${esc(k)}">${esc(v.label)}</option>`)
      .join("");

    const acctRows = accts.length
      ? accts
          .map(
            (a) => `<div class="kv-row">
              <div class="kv-left">
                <div class="kv-name"><span class="md-dot ${a.status === "online" ? "online" : "idle"}"></span>${esc(a.label || a.id)}</div>
                <div class="kv-desc">${esc(a.role || "")}</div>
              </div>
              <span class="kv-val">${esc(a.status === "online" ? "正常" : a.status || "")}</span>
            </div>`
          )
          .join("")
      : `<div class="kv-row"><div class="kv-desc">尚未连接邮箱账号</div></div>`;

    detail.innerHTML = `
      <div class="detail-page">
        <div class="detail-head">
          <div>
            <div class="detail-title">邮箱</div>
            <div class="detail-sub">收件箱 IMAP 监听与重要信号邮件提醒</div>
          </div>
          <label class="sw" title="启用或暂停收件箱监听">
            <input type="checkbox" id="em-sw-in" ${inp.enabled ? "checked" : ""}>
            <span class="sw-track"></span>
          </label>
        </div>

        <div class="detail-sec" style="margin-top:0;">
          <div class="detail-sec-head">收发与提醒</div>
          <div class="kv-row">
            <div class="kv-left">
              <div class="kv-name">邮件卡片推送</div>
              <div class="kv-desc">将需要跟进的高优信号以结构化卡片发到邮箱</div>
            </div>
            <div class="kv-right">
              ${emailOut?.configured ? `<button class="btn sm" id="em-btn-out-test" type="button">发送测试</button>` : ""}
              <label class="sw">
                <input type="checkbox" id="em-sw-out" ${emailOut?.enabled ? "checked" : ""}>
                <span class="sw-track"></span>
              </label>
            </div>
          </div>
        </div>

        <div class="detail-sec">
          <div class="detail-sec-head">已连接账号</div>
          ${acctRows}
        </div>

        <div class="detail-sec">
          <div class="detail-sec-head">连接配置</div>
          <div class="form-block">
            <div>
              <div class="field-lbl">邮箱服务商</div>
              <select class="field-in" id="em-preset">${presetOpts}</select>
              <div class="hint-box" id="em-hint"></div>
            </div>
            <div class="form-row-2">
              <div>
                <div class="field-lbl">邮箱地址</div>
                <input class="field-in" id="em-addr" type="email" value="${esc(curEmail.address || "")}" placeholder="you@icloud.com">
              </div>
              <div>
                <div class="field-lbl">授权码 / 应用专用密码</div>
                <input class="field-in" id="em-pass" type="password" placeholder="留空保持原密码">
              </div>
            </div>
            <div id="em-custom-fields" style="display:none;">
              <div class="form-row-2">
                <div>
                  <div class="field-lbl">SMTP 主机</div>
                  <input class="field-in" id="em-smtp-host" value="${esc(curEmail.smtp_host || "")}" placeholder="smtp.example.com">
                </div>
                <div>
                  <div class="field-lbl">SMTP 端口</div>
                  <input class="field-in" id="em-smtp-port" value="${esc(curEmail.smtp_port || 465)}" placeholder="465">
                </div>
              </div>
              <div style="margin-top:10px;">
                <div class="field-lbl">IMAP 主机</div>
                <input class="field-in" id="em-imap-host" value="${esc(curEmail.imap_host || "")}" placeholder="imap.example.com">
              </div>
            </div>
            <div style="display:flex;gap:8px;justify-content:flex-end;">
              <button class="btn" id="em-btn-probe" type="button">测试连接</button>
              <button class="btn primary" id="em-btn-save" type="button">保存并启用</button>
            </div>
            <div class="probe-out" id="em-probe"></div>
          </div>
        </div>
      </div>
    `;

    const sel = document.getElementById("em-preset") as HTMLSelectElement;
    const syncHint = () => {
      const p = presets[sel.value];
      document.getElementById("em-hint")!.textContent = p ? p.hint_zh || p.hint_en || "" : "";
      document.getElementById("em-custom-fields")!.style.display = sel.value === "custom" ? "block" : "none";
    };
    sel.addEventListener("change", syncHint);
    syncHint();

    document.getElementById("em-sw-in")?.addEventListener("change", async (ev) => {
      const cb = ev.target as HTMLInputElement;
      inp.enabled = cb.checked;
      toast(cb.checked ? "已开启邮箱监听" : "已暂停邮箱监听");
      try {
        await api("/api/inputs/toggle", { name: "email", enabled: cb.checked });
      } catch (e: any) {
        cb.checked = !cb.checked;
        inp.enabled = cb.checked;
        toast(e.message);
      }
    });

    document.getElementById("em-sw-out")?.addEventListener("change", async (ev) => {
      const cb = ev.target as HTMLInputElement;
      if (emailOut) emailOut.enabled = cb.checked;
      toast(cb.checked ? "已开启邮件推送" : "已关闭邮件推送");
      try {
        await api("/api/outputs/toggle", { name: "email", enabled: cb.checked });
      } catch (e: any) {
        cb.checked = !cb.checked;
        if (emailOut) emailOut.enabled = cb.checked;
        toast(e.message);
      }
    });

    document.getElementById("em-btn-out-test")?.addEventListener("click", async () => {
      try {
        await api("/api/outputs/test", { name: "email" });
        toast("已发送测试邮件");
      } catch (e: any) {
        toast(e.message);
      }
    });

    const readForm = () => ({
      mail_preset: (document.getElementById("em-preset") as HTMLSelectElement).value,
      email: (document.getElementById("em-addr") as HTMLInputElement).value,
      password: (document.getElementById("em-pass") as HTMLInputElement).value,
      smtp_host: (document.getElementById("em-smtp-host") as HTMLInputElement).value,
      smtp_port: Number((document.getElementById("em-smtp-port") as HTMLInputElement).value) || 465,
      imap_host: (document.getElementById("em-imap-host") as HTMLInputElement).value,
    });

    document.getElementById("em-btn-probe")?.addEventListener("click", async () => {
      const probe = document.getElementById("em-probe")!;
      probe.className = "probe-out";
      probe.textContent = "正在连接 SMTP / IMAP…";
      try {
        const res = await api("/api/channels/email/test", readForm());
        const s = res.smtp?.ok ? `✓ SMTP 正常 (${res.smtp.detail})` : `× SMTP: ${res.smtp?.detail || "失败"}`;
        const im = res.imap?.ok ? `✓ IMAP 正常 (${res.imap.detail})` : `× IMAP: ${res.imap?.detail || "失败"}`;
        probe.textContent = `${s}\n${im}`;
        probe.className = `probe-out ${res.smtp?.ok && res.imap?.ok ? "ok" : "err"}`;
      } catch (e: any) {
        probe.textContent = e.message;
        probe.className = "probe-out err";
      }
    });

    document.getElementById("em-btn-save")?.addEventListener("click", async () => {
      try {
        await api("/api/channels/email/save", readForm());
        cachedEmailCfg = null;
        toast("邮箱已保存并启用");
        loadAll();
      } catch (e: any) {
        toast(e.message);
      }
    });
    return;
  }

  // Case C: Local HTML Archive output
  if (activeChannelId === "html") {
    const htmlOut = outputsList.find((o) => o.name === "html");
    detail.innerHTML = `
      <div class="detail-page">
        <div class="detail-head">
          <div>
            <div class="detail-title">本地记录流</div>
            <div class="detail-sub">将每日重要信号沉淀为可离线查阅的静态 HTML 页面</div>
          </div>
          <label class="sw">
            <input type="checkbox" id="html-sw" ${htmlOut?.enabled ? "checked" : ""}>
            <span class="sw-track"></span>
          </label>
        </div>
        <div class="kv-row" style="border-top:1px solid var(--border);">
          <div class="kv-left">
            <div class="kv-name">生成测试记录</div>
            <div class="kv-desc">立即写入一条测试信号到本地静态页面</div>
          </div>
          <div class="kv-right">
            <button class="btn sm" id="html-btn-test" type="button">测试生成</button>
          </div>
        </div>
      </div>
    `;
    document.getElementById("html-sw")?.addEventListener("change", async (ev) => {
      const cb = ev.target as HTMLInputElement;
      if (htmlOut) htmlOut.enabled = cb.checked;
      toast(cb.checked ? "已开启本地记录流" : "已关闭本地记录流");
      try {
        await api("/api/outputs/toggle", { name: "html", enabled: cb.checked });
      } catch (e: any) {
        cb.checked = !cb.checked;
        toast(e.message);
      }
    });
    document.getElementById("html-btn-test")?.addEventListener("click", async () => {
      try {
        await api("/api/outputs/test", { name: "html" });
        toast("已生成测试记录");
      } catch (e: any) {
        toast(e.message);
      }
    });
    return;
  }

  detail.innerHTML = `<div class="detail-page"><div class="empty">请从左侧选择一个通道</div></div>`;
}

// =========================================================================
// 3. 设置 (Master-Detail: General & Appearance / Desktop Pet / Cross-Device Link)
// =========================================================================
function updateSettingsSidebar() {
  document.querySelectorAll<HTMLButtonElement>("[data-set-section]").forEach((b) =>
    b.classList.toggle("active", b.dataset.setSection === activeSettingSection)
  );
}
document.querySelectorAll<HTMLButtonElement>("[data-set-section]").forEach((btn) =>
  btn.addEventListener("click", () => {
    activeSettingSection = (btn.dataset.setSection as SettingSection) || "general";
    updateSettingsSidebar();
    renderSettingsDetail();
  })
);

function renderSettingsDetail() {
  const detail = document.getElementById("set-detail")!;
  const link = cachedOverview?.link || {};
  const linkDot = document.getElementById("set-link-dot");
  if (linkDot) {
    linkDot.className = `md-dot ${link.paired ? "online" : "off"}`;
  }

  if (activeSettingSection === "general") {
    const theme = getTheme();
    detail.innerHTML = `
      <div class="detail-page">
        <div class="detail-head">
          <div>
            <div class="detail-title">常规与外观</div>
            <div class="detail-sub">应用外观主题与本机内置引擎信息</div>
          </div>
        </div>
        <div class="detail-sec" style="margin-top:0;">
          <div class="detail-sec-head">外观</div>
          <div class="kv-row">
            <div class="kv-left">
              <div class="kv-name">主题模式</div>
              <div class="kv-desc">界面与所有内嵌插件界面保持一致的明暗风格</div>
            </div>
            <div class="kv-right">
              <div class="mode-seg">
                <button class="mode-opt ${theme === "system" ? "active" : ""}" data-theme-pick="system" type="button">跟随系统</button>
                <button class="mode-opt ${theme === "light" ? "active" : ""}" data-theme-pick="light" type="button">浅色</button>
                <button class="mode-opt ${theme === "dark" ? "active" : ""}" data-theme-pick="dark" type="button">深色</button>
              </div>
            </div>
          </div>
        </div>
        <div class="detail-sec">
          <div class="detail-sec-head">运行状态</div>
          <div class="kv-row">
            <div class="kv-left">
              <div class="kv-name">当前连接服务</div>
              <div class="kv-desc">桌面端随应用内置启动，无需额外命令行</div>
            </div>
            <span class="kv-val" style="font-family:ui-monospace,monospace;">${esc(getServerUrl())}</span>
          </div>
          <div class="kv-row">
            <div class="kv-left">
              <div class="kv-name">应用版本</div>
              <div class="kv-desc">OnlyWhen 独立桌面端</div>
            </div>
            <span class="kv-val">v0.3.0</span>
          </div>
        </div>
      </div>
    `;
    detail.querySelectorAll<HTMLButtonElement>("[data-theme-pick]").forEach((b) =>
      b.addEventListener("click", () => {
        applyTheme(b.dataset.themePick as ThemePref);
        renderSettingsDetail();
      })
    );
    return;
  }

  if (activeSettingSection === "pet") {
    detail.innerHTML = `
      <div class="detail-page">
        <div class="detail-head">
          <div>
            <div class="detail-title">桌面气泡</div>
            <div class="detail-sub">管理宠物气泡的显示方式与响应策略</div>
          </div>
          <label class="sw" title="显示或隐藏桌面气泡">
            <input type="checkbox" id="set-pet-vis" ${cachedPetVisible ? "checked" : ""}>
            <span class="sw-track"></span>
          </label>
        </div>

        <div class="kv-row" style="border-top:1px solid var(--border);">
          <div class="kv-left">
            <div class="kv-name">响应模式</div>
            <div class="kv-desc">${
              cachedPetMode === "companion"
                ? "实时模式：实时响应当前活跃会话与重要信号"
                : "安静模式：仅在高优重要信号到达时浮现，平时不打扰"
            }</div>
          </div>
          <div class="kv-right">
            <div class="mode-seg">
              <button class="mode-opt ${cachedPetMode === "silent" ? "active" : ""}" id="set-mode-silent" type="button">安静</button>
              <button class="mode-opt ${cachedPetMode === "companion" ? "active" : ""}" id="set-mode-comp" type="button">实时</button>
            </div>
          </div>
        </div>

        <div class="kv-row">
          <div class="kv-left">
            <div class="kv-name">测试气泡</div>
            <div class="kv-desc">立即在屏幕角落弹出一条测试气泡，确认位置与样式</div>
          </div>
          <div class="kv-right">
            <button class="btn sm" id="set-pet-test" type="button">发送测试气泡</button>
          </div>
        </div>
      </div>
    `;
    document.getElementById("set-pet-vis")?.addEventListener("change", (ev) => {
      setPetVisible((ev.target as HTMLInputElement).checked);
    });
    document.getElementById("set-mode-silent")?.addEventListener("click", () => setPetMode("silent"));
    document.getElementById("set-mode-comp")?.addEventListener("click", () => setPetMode("companion"));
    document.getElementById("set-pet-test")?.addEventListener("click", async () => {
      try {
        await api("/api/outputs/test", { name: "pet" });
        toast("已发送测试气泡");
      } catch (e: any) {
        toast(e.message);
      }
    });
    return;
  }

  // activeSettingSection === "link"
  const pairedDesc = link.paired
    ? `已配对（角色：${link.role === "companion" ? "从机 / 桌面端" : "主机 / 引擎端"}）`
    : "当前仅连接本机引擎";
  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head">
        <div>
          <div class="detail-title">跨设备连接</div>
          <div class="detail-sub">${esc(pairedDesc)}</div>
        </div>
      </div>

      <div class="mode-seg" style="margin-bottom:16px;">
        <button class="mode-opt ${activeLinkSubTab === "join" ? "active" : ""}" data-link-sub="join" type="button">加入已有设备</button>
        <button class="mode-opt ${activeLinkSubTab === "init" ? "active" : ""}" data-link-sub="init" type="button">生成配对码</button>
        <button class="mode-opt ${activeLinkSubTab === "direct" ? "active" : ""}" data-link-sub="direct" type="button">直连地址</button>
      </div>

      ${
        activeLinkSubTab === "join"
          ? `<div class="form-block" style="border-top:1px solid var(--border);">
              <div>
                <div class="field-lbl">粘贴另一台电脑生成的配对码</div>
                <input class="field-in" id="link-join-uri" placeholder="onlywhen://link?room=...&secret=...&relay=...">
                <div class="hint-box">通过端到端加密中继互联，无需 Tailscale 或开放公网端口。</div>
              </div>
              <div style="display:flex;justify-content:flex-end;">
                <button class="btn primary" id="btn-link-join" type="button">立即配对</button>
              </div>
            </div>`
          : activeLinkSubTab === "init"
          ? `<div class="form-block" style="border-top:1px solid var(--border);">
              <div>
                <div class="field-lbl">中继地址（默认官方免费 Cloudflare Worker 模板）</div>
                <input class="field-in" id="link-relay-url" value="https://onlywhen-relay.cnatom.workers.dev">
              </div>
              <div style="display:flex;gap:8px;">
                <input class="field-in" id="link-generated-uri" readonly placeholder="点击下方生成配对码">
                <button class="btn" id="btn-link-copy" type="button">复制</button>
              </div>
              <div style="display:flex;justify-content:flex-end;">
                <button class="btn primary" id="btn-link-init" type="button">生成配对码</button>
              </div>
            </div>`
          : `<div class="form-block" style="border-top:1px solid var(--border);">
              <div>
                <div class="field-lbl">服务地址</div>
                <input class="field-in" id="srv-url" value="${esc(getServerUrl())}" placeholder="http://127.0.0.1:18790">
              </div>
              <div>
                <div class="field-lbl">配对密钥（本机留空）</div>
                <input class="field-in" id="srv-token" type="password" value="${esc(getServerToken())}" placeholder="Bearer Token">
              </div>
              <div style="display:flex;justify-content:flex-end;gap:8px;">
                <button class="btn" id="btn-reset-conn" type="button">恢复本机</button>
                <button class="btn primary" id="btn-save-conn" type="button">保存并重连</button>
              </div>
            </div>`
      }
    </div>
  `;

  detail.querySelectorAll<HTMLButtonElement>("[data-link-sub]").forEach((b) =>
    b.addEventListener("click", () => {
      activeLinkSubTab = b.dataset.linkSub as any;
      renderSettingsDetail();
    })
  );
  document.getElementById("btn-link-join")?.addEventListener("click", async () => {
    try {
      const uri = (document.getElementById("link-join-uri") as HTMLInputElement).value.trim();
      await api("/api/link/join", { link_uri: uri });
      toast("配对成功，重启后台服务后生效");
      loadAll();
    } catch (e: any) {
      toast(e.message);
    }
  });
  document.getElementById("btn-link-init")?.addEventListener("click", async () => {
    try {
      const relayUrl = (document.getElementById("link-relay-url") as HTMLInputElement).value.trim();
      const res = await api("/api/link/init", { relay_url: relayUrl });
      (document.getElementById("link-generated-uri") as HTMLInputElement).value = res.link_uri;
      toast("已生成配对码，请复制并在另一台电脑粘贴");
    } catch (e: any) {
      toast(e.message);
    }
  });
  document.getElementById("btn-link-copy")?.addEventListener("click", () => {
    const v = (document.getElementById("link-generated-uri") as HTMLInputElement).value;
    if (v) {
      navigator.clipboard.writeText(v);
      toast("已复制配对码");
    }
  });
  document.getElementById("btn-save-conn")?.addEventListener("click", () => {
    const u = (document.getElementById("srv-url") as HTMLInputElement).value.trim();
    const tok = (document.getElementById("srv-token") as HTMLInputElement).value.trim();
    localStorage.setItem("ow_server_url", u || DEFAULT_SERVER);
    localStorage.setItem("ow_server_token", tok);
    mountedPluginKey = "";
    toast("已保存连接");
    loadAll();
  });
  document.getElementById("btn-reset-conn")?.addEventListener("click", () => {
    localStorage.removeItem("ow_server_url");
    localStorage.removeItem("ow_server_token");
    mountedPluginKey = "";
    toast("已恢复本机");
    loadAll();
  });
}

// =========================================================================
// 4. Master Refresh Loop
// =========================================================================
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

    cachedOverview = overview;
    cachedOutsData = outsData;
    dot.classList.add("ok");
    const link = overview.link || {};
    if ((link.paired && link.role === "companion") || isRemote) {
      lbl.textContent = "远端";
    } else {
      lbl.textContent = "本机";
    }

    cachedPetMode = petMeta.mode === "companion" ? "companion" : "silent";
    modeSilent.classList.toggle("active", cachedPetMode === "silent");
    modeComp.classList.toggle("active", cachedPetMode === "companion");

    renderFeed(overview);
    renderChannelsView(outsData);
    if (currentTab === "settings") renderSettingsDetail();

    // Engine / Harness cards
    document.getElementById("brain-active-lbl")!.textContent = `active: ${harData.active}`;
    const harGrid = document.getElementById("grid-harnesses")!;
    harGrid.innerHTML = (harData.harnesses || [])
      .map((h: any) => {
        const active = h.name === harData.active;
        const ready = h.installed && h.authenticated;
        return `
          <div class="card ${active ? "active" : ""}">
            <div class="card-top">
              <div class="card-title-wrap">
                <div class="card-icon">${ICONS.cpu}</div>
                <div>
                  <div class="card-title">${esc(h.label)}</div>
                  <div class="card-sub">${esc(h.version || h.detail)}</div>
                </div>
              </div>
              <span class="tag ${active ? "blue" : ready ? "ok" : "warn"}">${active ? "使用中" : ready ? "已就绪" : "未就绪"}</span>
            </div>
            <div class="card-foot">
              <span class="tag">${esc(h.name)}</span>
              ${active ? `<span class="tag blue">当前使用</span>` : `<button class="btn sm primary" data-use-har="${esc(h.name)}">切换使用</button>`}
            </div>
          </div>`;
      })
      .join("");
    harGrid.querySelectorAll<HTMLButtonElement>("[data-use-har]").forEach((b) =>
      b.addEventListener("click", async () => {
        await api("/api/harnesses/use", { provider: b.dataset.useHar });
        toast(`已切换至 ${b.dataset.useHar}`);
        loadAll();
      })
    );

    // Memory
    const memStr = overview.memory || "";
    const memEl = document.getElementById("mem-text") as HTMLTextAreaElement;
    if (document.activeElement !== memEl) memEl.value = memStr;
    document.getElementById("mem-chars")!.textContent = String(memStr.length);
  } catch {
    dot.classList.remove("ok");
    lbl.textContent = "启动中";
    window.setTimeout(loadAll, 1200);
  }
}

document.getElementById("btn-save-mem")!.addEventListener("click", async () => {
  try {
    const content = (document.getElementById("mem-text") as HTMLTextAreaElement).value;
    await api("/api/memory", { content });
    toast("已保存");
    loadAll();
  } catch (e: any) {
    toast(e.message);
  }
});

loadAll();
connectPetChatStream();
window.setInterval(loadAll, 15000);
