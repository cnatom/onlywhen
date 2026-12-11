/** OnlyWhen Desktop Console entry point and top-level view coordinator. */

import { listen } from "@tauri-apps/api/event";
import { api, clearToast, DEFAULT_SERVER, getServerUrl, localApi, toast } from "./core/api";
import { initDesktopChrome, resizeWebPetOverlay } from "./core/platform";
import { scheduleBackgroundUpdateCheck } from "./core/updater";
import {
  appState,
  registerCoordinator,
  type FeedNav,
  type SettingSection,
} from "./core/state";
import type { HarnessesResponse, HostsPayload, OutputsResponse, OverviewResponse, PetMetaResponse } from "./core/types";
import { renderChannelsView } from "./views/channels";
import { renderEnginesView } from "./views/engines";
import { renderFeed } from "./views/feed";
import { evaluateOnboardingAfterOverview, initOnboarding } from "./views/onboarding";
import { connectPetChatStream } from "./views/pet_chat";
import {
  applyPeerOnlineState,
  initSettingsBindings,
  renderHostMenu,
  renderSettingsDetail,
  setPetMode,
  updateSettingsSidebar,
} from "./views/settings";

const stageEl = document.getElementById("main-stage")!;
const settingsBtn = document.getElementById("btn-settings")!;
const hostMenuEl = document.getElementById("host-menu")!;
const connChipEl = document.getElementById("conn-chip")!;
const modeSilent = document.getElementById("mode-silent")!;
const modeComp = document.getElementById("mode-companion")!;

function switchView(tab: string): void {
  clearToast();
  appState.currentTab = tab;
  document.querySelectorAll<HTMLButtonElement>(".tab-pill").forEach((b) =>
    b.classList.toggle("active", b.dataset.tab === tab)
  );
  settingsBtn.classList.toggle("active", tab === "settings");
  document.querySelectorAll<HTMLElement>(".pane").forEach((p) =>
    p.classList.toggle("active", p.id === `pane-${tab}`)
  );
  stageEl.classList.toggle(
    "split-mode",
    tab === "feed" || tab === "switches" || tab === "brain" || tab === "settings"
  );
  if (tab === "settings") {
    updateSettingsSidebar();
    renderSettingsDetail();
  }
  if (tab === "switches" && appState.cachedOutsData) renderChannelsView(appState.cachedOutsData);
  if (tab === "brain" && appState.cachedHarnesses) renderEnginesView(appState.cachedHarnesses);
  if (tab === "feed" && appState.cachedOverview) renderFeed(appState.cachedOverview);
}

let loadAllInFlight: Promise<void> | null = null;
let loadAllRetryTimer: number | null = null;

