import { invoke } from "@tauri-apps/api/core";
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
let bubbleHovered = false;
let petHovered = false;
let inputFocused = false;
let lastTtlSec = 12;
let hasRealBubble = false;

function playState(state: string, durationMs = 3600) {
  curState = state || "idle";
  petSvg.setAttribute("class", `white-pet state-${curState}`);
  if (stateTimer) window.clearTimeout(stateTimer);
  if (curState !== "idle" && durationMs > 0) {
    stateTimer = window.setTimeout(() => playState("idle", 0), durationMs);
  }
}

const isEmbeddedInPage = window.parent && window.parent !== window;

function notifyParentSize() {
  if (!isEmbeddedInPage) return;
  const open = bubbleEl.classList.contains("show") || menuEl.classList.contains("open");
  try {
    window.parent.postMessage({ type: "onlywhen:pet-size", expanded: open }, "*");
  } catch {}
}

function scheduleHide(ttlSec: number) {
  lastTtlSec = Math.max(3, ttlSec);
  if (bubbleTimer) window.clearTimeout(bubbleTimer);
  if (bubbleHovered || petHovered || inputFocused || replyInput.value.trim()) return;
  bubbleTimer = window.setTimeout(() => {
    if (!bubbleHovered && !petHovered && !inputFocused && !replyInput.value.trim()) {
      bubbleEl.classList.remove("show");
      notifyParentSize();
    }
  }, lastTtlSec * 1000);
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
  notifyParentSize();
  scheduleHide(ttlSec);
}

bubbleEl.addEventListener("mouseenter", () => {
  bubbleHovered = true;
  if (bubbleTimer) window.clearTimeout(bubbleTimer);
});
bubbleEl.addEventListener("mouseleave", () => {
  bubbleHovered = false;
  if (bubbleEl.classList.contains("show")) scheduleHide(3.5);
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
  if (bubbleEl.classList.contains("show")) scheduleHide(6);
});

document.getElementById("b-close")!.addEventListener("click", () => {
  bubbleEl.classList.remove("show");
  notifyParentSize();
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
  if (!pointerDown && curState === "idle") playState("jumping", 1000);
  if (!pointerDown && !bubbleEl.classList.contains("show")) {
    if (hasRealBubble) {
      bubbleEl.classList.add("show");
    } else {
      showBubble("OnlyWhen", "我在听，有什么想聊的或要我记下的？", 8, undefined, false);
    }
  }
});
petBox.addEventListener("mouseleave", () => {
  petHovered = false;
  if (bubbleEl.classList.contains("show")) scheduleHide(3.5);
});
petBox.addEventListener("mousedown", (e) => {
  if (e.button !== 0) return;
  pointerDown = true;
  didDrag = false;
  startX = e.screenX;
  startY = e.screenY;
});
window.addEventListener("mousemove", (e) => {
  if (!pointerDown || didDrag) return;
  if (Math.hypot(e.screenX - startX, e.screenY - startY) > 4) {
    didDrag = true;
    menuEl.classList.remove("open");
    getCurrentWindow().startDragging().catch(() => {});
  }
});
window.addEventListener("mouseup", () => {
  pointerDown = false;
});
petBox.addEventListener("click", (e) => {
  e.stopPropagation();
  if (didDrag) {
    didDrag = false;
    return;
  }
  menuEl.classList.toggle("open");
  notifyParentSize();
});
document.addEventListener("click", () => {
  menuEl.classList.remove("open");
  notifyParentSize();
});

// Menu actions
document.getElementById("m-chat")!.addEventListener("click", () => {
  menuEl.classList.remove("open");
  showBubble("OnlyWhen", "我在听，有什么想聊的或要我记下的？", 20);
  window.setTimeout(() => replyInput.focus(), 50);
});
document.getElementById("m-open")!.addEventListener("click", () => {
  menuEl.classList.remove("open");
  notifyParentSize();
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
    6
  );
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
        playState(msg.state || "waving", Math.max(3000, (msg.ttl_sec || 12) * 1000));
        showBubble(msg.title || "OnlyWhen", msg.text || "", msg.ttl_sec || 12, msg.quote);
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
