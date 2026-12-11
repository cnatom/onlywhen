/** Built-in Email channel configuration view (Inboxes, Notification Targets, and Live Preview). */

import { api, ApiError, getServerUrl, toast } from "../core/api";
import { armInlineConfirm, esc, withButtonLoading } from "../core/dom";
import { appState, reloadAll } from "../core/state";
import type { ChannelsConfigResponse, InputChannel, OutputSurface } from "../core/types";

function detectMailPreset(addr: string): string {
  const m = addr.trim().toLowerCase().match(/@([^@\s]+)$/);
  if (!m) return "";
  const dom = m[1];
  if (dom === "qq.com" || dom === "foxmail.com") return "qq";
  if (dom === "163.com" || dom === "126.com" || dom === "yeah.net") return "163";
  if (dom === "gmail.com" || dom === "googlemail.com") return "gmail";
  if (dom === "icloud.com" || dom === "me.com" || dom === "mac.com") return "icloud";
  if (dom === "outlook.com" || dom === "hotmail.com" || dom === "live.com" || dom === "msn.com") return "outlook";
  return "custom";
}

function setRowSyncing(cb: HTMLInputElement, syncing: boolean): void {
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
}

export async function renderEmailChannel(
  detail: HTMLElement,
  inp: InputChannel,
  outputsList: OutputSurface[],
  guard?: { renderGen: number; epoch: number }
): Promise<void> {
  const isStale = () =>
    Boolean(guard && (guard.renderGen !== appState.channelRenderGen || guard.epoch !== appState.deviceEpoch));
  const pinnedBase = { baseUrl: getServerUrl(), token: localStorage.getItem("ow_server_token") || "" };
  const existingForm = detail.querySelector<HTMLElement>("#inbox-add-form");
  if (existingForm && existingForm.dataset.device === String(guard?.epoch) && existingForm.style.display !== "none") {
    // Periodic refreshes must not discard credentials or replace an in-flight form.
    return;
  }
  const emailOut = outputsList.find((o) => o.name === "email");
  if (!appState.cachedEmailCfg) {
    try {
      const cfg = await api<ChannelsConfigResponse>("/api/channels/config", undefined, pinnedBase);
      if (isStale()) return;
      appState.cachedEmailCfg = cfg;
    } catch (e: unknown) {
      if (isStale()) return;
      const msg = e instanceof Error ? e.message : "加载邮箱配置失败";
      detail.innerHTML = `<div class="detail-page"><div class="detail-head"><div><div class="detail-title">邮箱</div><div class="detail-sub">${esc(msg)}</div></div></div></div>`;
      return;
    }
  }
  if (isStale()) return;
  const presets = appState.cachedEmailCfg?.mail_presets || {};
  const curEmail = appState.cachedEmailCfg?.email || {};
  const inboxes = curEmail.inboxes || [];
  const targets = curEmail.targets || [];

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
              <button class="btn sm danger" data-inbox-del="${esc(ib.id)}" type="button">删除</button>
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
              <button class="btn sm danger" data-target-del="${esc(tg.id)}" type="button">删除</button>
            </div>
          </div>`
        )
        .join("")
    : `<div class="kv-row"><div class="kv-desc">暂未添加提醒邮箱</div></div>`;

  const previewUrl = `${pinnedBase.baseUrl}/api/channels/email/preview?actions=1&frequency=urgent`;
  const previousFrame = detail.querySelector<HTMLIFrameElement>("#em-preview-frame");
  if (previousFrame?.dataset.src !== previewUrl) {
    // Keep the disclosure and its iframe mounted when refreshing the account lists.
    detail.innerHTML = `
      <div class="detail-page">
        <div id="em-config"></div>
        <details id="em-preview" style="margin-top:20px;">
          <summary data-e2e="email.preview" style="font-size:12px;color:var(--muted);cursor:pointer;user-select:none;">预览提醒邮件样式</summary>
          <div style="margin-top:10px;border:1px solid var(--border-strong);border-radius:10px;overflow:hidden;background:var(--surface-muted);">
            <iframe id="em-preview-frame" data-src="${esc(previewUrl)}" style="width:100%;height:240px;border:0;display:block;" title="提醒邮件预览"></iframe>
          </div>
        </details>
      </div>`;
    const disclosure = detail.querySelector<HTMLDetailsElement>("#em-preview")!;
    const frame = detail.querySelector<HTMLIFrameElement>("#em-preview-frame")!;
    disclosure.addEventListener("toggle", () => {
      if (disclosure.open && !frame.hasAttribute("src")) frame.src = previewUrl;
    });
  }

  detail.querySelector<HTMLElement>("#em-config")!.innerHTML = `
      <div class="detail-head">
        <div>
          <div class="detail-title">邮箱</div>
          <div class="detail-sub">监听重要来信，或把需要跟进的事项发到指定邮箱</div>
        </div>
      </div>

      <div class="detail-sec" style="margin-top:0;">
        <div class="detail-sec-head" style="display:flex;justify-content:space-between;align-items:center;">
          <span>收件箱（监听）</span>
          <div style="display:flex;align-items:center;gap:10px;">
            <button class="btn sm primary" id="btn-toggle-add-inbox" data-e2e="email.inbox-open" type="button" aria-controls="inbox-add-form" aria-expanded="false">+ 添加收件箱</button>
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
        <form class="form-block" id="inbox-add-form" aria-label="添加收件箱" novalidate style="display:none;margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--surface-muted);">
          <div class="form-row-2">
            <div>
              <label class="field-lbl" for="em-addr">邮箱地址</label>
              <input class="field-in" id="em-addr" data-e2e="email.inbox-address" name="email" type="email" placeholder="you@example.com" autocomplete="username" required>
            </div>
            <div>
              <label class="field-lbl" for="em-pass">密码或授权码</label>
              <input class="field-in" id="em-pass" data-e2e="email.inbox-password" name="password" type="password" autocomplete="current-password" required>
            </div>
          </div>
          <div class="kv-desc" id="em-hint" hidden></div>
          <div id="em-manual" hidden>
            <button class="btn sm" id="em-manual-toggle" data-e2e="email.inbox-manual" type="button" aria-controls="em-custom-fields" aria-expanded="false">手动设置</button>
          </div>
          <div id="em-custom-fields" hidden>
            <div class="form-row-2">
              <div>
                <label class="field-lbl" for="em-imap-host">收件服务器</label>
                <input class="field-in" id="em-imap-host" data-e2e="email.inbox-server" name="imap_host" placeholder="imap.example.com" autocomplete="off">
              </div>
              <div>
                <label class="field-lbl" for="em-imap-port">端口</label>
                <input class="field-in" id="em-imap-port" data-e2e="email.inbox-port" name="imap_port" type="number" min="1" max="65535" value="993">
              </div>
            </div>
            <div class="form-row-2">
              <div>
                <label class="field-lbl" for="em-imap-security">加密方式</label>
                <select class="field-in" id="em-imap-security" data-e2e="email.inbox-encryption" name="imap_security">
                  <option value="tls">SSL/TLS</option>
                  <option value="starttls">STARTTLS</option>
                </select>
              </div>
              <div>
                <label class="field-lbl" for="em-imap-user">登录名（可选）</label>
                <input class="field-in" id="em-imap-user" data-e2e="email.inbox-login-name" name="imap_user" placeholder="默认使用邮箱地址" autocomplete="off">
              </div>
            </div>
          </div>
          <div class="probe-out" id="em-probe" role="status"></div>
          <div style="display:flex;gap:8px;justify-content:flex-end;">
            <button class="btn sm" id="em-btn-cancel-inbox" data-e2e="email.inbox-cancel" type="button">取消</button>
            <button class="btn sm primary" id="em-btn-save-inbox" data-e2e="email.inbox-submit" type="submit">验证并添加</button>
          </div>
        </form>
      </div>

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
        <div class="form-block" id="target-add-form" style="display:none;margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--surface-muted);">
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

  `;

  const inboxForm = document.querySelector<HTMLFormElement>("#inbox-add-form")!;
  const openInbox = document.querySelector<HTMLButtonElement>("#btn-toggle-add-inbox")!;
  const saveInbox = document.querySelector<HTMLButtonElement>("#em-btn-save-inbox")!;
  inboxForm.dataset.device = String(guard?.epoch);
  const addrIn = document.querySelector<HTMLInputElement>("#em-addr")!;
  const passwordIn = document.querySelector<HTMLInputElement>("#em-pass")!;
  const hintEl = document.getElementById("em-hint")!;
  const customBox = document.getElementById("em-custom-fields")!;
  const manualArea = document.getElementById("em-manual")!;
  const manualToggle = document.querySelector<HTMLButtonElement>("#em-manual-toggle")!;
  const imapHost = document.querySelector<HTMLInputElement>("#em-imap-host")!;
  const imapPort = document.querySelector<HTMLInputElement>("#em-imap-port")!;
  const imapSecurity = document.querySelector<HTMLSelectElement>("#em-imap-security")!;
  const imapUser = document.querySelector<HTMLInputElement>("#em-imap-user")!;
  const probe = document.getElementById("em-probe")!;
  function setManual(open: boolean): void {
    customBox.hidden = !open;
    manualToggle.setAttribute("aria-expanded", String(open));
  }
  function closeInbox(): void {
    inboxForm.reset();
    for (const element of inboxForm.querySelectorAll("[aria-invalid]")) element.removeAttribute("aria-invalid");
    inboxForm.style.display = "none";
    openInbox.setAttribute("aria-expanded", "false");
    hintEl.hidden = true;
    manualArea.hidden = true;
    setManual(false);
    probe.textContent = "";
  }
  addrIn.addEventListener("input", () => {
    const key = detectMailPreset(addrIn.value);
    const p = key && key !== "custom" && key !== "outlook" ? presets[key] : null;
    const hint = p ? p.hint_zh || p.hint_en || "" : "";
    hintEl.textContent = hint;
    hintEl.hidden = !hint;
    manualArea.hidden = true;
    setManual(false);
    imapHost.value = "";
    imapUser.value = "";
  });
  inboxForm.addEventListener("input", (ev) => {
    (ev.target as HTMLElement).removeAttribute("aria-invalid");
    probe.textContent = "";
  });
  manualToggle.addEventListener("click", () => {
    setManual(customBox.hidden);
    if (!customBox.hidden) imapHost.focus();
  });
  imapSecurity.addEventListener("change", () => {
    if (["993", "143"].includes(imapPort.value)) imapPort.value = imapSecurity.value === "tls" ? "993" : "143";
  });
  openInbox.addEventListener("click", () => {
    if (inboxForm.style.display === "none") {
      inboxForm.style.display = "flex";
      openInbox.setAttribute("aria-expanded", "true");
      addrIn.focus();
    } else {
      closeInbox();
    }
  });
  document.getElementById("em-btn-cancel-inbox")!.addEventListener("click", () => {
    closeInbox();
    openInbox.focus();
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

  document.getElementById("em-sw-in")?.addEventListener("change", async (ev) => {
    const cb = ev.target as HTMLInputElement;
    const target = cb.checked;
    cb.disabled = true;
    try {
      await api("/api/inputs/toggle", { name: "email", enabled: target }, pinnedBase);
      inp.enabled = target;
      toast(target ? "已开启收件箱监听" : "已暂停收件箱监听");
    } catch (e: any) {
      cb.checked = !target;
      toast(e.message);
    } finally {
      cb.disabled = false;
    }
  });

  document.getElementById("em-sw-out")?.addEventListener("change", async (ev) => {
    const cb = ev.target as HTMLInputElement;
    const target = cb.checked;
    cb.disabled = true;
    try {
      await api("/api/outputs/toggle", { name: "email", enabled: target }, pinnedBase);
      if (emailOut) emailOut.enabled = target;
      toast(target ? "已开启邮件提醒" : "已关闭邮件提醒");
    } catch (e: any) {
      cb.checked = !target;
      toast(e.message);
    } finally {
      cb.disabled = false;
    }
  });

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
      if (!armInlineConfirm(b, "确认删除？")) return;
      try {
        await withButtonLoading(b, "删除中…", async () => {
          await api("/api/channels/email/inboxes/delete", { id: b.dataset.inboxDel });
          appState.cachedEmailCfg = null;
          toast("已删除收件箱");
          await reloadAll();
        });
      } catch (e: any) {
        toast(e.message);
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
      if (!armInlineConfirm(b, "确认删除？")) return;
      try {
        await withButtonLoading(b, "删除中…", async () => {
          await api("/api/channels/email/targets/delete", { id: b.dataset.targetDel });
          appState.cachedEmailCfg = null;
          toast("已删除提醒邮箱");
          await reloadAll();
        });
      } catch (e: any) {
        toast(e.message);
      }
    })
  );

  const isValidEmail = (s: string) => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(s.trim());

  inboxForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (saveInbox.disabled) return;
    const email = addrIn.value.trim();
    const manual = !customBox.hidden;
    const failField = (field: HTMLInputElement, message: string) => {
      field.setAttribute("aria-invalid", "true");
      field.focus();
      probe.className = "probe-out err";
      probe.textContent = message;
    };
    if (!isValidEmail(email)) return failField(addrIn, "请填写有效的邮箱地址");
    if (!passwordIn.value) return failField(passwordIn, "请填写邮箱密码或授权码");
    if (manual && !imapHost.value.trim()) return failField(imapHost, "请填写收件服务器");
    if (manual && (!imapPort.value || !imapPort.validity.valid)) return failField(imapPort, "请输入 1 到 65535 之间的端口");
    const payload = {
      email,
      password: passwordIn.value,
      ...(manual ? {
        manual,
        imap_host: imapHost.value.trim(),
        imap_port: Number(imapPort.value),
        imap_security: imapSecurity.value,
        imap_user: imapUser.value.trim(),
      } : {}),
    };
    const controls = [openInbox, ...inboxForm.querySelectorAll<HTMLInputElement | HTMLButtonElement | HTMLSelectElement>("input, select, button:not([type=submit])")];
    controls.forEach((control) => { control.disabled = true; });
    probe.className = "probe-out";
    probe.textContent = manual ? "正在验证邮箱连接…" : "正在查找邮箱设置并验证登录…";
    try {
      await withButtonLoading(
        saveInbox,
        manual ? "验证中…" : "自动配置中…",
        async () => {
          await api("/api/channels/email/inboxes/add", payload, pinnedBase);
          if (!inboxForm.isConnected || (guard && guard.epoch !== appState.deviceEpoch)) return;
          closeInbox();
          appState.cachedEmailCfg = null;
          toast("已添加收件箱");
          await reloadAll();
          document.getElementById("btn-toggle-add-inbox")?.focus();
        },
        { restoreOnSuccess: true }
      );
    } catch (e: unknown) {
      if (!inboxForm.isConnected) return;
      if (e instanceof ApiError && ["no_config", "connection", "authentication", "unsupported_auth"].includes(e.code || "")) {
        manualArea.hidden = false;
      }
      probe.className = "probe-out err";
      probe.textContent = e instanceof Error ? e.message : "验证失败，请稍后重试";
    } finally {
      controls.forEach((control) => { control.disabled = false; });
    }
  });

  document.getElementById("em-btn-save-target")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const email = (document.getElementById("tg-email") as HTMLInputElement).value.trim();
    if (!email) {
      toast("请填写接收邮箱地址");
      return;
    }
    if (!isValidEmail(email)) {
      toast("邮箱地址格式不正确");
      return;
    }
    try {
      await withButtonLoading(
        btn,
        "添加中…",
        async () => {
          await api("/api/channels/email/targets/save", {
            label: email.split("@")[0] || email,
            email,
            frequency: (document.getElementById("tg-freq") as HTMLSelectElement).value,
            include_actions: true,
          });
          appState.cachedEmailCfg = null;
          toast("已添加提醒邮箱");
          await reloadAll();
        },
        { restoreOnSuccess: true }
      );
    } catch (e: any) {
      toast(e.message);
    }
  });
}
