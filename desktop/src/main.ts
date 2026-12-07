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
type FeedNav = "chat" | "active" | "silent" | "all" | "done";

let currentTab = "feed";
let activeFeedNav: FeedNav = "chat";
let activeChannelId = "";
let mountedPluginKey = "";
let activeSettingSection: SettingSection = "general";
let activeLinkSubTab: "join" | "init" | "direct" = "join";

let cachedOverview: any = null;
let cachedOutsData: any = null;
let cachedHarnesses: any = null;
let cachedPetMode: "silent" | "companion" = "silent";
let cachedPetVisible = true;
let cachedEmailCfg: any = null;
let petMessages: any[] = [];
let petThinking = false;
let pendingReplyQuote: any = null;
let pendingImages: string[] = [];
let chatStream: EventSource | null = null;
let marketplaceCache: any[] | null = null;
let marketplaceQuery = "";
let marketplaceCat = "全部";
let selectedMarketPluginId = "";
let activeEngineId = "";
let addEnginePresetId = "bailian";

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

// macOS: ensure clicking any input/textarea activates the Tauri window as key window
document.addEventListener(
  "mousedown",
  (e) => {
    const t = e.target as HTMLElement | null;
    if (!document.hasFocus() || (t && t.closest("input, textarea, select, [contenteditable]"))) {
      invoke("focus_window").catch(() => {});
    }
  },
  true
);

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
  stageEl.classList.toggle("split-mode", tab === "feed" || tab === "switches" || tab === "brain" || tab === "settings");
  if (tab === "settings") renderSettingsDetail();
  if (tab === "switches" && cachedOutsData) renderChannelsView(cachedOutsData);
  if (tab === "brain" && cachedHarnesses) renderEnginesView(cachedHarnesses);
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

