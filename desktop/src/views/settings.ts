/** Settings view (General / Desktop Pet / Cross-Device Link) and Topbar Host Switcher. */

import { api, DEFAULT_SERVER, getServerToken, localApi, toast } from "../core/api";
import { esc } from "../core/dom";
import { applyTheme, getTheme, setPetVisible } from "../core/platform";
import { appState, navigateTab, reloadAll, type SettingSection, type ThemePref } from "../core/state";
import { resetEnginePollers } from "./engines";
import { connectPetChatStream } from "./pet_chat";

export async function selectHostById(hid: string): Promise<void> {
  const hostMenuEl = document.getElementById("host-menu");
  hostMenuEl?.classList.remove("open");
  try {
    const res = await localApi("/api/hosts/select", { id: hid });
    if (res.kind === "direct" && res.direct_url) {
      localStorage.setItem("ow_server_url", res.direct_url);
      localStorage.setItem("ow_server_token", res.token || "");
    } else {
      localStorage.removeItem("ow_server_url");
      localStorage.removeItem("ow_server_token");
    }
    appState.deviceEpoch += 1;
    appState.channelRenderGen += 1;
    appState.cachedEmailCfg = null;
    appState.marketplaceCache = null;
    appState.mountedPluginKey = "";
    appState.savedMemorySnapshot = "";
    const memEl = document.getElementById("mem-text") as HTMLTextAreaElement | null;
    if (memEl) memEl.value = "";
    resetEnginePollers();
    connectPetChatStream();
    toast(`已切换至 ${res.active_host_name || hid}`);
    await reloadAll(true);
  } catch (e: any) {
    toast(e.message);
  }
}

export function renderHostMenu(): void {
  const hostMenuEl = document.getElementById("host-menu")!;
  const hosts: any[] = appState.cachedHosts?.hosts || [{ id: "local", name: "本机", kind: "local", online: true }];
  const activeId = appState.cachedHosts?.active_host_id || "local";
  hostMenuEl.innerHTML = `
    <div class="host-menu-cap">切换设备</div>
    ${hosts
      .map(
        (h) => `<button class="host-menu-item ${h.id === activeId ? "active" : ""}" data-pick-host="${esc(h.id)}" type="button">
          <span class="md-dot ${h.id === activeId ? "online" : "idle"}"></span>
          <span class="host-menu-name">${esc(h.name)}</span>
          ${h.id === activeId ? `<span style="color:var(--accent);font-weight:600;font-size:12px;">✓</span>` : ""}
        </button>`
      )
      .join("")}
    <div class="host-menu-sep"></div>
    <button class="host-menu-item" id="host-menu-manage" type="button" style="color:var(--muted);">
      <span>+ 连接新设备 / 管理连接…</span>
    </button>
  `;
  hostMenuEl.querySelectorAll<HTMLButtonElement>("[data-pick-host]").forEach((b) =>
    b.addEventListener("click", () => selectHostById(b.dataset.pickHost || "local"))
  );
  document.getElementById("host-menu-manage")?.addEventListener("click", () => {
    hostMenuEl.classList.remove("open");
    appState.activeSettingSection = "link";
    appState.showAddDevicePanel = true;
    updateSettingsSidebar();
    navigateTab("settings");
  });
}

export async function setPetMode(mode: "silent" | "companion"): Promise<void> {
  const modeSilent = document.getElementById("mode-silent") as HTMLButtonElement | null;
  const modeComp = document.getElementById("mode-companion") as HTMLButtonElement | null;
  const collectBtns = () =>
    [
      modeSilent,
      modeComp,
      document.getElementById("set-mode-silent") as HTMLButtonElement | null,
      document.getElementById("set-mode-comp") as HTMLButtonElement | null,
    ].filter(Boolean) as HTMLButtonElement[];

  collectBtns().forEach((b) => (b.disabled = true));
  try {
    await api("/api/pet/mode", { mode });
    appState.cachedPetMode = mode;
    modeSilent?.classList.toggle("active", mode === "silent");
    modeComp?.classList.toggle("active", mode === "companion");
    if (appState.currentTab === "settings" && appState.activeSettingSection === "pet") renderSettingsDetail();
    toast(mode === "companion" ? "已切至实时模式" : "已切至安静模式");
  } catch (e: any) {
    toast(e.message || "切换失败");
  } finally {
    collectBtns().forEach((b) => (b.disabled = false));
  }
}

