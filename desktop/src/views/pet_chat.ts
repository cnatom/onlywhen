/** Desktop Pet Chat view, SSE message stream, image attachments, and quote replies. */

import { api, getServerUrl, toast } from "../core/api";
import { compressImageFile, esc, fmtTime, ICON_COPY, ICON_IMAGE, ICON_REPLY } from "../core/dom";
import { appState, reloadAll } from "../core/state";
import type { PetMessage, PetQuote } from "../core/types";

export function mergePetMessages(incoming: PetMessage[]): void {
  const map = new Map<string, PetMessage>();
  for (const m of appState.petMessages) {
    if (m && m.id) map.set(String(m.id), m);
  }
  for (const m of incoming || []) {
    if (m && m.id) map.set(String(m.id), m);
  }
  appState.petMessages = Array.from(map.values())
    .sort((a, b) => Number(a.ts || 0) - Number(b.ts || 0))
    .slice(-120);
}

function canSendImagesNow(): boolean {
  return Boolean(appState.cachedHarnesses?.active_vision);
}

async function attachImageFiles(files: FileList | File[]): Promise<void> {
  if (!canSendImagesNow()) {
    const lbl = appState.cachedHarnesses?.active_label || "当前引擎";
    toast(`当前引擎「${lbl}」为纯文本模型，不支持看图，请在「引擎」中切换多模态模型`);
    return;
  }
  const arr = Array.from(files).filter((f) => f.type.startsWith("image/"));
  if (!arr.length) return;
  for (const f of arr.slice(0, 4 - appState.pendingImages.length)) {
    try {
      const uri = await compressImageFile(f);
      if (uri) appState.pendingImages.push(uri);
    } catch {}
  }
  updatePetChatDynamic(false);
}

function renderQuoteCard(q: PetQuote | null | undefined): string {
  if (!q || typeof q !== "object" || (!q.snippet && !q.context)) return "";
  const meta = [q.source_label || q.source, q.context, q.sender].filter(Boolean).join(" · ");
  return `<div class="quote-card" title="点击展开或收起原文">
    <div class="quote-meta"><span>↳</span><span>${esc(meta || "引用")}</span></div>
    ${q.snippet ? `<div class="quote-text">${esc(q.snippet)}</div>` : ""}
  </div>`;
}

function renderMsgImages(imgs: string[]): string {
  if (!Array.isArray(imgs) || !imgs.length) return "";
  const base = getServerUrl();
  return `<div class="msg-images">${imgs
    .map((u) => {
      const src = String(u).startsWith("data:") || String(u).startsWith("http") ? String(u) : `${base}${u}`;
      return `<img class="msg-img" src="${esc(src)}" alt="图片">`;
    })
    .join("")}</div>`;
}