const ICON_COPY = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`;
const ICON_REPLY = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="9 14 4 9 9 4"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/></svg>`;
const ICON_IMAGE = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></svg>`;

function compressImageFile(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("读取图片失败"));
    reader.onload = () => {
      const img = new Image();
      img.onerror = () => resolve(String(reader.result || ""));
      img.onload = () => {
        const maxSide = 1280;
        let w = img.width;
        let h = img.height;
        if (w > maxSide || h > maxSide) {
          const scale = maxSide / Math.max(w, h);
          w = Math.round(w * scale);
          h = Math.round(h * scale);
        }
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext("2d");
        if (!ctx) {
          resolve(String(reader.result || ""));
          return;
        }
        ctx.drawImage(img, 0, 0, w, h);
        resolve(canvas.toDataURL("image/jpeg", 0.85));
      };
      img.src = String(reader.result || "");
    };
    reader.readAsDataURL(file);
  });
}

function canSendImagesNow(): boolean {
  return Boolean(cachedHarnesses?.active_vision);
}

async function attachImageFiles(files: FileList | File[]) {
  if (!canSendImagesNow()) {
    const lbl = cachedHarnesses?.active_label || "当前引擎";
    toast(`当前引擎「${lbl}」为纯文本模型，不支持看图，请在「引擎」中切换多模态模型`);
    return;
  }
  const arr = Array.from(files).filter((f) => f.type.startsWith("image/"));
  if (!arr.length) return;
  for (const f of arr.slice(0, 4 - pendingImages.length)) {
    try {
      const uri = await compressImageFile(f);
      if (uri) pendingImages.push(uri);
    } catch {}
  }
  updatePetChatDynamic(false);
}

function renderQuoteCard(q: any): string {
  if (!q || typeof q !== "object" || (!q.snippet && !q.context)) return "";
  const meta = [q.source_label || q.source, q.context, q.sender].filter(Boolean).join(" · ");
  return `<div class="quote-card" title="点击展开或收起原文">
    <div class="quote-meta"><span>↳</span><span>${esc(meta || "引用")}</span></div>
    ${q.snippet ? `<div class="quote-text">${esc(q.snippet)}</div>` : ""}
  </div>`;
}

function renderMsgImages(imgs: any[]): string {
  if (!Array.isArray(imgs) || !imgs.length) return "";
  const base = getServerUrl();
  return `<div class="msg-images">${imgs
    .map((u) => {
      const src = String(u).startsWith("data:") || String(u).startsWith("http") ? String(u) : `${base}${u}`;
      return `<img class="msg-img" src="${esc(src)}" alt="图片">`;
    })
    .join("")}</div>`;
}

function updatePetChatDynamic(scrollToBottom = false) {
  const thread = document.getElementById("chat-thread");
  const quoteSlot = document.getElementById("reply-quote-slot");
  const imgSlot = document.getElementById("img-strip-slot");
  const visBar = document.getElementById("chat-vision-bar");
  const imgBtn = document.getElementById("btn-chat-img");
  if (!thread || !quoteSlot || !imgSlot || !visBar) return;

  const msgHtml = petMessages.length
    ? petMessages
        .map((m) => {
          const tStr = fmtTime(Number(m.ts || 0));
          const quoteHtml = renderQuoteCard(m.quote);
          const imgsHtml = renderMsgImages(m.images || []);
          const actsHtml = `<div class="msg-actions">
            <button class="msg-act-btn" data-copy-msg="${esc(m.id)}" type="button" title="复制">${ICON_COPY}<span>复制</span></button>
            <button class="msg-act-btn" data-quote-msg="${esc(m.id)}" type="button" title="引用回复">${ICON_REPLY}<span>引用</span></button>
          </div>`;
          if (m.role === "user") {
            return `<div class="msg-row user">
              <div class="msg-user-wrap">
                ${quoteHtml}
                ${imgsHtml}
                <div class="msg-user-bubble">${esc(m.text)}</div>
                <div class="msg-foot">${actsHtml}${tStr ? `<span class="msg-meta">${esc(tStr)}</span>` : ""}</div>
              </div>
            </div>`;
          }
          return `<div class="msg-row pet">
            <div class="msg-pet-wrap">
              ${quoteHtml}
              ${imgsHtml}
              <div class="msg-pet-text">${esc(m.text)}</div>
              <div class="msg-foot">${tStr ? `<span class="msg-meta">${esc(tStr)}</span>` : ""}${actsHtml}</div>
            </div>
          </div>`;
        })
        .join("")
    : `<div class="chat-empty">
        <div class="chat-empty-title">和你的桌面宠物聊聊</div>
        <div>监听到的重要消息会带引用出现在这里，你也可以随时发消息、粘贴截图或直接回复悬浮气泡。</div>
      </div>`;

  const thinkingHtml = petThinking ? `<div class="msg-row pet"><div class="msg-thinking">思考中…</div></div>` : "";
  thread.innerHTML = `${msgHtml}${thinkingHtml}`;

  thread.querySelectorAll<HTMLElement>(".quote-card").forEach((card) =>
    card.addEventListener("click", () => card.classList.toggle("expanded"))
  );
  thread.querySelectorAll<HTMLButtonElement>("[data-copy-msg]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const m = petMessages.find((x) => String(x.id) === btn.dataset.copyMsg);
      if (m?.text) {
        navigator.clipboard.writeText(String(m.text));
        toast("已复制消息");
      }
    })
  );
  thread.querySelectorAll<HTMLButtonElement>("[data-quote-msg]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const m = petMessages.find((x) => String(x.id) === btn.dataset.quoteMsg);
      if (!m) return;
      pendingReplyQuote = {
        source: "pet_chat",
        source_label: m.role === "pet" ? "宠物" : "我",
        context: "",
        sender: "",
        snippet: String(m.text || "").slice(0, 240),
      };
      updatePetChatDynamic(false);
      document.getElementById("chat-input")?.focus();
    })
  );

  quoteSlot.innerHTML = pendingReplyQuote
    ? `<div class="reply-quote-bar">
        <span class="reply-quote-text">↳ 引用 ${esc(pendingReplyQuote.source_label || "消息")}：${esc(pendingReplyQuote.snippet || "")}</span>
        <button class="reply-quote-close" id="btn-cancel-quote" type="button" title="取消引用">×</button>
      </div>`
    : "";
  document.getElementById("btn-cancel-quote")?.addEventListener("click", () => {
    pendingReplyQuote = null;
    updatePetChatDynamic(false);
    document.getElementById("chat-input")?.focus();
  });

  imgSlot.innerHTML = pendingImages.length
    ? `<div class="img-strip">${pendingImages
        .map(
          (u, idx) => `<div class="img-thumb-wrap">
            <img src="${esc(u)}" alt="待发送图片">
            <button class="img-thumb-del" data-rm-img="${idx}" type="button">×</button>
          </div>`
        )
        .join("")}</div>`
    : "";
  imgSlot.querySelectorAll<HTMLButtonElement>("[data-rm-img]").forEach((b) =>
    b.addEventListener("click", () => {
      pendingImages.splice(Number(b.dataset.rmImg), 1);
      updatePetChatDynamic(false);
    })
  );

  const visOk = canSendImagesNow();
  imgBtn?.classList.toggle("disabled", !visOk);
  if (imgBtn) {
    imgBtn.title = visOk ? "添加图片（也支持 Cmd+V 粘贴或拖入）" : "当前引擎为纯文本模型，不支持发图";
  }
  const activeLbl = cachedHarnesses?.active_label || "默认引擎";
  const activeModel = cachedHarnesses?.active_model || "";
  const activeType = cachedHarnesses?.active_model_type || (visOk ? "多模态" : "纯文本");
  visBar.innerHTML = `
    <span>当前引擎：${esc(activeLbl)}${activeModel ? ` · ${esc(activeModel)}` : ""}（${esc(activeType)}）</span>
    ${
      visOk
        ? `<span>支持直接发图 / Cmd+V 粘贴</span>`
        : `<button class="chat-vision-link" id="btn-jump-engine" type="button">不支持看图 · 去切换模型 →</button>`
    }
  `;
  document.getElementById("btn-jump-engine")?.addEventListener("click", () => switchView("brain"));

  if (scrollToBottom) {
    const sc = document.getElementById("chat-scroll");
    if (sc) sc.scrollTop = sc.scrollHeight;
  }
}

function renderPetChat(scrollToBottom = false) {
  const detail = document.getElementById("feed-detail")!;
  // Mount chat shell ONCE so 15s background polling NEVER destroys #chat-input or steals focus!
  if (!detail.querySelector("#chat-shell-root")) {
    detail.innerHTML = `
      <div class="chat-shell" id="chat-shell-root">
        <div class="chat-scroll" id="chat-scroll">
          <div class="chat-thread" id="chat-thread"></div>
        </div>
        <div class="chat-composer-wrap">
          <div id="reply-quote-slot"></div>
          <div id="img-strip-slot"></div>
          <form class="chat-composer" id="chat-form">
            <input type="file" id="chat-file-in" accept="image/*" multiple style="display:none;">
            <button class="chat-img-btn" id="btn-chat-img" type="button" title="添加图片">${ICON_IMAGE}</button>
            <textarea class="chat-input" id="chat-input" rows="1" placeholder="给宠物发消息…（Enter 发送，Shift+Enter 换行）"></textarea>
            <button class="chat-send-btn" type="submit" title="发送">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 19V5M5 12l7-7 7 7"/></svg>
            </button>
          </form>
          <div class="chat-vision-hint" id="chat-vision-bar"></div>
        </div>
      </div>
    `;

    const input = document.getElementById("chat-input") as HTMLTextAreaElement;
    const fileIn = document.getElementById("chat-file-in") as HTMLInputElement;
    const shell = document.getElementById("chat-shell-root")!;

    document.getElementById("btn-chat-img")!.addEventListener("click", () => {
      if (!canSendImagesNow()) {
        const lbl = cachedHarnesses?.active_label || "当前引擎";
        toast(`当前引擎「${lbl}」为纯文本模型，不支持看图，请在「引擎」中切换多模态模型`);
        return;
      }
      fileIn.click();
    });
    fileIn.addEventListener("change", () => {
      if (fileIn.files && fileIn.files.length) {
        attachImageFiles(fileIn.files);
        fileIn.value = "";
      }
    });
    input.addEventListener("paste", (e) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      const imgs: File[] = [];
      for (const it of Array.from(items)) {
        if (it.type.startsWith("image/")) {
          const f = it.getAsFile();
          if (f) imgs.push(f);
        }
      }
      if (imgs.length) {
        e.preventDefault();
        attachImageFiles(imgs);
      }
    });
    shell.addEventListener("dragover", (e) => e.preventDefault());
    shell.addEventListener("drop", (e) => {
      e.preventDefault();
      if (e.dataTransfer?.files?.length) attachImageFiles(e.dataTransfer.files);
    });

    const submitReply = async () => {
      const text = input.value.trim();
      if (!text && !pendingImages.length) return;
      if (pendingImages.length && !canSendImagesNow()) {
        toast("当前模型不支持看图，请先在「引擎」中切换多模态模型");
        return;
      }
      input.value = "";
      const quoteToSend = pendingReplyQuote;
      const imgsToSend = [...pendingImages];
      pendingReplyQuote = null;
      pendingImages = [];
      const optId = `pm_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      mergePetMessages([
        {
          id: optId,
          role: "user",
          text: text || "（发送了图片）",
          quote: quoteToSend,
          images: imgsToSend,
          ts: Date.now() / 1000,
        },
      ]);
      petThinking = true;
      updatePetChatDynamic(true);
      try {
        const body: Record<string, unknown> = { text, msg_id: optId };
        if (quoteToSend) body.quote = quoteToSend;
        if (imgsToSend.length) body.images = imgsToSend;
        await api("/api/pet/reply", body);
      } catch (e: any) {
        petThinking = false;
        toast(e.message);
        updatePetChatDynamic(true);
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
    updatePetChatDynamic(true);
    return;
  }

  updatePetChatDynamic(scrollToBottom);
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
  const closedLoops: any[] = overview.closed_loops || [];
  const decisions: any[] = overview.decisions || [];
  const spoken = decisions.filter((d) => d.decision === "speak");
  const spokenActive = spoken.filter((d) => !d.acknowledged);
  const spokenAck = spoken.filter((d) => d.acknowledged);
  const silent = decisions.filter((d) => d.decision === "silent");

  const activeCount = loops.length + spokenActive.length;
  const doneCount = closedLoops.length + spokenAck.length;
  document.getElementById("badge-feed")!.textContent = String(activeCount);
  document.getElementById("cnt-active")!.textContent = String(activeCount);
  document.getElementById("cnt-silent")!.textContent = String(silent.length);
  document.getElementById("cnt-all")!.textContent = String(loops.length + decisions.length);
  const cntDoneEl = document.getElementById("cnt-done");
  if (cntDoneEl) cntDoneEl.textContent = String(doneCount);

  if (Array.isArray(overview.pet_messages)) {
    mergePetMessages(overview.pet_messages);
  }

  if (activeFeedNav === "chat") {
    renderPetChat(false);
    return;
  }

  const rows: string[] = [];
  if (activeFeedNav === "done") {
    for (const l of closedLoops) {
      rows.push(`
        <div class="sig-row">
          <div class="sig-main">
            <div class="sig-head">
              <span class="tag ok">已完成待办</span>
              <span class="sig-title">${esc(l.what)}</span>
            </div>
            <div class="sig-desc">${esc(l.who || "我")}${l.due ? ` · 截止 ${esc(l.due)}` : ""}</div>
            <div class="sig-detail-meta">来源：${esc(l.source || "待办")} · 标识：${esc(l.id)}</div>
          </div>
          <div class="sig-acts">
            <button class="btn sm" data-reopen-loop="${esc(l.id)}">恢复</button>
            <button class="btn sm danger" data-del-loop="${esc(l.id)}">彻底删除</button>
          </div>
        </div>`);
    }
    for (const d of spokenAck) {
      const subj = d.message_subject || "重要提醒";
      rows.push(`
        <div class="sig-row">
          <div class="sig-main">
            <div class="sig-head">
              <span class="tag">已读信号</span>
              <span class="sig-title">${esc(subj)}</span>
            </div>
            <div class="sig-desc">${esc(d.reason || "")}</div>
            <div class="sig-detail-meta">类型：${esc(d.trigger_kind || "signal")}${d.ts_iso ? ` · 时间：${esc(d.ts_iso)}` : ""}</div>
          </div>
          <div class="sig-acts">
            <button class="btn sm" data-unack-id="${esc(d.id)}">恢复</button>
            <button class="btn sm danger" data-del-dec="${esc(d.id)}">彻底删除</button>
          </div>
        </div>`);
    }
  } else {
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
              <div class="sig-detail-meta">负责人：${esc(l.who || "我")}${l.due ? ` · 截止：${esc(l.due)}` : ""} · 来源：${esc(l.source || "系统提取")}</div>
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
              <div class="sig-detail-meta">触发源：${esc(d.trigger_kind || "signal")}${d.ts_iso ? ` · 时间：${esc(d.ts_iso)}` : ""}${d.model ? ` · 模型：${esc(d.model)}` : ""}</div>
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
              <div class="sig-detail-meta">触发源：${esc(d.trigger_kind || "signal")}${d.ts_iso ? ` · 时间：${esc(d.ts_iso)}` : ""}</div>
            </div>
          </div>`);
      }
    }
  }

  const titleMap: Record<string, string> = {
    active: "待处理信号与待办",
    silent: "已静默记录",
    all: "全部信号记录",
    done: "已完成 / 回收站",
  };
  const subMap: Record<string, string> = {
    done: "已完成待办与已读信号会暂存于此，可随时恢复或二次确认后彻底删除（单击卡片可展开全貌）",
  };
  const detail = document.getElementById("feed-detail")!;
  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head" style="margin-bottom:14px;">
        <div>
          <div class="detail-title">${titleMap[activeFeedNav] || "信号"}</div>
          <div class="detail-sub">${subMap[activeFeedNav] || `已过滤 ${silent.length} 条噪音 · 保留 ${activeCount} 条待关注（单击任意卡片展开全貌）`}</div>
        </div>
      </div>
      <div class="list-grid" id="feed-list">${rows.length ? rows.join("") : `<div class="empty">当前分类下暂无记录</div>`}</div>
    </div>
  `;

  const el = document.getElementById("feed-list")!;
  // Click any signal/loop card to expand full content
  el.querySelectorAll<HTMLElement>(".sig-row").forEach((row) =>
    row.addEventListener("click", (e) => {
      if ((e.target as HTMLElement).closest(".sig-acts")) return;
      row.classList.toggle("expanded");
    })
  );

  // Restore / Permanent delete handlers inside Done / Trash
  el.querySelectorAll<HTMLButtonElement>("[data-reopen-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.reopenLoop!;
      if (cachedOverview) {
        const item = (cachedOverview.closed_loops || []).find((x: any) => String(x.id) === id);
        cachedOverview.closed_loops = (cachedOverview.closed_loops || []).filter((x: any) => String(x.id) !== id);
        if (item) cachedOverview.loops = [{ ...item, status: "open" }, ...(cachedOverview.loops || [])];
        renderFeed(cachedOverview);
      }
      toast("已恢复到待处理");
      try {
        await api("/api/loops/reopen", { id });
      } catch (e: any) {
        toast(e.message);
        loadAll();
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-del-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (b.dataset.confirm !== "1") {
        b.dataset.confirm = "1";
        b.textContent = "确认删除？";
        return;
      }
      const id = b.dataset.delLoop!;
      if (cachedOverview) {
        cachedOverview.closed_loops = (cachedOverview.closed_loops || []).filter((x: any) => String(x.id) !== id);
        renderFeed(cachedOverview);
      }
      toast("已彻底删除");
      try {
        await api("/api/loops/delete", { id });
      } catch (e: any) {
        toast(e.message);
        loadAll();
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-unack-id]").forEach((b) =>
    b.addEventListener("click", async () => {
      const decId = b.dataset.unackId!;
      if (cachedOverview) {
        for (const d of cachedOverview.decisions || []) {
          if (String(d.id) === decId) d.acknowledged = false;
        }
        renderFeed(cachedOverview);
      }
      toast("已恢复到待处理");
      try {
        await api("/api/decisions/unack", { decision_id: decId });
      } catch (e: any) {
        toast(e.message);
        loadAll();
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-del-dec]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (b.dataset.confirm !== "1") {
        b.dataset.confirm = "1";
        b.textContent = "确认删除？";
        return;
      }
      const decId = b.dataset.delDec!;
      if (cachedOverview) {
        cachedOverview.decisions = (cachedOverview.decisions || []).filter((x: any) => String(x.id) !== decId);
        renderFeed(cachedOverview);
      }
      toast("已彻底删除");
      try {
        await api("/api/decisions/delete", { decision_id: decId });
      } catch (e: any) {
        toast(e.message);
        loadAll();
      }
    })
  );

  el.querySelectorAll<HTMLButtonElement>("[data-close-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.closeLoop!;
      if (cachedOverview) {
        const moving = (cachedOverview.loops || []).find((x: any) => String(x.id) === id);
        cachedOverview.loops = (cachedOverview.loops || []).filter((x: any) => String(x.id) !== id);
        if (moving) {
          cachedOverview.closed_loops = [{ ...moving, status: "closed" }, ...(cachedOverview.closed_loops || [])];
        }
        renderFeed(cachedOverview);
      }
      toast("已完成，可在「已完成 / 回收站」中查看或恢复");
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
  if (
    !activeChannelId ||
    (activeChannelId !== "__marketplace__" &&
      activeChannelId !== "html" &&
      !inputsList.some((x) => x.name === activeChannelId))
  ) {
    activeChannelId = inputsList[0]?.name || (htmlOut ? "html" : "__marketplace__");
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
    <div class="md-sidebar-foot">
      <button class="md-add-btn ${activeChannelId === "__marketplace__" ? "active" : ""}" id="btn-open-marketplace" type="button">
        <span>+ 添加插件</span>
      </button>
    </div>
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

  document.getElementById("btn-open-marketplace")?.addEventListener("click", () => {
    activeChannelId = "__marketplace__";
    selectedMarketPluginId = "";
    mountedPluginKey = "";
    renderChannelsView(outsData);
  });

  renderChannelDetail(inputsList, outputsList);
}

async function renderMarketplace(detail: HTMLElement) {
  if (!marketplaceCache) {
    detail.innerHTML = `<div class="detail-page"><div class="detail-sub">正在加载插件市场…</div></div>`;
    try {
      const res = await api("/api/plugins/marketplace");
      marketplaceCache = res.plugins || [];
    } catch (e: any) {
      detail.innerHTML = `<div class="detail-page"><div class="empty">加载插件市场失败：${esc(e.message)}</div></div>`;
      return;
    }
  }

  const list = marketplaceCache || [];

  // Plugin detail sub-view
  if (selectedMarketPluginId) {
    const p = list.find((x) => x.id === selectedMarketPluginId);
    if (!p) {
      selectedMarketPluginId = "";
      renderMarketplace(detail);
      return;
    }
    const feats = (p.features || []).map((f: string) => `<li>${esc(f)}</li>`).join("");
    detail.innerHTML = `
      <div class="detail-page">
        <button class="mkt-back" id="mkt-btn-back" type="button">← 返回插件市场</button>
        <div class="detail-head">
          <div>
            <div class="detail-title">${esc(p.name)}</div>
            <div class="detail-sub">${esc(p.tagline)} · v${esc(p.version)} · ${esc(p.author)}</div>
          </div>
          <div class="kv-right">
            ${
              p.installed
                ? `<button class="btn primary" id="mkt-btn-open-installed" type="button">打开配置</button>`
                : `<button class="btn primary" id="mkt-btn-do-install" type="button">一键安装</button>`
            }
          </div>
        </div>
        <div class="detail-sec" style="margin-top:0;">
          <div class="detail-sec-head">插件简介</div>
          <div class="kv-row">
            <div class="kv-desc" style="font-size:13px;color:var(--ink-2);line-height:1.65;">${esc(p.description)}</div>
          </div>
        </div>
        ${
          feats
            ? `<div class="detail-sec">
                <div class="detail-sec-head">核心能力</div>
                <ul class="mkt-feat-list">${feats}</ul>
              </div>`
            : ""
        }
        <div class="detail-sec">
          <div class="detail-sec-head">数据与隐私</div>
          <div class="kv-row">
            <div class="kv-desc" style="font-size:12.5px;">${esc(p.privacy || "数据仅在你的个人设备间处理。")}</div>
          </div>
        </div>
      </div>
    `;
    document.getElementById("mkt-btn-back")?.addEventListener("click", () => {
      selectedMarketPluginId = "";
      renderMarketplace(detail);
    });
    document.getElementById("mkt-btn-open-installed")?.addEventListener("click", () => {
      activeChannelId = p.id;
      selectedMarketPluginId = "";
      if (cachedOutsData) renderChannelsView(cachedOutsData);
    });
    document.getElementById("mkt-btn-do-install")?.addEventListener("click", async () => {
      try {
        const res = await api("/api/plugins/marketplace/install", { id: p.id });
        p.installed = true;
        toast(res.message || `已安装「${p.name}」`);
        marketplaceCache = null;
        await loadAll();
        activeChannelId = p.id;
        selectedMarketPluginId = "";
        if (cachedOutsData) renderChannelsView(cachedOutsData);
      } catch (e: any) {
        toast(e.message);
      }
    });
    return;
  }

  // Marketplace grid view
  const cats = ["全部", "即时通讯", "邮件与效率", "开发者"];
  const q = marketplaceQuery.trim().toLowerCase();
  const filtered = list.filter((p) => {
    if (marketplaceCat !== "全部" && p.category !== marketplaceCat) return false;
    if (q && !`${p.name} ${p.tagline} ${p.description} ${p.id}`.toLowerCase().includes(q)) return false;
    return true;
  });

  const catHtml = cats
    .map(
      (c) =>
        `<button class="mode-opt ${marketplaceCat === c ? "active" : ""}" data-mkt-cat="${esc(c)}" type="button">${esc(c)}</button>`
    )
    .join("");

  const cardsHtml = filtered.length
    ? filtered
        .map(
          (p) => `
        <div class="mkt-card" data-mkt-open="${esc(p.id)}">
          <div class="mkt-card-top">
            <div>
              <div class="mkt-card-name">${esc(p.name)}</div>
              <div class="mkt-card-tag">${esc(p.tagline)}</div>
            </div>
            ${
              p.installed
                ? `<span class="tag ok">已安装</span>`
                : `<button class="btn sm primary" data-mkt-install="${esc(p.id)}" type="button">安装</button>`
            }
          </div>
          <div class="mkt-card-foot">
            <span>${esc(p.author)} · v${esc(p.version)}</span>
            <span>查看详情 →</span>
          </div>
        </div>`
        )
        .join("")
    : `<div class="empty">没有匹配的插件</div>`;

  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head" style="margin-bottom:16px;">
        <div>
          <div class="detail-title">插件市场</div>
          <div class="detail-sub">为 OnlyWhen 扩展更多消息通道与信息源，点击卡片可查看详情</div>
        </div>
      </div>

      <div class="mkt-toolbar">
        <input class="mkt-search" id="mkt-search-in" value="${esc(marketplaceQuery)}" placeholder="搜索插件名称或功能…">
        <div class="mode-seg">${catHtml}</div>
      </div>

      <div class="mkt-grid">${cardsHtml}</div>

      <div class="detail-sec" style="margin-top:26px;">
        <div class="detail-sec-head">从第三方包 / Git 仓库安装</div>
        <div class="kv-row">
          <div class="kv-left">
            <div class="kv-desc">支持安装实现了 onlywhen.plugins 入口协议的任意第三方插件包</div>
            <div style="display:flex;gap:8px;margin-top:8px;">
              <input class="field-in" id="mkt-custom-pkg" placeholder="例如：git+https://github.com/user/onlywhen-plugin-xxx.git">
              <button class="btn" id="mkt-btn-custom-install" type="button">安装</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  document.getElementById("mkt-search-in")?.addEventListener("input", (e) => {
    marketplaceQuery = (e.target as HTMLInputElement).value;
    renderMarketplace(detail);
  });
  detail.querySelectorAll<HTMLButtonElement>("[data-mkt-cat]").forEach((b) =>
    b.addEventListener("click", () => {
      marketplaceCat = b.dataset.mktCat || "全部";
      renderMarketplace(detail);
    })
  );
  detail.querySelectorAll<HTMLElement>("[data-mkt-open]").forEach((card) =>
    card.addEventListener("click", (e) => {
      if ((e.target as HTMLElement).closest("[data-mkt-install]")) return;
      selectedMarketPluginId = card.dataset.mktOpen || "";
      renderMarketplace(detail);
    })
  );
  detail.querySelectorAll<HTMLButtonElement>("[data-mkt-install]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const pid = btn.dataset.mktInstall || "";
      btn.textContent = "安装中…";
      btn.disabled = true;
      try {
        const res = await api("/api/plugins/marketplace/install", { id: pid });
        toast(res.message || "安装成功");
        marketplaceCache = null;
        await loadAll();
        renderMarketplace(detail);
      } catch (e: any) {
        toast(e.message);
        btn.textContent = "安装";
        btn.disabled = false;
      }
    })
  );
  document.getElementById("mkt-btn-custom-install")?.addEventListener("click", async () => {
    const pkg = (document.getElementById("mkt-custom-pkg") as HTMLInputElement).value.trim();
    if (!pkg) {
      toast("请输入包名或 Git 地址");
      return;
    }
    toast("正在安装插件包…");
    try {
      const res = await api("/api/plugins/marketplace/install", { package: pkg });
      toast(res.message || "安装成功");
      marketplaceCache = null;
      await loadAll();
    } catch (e: any) {
      toast(e.message);
    }
  });
}

async function renderChannelDetail(inputsList: any[], outputsList: any[]) {
  const detail = document.getElementById("ch-detail")!;
  if (activeChannelId === "__marketplace__") {
    mountedPluginKey = "";
    await renderMarketplace(detail);
    return;
  }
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

  // Case D: Generic installed community/builtin plugin without custom UI yet
  if (inp && inp.name !== "email") {
    detail.innerHTML = `
      <div class="detail-page">
        <div class="detail-head">
          <div>
            <div class="detail-title">${esc(inp.label || inp.name)}</div>
            <div class="detail-sub">${esc(inp.subtitle || "已安装通道插件")}</div>
          </div>
          <label class="sw">
            <input type="checkbox" id="gen-plug-sw" ${inp.enabled ? "checked" : ""}>
            <span class="sw-track"></span>
          </label>
        </div>
        <div class="kv-row" style="border-top:1px solid var(--border);">
          <div class="kv-left">
            <div class="kv-name">实时事件接入地址</div>
            <div class="kv-desc">可通过标准 JSON 接口向本机推送该通道的新消息</div>
          </div>
          <span class="kv-val" style="font-family:ui-monospace,monospace;">${esc(getServerUrl())}/api/events/ingest</span>
        </div>
      </div>
    `;
    document.getElementById("gen-plug-sw")?.addEventListener("change", async (ev) => {
      const cb = ev.target as HTMLInputElement;
      inp.enabled = cb.checked;
      toast(cb.checked ? `已启用 ${inp.label || inp.name}` : `已暂停 ${inp.label || inp.name}`);
      try {
        await api("/api/inputs/toggle", { name: inp.name, enabled: cb.checked });
      } catch (e: any) {
        cb.checked = !cb.checked;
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
// 3.5 引擎 (Master-Detail: Left Engine List + Bottom Add Engine + Right T3 Code Model Picker)
// =========================================================================
function renderEnginesView(harData: any) {
  const list: any[] = harData.harnesses || [];
  const active = String(harData.active || "");
  const sidebar = document.getElementById("eng-sidebar")!;

  if (
    !activeEngineId ||
    (activeEngineId !== "__add_engine__" && !list.some((x) => x.name === activeEngineId))
  ) {
    activeEngineId = active || list[0]?.name || "__add_engine__";
  }

  const apiItems = list.filter((h) => h.kind === "api");
  const cliItems = list.filter((h) => h.kind !== "api");

  const mkRow = (h: any) => {
    const isAct = h.name === active;
    const ready = h.installed && h.authenticated;
    const dotCls = isAct ? "online" : ready ? "idle" : "off";
    return `<button class="md-item ${activeEngineId === h.name ? "active" : ""}" data-eng-id="${esc(h.name)}" type="button">
      <span class="md-icon">${ICONS.cpu}</span>
      <span class="md-label">${esc(h.label)}</span>
      <span class="md-dot ${dotCls}" title="${isAct ? "当前使用" : ready ? "已就绪" : "未就绪"}"></span>
    </button>`;
  };

  sidebar.innerHTML = `
    <div class="md-head">引擎</div>
    <div class="md-group">直连模型 API</div>
    ${apiItems.map(mkRow).join("")}
    <div class="md-group">本地 CLI 引擎</div>
    ${cliItems.map(mkRow).join("")}
    <div class="md-sidebar-foot">
      <button class="md-add-btn ${activeEngineId === "__add_engine__" ? "active" : ""}" id="btn-open-add-engine" type="button">
        <span>+ 添加引擎</span>
      </button>
    </div>
  `;

  sidebar.querySelectorAll<HTMLButtonElement>("[data-eng-id]").forEach((btn) =>
    btn.addEventListener("click", () => {
      activeEngineId = btn.dataset.engId!;
      renderEnginesView(harData);
    })
  );
  document.getElementById("btn-open-add-engine")?.addEventListener("click", () => {
    activeEngineId = "__add_engine__";
    renderEnginesView(harData);
  });

  renderEngineDetail(harData);
}

function renderEngineDetail(harData: any) {
  const detail = document.getElementById("eng-detail")!;
  const list: any[] = harData.harnesses || [];
  const presets: any[] = harData.presets || [];

  // Add Engine (CC Switch style presets + CLI 1-click install)
  if (activeEngineId === "__add_engine__") {
    const picked = presets.find((p) => p.id === addEnginePresetId) || presets[0] || {};
    const uninstalledClis = list.filter((h) => h.kind === "cli" && h.can_install);

    detail.innerHTML = `
      <div class="detail-page">
        <div class="detail-head" style="margin-bottom:16px;">
          <div>
            <div class="detail-title">添加引擎</div>
            <div class="detail-sub">参考 CC Switch 预设流，添加任意 OpenAI 兼容模型接口，或一键安装本地 CLI 引擎</div>
          </div>
        </div>

        <div class="detail-sec" style="margin-top:0;">
          <div class="detail-sec-head">选择 API 服务商预设</div>
          <div class="mkt-grid" style="margin-top:10px;">
            ${presets
              .map(
                (p) => `<div class="mkt-card ${p.id === picked.id ? "active" : ""}" style="${
                  p.id === picked.id ? "border-color:var(--accent-border);background:var(--accent-soft);" : ""
                }" data-eng-preset="${esc(p.id)}">
                  <div class="mkt-card-top">
                    <div>
                      <div class="mkt-card-name">${esc(p.label)}</div>
                      <div class="mkt-card-tag">${esc(p.tagline)}</div>
                    </div>
                    <span class="tag ${p.supports_vision ? "ok" : ""}">${p.supports_vision ? "支持看图" : "纯文本"}</span>
                  </div>
                </div>`
              )
              .join("")}
          </div>
        </div>

        <div class="detail-sec">
          <div class="detail-sec-head">填写连接配置（${esc(picked.label || "自定义")}）</div>
          <div class="form-block">
            <div class="form-row-2">
              <div>
                <div class="field-lbl">显示名称</div>
                <input class="field-in" id="add-eng-label" value="${esc(picked.label || "")}" placeholder="如：百炼视觉模型">
              </div>
              <div>
                <div class="field-lbl">模型名称</div>
                <input class="field-in" id="add-eng-model" value="${esc(picked.default_model || "")}" placeholder="如：qwen-vl-max / gpt-4o-mini">
              </div>
            </div>
            <div>
              <div class="field-lbl">Base URL（OpenAI 兼容接口地址）</div>
              <input class="field-in" id="add-eng-url" value="${esc(picked.base_url || "")}" placeholder="https://api.openai.com/v1">
            </div>
            <div>
              <div class="field-lbl">API Key</div>
              <input class="field-in" id="add-eng-key" type="password" placeholder="sk-...">
            </div>
            <div class="kv-row" style="padding:8px 0;">
              <div class="kv-left">
                <div class="kv-name">支持图片输入（多模态视觉）</div>
                <div class="kv-desc">开启后允许在宠物对话中直接粘贴或上传图片发给该模型</div>
              </div>
              <label class="sw">
                <input type="checkbox" id="add-eng-vis" ${picked.supports_vision ? "checked" : ""}>
                <span class="sw-track"></span>
              </label>
            </div>
            <div style="display:flex;justify-content:flex-end;gap:8px;">
              <button class="btn" id="btn-add-eng-test" type="button">测试连通</button>
              <button class="btn primary" id="btn-add-eng-save" type="button">添加并启用</button>
            </div>
            <div class="probe-out" id="add-eng-probe"></div>
          </div>
        </div>

        ${
          uninstalledClis.length
            ? `<div class="detail-sec">
                <div class="detail-sec-head">本地 CLI 引擎一键安装</div>
                ${uninstalledClis
                  .map(
                    (c) => `<div class="kv-row">
                      <div class="kv-left">
                        <div class="kv-name">${esc(c.label)} <span class="tag ${c.installed ? "ok" : ""}">${c.installed ? "已安装" : "未安装"}</span></div>
                        <div class="kv-desc">${esc(c.tagline)} · <code>${esc(c.install_hint)}</code></div>
                      </div>
                      <div class="kv-right">
                        ${
                          c.installed
                            ? `<button class="btn sm" data-goto-eng="${esc(c.name)}" type="button">去配置</button>`
                            : `<button class="btn sm primary" data-inst-cli="${esc(c.name)}" type="button">一键安装</button>`
                        }
                      </div>
                    </div>`
                  )
                  .join("")}
                <div class="probe-out" id="cli-inst-out"></div>
              </div>`
            : ""
        }
      </div>
    `;

    detail.querySelectorAll<HTMLElement>("[data-eng-preset]").forEach((card) =>
      card.addEventListener("click", () => {
        addEnginePresetId = card.dataset.engPreset || "custom";
        renderEngineDetail(harData);
      })
    );
    detail.querySelectorAll<HTMLButtonElement>("[data-goto-eng]").forEach((b) =>
      b.addEventListener("click", () => {
        activeEngineId = b.dataset.gotoEng!;
        renderEnginesView(harData);
      })
    );
    detail.querySelectorAll<HTMLButtonElement>("[data-inst-cli]").forEach((b) =>
      b.addEventListener("click", async () => {
        const name = b.dataset.instCli!;
        const outEl = document.getElementById("cli-inst-out")!;
        b.disabled = true;
        b.textContent = "安装中…";
        outEl.className = "probe-out";
        outEl.textContent = `正在安装 ${name}…`;
        try {
          const res = await api("/api/harnesses/install", { name });
          outEl.className = "probe-out ok";
          outEl.textContent = `✓ ${res.message || "安装成功"}\n${res.output || ""}`;
          toast(`${name} 安装成功`);
          await loadAll();
        } catch (e: any) {
          outEl.className = "probe-out err";
          outEl.textContent = e.message;
          b.disabled = false;
          b.textContent = "一键安装";
        }
      })
    );

    document.getElementById("btn-add-eng-test")?.addEventListener("click", async () => {
      const probe = document.getElementById("add-eng-probe")!;
      probe.className = "probe-out";
      probe.textContent = "正在测试模型连通性…";
      try {
        const res = await api("/api/harnesses/test", {
          base_url: (document.getElementById("add-eng-url") as HTMLInputElement).value.trim(),
          api_key: (document.getElementById("add-eng-key") as HTMLInputElement).value.trim(),
          model: (document.getElementById("add-eng-model") as HTMLInputElement).value.trim(),
        });
        probe.className = "probe-out ok";
        probe.textContent = `✓ 连接成功（延迟 ${res.latency_ms}ms）：${res.reply || "OK"}`;
      } catch (e: any) {
        probe.className = "probe-out err";
        probe.textContent = `× ${e.message}`;
      }
    });

    document.getElementById("btn-add-eng-save")?.addEventListener("click", async () => {
      const label = (document.getElementById("add-eng-label") as HTMLInputElement).value.trim();
      const model = (document.getElementById("add-eng-model") as HTMLInputElement).value.trim();
      const base_url = (document.getElementById("add-eng-url") as HTMLInputElement).value.trim();
      const api_key = (document.getElementById("add-eng-key") as HTMLInputElement).value.trim();
      const supports_vision = (document.getElementById("add-eng-vis") as HTMLInputElement).checked;
      try {
        const res = await api("/api/harnesses/add", {
          label,
          model,
          base_url,
          api_key,
          supports_vision,
          models: picked.models?.length ? picked.models : [model],
          tagline: picked.tagline || "自定义 OpenAI 兼容接口",
          activate: true,
        });
        toast(`已添加并启用「${label}」`);
        activeEngineId = res.name || "";
        await loadAll();
      } catch (e: any) {
        toast(e.message);
      }
    });
    return;
  }

  // Existing Engine Detail (T3 Code-style Model Picker + Capability explanation)
  const eng = list.find((x) => x.name === activeEngineId);
  if (!eng) {
    detail.innerHTML = `<div class="detail-page"><div class="empty">请从左侧选择一个引擎</div></div>`;
    return;
  }
  const isAct = eng.name === harData.active;
  const models: any[] = eng.models || [];

  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head">
        <div>
          <div class="detail-title">${esc(eng.label)}</div>
          <div class="detail-sub">${esc(eng.tagline || eng.detail || "")}</div>
        </div>
        <div class="kv-right">
          ${
            eng.kind === "api"
              ? `<button class="btn sm" id="eng-btn-test" type="button">测试连通</button>`
              : !eng.installed && eng.can_install
              ? `<button class="btn sm primary" id="eng-btn-install" type="button">一键安装</button>`
              : ""
          }
          ${
            isAct
              ? `<span class="tag ok">当前使用中</span>`
              : `<button class="btn sm primary" id="eng-btn-use" type="button">设为当前引擎</button>`
          }
        </div>
      </div>

      <div class="kv-row" style="border-top:1px solid var(--border);">
        <div class="kv-left">
          <div class="kv-name">当前模型能力</div>
          <div class="kv-desc">${esc(eng.model_type_desc || "")}</div>
        </div>
        <div class="kv-right">
          <span class="tag ${eng.supports_vision ? "ok" : ""}">${esc(eng.model_type || "纯文本")}</span>
        </div>
      </div>

      <div class="detail-sec">
        <div class="detail-sec-head">选择模型（点击即选，支持自定义）</div>
        ${
          models.length
            ? `<div class="model-opt-list">
                ${models
                  .map(
                    (m) => `<button class="model-opt-row ${m.id === eng.model ? "active" : ""}" data-pick-model="${esc(m.id)}" data-pick-vis="${m.vision ? "1" : "0"}" type="button">
                      <div>
                        <div class="model-opt-id">${esc(m.id)}</div>
                        <div class="model-opt-desc">${esc(m.desc || "")}</div>
                      </div>
                      <span class="tag ${m.vision ? "ok" : ""}">${esc(m.type || (m.vision ? "支持看图" : "纯文本"))}</span>
                    </button>`
                  )
                  .join("")}
              </div>`
            : ""
        }
        <div class="form-block">
          <div class="form-row-2">
            <div>
              <div class="field-lbl">当前生效模型名</div>
              <input class="field-in" id="eng-in-model" value="${esc(eng.model || "")}" placeholder="输入任意模型 ID">
            </div>
            <div style="display:flex;align-items:flex-end;justify-content:space-between;padding-bottom:4px;">
              <div>
                <div class="field-lbl" style="margin:0;">支持看图（多模态）</div>
                <div style="font-size:11px;color:var(--muted);">关闭时禁止发图片</div>
              </div>
              <label class="sw">
                <input type="checkbox" id="eng-in-vis" ${eng.supports_vision ? "checked" : ""}>
                <span class="sw-track"></span>
              </label>
            </div>
          </div>

          ${
            eng.kind === "api"
              ? `<div class="form-row-2">
                  <div>
                    <div class="field-lbl">Base URL</div>
                    <input class="field-in" id="eng-in-url" value="${esc(eng.base_url || "")}" placeholder="https://...">
                  </div>
                  <div>
                    <div class="field-lbl">API Key（留空保持不变）</div>
                    <input class="field-in" id="eng-in-key" type="password" placeholder="${eng.has_api_key ? "已配置（留空保持）" : "填写 API Key"}">
                  </div>
                </div>`
              : `<div class="kv-row" style="padding:8px 0;">
                  <div class="kv-left">
                    <div class="kv-name">本地环境状态</div>
                    <div class="kv-desc">${esc(eng.detail || (eng.installed ? "已检测到本地 CLI" : `未安装，安装命令：${eng.install_hint}`))}</div>
                  </div>
                  <span class="tag ${eng.installed && eng.authenticated ? "ok" : "warn"}">${
                    eng.installed ? (eng.authenticated ? "已就绪" : "待登录") : "未安装"
                  }</span>
                </div>`
          }

          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
            ${eng.custom ? `<button class="btn danger sm" id="eng-btn-del" type="button">删除引擎</button>` : `<span></span>`}
            <button class="btn primary" id="eng-btn-save" type="button">保存模型配置</button>
          </div>
          <div class="probe-out" id="eng-probe"></div>
        </div>
      </div>
    </div>
  `;

  detail.querySelectorAll<HTMLButtonElement>("[data-pick-model]").forEach((btn) =>
    btn.addEventListener("click", () => {
      (document.getElementById("eng-in-model") as HTMLInputElement).value = btn.dataset.pickModel || "";
      (document.getElementById("eng-in-vis") as HTMLInputElement).checked = btn.dataset.pickVis === "1";
      detail.querySelectorAll(".model-opt-row").forEach((r) => r.classList.toggle("active", r === btn));
    })
  );

  document.getElementById("eng-btn-use")?.addEventListener("click", async () => {
    harData.active = eng.name;
    harData.active_label = eng.label;
    harData.active_model = eng.model;
    harData.active_vision = eng.supports_vision;
    harData.active_model_type = eng.model_type;
    renderEnginesView(harData);
    toast(`已切换至 ${eng.label}`);
    try {
      await api("/api/harnesses/use", { provider: eng.name });
      loadAll();
    } catch (e: any) {
      toast(e.message);
      loadAll();
    }
  });

  document.getElementById("eng-btn-save")?.addEventListener("click", async () => {
    const model = (document.getElementById("eng-in-model") as HTMLInputElement).value.trim();
    const supports_vision = (document.getElementById("eng-in-vis") as HTMLInputElement).checked;
    const body: Record<string, unknown> = { name: eng.name, model, supports_vision };
    const urlEl = document.getElementById("eng-in-url") as HTMLInputElement | null;
    const keyEl = document.getElementById("eng-in-key") as HTMLInputElement | null;
    if (urlEl) body.base_url = urlEl.value.trim();
    if (keyEl && keyEl.value.trim()) body.api_key = keyEl.value.trim();
    try {
      await api("/api/harnesses/model", body);
      toast("模型配置已保存");
      await loadAll();
    } catch (e: any) {
      toast(e.message);
    }
  });

  document.getElementById("eng-btn-test")?.addEventListener("click", async () => {
    const probe = document.getElementById("eng-probe")!;
    probe.className = "probe-out";
    probe.textContent = "正在测试连通性…";
    try {
      const res = await api("/api/harnesses/test", {
        base_url: (document.getElementById("eng-in-url") as HTMLInputElement | null)?.value.trim() || eng.base_url,
        api_key: (document.getElementById("eng-in-key") as HTMLInputElement | null)?.value.trim() || "",
        model: (document.getElementById("eng-in-model") as HTMLInputElement).value.trim() || eng.model,
      });
      probe.className = "probe-out ok";
      probe.textContent = `✓ 连接成功（延迟 ${res.latency_ms}ms）：${res.reply || "OK"}`;
    } catch (e: any) {
      probe.className = "probe-out err";
      probe.textContent = `× ${e.message}`;
    }
  });

  document.getElementById("eng-btn-install")?.addEventListener("click", async () => {
    const probe = document.getElementById("eng-probe")!;
    probe.className = "probe-out";
    probe.textContent = `正在一键安装 ${eng.label}…`;
    try {
      const res = await api("/api/harnesses/install", { name: eng.name });
      probe.className = "probe-out ok";
      probe.textContent = `✓ ${res.message || "安装成功"}\n${res.output || ""}`;
      toast(`${eng.label} 安装成功`);
      await loadAll();
    } catch (e: any) {
      probe.className = "probe-out err";
      probe.textContent = `× ${e.message}`;
    }
  });

  document.getElementById("eng-btn-del")?.addEventListener("click", async () => {
    try {
      await api("/api/harnesses/delete", { name: eng.name });
      toast(`已删除 ${eng.label}`);
      activeEngineId = "";
      await loadAll();
    } catch (e: any) {
      toast(e.message);
    }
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
    cachedHarnesses = harData;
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
    const activeEl = document.activeElement;
    if (!(currentTab === "switches" && activeEl && document.getElementById("pane-switches")?.contains(activeEl))) {
      renderChannelsView(outsData);
    }
    if (!(currentTab === "brain" && activeEl && document.getElementById("pane-brain")?.contains(activeEl))) {
      renderEnginesView(harData);
    }
    if (currentTab === "settings" && !(activeEl && document.getElementById("pane-settings")?.contains(activeEl))) {
      renderSettingsDetail();
    }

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
