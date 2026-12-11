/** Single AI Engine 4-state detail view (model picker, reasoning, device/API auth, upgrade). */

import { api, toast } from "../core/api";
import { engineIcon, esc } from "../core/dom";
import { copyText, openExternalUrl } from "../core/platform";
import { appState, reloadAll } from "../core/state";
import type { HarnessesResponse, HarnessItem } from "../core/types";
import {
  activeAuthSessions,
  cancelAuthPoller,
  ensureAuthPoller,
  ensureUpgradePoller,
  nextAuthGen,
  upgradingEngines,
} from "./engine_pollers";

export interface EngineDetailCallbacks {
  onRenderView: (data: HarnessesResponse) => void;
  onRenderDirectory: (detail: HTMLElement, data: HarnessesResponse, list: HarnessItem[]) => void;
}

export function renderEngineDetailView(harData: HarnessesResponse, cbs: EngineDetailCallbacks): void {
  const detail = document.getElementById("eng-detail")!;
  const list = harData.harnesses || [];
  const rerenderDetail = (data: HarnessesResponse) => renderEngineDetailView(data, cbs);

  if (appState.activeEngineId === "__add_engine__") {
    cbs.onRenderDirectory(detail, harData, list);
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
    ensureUpgradePoller(eng.name, eng.label, cbs.onRenderView);
  }
  if (eng.auth_session && eng.auth_session.status && eng.auth_session.status !== "idle" && !activeAuthSessions.has(eng.name)) {
    activeAuthSessions.set(eng.name, eng.auth_session);
    if (eng.auth_session.status === "pending" || eng.auth_session.status === "starting") {
      const gen = nextAuthGen(eng.name);
      ensureAuthPoller(eng.name, gen, rerenderDetail);
    }
  }
  const authSess = activeAuthSessions.get(eng.name) || null;
  const acctLabel = String(eng.account_label || "").trim();
  const acctPlan = String(eng.account_plan || "").trim();
  const hasAccount = Boolean(acctLabel || eng.authenticated);
  const acctText = acctLabel
    ? acctPlan
      ? `${acctLabel} · ${acctPlan}`
      : acctLabel
    : eng.authenticated
    ? "已登录"
    : eng.works_without_auth
    ? "未登录（当前使用内置免费模型）"
    : "尚未登录";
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
                  <span class="md-dot ${hasAccount ? "online" : "off"}"></span>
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
                          : hasAccount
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
      cbs.onRenderView(res.harnesses_snapshot);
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
      const res = await api("/api/harnesses/refresh", { name: eng.name });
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
        ensureUpgradePoller(eng.name, eng.label, cbs.onRenderView);
        if (appState.cachedHarnesses) rerenderDetail(appState.cachedHarnesses);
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
      ensureAuthPoller(eng.name, gen, rerenderDetail);
      if (appState.cachedHarnesses) rerenderDetail(appState.cachedHarnesses);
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
    if (appState.cachedHarnesses) rerenderDetail(appState.cachedHarnesses);
    await openExternalUrl(sess.url || "https://auth.openai.com/codex/device");
  });

  document.getElementById("eng-btn-close-auth")?.addEventListener("click", async () => {
    cancelAuthPoller(eng.name);
    api("/api/harnesses/auth/cancel", { name: eng.name }).catch(() => {});
    if (appState.cachedHarnesses) rerenderDetail(appState.cachedHarnesses);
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
    probe.textContent = `正在准备安装 ${eng.label}…`;
    try {
      const res = await api("/api/harnesses/install", { name: eng.name });
      if (res.status === "running") {
        probe.textContent = res.message || `正在安装 ${eng.label}…`;
        for (let i = 0; i < 150; i++) {
          await new Promise((r) => setTimeout(r, 2000));
          const st = await api(`/api/harnesses/upgrade/status?name=${encodeURIComponent(eng.name)}`);
          if (st.message) probe.textContent = st.message;
          if (st.status === "done") {
            probe.className = "probe-out ok";
            probe.textContent = `✓ ${st.message || "安装成功"}`;
            toast(`${eng.label} 安装成功`);
            await api("/api/harnesses/refresh", { name: eng.name }).catch(() => {});
            await reloadAll(true);
            return;
          }
          if (st.status === "error") {
            throw new Error(st.message || "安装失败");
          }
        }
        throw new Error("安装超时，请稍后刷新查看状态");
      }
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
