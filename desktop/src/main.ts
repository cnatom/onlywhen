import { invoke } from "@tauri-apps/api/core";

const DEFAULT_SERVER = "http://127.0.0.1:18790";

const ICONS = {
  mail: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/></svg>`,
  chat: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>`,
  cpu: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>`,
  globe: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>`,
};

let currentFilter: "active" | "silent" | "all" = "active";
let cachedOverview: any = null;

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
  window.setTimeout(() => el.classList.remove("show"), 2000);
}

function esc(s: unknown): string {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c] || c)
  );
}

// Topbar tab switching
document.querySelectorAll<HTMLButtonElement>(".tab-pill").forEach((btn) => {
  btn.addEventListener("click", () => {
    const tab = btn.dataset.tab!;
    document.querySelectorAll(".tab-pill").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".pane").forEach((p) => p.classList.toggle("active", p.id === `pane-${tab}`));
  });
});

// Feed filter switching
document.querySelectorAll<HTMLButtonElement>(".f-pill").forEach((btn) => {
  btn.addEventListener("click", () => {
    currentFilter = (btn.dataset.filter as any) || "active";
    document.querySelectorAll(".f-pill").forEach((b) => b.classList.toggle("active", b === btn));
    if (cachedOverview) renderFeed(cachedOverview);
  });
});

// Mode switch
const modeSilent = document.getElementById("mode-silent")!;
const modeComp = document.getElementById("mode-companion")!;
async function setPetMode(mode: "silent" | "companion") {
  const prevSilent = modeSilent.classList.contains("active");
  modeSilent.classList.toggle("active", mode === "silent");
  modeComp.classList.toggle("active", mode === "companion");
  toast(mode === "companion" ? "已切至实时模式" : "已切至安静模式");
  try {
    await api("/api/pet/mode", { mode });
  } catch (e: any) {
    modeSilent.classList.toggle("active", prevSilent);
    modeComp.classList.toggle("active", !prevSilent);
    toast(e.message);
  }
}
modeSilent.addEventListener("click", () => setPetMode("silent"));
modeComp.addEventListener("click", () => setPetMode("companion"));

// Pet window toggle button in topbar
const petBtn = document.getElementById("btn-pet-toggle")!;
invoke<boolean>("get_pet_visible")
  .then((v) => petBtn.classList.toggle("active", v))
  .catch(() => {});
petBtn.addEventListener("click", async () => {
  const next = !petBtn.classList.contains("active");
  petBtn.classList.toggle("active", next);
  try {
    await invoke("set_pet_visible", { visible: next });
  } catch {}
});

// Generic modal open/close helpers
function openModal(id: string) {
  document.getElementById(id)?.classList.add("open");
}
function closeModal(id: string) {
  document.getElementById(id)?.classList.remove("open");
}
document.querySelectorAll<HTMLButtonElement>("[data-close-modal]").forEach((b) =>
  b.addEventListener("click", () => closeModal(b.dataset.closeModal!))
);
document.querySelectorAll<HTMLElement>(".modal-backdrop").forEach((m) =>
  m.addEventListener("click", (e) => {
    if (e.target === m) m.classList.remove("open");
  })
);

// Cross-device Link modal tabs
document.querySelectorAll<HTMLButtonElement>("[data-link-tab]").forEach((b) =>
  b.addEventListener("click", () => {
    const t = b.dataset.linkTab!;
    document.querySelectorAll("[data-link-tab]").forEach((x) => x.classList.toggle("active", x === b));
    ["join", "init", "direct"].forEach((k) => {
      const p = document.getElementById(`link-pane-${k}`);
      if (p) p.style.display = k === t ? "block" : "none";
    });
  })
);

const srvUrlIn = document.getElementById("srv-url") as HTMLInputElement;
const srvTokIn = document.getElementById("srv-token") as HTMLInputElement;
function openConnModal() {
  srvUrlIn.value = getServerUrl();
  srvTokIn.value = getServerToken();
  openModal("modal-conn");
}
document.getElementById("btn-settings")!.addEventListener("click", openConnModal);
document.getElementById("conn-chip")!.addEventListener("click", openConnModal);

