/** Cross-device connection, topbar host switcher, and local sharing settings view. */

import { DEFAULT_SERVER, getServerToken, localApi, toast } from "../core/api";
import { armInlineConfirm, esc } from "../core/dom";
import { copyText } from "../core/platform";
import { appState, navigateTab, reloadAll } from "../core/state";
import type { LinkInfo } from "../core/types";
import { resetEnginePollers } from "./engines";
import { connectPetChatStream } from "./pet_chat";

export function switchDeviceConnection(url = "", token = ""): void {
  if (url) {
    localStorage.setItem("ow_server_url", url);
    localStorage.setItem("ow_server_token", token);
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
  appState.petThinking = false;
  appState.petThinkingSince = 0;
  appState.petStreamingText = "";
  const memEl = document.getElementById("mem-text") as HTMLTextAreaElement | null;
  if (memEl) memEl.value = "";
  resetEnginePollers();
  connectPetChatStream();
}

export async function selectHostById(hid: string): Promise<void> {
  const hostMenuEl = document.getElementById("host-menu");
  hostMenuEl?.classList.remove("open");
  try {
    const res = await localApi("/api/hosts/select", { id: hid });
    switchDeviceConnection(res.kind === "direct" ? res.direct_url : undefined, res.token);
    appState.cachedHosts = res;
    toast(`已切换至 ${res.active_host_name || hid}`);
    await reloadAll(true);
  } catch (e: any) {
    toast(e.message);
  }
}

export function renderHostMenu(onOpenLinkSettings?: () => void): void {
  const hostMenuEl = document.getElementById("host-menu")!;
  const hosts: any[] = appState.cachedHosts?.hosts || [{ id: "local", name: "本机", kind: "local", online: true }];
  const activeId = appState.cachedHosts?.active_host_id || "local";
  hostMenuEl.innerHTML = `
    <div class="host-menu-cap">切换设备</div>
    ${hosts
      .map(
        (h) => `<button class="host-menu-item ${h.id === activeId ? "active" : ""}" data-pick-host="${esc(h.id)}" type="button">
          <span class="md-dot ${h.id === "local" || (h.id === activeId && h.online === true) ? "online" : "idle"}"></span>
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
    onOpenLinkSettings?.();
    navigateTab("settings");
  });
}

