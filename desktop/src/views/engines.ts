/** AI Engines view: sidebar, Engine Directory, 4-state engine detail, auth & upgrade pollers. */

import { api, toast } from "../core/api";
import { engineIcon, esc, withButtonLoading } from "../core/dom";
import { copyText, openExternalUrl } from "../core/platform";
import { appState, reloadAll } from "../core/state";
import type { AuthSession, HarnessesResponse, HarnessItem } from "../core/types";

const upgradingEngines = new Set<string>();
const upgradePollers = new Map<string, number>();
const upgradeInFlight = new Set<string>();
const activeAuthSessions = new Map<string, AuthSession>();
const authPollers = new Map<string, number>();
const authInFlight = new Set<string>();
const authGenerations = new Map<string, number>();

export function resetEnginePollers(): void {
  for (const tid of upgradePollers.values()) window.clearInterval(tid);
  for (const tid of authPollers.values()) window.clearInterval(tid);
  upgradePollers.clear();
  upgradeInFlight.clear();
  upgradingEngines.clear();
  authPollers.clear();
  authInFlight.clear();
  activeAuthSessions.clear();
  authGenerations.clear();
}

function nextAuthGen(engName: string): number {
  const next = (authGenerations.get(engName) || 0) + 1;
  authGenerations.set(engName, next);
  return next;
}

function ensureAuthPoller(engName: string, gen: number): void {
  if (authPollers.has(engName)) return;
  const epoch = appState.deviceEpoch;
  const tid = window.setInterval(async () => {
    if (epoch !== appState.deviceEpoch || authGenerations.get(engName) !== gen) {
      window.clearInterval(tid);
      authPollers.delete(engName);
      return;
    }
    if (authInFlight.has(engName)) return;
    authInFlight.add(engName);
    try {
      const st = await api(`/api/harnesses/auth/status?name=${encodeURIComponent(engName)}`);
      if (epoch !== appState.deviceEpoch || authGenerations.get(engName) !== gen) return;
      if (!st || st.status === "idle") {
        window.clearInterval(tid);
        authPollers.delete(engName);
        activeAuthSessions.delete(engName);
        return;
      }
      const prev = activeAuthSessions.get(engName) || {};
      const merged: AuthSession = { ...prev, ...st };
      activeAuthSessions.set(engName, merged);
      if (st.status === "done") {
        window.clearInterval(tid);
        authPollers.delete(engName);
        merged.message = st.account_label
          ? `已登录为 ${st.account_label}${st.account_plan ? ` · ${st.account_plan}` : ""}，正在刷新模型…`
          : "登录成功，正在刷新模型…";
        if (appState.cachedHarnesses) renderEngineDetail(appState.cachedHarnesses);
        await api("/api/harnesses/refresh", {}).catch(() => {});
        if (epoch !== appState.deviceEpoch) return;
        await reloadAll(true);
        setTimeout(() => {
          if (epoch !== appState.deviceEpoch || authGenerations.get(engName) !== gen) return;
          activeAuthSessions.delete(engName);
          if (appState.cachedHarnesses) renderEngineDetail(appState.cachedHarnesses);
        }, 2200);
      } else if (st.status === "error") {
        window.clearInterval(tid);
        authPollers.delete(engName);
        if (appState.cachedHarnesses) renderEngineDetail(appState.cachedHarnesses);
      }
    } catch {
      // transient poll error; next tick retries
    } finally {
      authInFlight.delete(engName);
    }
  }, 2200);
  authPollers.set(engName, tid);
}

