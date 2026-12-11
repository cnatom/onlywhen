/**
 * Onboarding coordinator:
 * 1. First-launch local vs remote modal (`#onboard-overlay`).
 * 2. Proactive in-chat onboarding flow for any empty-config device (local or remote):
 *    - Stage 1: Animated visual demo (multi-source noisy input -> AI secretary [安静 | 实时] -> distilled output / live IM banter).
 *    - Stage 2: Adaptive setup hub (engine readiness check first, then input/output/memory actions).
 *    - Stage 3: In-chat interactive operation cards (engine, inline email inbox/target, IM plugin recommend -> manual install -> inline config UI, memory preferences).
 */

import { api, ApiError, DEFAULT_SERVER, getServerUrl, toast } from "../core/api";
import { engineIcon, esc, withButtonLoading } from "../core/dom";
import { getTheme } from "../core/platform";
import { appState, navigateTab, reloadAll } from "../core/state";
import type { HarnessItem, InputChannel, MarketplacePlugin, OverviewResponse } from "../core/types";
import { updateSettingsSidebar } from "./settings";

let onboardingChecked = false;

export function initOnboarding(): void {
  const dismissOnboarding = () => {
    localStorage.setItem("ow_onboarded", "1");
    const el = document.getElementById("onboard-overlay");
    if (el) el.style.display = "none";
  };

  document.getElementById("ob-btn-close")?.addEventListener("click", dismissOnboarding);
  document.getElementById("ob-btn-local")?.addEventListener("click", dismissOnboarding);
  document.getElementById("ob-btn-remote")?.addEventListener("click", () => {
    dismissOnboarding();
    appState.activeSettingSection = "link";
    appState.showAddDevicePanel = true;
    updateSettingsSidebar();
    navigateTab("settings");
  });
}

export function evaluateOnboardingAfterOverview(overview: OverviewResponse): void {
  if (onboardingChecked) return;
  onboardingChecked = true;
  if (localStorage.getItem("ow_onboarded") === "1") return;
  const hasVeteranData =
    Boolean(overview.link?.paired) ||
    Boolean((overview.memory || "").trim()) ||
    Boolean((overview.decisions || []).length) ||
    getServerUrl() !== DEFAULT_SERVER;
  if (hasVeteranData) {
    localStorage.setItem("ow_onboarded", "1");
    return;
  }
  const el = document.getElementById("onboard-overlay");
  if (el) el.style.display = "flex";
}

/* -------------------------------------------------------------------------- */
/* Proactive In-Chat Onboarding & Interactive Demo                            */
/* -------------------------------------------------------------------------- */

type DemoMode = "silent" | "companion";
type ActiveCard = "none" | "engine" | "email_inbox" | "email_target" | "im_plugins" | "memory";

interface ChatOnboardingState {
  epoch: number;
  deviceKey: string;
  sessionActive: boolean;
  demoMode: DemoMode;
  demoTriedCompanion: boolean;
  showSetupHub: boolean;
  activeCard: ActiveCard;
  imLoading: boolean;
  imError: string;
  selectedPluginId: string;
  completedInboxEmail: string;
  completedTargetEmail: string;
  completedMemory: boolean;
  completedPlugins: string[];
  memoryPresets: string[];
  memoryCustomDraft: string;
  lastRenderSig: string;
}

const MEMORY_PRESET_OPTIONS = [
  "老板和重要客户的邮件第一时间提醒",
  "会议与日程变更需要重点关注",
  "账单、续费与付款截止日不要漏掉",
  "广告促销、周报和验证码保持安静",
];

function currentDeviceKey(): string {
  return String(appState.cachedHosts?.active_host_id || getServerUrl() || "local");
}

function dismissStorageKey(deviceKey: string): string {
  return `ow_chat_ob_done_${deviceKey}`;
}

function createFreshState(): ChatOnboardingState {
  return {
    epoch: appState.deviceEpoch,
    deviceKey: currentDeviceKey(),
    sessionActive: false,
    demoMode: "silent",
    demoTriedCompanion: false,
    showSetupHub: false,
    activeCard: "none",
    imLoading: false,
    imError: "",
    selectedPluginId: "",
    completedInboxEmail: "",
    completedTargetEmail: "",
    completedMemory: false,
    completedPlugins: [],
    memoryPresets: [MEMORY_PRESET_OPTIONS[0], MEMORY_PRESET_OPTIONS[1]],
    memoryCustomDraft: "",
    lastRenderSig: "",
  };
}

let obState: ChatOnboardingState = createFreshState();

function syncDeviceEpoch(): void {
  const key = currentDeviceKey();
  if (obState.epoch !== appState.deviceEpoch || obState.deviceKey !== key) {
    obState = createFreshState();
  }
}

function getActiveEngineInfo(): { ready: boolean; label: string; list: HarnessItem[] } {
  const har = appState.cachedHarnesses;
  const list = har?.harnesses || [];
  const activeName = String(har?.active || "");
  const active = list.find((h) => h.name === activeName);
  const ready = Boolean(
    active &&
      (active.state ? active.state === "ready" : Boolean(active.installed && (active.authenticated || active.works_without_auth)))
  );
  return {
    ready,
    label: active?.label || har?.active_label || activeName || "",
    list,
  };
}