document.getElementById("btn-save-conn")!.addEventListener("click", () => {
  localStorage.setItem("ow_server_url", srvUrlIn.value.trim() || DEFAULT_SERVER);
  localStorage.setItem("ow_server_token", srvTokIn.value.trim());
  closeModal("modal-conn");
  toast("已保存连接");
  loadAll();
});
document.getElementById("btn-reset-conn")!.addEventListener("click", () => {
  localStorage.removeItem("ow_server_url");
  localStorage.removeItem("ow_server_token");
  closeModal("modal-conn");
  toast("已恢复本机");
  loadAll();
});
document.getElementById("btn-link-init")!.addEventListener("click", async () => {
  try {
    const relayUrl = (document.getElementById("link-relay-url") as HTMLInputElement).value.trim();
    const res = await api("/api/link/init", { relay_url: relayUrl });
    (document.getElementById("link-generated-uri") as HTMLInputElement).value = res.link_uri;
    toast("已生成配对码，请复制并在另一台电脑粘贴");
  } catch (e: any) {
    toast(e.message);
  }
});
document.getElementById("btn-link-copy")!.addEventListener("click", () => {
  const v = (document.getElementById("link-generated-uri") as HTMLInputElement).value;
  if (v) {
    navigator.clipboard.writeText(v);
    toast("已复制配对码");
  }
});
document.getElementById("btn-link-join")!.addEventListener("click", async () => {
  try {
    const uri = (document.getElementById("link-join-uri") as HTMLInputElement).value.trim();
    await api("/api/link/join", { link_uri: uri });
    closeModal("modal-conn");
    toast("配对成功，重启后台服务后生效");
    loadAll();
  } catch (e: any) {
    toast(e.message);
  }
});
document.getElementById("btn-refresh")!.addEventListener("click", () => {
  loadAll();
  toast("已刷新");
});

// Email & WeChat Channel Config Modals
let mailPresetsCache: Record<string, any> = {};

async function openEmailModal() {
  try {
    const cfg = await api("/api/channels/config");
    mailPresetsCache = cfg.mail_presets || {};
    const sel = document.getElementById("em-preset") as HTMLSelectElement;
    sel.innerHTML = Object.entries(mailPresetsCache)
      .map(([k, v]: [string, any]) => `<option value="${esc(k)}">${esc(v.label)}</option>`)
      .join("");
    (document.getElementById("em-addr") as HTMLInputElement).value = cfg.email?.address || "";
    (document.getElementById("em-pass") as HTMLInputElement).value = "";
    (document.getElementById("em-smtp-host") as HTMLInputElement).value = cfg.email?.smtp_host || "";
    (document.getElementById("em-smtp-port") as HTMLInputElement).value = String(cfg.email?.smtp_port || 465);
    (document.getElementById("em-imap-host") as HTMLInputElement).value = cfg.email?.imap_host || "";
    const probe = document.getElementById("em-probe")!;
    probe.textContent = "";
    probe.className = "probe-out";
    updateEmailPresetHint();
    openModal("modal-email");
  } catch (e: any) {
    toast(e.message);
  }
}
function updateEmailPresetHint() {
  const key = (document.getElementById("em-preset") as HTMLSelectElement).value;
  const p = mailPresetsCache[key];
  document.getElementById("em-hint")!.textContent = p ? p.hint_zh || p.hint_en || "" : "";
  document.getElementById("em-custom-fields")!.style.display = key === "custom" ? "block" : "none";
}
document.getElementById("em-preset")!.addEventListener("change", updateEmailPresetHint);

document.getElementById("btn-em-test")!.addEventListener("click", async () => {
  const probe = document.getElementById("em-probe")!;
  probe.className = "probe-out";
  probe.textContent = "正在连接 SMTP / IMAP…";
  try {
    const res = await api("/api/channels/email/test", {
      mail_preset: (document.getElementById("em-preset") as HTMLSelectElement).value,
      email: (document.getElementById("em-addr") as HTMLInputElement).value,
      password: (document.getElementById("em-pass") as HTMLInputElement).value,
      smtp_host: (document.getElementById("em-smtp-host") as HTMLInputElement).value,
      smtp_port: Number((document.getElementById("em-smtp-port") as HTMLInputElement).value) || 465,
      imap_host: (document.getElementById("em-imap-host") as HTMLInputElement).value,
    });
    const s = res.smtp?.ok ? `✓ SMTP 正常 (${res.smtp.detail})` : `× SMTP: ${res.smtp?.detail || "失败"}`;
    const im = res.imap?.ok ? `✓ IMAP 正常 (${res.imap.detail})` : `× IMAP: ${res.imap?.detail || "失败"}`;
    probe.textContent = `${s}\n${im}`;
    probe.className = `probe-out ${res.smtp?.ok && res.imap?.ok ? "ok" : "err"}`;
  } catch (e: any) {
    probe.textContent = e.message;
    probe.className = "probe-out err";
  }
});

