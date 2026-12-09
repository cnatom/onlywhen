import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";

const DEFAULT_SERVER =
  window.location.protocol.startsWith("http") && window.location.port !== "1420"
    ? window.location.origin
    : "http://127.0.0.1:18790";
function getServerUrl(): string {
  return (localStorage.getItem("ow_server_url") || DEFAULT_SERVER).replace(/\/+$/, "");
}

const petSvg = document.getElementById("white-pet")!;
const bubbleEl = document.getElementById("bubble")!;
const menuEl = document.getElementById("menu")!;
const petBox = document.getElementById("pet-box")!;
const replyForm = document.getElementById("b-reply-form") as HTMLFormElement;
const replyInput = document.getElementById("b-input") as HTMLInputElement;
const quoteBox = document.getElementById("b-quote")!;
const quoteMeta = document.getElementById("b-quote-meta")!;
const quoteSnip = document.getElementById("b-quote-snip")!;

let curState = "idle";
let stateTimer: number | null = null;
let bubbleTimer: number | null = null;
let hoverExpandTimer: number | null = null;
let postDragShrinkTimer: number | null = null;
let clickTimer: number | null = null;
let bubbleHovered = false;
let petHovered = false;
let inputFocused = false;
let lastTtlSec = 12;
let hasRealBubble = false;
let dndActive = false;
let expectingReply = false;

function playState(state: string, durationMs = 3600) {
  curState = state || "idle";
  petSvg.setAttribute("class", `white-pet state-${curState}`);
  if (stateTimer) window.clearTimeout(stateTimer);
  if (curState !== "idle" && durationMs > 0) {
    stateTimer = window.setTimeout(() => playState("idle", 0), durationMs);
  }
}

const isEmbeddedInPage = window.parent && window.parent !== window;

function applyPetTheme(t: string | null) {
  if (t === "light" || t === "dark") {
    document.documentElement.setAttribute("data-theme", t);
  } else {
    document.documentElement.removeAttribute("data-theme");
  }
}
applyPetTheme(new URLSearchParams(window.location.search).get("theme"));
window.addEventListener("message", (ev) => {
  if (ev.data && ev.data.type === "onlywhen:theme") applyPetTheme(ev.data.theme);
});
let lastExpanded = false;
let shrinkTimer: number | null = null;

function applyWindowSize(expanded: boolean) {
  if (expanded === lastExpanded) return;
  lastExpanded = expanded;
  if (isEmbeddedInPage) {
    try {
      window.parent.postMessage({ type: "onlywhen:pet-size", expanded }, "*");
    } catch {}
    return;
  }
  invoke("set_pet_expanded", { expanded }).catch(() => {});
}

function syncWindowSize(immediate = false) {
  const open = bubbleEl.classList.contains("show") || menuEl.classList.contains("open");
  if (shrinkTimer) {
    window.clearTimeout(shrinkTimer);
    shrinkTimer = null;
  }
  if (open || immediate) {
    applyWindowSize(open);
  } else {
    // Wait briefly for bubble fade-out before shrinking the native window back to 108x108
    shrinkTimer = window.setTimeout(() => {
      shrinkTimer = null;
      const stillOpen = bubbleEl.classList.contains("show") || menuEl.classList.contains("open");
      applyWindowSize(stillOpen);
    }, 180);
  }
}

function scheduleHideMs(delayMs: number) {
  const ms = Math.max(150, delayMs);
  if (bubbleTimer) window.clearTimeout(bubbleTimer);
  if (bubbleHovered || petHovered || inputFocused || replyInput.value.trim()) return;
  bubbleTimer = window.setTimeout(() => {
    bubbleTimer = null;
    if (!bubbleHovered && !petHovered && !inputFocused && !replyInput.value.trim()) {
      bubbleEl.classList.remove("show");
      syncWindowSize();
    }
  }, ms);
}

function scheduleHide(ttlSec: number) {
  lastTtlSec = Math.max(3, ttlSec);
  scheduleHideMs(lastTtlSec * 1000);
}

function showBubble(title: string, text: string, ttlSec = 12, quote?: any, isReal = true) {
  if (isReal) hasRealBubble = true;
  document.getElementById("b-title")!.textContent = title || "OnlyWhen";
  document.getElementById("b-text")!.textContent = text || "";
  if (quote && typeof quote === "object" && (quote.snippet || quote.context)) {
    const meta = [quote.source_label || quote.source, quote.context, quote.sender].filter(Boolean).join(" · ");
    quoteMeta.textContent = `↳ ${meta}`;
    quoteSnip.textContent = String(quote.snippet || "");
    quoteBox.classList.add("show");
  } else {
    quoteBox.classList.remove("show");
  }
  bubbleEl.classList.add("show");
  syncWindowSize(true);
  scheduleHide(ttlSec);
}

