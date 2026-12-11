/** Desktop Pet Chat view, SSE message stream, image attachments, and quote replies. */

import { api, getServerUrl, toast } from "../core/api";
import { compressImageFile, engineIcon, esc, fmtTime, ICON_COPY, ICON_IMAGE, ICON_REPLY } from "../core/dom";
import { copyText } from "../core/platform";
import { appState, navigateTab, reloadAll } from "../core/state";
import type { HarnessItem, PetMessage, PetQuote } from "../core/types";
import { renderChatOnboarding, shouldShowChatOnboarding } from "./onboarding";

let _petThinkingTimer: number | null = null;
let _overviewRefreshTimer: number | null = null;
let _docPopoverListenersBound = false;

function clearPetThinkingState(): void {
  appState.petThinking = false;
  appState.petThinkingSince = 0;
  appState.petStreamingText = "";
  if (_petThinkingTimer !== null) {
    window.clearTimeout(_petThinkingTimer);
    _petThinkingTimer = null;
  }
}

function armPetThinkingGuard(): void {
  appState.petThinking = true;
  if (!appState.petThinkingSince) {
    appState.petThinkingSince = Date.now() / 1000;
  }
  if (_petThinkingTimer !== null) {
    window.clearTimeout(_petThinkingTimer);
  }
  const epoch = appState.deviceEpoch;
  _petThinkingTimer = window.setTimeout(() => {
    _petThinkingTimer = null;
    if (epoch !== appState.deviceEpoch || !appState.petThinking) return;
    clearPetThinkingState();
    toast("回复等待超时，请重试或检查远程设备状态");
    if (appState.currentTab === "feed" && appState.activeFeedNav === "chat") renderPetChat(true);
    void reloadAll(false);
  }, 75_000);
}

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

  // Snapshot reconciliation (T3 Code pattern): if a pet reply arrived via snapshot after we started waiting, clear thinking state.
  if (appState.petThinking && appState.petThinkingSince > 0) {
    const hasNewerPetReply = appState.petMessages.some(
      (m) => m.role === "pet" && Number(m.ts || 0) >= appState.petThinkingSince - 1
    );
    if (hasNewerPetReply) {
      clearPetThinkingState();
    }
  }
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
    } catch {
      toast("图片处理失败，请重试或换一张图片");
    }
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
  const onboardingSlot = document.getElementById("chat-onboarding-slot");
  const thread = document.getElementById("chat-messages-slot");
  const quoteSlot = document.getElementById("reply-quote-slot");
  const imgSlot = document.getElementById("img-strip-slot");
  const imgBtn = document.getElementById("btn-chat-img");
  if (!thread || !quoteSlot || !imgSlot) return;

  if (onboardingSlot) {
    renderChatOnboarding(onboardingSlot, false, () => updatePetChatDynamic(false));
  }
  const showingOnboarding = Boolean(onboardingSlot && shouldShowChatOnboarding());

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
          const engineTag = [m.engine_label, m.model].filter(Boolean).join(" · ");
          const petMeta = [tStr, engineTag].filter(Boolean).join(" · ");
          return `<div class="msg-row pet">
            <div class="msg-pet-wrap">
              ${quoteHtml}
              ${imgsHtml}
              <div class="msg-pet-text">${esc(m.text)}</div>
              <div class="msg-foot">${petMeta ? `<span class="msg-meta">${esc(petMeta)}</span>` : ""}${actsHtml}</div>
            </div>
          </div>`;
        })
        .join("")
    : showingOnboarding
    ? ""
    : `<div class="chat-empty">
        <div class="chat-empty-title">和 OnlyWhen 聊聊</div>
        <div>监听到的重要消息会带引用出现在这里，你也可以随时发消息、粘贴截图或直接回复桌面气泡。</div>
      </div>`;

  const thinkingLabel = appState.cachedHarnesses?.active_label
    ? `${appState.cachedHarnesses.active_label} 思考中…`
    : "思考中…";
  const thinkingHtml = appState.petStreamingText
    ? `<div class="msg-row pet"><div class="msg-pet-wrap"><div class="msg-pet-text">${esc(appState.petStreamingText)}<span class="streaming-cursor" aria-hidden="true"></span></div></div></div>`
    : appState.petThinking
    ? `<div class="msg-row pet"><div class="msg-thinking">${esc(thinkingLabel)}</div></div>`
    : "";
  thread.innerHTML = `${msgHtml}${thinkingHtml}`;

  thread.querySelectorAll<HTMLElement>(".quote-card").forEach((card) =>
    card.addEventListener("click", () => card.classList.toggle("expanded"))
  );
  thread.querySelectorAll<HTMLButtonElement>("[data-copy-msg]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const m = appState.petMessages.find((x) => String(x.id) === btn.dataset.copyMsg);
      if (m?.text) {
        void copyText(String(m.text));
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
        source_label: m.role === "pet" ? "OnlyWhen" : "我",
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

  renderComposerEnginePill();

  if (scrollToBottom) {
    const sc = document.getElementById("chat-scroll");
    if (sc) sc.scrollTop = sc.scrollHeight;
  }
}

let _enginePopoverOpen = false;
let _previewEngineName = "";

function renderComposerEnginePill(): void {
  const slot = document.getElementById("chat-engine-slot");
  if (!slot) return;
  const har = appState.cachedHarnesses;
  const activeName = String(har?.active || "");
  const activeLabel = String(har?.active_label || activeName || "未选择引擎");
  const activeModel = String(har?.active_model || "");
  const readyList: HarnessItem[] = (har?.harnesses || []).filter(
    (h) => h.installed && h.state !== "broken" && h.visible_in_sidebar !== false
  );
  const pillText = activeModel ? `${activeLabel} · ${activeModel}` : activeLabel;

  if (!_previewEngineName || !readyList.some((h) => h.name === _previewEngineName)) {
    _previewEngineName = readyList.some((h) => h.name === activeName)
      ? activeName
      : readyList[0]?.name || activeName;
  }

  let popHtml = "";
  if (_enginePopoverOpen) {
    const previewEng = readyList.find((h) => h.name === _previewEngineName) || readyList[0] || null;
    const leftRows = readyList.length
      ? readyList
          .map((h) => {
            const isAct = h.name === activeName;
            const isPrev = h.name === _previewEngineName;
            return `<button class="chat-eng-side-item ${isPrev ? "selected" : ""}" data-preview-eng="${esc(h.name)}" type="button">
              <span class="chat-eng-ico">${engineIcon(h.name)}</span>
              <span class="chat-eng-side-name">${esc(h.label)}</span>
              ${isAct ? `<span class="chat-eng-live-dot" title="当前使用中"></span>` : ""}
            </button>`;
          })
          .join("")
      : `<div class="chat-eng-empty">暂无引擎</div>`;

    let rightBody = `<div class="chat-eng-empty">请先在引擎页安装或启用本地引擎</div>`;
    let rightFoot = "";
    if (previewEng) {
      const models = previewEng.models || [];
      const isActEng = previewEng.name === activeName;
      if (models.length) {
        rightBody = models
          .map((m) => {
            const mid = String(m.id || "");
            const isPicked = isActEng && mid === activeModel;
            const isDefault = !isActEng && mid === previewEng.model;
            return `<button class="chat-eng-model-opt ${isPicked ? "active" : ""}" data-pick-eng="${esc(previewEng.name)}" data-pick-model="${esc(mid)}" type="button">
              <span class="chat-eng-model-id">${esc(mid)}</span>
              ${isPicked ? `<span class="chat-eng-check">✓</span>` : isDefault ? `<span class="chat-eng-def">默认</span>` : ""}
            </button>`;
          })
          .join("");
      } else {
        rightBody = `<div class="chat-eng-empty" style="padding:16px 10px;">
          <div style="margin-bottom:8px;">暂无可用模型列表</div>
          <button class="btn sm primary" data-pick-eng="${esc(previewEng.name)}" data-pick-model="" type="button">使用 ${esc(previewEng.label)}</button>
        </div>`;
      }
      const rLevels = previewEng.reasoning_levels || [];
      if (previewEng.supports_reasoning && rLevels.length) {
        rightFoot = `<div class="chat-eng-reason-bar">
          <span class="chat-eng-reason-lbl">推理</span>
          <div class="chat-eng-reason-pills">${rLevels
            .map(
              (lv) =>
                `<button class="chat-eng-reason-btn ${lv === previewEng.reasoning ? "active" : ""}" data-quick-reason-eng="${esc(previewEng.name)}" data-quick-reason="${esc(lv)}" type="button">${esc(lv)}</button>`
            )
            .join("")}</div>
        </div>`;
      }
    }

    popHtml = `<div class="chat-engine-popover dual" id="chat-engine-popover">
      <div class="chat-eng-col-left">
        <div class="chat-eng-col-head">引擎</div>
        <div class="chat-eng-side-list">${leftRows}</div>
        <div class="chat-eng-foot">
          <button class="chat-eng-manage" id="btn-chat-goto-engines" type="button">引擎设置…</button>
        </div>
      </div>
      <div class="chat-eng-col-right">
        <div class="chat-eng-col-head">${esc(previewEng ? previewEng.label : "模型")}${previewEng?.models?.length ? ` (${previewEng.models.length})` : ""}</div>
        <div class="chat-eng-models-list">${rightBody}</div>
        ${rightFoot}
      </div>
    </div>`;
  }

  slot.innerHTML = `<div class="chat-composer-meta">
    <div class="chat-engine-anchor">
      ${popHtml}
      <button class="chat-engine-pill" id="btn-chat-engine-picker" type="button" title="当前引擎与模型（点击快速切换）">
        <span class="chat-eng-ico">${engineIcon(activeName)}</span>
        <span class="chat-engine-pill-txt">${esc(pillText)}</span>
        <span class="chat-engine-caret">▾</span>
      </button>
    </div>
  </div>`;

  document.getElementById("chat-engine-popover")?.addEventListener("click", (ev) => {
    ev.stopPropagation();
  });

  document.getElementById("btn-chat-engine-picker")?.addEventListener("click", (ev) => {
    ev.stopPropagation();
    _enginePopoverOpen = !_enginePopoverOpen;
    if (_enginePopoverOpen) _previewEngineName = activeName;
    renderComposerEnginePill();
  });

  slot.querySelectorAll<HTMLButtonElement>("[data-preview-eng]").forEach((btn) =>
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const target = btn.dataset.previewEng || "";
      if (target && target !== _previewEngineName) {
        _previewEngineName = target;
        renderComposerEnginePill();
      }
    })
  );

  slot.querySelectorAll<HTMLButtonElement>("[data-pick-eng]").forEach((btn) =>
    btn.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const engName = btn.dataset.pickEng || "";
      const modelId = btn.dataset.pickModel || "";
      if (!engName) return;
      if (engName === activeName && (!modelId || modelId === activeModel)) {
        _enginePopoverOpen = false;
        renderComposerEnginePill();
        return;
      }
      const allBtns = Array.from(slot.querySelectorAll<HTMLButtonElement>("[data-pick-eng]"));
      allBtns.forEach((b) => { b.disabled = true; });
      try {
        let snap: any = null;
        if (engName !== activeName) {
          const r1 = await api("/api/harnesses/use", { provider: engName });
          snap = r1.harnesses_snapshot || snap;
        }
        if (modelId) {
          const r2 = await api("/api/harnesses/model", { name: engName, model: modelId });
          snap = r2.harnesses_snapshot || snap;
        }
        if (snap) {
          appState.cachedHarnesses = snap;
        }
        _enginePopoverOpen = false;
        updatePetChatDynamic(false);
        const lbl = appState.cachedHarnesses?.active_label || engName;
        const mod = appState.cachedHarnesses?.active_model || modelId;
        toast(mod ? `已切换：${lbl} · ${mod}` : `已切换引擎：${lbl}`);
      } catch (e: any) {
        toast(e.message || "切换失败");
        allBtns.forEach((b) => { b.disabled = false; });
      }
    })
  );

  slot.querySelectorAll<HTMLButtonElement>("[data-quick-reason]").forEach((btn) =>
    btn.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const engName = btn.dataset.quickReasonEng || "";
      const lv = btn.dataset.quickReason || "";
      if (!engName || !lv) return;
      btn.disabled = true;
      try {
        const res = await api("/api/harnesses/model", { name: engName, reasoning: lv });
        if (res.harnesses_snapshot) {
          appState.cachedHarnesses = res.harnesses_snapshot;
        }
        renderComposerEnginePill();
        toast(`推理强度已设为 ${lv}`);
      } catch (e: any) {
        toast(e.message || "设置推理强度失败");
        btn.disabled = false;
      }
    })
  );

  document.getElementById("btn-chat-goto-engines")?.addEventListener("click", (ev) => {
    ev.stopPropagation();
    _enginePopoverOpen = false;
    if (_previewEngineName) appState.activeEngineId = _previewEngineName;
    renderComposerEnginePill();
    navigateTab("brain");
  });
}

