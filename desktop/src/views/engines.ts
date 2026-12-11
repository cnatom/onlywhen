/** AI Engines view: sidebar, Engine Directory, and coordinator for engine detail & pollers. */

import { api, toast } from "../core/api";
import { engineIcon, esc, withButtonLoading } from "../core/dom";
import { appState, reloadAll } from "../core/state";
import type { HarnessesResponse, HarnessItem } from "../core/types";
import { renderEngineDetailView } from "./engine_detail";
import { resetEnginePollers } from "./engine_pollers";

export { resetEnginePollers };

export function renderEngineDetail(harData: HarnessesResponse): void {
  renderEngineDetailView(harData, {
    onRenderView: renderEnginesView,
    onRenderDirectory: renderEngineDirectory,
  });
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
    const ready = h.state ? h.state === "ready" : Boolean(h.installed && (h.authenticated || h.works_without_auth));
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
      cb.disabled = true;
      try {
        const res = await api("/api/harnesses/visibility", { name, visible });
        if (res.harnesses_snapshot) {
          appState.cachedHarnesses = res.harnesses_snapshot;
          renderEnginesView(res.harnesses_snapshot);
        } else {
          if (target) target.visible_in_sidebar = visible;
          renderEnginesView(harData);
        }
      } catch (e: any) {
        cb.checked = !visible;
        cb.disabled = false;
        toast(e.message || "保存失败");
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
      outEl.textContent = `正在准备安装 ${name}…`;
      try {
        const res = await api("/api/harnesses/install", { name });
        if (res.status === "running") {
          outEl.textContent = res.message || `正在安装 ${name}…`;
          const poll = async (): Promise<void> => {
            for (let i = 0; i < 150; i++) {
              await new Promise((r) => setTimeout(r, 2000));
              const st = await api(`/api/harnesses/upgrade/status?name=${encodeURIComponent(name)}`);
              if (st.message) outEl.textContent = st.message;
              if (st.status === "done") {
                outEl.className = "probe-out ok";
                outEl.textContent = `✓ ${st.message || "安装成功"}`;
                toast(`${name} 安装成功`);
                await api("/api/harnesses/refresh", { name }).catch(() => {});
                await reloadAll(true);
                return;
              }
              if (st.status === "error") {
                throw new Error(st.message || "安装失败");
              }
            }
            throw new Error("安装超时，请稍后刷新查看状态");
          };
          await poll();
        } else {
          outEl.className = "probe-out ok";
          outEl.textContent = `✓ ${res.message || "安装成功"}`;
          toast(`${name} 安装成功`);
          await reloadAll(true);
        }
      } catch (e: any) {
        outEl.className = "probe-out err";
        outEl.textContent = e.message;
        b.disabled = false;
        b.textContent = "安装";
      }
    })
  );
}