bubbleEl.addEventListener("mouseenter", () => {
  bubbleHovered = true;
  if (bubbleTimer) window.clearTimeout(bubbleTimer);
});
bubbleEl.addEventListener("mouseleave", () => {
  bubbleHovered = false;
  if (bubbleEl.classList.contains("show")) scheduleHideMs(300);
});
replyInput.addEventListener("mousedown", (e) => {
  e.stopPropagation();
  invoke("focus_window").catch(() => {});
  getCurrentWindow().setFocus().catch(() => {});
  window.setTimeout(() => replyInput.focus(), 10);
});
replyInput.addEventListener("focus", () => {
  inputFocused = true;
  if (bubbleTimer) window.clearTimeout(bubbleTimer);
});
replyInput.addEventListener("blur", () => {
  inputFocused = false;
  if (bubbleEl.classList.contains("show")) scheduleHideMs(320);
});

document.getElementById("b-close")!.addEventListener("click", () => {
  bubbleEl.classList.remove("show");
  syncWindowSize();
});
document.getElementById("b-expand")!.addEventListener("click", () => {
  if (isEmbeddedInPage) {
    window.parent.postMessage({ type: "onlywhen:open-chat" }, "*");
    return;
  }
  invoke("show_main_window").catch(() => {});
});

replyForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = replyInput.value.trim();
  if (!text) return;
  replyInput.value = "";
  expectingReply = true;
  playState("review", 12000);
  showBubble("OnlyWhen", "思考中…", 15);
  try {
    await fetch(`${getServerUrl()}/api/pet/reply`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
  } catch {
    showBubble("OnlyWhen", "发送失败，请检查引擎连接。", 6);
  }
});

// Native cross-platform drag (distinguishes drag vs click cleanly)
let pointerDown = false;
let didDrag = false;
let startX = 0;
let startY = 0;

petBox.addEventListener("mouseenter", () => {
  petHovered = true;
  if (bubbleTimer) window.clearTimeout(bubbleTimer);
  if (hoverExpandTimer) window.clearTimeout(hoverExpandTimer);
  if (!pointerDown && curState === "idle") playState("jumping", 1000);
  if (!pointerDown && !bubbleEl.classList.contains("show")) {
    // Brief delay so grabbing the pet to drag never triggers an expand/shrink jump
    hoverExpandTimer = window.setTimeout(() => {
      hoverExpandTimer = null;
      if (!petHovered || pointerDown || bubbleEl.classList.contains("show")) return;
      if (hasRealBubble) {
        bubbleEl.classList.add("show");
        syncWindowSize(true);
      } else {
        showBubble("OnlyWhen", "我在听，有什么想聊的或要我记下的？", 8, undefined, false);
      }
    }, 240);
  }
});
petBox.addEventListener("mouseleave", () => {
  petHovered = false;
  if (hoverExpandTimer) {
    window.clearTimeout(hoverExpandTimer);
    hoverExpandTimer = null;
  }
  if (bubbleEl.classList.contains("show")) {
    scheduleHideMs(300);
  } else if (lastExpanded && !menuEl.classList.contains("open")) {
    syncWindowSize();
  }
});
petBox.addEventListener("mousedown", (e) => {
  if (e.button !== 0) return;
  if (hoverExpandTimer) {
    window.clearTimeout(hoverExpandTimer);
    hoverExpandTimer = null;
  }
  pointerDown = true;
  didDrag = false;
  startX = e.screenX;
  startY = e.screenY;
});
window.addEventListener("mousemove", (e) => {
  if (!pointerDown || didDrag) return;
  if (Math.hypot(e.screenX - startX, e.screenY - startY) > 4) {
    didDrag = true;
    pointerDown = false;
    if (hoverExpandTimer) {
      window.clearTimeout(hoverExpandTimer);
      hoverExpandTimer = null;
    }
    menuEl.classList.remove("open");
    // Preserve current bubble visibility during drag (do not hide an open dialog,
    // and never resize the native window right before startDragging()).
    getCurrentWindow()
      .startDragging()
      .catch(() => {})
      .finally(() => {
        if (postDragShrinkTimer) window.clearTimeout(postDragShrinkTimer);
        postDragShrinkTimer = window.setTimeout(() => {
          postDragShrinkTimer = null;
          if (!bubbleEl.classList.contains("show") && !menuEl.classList.contains("open")) {
            syncWindowSize(true);
          }
        }, 220);
      });
  }
});
window.addEventListener("mouseup", () => {
  pointerDown = false;
});
if (!isEmbeddedInPage) {
  getCurrentWindow()
    .onMoved(() => {
      if (!lastExpanded || bubbleEl.classList.contains("show") || menuEl.classList.contains("open")) return;
      if (postDragShrinkTimer) window.clearTimeout(postDragShrinkTimer);
      postDragShrinkTimer = window.setTimeout(() => {
        postDragShrinkTimer = null;
        if (!bubbleEl.classList.contains("show") && !menuEl.classList.contains("open")) {
          syncWindowSize(true);
        }
      }, 260);
    })
    .catch(() => {});
}
// Left-click: expand dialog and focus input; Double-click: open main window
petBox.addEventListener("click", (e) => {
  e.stopPropagation();
  if (didDrag) {
    didDrag = false;
    return;
  }
  if (clickTimer) {
    window.clearTimeout(clickTimer);
    clickTimer = null;
  }
  clickTimer = window.setTimeout(() => {
    clickTimer = null;
    menuEl.classList.remove("open");
    if (hasRealBubble) {
      bubbleEl.classList.add("show");
      syncWindowSize(true);
    } else {
      showBubble("OnlyWhen", "我在听，有什么想聊的或要我记下的？", 20, undefined, false);
    }
    invoke("focus_window").catch(() => {});
    getCurrentWindow().setFocus().catch(() => {});
    window.setTimeout(() => replyInput.focus(), 40);
  }, 200);
});

