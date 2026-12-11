/** Unified desktop (Tauri v2 updater) and remote-host self-update coordinator. */

import { invoke } from "@tauri-apps/api/core";
import { api, toast } from "./api";
import { isTauriRuntime } from "./platform";
import { appState, reloadAll } from "./state";

export interface BackendUpdateInfo {
  ok: boolean;
  current_version: string;
  current_commit?: string;
  latest_version: string;
  latest_commit?: string;
  update_available: boolean;
  release_notes?: string;
  install_mode: "managed" | "sidecar" | "editable" | string;
  can_self_update: boolean;
  error?: string;
}

export interface UpdateUIState {
  checking: boolean;
  installingDesktop: boolean;
  desktopAvailable: boolean;
  desktopVersion: string;
  backendInfo: BackendUpdateInfo | null;
  remoteUpdating: boolean;
  checkedOnce: boolean;
  lastError: string;
}

let pendingTauriUpdate: {
  version: string;
  downloadAndInstall: () => Promise<void>;
} | null = null;

const listeners = new Set<() => void>();

export const updateState: UpdateUIState = {
  checking: false,
  installingDesktop: false,
  desktopAvailable: false,
  desktopVersion: "",
  backendInfo: null,
  remoteUpdating: false,
  checkedOnce: false,
  lastError: "",
};

function notify(): void {
  syncUpdatePill();
  listeners.forEach((fn) => {
    try {
      fn();
    } catch {}
  });
}

export function subscribeUpdateState(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function isConnectedToRemoteHost(): boolean {
  const id = appState.cachedHosts?.active_host_id;
  return Boolean(id && id !== "local");
}

export function hasRemoteBackendUpdate(): boolean {
  const b = updateState.backendInfo;
  return Boolean(isConnectedToRemoteHost() && b?.ok && b.update_available && b.can_self_update);
}

export function syncUpdatePill(): void {
  const pill = document.getElementById("btn-update-pill") as HTMLButtonElement | null;
  if (!pill) return;
  const showDesktop = updateState.desktopAvailable && !updateState.installingDesktop;
  const showRemote = hasRemoteBackendUpdate() && !updateState.remoteUpdating;
  if (showDesktop) {
    pill.textContent = `更新 v${updateState.desktopVersion}`;
    pill.style.display = "inline-flex";
  } else if (showRemote) {
    pill.textContent = "远程可更新";
    pill.style.display = "inline-flex";
  } else {
    pill.style.display = "none";
  }
}

export async function checkUpdates(opts: { force?: boolean; silent?: boolean } = {}): Promise<void> {
  if (updateState.checking) return;
  updateState.checking = true;
  updateState.lastError = "";
  notify();

  try {
    const q = opts.force ? "?force=1" : "";
    try {
      updateState.backendInfo = await api<BackendUpdateInfo>(`/api/system/update${q}`);
    } catch (e: unknown) {
      if (!opts.silent) {
        updateState.lastError = e instanceof Error ? e.message : "检查更新失败";
      }
    }

    if (isTauriRuntime) {
      try {
        const { check } = await import("@tauri-apps/plugin-updater");
        const found = await check();
        if (found) {
          pendingTauriUpdate = found;
          updateState.desktopAvailable = true;
          updateState.desktopVersion = found.version;
        } else {
          pendingTauriUpdate = null;
          updateState.desktopAvailable = false;
          updateState.desktopVersion = "";
        }
      } catch (e: unknown) {
        if (!opts.silent && !updateState.backendInfo?.ok) {
          updateState.lastError = e instanceof Error ? e.message : "桌面端检查更新失败";
        }
      }
    }

    updateState.checkedOnce = true;
    if (!opts.silent) {
      if (updateState.desktopAvailable) {
        toast(`发现桌面端新版本 v${updateState.desktopVersion}`);
      } else if (hasRemoteBackendUpdate()) {
        toast(`远程设备可更新至 v${updateState.backendInfo?.latest_version}`);
      } else if (updateState.lastError) {
        toast(updateState.lastError);
      } else {
        toast("当前已是最新版本");
      }
    }
  } finally {
    updateState.checking = false;
    notify();
  }
}

export async function installDesktopUpdate(): Promise<void> {
  if (!isTauriRuntime || !pendingTauriUpdate || updateState.installingDesktop) return;
  updateState.installingDesktop = true;
  updateState.lastError = "";
  notify();
  try {
    toast(`正在下载 v${pendingTauriUpdate.version}…`);
    await invoke("prepare_for_update");
    await pendingTauriUpdate.downloadAndInstall();
    const { relaunch } = await import("@tauri-apps/plugin-process");
    await relaunch();
  } catch (e: unknown) {
    updateState.lastError = e instanceof Error ? e.message : "更新安装失败";
    toast(updateState.lastError);
  } finally {
    updateState.installingDesktop = false;
    notify();
  }
}

export async function triggerRemoteBackendUpdate(): Promise<void> {
  if (updateState.remoteUpdating) return;
  updateState.remoteUpdating = true;
  updateState.lastError = "";
  notify();
  try {
    const res = await api<{ ok: boolean; status?: string; message?: string; error?: string }>("/api/system/update", {});
    toast(res.message || "正在后台更新远程设备…");
    if (res.status === "updating") {
      // Poll until the remote backend restarts and comes back online
      for (let i = 0; i < 20; i++) {
        await new Promise((r) => setTimeout(r, 2000));
        try {
          const refreshed = await api<BackendUpdateInfo>("/api/system/update?force=1");
          if (refreshed.ok) {
            updateState.backendInfo = refreshed;
            if (!refreshed.update_available) {
              toast(`远程设备已更新至 v${refreshed.current_version}`);
              await reloadAll();
              break;
            }
          }
        } catch {
          // Expected briefly while remote daemon is restarting
        }
      }
    } else {
      await checkUpdates({ force: true, silent: true });
    }
  } catch (e: unknown) {
    updateState.lastError = e instanceof Error ? e.message : "远程更新失败";
    toast(updateState.lastError);
  } finally {
    updateState.remoteUpdating = false;
    notify();
  }
}

let bgTimer: number | null = null;
export function scheduleBackgroundUpdateCheck(): void {
  if (!isTauriRuntime || bgTimer !== null) return;
  bgTimer = window.setTimeout(() => {
    void checkUpdates({ silent: true });
  }, 10000);
}