export function renderLinkSettingsSection(
  detail: HTMLElement,
  link: LinkInfo,
  rerender: () => void
): void {
  const linkInfo: LinkInfo = appState.cachedEmailCfg?.link || link || {};
  const hostsList = appState.cachedHosts?.hosts || [{ id: "local", name: "本机", kind: "local" }];
  const activeHostId = appState.cachedHosts?.active_host_id || "local";
  const lanUrl = linkInfo.lan_url || "http://127.0.0.1:18790";
  const savedRelay = linkInfo.relay_url || linkInfo.default_relay_url || "https://onlywhen-relay.atengmu.top";
  const installCmdWin = 'powershell -c "irm https://onlywhen.atengmu.top/install.ps1 | iex"';
  const installCmdUnix = "curl -fsSL https://onlywhen.atengmu.top/install.sh | bash";
  const activeInstallCmd = appState.addDeviceCmdPlatform === "unix" ? installCmdUnix : installCmdWin;

  const hostRowsHtml = hostsList
    .map((h) => {
      const isLocal = h.id === "local";
      const isActive = h.id === activeHostId;
      const isOnline = isLocal || (isActive && h.online === true);
      const isEditing = appState.editingHostId === h.id;
      const displayName = h.name || (isLocal ? "本机" : h.id);
      const sub = isLocal ? "这台电脑" : isActive && !isOnline ? "远程设备 · 已离线" : "远程设备";
      const linkUri = !isLocal ? String(h.link_uri || "") : "";
      const linkLabel = h.kind === "direct" ? "设备地址（可复制给其他设备使用）" : "连接码（可复制给其他设备使用）";
      const editPanelHtml = isEditing
        ? `<div class="form-block" data-edit-panel="${esc(h.id)}" style="margin:6px 0 10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--surface-muted);">
            <div>
              <div class="field-lbl">设备名称</div>
              <div style="display:flex;gap:8px;">
                <input class="field-in" id="edit-host-name" value="${esc(appState.editHostNameDraft)}" placeholder="输入设备名称" autocomplete="off">
                <button class="btn sm primary" id="btn-save-host-name" data-e2e="hosts.save-name" type="button" style="flex-shrink:0;">保存</button>
              </div>
            </div>
            ${
              linkUri
                ? `<div style="margin-top:10px;">
                    <div class="field-lbl">${linkLabel}</div>
                    <div style="display:flex;gap:8px;">
                      <input class="field-in" id="edit-host-link-uri" type="${appState.revealEditHostLink ? "text" : "password"}" value="${esc(linkUri)}" readonly style="font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;">
                      <button class="btn sm" id="btn-toggle-host-link" data-e2e="hosts.toggle-link" type="button" style="flex-shrink:0;">${appState.revealEditHostLink ? "隐藏" : "显示"}</button>
                      <button class="btn sm" id="btn-copy-host-link" data-e2e="hosts.copy-link" type="button" style="flex-shrink:0;">复制</button>
                    </div>
                  </div>`
                : ""
            }
            ${
              !isLocal
                ? `<div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;padding-top:10px;border-top:1px solid var(--border);">
                    <span style="font-size:12px;color:var(--muted);">移除后不会影响对方设备上的数据</span>
                    <button class="btn sm danger" data-rm-host="${esc(h.id)}" data-e2e="hosts.remove" type="button" style="flex-shrink:0;">移除设备</button>
                  </div>`
                : ""
            }
          </div>`
        : "";
      return `<div class="kv-row">
        <div class="kv-left">
          <div class="kv-name"><span class="md-dot ${isOnline ? "online" : "idle"}"></span>${esc(displayName)}</div>
          <div class="kv-desc">${sub}</div>
        </div>
        <div class="kv-right">
          ${
            isActive
              ? `<span class="tag ok">当前使用</span>`
              : `<button class="btn sm primary" data-use-host="${esc(h.id)}" type="button">切换</button>`
          }
          <button class="btn sm" data-edit-host="${esc(h.id)}" data-e2e="hosts.edit" type="button">${isEditing ? "收起" : "编辑"}</button>
        </div>
      </div>${editPanelHtml}`;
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
            ? `<div class="form-block" style="margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--surface-muted);">
                <div>
                  <div class="field-lbl">连接码</div>
                  <input class="field-in" id="link-smart-input" value="${esc(appState.addDeviceDraft.raw)}" placeholder="粘贴另一台设备的连接码" autocomplete="off">
                </div>
                <div style="margin-top:10px;padding:10px 12px;border:1px solid var(--border);border-radius:8px;background:var(--surface);">
                  <div style="font-size:12px;font-weight:600;color:var(--ink);margin-bottom:6px;">获取另一台设备的连接码</div>
                  <div style="font-size:12px;color:var(--muted);line-height:1.6;">
                    <div>1. <strong style="color:var(--ink);font-weight:500;">已安装 OnlyWhen</strong>：在对方电脑打开「共享这台电脑」复制连接码</div>
                    <div style="margin-top:4px;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                      <span>2. <strong style="color:var(--ink);font-weight:500;">全新电脑一键安装并生成连接码</strong>：在终端运行下方命令</span>
                      <div class="mode-seg" style="transform:scale(0.92);transform-origin:right center;">
                        <button class="mode-opt ${appState.addDeviceCmdPlatform === "win" ? "active" : ""}" data-cmd-plat="win" type="button">Windows</button>
                        <button class="mode-opt ${appState.addDeviceCmdPlatform === "unix" ? "active" : ""}" data-cmd-plat="unix" type="button">macOS / Linux</button>
                      </div>
                    </div>
                  </div>
                  <div style="display:flex;gap:8px;margin-top:8px;">
                    <input class="field-in" id="link-install-cmd" value="${esc(activeInstallCmd)}" readonly style="font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11.5px;">
                    <button class="btn sm" id="btn-copy-install-cmd" type="button" style="flex-shrink:0;">复制命令</button>
                  </div>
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
        <div class="kv-row">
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
            ? `<div class="form-block" style="margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--surface-muted);">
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
        }
      </div>
    </div>
  `;

  const generateShareLink = async (regenerate = false) => {
    const res = await localApi("/api/link/init", { relay_url: savedRelay.trim(), direct_url: lanUrl, regenerate });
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
  detail.querySelectorAll<HTMLButtonElement>("[data-edit-host]").forEach((b) =>
    b.addEventListener("click", () => {
      const hid = b.dataset.editHost || "";
      if (appState.editingHostId === hid) {
        appState.editingHostId = "";
        appState.editHostNameDraft = "";
        appState.revealEditHostLink = false;
      } else {
        const target = hostsList.find((item) => item.id === hid);
        appState.editingHostId = hid;
        appState.editHostNameDraft = String(target?.name || (hid === "local" ? "本机" : hid));
        appState.revealEditHostLink = false;
      }
      rerender();
      if (appState.editingHostId) {
        window.setTimeout(() => {
          const nameInput = document.getElementById("edit-host-name") as HTMLInputElement | null;
          nameInput?.focus();
          nameInput?.select();
        }, 20);
      }
    })
  );

  const editNameInput = document.getElementById("edit-host-name") as HTMLInputElement | null;
  editNameInput?.addEventListener("input", () => {
    appState.editHostNameDraft = editNameInput.value;
  });
  const saveHostName = async () => {
    const hid = appState.editingHostId;
    if (!hid) return;
    const newName = (editNameInput?.value ?? appState.editHostNameDraft).trim();
    if (!newName) {
      toast("请输入设备名称");
      editNameInput?.focus();
      return;
    }
    const saveBtn = document.getElementById("btn-save-host-name") as HTMLButtonElement | null;
    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.textContent = "保存中…";
    }
    try {
      const res = await localApi("/api/hosts/rename", { id: hid, name: newName });
      if (res.hosts) appState.cachedHosts = res;
      appState.editingHostId = "";
      appState.editHostNameDraft = "";
      appState.revealEditHostLink = false;
      renderHostMenu();
      const connLabel = document.getElementById("conn-label");
      if (connLabel && appState.cachedHosts?.active_host_name) {
        connLabel.textContent = appState.cachedHosts.active_host_name;
      }
      rerender();
      toast("已更新设备名称");
      await reloadAll(true);
    } catch (e: any) {
      if (saveBtn) {
        saveBtn.disabled = false;
        saveBtn.textContent = "保存";
      }
      toast(e.message || "保存失败");
    }
  };
  document.getElementById("btn-save-host-name")?.addEventListener("click", () => void saveHostName());
  editNameInput?.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      void saveHostName();
    }
  });
  document.getElementById("btn-toggle-host-link")?.addEventListener("click", () => {
    if (editNameInput) appState.editHostNameDraft = editNameInput.value;
    appState.revealEditHostLink = !appState.revealEditHostLink;
    rerender();
  });
  document.getElementById("btn-copy-host-link")?.addEventListener("click", () => {
    const target = hostsList.find((item) => item.id === appState.editingHostId);
    const val = String(target?.link_uri || "");
    if (val) {
      void copyText(val);
      toast(target?.kind === "direct" ? "已复制设备地址" : "已复制连接码");
    }
  });

  detail.querySelectorAll<HTMLButtonElement>("[data-rm-host]").forEach((b) =>
    b.addEventListener("click", async () => {
      const hid = b.dataset.rmHost || "";
      if (!armInlineConfirm(b, "确认移除？")) return;
      b.disabled = true;
      b.textContent = "移除中…";
      try {
        const wasActive = appState.cachedHosts?.active_host_id === hid;
        const res = await localApi("/api/hosts/remove", { id: hid });
        if (res.hosts) appState.cachedHosts = res;
        if (appState.editingHostId === hid) {
          appState.editingHostId = "";
          appState.editHostNameDraft = "";
          appState.revealEditHostLink = false;
        }
        if (wasActive && res.active_host_id === "local") switchDeviceConnection();
        rerender();
        toast("已移除该远程设备");
        await reloadAll(true);
      } catch (e: any) {
        b.disabled = false;
        b.textContent = "移除设备";
        toast(e.message || "移除失败");
      }
    })
  );

  document.getElementById("btn-toggle-add-dev")?.addEventListener("click", () => {
    captureAddDeviceDraft();
    appState.showAddDevicePanel = !appState.showAddDevicePanel;
    if (!appState.showAddDevicePanel) appState.showAddDeviceAdvanced = false;
    rerender();
    if (appState.showAddDevicePanel) {
      window.setTimeout(() => document.getElementById("link-smart-input")?.focus(), 20);
    }
  });
  document.getElementById("btn-cancel-add-dev")?.addEventListener("click", () => {
    appState.showAddDevicePanel = false;
    appState.showAddDeviceAdvanced = false;
    appState.addDeviceDraft = { raw: "", name: "", token: "" };
    rerender();
  });
  document.getElementById("btn-toggle-add-adv")?.addEventListener("click", () => {
    captureAddDeviceDraft();
    appState.showAddDeviceAdvanced = !appState.showAddDeviceAdvanced;
    rerender();
  });
  detail.querySelectorAll<HTMLButtonElement>("[data-cmd-plat]").forEach((b) =>
    b.addEventListener("click", () => {
      captureAddDeviceDraft();
      appState.addDeviceCmdPlatform = b.dataset.cmdPlat === "unix" ? "unix" : "win";
      rerender();
    })
  );
  document.getElementById("btn-copy-install-cmd")?.addEventListener("click", () => {
    navigator.clipboard.writeText(activeInstallCmd);
    toast("已复制安装命令");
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
      if (/^onlywhen:\/\//i.test(raw)) {
        appState.cachedHosts = await localApi("/api/hosts/add", { link_uri: raw, name, activate: true });
        switchDeviceConnection();
      } else if (/^https?:\/\//i.test(raw)) {
        if (raw.replace(/\/+$/, "") === DEFAULT_SERVER) {
          appState.cachedHosts = await localApi("/api/hosts/select", { id: "local" });
          switchDeviceConnection();
        } else {
          appState.cachedHosts = await localApi("/api/hosts/add", {
            name: name || raw,
            direct_url: raw,
            token: tok,
            activate: true,
          });
          switchDeviceConnection(raw, tok);
        }
      } else {
        toast("请粘贴连接码（onlywhen://...）或地址（http://...）");
        return;
      }
      appState.showAddDevicePanel = false;
      appState.showAddDeviceAdvanced = false;
      appState.addDeviceDraft = { raw: "", name: "", token: "" };
      toast("已连接该设备");
      await reloadAll(true);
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
    rerender();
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
  document.getElementById("btn-link-init")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    btn.disabled = true;
    btn.textContent = "生成中…";
    try {
      await generateShareLink(true);
      toast("已重新生成连接码");
    } catch (e: unknown) {
      toast(e instanceof Error ? e.message : "生成失败");
    } finally {
      btn.disabled = false;
      btn.textContent = "重新生成";
    }
  });
  document.getElementById("btn-link-copy")?.addEventListener("click", () => {
    const v =
      (document.getElementById("link-generated-uri") as HTMLInputElement | null)?.value ||
      appState.generatedShareUri;
    if (v) {
      void copyText(v);
      toast("已复制连接码");
    }
  });
}
