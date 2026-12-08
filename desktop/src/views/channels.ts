/** Channels master-detail coordinator: sidebar, generic plugin iframe host, Email & Marketplace delegation. */

import { api, getServerUrl, toast } from "../core/api";
import { esc, ICONS } from "../core/dom";
import { getTheme } from "../core/platform";
import { appState } from "../core/state";
import type { InputChannel, OutputSurface, OutputsResponse } from "../core/types";
import { renderEmailChannel } from "./email_channel";
import { renderMarketplace } from "./marketplace";

function dotClassForInput(inp: InputChannel): string {
  if (!inp.enabled) return "off";
  const accts = inp.accounts || [];
  if (accts.some((a) => a.status === "online")) return "online";
  if (accts.some((a) => a.status === "idle")) return "idle";
  return accts.length ? "online" : "off";
}

export function renderChannelsView(outsData: OutputsResponse): void {
  const inputsList = outsData.inputs || [];
  const outputsList = outsData.outputs || [];

  const sidebar = document.getElementById("ch-sidebar")!;
  if (
    !appState.activeChannelId ||
    (appState.activeChannelId !== "__marketplace__" && !inputsList.some((x) => x.name === appState.activeChannelId))
  ) {
    appState.activeChannelId = inputsList[0]?.name || "__marketplace__";
  }

  const pluginItems = inputsList
    .map((inp) => {
      const icon = inp.name === "email" ? ICONS.mail : ICONS.plugin;
      let dotCls = dotClassForInput(inp);
      if (inp.name === "email" && appState.cachedEmailCfg?.email) {
        const em = appState.cachedEmailCfg.email;
        const hasAny = (em.inboxes?.length || 0) > 0 || (em.targets?.length || 0) > 0;
        if (!hasAny) dotCls = "off";
      }
      return `<button class="md-item ${appState.activeChannelId === inp.name ? "active" : ""}" data-ch-id="${esc(inp.name)}" type="button">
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
      <button class="md-add-btn ${appState.activeChannelId === "__marketplace__" ? "active" : ""}" id="btn-open-marketplace" type="button">
        <span>+ 添加插件</span>
      </button>
    </div>
  `;

  sidebar.querySelectorAll<HTMLButtonElement>("[data-ch-id]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const nextId = btn.dataset.chId!;
      if (nextId !== appState.activeChannelId) {
        appState.activeChannelId = nextId;
        appState.mountedPluginKey = "";
        renderChannelsView(outsData);
      }
    })
  );

  document.getElementById("btn-open-marketplace")?.addEventListener("click", () => {
    appState.activeChannelId = "__marketplace__";
    appState.selectedMarketPluginId = "";
    appState.mountedPluginKey = "";
    renderChannelsView(outsData);
  });

  renderChannelDetail(inputsList, outputsList);
}

async function renderChannelDetail(inputsList: InputChannel[], outputsList: OutputSurface[]): Promise<void> {
  const detail = document.getElementById("ch-detail")!;
  const renderGen = ++appState.channelRenderGen;
  const epoch = appState.deviceEpoch;
  if (appState.activeChannelId === "__marketplace__") {
    appState.mountedPluginKey = "";
    await renderMarketplace(
      detail,
      (channelId) => {
        if (epoch !== appState.deviceEpoch) return;
        appState.activeChannelId = channelId;
        if (appState.cachedOutsData) renderChannelsView(appState.cachedOutsData);
      },
      { renderGen, epoch }
    );
    return;
  }
  const inp = inputsList.find((x) => x.name === appState.activeChannelId);

  // Case A: Any plugin providing its own UI (generic host — zero plugin-specific branching)
  if (inp?.has_ui && inp.ui_url) {
    const key = `${inp.name}:${inp.ui_url}`;
    if (appState.mountedPluginKey === key && detail.querySelector("iframe.md-plugin-frame")) {
      return;
    }
    appState.mountedPluginKey = key;
    const src = `${getServerUrl()}${inp.ui_url}?theme=${encodeURIComponent(getTheme())}`;
    detail.innerHTML = `<iframe class="md-plugin-frame" src="${esc(src)}" title="${esc(inp.label || inp.name)}"></iframe>`;
    return;
  }

  appState.mountedPluginKey = "";

  // Case B: Built-in Email channel
  if (inp && inp.name === "email") {
    await renderEmailChannel(detail, inp, outputsList, { renderGen, epoch });
    return;
  }

  // Case C: Generic installed community/builtin plugin without custom UI yet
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
      const target = cb.checked;
      cb.disabled = true;
      try {
        await api("/api/inputs/toggle", { name: inp.name, enabled: target });
        inp.enabled = target;
        toast(target ? `已启用 ${inp.label || inp.name}` : `已暂停 ${inp.label || inp.name}`);
      } catch (e: any) {
        cb.checked = !target;
        toast(e.message);
      } finally {
        cb.disabled = false;
      }
    });
    return;
  }

  detail.innerHTML = `<div class="detail-page"><div class="empty">请从左侧选择一个通道</div></div>`;
}