export function updatePetChatDynamic(scrollToBottom = false): void {
  const thread = document.getElementById("chat-thread");
  const quoteSlot = document.getElementById("reply-quote-slot");
  const imgSlot = document.getElementById("img-strip-slot");
  const imgBtn = document.getElementById("btn-chat-img");
  if (!thread || !quoteSlot || !imgSlot) return;

  const msgHtml = appState.petMessages.length
    ? appState.petMessages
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

  const thinkingHtml = appState.petStreamingText
    ? `<div class="msg-row pet"><div class="msg-pet-wrap"><div class="msg-pet-text">${esc(appState.petStreamingText)}</div></div></div>`
    : appState.petThinking
    ? `<div class="msg-row pet"><div class="msg-thinking">思考中…</div></div>`
    : "";
  thread.innerHTML = `${msgHtml}${thinkingHtml}`;

  thread.querySelectorAll<HTMLElement>(".quote-card").forEach((card) =>
    card.addEventListener("click", () => card.classList.toggle("expanded"))
  );
  thread.querySelectorAll<HTMLButtonElement>("[data-copy-msg]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const m = appState.petMessages.find((x) => String(x.id) === btn.dataset.copyMsg);
      if (m?.text) {
        navigator.clipboard.writeText(String(m.text));
        toast("已复制消息");
      }
    })
  );
  thread.querySelectorAll<HTMLButtonElement>("[data-quote-msg]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const m = appState.petMessages.find((x) => String(x.id) === btn.dataset.quoteMsg);
      if (!m) return;
      appState.pendingReplyQuote = {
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

  quoteSlot.innerHTML = appState.pendingReplyQuote
    ? `<div class="reply-quote-bar">
        <span class="reply-quote-text">↳ 引用 ${esc(appState.pendingReplyQuote.source_label || "消息")}：${esc(appState.pendingReplyQuote.snippet || "")}</span>
        <button class="reply-quote-close" id="btn-cancel-quote" type="button" title="取消引用">×</button>
      </div>`
    : "";
  document.getElementById("btn-cancel-quote")?.addEventListener("click", () => {
    appState.pendingReplyQuote = null;
    updatePetChatDynamic(false);
    document.getElementById("chat-input")?.focus();
  });

  imgSlot.innerHTML = appState.pendingImages.length
    ? `<div class="img-strip">${appState.pendingImages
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
      appState.pendingImages.splice(Number(b.dataset.rmImg), 1);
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

export function renderPetChat(scrollToBottom = false): void {
  const detail = document.getElementById("feed-detail")!;
  // Mount chat shell ONCE so 15s background polling never destroys #chat-input or steals focus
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
        const lbl = appState.cachedHarnesses?.active_label || "当前引擎";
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
      if (!text && !appState.pendingImages.length) return;
      if (appState.pendingImages.length && !canSendImagesNow()) {
        toast("当前模型不支持看图，请先在「引擎」中切换多模态模型");
        return;
      }
      input.value = "";
      const quoteToSend = appState.pendingReplyQuote;
      const imgsToSend = [...appState.pendingImages];
      appState.pendingReplyQuote = null;
      appState.pendingImages = [];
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
      appState.petThinking = true;
      updatePetChatDynamic(true);
      try {
        const body: Record<string, unknown> = { text, msg_id: optId };
        if (quoteToSend) body.quote = quoteToSend;
        if (imgsToSend.length) body.images = imgsToSend;
        await api("/api/pet/reply", body);
      } catch (e: any) {
        appState.petThinking = false;
        appState.petMessages = appState.petMessages.filter((m) => String(m.id) !== optId);
        if (!input.value) input.value = text;
        if (!appState.pendingReplyQuote && quoteToSend) appState.pendingReplyQuote = quoteToSend;
        if (!appState.pendingImages.length && imgsToSend.length) appState.pendingImages = imgsToSend;
        toast(e.message || "发送失败，草稿已恢复");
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

export function connectPetChatStream(): void {
  if (appState.chatStream) {
    try {
      appState.chatStream.close();
    } catch {}
    appState.chatStream = null;
  }
  const es = new EventSource(`${getServerUrl()}/api/pet/stream`);
  appState.chatStream = es;
  es.onmessage = (ev) => {
    if (appState.chatStream !== es) return;
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === "bubble" && msg.text) {
        appState.petThinking = false;
        appState.petStreamingText = "";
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
        if (appState.currentTab === "feed" && appState.activeFeedNav === "chat") renderPetChat(true);
        const reportId = String(msg.report_id || "");
        if (reportId.startsWith("rt:")) {
          void reloadAll(false).then(() => {
            if (appState.chatStream === es && !appState.cachedOverview?.decisions?.some((d) => d.id === reportId)) {
              return reloadAll(false);
            }
          });
        }
      } else if (msg.type === "chat_delta" && msg.text) {
        appState.petStreamingText = String(msg.text);
        if (appState.currentTab === "feed" && appState.activeFeedNav === "chat") renderPetChat(true);
      } else if (msg.type === "chat" && msg.message) {
        mergePetMessages([msg.message]);
        if (msg.message.role === "user") {
          appState.petThinking = true;
          appState.petStreamingText = "";
        }
        if (appState.currentTab === "feed" && appState.activeFeedNav === "chat") renderPetChat(true);
      }
    } catch {}
  };
  es.onerror = () => {
    if (appState.chatStream !== es) return;
    es.close();
    appState.chatStream = null;
    window.setTimeout(() => {
      if (!appState.chatStream) connectPetChatStream();
    }, 3500);
  };
}