export function updateSettingsSidebar(): void {
  document.querySelectorAll<HTMLButtonElement>("[data-set-section]").forEach((b) =>
    b.classList.toggle("active", b.dataset.setSection === appState.activeSettingSection)
  );
}

export function initSettingsBindings(): void {
  document.querySelectorAll<HTMLButtonElement>("[data-set-section]").forEach((btn) =>
    btn.addEventListener("click", () => {
      appState.activeSettingSection = (btn.dataset.setSection as SettingSection) || "general";
      updateSettingsSidebar();
      renderSettingsDetail();
    })
  );
}

export function renderSettingsDetail(): void {
  const detail = document.getElementById("set-detail")!;
  const link = appState.cachedOverview?.link || {};
  const linkDot = document.getElementById("set-link-dot");
  if (linkDot) {
    linkDot.className = `md-dot ${link.paired ? "online" : "off"}`;
  }

  if (appState.activeSettingSection === "general") {
    const theme = getTheme();
    detail.innerHTML = `
      <div class="detail-page">
        <div class="detail-head">
          <div>
            <div class="detail-title">常规与外观</div>
            <div class="detail-sub">界面明暗风格与本机运行状态</div>
          </div>
        </div>
        <div class="detail-sec" style="margin-top:0;">
          <div class="detail-sec-head">外观</div>
          <div class="kv-row">
            <div class="kv-left">
              <div class="kv-name">主题模式</div>
              <div class="kv-desc">界面与所有内嵌插件界面保持一致的明暗风格</div>
            </div>
            <div class="kv-right">
              <div class="mode-seg">
                <button class="mode-opt ${theme === "system" ? "active" : ""}" data-theme-pick="system" type="button">跟随系统</button>
                <button class="mode-opt ${theme === "light" ? "active" : ""}" data-theme-pick="light" type="button">浅色</button>
                <button class="mode-opt ${theme === "dark" ? "active" : ""}" data-theme-pick="dark" type="button">深色</button>
              </div>
            </div>
          </div>
        </div>
        <div class="detail-sec">
          <div class="detail-sec-head">运行状态</div>
          <div class="kv-row">
            <div class="kv-left">
              <div class="kv-name">运行状态</div>
              <div class="kv-desc">桌面端随应用自动运行</div>
            </div>
            <span class="tag ok">${esc(
              appState.cachedHosts?.active_host_id && appState.cachedHosts.active_host_id !== "local"
                ? `已连接 · ${appState.cachedHosts.active_host_name || "远程设备"}`
                : "本机运行正常"
            )}</span>
          </div>
          <div class="kv-row">
            <div class="kv-left">
              <div class="kv-name">应用版本</div>
              <div class="kv-desc">OnlyWhen 独立桌面端</div>
            </div>
            <span class="kv-val">v0.3.0</span>
          </div>
        </div>
      </div>
    `;
    detail.querySelectorAll<HTMLButtonElement>("[data-theme-pick]").forEach((b) =>
      b.addEventListener("click", () => {
        applyTheme(b.dataset.themePick as ThemePref);
        renderSettingsDetail();
      })
    );
    return;
  }

  if (appState.activeSettingSection === "pet") {
    detail.innerHTML = `
      <div class="detail-page">
        <div class="detail-head">
          <div>
            <div class="detail-title">桌面气泡</div>
            <div class="detail-sub">管理宠物气泡的显示方式与响应策略</div>
          </div>
          <label class="sw" title="显示或隐藏桌面气泡">
            <input type="checkbox" id="set-pet-vis" ${appState.cachedPetVisible ? "checked" : ""}>
            <span class="sw-track"></span>
          </label>
        </div>

        <div class="kv-row" style="border-top:1px solid var(--border);">
          <div class="kv-left">
            <div class="kv-name">响应模式</div>
            <div class="kv-desc">${
              appState.cachedPetMode === "companion"
                ? "实时模式：实时响应当前活跃会话与重要信号"
                : "安静模式：仅在有重要消息时提醒，平时不打扰"
            }</div>
          </div>
          <div class="kv-right">
            <div class="mode-seg">
              <button class="mode-opt ${appState.cachedPetMode === "silent" ? "active" : ""}" id="set-mode-silent" type="button">安静</button>
              <button class="mode-opt ${appState.cachedPetMode === "companion" ? "active" : ""}" id="set-mode-comp" type="button">实时</button>
            </div>
          </div>
        </div>
      </div>
    `;
    document.getElementById("set-pet-vis")?.addEventListener("change", async (ev) => {
      const checked = (ev.target as HTMLInputElement).checked;
      await setPetVisible(checked);
      toast(checked ? "已显示桌面气泡" : "已隐藏桌面气泡");
    });
    document.getElementById("set-mode-silent")?.addEventListener("click", () => setPetMode("silent"));
    document.getElementById("set-mode-comp")?.addEventListener("click", () => setPetMode("companion"));
    return;
  }

  // activeSettingSection === "link"
  const linkInfo = appState.cachedEmailCfg?.link || link || {};
  const hostsList: any[] = appState.cachedHosts?.hosts || [{ id: "local", name: "本机", kind: "local" }];
  const activeHostId = appState.cachedHosts?.active_host_id || "local";
  const lanUrl = linkInfo.lan_url || "http://127.0.0.1:18790";
  const savedRelay = linkInfo.relay_url || "";
  const skillUrl =
    linkInfo.remote_skill_url || "https://raw.githubusercontent.com/cnatom/onlywhen/main/skills/remote-core/SKILL.md";
  const aiRelayPrompt = `请阅读 ${skillUrl} ，帮我部署一个我自己的免费 Cloudflare 加密中继并生成 OnlyWhen 连接码。`;
  const aiServerPrompt = `请阅读 ${skillUrl} ，帮我把 OnlyWhen 部署到我的远程电脑或 Linux 服务器，并配置好安全连接。`;

  const hostRowsHtml = hostsList
    .map((h) => {
      const isLocal = h.id === "local";
      const isActive = h.id === activeHostId;
      const sub = isLocal ? "这台电脑" : "远程设备";
      return `<div class="kv-row">
        <div class="kv-left">
          <div class="kv-name"><span class="md-dot ${isActive ? "online" : "idle"}"></span>${esc(h.name || (isLocal ? "本机" : h.id))}</div>
          <div class="kv-desc">${sub}</div>
        </div>
        <div class="kv-right">
          ${
            isActive
              ? `<span class="tag ok">当前使用</span>`
              : `<button class="btn sm primary" data-use-host="${esc(h.id)}" type="button">切换</button>`
          }
          ${!isLocal ? `<button class="btn sm danger" data-rm-host="${esc(h.id)}" type="button">移除</button>` : ""}
        </div>
      </div>`;
    })
    .join("");

  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head">
        <div>
          <div class="detail-title">设备与连接</div>
          <div class="detail-sub">在多台设备间切换，或允许其他设备连接这台电脑</div>
        </div>
      </div>

      <div class="detail-sec" style="margin-top:0;">
        <div class="detail-sec-head" style="display:flex;justify-content:space-between;align-items:center;">
          <span>我的设备</span>
          <button class="btn sm ${appState.showAddDevicePanel ? "" : "primary"}" id="btn-toggle-add-dev" type="button">
            ${appState.showAddDevicePanel ? "收起" : "+ 连接新设备"}
          </button>
        </div>
        ${hostRowsHtml}

        ${
          appState.showAddDevicePanel
            ? `<div class="form-block" style="margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--bg-soft);">
                <div>
                  <div class="field-lbl">连接码</div>
                  <input class="field-in" id="link-smart-input" value="${esc(appState.addDeviceDraft.raw)}" placeholder="粘贴另一台设备的连接码" autocomplete="off">
                </div>
                <div>
                  <button class="btn sm" id="btn-toggle-add-adv" type="button" style="border:0;background:transparent;padding:2px 0;color:var(--muted);">
                    ${appState.showAddDeviceAdvanced ? "▾" : "▸"} 高级选项（可选）
                  </button>
                  ${
                    appState.showAddDeviceAdvanced
                      ? `<div class="form-row-2" style="margin-top:8px;">
                          <div>
                            <div class="field-lbl">设备备注名</div>
                            <input class="field-in" id="link-smart-name" value="${esc(appState.addDeviceDraft.name)}" placeholder="如：办公室电脑">
                          </div>
                          <div>
                            <div class="field-lbl">访问密钥（可选）</div>
                            <input class="field-in" id="link-smart-token" type="password" value="${esc(appState.addDeviceDraft.token || getServerToken())}" placeholder="留空表示无需密钥">
                          </div>
                        </div>
                        <div style="margin-top:8px;">
                          <button class="btn sm" id="btn-copy-ai-server" type="button" style="border:0;background:transparent;padding:2px 0;color:var(--muted);">
                            需要部署到远程设备？复制 AI 配置指令 →
                          </button>
                        </div>`
                      : ""
                  }
                </div>
                <div style="display:flex;justify-content:flex-end;align-items:center;gap:8px;padding-top:4px;border-top:1px solid var(--border);">
                  <button class="btn sm" id="btn-cancel-add-dev" type="button">取消</button>
                  <button class="btn sm primary" id="btn-submit-add-dev" type="button">连接</button>
                </div>
              </div>`
            : ""
        }
      </div>

      <div class="detail-sec">
        <div class="detail-sec-head">共享这台电脑</div>
        ${
          savedRelay
            ? `<div class="kv-row">
                <div class="kv-left">
                  <div class="kv-name">允许其他设备连接这台电脑</div>
                  <div class="kv-desc">开启后可生成连接码，在另一台电脑或手机上访问本机</div>
                </div>
                <div class="kv-right">
                  <label class="sw">
                    <input type="checkbox" id="toggle-share-local" ${appState.showSharePanel ? "checked" : ""}>
                    <span class="sw-track"></span>
                  </label>
                </div>
              </div>
              ${
                appState.showSharePanel
                  ? `<div class="form-block" style="margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--bg-soft);">
                      <div>
                        <div class="field-lbl">连接码（在另一台设备粘贴即可）</div>
                        <div style="display:flex;gap:8px;">
                          <input class="field-in" id="link-generated-uri" value="${esc(appState.generatedShareUri)}" readonly placeholder="正在生成连接码…">
                          <button class="btn sm primary" id="btn-link-copy" type="button">复制</button>
                          <button class="btn sm" id="btn-link-init" type="button">重新生成</button>
                        </div>
                      </div>
                    </div>`
                  : ""
              }`
            : `<div class="kv-row">
                <div class="kv-left">
                  <div class="kv-name">尚未完成共享配置</div>
                  <div class="kv-desc">让 AI 助手完成一次配置后，即可生成连接码供其他设备访问</div>
                </div>
                <div class="kv-right">
                  ${appState.sharePromptCopied ? `<button class="btn sm" id="btn-recheck-share" type="button">重新检测</button>` : ""}
                  <button class="btn sm primary" id="btn-copy-ai-relay" type="button">复制 AI 配置指令</button>
                </div>
              </div>`
        }
      </div>
    </div>
  `;

  const generateShareLink = async () => {
    const res = await api("/api/link/init", { relay_url: savedRelay.trim(), direct_url: lanUrl });
    appState.generatedShareUri = String(res.link_uri || "");
    const input = document.getElementById("link-generated-uri") as HTMLInputElement | null;
    if (input) input.value = appState.generatedShareUri;
  };

  const captureAddDeviceDraft = () => {
    const rawEl = document.getElementById("link-smart-input") as HTMLInputElement | null;
    const nameEl = document.getElementById("link-smart-name") as HTMLInputElement | null;
    const tokEl = document.getElementById("link-smart-token") as HTMLInputElement | null;
    if (rawEl) appState.addDeviceDraft.raw = rawEl.value;
    if (nameEl) appState.addDeviceDraft.name = nameEl.value;
    if (tokEl) appState.addDeviceDraft.token = tokEl.value;
  };
  document.getElementById("link-smart-input")?.addEventListener("input", captureAddDeviceDraft);
  document.getElementById("link-smart-name")?.addEventListener("input", captureAddDeviceDraft);
  document.getElementById("link-smart-token")?.addEventListener("input", captureAddDeviceDraft);

  detail.querySelectorAll<HTMLButtonElement>("[data-use-host]").forEach((b) =>
    b.addEventListener("click", () => selectHostById(b.dataset.useHost || "local"))
  );
  detail.querySelectorAll<HTMLButtonElement>("[data-rm-host]").forEach((b) =>
    b.addEventListener("click", async () => {
      const hid = b.dataset.rmHost || "";
      if (!window.confirm("确定移除该远程设备？")) return;
      b.disabled = true;
      b.textContent = "移除中…";
      try {
        const res = await localApi("/api/hosts/remove", { id: hid });
        if (res.hosts) appState.cachedHosts = res;
        if (res.active_host_id === "local") {
          localStorage.removeItem("ow_server_url");
          localStorage.removeItem("ow_server_token");
          appState.deviceEpoch += 1;
          appState.channelRenderGen += 1;
          appState.cachedEmailCfg = null;
          resetEnginePollers();
          connectPetChatStream();
        }
        renderSettingsDetail();
        toast("已移除该远程设备");
        await reloadAll(true);
      } catch (e: any) {
        b.disabled = false;
        b.textContent = "移除";
        toast(e.message || "移除失败");
      }
    })
  );

  document.getElementById("btn-toggle-add-dev")?.addEventListener("click", () => {
    captureAddDeviceDraft();
    appState.showAddDevicePanel = !appState.showAddDevicePanel;
    if (!appState.showAddDevicePanel) appState.showAddDeviceAdvanced = false;
    renderSettingsDetail();
    if (appState.showAddDevicePanel) {
      window.setTimeout(() => document.getElementById("link-smart-input")?.focus(), 20);
    }
  });
  document.getElementById("btn-cancel-add-dev")?.addEventListener("click", () => {
    appState.showAddDevicePanel = false;
    appState.showAddDeviceAdvanced = false;
    appState.addDeviceDraft = { raw: "", name: "", token: "" };
    renderSettingsDetail();
  });
  document.getElementById("btn-toggle-add-adv")?.addEventListener("click", () => {
    captureAddDeviceDraft();
    appState.showAddDeviceAdvanced = !appState.showAddDeviceAdvanced;
    renderSettingsDetail();
  });
  document.getElementById("btn-copy-ai-server")?.addEventListener("click", () => {
    navigator.clipboard.writeText(aiServerPrompt);
    toast("已复制，发给你的 AI 助手即可");
  });
  document.getElementById("btn-submit-add-dev")?.addEventListener("click", async (ev) => {
    captureAddDeviceDraft();
    const btn = ev.currentTarget as HTMLButtonElement;
    const raw = appState.addDeviceDraft.raw.trim();
    const name = appState.addDeviceDraft.name.trim();
    const tok = appState.addDeviceDraft.token.trim();
    if (!raw) {
      toast("请粘贴连接码或服务器地址");
      return;
    }
    btn.disabled = true;
    btn.textContent = "连接中…";
    try {
      if (/^(onlywhen|owlink):\/\//i.test(raw)) {
        await localApi("/api/hosts/add", { link_uri: raw, name, activate: true });
        appState.deviceEpoch += 1;
        appState.channelRenderGen += 1;
        appState.cachedEmailCfg = null;
        appState.marketplaceCache = null;
        appState.savedMemorySnapshot = "";
        const memElA = document.getElementById("mem-text") as HTMLTextAreaElement | null;
        if (memElA) memElA.value = "";
        appState.showAddDevicePanel = false;
        appState.showAddDeviceAdvanced = false;
        appState.addDeviceDraft = { raw: "", name: "", token: "" };
        resetEnginePollers();
        connectPetChatStream();
        toast("已添加并切换至该设备");
        await reloadAll(true);
      } else if (/^https?:\/\//i.test(raw)) {
        if (raw !== DEFAULT_SERVER) {
          await localApi("/api/hosts/add", { name: name || raw, direct_url: raw, token: tok, activate: true });
        }
        localStorage.setItem("ow_server_url", raw);
        localStorage.setItem("ow_server_token", tok);
        appState.deviceEpoch += 1;
        appState.channelRenderGen += 1;
        appState.mountedPluginKey = "";
        appState.cachedEmailCfg = null;
        appState.marketplaceCache = null;
        appState.savedMemorySnapshot = "";
        const memElB = document.getElementById("mem-text") as HTMLTextAreaElement | null;
        if (memElB) memElB.value = "";
        appState.showAddDevicePanel = false;
        appState.showAddDeviceAdvanced = false;
        appState.addDeviceDraft = { raw: "", name: "", token: "" };
        resetEnginePollers();
        connectPetChatStream();
        toast("已连接该地址");
        await reloadAll(true);
      } else {
        toast("请粘贴连接码（onlywhen://...）或地址（http://...）");
      }
    } catch (e: any) {
      toast(e.message || "连接失败");
    } finally {
      btn.disabled = false;
      btn.textContent = "连接";
    }
  });

  document.getElementById("toggle-share-local")?.addEventListener("change", async (ev) => {
    const cb = ev.target as HTMLInputElement;
    appState.showSharePanel = cb.checked;
    renderSettingsDetail();
    if (appState.showSharePanel && !appState.generatedShareUri) {
      const liveCb = document.getElementById("toggle-share-local") as HTMLInputElement | null;
      const liveBtn = document.getElementById("btn-link-init") as HTMLButtonElement | null;
      if (liveCb) liveCb.disabled = true;
      if (liveBtn) {
        liveBtn.disabled = true;
        liveBtn.textContent = "生成中…";
      }
      try {
        await generateShareLink();
      } catch (e: any) {
        toast(e.message || "生成连接码失败");
      } finally {
        if (liveCb) liveCb.disabled = false;
        if (liveBtn) {
          liveBtn.disabled = false;
          liveBtn.textContent = "重新生成";
        }
      }
    }
  });
  document.getElementById("btn-recheck-share")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    btn.disabled = true;
    btn.textContent = "检测中…";
    try {
      const cfg = await localApi("/api/channels/config");
      appState.cachedEmailCfg = cfg;
      const hasRelay = Boolean(cfg?.link?.relay_url);
      renderSettingsDetail();
      toast(hasRelay ? "已完成共享配置，可开启共享生成连接码" : "仍未检测到共享配置，请先让 AI 助手完成配置");
      await reloadAll(true);
    } catch (e: any) {
      toast(e.message || "检测失败，请稍后重试");
    } finally {
      btn.disabled = false;
      btn.textContent = "重新检测";
    }
  });
  document.getElementById("btn-copy-ai-relay")?.addEventListener("click", () => {
    navigator.clipboard.writeText(aiRelayPrompt);
    appState.sharePromptCopied = true;
    renderSettingsDetail();
    toast("已复制，发给你的 AI 助手即可");
  });
  document.getElementById("btn-link-init")?.addEventListener("click", async () => {
    try {
      await generateShareLink();
      toast("已重新生成连接码");
    } catch (e: any) {
      toast(e.message || "生成失败");
    }
  });
  document.getElementById("btn-link-copy")?.addEventListener("click", () => {
    const v =
      (document.getElementById("link-generated-uri") as HTMLInputElement | null)?.value ||
      appState.generatedShareUri;
    if (v) {
      navigator.clipboard.writeText(v);
      toast("已复制连接码");
    }
  });
}