function ensureUpgradePoller(engName: string, label: string): void {
  if (upgradePollers.has(engName)) return;
  const epoch = appState.deviceEpoch;
  const tid = window.setInterval(async () => {
    if (epoch !== appState.deviceEpoch) {
      window.clearInterval(tid);
      upgradePollers.delete(engName);
      return;
    }
    if (upgradeInFlight.has(engName)) return;
    upgradeInFlight.add(engName);
    try {
      const st = await api(`/api/harnesses/upgrade/status?name=${encodeURIComponent(engName)}`);
      if (epoch !== appState.deviceEpoch) return;
      if (st.status === "running") return;
      window.clearInterval(tid);
      upgradePollers.delete(engName);
      upgradingEngines.delete(engName);
      if (appState.cachedHarnesses && Array.isArray(appState.cachedHarnesses.harnesses)) {
        for (const h of appState.cachedHarnesses.harnesses) {
          if (h.name === engName) h.upgrade_status = st.status || "idle";
        }
      }
      if (st.status === "done") {
        toast(st.message || `${label} 已升级完成`);
        await api("/api/harnesses/refresh", {}).catch(() => {});
        if (epoch !== appState.deviceEpoch) return;
        await reloadAll(true);
      } else if (st.status === "error") {
        toast(st.message || `${label} 升级失败`);
        if (appState.cachedHarnesses) renderEnginesView(appState.cachedHarnesses);
      }
    } catch {
      // transient poll error; next tick retries
    } finally {
      upgradeInFlight.delete(engName);
    }
  }, 3000);
  upgradePollers.set(engName, tid);
}

export function renderEnginesView(harData: HarnessesResponse): void {
  const list = harData.harnesses || [];
  const active = String(harData.active || "");
  const sidebar = document.getElementById("eng-sidebar")!;
  const visibleList = list.filter((h) => h.visible_in_sidebar !== false);

  if (
    !appState.activeEngineId ||
    (appState.activeEngineId !== "__add_engine__" && !visibleList.some((x) => x.name === appState.activeEngineId))
  ) {
    appState.activeEngineId =
      (visibleList.some((x) => x.name === active) ? active : visibleList[0]?.name) || "__add_engine__";
  }

  const mkRow = (h: HarnessItem) => {
    const isAct = h.name === active;
    const ready = h.installed && h.authenticated;
    const dotCls = isAct ? "online" : ready ? "idle" : "off";
    return `<button class="md-item ${appState.activeEngineId === h.name ? "active" : ""}" data-eng-id="${esc(h.name)}" type="button">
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
        : `<div style="padding:8px 10px;font-size:12px;color:var(--muted);">暂未启用引擎，可点击下方添加</div>`
    }
    <div class="md-sidebar-foot">
      <button class="md-add-btn ${appState.activeEngineId === "__add_engine__" ? "active" : ""}" id="btn-open-add-engine" type="button">
        <span>+ 添加引擎</span>
      </button>
    </div>
  `;

  sidebar.querySelectorAll<HTMLButtonElement>("[data-eng-id]").forEach((btn) =>
    btn.addEventListener("click", () => {
      appState.activeEngineId = btn.dataset.engId!;
      renderEnginesView(harData);
    })
  );
  document.getElementById("btn-open-add-engine")?.addEventListener("click", () => {
    appState.activeEngineId = "__add_engine__";
    renderEnginesView(harData);
  });

  renderEngineDetail(harData);
}

function renderEngineDirectory(detail: HTMLElement, harData: HarnessesResponse, list: HarnessItem[]): void {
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
    try {
      await withButtonLoading(
        btn,
        "扫描中…",
        async () => {
          await api("/api/harnesses/refresh", {});
          toast("已重新扫描本地引擎");
          await reloadAll();
        },
        { restoreOnSuccess: true }
      );
    } catch (e: any) {
      toast(e.message);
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
        await reloadAll();
      } catch (e: any) {
        outEl.className = "probe-out err";
        outEl.textContent = e.message;
        b.disabled = false;
        b.textContent = "安装";
      }
    })
  );
}