async function loadAll(force = true): Promise<void> {
  if (loadAllInFlight && !force) {
    return loadAllInFlight;
  }
  const epoch = appState.deviceEpoch;
  let run: Promise<void> | undefined;
  run = (async () => {
    const dot = document.getElementById("conn-dot")!;
    const lbl = document.getElementById("conn-label")!;
    const isRemote = getServerUrl() !== DEFAULT_SERVER;
    const hadHosts = Boolean(appState.cachedHosts);
    const localHosts = localApi<HostsPayload>("/api/hosts")
      .then((hosts) => {
        if (epoch === appState.deviceEpoch) appState.cachedHosts = hosts;
      })
      .catch(() => {});

    try {
      const [overview, outsData, harData, petMeta] = await Promise.all([
        api<OverviewResponse>("/api/overview"),
        api<OutputsResponse>("/api/outputs"),
        api<HarnessesResponse>("/api/harnesses"),
        api<PetMetaResponse>("/api/pet/pets"),
        localHosts,
      ]);
      if (epoch !== appState.deviceEpoch) return;

      if (loadAllRetryTimer) {
        window.clearTimeout(loadAllRetryTimer);
        loadAllRetryTimer = null;
      }

      appState.cachedOverview = overview;
      if (!isRemote && !appState.cachedHosts && overview.hosts) appState.cachedHosts = overview.hosts;
      appState.cachedOutsData = outsData;
      appState.cachedHarnesses = harData;
      const link = overview.link || {};
      const isRelayCompanion = Boolean(link.paired && link.role === "companion");
      const peerOffline = isRelayCompanion && link.peer_online !== true;
      dot.classList.toggle("ok", !peerOffline);
      evaluateOnboardingAfterOverview(overview);

      if (appState.cachedHosts?.active_host_name) {
        lbl.textContent = peerOffline
          ? `${appState.cachedHosts.active_host_name}（离线）`
          : appState.cachedHosts.active_host_name;
      } else if (isRelayCompanion || isRemote) {
        lbl.textContent = peerOffline ? "远程设备（离线）" : "远程设备";
      } else {
        lbl.textContent = "本机";
      }

      appState.cachedPetMode = petMeta.mode === "companion" ? "companion" : "silent";
      modeSilent.classList.toggle("active", appState.cachedPetMode === "silent");
      modeComp.classList.toggle("active", appState.cachedPetMode === "companion");

      renderFeed(overview);

      const activeEl = document.activeElement;
      const isTypingInForm = Boolean(
        activeEl && (activeEl.tagName === "INPUT" || activeEl.tagName === "TEXTAREA" || activeEl.tagName === "SELECT")
      );
      const paneBusy = (id: string) =>
        Boolean(document.getElementById(id)?.querySelector("button:disabled, input:disabled"));

      const hasOpenEmailForm = () => {
        const f1 = document.getElementById("inbox-add-form");
        const f2 = document.getElementById("target-add-form");
        return Boolean((f1 && f1.style.display !== "none") || (f2 && f2.style.display !== "none"));
      };

      if (
        force ||
        !(
          appState.currentTab === "switches" &&
          (paneBusy("pane-switches") ||
            hasOpenEmailForm() ||
            (isTypingInForm && document.getElementById("pane-switches")?.contains(activeEl)))
        )
      ) {
        renderChannelsView(outsData);
      }
      if (
        force ||
        !(
          appState.currentTab === "brain" &&
          (paneBusy("pane-brain") || (isTypingInForm && document.getElementById("pane-brain")?.contains(activeEl)))
        )
      ) {
        renderEnginesView(harData);
      }
      if (
        appState.currentTab === "settings" &&
        (force ||
          !(paneBusy("pane-settings") || (isTypingInForm && document.getElementById("pane-settings")?.contains(activeEl))))
      ) {
        renderSettingsDetail();
      }

      // Memory editor sync: never overwrite dirty unsaved edits
      const memStr = overview.memory || "";
      const memEl = document.getElementById("mem-text") as HTMLTextAreaElement;
      const saveMemBtn = document.getElementById("btn-save-mem") as HTMLButtonElement | null;
      const isMemoryClean = memEl.value === appState.savedMemorySnapshot;
      appState.savedMemorySnapshot = memStr;
      if (document.activeElement !== memEl && isMemoryClean) {
        memEl.value = memStr;
        if (saveMemBtn) saveMemBtn.disabled = true;
      } else if (saveMemBtn) {
        saveMemBtn.disabled = memEl.value === appState.savedMemorySnapshot;
      }
      document.getElementById("mem-chars")!.textContent = String(memEl.value.length);
    } catch {
      await localHosts;
      if (epoch !== appState.deviceEpoch) return;
      dot.classList.remove("ok");
      lbl.textContent = isRemote ? "离线" : "启动中";
      if (!hadHosts && appState.cachedHosts && appState.currentTab === "settings" && appState.activeSettingSection === "link") {
        renderSettingsDetail();
      }
      if (!loadAllRetryTimer) {
        loadAllRetryTimer = window.setTimeout(() => {
          loadAllRetryTimer = null;
          loadAll(false).catch(() => {});
        }, 1200);
      }
    } finally {
      if (loadAllInFlight === run) loadAllInFlight = null;
    }
  })();

  loadAllInFlight = run;
  return run;
}

// Register coordinator hooks before initializing views
registerCoordinator({ loadAll, switchView, onPeerOnlineChange: applyPeerOnlineState });
initDesktopChrome();
initSettingsBindings();
initOnboarding();

let lastPeerProbeAt = 0;
let peerProbeInFlight = false;
function probeActiveRemotePeer(): void {
  const link = appState.cachedOverview?.link;
  if (!link?.paired || link.role !== "companion") return;
  const now = Date.now();
  if (peerProbeInFlight || now - lastPeerProbeAt < 4000) return;
  lastPeerProbeAt = now;
  peerProbeInFlight = true;
  const epoch = appState.deviceEpoch;
  localApi<{ peer_online?: boolean }>("/api/hosts/probe", {})
    .then((res) => {
      if (epoch === appState.deviceEpoch && typeof res.peer_online === "boolean") {
        applyPeerOnlineState(res.peer_online);
      }
    })
    .catch(() => {})
    .finally(() => {
      peerProbeInFlight = false;
    });
}
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") probeActiveRemotePeer();
});
window.addEventListener("focus", () => probeActiveRemotePeer());