document.getElementById("btn-em-save")!.addEventListener("click", async () => {
  try {
    await api("/api/channels/email/save", {
      mail_preset: (document.getElementById("em-preset") as HTMLSelectElement).value,
      email: (document.getElementById("em-addr") as HTMLInputElement).value,
      password: (document.getElementById("em-pass") as HTMLInputElement).value,
      smtp_host: (document.getElementById("em-smtp-host") as HTMLInputElement).value,
      smtp_port: Number((document.getElementById("em-smtp-port") as HTMLInputElement).value) || 465,
      imap_host: (document.getElementById("em-imap-host") as HTMLInputElement).value,
    });
    closeModal("modal-email");
    toast("邮箱已保存并启用");
    loadAll();
  } catch (e: any) {
    toast(e.message);
  }
});

function renderAccountRows(accounts: any[], emptyHint: string): string {
  if (!accounts || !accounts.length) {
    return `<div class="acct-empty">${esc(emptyHint)}</div>`;
  }
  return `<div class="acct-list">${accounts
    .map((a) => {
      const dotCls = a.status === "online" ? "online" : a.status === "idle" ? "idle" : "";
      const meta = [a.role || a.device, a.last_seen_text].filter(Boolean).join(" · ");
      return `<div class="acct-row">
        <div class="acct-left">
          <span class="acct-dot ${dotCls}"></span>
          <span class="acct-name" title="${esc(a.label || a.id)}">${esc(a.label || a.id)}</span>
        </div>
        <span class="acct-meta">${esc(meta || a.status || "")}</span>
      </div>`;
    })
    .join("")}</div>`;
}

function openPluginModal(title: string, uiUrl: string) {
  document.getElementById("plugin-modal-title")!.textContent = title;
  const frame = document.getElementById("plugin-frame") as HTMLIFrameElement;
  frame.src = `${getServerUrl()}${uiUrl}?t=${Date.now()}`;
  openModal("modal-plugin");
}

window.addEventListener("message", (ev) => {
  const data = ev.data;
  if (data && typeof data === "object" && data.type === "onlywhen:toast") {
    if (data.message) toast(String(data.message));
    if (data.refresh) loadAll();
  }
});