export function renderEngineDetail(harData: HarnessesResponse): void {
  const detail = document.getElementById("eng-detail")!;
  const list = harData.harnesses || [];

  if (appState.activeEngineId === "__add_engine__") {
    renderEngineDirectory(detail, harData, list);
    return;
  }

  const eng = list.find((x) => x.name === appState.activeEngineId);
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
      const gen = nextAuthGen(eng.name);
      ensureAuthPoller(eng.name, gen);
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
              <div class="detail-sec-head" style="display:flex;justify-content:space-between;align-items:center;gap:10px;">
                <span>可用模型${models.length ? `（${models.length}）` : ""}</span>
                ${
                  models.length > 10
                    ? `<input class="field-in" id="eng-model-search" placeholder="搜索模型或服务商…" autocomplete="off" style="max-width:220px;height:28px;font-size:12px;padding:0 10px;">`
                    : ""
                }
              </div>
              ${
                models.length
                  ? `<div class="model-opt-list" id="eng-model-list">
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

  const applySnapshotOrReload = async (res: any) => {
    if (res.harnesses_snapshot) {
      appState.cachedHarnesses = res.harnesses_snapshot;
      renderEnginesView(res.harnesses_snapshot);
    } else {
      await reloadAll(true);
    }
  };

  const modelSearchIn = document.getElementById("eng-model-search") as HTMLInputElement | null;
  if (modelSearchIn) {
    modelSearchIn.addEventListener("input", () => {
      const q = modelSearchIn.value.trim().toLowerCase();
      detail.querySelectorAll<HTMLButtonElement>("[data-pick-model]").forEach((row) => {
        const id = (row.dataset.pickModel || "").toLowerCase();
        row.style.display = !q || id.includes(q) ? "" : "none";
      });
    });
  }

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
        await applySnapshotOrReload(res);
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
        await applySnapshotOrReload(res);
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
      await applySnapshotOrReload(res);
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
        if (appState.cachedHarnesses) renderEngineDetail(appState.cachedHarnesses);
      } else {
        upgradingEngines.delete(eng.name);
        toast(res.message || `${eng.label} 已升级完成`);
        await applySnapshotOrReload(res);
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
      const gen = nextAuthGen(eng.name);
      activeAuthSessions.set(eng.name, {
        engine: eng.name,
        status: res.status || "pending",
        code: res.code || "",
        url: res.url || "https://auth.openai.com/codex/device",
        message: res.message || "正在等待浏览器完成授权，切换页面不会中断…",
        _opened: false,
      });
      ensureAuthPoller(eng.name, gen);
      if (appState.cachedHarnesses) renderEngineDetail(appState.cachedHarnesses);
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
    if (appState.cachedHarnesses) renderEngineDetail(appState.cachedHarnesses);
    await openExternalUrl(sess.url || "https://auth.openai.com/codex/device");
  });

  document.getElementById("eng-btn-close-auth")?.addEventListener("click", async () => {
    nextAuthGen(eng.name);
    const tid = authPollers.get(eng.name);
    if (tid) {
      window.clearInterval(tid);
      authPollers.delete(eng.name);
    }
    activeAuthSessions.delete(eng.name);
    api("/api/harnesses/auth/cancel", { name: eng.name }).catch(() => {});
    if (appState.cachedHarnesses) renderEngineDetail(appState.cachedHarnesses);
  });

  document.getElementById("eng-btn-cfg-auth")?.addEventListener("click", () => {
    const box = document.getElementById("eng-api-auth-box")!;
    box.style.display = box.style.display === "block" ? "none" : "block";
  });
  document.getElementById("eng-btn-cancel-api-auth")?.addEventListener("click", () => {
    document.getElementById("eng-api-auth-box")!.style.display = "none";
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
      await applySnapshotOrReload(res);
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
      await applySnapshotOrReload(res);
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
      await reloadAll(true);
    } catch (e: any) {
      probe.className = "probe-out err";
      probe.textContent = `× ${e.message}`;
      btn.disabled = false;
      btn.textContent = "安装";
    }
  });
}