// Topbar navigation bindings
document.querySelectorAll<HTMLButtonElement>(".tab-pill").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.tab!));
});
settingsBtn.addEventListener("click", () => switchView("settings"));
document.getElementById("btn-update-pill")?.addEventListener("click", () => {
  appState.activeSettingSection = "general";
  switchView("settings");
});
scheduleBackgroundUpdateCheck();

connChipEl.addEventListener("click", (e) => {
  e.stopPropagation();
  renderHostMenu();
  hostMenuEl.classList.toggle("open");
});
document.addEventListener("click", (e) => {
  if (!(e.target as HTMLElement)?.closest(".host-switcher-wrap")) {
    hostMenuEl.classList.remove("open");
  }
});

document.querySelectorAll<HTMLButtonElement>("[data-feed-nav]").forEach((btn) => {
  btn.addEventListener("click", () => {
    appState.activeFeedNav = (btn.dataset.feedNav as FeedNav) || "chat";
    document.querySelectorAll("[data-feed-nav]").forEach((b) => b.classList.toggle("active", b === btn));
    if (appState.cachedOverview) renderFeed(appState.cachedOverview);
  });
});

modeSilent.addEventListener("click", () => setPetMode("silent"));
modeComp.addEventListener("click", () => setPetMode("companion"));

// Memory editor bindings
document.getElementById("mem-text")?.addEventListener("input", () => {
  const memEl = document.getElementById("mem-text") as HTMLTextAreaElement;
  const saveMemBtn = document.getElementById("btn-save-mem") as HTMLButtonElement | null;
  document.getElementById("mem-chars")!.textContent = String(memEl.value.length);
  if (saveMemBtn) saveMemBtn.disabled = memEl.value === appState.savedMemorySnapshot;
});

document.getElementById("btn-save-mem")!.addEventListener("click", async (ev) => {
  const btn = ev.currentTarget as HTMLButtonElement;
  const content = (document.getElementById("mem-text") as HTMLTextAreaElement).value;
  btn.disabled = true;
  btn.textContent = "保存中…";
  try {
    await api("/api/memory", { content });
    appState.savedMemorySnapshot = content;
    toast("已保存");
    await loadAll();
  } catch (e: any) {
    toast(e.message);
    btn.disabled = false;
  } finally {
    btn.textContent = "保存修改";
  }
});

// Cross-iframe messaging (plugin iframes & in-page web pet) with origin/source validation
window.addEventListener("message", (ev) => {
  const allowedOrigins = new Set([window.location.origin, getServerUrl(), DEFAULT_SERVER]);
  if (ev.origin && !allowedOrigins.has(ev.origin)) return;
  const pluginFrame = document.querySelector<HTMLIFrameElement>(".md-plugin-frame");
  const petFrame = document.getElementById("web-pet-overlay") as HTMLIFrameElement | null;
  if (ev.source && ev.source !== window && ev.source !== pluginFrame?.contentWindow && ev.source !== petFrame?.contentWindow) {
    return;
  }
  const data = ev.data;
  if (!data || typeof data !== "object") return;
  if (data.type === "onlywhen:toast") {
    if (data.message) toast(String(data.message));
    if (data.refresh) {
      appState.marketplaceCache = null;
      loadAll(true);
    }
  } else if (data.type === "onlywhen:pet-size") {
    resizeWebPetOverlay(Boolean(data.expanded));
  } else if (data.type === "onlywhen:open-chat") {
    appState.activeFeedNav = "chat";
    switchView("feed");
  }
});

// Native Tauri pet context menu events
listen<any>("main-navigate", (ev) => {
  const p = ev.payload || {};
  if (p.section) {
    appState.activeSettingSection = p.section as SettingSection;
    if (p.section === "link") appState.showAddDevicePanel = false;
    updateSettingsSidebar();
  }
  if (p.tab) switchView(String(p.tab));
}).catch(() => {});

listen<any>("pet-menu-action", () => {
  window.setTimeout(() => {
    loadAll(true).catch(() => {});
  }, 350);
}).catch(() => {});

// Start initial fetch, SSE stream, and 15s background polling
loadAll();
connectPetChatStream();
window.setInterval(() => loadAll(false), 15000);