function renderFeed(overview: any, focusChat = "") {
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
  const summaryEl = document.getElementById("feed-summary")!;
  if (focusChat) {
    summaryEl.innerHTML = `<span class="tag blue" style="margin-right:8px;cursor:pointer;" id="btn-clear-focus" title="点击退出当前伴聊焦点">伴聊中：${esc(focusChat)} ×</span>filtered ${silent.length} · kept ${activeCount}`;
    document.getElementById("btn-clear-focus")?.addEventListener("click", async () => {
      await api("/api/pet/focus", { chat: "", paused: false });
      toast("已退出当前伴聊焦点");
      loadAll();
    });
  } else {
    summaryEl.textContent = `filtered ${silent.length} · kept ${activeCount}`;
  }

  const rows: string[] = [];
  if (currentFilter === "active" || currentFilter === "all") {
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
    const listToShow = currentFilter === "active" ? spokenActive : spoken;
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
  if (currentFilter === "silent" || currentFilter === "all") {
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

  const el = document.getElementById("feed-list")!;
  el.innerHTML = rows.length ? rows.join("") : `<div class="empty">当前分类下暂无记录</div>`;

  el.querySelectorAll<HTMLButtonElement>("[data-close-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.closeLoop!;
      if (cachedOverview) {
        cachedOverview.loops = (cachedOverview.loops || []).filter((x: any) => String(x.id) !== id);
        renderFeed(cachedOverview, focusChat);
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
        renderFeed(cachedOverview, focusChat);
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
        renderFeed(cachedOverview, focusChat);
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
        renderFeed(cachedOverview, focusChat);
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
    dot.classList.add("ok");
    const link = overview.link || {};
    if ((link.paired && link.role === "companion") || isRemote) {
      lbl.textContent = "远端";
    } else {
      lbl.textContent = "本机";
    }

    const mode = petMeta.mode === "companion" ? "companion" : "silent";
    modeSilent.classList.toggle("active", mode === "silent");
    modeComp.classList.toggle("active", mode === "companion");
    const fc = petMeta.focus?.focus_chat || "";
    const fa = petMeta.focus?.focus_account || "";
    const focusChat = mode === "companion" && fc ? (fa ? `${fc} (${fa})` : fc) : "";

    renderFeed(overview, focusChat);

    // Inputs & Plugins grid (generic host: Email core form + any plugin-owned UI)
    const inputsList: any[] = outsData.inputs || [];
    const inGrid = document.getElementById("grid-inputs")!;
    inGrid.innerHTML = inputsList.map((inp: any) => {
      const icon = inp.name === "email" ? ICONS.mail : ICONS.chat;
      const title = inp.label || inp.name;
      const isPrompt = inp.config_mode === "prompt";
      const sub = inp.subtitle || (inp.has_ui ? "插件自定义界面" : "输入通道");
      const accts: any[] = inp.accounts || [];
      const acctHtml = renderAccountRows(
        accts,
        inp.name === "email" ? "尚未连接邮箱" : "尚未接入账号"
      );
      const btnText = inp.has_ui
        ? "管理与配置"
        : (accts.length ? "设置" : "去连接");
      const statusHint = accts.length ? `已连接 ${accts.length} 个账号` : "未连接";
      return `
        <div class="card ${inp.enabled ? "active" : ""}">
          <div class="card-top">
            <div class="card-title-wrap">
              <div class="card-icon">${icon}</div>
              <div>
                <div class="card-title">${esc(title)}</div>
                <div class="card-sub">${esc(sub)}</div>
              </div>
            </div>
            <label class="sw">
              <input type="checkbox" data-in-sw="${esc(inp.name)}" ${inp.enabled ? "checked" : ""}>
              <span class="sw-track"></span>
            </label>
          </div>
          ${acctHtml}
          <div class="card-foot">
            <span style="font-size:11px;color:var(--muted);">${esc(statusHint)}</span>
            <button class="btn sm ${accts.length ? "" : "primary"}" data-cfg-in="${esc(inp.name)}">${btnText}</button>
          </div>
        </div>`;
    }).join("");
    inGrid.querySelectorAll<HTMLButtonElement>("[data-cfg-in]").forEach((b) =>
      b.addEventListener("click", () => {
        const target = inputsList.find((x) => x.name === b.dataset.cfgIn);
        if (target?.has_ui && target.ui_url) {
          openPluginModal(`${target.label || target.name} · 插件配置`, target.ui_url);
        } else if (b.dataset.cfgIn === "email") {
          openEmailModal();
        }
      })
    );
    inGrid.querySelectorAll<HTMLInputElement>("[data-in-sw]").forEach((cb) =>
      cb.addEventListener("change", async () => {
        const card = cb.closest(".card");
        card?.classList.toggle("active", cb.checked);
        try {
          await api("/api/inputs/toggle", { name: cb.dataset.inSw, enabled: cb.checked });
        } catch (e: any) {
          cb.checked = !cb.checked;
          card?.classList.toggle("active", cb.checked);
          toast(e.message);
        }
      })
    );

    // Outputs grid (CC Switch card style with inline Test button)
    const outGrid = document.getElementById("grid-outputs")!;
    const outOrder = ["pet", "email", "weixin", "html"];
    const outMeta: Record<string, { title: string; sub: string; icon: string }> = {
      pet: { title: "Desktop Pet", sub: "桌面白色小气泡", icon: ICONS.chat },
      email: { title: "Email", sub: "SMTP 卡片邮件", icon: ICONS.mail },
      weixin: { title: "WeChat", sub: "外部微信发送", icon: ICONS.chat },
      html: { title: "HTML Feed", sub: "本地静态记录流", icon: ICONS.globe },
    };
    const outs = (outsData.outputs || [])
      .filter((o: any) => outOrder.includes(o.name) || o.configured)
      .sort((a: any, b: any) => outOrder.indexOf(a.name) - outOrder.indexOf(b.name));
    outGrid.innerHTML = outs.map((o: any) => {
      const m = outMeta[o.name] || { title: o.label, sub: o.name, icon: ICONS.globe };
      return `
        <div class="card ${o.enabled ? "active" : ""}">
          <div class="card-top">
            <div class="card-title-wrap">
              <div class="card-icon">${m.icon}</div>
              <div>
                <div class="card-title">${esc(m.title)}</div>
                <div class="card-sub">${esc(m.sub)}</div>
              </div>
            </div>
            <label class="sw">
              <input type="checkbox" data-out-sw="${esc(o.name)}" ${o.enabled ? "checked" : ""}>
              <span class="sw-track"></span>
            </label>
          </div>
          <div class="card-foot">
            <span class="tag ${o.configured ? "ok" : ""}">${o.configured ? "已就绪" : "未配置"}</span>
            <div style="display:flex;gap:5px;">
              ${(o.name === "email" || o.name === "weixin") ? `<button class="btn sm ${o.configured ? "" : "primary"}" data-cfg-out="${esc(o.name)}">${o.configured ? "设置" : "去连接"}</button>` : ""}
              ${o.configured ? `<button class="btn sm" data-out-test="${esc(o.name)}">测试</button>` : ""}
            </div>
          </div>
        </div>`;
    }).join("");
    outGrid.querySelectorAll<HTMLButtonElement>("[data-cfg-out]").forEach((b) =>
      b.addEventListener("click", () => {
        if (b.dataset.cfgOut === "email") {
          openEmailModal();
        } else {
          const wxPlug = inputsList.find((x) => x.name === "wechat");
          if (wxPlug?.has_ui && wxPlug.ui_url) {
            openPluginModal(`${wxPlug.label || "WeChat"} · 插件配置`, wxPlug.ui_url);
          }
        }
      })
    );
    outGrid.querySelectorAll<HTMLInputElement>("[data-out-sw]").forEach((cb) =>
      cb.addEventListener("change", async () => {
        const targetOut = outs.find((x: any) => x.name === cb.dataset.outSw);
        if (cb.checked && targetOut && !targetOut.configured && (cb.dataset.outSw === "email" || cb.dataset.outSw === "weixin")) {
          cb.checked = false;
          if (cb.dataset.outSw === "email") {
            openEmailModal();
          } else {
            const wxPlug = inputsList.find((x) => x.name === "wechat");
            if (wxPlug?.has_ui && wxPlug.ui_url) {
              openPluginModal(`${wxPlug.label || "WeChat"} · 插件配置`, wxPlug.ui_url);
            }
          }
          return;
        }
        const card = cb.closest(".card");
        card?.classList.toggle("active", cb.checked);
        if (cb.dataset.outSw === "pet") {
          petBtn.classList.toggle("active", cb.checked);
          try { await invoke("set_pet_visible", { visible: cb.checked }); } catch {}
        }
        try {
          await api("/api/outputs/toggle", { name: cb.dataset.outSw, enabled: cb.checked });
        } catch (e: any) {
          cb.checked = !cb.checked;
          card?.classList.toggle("active", cb.checked);
          toast(e.message);
        }
      })
    );
    outGrid.querySelectorAll<HTMLButtonElement>("[data-out-test]").forEach((b) =>
      b.addEventListener("click", async () => {
        try {
          await api("/api/outputs/test", { name: b.dataset.outTest });
          toast("已发送测试信号");
        } catch (e: any) {
          toast(e.message);
        }
      })
    );

    // Brain / Harness cards (CC Switch Provider Card pattern)
    document.getElementById("brain-active-lbl")!.textContent = `active: ${harData.active}`;
    const harGrid = document.getElementById("grid-harnesses")!;
    harGrid.innerHTML = (harData.harnesses || []).map((h: any) => {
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
    }).join("");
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
    // Fast-retry while embedded sidecar engine finishes booting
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
window.setInterval(loadAll, 15000);
