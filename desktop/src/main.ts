import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";

const DEFAULT_SERVER =
  window.location.protocol.startsWith("http") && window.location.port !== "1420"
    ? window.location.origin
    : "http://127.0.0.1:18790";

const ICONS = {
  mail: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/></svg>`,
  plugin: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>`,
  cpu: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>`,
  globe: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>`,
};

const ENGINE_ICONS: Record<string, string> = {
  hermes: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M4 17c3.5-1 6-3.5 8-7 2-3.5 5-5.5 8-6-1 3.5-2.5 6.5-5.5 8.5-2.5 1.7-5 2.5-7.5 3"/><path d="M4 12c2.5-.7 4.5-2.2 6-4.5"/><path d="M8 20c3-.6 6-2 8.5-4.5"/></svg>`,
  codex: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a4.5 4.5 0 0 1 4.3 3.2A4.5 4.5 0 0 1 20 10.5a4.5 4.5 0 0 1-1.5 3.4 4.5 4.5 0 0 1-2.2 5.4 4.5 4.5 0 0 1-4.3 1.7 4.5 4.5 0 0 1-4.3-3.2A4.5 4.5 0 0 1 4 13.5a4.5 4.5 0 0 1 1.5-3.4 4.5 4.5 0 0 1 2.2-5.4A4.5 4.5 0 0 1 12 3Z"/><circle cx="12" cy="12" r="2.2"/></svg>`,
  claude: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 2.5v19M2.5 12h19M5.3 5.3l13.4 13.4M18.7 5.3 5.3 18.7"/></svg>`,
  opencode: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="m8 10 3 2-3 2M13 14h3"/></svg>`,
  gemini: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round"><path d="M12 2.5c1.2 5.2 4.3 8.3 9.5 9.5-5.2 1.2-8.3 4.3-9.5 9.5-1.2-5.2-4.3-8.3-9.5-9.5 5.2-1.2 8.3-4.3 9.5-9.5Z"/></svg>`,
};

function engineIcon(name: string): string {
  return ENGINE_ICONS[name] || ICONS.cpu;
}

type ThemePref = "system" | "light" | "dark";
type SettingSection = "general" | "pet" | "link";
type FeedNav = "chat" | "active" | "silent" | "all" | "done";

let currentTab = "feed";
let activeFeedNav: FeedNav = "chat";
let activeChannelId = "";
let mountedPluginKey = "";
let activeSettingSection: SettingSection = "general";
let showAddDevicePanel = false;
let showAddDeviceAdvanced = false;
let showSharePanel = false;
let sharePromptCopied = false;
let generatedShareUri = "";
let savedMemorySnapshot = "";
let toastTimer: number | null = null;

let cachedOverview: any = null;
let cachedHosts: any = null;
let cachedOutsData: any = null;
let cachedHarnesses: any = null;
let cachedPetMode: "silent" | "companion" = "silent";
let cachedPetVisible = true;
let cachedEmailCfg: any = null;
let petMessages: any[] = [];
let petThinking = false;
let petStreamingText = "";
let pendingReplyQuote: any = null;
let pendingImages: string[] = [];
let chatStream: EventSource | null = null;
let marketplaceCache: any[] | null = null;
let marketplaceQuery = "";
let marketplaceCat = "全部";
let selectedMarketPluginId = "";
let activeEngineId = "";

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
  try {
    const petFrame = document.getElementById("web-pet-overlay") as HTMLIFrameElement | null;
    petFrame?.contentWindow?.postMessage({ type: "onlywhen:theme", theme: t }, "*");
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

// Suppress default WebView context menu (Reload / Inspect Element) on non-text areas
document.addEventListener("contextmenu", (e) => {
  const t = e.target as HTMLElement | null;
  if (t && t.closest("input, textarea, [contenteditable='true']")) return;
  const sel = window.getSelection()?.toString().trim();
  if (sel) return;
  e.preventDefault();
});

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

function clearToast() {
  if (toastTimer) {
    window.clearTimeout(toastTimer);
    toastTimer = null;
  }
  document.getElementById("toast")?.classList.remove("show");
}

function toast(msg: string) {
  const el = document.getElementById("toast")!;
  el.textContent = msg;
  el.classList.add("show");
  if (toastTimer) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toastTimer = null;
    el.classList.remove("show");
  }, 2200);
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
  clearToast();
  currentTab = tab;
  document.querySelectorAll<HTMLButtonElement>(".tab-pill").forEach((b) =>
    b.classList.toggle("active", b.dataset.tab === tab)
  );
  settingsBtn.classList.toggle("active", tab === "settings");
  document.querySelectorAll<HTMLElement>(".pane").forEach((p) =>
    p.classList.toggle("active", p.id === `pane-${tab}`)
  );
  stageEl.classList.toggle("split-mode", tab === "feed" || tab === "switches" || tab === "brain" || tab === "settings");
  if (tab === "settings") {
    updateSettingsSidebar();
    renderSettingsDetail();
  }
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

const hostMenuEl = document.getElementById("host-menu")!;
const connChipEl = document.getElementById("conn-chip")!;

async function selectHostById(hid: string) {
  hostMenuEl.classList.remove("open");
  try {
    const res = await api("/api/hosts/select", { id: hid });
    if (res.kind === "direct" && res.direct_url) {
      localStorage.setItem("ow_server_url", res.direct_url);
      localStorage.setItem("ow_server_token", res.token || "");
    } else {
      localStorage.removeItem("ow_server_url");
      localStorage.removeItem("ow_server_token");
    }
    cachedEmailCfg = null;
    mountedPluginKey = "";
    toast(`已切换至 ${res.active_host_name || hid}`);
    await loadAll();
  } catch (e: any) {
    toast(e.message);
  }
}

function renderHostMenu() {
  const hosts: any[] = cachedHosts?.hosts || [{ id: "local", name: "本机", kind: "local", online: true }];
  const activeId = cachedHosts?.active_host_id || "local";
  hostMenuEl.innerHTML = `
    <div class="host-menu-cap">切换设备</div>
    ${hosts
      .map(
        (h) => `<button class="host-menu-item ${h.id === activeId ? "active" : ""}" data-pick-host="${esc(h.id)}" type="button">
          <span class="md-dot ${h.id === activeId ? "online" : "idle"}"></span>
          <span class="host-menu-name">${esc(h.name)}</span>
          ${h.id === activeId ? `<span style="color:var(--accent);font-weight:600;font-size:12px;">✓</span>` : ""}
        </button>`
      )
      .join("")}
    <div class="host-menu-sep"></div>
    <button class="host-menu-item" id="host-menu-manage" type="button" style="color:var(--muted);">
      <span>+ 连接新设备 / 管理连接…</span>
    </button>
  `;
  hostMenuEl.querySelectorAll<HTMLButtonElement>("[data-pick-host]").forEach((b) =>
    b.addEventListener("click", () => selectHostById(b.dataset.pickHost || "local"))
  );
  document.getElementById("host-menu-manage")?.addEventListener("click", () => {
    hostMenuEl.classList.remove("open");
    activeSettingSection = "link";
    showAddDevicePanel = true;
    updateSettingsSidebar();
    switchView("settings");
  });
}