function isDeviceEmptyConfig(): boolean {
  if (!appState.cachedOverview || !appState.cachedOutsData) return false;
  const inputs = appState.cachedOutsData.inputs || [];
  const hasChannelAccount = inputs.some((inp) => (inp.accounts || []).length > 0);
  const hasMemory = Boolean((appState.cachedOverview.memory || "").trim());
  const hasSignals =
    (appState.cachedOverview.loops || []).length > 0 || (appState.cachedOverview.decisions || []).length > 0;
  const hasChat = appState.petMessages.length > 0;
  return !hasChannelAccount && !hasMemory && !hasSignals && !hasChat;
}

export function shouldShowChatOnboarding(): boolean {
  syncDeviceEpoch();
  if (localStorage.getItem(dismissStorageKey(obState.deviceKey)) === "1") {
    return false;
  }
  if (obState.sessionActive) {
    return true;
  }
  if (isDeviceEmptyConfig()) {
    obState.sessionActive = true;
    return true;
  }
  return false;
}

export function dismissChatOnboarding(): void {
  syncDeviceEpoch();
  obState.sessionActive = false;
  obState.lastRenderSig = "";
  localStorage.setItem(dismissStorageKey(obState.deviceKey), "1");
}

function activeDeviceLabel(): string {
  return String(appState.cachedHosts?.active_host_name || "当前设备");
}

function isValidEmail(s: string): boolean {
  return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(s.trim());
}

function getRecommendedImPlugins(): MarketplacePlugin[] {
  const all = appState.marketplaceCache || [];
  const im = all.filter((p) => p.category === "即时通讯" && p.id !== "email");
  if (im.length) return im;
  return all.filter((p) => p.id !== "email");
}

function findInstalledInput(pluginId: string): InputChannel | undefined {
  return (appState.cachedOutsData?.inputs || []).find((x) => x.name === pluginId);
}

function computeRenderSig(): string {
  const eng = getActiveEngineInfo();
  const inputsSig = (appState.cachedOutsData?.inputs || [])
    .map((x) => `${x.name}:${x.enabled ? 1 : 0}:${(x.accounts || []).length}:${x.ui_url || ""}`)
    .join(",");
  const mktSig = (appState.marketplaceCache || []).map((p) => `${p.id}:${p.installed ? 1 : 0}`).join(",");
  return [
    obState.epoch,
    obState.deviceKey,
    obState.demoMode,
    obState.demoTriedCompanion ? 1 : 0,
    obState.showSetupHub ? 1 : 0,
    obState.activeCard,
    obState.imLoading ? 1 : 0,
    obState.imError,
    obState.selectedPluginId,
    obState.completedInboxEmail,
    obState.completedTargetEmail,
    obState.completedMemory ? 1 : 0,
    obState.completedPlugins.join(","),
    obState.memoryPresets.join("|"),
    eng.ready ? `1:${eng.label}` : "0",
    inputsSig,
    mktSig,
  ].join("##");
}