petBox.addEventListener("dblclick", (e) => {
  e.stopPropagation();
  if (clickTimer) {
    window.clearTimeout(clickTimer);
    clickTimer = null;
  }
  if (hoverExpandTimer) {
    window.clearTimeout(hoverExpandTimer);
    hoverExpandTimer = null;
  }
  menuEl.classList.remove("open");
  bubbleEl.classList.remove("show");
  syncWindowSize(true);
  if (isEmbeddedInPage) {
    window.parent.postMessage({ type: "onlywhen:open-chat" }, "*");
    return;
  }
  invoke("show_main_window").catch(() => {});
});

// Block default WebView context menu (Reload / Inspect Element) everywhere except text inputs
document.addEventListener("contextmenu", (e) => {
  const target = e.target as HTMLElement | null;
  if (target && target.closest("input, textarea, [contenteditable='true']")) {
    return;
  }
  e.preventDefault();
});

// Right-click on pet: show native OS context menu with submenus (no window expansion needed)
async function openPetNativeContextMenu() {
  if (hoverExpandTimer) {
    window.clearTimeout(hoverExpandTimer);
    hoverExpandTimer = null;
  }
  if (isEmbeddedInPage) {
    menuEl.classList.toggle("open");
    syncWindowSize(true);
    return;
  }
  let mode = "silent";
  let curDnd = dndActive;
  let hosts: Array<{ id: string; label: string; selected: boolean }> = [
    { id: "local", label: "本机", selected: true },
  ];
  try {
    const [petRes, hostRes] = await Promise.all([
      fetch(`${getServerUrl()}/api/pet/pets`).then((r) => r.json()).catch(() => null),
      fetch(`${getServerUrl()}/api/hosts`).then((r) => r.json()).catch(() => null),
    ]);
    if (petRes && petRes.ok) {
      mode = petRes.mode === "companion" ? "companion" : "silent";
      curDnd = Boolean(petRes.dnd_active);
      dndActive = curDnd;
    }
    if (hostRes && hostRes.ok && Array.isArray(hostRes.hosts) && hostRes.hosts.length > 0) {
      const selId = String(hostRes.active_host_id || hostRes.selected_host_id || "local");
      hosts = hostRes.hosts.map((h: any) => ({
        id: String(h.id || "local"),
        label: String(h.name || h.label || h.id || "本机"),
        selected: String(h.id || "local") === selId,
      }));
    }
  } catch {}
  invoke("show_pet_context_menu", {
    payload: { mode, dnd_active: curDnd, hosts },
  }).catch(() => {});
}

petBox.addEventListener("contextmenu", (e) => {
  e.preventDefault();
  e.stopPropagation();
  void openPetNativeContextMenu();
});

document.addEventListener("click", () => {
  if (menuEl.classList.contains("open")) {
    menuEl.classList.remove("open");
    syncWindowSize();
  }
});

