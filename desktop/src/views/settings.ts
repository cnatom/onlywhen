/** Settings view (General / Desktop Pet) and coordinator for Cross-Device Link settings. */

import { api, toast } from "../core/api";
import { esc } from "../core/dom";
import { applyTheme, getTheme, setPetVisible } from "../core/platform";
import { appState, type SettingSection, type ThemePref } from "../core/state";
import {
  renderHostMenu as renderHostMenuBase,
  renderLinkSettingsSection,
} from "./settings_hosts";

export function renderHostMenu(): void {
  renderHostMenuBase(updateSettingsSidebar);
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
            <span class="tag ${
              appState.cachedHosts?.active_host_id && appState.cachedHosts.active_host_id !== "local"
                ? link.peer_online === true
                  ? "ok"
                  : ""
                : "ok"
            }">${esc(
              appState.cachedHosts?.active_host_id && appState.cachedHosts.active_host_id !== "local"
                ? link.peer_online === true
                  ? `已连接 · ${appState.cachedHosts.active_host_name || "远程设备"}`
                  : `已离线 · ${appState.cachedHosts.active_host_name || "远程设备"}`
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
      const cb = ev.target as HTMLInputElement;
      const checked = cb.checked;
      cb.disabled = true;
      try {
        await setPetVisible(checked);
        toast(checked ? "已显示桌面气泡" : "已隐藏桌面气泡");
      } catch (e: unknown) {
        cb.checked = !checked;
        toast(e instanceof Error ? e.message : "切换桌面气泡失败");
      } finally {
        cb.disabled = false;
      }
    });
    document.getElementById("set-mode-silent")?.addEventListener("click", () => setPetMode("silent"));
    document.getElementById("set-mode-comp")?.addEventListener("click", () => setPetMode("companion"));
    return;
  }

  renderLinkSettingsSection(detail, link, renderSettingsDetail);
}