function renderDemoCardHtml(): string {
  const devName = activeDeviceLabel();
  const isCompanion = obState.demoMode === "companion";

  const outputHtml = isCompanion
    ? `
      <div class="ob-demo-out-head">
        <span class="ob-demo-out-title">实时伴聊 · 像电子搭子陪你看消息</span>
        <span class="ob-demo-badge-group"><span class="tag blue">桌面气泡</span></span>
      </div>
      <div class="ob-demo-banter-list">
        <div class="ob-banter-item ob-anim-pop" style="--ob-delay:0.04s">
          <div class="ob-banter-src">💬 产品群 · 老王：「这需求很小，就改下配色和底层架构」</div>
          <div class="ob-banter-pet">🐾 “顺便改下底层架构”——听着就很危险，要先帮你记进风险清单吗？</div>
        </div>
        <div class="ob-banter-item ob-anim-pop" style="--ob-delay:0.22s">
          <div class="ob-banter-src">💬 饭搭子群 · 小林：「今晚 7 点老地方吃火锅去不去？」</div>
          <div class="ob-banter-pet">🐾 你昨晚才说这周要早睡，不过今晚没排日程，去不去？</div>
        </div>
      </div>
      <div class="ob-demo-foot-note">随时可一键切回「安静」，专注时完全不打扰</div>
    `
    : `
      <div class="ob-demo-out-head">
        <span class="ob-demo-out-title">28 条杂乱消息 → 提纯为 2 条重要提醒</span>
        <span class="ob-demo-badge-group">
          <span class="tag ok">桌面气泡</span>
          <span class="tag">提醒邮箱</span>
        </span>
      </div>
      <div class="ob-demo-distilled-list">
        <div class="ob-distilled-item ob-anim-pop" style="--ob-delay:0.05s">
          <span class="ob-dot-live"></span>
          <span class="ob-distilled-txt">客户张总：周四方案评审改期，需今天确认</span>
          <span class="ob-distilled-src">邮件</span>
        </div>
        <div class="ob-distilled-item ob-anim-pop" style="--ob-delay:0.18s">
          <span class="ob-dot-live"></span>
          <span class="ob-distilled-txt">老板在项目群催明天上午交最终稿</span>
          <span class="ob-distilled-src">聊天群</span>
        </div>
      </div>
      <div class="ob-demo-foot-note">其余 26 条促销、群闲聊与早报已静默消化</div>
    `;

  return `
    <div class="msg-row pet">
      <div class="msg-pet-wrap ob-wrap">
        <div class="msg-pet-text">嗨，我是 OnlyWhen（${esc(devName)}）。不管你的消息散落在多少地方，我都帮你先读一遍。点下面开关切着看看：</div>
        <div class="ob-card ob-demo-card">
          <div class="ob-card-head">
            <span class="ob-card-title">✦ 工作方式预览</span>
            <span class="tag">示例演示</span>
          </div>

          <div class="ob-demo-sources">
            <div class="ob-src-row ob-anim-flow" style="--ob-delay:0s">
              <span class="ob-src-ico">📧</span>
              <span class="ob-src-name">邮箱</span>
              <span class="ob-src-noise">双十二满减券 · 周报模板 · <b>客户张总：评审改期</b></span>
            </div>
            <div class="ob-src-row ob-anim-flow" style="--ob-delay:0.12s">
              <span class="ob-src-ico">💬</span>
              <span class="ob-src-name">聊天群</span>
              <span class="ob-src-noise">项目群(23条)：吃啥 / 哈哈 / <b>老板催明天交最终稿</b></span>
            </div>
            <div class="ob-src-row ob-anim-flow" style="--ob-delay:0.24s">
              <span class="ob-src-ico">🌐</span>
              <span class="ob-src-name">订阅</span>
              <span class="ob-src-noise">科技早报 15 篇 · 快递已签收通知</span>
            </div>
          </div>

          <div class="ob-demo-hub">
            <div class="ob-hub-flow">
              <span class="ob-flow-pulse" aria-hidden="true"></span>
              <span class="ob-hub-label">AI 秘书中转处理</span>
            </div>
            <div class="mode-seg ob-demo-seg" role="group" aria-label="演示模式切换">
              <button class="mode-opt ${!isCompanion ? "active" : ""}" id="ob-demo-silent" data-e2e="ob.demo-silent" type="button">安静</button>
              <button class="mode-opt ${isCompanion ? "active" : ""}" id="ob-demo-companion" data-e2e="ob.demo-companion" type="button">实时</button>
            </div>
          </div>

          <div class="ob-demo-output ${isCompanion ? "is-companion" : "is-silent"}">
            ${outputHtml}
          </div>

          <div class="ob-card-foot">
            ${
              !isCompanion && !obState.demoTriedCompanion
                ? `<button class="btn sm primary" id="ob-btn-try-companion" data-e2e="ob.demo-try-companion" type="button">试试「实时」伴聊</button>
                   <button class="btn sm" id="ob-btn-start-setup" data-e2e="ob.start-setup" type="button">直接开始配置</button>`
                : `<button class="btn sm primary" id="ob-btn-start-setup" data-e2e="ob.start-setup" type="button">${obState.showSetupHub ? "继续下方配置" : "开始配置 →"}</button>
                   <button class="btn sm" id="ob-btn-dismiss" data-e2e="ob.dismiss" type="button">稍后再说</button>`
            }
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderSetupHubHtml(): string {
  if (!obState.showSetupHub) return "";
  const eng = getActiveEngineInfo();
  const hasInbox = Boolean(
    obState.completedInboxEmail || (appState.cachedEmailCfg?.email?.inboxes || []).length > 0
  );
  const hasTarget = Boolean(
    obState.completedTargetEmail || (appState.cachedEmailCfg?.email?.targets || []).length > 0
  );
  const hasMem = Boolean(obState.completedMemory || (appState.cachedOverview?.memory || "").trim());
  const installedExtras = (appState.cachedOutsData?.inputs || []).filter((x) => x.name !== "email");
  const doneSteps = (eng.ready ? 1 : 0) + (hasInbox || installedExtras.length > 0 ? 1 : 0) + (hasMem ? 1 : 0);

  const leadText = eng.ready
    ? `AI 引擎已就绪（${eng.label}）。接下来点下面任意一项，直接在对话里就能配好：`
    : `先给这台设备启用一个可用的 AI 引擎，再接入你想监听的消息来源：`;

  return `
    <div class="msg-row pet ob-anim-pop">
      <div class="msg-pet-wrap ob-wrap">
        <div class="msg-pet-text">${esc(leadText)}</div>
        <div class="ob-card ob-hub-card">
          <div class="ob-card-head">
            <span class="ob-card-title">快速起步 · 已就绪 ${doneSteps}/3</span>
            ${eng.ready ? `<span class="tag ok">✓ ${esc(eng.label)}</span>` : `<span class="tag warn">待配置引擎</span>`}
          </div>

          <div class="ob-action-chips">
            ${
              !eng.ready
                ? `<button class="btn sm ${obState.activeCard === "engine" ? "primary" : ""}" id="ob-chip-engine" data-e2e="ob.open-engine" type="button">配置 AI 引擎</button>`
                : ""
            }
            <button class="btn sm ${obState.activeCard === "im_plugins" ? "primary" : ""}" id="ob-chip-im" data-e2e="ob.open-im" type="button">${installedExtras.length ? "✓ 聊天插件" : "接入聊天插件（IM）"}</button>
            <button class="btn sm ${obState.activeCard === "email_inbox" ? "primary" : ""}" id="ob-chip-inbox" data-e2e="ob.open-inbox" type="button">${hasInbox ? "✓ 收件箱" : "接入收件箱"}</button>
            <button class="btn sm ${obState.activeCard === "email_target" ? "primary" : ""}" id="ob-chip-target" data-e2e="ob.open-target" type="button">${hasTarget ? "✓ 提醒邮箱" : "设置提醒邮箱"}</button>
            <button class="btn sm ${obState.activeCard === "memory" ? "primary" : ""}" id="ob-chip-memory" data-e2e="ob.open-memory" type="button">${hasMem ? "✓ 关注重点" : "设置关注重点"}</button>
          </div>

          ${
            obState.completedInboxEmail || obState.completedTargetEmail || obState.completedMemory || obState.completedPlugins.length
              ? `<div class="ob-done-badges">
                  ${obState.completedInboxEmail ? `<span class="tag ok">✓ 收件箱 ${esc(obState.completedInboxEmail)}</span>` : ""}
                  ${obState.completedTargetEmail ? `<span class="tag ok">✓ 提醒邮箱 ${esc(obState.completedTargetEmail)}</span>` : ""}
                  ${obState.completedPlugins.map((nm) => `<span class="tag ok">✓ 已安装 ${esc(nm)}</span>`).join("")}
                  ${obState.completedMemory ? `<span class="tag ok">✓ 已保存长期记忆</span>` : ""}
                </div>`
              : ""
          }

          <div class="ob-card-foot">
            <button class="btn sm" id="ob-btn-finish" data-e2e="ob.dismiss" type="button">${doneSteps >= 2 ? "完成引导" : "稍后再说"}</button>
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderActiveOperationCardHtml(): string {
  if (!obState.showSetupHub || obState.activeCard === "none") return "";

  if (obState.activeCard === "engine") {
    const eng = getActiveEngineInfo();
    const rows = eng.list.length
      ? eng.list
          .map((h) => {
            const ready = h.state ? h.state === "ready" : Boolean(h.installed && (h.authenticated || h.works_without_auth));
            const status = ready ? "已就绪" : h.installed ? "待登录" : "未安装";
            const actionBtn = ready
              ? `<button class="btn sm primary" data-ob-use-eng="${esc(h.name)}" type="button">启用</button>`
              : h.installed
              ? `<button class="btn sm" data-ob-goto-eng="${esc(h.name)}" type="button">去登录</button>`
              : h.can_install
              ? `<button class="btn sm primary" data-ob-inst-eng="${esc(h.name)}" type="button">安装</button>`
              : `<button class="btn sm" data-ob-goto-eng="${esc(h.name)}" type="button">查看</button>`;
            return `<div class="ob-row">
              <div class="ob-row-left">
                <span class="chat-eng-ico">${engineIcon(h.name)}</span>
                <div>
                  <div class="ob-row-name">${esc(h.label)}</div>
                  <div class="ob-row-desc">${esc(h.tagline || status)}</div>
                </div>
              </div>
              <div class="ob-row-right">
                <span class="tag ${ready ? "ok" : ""}">${esc(status)}</span>
                ${actionBtn}
              </div>
            </div>`;
          })
          .join("")
      : `<div class="ob-row-desc">未检测到本地引擎，可前往「引擎」页面安装。</div>`;

    return `
      <div class="msg-row pet ob-anim-pop">
        <div class="msg-pet-wrap ob-wrap">
          <div class="ob-card">
            <div class="ob-card-head">
              <span class="ob-card-title">选择或启用 AI 引擎</span>
              <button class="btn sm" data-ob-close-card type="button">收起</button>
            </div>
            <div class="ob-list">${rows}</div>
          </div>
        </div>
      </div>
    `;
  }

  if (obState.activeCard === "email_inbox") {
    return `
      <div class="msg-row pet ob-anim-pop">
        <div class="msg-pet-wrap ob-wrap">
          <div class="ob-card">
            <div class="ob-card-head">
              <span class="ob-card-title">接入收件箱（监听重要邮件）</span>
              <button class="btn sm" data-ob-close-card type="button">收起</button>
            </div>
            <form class="ob-form" id="ob-inbox-form" novalidate>
              <div class="form-row-2">
                <div>
                  <label class="field-lbl" for="ob-em-addr">邮箱地址</label>
                  <input class="field-in" id="ob-em-addr" name="email" type="email" placeholder="you@example.com" autocomplete="username" required>
                </div>
                <div>
                  <label class="field-lbl" for="ob-em-pass">密码或授权码</label>
                  <input class="field-in" id="ob-em-pass" name="password" type="password" placeholder="仅安全保存，不写入聊天记录" autocomplete="current-password" required>
                </div>
              </div>
              <details id="ob-em-adv" class="ob-adv">
                <summary>高级设置（自动识别服务器，通常无需填写）</summary>
                <div class="form-row-2" style="margin-top:8px;">
                  <div>
                    <label class="field-lbl" for="ob-em-host">收件服务器</label>
                    <input class="field-in" id="ob-em-host" placeholder="imap.example.com" autocomplete="off">
                  </div>
                  <div>
                    <label class="field-lbl" for="ob-em-port">端口</label>
                    <input class="field-in" id="ob-em-port" type="number" min="1" max="65535" value="993">
                  </div>
                </div>
              </details>
              <div class="probe-out" id="ob-em-probe" role="status"></div>
              <div class="ob-card-foot">
                <button class="btn sm primary" id="ob-btn-inbox-submit" data-e2e="ob.inbox-submit" type="submit">验证并添加</button>
              </div>
            </form>
          </div>
        </div>
      </div>
    `;
  }

  if (obState.activeCard === "email_target") {
    return `
      <div class="msg-row pet ob-anim-pop">
        <div class="msg-pet-wrap ob-wrap">
          <div class="ob-card">
            <div class="ob-card-head">
              <span class="ob-card-title">设置提醒邮箱（有大事发给我）</span>
              <button class="btn sm" data-ob-close-card type="button">收起</button>
            </div>
            <form class="ob-form" id="ob-target-form" novalidate>
              <div class="form-row-2">
                <div>
                  <label class="field-lbl" for="ob-tg-email">接收邮箱地址</label>
                  <input class="field-in" id="ob-tg-email" type="email" placeholder="me@icloud.com" autocomplete="off" required>
                </div>
                <div>
                  <label class="field-lbl" for="ob-tg-freq">发送频率</label>
                  <select class="field-in" id="ob-tg-freq">
                    <option value="urgent">仅紧急事项实时发</option>
                    <option value="digest">每日汇总发一封</option>
                    <option value="all">全部重要事项</option>
                  </select>
                </div>
              </div>
              <div class="probe-out" id="ob-tg-probe" role="status"></div>
              <div class="ob-card-foot">
                <button class="btn sm primary" id="ob-btn-target-submit" data-e2e="ob.target-submit" type="submit">保存提醒邮箱</button>
              </div>
            </form>
          </div>
        </div>
      </div>
    `;
  }

  if (obState.activeCard === "im_plugins") {
    const imList = getRecommendedImPlugins();
    const selected = imList.find((p) => p.id === obState.selectedPluginId) || null;
    const installedInput = selected ? findInstalledInput(selected.id) : undefined;
    const isInstalled = Boolean(selected && (selected.installed || installedInput));

    let bodyHtml = "";
    if (obState.imLoading) {
      bodyHtml = `<div class="ob-row-desc">正在加载推荐的即时通讯插件…</div>`;
    } else if (obState.imError) {
      bodyHtml = `<div class="probe-out err">${esc(obState.imError)}</div>`;
    } else if (!imList.length) {
      bodyHtml = `<div class="ob-row-desc">当前插件目录暂无可选的即时通讯插件。</div>`;
    } else {
      const pickerHtml = imList
        .map((p) => {
          const picked = obState.selectedPluginId === p.id;
          const inst = Boolean(p.installed || findInstalledInput(p.id));
          return `<div class="ob-plugin-opt ${picked ? "selected" : ""}">
            <div class="ob-row-left">
              <div>
                <div class="ob-row-name">${esc(p.name)} ${inst ? `<span class="tag ok">已安装</span>` : `<span class="tag">推荐</span>`}</div>
                <div class="ob-row-desc">${esc(p.tagline)}</div>
              </div>
            </div>
            <button class="btn sm ${picked ? "primary" : ""}" data-ob-pick-plugin="${esc(p.id)}" data-e2e="ob.im-select" type="button">${picked ? "已选择" : "选择"}</button>
          </div>`;
        })
        .join("");

      let detailHtml = "";
      if (selected && !isInstalled) {
        detailHtml = `
          <div class="ob-plugin-stage ob-anim-pop">
            <div class="ob-stage-title">第 2 步：手动安装「${esc(selected.name)}」</div>
            <div class="ob-row-desc">${esc(selected.description || selected.tagline)}</div>
            <div class="ob-stage-privacy">${esc(selected.privacy || "数据仅在你的个人设备间处理。")}</div>
            <div class="ob-card-foot" style="margin-top:8px;">
              <button class="btn sm primary" id="ob-btn-install-plugin" data-e2e="ob.im-install" type="button">安装「${esc(selected.name)}」</button>
            </div>
          </div>
        `;
      } else if (selected && isInstalled) {
        if (installedInput?.has_ui && installedInput.ui_url) {
          const src = `${getServerUrl()}${installedInput.ui_url}?theme=${encodeURIComponent(getTheme())}`;
          detailHtml = `
            <div class="ob-plugin-stage ob-anim-pop">
              <div class="ob-stage-title">✓ 已安装「${esc(selected.name)}」· 直接在下方完成配置</div>
              <iframe class="ob-plugin-frame" src="${esc(src)}" title="${esc(selected.name)} 配置"></iframe>
            </div>
          `;
        } else {
          detailHtml = `
            <div class="ob-plugin-stage ob-anim-pop">
              <div class="ob-stage-title">✓ 已安装「${esc(selected.name)}」</div>
              <div class="ob-row" style="margin-top:6px;">
                <div class="ob-row-left">
                  <div>
                    <div class="ob-row-name">启用 ${esc(selected.name)} 通道</div>
                    <div class="ob-row-desc">事件接入地址：${esc(getServerUrl())}/api/events/ingest</div>
                  </div>
                </div>
                <label class="sw">
                  <input type="checkbox" id="ob-generic-plug-sw" ${installedInput?.enabled ? "checked" : ""}>
                  <span class="sw-track"></span>
                </label>
              </div>
            </div>
          `;
        }
      }

      bodyHtml = `<div class="ob-list">${pickerHtml}</div>${detailHtml}`;
    }

    return `
      <div class="msg-row pet ob-anim-pop">
        <div class="msg-pet-wrap ob-wrap">
          <div class="ob-card">
            <div class="ob-card-head">
              <span class="ob-card-title">推荐聊天插件（接入后可体验实时伴聊）</span>
              <button class="btn sm" data-ob-close-card type="button">收起</button>
            </div>
            ${bodyHtml}
          </div>
        </div>
      </div>
    `;
  }

  if (obState.activeCard === "memory") {
    const chipsHtml = MEMORY_PRESET_OPTIONS.map((opt, idx) => {
      const active = obState.memoryPresets.includes(opt);
      return `<button class="btn sm ${active ? "primary" : ""}" data-ob-mem-idx="${idx}" data-e2e="ob.memory-chip" type="button">${active ? "✓ " : ""}${esc(opt)}</button>`;
    }).join("");

    return `
      <div class="msg-row pet ob-anim-pop">
        <div class="msg-pet-wrap ob-wrap">
          <div class="ob-card">
            <div class="ob-card-head">
              <span class="ob-card-title">告诉我你的关注重点（写入长期记忆）</span>
              <button class="btn sm" data-ob-close-card type="button">收起</button>
            </div>
            <div class="ob-mem-chips">${chipsHtml}</div>
            <div style="margin-top:10px;">
              <input class="field-in" id="ob-mem-custom" type="text" placeholder="补充一句你最怕漏掉的事（可选）" value="${esc(obState.memoryCustomDraft)}">
            </div>
            <div class="ob-card-foot">
              <button class="btn sm primary" id="ob-btn-mem-submit" data-e2e="ob.memory-submit" type="button">保存到长期记忆</button>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  return "";
}

async function ensureMarketplaceLoaded(container: HTMLElement, onDismiss?: () => void): Promise<void> {
  if (appState.marketplaceCache || obState.imLoading) return;
  obState.imLoading = true;
  obState.imError = "";
  const epoch = appState.deviceEpoch;
  renderChatOnboarding(container, true, onDismiss);
  try {
    const res = await api<{ ok: boolean; plugins?: MarketplacePlugin[] }>("/api/plugins/marketplace");
    if (epoch !== appState.deviceEpoch) return;
    appState.marketplaceCache = res.plugins || [];
  } catch (e: unknown) {
    if (epoch !== appState.deviceEpoch) return;
    obState.imError = e instanceof Error ? e.message : "加载插件目录失败";
  } finally {
    if (epoch === appState.deviceEpoch) {
      obState.imLoading = false;
      renderChatOnboarding(container, true, onDismiss);
    }
  }
}

export function renderChatOnboarding(
  container: HTMLElement,
  force = false,
  onDismiss?: () => void
): void {
  if (!shouldShowChatOnboarding()) {
    if (container.innerHTML) {
      container.innerHTML = "";
      obState.lastRenderSig = "";
    }
    return;
  }

  // Never blow away an actively focused inline input or mounted plugin iframe during 15s polling.
  if (!force) {
    const activeEl = document.activeElement;
    if (activeEl && container.contains(activeEl) && ["INPUT", "TEXTAREA", "SELECT"].includes(activeEl.tagName)) {
      return;
    }
    const sig = computeRenderSig();
    if (sig === obState.lastRenderSig) return;
  }

  obState.lastRenderSig = computeRenderSig();
  container.innerHTML = `${renderDemoCardHtml()}${renderSetupHubHtml()}${renderActiveOperationCardHtml()}`;

  const rerender = () => {
    renderChatOnboarding(container, true, onDismiss);
    const sc = document.getElementById("chat-scroll");
    if (sc) sc.scrollTop = sc.scrollHeight;
  };

  document.getElementById("ob-demo-silent")?.addEventListener("click", () => {
    if (obState.demoMode === "silent") return;
    obState.demoMode = "silent";
    rerender();
  });

  document.getElementById("ob-demo-companion")?.addEventListener("click", () => {
    obState.demoMode = "companion";
    obState.demoTriedCompanion = true;
    rerender();
  });

  document.getElementById("ob-btn-try-companion")?.addEventListener("click", () => {
    obState.demoMode = "companion";
    obState.demoTriedCompanion = true;
    rerender();
  });

  document.getElementById("ob-btn-start-setup")?.addEventListener("click", () => {
    obState.showSetupHub = true;
    const eng = getActiveEngineInfo();
    if (!eng.ready) {
      obState.activeCard = "engine";
    }
    rerender();
  });

  const handleDismiss = () => {
    dismissChatOnboarding();
    container.innerHTML = "";
    onDismiss?.();
  };
  document.getElementById("ob-btn-dismiss")?.addEventListener("click", handleDismiss);
  document.getElementById("ob-btn-finish")?.addEventListener("click", handleDismiss);

  document.getElementById("ob-chip-engine")?.addEventListener("click", () => {
    obState.activeCard = obState.activeCard === "engine" ? "none" : "engine";
    rerender();
  });

  document.getElementById("ob-chip-inbox")?.addEventListener("click", () => {
    obState.activeCard = obState.activeCard === "email_inbox" ? "none" : "email_inbox";
    rerender();
  });

  document.getElementById("ob-chip-target")?.addEventListener("click", () => {
    obState.activeCard = obState.activeCard === "email_target" ? "none" : "email_target";
    rerender();
  });

  document.getElementById("ob-chip-im")?.addEventListener("click", () => {
    if (obState.activeCard === "im_plugins") {
      obState.activeCard = "none";
      rerender();
      return;
    }
    obState.activeCard = "im_plugins";
    rerender();
    void ensureMarketplaceLoaded(container, onDismiss);
  });

  document.getElementById("ob-chip-memory")?.addEventListener("click", () => {
    obState.activeCard = obState.activeCard === "memory" ? "none" : "memory";
    rerender();
  });

  container.querySelectorAll<HTMLButtonElement>("[data-ob-close-card]").forEach((btn) =>
    btn.addEventListener("click", () => {
      obState.activeCard = "none";
      rerender();
    })
  );

  // Engine actions
  container.querySelectorAll<HTMLButtonElement>("[data-ob-use-eng]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const provider = btn.dataset.obUseEng || "";
      if (!provider) return;
      try {
        await withButtonLoading(btn, "启用中…", async () => {
          const res = await api<{ ok: boolean; harnesses_snapshot?: any }>("/api/harnesses/use", { provider });
          if (res.harnesses_snapshot) appState.cachedHarnesses = res.harnesses_snapshot;
          obState.activeCard = "none";
          toast("已启用 AI 引擎");
          await reloadAll();
          rerender();
        });
      } catch (e: unknown) {
        toast(e instanceof Error ? e.message : "启用失败");
      }
    })
  );

  container.querySelectorAll<HTMLButtonElement>("[data-ob-inst-eng]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const name = btn.dataset.obInstEng || "";
      if (!name) return;
      try {
        await withButtonLoading(btn, "安装中…", async () => {
          await api("/api/harnesses/install", { name });
          toast("安装请求已提交，请在引擎页完成登录");
          await reloadAll();
          rerender();
        });
      } catch (e: unknown) {
        toast(e instanceof Error ? e.message : "安装失败");
      }
    })
  );

  container.querySelectorAll<HTMLButtonElement>("[data-ob-goto-eng]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const name = btn.dataset.obGotoEng || "";
      if (name) appState.activeEngineId = name;
      navigateTab("brain");
    })
  );

  // Inline Email Inbox form
  const inboxForm = document.getElementById("ob-inbox-form") as HTMLFormElement | null;
  inboxForm?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const submitBtn = document.getElementById("ob-btn-inbox-submit") as HTMLButtonElement | null;
    if (!submitBtn || submitBtn.disabled) return;
    const addrIn = document.getElementById("ob-em-addr") as HTMLInputElement;
    const passIn = document.getElementById("ob-em-pass") as HTMLInputElement;
    const hostIn = document.getElementById("ob-em-host") as HTMLInputElement;
    const portIn = document.getElementById("ob-em-port") as HTMLInputElement;
    const advEl = document.getElementById("ob-em-adv") as HTMLDetailsElement;
    const probe = document.getElementById("ob-em-probe")!;

    const email = addrIn.value.trim();
    if (!isValidEmail(email)) {
      probe.className = "probe-out err";
      probe.textContent = "请填写有效的邮箱地址";
      addrIn.focus();
      return;
    }
    if (!passIn.value) {
      probe.className = "probe-out err";
      probe.textContent = "请填写邮箱密码或授权码";
      passIn.focus();
      return;
    }
    const manual = Boolean(hostIn.value.trim());
    const payload = {
      email,
      password: passIn.value,
      ...(manual ? { manual: true, imap_host: hostIn.value.trim(), imap_port: Number(portIn.value) || 993, imap_security: "tls" } : {}),
    };
    probe.className = "probe-out";
    probe.textContent = manual ? "正在验证邮箱连接…" : "正在查找邮箱设置并验证登录…";
    try {
      await withButtonLoading(submitBtn, "验证中…", async () => {
        await api("/api/channels/email/inboxes/add", payload);
        passIn.value = "";
        obState.completedInboxEmail = email;
        obState.activeCard = "none";
        appState.cachedEmailCfg = null;
        toast(`已接入收件箱 ${email}`);
        await reloadAll();
        rerender();
      });
    } catch (e: unknown) {
      if (e instanceof ApiError && ["no_config", "connection", "authentication", "unsupported_auth"].includes(e.code || "")) {
        advEl.open = true;
      }
      probe.className = "probe-out err";
      probe.textContent = e instanceof Error ? e.message : "验证失败，请检查授权码后重试";
    }
  });

  // Inline Email Target form
  const targetForm = document.getElementById("ob-target-form") as HTMLFormElement | null;
  targetForm?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const submitBtn = document.getElementById("ob-btn-target-submit") as HTMLButtonElement | null;
    if (!submitBtn || submitBtn.disabled) return;
    const emailIn = document.getElementById("ob-tg-email") as HTMLInputElement;
    const freqIn = document.getElementById("ob-tg-freq") as HTMLSelectElement;
    const probe = document.getElementById("ob-tg-probe")!;
    const email = emailIn.value.trim();
    if (!isValidEmail(email)) {
      probe.className = "probe-out err";
      probe.textContent = "请填写有效的接收邮箱地址";
      emailIn.focus();
      return;
    }
    probe.textContent = "";
    try {
      await withButtonLoading(submitBtn, "保存中…", async () => {
        await api("/api/channels/email/targets/save", {
          label: email.split("@")[0] || email,
          email,
          frequency: freqIn.value,
          include_actions: true,
        });
        obState.completedTargetEmail = email;
        obState.activeCard = "none";
        appState.cachedEmailCfg = null;
        toast(`已设置提醒邮箱 ${email}`);
        await reloadAll();
        rerender();
      });
    } catch (e: unknown) {
      probe.className = "probe-out err";
      probe.textContent = e instanceof Error ? e.message : "保存失败，请稍后重试";
    }
  });

  // IM Plugin selection -> manual install -> inline config UI
  container.querySelectorAll<HTMLButtonElement>("[data-ob-pick-plugin]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const pid = btn.dataset.obPickPlugin || "";
      obState.selectedPluginId = obState.selectedPluginId === pid ? "" : pid;
      rerender();
    })
  );

  document.getElementById("ob-btn-install-plugin")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const selected = getRecommendedImPlugins().find((p) => p.id === obState.selectedPluginId);
    if (!selected) return;
    try {
      await withButtonLoading(btn, "安装中…", async () => {
        const res = await api<{ ok: boolean; message?: string }>("/api/plugins/marketplace/install", { id: selected.id });
        selected.installed = true;
        if (!obState.completedPlugins.includes(selected.name)) {
          obState.completedPlugins.push(selected.name);
        }
        toast(res.message || `已安装「${selected.name}」`);
        appState.marketplaceCache = null;
        await reloadAll();
        await ensureMarketplaceLoaded(container);
        rerender();
      });
    } catch (e: unknown) {
      toast(e instanceof Error ? e.message : "安装失败");
    }
  });

  document.getElementById("ob-generic-plug-sw")?.addEventListener("change", async (ev) => {
    const cb = ev.target as HTMLInputElement;
    const pid = obState.selectedPluginId;
    if (!pid) return;
    const target = cb.checked;
    cb.disabled = true;
    try {
      await api("/api/inputs/toggle", { name: pid, enabled: target });
      toast(target ? "已启用通道" : "已暂停通道");
      await reloadAll();
    } catch (e: unknown) {
      cb.checked = !target;
      toast(e instanceof Error ? e.message : "切换失败");
    } finally {
      cb.disabled = false;
    }
  });

  // Memory preferences card
  container.querySelectorAll<HTMLButtonElement>("[data-ob-mem-idx]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.obMemIdx);
      const val = MEMORY_PRESET_OPTIONS[idx];
      if (!val) return;
      const customEl = document.getElementById("ob-mem-custom") as HTMLInputElement | null;
      if (customEl) obState.memoryCustomDraft = customEl.value;
      if (obState.memoryPresets.includes(val)) {
        obState.memoryPresets = obState.memoryPresets.filter((x) => x !== val);
      } else {
        obState.memoryPresets.push(val);
      }
      rerender();
    })
  );

  document.getElementById("ob-btn-mem-submit")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const customEl = document.getElementById("ob-mem-custom") as HTMLInputElement | null;
    const custom = (customEl?.value || "").trim();
    const lines = [...obState.memoryPresets];
    if (custom) lines.push(custom);
    if (!lines.length) {
      toast("请至少选择或输入一条关注重点");
      return;
    }
    const content = `## 关注重点\n${lines.map((l) => `- ${l}`).join("\n")}\n`;
    try {
      await withButtonLoading(btn, "保存中…", async () => {
        await api("/api/memory", { content });
        obState.completedMemory = true;
        obState.memoryCustomDraft = "";
        obState.activeCard = "none";
        toast("已保存到长期记忆");
        await reloadAll();
        rerender();
      });
    } catch (e: unknown) {
      toast(e instanceof Error ? e.message : "保存失败");
    }
  });
}