connChipEl.addEventListener("click", (e) => {
  e.stopPropagation();
  renderHostMenu();
  hostMenuEl.classList.toggle("open");
});
document.addEventListener("click", (e) => {
  if (!(e.target as HTMLElement)?.closest(".host-switcher-wrap")) {
    hostMenuEl.classList.remove("open");
  }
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
  const btns = [
    modeSilent as HTMLButtonElement,
    modeComp as HTMLButtonElement,
    document.getElementById("set-mode-silent") as HTMLButtonElement | null,
    document.getElementById("set-mode-comp") as HTMLButtonElement | null,
  ].filter(Boolean) as HTMLButtonElement[];
  btns.forEach((b) => (b.disabled = true));
  try {
    await api("/api/pet/mode", { mode });
    cachedPetMode = mode;
    modeSilent.classList.toggle("active", mode === "silent");
    modeComp.classList.toggle("active", mode === "companion");
    if (currentTab === "settings" && activeSettingSection === "pet") renderSettingsDetail();
    toast(mode === "companion" ? "已切至实时模式" : "已切至安静模式");
  } catch (e: any) {
    toast(e.message || "切换失败");
  } finally {
    const curBtns = [
      modeSilent as HTMLButtonElement,
      modeComp as HTMLButtonElement,
      document.getElementById("set-mode-silent") as HTMLButtonElement | null,
      document.getElementById("set-mode-comp") as HTMLButtonElement | null,
    ].filter(Boolean) as HTMLButtonElement[];
    curBtns.forEach((b) => (b.disabled = false));
  }
}
modeSilent.addEventListener("click", () => setPetMode("silent"));
modeComp.addEventListener("click", () => setPetMode("companion"));

// Core Pet window toggle button in topbar (native Tauri window OR in-page floating overlay in browser)
const isTauriRuntime = Boolean((window as any).__TAURI_INTERNALS__);
const petBtn = document.getElementById("btn-pet-toggle")!;
let webPetFrame: HTMLIFrameElement | null = null;

function ensureWebPetOverlay(visible: boolean) {
  if (isTauriRuntime) return;
  if (!webPetFrame) {
    webPetFrame = document.createElement("iframe");
    webPetFrame.id = "web-pet-overlay";
    webPetFrame.src = `/pet.html?theme=${encodeURIComponent(getTheme())}`;
    webPetFrame.title = "OnlyWhen Pet";
    webPetFrame.setAttribute("allowtransparency", "true");
    Object.assign(webPetFrame.style, {
      position: "fixed",
      right: "12px",
      bottom: "12px",
      width: "116px",
      height: "116px",
      border: "0",
      background: "transparent",
      colorScheme: "normal",
      zIndex: "90",
      transition: "width 0.16s ease, height 0.16s ease",
    });
    document.body.appendChild(webPetFrame);
  }
  webPetFrame.style.display = visible ? "block" : "none";
}

if (isTauriRuntime) {
  invoke<boolean>("get_pet_visible")
    .then((v) => {
      cachedPetVisible = v;
      petBtn.classList.toggle("active", v);
    })
    .catch(() => {});
} else {
  cachedPetVisible = localStorage.getItem("ow_web_pet_visible") !== "0";
  petBtn.classList.toggle("active", cachedPetVisible);
  ensureWebPetOverlay(cachedPetVisible);
}

async function setPetVisible(next: boolean) {
  cachedPetVisible = next;
  petBtn.classList.toggle("active", next);
  if (isTauriRuntime) {
    try {
      await invoke("set_pet_visible", { visible: next });
    } catch {}
  } else {
    localStorage.setItem("ow_web_pet_visible", next ? "1" : "0");
    ensureWebPetOverlay(next);
  }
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

// Listen for toast / refresh / in-page pet notifications from iframes
window.addEventListener("message", (ev) => {
  const data = ev.data;
  if (!data || typeof data !== "object") return;
  if (data.type === "onlywhen:toast") {
    if (data.message) toast(String(data.message));
    if (data.refresh) {
      marketplaceCache = null;
      loadAll(true);
    }
  } else if (data.type === "onlywhen:pet-size" && webPetFrame) {
    webPetFrame.style.width = data.expanded ? "310px" : "116px";
    webPetFrame.style.height = data.expanded ? "340px" : "116px";
  } else if (data.type === "onlywhen:open-chat") {
    activeFeedNav = "chat";
    switchView("feed");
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
  const imgBtn = document.getElementById("btn-chat-img");
  if (!thread || !quoteSlot || !imgSlot) return;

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

  const thinkingHtml = petStreamingText
    ? `<div class="msg-row pet"><div class="msg-pet-wrap"><div class="msg-pet-text">${esc(petStreamingText)}</div></div></div>`
    : petThinking
    ? `<div class="msg-row pet"><div class="msg-thinking">思考中…</div></div>`
    : "";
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
  if (imgBtn) {
    imgBtn.style.display = visOk ? "" : "none";
    imgBtn.title = "添加图片";
  }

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
            <textarea class="chat-input" id="chat-input" rows="1" placeholder="给宠物发消息…"></textarea>
            <button class="chat-send-btn" type="submit" title="发送">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 19V5M5 12l7-7 7 7"/></svg>
            </button>
          </form>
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
        petStreamingText = "";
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
      } else if (msg.type === "chat_delta" && msg.text) {
        petStreamingText = String(msg.text);
        if (currentTab === "feed" && activeFeedNav === "chat") renderPetChat(true);
      } else if (msg.type === "chat" && msg.message) {
        mergePetMessages([msg.message]);
        if (msg.message.role === "user") {
          petThinking = true;
          petStreamingText = "";
        }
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
      const formatKind = (k: string) => {
        const s = String(k || "").toLowerCase();
        if (s === "email" || s === "mail") return "邮件";
        if (s === "wechat" || s === "wx") return "微信";
        if (s === "timer" || s === "reminder") return "定时提醒";
        return s || "消息";
      };
      const formatTs = (iso: string) => {
        if (!iso) return "";
        const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})/);
        if (!m) return iso;
        const now = new Date();
        const isToday =
          now.getFullYear() === Number(m[1]) &&
          now.getMonth() + 1 === Number(m[2]) &&
          now.getDate() === Number(m[3]);
        return isToday ? `今天 ${m[4]}` : `${m[2]}-${m[3]} ${m[4]}`;
      };
      const listToShow = activeFeedNav === "active" ? spokenActive : spoken;
      for (const d of listToShow) {
        const isAck = Boolean(d.acknowledged);
        const subj = d.message_subject || "重要提醒";
        const kindLabel = formatKind(d.trigger_kind || "");
        const timeLabel = formatTs(d.ts_iso || "");
        rows.push(`
          <div class="sig-row">
            <div class="sig-main">
              <div class="sig-head">
                <span class="tag ${isAck ? "" : "ok"}">${esc(kindLabel)}</span>
                ${isAck ? `<span class="tag">已读</span>` : ""}
                <span class="sig-title">${esc(subj)}</span>
              </div>
              <div class="sig-desc">${esc(d.reason || "")}</div>
              <div class="sig-detail-meta">${esc([kindLabel, timeLabel].filter(Boolean).join(" · "))}</div>
            </div>
            ${
              isAck
                ? ""
                : `<div class="sig-acts">
              <button class="btn sm" data-ack-id="${esc(d.id)}">已读</button>
              <button class="btn sm" data-toloop-id="${esc(d.id)}" data-toloop-what="${esc(subj)}" data-toloop-who="${esc(kindLabel)}">转待办</button>
            </div>`
            }
          </div>`);
      }
    }
    if (activeFeedNav === "silent" || activeFeedNav === "all") {
      const formatKindS = (k: string) => (k === "email" ? "邮件" : k === "wechat" ? "微信" : k || "消息");
      const formatTsS = (iso: string) => {
        const m = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})/);
        return m ? `${m[2]}-${m[3]} ${m[4]}` : iso || "";
      };
      for (const d of silent) {
        rows.push(`
          <div class="sig-row">
            <div class="sig-main">
              <div class="sig-head">
                <span class="tag">已静默</span>
                <span class="sig-title">${esc(d.message_subject || formatKindS(d.trigger_kind || ""))}</span>
              </div>
              <div class="sig-desc">${esc(d.reason || "已忽略，无需处理")}</div>
              <div class="sig-detail-meta">${esc([formatKindS(d.trigger_kind || ""), formatTsS(d.ts_iso || "")].filter(Boolean).join(" · "))}</div>
            </div>
          </div>`);
      }
    }
  }

  const titleMap: Record<string, string> = {
    active: "待处理信号与待办",
    silent: "已静默记录",
    all: "全部信号记录",
    done: "已归档",
  };
  const subMap: Record<string, string> = {
    active: activeCount > 0 ? `${activeCount} 条待处理` : "当前没有待处理事项",
    silent: `${silent.length} 条已静默消息`,
    all: `共 ${loops.length + decisions.length} 条记录`,
    done: "已完成和已忽略的事项保存在这里，可随时恢复",
  };
  const detail = document.getElementById("feed-detail")!;
  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head" style="margin-bottom:14px;">
        <div>
          <div class="detail-title">${titleMap[activeFeedNav] || "信号"}</div>
          <div class="detail-sub">${subMap[activeFeedNav] || ""}</div>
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
      b.disabled = true;
      b.textContent = "处理中…";
      try {
        await api("/api/loops/close", { id });
        toast("已归档");
        await loadAll();
      } catch (e: any) {
        toast(e.message);
        b.disabled = false;
        b.textContent = "完成";
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-snooze-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.snoozeLoop!;
      b.disabled = true;
      b.textContent = "处理中…";
      try {
        await api("/api/loops/snooze", { id, hours: 24 });
        toast("已延后至明天");
        await loadAll();
      } catch (e: any) {
        toast(e.message);
        b.disabled = false;
        b.textContent = "明天";
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-ack-id]").forEach((b) =>
    b.addEventListener("click", async () => {
      const decId = b.dataset.ackId!;
      b.disabled = true;
      b.textContent = "处理中…";
      try {
        await api("/api/decisions/ack", { decision_id: decId });
        toast("已忽略");
        await loadAll();
      } catch (e: any) {
        toast(e.message);
        b.disabled = false;
        b.textContent = "已读";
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

  const sidebar = document.getElementById("ch-sidebar")!;
  if (
    !activeChannelId ||
    (activeChannelId !== "__marketplace__" && !inputsList.some((x) => x.name === activeChannelId))
  ) {
    activeChannelId = inputsList[0]?.name || "__marketplace__";
  }

  const pluginItems = inputsList
    .map((inp) => {
      const icon = inp.name === "email" ? ICONS.mail : ICONS.plugin;
      let dotCls = dotClassForInput(inp);
      if (inp.name === "email" && cachedEmailCfg?.email) {
        const em = cachedEmailCfg.email;
        const hasAny = (em.inboxes?.length || 0) > 0 || (em.targets?.length || 0) > 0;
        if (!hasAny) dotCls = "off";
      }
      return `<button class="md-item ${activeChannelId === inp.name ? "active" : ""}" data-ch-id="${esc(inp.name)}" type="button">
        <span class="md-icon">${icon}</span>
        <span class="md-label">${esc(inp.label || inp.name)}</span>
        <span class="md-dot ${dotCls}"></span>
      </button>`;
    })
    .join("");

  sidebar.innerHTML = `
    <div class="md-head">通道</div>
    <div class="md-group">消息通道</div>
    ${pluginItems}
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
                ? `${
                    p.uninstallable !== false
                      ? `<button class="btn danger" id="mkt-btn-do-uninstall" type="button">卸载</button>`
                      : ""
                  }<button class="btn primary" id="mkt-btn-open-installed" type="button">打开配置</button>`
                : `<button class="btn primary" id="mkt-btn-do-install" type="button">安装</button>`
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
    document.getElementById("mkt-btn-do-install")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget as HTMLButtonElement;
      const orig = btn.textContent || "安装";
      btn.disabled = true;
      btn.textContent = "安装中…";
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
        btn.disabled = false;
        btn.textContent = orig;
      }
    });
    document.getElementById("mkt-btn-do-uninstall")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget as HTMLButtonElement;
      const orig = btn.textContent || "卸载";
      btn.disabled = true;
      btn.textContent = "卸载中…";
      try {
        const res = await api("/api/plugins/marketplace/uninstall", { id: p.id });
        p.installed = false;
        toast(res.message || `已卸载「${p.name}」`);
        marketplaceCache = null;
        if (activeChannelId === p.id) activeChannelId = "email";
        await loadAll();
        renderMarketplace(detail);
      } catch (e: any) {
        toast(e.message);
        btn.disabled = false;
        btn.textContent = orig;
      }
    });
    return;
  }

  // Marketplace grid view
  const cats = ["全部", "即时通讯", "邮件与效率"];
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
                ? `<div style="display:flex;align-items:center;gap:6px;">
                    <span class="tag ok">已安装</span>
                    ${
                      p.uninstallable !== false
                        ? `<button class="btn sm danger" data-mkt-uninstall="${esc(p.id)}" type="button">卸载</button>`
                        : ""
                    }
                  </div>`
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
          <div class="detail-sub">为 OnlyWhen 扩展更多消息通道</div>
        </div>
      </div>

      ${
        list.length > 4
          ? `<div class="mkt-toolbar">
              <input class="mkt-search" id="mkt-search-in" value="${esc(marketplaceQuery)}" placeholder="搜索插件名称或功能…">
              <div class="mode-seg">${catHtml}</div>
            </div>`
          : ""
      }

      <div class="mkt-grid">${cardsHtml}</div>

      <details style="margin-top:24px;">
        <summary style="font-size:12px;color:var(--muted);cursor:pointer;user-select:none;">从 GitHub 或本地安装 / 创建自定义插件</summary>
        <div style="display:flex;gap:8px;margin-top:10px;">
          <input class="field-in" id="mkt-custom-pkg" placeholder="粘贴 github:owner/repo 或本地插件目录路径">
          <button class="btn" id="mkt-btn-custom-install" type="button">安装</button>
        </div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:12px;padding-top:12px;border-top:1px solid var(--border);">
          <span style="font-size:12px;color:var(--muted);">想按统一规范开发自己的通道插件？交给 AI 助手按官方契约生成。</span>
          <button class="btn sm" id="mkt-btn-create-plugin" type="button">复制创建指令</button>
        </div>
      </details>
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
      if ((e.target as HTMLElement).closest("[data-mkt-install], [data-mkt-uninstall]")) return;
      selectedMarketPluginId = card.dataset.mktOpen || "";
      renderMarketplace(detail);
    })
  );
  detail.querySelectorAll<HTMLButtonElement>("[data-mkt-uninstall]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const pid = btn.dataset.mktUninstall || "";
      btn.textContent = "卸载中…";
      btn.disabled = true;
      try {
        const res = await api("/api/plugins/marketplace/uninstall", { id: pid });
        toast(res.message || "已卸载插件");
        marketplaceCache = null;
        if (activeChannelId === pid) activeChannelId = "email";
        await loadAll();
        renderMarketplace(detail);
      } catch (e: any) {
        toast(e.message);
        btn.textContent = "卸载";
        btn.disabled = false;
      }
    })
  );
  document.getElementById("mkt-btn-create-plugin")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const prompt = "请阅读 https://raw.githubusercontent.com/cnatom/onlywhen/main/skills/plugin-creator/SKILL.md ，帮我按 OnlyWhen 插件规范创建一个新插件。";
    await copyText(prompt);
    const orig = btn.textContent || "复制创建指令";
    btn.textContent = "已复制";
    toast("已复制插件创建指令，粘贴给你的 AI 助手即可");
    setTimeout(() => { btn.textContent = orig; }, 1800);
  });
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

  // Case B: Built-in Email channel (progressive disclosure: 0 inputs by default, auto provider detection)
  if (inp && inp.name === "email") {
    const emailOut = outputsList.find((o) => o.name === "email");
    if (!cachedEmailCfg) {
      try {
        cachedEmailCfg = await api("/api/channels/config");
      } catch {}
    }
    const presets: Record<string, any> = cachedEmailCfg?.mail_presets || {};
    const curEmail = cachedEmailCfg?.email || {};
    const inboxes: any[] = curEmail.inboxes || [];
    const targets: any[] = curEmail.targets || [];

    const detectPreset = (addr: string): string => {
      const m = addr.trim().toLowerCase().match(/@([^@\s]+)$/);
      if (!m) return "";
      const dom = m[1];
      if (dom === "qq.com" || dom === "foxmail.com") return "qq";
      if (dom === "163.com" || dom === "126.com" || dom === "yeah.net") return "163";
      if (dom === "gmail.com" || dom === "googlemail.com") return "gmail";
      if (dom === "icloud.com" || dom === "me.com" || dom === "mac.com") return "icloud";
      if (dom === "outlook.com" || dom === "hotmail.com" || dom === "live.com" || dom === "msn.com") return "outlook";
      return "custom";
    };

    const inboxRows = inboxes.length
      ? inboxes
          .map(
            (ib) => `<div class="kv-row">
              <div class="kv-left">
                <div class="kv-name"><span class="md-dot ${ib.enabled !== false ? "online" : "off"}"></span>${esc(ib.label || ib.email)}</div>
                <div class="kv-desc">${esc(ib.email)}</div>
              </div>
              <div class="kv-right">
                <label class="sw" title="开启或暂停监听该收件箱">
                  <input type="checkbox" data-inbox-sw="${esc(ib.id)}" ${ib.enabled !== false ? "checked" : ""}>
                  <span class="sw-track"></span>
                </label>
                ${!ib.builtin ? `<button class="btn sm danger" data-inbox-del="${esc(ib.id)}" type="button">删除</button>` : ""}
              </div>
            </div>`
          )
          .join("")
      : `<div class="kv-row"><div class="kv-desc">暂未添加收件箱</div></div>`;

    const freqLabel = (f: string) => (f === "digest" ? "每日汇总" : f === "all" ? "全部重要" : "仅紧急");
    const targetRows = targets.length
      ? targets
          .map(
            (tg) => `<div class="kv-row">
              <div class="kv-left">
                <div class="kv-name"><span class="md-dot ${tg.enabled !== false ? "online" : "off"}"></span>${esc(tg.label || tg.email)}</div>
                <div class="kv-desc">${esc(tg.email)} · ${esc(freqLabel(tg.frequency || "urgent"))}</div>
              </div>
              <div class="kv-right">
                <label class="sw" title="开启或暂停向该邮箱发送提醒">
                  <input type="checkbox" data-target-sw="${esc(tg.id)}" ${tg.enabled !== false ? "checked" : ""}>
                  <span class="sw-track"></span>
                </label>
                ${!tg.builtin ? `<button class="btn sm danger" data-target-del="${esc(tg.id)}" type="button">删除</button>` : ""}
              </div>
            </div>`
          )
          .join("")
      : `<div class="kv-row"><div class="kv-desc">暂未添加提醒邮箱</div></div>`;

    const previewUrl = `${getServerUrl()}/api/channels/email/preview?actions=1&frequency=urgent`;

    detail.innerHTML = `
      <div class="detail-page">
        <div class="detail-head">
          <div>
            <div class="detail-title">邮箱</div>
            <div class="detail-sub">监听重要来信，或把需要跟进的事项发到指定邮箱</div>
          </div>
        </div>

        <!-- 1. Receive (Inboxes) -->
        <div class="detail-sec" style="margin-top:0;">
          <div class="detail-sec-head" style="display:flex;justify-content:space-between;align-items:center;">
            <span>收件箱（监听）</span>
            <div style="display:flex;align-items:center;gap:10px;">
              <button class="btn sm primary" id="btn-toggle-add-inbox" type="button">+ 添加收件箱</button>
              ${
                inboxes.length
                  ? `<label class="sw" title="收件箱监听总开关">
                      <input type="checkbox" id="em-sw-in" ${inp.enabled ? "checked" : ""}>
                      <span class="sw-track"></span>
                    </label>`
                  : ""
              }
            </div>
          </div>
          ${inboxRows}
          <div class="form-block" id="inbox-add-form" style="display:none;margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--bg-soft);">
            <div class="form-row-2">
              <div>
                <div class="field-lbl">邮箱地址</div>
                <input class="field-in" id="em-addr" type="email" placeholder="you@qq.com / gmail.com / icloud.com" autocomplete="off">
              </div>
              <div>
                <div class="field-lbl">授权码 / 应用专用密码</div>
                <input class="field-in" id="em-pass" type="password" placeholder="填写授权码">
              </div>
            </div>
            <div class="kv-desc" id="em-hint" style="display:none;"></div>
            <div id="em-custom-fields" style="display:none;">
              <div class="form-row-2">
                <div>
                  <div class="field-lbl">收件服务器（IMAP）</div>
                  <input class="field-in" id="em-imap-host" placeholder="imap.example.com">
                </div>
                <div>
                  <div class="field-lbl">发件服务器（SMTP）</div>
                  <input class="field-in" id="em-smtp-host" placeholder="smtp.example.com">
                </div>
              </div>
            </div>
            <div class="probe-out" id="em-probe"></div>
            <div style="display:flex;gap:8px;justify-content:flex-end;">
              <button class="btn sm" id="em-btn-cancel-inbox" type="button">取消</button>
              <button class="btn sm primary" id="em-btn-save-inbox" type="button">验证并添加</button>
            </div>
          </div>
        </div>

        <!-- 2. Send (Targets) -->
        <div class="detail-sec">
          <div class="detail-sec-head" style="display:flex;justify-content:space-between;align-items:center;">
            <span>提醒邮箱（发送）</span>
            <div style="display:flex;align-items:center;gap:10px;">
              <button class="btn sm" id="btn-toggle-add-target" type="button">+ 添加提醒邮箱</button>
              ${
                targets.length
                  ? `<label class="sw" title="邮件提醒总开关">
                      <input type="checkbox" id="em-sw-out" ${emailOut?.enabled ? "checked" : ""}>
                      <span class="sw-track"></span>
                    </label>`
                  : ""
              }
            </div>
          </div>
          ${targetRows}
          <div class="form-block" id="target-add-form" style="display:none;margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--bg-soft);">
            <div class="form-row-2">
              <div>
                <div class="field-lbl">接收邮箱地址</div>
                <input class="field-in" id="tg-email" type="email" placeholder="me@icloud.com" autocomplete="off">
              </div>
              <div>
                <div class="field-lbl">发送频率</div>
                <select class="field-in" id="tg-freq">
                  <option value="urgent">仅紧急事项实时发</option>
                  <option value="digest">每日汇总发一封</option>
                  <option value="all">全部重要事项</option>
                </select>
              </div>
            </div>
            <div style="display:flex;gap:8px;justify-content:flex-end;">
              <button class="btn sm" id="em-btn-cancel-target" type="button">取消</button>
              <button class="btn sm primary" id="em-btn-save-target" type="button">添加</button>
            </div>
          </div>
        </div>

        <details style="margin-top:20px;">
          <summary style="font-size:12px;color:var(--muted);cursor:pointer;user-select:none;">预览提醒邮件样式</summary>
          <div style="margin-top:10px;border:1px solid var(--border-strong);border-radius:10px;overflow:hidden;background:var(--surface-muted);">
            <iframe id="em-preview-frame" data-src="${esc(previewUrl)}" style="width:100%;height:240px;border:0;display:block;" title="提醒邮件预览"></iframe>
          </div>
        </details>
      </div>
    `;

    const addrIn = document.getElementById("em-addr") as HTMLInputElement;
    const hintEl = document.getElementById("em-hint")!;
    const customBox = document.getElementById("em-custom-fields")!;
    const syncDetectedPreset = () => {
      const key = detectPreset(addrIn.value);
      const p = key ? presets[key] : null;
      const hint = p ? p.hint_zh || p.hint_en || "" : "";
      hintEl.textContent = hint;
      hintEl.style.display = hint ? "block" : "none";
      customBox.style.display = key === "custom" ? "block" : "none";
    };
    addrIn.addEventListener("input", syncDetectedPreset);

    document.getElementById("btn-toggle-add-inbox")?.addEventListener("click", () => {
      const f = document.getElementById("inbox-add-form")!;
      const open = f.style.display === "none";
      f.style.display = open ? "flex" : "none";
      if (open) addrIn.focus();
    });
    document.getElementById("em-btn-cancel-inbox")?.addEventListener("click", () => {
      document.getElementById("inbox-add-form")!.style.display = "none";
    });
    document.getElementById("btn-toggle-add-target")?.addEventListener("click", () => {
      const f = document.getElementById("target-add-form")!;
      const open = f.style.display === "none";
      f.style.display = open ? "flex" : "none";
      if (open) (document.getElementById("tg-email") as HTMLInputElement | null)?.focus();
    });
    document.getElementById("em-btn-cancel-target")?.addEventListener("click", () => {
      document.getElementById("target-add-form")!.style.display = "none";
    });

    detail.querySelector("details")?.addEventListener("toggle", (ev) => {
      const det = ev.currentTarget as HTMLDetailsElement;
      const frame = document.getElementById("em-preview-frame") as HTMLIFrameElement | null;
      if (det.open && frame && !frame.src) {
        frame.src = frame.dataset.src || previewUrl;
      }
    });

    document.getElementById("em-sw-in")?.addEventListener("change", async (ev) => {
      const cb = ev.target as HTMLInputElement;
      inp.enabled = cb.checked;
      toast(cb.checked ? "已开启收件箱监听" : "已暂停收件箱监听");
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
      toast(cb.checked ? "已开启邮件提醒" : "已关闭邮件提醒");
      try {
        await api("/api/outputs/toggle", { name: "email", enabled: cb.checked });
      } catch (e: any) {
        cb.checked = !cb.checked;
        if (emailOut) emailOut.enabled = cb.checked;
        toast(e.message);
      }
    });

    const setRowSyncing = (cb: HTMLInputElement, syncing: boolean) => {
      cb.disabled = syncing;
      const right = cb.closest(".kv-right");
      if (!right) return;
      let tag = right.querySelector<HTMLElement>(".sw-sync-tag");
      if (syncing) {
        if (!tag) {
          tag = document.createElement("span");
          tag.className = "sw-sync-tag";
          tag.style.cssText = "font-size:11px;color:var(--muted);";
          tag.textContent = "同步中…";
          right.prepend(tag);
        }
      } else {
        tag?.remove();
      }
    };

    detail.querySelectorAll<HTMLInputElement>("[data-inbox-sw]").forEach((cb) =>
      cb.addEventListener("change", async () => {
        const id = cb.dataset.inboxSw;
        const targetState = cb.checked;
        setRowSyncing(cb, true);
        try {
          await api("/api/channels/email/inboxes/toggle", { id, enabled: targetState });
          const item = inboxes.find((x) => String(x.id) === String(id));
          if (item) item.enabled = targetState;
          const dot = cb.closest(".kv-row")?.querySelector(".md-dot");
          if (dot) dot.className = `md-dot ${targetState ? "online" : "off"}`;
          toast(targetState ? "已开启监听" : "已暂停监听");
        } catch (e: any) {
          cb.checked = !targetState;
          toast(e.message || "同步失败");
        } finally {
          setRowSyncing(cb, false);
        }
      })
    );
    detail.querySelectorAll<HTMLButtonElement>("[data-inbox-del]").forEach((b) =>
      b.addEventListener("click", async () => {
        const prev = b.textContent;
        b.disabled = true;
        b.textContent = "删除中…";
        try {
          await api("/api/channels/email/inboxes/delete", { id: b.dataset.inboxDel });
          cachedEmailCfg = null;
          toast("已删除收件箱");
          await loadAll();
        } catch (e: any) {
          toast(e.message);
          b.disabled = false;
          b.textContent = prev || "删除";
        }
      })
    );

    detail.querySelectorAll<HTMLInputElement>("[data-target-sw]").forEach((cb) =>
      cb.addEventListener("change", async () => {
        const id = cb.dataset.targetSw;
        const targetState = cb.checked;
        setRowSyncing(cb, true);
        try {
          await api("/api/channels/email/targets/toggle", { id, enabled: targetState });
          const item = targets.find((x) => String(x.id) === String(id));
          if (item) item.enabled = targetState;
          const dot = cb.closest(".kv-row")?.querySelector(".md-dot");
          if (dot) dot.className = `md-dot ${targetState ? "online" : "off"}`;
          toast(targetState ? "已开启提醒" : "已暂停提醒");
        } catch (e: any) {
          cb.checked = !targetState;
          toast(e.message || "同步失败");
        } finally {
          setRowSyncing(cb, false);
        }
      })
    );
    detail.querySelectorAll<HTMLButtonElement>("[data-target-del]").forEach((b) =>
      b.addEventListener("click", async () => {
        const prev = b.textContent;
        b.disabled = true;
        b.textContent = "删除中…";
        try {
          await api("/api/channels/email/targets/delete", { id: b.dataset.targetDel });
          cachedEmailCfg = null;
          toast("已删除提醒邮箱");
          await loadAll();
        } catch (e: any) {
          toast(e.message);
          b.disabled = false;
          b.textContent = prev || "删除";
        }
      })
    );

    const readInboxForm = () => {
      const email = addrIn.value.trim();
      const preset = detectPreset(email) || "custom";
      return {
        label: email.split("@")[0] || email,
        mail_preset: preset,
        email,
        password: (document.getElementById("em-pass") as HTMLInputElement).value,
        smtp_host: (document.getElementById("em-smtp-host") as HTMLInputElement).value.trim(),
        imap_host: (document.getElementById("em-imap-host") as HTMLInputElement).value.trim(),
      };
    };

    document.getElementById("em-btn-save-inbox")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget as HTMLButtonElement;
      const probe = document.getElementById("em-probe")!;
      const payload = readInboxForm();
      if (!payload.email || !payload.password) {
        probe.className = "probe-out err";
        probe.textContent = "请填写邮箱地址和授权码";
        return;
      }
      btn.disabled = true;
      btn.textContent = "验证中…";
      probe.className = "probe-out";
      probe.textContent = "正在验证邮箱连接…";
      try {
        const res = await api("/api/channels/email/test", payload);
        if (!res.imap?.ok) {
          probe.className = "probe-out err";
          probe.textContent = `连接失败：${res.imap?.detail || res.smtp?.detail || "请检查邮箱地址与授权码"}`;
          return;
        }
        await api("/api/channels/email/inboxes/save", payload);
        cachedEmailCfg = null;
        toast("已验证并添加收件箱");
        await loadAll();
      } catch (e: any) {
        probe.className = "probe-out err";
        probe.textContent = e.message || "验证失败";
      } finally {
        btn.disabled = false;
        btn.textContent = "验证并添加";
      }
    });

    document.getElementById("em-btn-save-target")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget as HTMLButtonElement;
      const email = (document.getElementById("tg-email") as HTMLInputElement).value.trim();
      if (!email) {
        toast("请填写接收邮箱地址");
        return;
      }
      btn.disabled = true;
      btn.textContent = "添加中…";
      try {
        await api("/api/channels/email/targets/save", {
          label: email.split("@")[0] || email,
          email,
          frequency: (document.getElementById("tg-freq") as HTMLSelectElement).value,
          include_actions: true,
        });
        cachedEmailCfg = null;
        toast("已添加提醒邮箱");
        await loadAll();
      } catch (e: any) {
        toast(e.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "添加";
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
              <div class="kv-name">运行状态</div>
              <div class="kv-desc">桌面端随应用自动运行</div>
            </div>
            <span class="tag ok">${esc(cachedHosts?.active_host_id && cachedHosts.active_host_id !== "local" ? `已连接 · ${cachedHosts.active_host_name || "远程设备"}` : "本机运行正常")}</span>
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
                : "安静模式：仅在有重要消息时提醒，平时不打扰"
            }</div>
          </div>
          <div class="kv-right">
            <div class="mode-seg">
              <button class="mode-opt ${cachedPetMode === "silent" ? "active" : ""}" id="set-mode-silent" type="button">安静</button>
              <button class="mode-opt ${cachedPetMode === "companion" ? "active" : ""}" id="set-mode-comp" type="button">实时</button>
            </div>
          </div>
        </div>

      </div>
    `;
    document.getElementById("set-pet-vis")?.addEventListener("change", (ev) => {
      setPetVisible((ev.target as HTMLInputElement).checked);
    });
    document.getElementById("set-mode-silent")?.addEventListener("click", () => setPetMode("silent"));
    document.getElementById("set-mode-comp")?.addEventListener("click", () => setPetMode("companion"));
    return;
  }

  // activeSettingSection === "link" (Progressive Disclosure: 0 inputs by default)
  const linkInfo = cachedEmailCfg?.link || link || {};
  const hostsList: any[] = cachedHosts?.hosts || [{ id: "local", name: "本机", kind: "local" }];
  const activeHostId = cachedHosts?.active_host_id || "local";
  const lanUrl = linkInfo.lan_url || "http://127.0.0.1:18790";
  const savedRelay = linkInfo.relay_url || "";
  const skillUrl =
    linkInfo.remote_skill_url || "https://raw.githubusercontent.com/cnatom/onlywhen/main/skills/remote-core/SKILL.md";
  const aiRelayPrompt = `请阅读 ${skillUrl} ，帮我部署一个我自己的免费 Cloudflare 加密中继并生成 OnlyWhen 连接码。`;
  const aiServerPrompt = `请阅读 ${skillUrl} ，帮我把 OnlyWhen 部署到我的远程电脑或 Linux 服务器，并配置好安全连接。`;

  const hostRowsHtml = hostsList
    .map((h) => {
      const isLocal = h.id === "local";
      const isActive = h.id === activeHostId;
      const sub = isLocal ? "这台电脑" : "远程设备";
      return `<div class="kv-row">
        <div class="kv-left">
          <div class="kv-name"><span class="md-dot ${isActive ? "online" : "idle"}"></span>${esc(h.name || (isLocal ? "本机" : h.id))}</div>
          <div class="kv-desc">${sub}</div>
        </div>
        <div class="kv-right">
          ${
            isActive
              ? `<span class="tag ok">当前使用</span>`
              : `<button class="btn sm primary" data-use-host="${esc(h.id)}" type="button">切换</button>`
          }
          ${!isLocal ? `<button class="btn sm danger" data-rm-host="${esc(h.id)}" type="button">移除</button>` : ""}
        </div>
      </div>`;
    })
    .join("");

  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head">
        <div>
          <div class="detail-title">设备与连接</div>
          <div class="detail-sub">在多台设备间切换，或允许其他设备连接这台电脑</div>
        </div>
      </div>

      <div class="detail-sec" style="margin-top:0;">
        <div class="detail-sec-head" style="display:flex;justify-content:space-between;align-items:center;">
          <span>我的设备</span>
          <button class="btn sm ${showAddDevicePanel ? "" : "primary"}" id="btn-toggle-add-dev" type="button">
            ${showAddDevicePanel ? "收起" : "+ 连接新设备"}
          </button>
        </div>
        ${hostRowsHtml}

        ${
          showAddDevicePanel
            ? `<div class="form-block" style="margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--bg-soft);">
                <div>
                  <div class="field-lbl">连接码或服务器地址</div>
                  <input class="field-in" id="link-smart-input" placeholder="粘贴连接码（onlywhen://...）或地址（http://...）" autocomplete="off">
                </div>
                <div>
                  <button class="btn sm" id="btn-toggle-add-adv" type="button" style="border:0;background:transparent;padding:2px 0;color:var(--muted);">
                    ${showAddDeviceAdvanced ? "▾" : "▸"} 备注名与访问密钥（可选）
                  </button>
                  ${
                    showAddDeviceAdvanced
                      ? `<div class="form-row-2" style="margin-top:8px;">
                          <div>
                            <div class="field-lbl">设备备注名</div>
                            <input class="field-in" id="link-smart-name" placeholder="如：Windows 电脑 / Linux 服务器">
                          </div>
                          <div>
                            <div class="field-lbl">访问密钥（直连时可选）</div>
                            <input class="field-in" id="link-smart-token" type="password" value="${esc(getServerToken())}" placeholder="留空表示无需密钥">
                          </div>
                        </div>`
                      : ""
                  }
                </div>
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding-top:4px;border-top:1px solid var(--border);">
                  <button class="btn sm" id="btn-copy-ai-server" type="button" style="border:0;background:transparent;padding:2px 0;color:var(--muted);">
                    部署到 Linux 服务器？复制 AI 指令 →
                  </button>
                  <div style="display:flex;gap:8px;">
                    <button class="btn sm" id="btn-cancel-add-dev" type="button">取消</button>
                    <button class="btn sm primary" id="btn-submit-add-dev" type="button">连接</button>
                  </div>
                </div>
              </div>`
            : ""
        }
      </div>

      <div class="detail-sec">
        <div class="detail-sec-head">共享这台电脑</div>
        ${
          savedRelay
            ? `<div class="kv-row">
                <div class="kv-left">
                  <div class="kv-name">允许其他设备连接这台电脑</div>
                  <div class="kv-desc">开启后可生成连接码，在另一台电脑或手机上访问本机</div>
                </div>
                <div class="kv-right">
                  <label class="sw">
                    <input type="checkbox" id="toggle-share-local" ${showSharePanel ? "checked" : ""}>
                    <span class="sw-track"></span>
                  </label>
                </div>
              </div>
              ${
                showSharePanel
                  ? `<div class="form-block" style="margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--bg-soft);">
                      <div>
                        <div class="field-lbl">连接码（在另一台设备粘贴即可）</div>
                        <div style="display:flex;gap:8px;">
                          <input class="field-in" id="link-generated-uri" value="${esc(generatedShareUri)}" readonly placeholder="正在生成连接码…">
                          <button class="btn sm primary" id="btn-link-copy" type="button">复制</button>
                          <button class="btn sm" id="btn-link-init" type="button">重新生成</button>
                        </div>
                      </div>
                    </div>`
                  : ""
              }`
            : `<div class="kv-row">
                <div class="kv-left">
                  <div class="kv-name">尚未完成共享配置</div>
                  <div class="kv-desc">让 AI 助手完成一次配置后，即可生成连接码供其他设备访问</div>
                </div>
                <div class="kv-right">
                  ${sharePromptCopied ? `<button class="btn sm" id="btn-recheck-share" type="button">重新检测</button>` : ""}
                  <button class="btn sm primary" id="btn-copy-ai-relay" type="button">复制 AI 配置指令</button>
                </div>
              </div>`
        }
      </div>
    </div>
  `;

  const generateShareLink = async () => {
    const res = await api("/api/link/init", { relay_url: savedRelay.trim(), direct_url: lanUrl });
    generatedShareUri = String(res.link_uri || "");
    const input = document.getElementById("link-generated-uri") as HTMLInputElement | null;
    if (input) input.value = generatedShareUri;
  };

  detail.querySelectorAll<HTMLButtonElement>("[data-use-host]").forEach((b) =>
    b.addEventListener("click", () => selectHostById(b.dataset.useHost || "local"))
  );
  detail.querySelectorAll<HTMLButtonElement>("[data-rm-host]").forEach((b) =>
    b.addEventListener("click", async () => {
      try {
        await api("/api/hosts/remove", { id: b.dataset.rmHost });
        toast("已移除该远程设备");
        await loadAll();
      } catch (e: any) {
        toast(e.message);
      }
    })
  );

  document.getElementById("btn-toggle-add-dev")?.addEventListener("click", () => {
    showAddDevicePanel = !showAddDevicePanel;
    if (!showAddDevicePanel) showAddDeviceAdvanced = false;
    renderSettingsDetail();
    if (showAddDevicePanel) {
      window.setTimeout(() => document.getElementById("link-smart-input")?.focus(), 20);
    }
  });
  document.getElementById("btn-cancel-add-dev")?.addEventListener("click", () => {
    showAddDevicePanel = false;
    showAddDeviceAdvanced = false;
    renderSettingsDetail();
  });
  document.getElementById("btn-toggle-add-adv")?.addEventListener("click", () => {
    showAddDeviceAdvanced = !showAddDeviceAdvanced;
    renderSettingsDetail();
  });
  document.getElementById("btn-copy-ai-server")?.addEventListener("click", () => {
    navigator.clipboard.writeText(aiServerPrompt);
    toast("已复制，发给你的 AI 助手即可");
  });
  document.getElementById("btn-submit-add-dev")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const raw = ((document.getElementById("link-smart-input") as HTMLInputElement | null)?.value || "").trim();
    const name = ((document.getElementById("link-smart-name") as HTMLInputElement | null)?.value || "").trim();
    const tok = ((document.getElementById("link-smart-token") as HTMLInputElement | null)?.value || "").trim();
    if (!raw) {
      toast("请粘贴连接码或服务器地址");
      return;
    }
    btn.disabled = true;
    btn.textContent = "连接中…";
    try {
      if (/^(onlywhen|owlink):\/\//i.test(raw)) {
        await api("/api/hosts/add", { link_uri: raw, name, activate: true });
        cachedEmailCfg = null;
        showAddDevicePanel = false;
        showAddDeviceAdvanced = false;
        toast("已添加并切换至该设备");
        await loadAll();
      } else if (/^https?:\/\//i.test(raw)) {
        if (raw !== DEFAULT_SERVER) {
          await api("/api/hosts/add", { name: name || raw, direct_url: raw, token: tok, activate: true });
        }
        localStorage.setItem("ow_server_url", raw);
        localStorage.setItem("ow_server_token", tok);
        mountedPluginKey = "";
        cachedEmailCfg = null;
        showAddDevicePanel = false;
        showAddDeviceAdvanced = false;
        toast("已连接该地址");
        await loadAll();
      } else {
        toast("请粘贴连接码（onlywhen://...）或地址（http://...）");
      }
    } catch (e: any) {
      toast(e.message || "连接失败");
    } finally {
      btn.disabled = false;
      btn.textContent = "连接";
    }
  });

  document.getElementById("toggle-share-local")?.addEventListener("change", async (ev) => {
    const cb = ev.target as HTMLInputElement;
    showSharePanel = cb.checked;
    renderSettingsDetail();
    if (showSharePanel && !generatedShareUri) {
      const liveCb = document.getElementById("toggle-share-local") as HTMLInputElement | null;
      const liveBtn = document.getElementById("btn-link-init") as HTMLButtonElement | null;
      if (liveCb) liveCb.disabled = true;
      if (liveBtn) {
        liveBtn.disabled = true;
        liveBtn.textContent = "生成中…";
      }
      try {
        await generateShareLink();
      } catch (e: any) {
        toast(e.message || "生成连接码失败");
      } finally {
        if (liveCb) liveCb.disabled = false;
        if (liveBtn) {
          liveBtn.disabled = false;
          liveBtn.textContent = "重新生成";
        }
      }
    }
  });
  document.getElementById("btn-recheck-share")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    btn.disabled = true;
    btn.textContent = "检测中…";
    try {
      cachedEmailCfg = null;
      await loadAll();
      toast("已重新检测");
    } finally {
      btn.disabled = false;
      btn.textContent = "重新检测";
    }
  });
  document.getElementById("btn-copy-ai-relay")?.addEventListener("click", () => {
    navigator.clipboard.writeText(aiRelayPrompt);
    sharePromptCopied = true;
    renderSettingsDetail();
    toast("已复制，发给你的 AI 助手即可");
  });
  document.getElementById("btn-link-init")?.addEventListener("click", async () => {
    try {
      await generateShareLink();
      toast("已重新生成连接码");
    } catch (e: any) {
      toast(e.message || "生成失败");
    }
  });
  document.getElementById("btn-link-copy")?.addEventListener("click", () => {
    const v = (document.getElementById("link-generated-uri") as HTMLInputElement | null)?.value || generatedShareUri;
    if (v) {
      navigator.clipboard.writeText(v);
      toast("已复制连接码");
    }
  });
}

// =========================================================================
// 3.5 引擎 (Master-Detail: Left Engine List + Bottom Add Engine + Right T3 Code Model Picker)
// =========================================================================
function renderEnginesView(harData: any) {
  const list: any[] = harData.harnesses || [];
  const active = String(harData.active || "");
  const sidebar = document.getElementById("eng-sidebar")!;
  const visibleList = list.filter((h) => h.visible_in_sidebar !== false);

  if (
    !activeEngineId ||
    (activeEngineId !== "__add_engine__" && !visibleList.some((x) => x.name === activeEngineId))
  ) {
    activeEngineId =
      (visibleList.some((x) => x.name === active) ? active : visibleList[0]?.name) || "__add_engine__";
  }

  const mkRow = (h: any) => {
    const isAct = h.name === active;
    const ready = h.installed && h.authenticated;
    const dotCls = isAct ? "online" : ready ? "idle" : "off";
    return `<button class="md-item ${activeEngineId === h.name ? "active" : ""}" data-eng-id="${esc(h.name)}" type="button">
      <span class="md-icon">${engineIcon(h.name)}</span>
      <span class="md-label">${esc(h.label)}</span>
      <span class="md-dot ${dotCls}" title="${isAct ? "当前使用" : ready ? "已就绪" : "未就绪"}"></span>
    </button>`;
  };

  sidebar.innerHTML = `
    <div class="md-head">引擎</div>
    <div class="md-group">已启用</div>
    ${
      visibleList.length
        ? visibleList.map(mkRow).join("")
        : `<div style="padding:8px 10px;font-size:12px;color:var(--muted);">暂未在左侧显示引擎</div>`
    }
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

async function copyText(text: string) {
  const s = String(text || "");
  if (!s) return;
  try {
    await navigator.clipboard.writeText(s);
    return;
  } catch {
    // Fallback for restricted clipboard contexts
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = s;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  } catch {}
}

async function openExternalUrl(url: string) {
  const target = (url || "").trim();
  if (!target) return;
  try {
    await invoke("open_external_url", { url: target });
    return;
  } catch {
    // Non-Tauri browser fallback (e.g. Playwright E2E)
  }
  window.open(target, "_blank", "noopener,noreferrer");
}

const upgradingEngines = new Set<string>();
const upgradePollers = new Map<string, number>();
const activeAuthSessions = new Map<string, any>();
const authPollers = new Map<string, number>();

function ensureAuthPoller(engName: string) {
  if (authPollers.has(engName)) return;
  const tid = window.setInterval(async () => {
    try {
      const st = await api(`/api/harnesses/auth/status?name=${encodeURIComponent(engName)}`);
      if (!st || st.status === "idle") {
        window.clearInterval(tid);
        authPollers.delete(engName);
        activeAuthSessions.delete(engName);
        return;
      }
      const prev = activeAuthSessions.get(engName) || {};
      const merged = { ...prev, ...st };
      activeAuthSessions.set(engName, merged);
      if (st.status === "done") {
        window.clearInterval(tid);
        authPollers.delete(engName);
        merged.message = st.account_label
          ? `已登录为 ${st.account_label}${st.account_plan ? ` · ${st.account_plan}` : ""}，正在刷新模型…`
          : "登录成功，正在刷新模型…";
        if (cachedHarnesses) renderEngineDetail(cachedHarnesses);
        await api("/api/harnesses/refresh", {}).catch(() => {});
        await loadAll(true);
        setTimeout(() => {
          activeAuthSessions.delete(engName);
          if (cachedHarnesses) renderEngineDetail(cachedHarnesses);
        }, 2200);
      } else if (st.status === "error") {
        window.clearInterval(tid);
        authPollers.delete(engName);
        if (cachedHarnesses) renderEngineDetail(cachedHarnesses);
      }
    } catch {}
  }, 2200);
  authPollers.set(engName, tid);
}

function ensureUpgradePoller(engName: string, label: string) {
  if (upgradePollers.has(engName)) return;
  const tid = window.setInterval(async () => {
    try {
      const st = await api(`/api/harnesses/upgrade/status?name=${encodeURIComponent(engName)}`);
      if (st.status === "running") return;
      window.clearInterval(tid);
      upgradePollers.delete(engName);
      upgradingEngines.delete(engName);
      if (cachedHarnesses && Array.isArray(cachedHarnesses.harnesses)) {
        for (const h of cachedHarnesses.harnesses) {
          if (h.name === engName) h.upgrade_status = st.status || "idle";
        }
      }
      if (st.status === "done") {
        toast(st.message || `${label} 已升级完成`);
        await api("/api/harnesses/refresh", {}).catch(() => {});
        await loadAll(true);
      } else if (st.status === "error") {
        toast(st.message || `${label} 升级失败`);
        if (cachedHarnesses) renderEnginesView(cachedHarnesses);
      }
    } catch {}
  }, 3000);
  upgradePollers.set(engName, tid);
}

function renderEngineDetail(harData: any) {
  const detail = document.getElementById("eng-detail")!;
  const list: any[] = harData.harnesses || [];

  // Engine Directory (CC Switch visibility toggles × Plugin Marketplace card grid)
  if (activeEngineId === "__add_engine__") {
    detail.innerHTML = `
      <div class="detail-page">
        <div class="detail-head" style="margin-bottom:16px;">
          <div>
            <div class="detail-title">引擎目录</div>
            <div class="detail-sub">选择要使用的本地 AI 引擎，或安装新引擎</div>
          </div>
          <div class="kv-right">
            <button class="btn sm" id="btn-eng-refresh-all" type="button">重新扫描</button>
          </div>
        </div>

        <div class="mkt-grid">
          ${list
            .map((c) => {
              const statusTxt = c.installed ? (c.version || "已安装") : "未安装";
              return `<div class="mkt-card" style="cursor:default;">
                <div class="mkt-card-top">
                  <div style="display:flex;align-items:flex-start;gap:10px;min-width:0;">
                    <span class="md-icon" style="margin-top:2px;flex-shrink:0;">${engineIcon(c.name)}</span>
                    <div style="min-width:0;">
                      <div class="mkt-card-name">${esc(c.label)}</div>
                      <div class="mkt-card-tag">${esc(c.tagline || "")}</div>
                    </div>
                  </div>
                  ${
                    c.installed
                      ? `<label class="sw" title="在左侧栏显示或隐藏">
                          <input type="checkbox" data-vis-cli="${esc(c.name)}" ${c.visible_in_sidebar !== false ? "checked" : ""}>
                          <span class="sw-track"></span>
                        </label>`
                      : c.can_install
                      ? `<button class="btn sm primary" data-inst-cli="${esc(c.name)}" type="button">安装</button>`
                      : `<span class="tag">未安装</span>`
                  }
                </div>
                <div class="mkt-card-foot">
                  <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(statusTxt)}</span>
                  <span style="flex-shrink:0;">${c.installed ? (c.visible_in_sidebar !== false ? "已显示" : "已隐藏") : ""}</span>
                </div>
              </div>`;
            })
            .join("")}
        </div>
        <div class="probe-out" id="cli-inst-out" style="margin-top:14px;"></div>
      </div>
    `;

    document.getElementById("btn-eng-refresh-all")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget as HTMLButtonElement;
      btn.disabled = true;
      btn.textContent = "扫描中…";
      try {
        await api("/api/harnesses/refresh", {});
        toast("已重新扫描本地引擎");
        await loadAll();
      } catch (e: any) {
        toast(e.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "重新扫描";
      }
    });

    detail.querySelectorAll<HTMLInputElement>("[data-vis-cli]").forEach((cb) =>
      cb.addEventListener("change", async () => {
        const name = cb.dataset.visCli!;
        const visible = cb.checked;
        const target = list.find((x) => x.name === name);
        if (target) target.visible_in_sidebar = visible;
        renderEnginesView(harData);
        try {
          await api("/api/harnesses/visibility", { name, visible });
        } catch (e: any) {
          if (target) target.visible_in_sidebar = !visible;
          renderEnginesView(harData);
          toast(e.message);
        }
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
          outEl.textContent = `✓ ${res.message || "安装成功"}`;
          toast(`${name} 安装成功`);
          await loadAll();
        } catch (e: any) {
          outEl.className = "probe-out err";
          outEl.textContent = e.message;
          b.disabled = false;
          b.textContent = "安装";
        }
      })
    );
    return;
  }

  // Clean CLI Engine Detail (Real discovered models, zero AI-smell tags)
  const eng = list.find((x) => x.name === activeEngineId);
  if (!eng) {
    detail.innerHTML = `<div class="detail-page"><div class="empty">请从左侧选择一个引擎</div></div>`;
    return;
  }
  const isAct = eng.name === harData.active;
  const models: any[] = eng.models || [];
  const rLevels: string[] = eng.reasoning_levels || [];
  const engState: string = eng.state || (eng.installed ? "ready" : "not_installed");
  const isUpgrading = upgradingEngines.has(eng.name) || eng.upgrade_status === "running";
  if (eng.upgrade_status === "running") {
    upgradingEngines.add(eng.name);
    ensureUpgradePoller(eng.name, eng.label);
  }
  if (eng.auth_session && eng.auth_session.status && eng.auth_session.status !== "idle" && !activeAuthSessions.has(eng.name)) {
    activeAuthSessions.set(eng.name, eng.auth_session);
    if (eng.auth_session.status === "pending" || eng.auth_session.status === "starting") {
      ensureAuthPoller(eng.name);
    }
  }
  const authSess = activeAuthSessions.get(eng.name) || null;
  const acctLabel = String(eng.account_label || "").trim();
  const acctPlan = String(eng.account_plan || "").trim();
  const acctText = acctLabel ? (acctPlan ? `${acctLabel} · ${acctPlan}` : acctLabel) : eng.authenticated ? "已登录" : "尚未登录";
  const hasUpdate = Boolean(eng.update_available && eng.latest_version);
  const subParts = [eng.version || eng.detail || eng.tagline || ""];
  if (isUpgrading) subParts.push("后台正在升级，切换页面不会中断…");
  else if (hasUpdate) subParts.push(`可升级至 ${eng.latest_version}（旧版本可能缺少新模型）`);

  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head">
        <div style="display:flex;align-items:flex-start;gap:12px;">
          <span class="md-icon" style="margin-top:4px;">${engineIcon(eng.name)}</span>
          <div>
            <div class="detail-title">${esc(eng.label)}</div>
            <div class="detail-sub">${esc(subParts.filter(Boolean).join(" · "))}</div>
          </div>
        </div>
        <div class="kv-right">
          ${
            eng.installed && eng.can_upgrade && (engState === "broken" || hasUpdate || isUpgrading)
              ? `<button class="btn sm primary" id="eng-btn-upgrade" data-e2e="engine.upgrade" type="button" ${
                  isUpgrading ? "disabled" : ""
                }>${
                  isUpgrading ? "升级中…" : engState === "broken" ? "修复 / 升级" : `升级至 ${esc(eng.latest_version)}`
                }</button>`
              : ""
          }
          ${
            engState === "ready"
              ? `<button class="btn sm" id="eng-btn-refresh" data-e2e="engine.refresh" type="button">刷新模型</button>`
              : ""
          }
          ${
            engState === "not_installed" && eng.can_install
              ? `<button class="btn sm primary" id="eng-btn-install" data-e2e="engine.install" type="button">安装</button>`
              : engState === "ready" && isAct
              ? `<span class="tag ok">当前使用中</span>`
              : engState === "ready"
              ? `<button class="btn sm primary" id="eng-btn-use" data-e2e="engine.use" type="button">设为当前引擎</button>`
              : ""
          }
        </div>
      </div>

      ${
        eng.installed && engState !== "broken"
          ? `<div class="kv-row" id="eng-account-row" style="border-top:1px solid var(--border);">
              <div class="kv-left">
                <div class="kv-name">当前账号</div>
                <div class="kv-desc" style="display:flex;align-items:center;gap:6px;">
                  <span class="md-dot ${eng.authenticated || acctLabel ? "online" : "off"}"></span>
                  <span id="eng-account-label">${esc(acctText)}</span>
                </div>
              </div>
              <div class="kv-right">
                ${
                  eng.supports_device_auth
                    ? `<button class="btn sm ${engState === "needs_auth" ? "primary" : ""}" id="eng-btn-login" data-e2e="engine.login" type="button" ${
                        authSess && (authSess.status === "starting" || authSess.status === "pending") ? "disabled" : ""
                      }>${
                        authSess && (authSess.status === "starting" || authSess.status === "pending")
                          ? "等待授权中…"
                          : eng.authenticated || acctLabel
                          ? "切换账号"
                          : "登录账号"
                      }</button>`
                    : ""
                }
                ${
                  eng.supports_api_config
                    ? `<button class="btn sm ${engState === "needs_auth" ? "primary" : ""}" id="eng-btn-cfg-auth" data-e2e="engine.config-auth" type="button">${
                        acctLabel ? "修改配置" : "配置账号"
                      }</button>`
                    : ""
                }
              </div>
            </div>`
          : ""
      }

      ${
        engState === "broken"
          ? `<div class="kv-row" style="border-top:1px solid var(--border);">
              <div class="kv-left">
                <div class="kv-name" style="color:var(--red);">引擎运行异常</div>
                <div class="kv-desc">${esc(eng.health_error || "目标设备上的可执行文件异常，请点击右上角「修复 / 升级」。")}</div>
              </div>
            </div>`
          : ""
      }

      <!-- Remote Device-Code OAuth persistent status panel (Codex) -->
      <div class="form-block" id="eng-device-auth-box" style="display:${authSess ? "block" : "none"};margin:12px 0;padding:14px 16px;border-radius:9px;background:var(--surface-muted);border:1px solid ${
        authSess?.status === "done"
          ? "var(--green)"
          : authSess?.status === "error"
          ? "var(--red)"
          : "var(--border-strong)"
      };">
        ${
          authSess?.status === "done"
            ? `<div style="display:flex;align-items:center;gap:8px;color:var(--green);font-size:13px;font-weight:500;">
                <span>✓</span>
                <span id="eng-auth-status-txt">${esc(authSess.message || "登录成功，正在刷新模型…")}</span>
              </div>`
            : authSess?.status === "error"
            ? `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;">
                <span style="color:var(--red);font-size:12.5px;" id="eng-auth-status-txt">× ${esc(authSess.message || "登录失败")}</span>
                <button class="btn sm" id="eng-btn-close-auth" type="button">关闭</button>
              </div>`
            : `<div style="font-size:12.5px;color:var(--ink-2);margin-bottom:8px;" id="eng-auth-hint">请在浏览器打开下方链接并输入一次性验证码：</div>
              <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px;">
                <code id="eng-auth-code" style="font-size:16px;font-weight:600;letter-spacing:0.08em;padding:6px 12px;border-radius:7px;background:var(--bg);border:1px solid var(--border-strong);user-select:text;">${esc(authSess?.code || "")}</code>
                <button class="btn sm primary" id="eng-btn-open-auth-url" data-e2e="engine.open-auth-url" type="button">${
                  authSess?._opened ? "已打开浏览器，重新打开" : "复制验证码并打开登录"
                }</button>
                <button class="btn sm" id="eng-btn-close-auth" type="button" style="margin-left:auto;">取消</button>
              </div>
              <div style="font-size:11.5px;color:var(--muted);margin-bottom:4px;word-break:break-all;user-select:text;" id="eng-auth-url-txt">${esc(authSess?.url || "")}</div>
              <div style="display:flex;align-items:center;gap:6px;font-size:12px;color:var(--accent);" id="eng-auth-status-txt">
                <span class="md-dot online"></span>
                <span>${esc(authSess?.message || "正在等待浏览器完成授权，切换页面不会中断…")}</span>
              </div>`
        }
      </div>

      <!-- CC-Switch style provider credential panel (OpenCode) -->
      <div class="form-block" id="eng-api-auth-box" style="display:none;margin:12px 0;padding:14px 16px;border-radius:9px;background:var(--surface-muted);border:1px solid var(--border-strong);">
        <div style="font-size:12.5px;font-weight:500;margin-bottom:10px;">配置 ${esc(eng.label)} 账号凭证</div>
        <div style="display:grid;grid-template-columns:1fr 2fr;gap:8px;margin-bottom:8px;">
          <input class="field-in" id="eng-auth-provider" value="openai" placeholder="服务商（如 openai / deepseek）">
          <input class="field-in" id="eng-auth-key" type="password" placeholder="API Key">
        </div>
        <div style="display:flex;gap:8px;align-items:center;">
          <input class="field-in" id="eng-auth-baseurl" placeholder="Base URL（可选，官方默认可留空）">
          <button class="btn sm" id="eng-btn-cancel-api-auth" type="button">取消</button>
          <button class="btn sm primary" id="eng-btn-save-api-auth" type="button">保存并刷新</button>
        </div>
      </div>

      ${
        engState === "ready" && eng.supports_reasoning && rLevels.length
          ? `<div class="kv-row" style="border-top:1px solid var(--border);">
              <div class="kv-left">
                <div class="kv-name">推理强度</div>
                <div class="kv-desc">较低档位响应更快，适合日常对话</div>
              </div>
              <div class="kv-right">
                <div class="mode-seg">
                  ${rLevels
                    .map(
                      (lv) =>
                        `<button class="mode-opt ${eng.reasoning === lv ? "active" : ""}" data-pick-reason="${esc(lv)}" data-e2e="engine.reasoning" type="button">${esc(lv)}</button>`
                    )
                    .join("")}
                </div>
              </div>
            </div>`
          : ""
      }

      ${
        engState === "ready"
          ? `<div class="detail-sec">
              <div class="detail-sec-head">可用模型${models.length ? `（${models.length}）` : ""}</div>
              ${
                models.length
                  ? `<div class="model-opt-list">
                      ${models
                        .map(
                          (m) => `<button class="model-opt-row ${m.id === eng.model ? "active" : ""}" data-pick-model="${esc(m.id)}" data-e2e="engine.select-model" type="button">
                            <span class="model-opt-id">${esc(m.id)}</span>
                            <span class="model-opt-mark" style="color:var(--accent);font-weight:600;font-size:13px;">${m.id === eng.model ? "✓" : ""}</span>
                          </button>`
                        )
                        .join("")}
                    </div>`
                  : `<div class="kv-row">
                      <div class="kv-left">
                        <div class="kv-desc">暂未读到模型列表，请点击右上角「刷新模型」或「重新登录」。</div>
                      </div>
                    </div>`
              }
            </div>`
          : ""
      }
      <div class="probe-out" id="eng-probe"></div>
    </div>
  `;

  detail.querySelectorAll<HTMLButtonElement>("[data-pick-model]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const mId = btn.dataset.pickModel || "";
      if (!mId || mId === eng.model) return;
      const allBtns = Array.from(detail.querySelectorAll<HTMLButtonElement>("[data-pick-model]"));
      const mark = btn.querySelector(".model-opt-mark");
      const origMark = mark?.textContent || "";
      allBtns.forEach((b) => { b.disabled = true; });
      if (mark) mark.textContent = "切换中…";
      try {
        const res = await api("/api/harnesses/model", { name: eng.name, model: mId });
        toast(`已切换模型：${mId}`);
        if (res.harnesses_snapshot) {
          cachedHarnesses = res.harnesses_snapshot;
          renderEnginesView(res.harnesses_snapshot);
        } else {
          await loadAll(true);
        }
      } catch (e: any) {
        toast(e.message || "切换模型失败");
        allBtns.forEach((b) => { b.disabled = false; });
        if (mark) mark.textContent = origMark;
      }
    })
  );

  detail.querySelectorAll<HTMLButtonElement>("[data-pick-reason]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const lv = btn.dataset.pickReason || "";
      if (!lv || lv === eng.reasoning) return;
      const allBtns = Array.from(detail.querySelectorAll<HTMLButtonElement>("[data-pick-reason]"));
      const origTxt = btn.textContent || lv;
      allBtns.forEach((b) => { b.disabled = true; });
      btn.textContent = "保存中…";
      try {
        const res = await api("/api/harnesses/model", { name: eng.name, reasoning: lv });
        toast(`推理强度已设为 ${lv}`);
        if (res.harnesses_snapshot) {
          cachedHarnesses = res.harnesses_snapshot;
          renderEnginesView(res.harnesses_snapshot);
        } else {
          await loadAll(true);
        }
      } catch (e: any) {
        toast(e.message || "设置推理强度失败");
        allBtns.forEach((b) => { b.disabled = false; });
        btn.textContent = origTxt;
      }
    })
  );

  document.getElementById("eng-btn-refresh")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const orig = btn.textContent || "刷新模型";
    btn.disabled = true;
    btn.textContent = "刷新中…";
    try {
      const res = await api("/api/harnesses/refresh", {});
      toast("已刷新模型列表");
      if (res.harnesses_snapshot) {
        cachedHarnesses = res.harnesses_snapshot;
        renderEnginesView(res.harnesses_snapshot);
      } else {
        await loadAll(true);
      }
    } catch (e: any) {
      toast(e.message || "刷新失败");
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("eng-btn-upgrade")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const orig = btn.textContent || "升级";
    upgradingEngines.add(eng.name);
    btn.disabled = true;
    btn.textContent = "升级中…";
    try {
      const res = await api("/api/harnesses/upgrade", { name: eng.name });
      if (res.status === "running") {
        toast(`已在后台开始升级 ${eng.label}，可自由切换页面`);
        ensureUpgradePoller(eng.name, eng.label);
        if (cachedHarnesses) renderEngineDetail(cachedHarnesses);
      } else {
        upgradingEngines.delete(eng.name);
        toast(res.message || `${eng.label} 已升级完成`);
        if (res.harnesses_snapshot) {
          cachedHarnesses = res.harnesses_snapshot;
          renderEnginesView(res.harnesses_snapshot);
        } else {
          await loadAll(true);
        }
      }
    } catch (e: any) {
      upgradingEngines.delete(eng.name);
      toast(e.message || "升级失败");
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("eng-btn-login")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const orig = btn.textContent || "登录账号";
    btn.disabled = true;
    btn.textContent = "获取验证码…";
    try {
      const res = await api("/api/harnesses/auth/start", { name: eng.name });
      activeAuthSessions.set(eng.name, {
        engine: eng.name,
        status: res.status || "pending",
        code: res.code || "",
        url: res.url || "https://auth.openai.com/codex/device",
        message: res.message || "正在等待浏览器完成授权，切换页面不会中断…",
        _opened: false,
      });
      ensureAuthPoller(eng.name);
      if (cachedHarnesses) renderEngineDetail(cachedHarnesses);
    } catch (e: any) {
      toast(e.message || "发起登录失败");
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("eng-btn-open-auth-url")?.addEventListener("click", async () => {
    const sess = activeAuthSessions.get(eng.name);
    if (!sess) return;
    if (sess.code) await copyText(sess.code);
    sess._opened = true;
    sess.message = "已打开浏览器，正在等待授权完成…";
    toast("已复制验证码，正在系统浏览器打开登录页…");
    if (cachedHarnesses) renderEngineDetail(cachedHarnesses);
    await openExternalUrl(sess.url || "https://auth.openai.com/codex/device");
  });

  document.getElementById("eng-btn-close-auth")?.addEventListener("click", async () => {
    const tid = authPollers.get(eng.name);
    if (tid) {
      window.clearInterval(tid);
      authPollers.delete(eng.name);
    }
    activeAuthSessions.delete(eng.name);
    api("/api/harnesses/auth/cancel", { name: eng.name }).catch(() => {});
    if (cachedHarnesses) renderEngineDetail(cachedHarnesses);
  });

  document.getElementById("eng-btn-cfg-auth")?.addEventListener("click", () => {
    const box = document.getElementById("eng-api-auth-box")!;
    box.style.display = box.style.display === "block" ? "none" : "block";
  });
  document.getElementById("eng-btn-cancel-api-auth")?.addEventListener("click", () => {
    const box = document.getElementById("eng-api-auth-box")!;
    box.style.display = "none";
  });
  document.getElementById("eng-btn-save-api-auth")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const provider = (document.getElementById("eng-auth-provider") as HTMLInputElement).value.trim() || "openai";
    const api_key = (document.getElementById("eng-auth-key") as HTMLInputElement).value.trim();
    const base_url = (document.getElementById("eng-auth-baseurl") as HTMLInputElement).value.trim();
    if (!api_key) {
      toast("请输入 API Key");
      return;
    }
    btn.disabled = true;
    btn.textContent = "保存中…";
    try {
      const res = await api("/api/harnesses/auth/configure", { name: eng.name, provider, api_key, base_url });
      toast(res.message || "已保存凭证并刷新模型");
      if (res.harnesses_snapshot) {
        cachedHarnesses = res.harnesses_snapshot;
        renderEnginesView(res.harnesses_snapshot);
      } else {
        await loadAll(true);
      }
    } catch (e: any) {
      toast(e.message || "保存凭证失败");
      btn.disabled = false;
      btn.textContent = "保存并刷新";
    }
  });

  document.getElementById("eng-btn-use")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const orig = btn.textContent || "设为当前引擎";
    btn.disabled = true;
    btn.textContent = "切换中…";
    try {
      const res = await api("/api/harnesses/use", { provider: eng.name });
      toast(`已切换至 ${eng.label}`);
      if (res.harnesses_snapshot) {
        cachedHarnesses = res.harnesses_snapshot;
        renderEnginesView(res.harnesses_snapshot);
      } else {
        await loadAll(true);
      }
    } catch (e: any) {
      toast(e.message || "切换引擎失败");
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  document.getElementById("eng-btn-install")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const probe = document.getElementById("eng-probe")!;
    btn.disabled = true;
    btn.textContent = "安装中…";
    probe.className = "probe-out";
    probe.textContent = `正在安装 ${eng.label}…`;
    try {
      const res = await api("/api/harnesses/install", { name: eng.name });
      probe.className = "probe-out ok";
      probe.textContent = `✓ ${res.message || "安装成功"}`;
      toast(`${eng.label} 安装成功`);
      await loadAll(true);
    } catch (e: any) {
      probe.className = "probe-out err";
      probe.textContent = `× ${e.message}`;
      btn.disabled = false;
      btn.textContent = "安装";
    }
  });
}

// =========================================================================
// 4. Master Refresh Loop
// =========================================================================
async function loadAll(force = true) {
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
    if (overview.hosts) cachedHosts = overview.hosts;
    cachedOutsData = outsData;
    cachedHarnesses = harData;
    dot.classList.add("ok");
    const link = overview.link || {};
    if (cachedHosts?.active_host_name) {
      lbl.textContent = cachedHosts.active_host_name;
    } else if ((link.paired && link.role === "companion") || isRemote) {
      lbl.textContent = "远端";
    } else {
      lbl.textContent = "本机";
    }

    cachedPetMode = petMeta.mode === "companion" ? "companion" : "silent";
    modeSilent.classList.toggle("active", cachedPetMode === "silent");
    modeComp.classList.toggle("active", cachedPetMode === "companion");

    renderFeed(overview);
    const activeEl = document.activeElement;
    const isTypingInForm = Boolean(
      activeEl && (activeEl.tagName === "INPUT" || activeEl.tagName === "TEXTAREA" || activeEl.tagName === "SELECT")
    );
    const paneBusy = (id: string) => Boolean(document.getElementById(id)?.querySelector("button:disabled, input:disabled"));
    if (
      force ||
      !(
        currentTab === "switches" &&
        (paneBusy("pane-switches") || (isTypingInForm && document.getElementById("pane-switches")?.contains(activeEl)))
      )
    ) {
      renderChannelsView(outsData);
    }
    if (
      force ||
      !(
        currentTab === "brain" &&
        (paneBusy("pane-brain") || (isTypingInForm && document.getElementById("pane-brain")?.contains(activeEl)))
      )
    ) {
      renderEnginesView(harData);
    }
    if (
      currentTab === "settings" &&
      (force || !(paneBusy("pane-settings") || (isTypingInForm && document.getElementById("pane-settings")?.contains(activeEl))))
    ) {
      renderSettingsDetail();
    }

    // Memory
    const memStr = overview.memory || "";
    const memEl = document.getElementById("mem-text") as HTMLTextAreaElement;
    const saveMemBtn = document.getElementById("btn-save-mem") as HTMLButtonElement | null;
    savedMemorySnapshot = memStr;
    if (document.activeElement !== memEl) {
      memEl.value = memStr;
      if (saveMemBtn) saveMemBtn.disabled = true;
    }
    document.getElementById("mem-chars")!.textContent = String(memEl.value.length);
  } catch {
    dot.classList.remove("ok");
    lbl.textContent = "启动中";
    window.setTimeout(loadAll, 1200);
  }
}

document.getElementById("mem-text")?.addEventListener("input", () => {
  const memEl = document.getElementById("mem-text") as HTMLTextAreaElement;
  const saveMemBtn = document.getElementById("btn-save-mem") as HTMLButtonElement | null;
  document.getElementById("mem-chars")!.textContent = String(memEl.value.length);
  if (saveMemBtn) saveMemBtn.disabled = memEl.value === savedMemorySnapshot;
});

document.getElementById("btn-save-mem")!.addEventListener("click", async (ev) => {
  const btn = ev.currentTarget as HTMLButtonElement;
  const content = (document.getElementById("mem-text") as HTMLTextAreaElement).value;
  btn.disabled = true;
  btn.textContent = "保存中…";
  try {
    await api("/api/memory", { content });
    savedMemorySnapshot = content;
    toast("已保存");
    await loadAll();
  } catch (e: any) {
    toast(e.message);
    btn.disabled = false;
  } finally {
    btn.textContent = "保存修改";
  }
});

loadAll();
connectPetChatStream();
window.setInterval(() => loadAll(false), 15000);

// OpenClaw-style minimal first-launch onboarding (skip automatically for veteran users with existing data)
function maybeShowOnboarding() {
  if (localStorage.getItem("ow_onboarded") === "1") return;
  const hasVeteranData =
    Boolean(cachedOverview?.link?.paired) ||
    Boolean((cachedOverview?.memory || "").trim()) ||
    Boolean((cachedOverview?.decisions || []).length) ||
    getServerUrl() !== DEFAULT_SERVER;
  if (hasVeteranData) {
    localStorage.setItem("ow_onboarded", "1");
    return;
  }
  const el = document.getElementById("onboard-overlay");
  if (el) el.style.display = "flex";
}
const dismissOnboarding = () => {
  localStorage.setItem("ow_onboarded", "1");
  const el = document.getElementById("onboard-overlay");
  if (el) el.style.display = "none";
};
document.getElementById("ob-btn-close")?.addEventListener("click", dismissOnboarding);
document.getElementById("ob-btn-local")?.addEventListener("click", dismissOnboarding);
document.getElementById("ob-btn-remote")?.addEventListener("click", () => {
  localStorage.setItem("ow_onboarded", "1");
  const el = document.getElementById("onboard-overlay");
  if (el) el.style.display = "none";
  activeSettingSection = "link";
  showAddDevicePanel = true;
  updateSettingsSidebar();
  switchView("settings");
});
window.setTimeout(maybeShowOnboarding, 700);

// Sync navigation & refreshes triggered from the native pet context menu
listen<any>("main-navigate", (ev) => {
  const p = ev.payload || {};
  if (p.section) {
    activeSettingSection = p.section as SettingSection;
    if (p.section === "link") showAddDevicePanel = false;
    updateSettingsSidebar();
  }
  if (p.tab) switchView(String(p.tab));
}).catch(() => {});

listen<any>("pet-menu-action", () => {
  window.setTimeout(() => {
    refreshAll().catch(() => {});
  }, 350);
}).catch(() => {});