// Menu actions
document.getElementById("m-chat")!.addEventListener("click", () => {
  menuEl.classList.remove("open");
  showBubble("OnlyWhen", "我在听，有什么想聊的或要我记下的？", 20);
  window.setTimeout(() => replyInput.focus(), 50);
});
document.getElementById("m-open")!.addEventListener("click", () => {
  menuEl.classList.remove("open");
  syncWindowSize();
  if (isEmbeddedInPage) {
    window.parent.postMessage({ type: "onlywhen:open-chat" }, "*");
    return;
  }
  invoke("show_main_window").catch(() => {});
});
async function switchMode(mode: "silent" | "companion") {
  menuEl.classList.remove("open");
  await fetch(`${getServerUrl()}/api/pet/mode`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode }),
  });
  playState("waving", 2400);
  showBubble(
    "OnlyWhen",
    mode === "companion" ? "已切至实时模式，聊天时我会在一旁即时提示。" : "已切至安静模式，仅在必要时提醒。",
    4,
    undefined,
    false
  );
}
async function setDnd(minutes: number) {
  const res = await fetch(`${getServerUrl()}/api/pet/mode`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dnd_minutes: minutes }),
  })
    .then((r) => r.json())
    .catch(() => null);
  dndActive = Boolean(res?.dnd_active ?? minutes > 0);
  playState("waving", 1800);
  const label =
    minutes <= 0
      ? "已取消勿扰，恢复正常提醒。"
      : minutes >= 60
        ? "已开启勿扰 1 小时，期间不会主动弹出提醒。"
        : `已开启勿扰 ${minutes} 分钟，期间不会主动弹出提醒。`;
  showBubble("OnlyWhen", label, 3.5, undefined, false);
}
async function selectHostFromMenu(hostId: string) {
  try {
    const res = await fetch(`${getServerUrl()}/api/hosts/select`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ host_id: hostId }),
    }).then((r) => r.json());
    const name =
      res?.active_host_name || res?.selected_host?.name || res?.selected_host?.label || (hostId === "local" ? "本机" : hostId);
    playState("waving", 2000);
    showBubble("OnlyWhen", `已切换至「${name}」`, 3.5, undefined, false);
  } catch {
    showBubble("OnlyWhen", "切换设备失败，请打开主窗口重试。", 4, undefined, false);
  }
}

if (!isEmbeddedInPage) {
  listen<boolean>("pet-hover", (event) => {
    const inside = Boolean(event.payload);
    if (inside) {
      petHovered = true;
      if (bubbleTimer) window.clearTimeout(bubbleTimer);
      if (hoverExpandTimer) window.clearTimeout(hoverExpandTimer);
      if (!pointerDown && curState === "idle") playState("jumping", 1000);
      if (!pointerDown && !bubbleEl.classList.contains("show")) {
        hoverExpandTimer = window.setTimeout(() => {
          hoverExpandTimer = null;
          if (!petHovered || pointerDown || bubbleEl.classList.contains("show")) return;
          if (hasRealBubble) {
            bubbleEl.classList.add("show");
            syncWindowSize(true);
          } else {
            showBubble("OnlyWhen", "我在听，有什么想聊的或要我记下的？", 8, undefined, false);
          }
        }, 220);
      }
    } else {
      petHovered = false;
      bubbleHovered = false;
      if (hoverExpandTimer) {
        window.clearTimeout(hoverExpandTimer);
        hoverExpandTimer = null;
      }
      if (bubbleEl.classList.contains("show")) {
        scheduleHideMs(280);
      } else if (lastExpanded && !menuEl.classList.contains("open")) {
        syncWindowSize();
      }
    }
  }).catch(() => {});

  listen<any>("pet-menu-action", (event) => {
    const p = event.payload || {};
    if (p.action === "mode" && (p.mode === "silent" || p.mode === "companion")) {
      void switchMode(p.mode);
    } else if (p.action === "dnd") {
      void setDnd(Number(p.minutes || 0));
    } else if (p.action === "select_host" && p.host_id) {
      void selectHostFromMenu(String(p.host_id));
    }
  }).catch(() => {});
}

document.getElementById("m-silent")!.addEventListener("click", () => switchMode("silent"));
document.getElementById("m-companion")!.addEventListener("click", () => switchMode("companion"));

// Real-time SSE connection
function connectStream() {
  const es = new EventSource(`${getServerUrl()}/api/pet/stream`);
  es.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === "bubble") {
        if (dndActive && !expectingReply) return;
        expectingReply = false;
        playState(msg.state || "waving", Math.max(3000, (msg.ttl_sec || 12) * 1000));
        showBubble(msg.title || "OnlyWhen", msg.text || "", msg.ttl_sec || 12, msg.quote);
      } else if (msg.type === "chat_delta" && msg.text) {
        if (dndActive && !expectingReply) return;
        hasRealBubble = true;
        document.getElementById("b-title")!.textContent = "OnlyWhen";
        document.getElementById("b-text")!.textContent = String(msg.text);
        quoteBox.classList.remove("show");
        if (!bubbleEl.classList.contains("show")) {
          bubbleEl.classList.add("show");
          syncWindowSize(true);
        }
        if (bubbleTimer) window.clearTimeout(bubbleTimer);
      } else if (msg.type === "state") {
        playState(msg.state || "idle", msg.state === "idle" ? 0 : 4000);
      }
    } catch {}
  };
  es.onerror = () => {
    es.close();
    window.setTimeout(connectStream, 3000);
  };
}
connectStream();