export function renderPetChat(scrollToBottom = false): void {
  const detail = document.getElementById("feed-detail")!;
  // Mount chat shell ONCE so 15s background polling never destroys #chat-input or steals focus
  if (!detail.querySelector("#chat-shell-root")) {
    detail.innerHTML = `
      <div class="chat-shell" id="chat-shell-root">
        <div class="chat-scroll" id="chat-scroll">
          <div class="chat-thread" id="chat-thread">
            <div class="chat-onboarding-slot" id="chat-onboarding-slot"></div>
            <div class="chat-messages-slot" id="chat-messages-slot"></div>
          </div>
        </div>
        <div class="chat-composer-wrap">
          <div id="reply-quote-slot"></div>
          <div id="img-strip-slot"></div>
          <form class="chat-composer" id="chat-form">
            <input type="file" id="chat-file-in" accept="image/*" multiple style="display:none;">
            <button class="chat-img-btn" id="btn-chat-img" type="button" title="添加图片">${ICON_IMAGE}</button>
            <textarea class="chat-input" id="chat-input" rows="1" placeholder="给 OnlyWhen 发消息…"></textarea>
            <button class="chat-send-btn" type="submit" title="发送">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 19V5M5 12l7-7 7 7"/></svg>
            </button>
          </form>
          <div id="chat-engine-slot"></div>
        </div>
      </div>
    `;

    if (!_docPopoverListenersBound) {
      _docPopoverListenersBound = true;
      document.addEventListener("click", () => {
        if (_enginePopoverOpen) {
          _enginePopoverOpen = false;
          renderComposerEnginePill();
        }
      });
      document.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape" && _enginePopoverOpen) {
          _enginePopoverOpen = false;
          renderComposerEnginePill();
        }
      });
    }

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

    const sendBtn = document.querySelector<HTMLButtonElement>("#chat-form .chat-send-btn");
    const submitReply = async () => {
      if (sendBtn?.disabled) return;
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
      const sendTs = Date.now() / 1000;
      mergePetMessages([
        {
          id: optId,
          role: "user",
          text: text || "（发送了图片）",
          quote: quoteToSend,
          images: imgsToSend,
          ts: sendTs,
        },
      ]);
      appState.petThinkingSince = sendTs;
      armPetThinkingGuard();
      if (sendBtn) sendBtn.disabled = true;
      updatePetChatDynamic(true);
      try {
        const body: Record<string, unknown> = { text, msg_id: optId };
        if (quoteToSend) body.quote = quoteToSend;
        if (imgsToSend.length) body.images = imgsToSend;
        await api("/api/pet/reply", body);
      } catch (e: any) {
        clearPetThinkingState();
        appState.petMessages = appState.petMessages.filter((m) => String(m.id) !== optId);
        if (!input.value) input.value = text;
        if (!appState.pendingReplyQuote && quoteToSend) appState.pendingReplyQuote = quoteToSend;
        if (!appState.pendingImages.length && imgsToSend.length) appState.pendingImages = imgsToSend;
        toast(e.message || "发送失败，草稿已恢复");
        updatePetChatDynamic(true);
      } finally {
        if (sendBtn) sendBtn.disabled = false;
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
        clearPetThinkingState();
        mergePetMessages([
          {
            id: msg.msg_id || `pm_sse_${Math.round((msg.ts || Date.now() / 1000) * 1000)}`,
            role: "pet",
            text: msg.text,
            title: msg.title || "OnlyWhen",
            ts: msg.ts || Date.now() / 1000,
            quote: msg.quote || null,
            engine_label: msg.engine_label || undefined,
            model: msg.model || undefined,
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
        armPetThinkingGuard();
        appState.petStreamingText = String(msg.text);
        if (appState.currentTab === "feed" && appState.activeFeedNav === "chat") renderPetChat(true);
      } else if (msg.type === "chat_error") {
        clearPetThinkingState();
        if (msg.error) toast(String(msg.error));
        if (appState.currentTab === "feed" && appState.activeFeedNav === "chat") renderPetChat(true);
      } else if (msg.type === "chat" && msg.message) {
        mergePetMessages([msg.message]);
        if (msg.message.role === "user") {
          appState.petThinkingSince = Number(msg.message.ts || Date.now() / 1000);
          armPetThinkingGuard();
          appState.petStreamingText = "";
        }
        if (appState.currentTab === "feed" && appState.activeFeedNav === "chat") renderPetChat(true);
      } else if (msg.type === "overview_updated") {
        if (_overviewRefreshTimer !== null) window.clearTimeout(_overviewRefreshTimer);
        _overviewRefreshTimer = window.setTimeout(() => {
          _overviewRefreshTimer = null;
          if (appState.chatStream === es) void reloadAll(false);
        }, 120);
      } else if (msg.type === "peer_state") {
        const dot = document.getElementById("conn-dot");
        const lbl = document.getElementById("conn-label");
        const hostName = appState.cachedHosts?.active_host_name || "远程设备";
        if (dot && lbl && appState.cachedHosts?.active_host_id && appState.cachedHosts.active_host_id !== "local") {
          const online = msg.peer_online === true;
          dot.classList.toggle("ok", online);
          lbl.textContent = online ? hostName : `${hostName}（离线）`;
        }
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
