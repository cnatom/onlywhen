/** Background auth & upgrade pollers for AI Engines view. */

import { api, toast } from "../core/api";
import { appState, reloadAll } from "../core/state";
import type { AuthSession, HarnessesResponse } from "../core/types";

export const upgradingEngines = new Set<string>();
export const activeAuthSessions = new Map<string, AuthSession>();

const upgradePollers = new Map<string, number>();
const upgradeInFlight = new Set<string>();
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

export function nextAuthGen(engName: string): number {
  const next = (authGenerations.get(engName) || 0) + 1;
  authGenerations.set(engName, next);
  return next;
}

export function cancelAuthPoller(engName: string): void {
  nextAuthGen(engName);
  const tid = authPollers.get(engName);
  if (tid) {
    window.clearInterval(tid);
    authPollers.delete(engName);
  }
  activeAuthSessions.delete(engName);
}

export function ensureAuthPoller(
  engName: string,
  gen: number,
  onRenderDetail: (data: HarnessesResponse) => void
): void {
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
        if (appState.cachedHarnesses) onRenderDetail(appState.cachedHarnesses);
        await api("/api/harnesses/refresh", {}).catch(() => {});
        if (epoch !== appState.deviceEpoch) return;
        await reloadAll(true);
        setTimeout(() => {
          if (epoch !== appState.deviceEpoch || authGenerations.get(engName) !== gen) return;
          activeAuthSessions.delete(engName);
          if (appState.cachedHarnesses) onRenderDetail(appState.cachedHarnesses);
        }, 2200);
      } else if (st.status === "error") {
        window.clearInterval(tid);
        authPollers.delete(engName);
        if (appState.cachedHarnesses) onRenderDetail(appState.cachedHarnesses);
      }
    } catch {
      // transient poll error; next tick retries
    } finally {
      authInFlight.delete(engName);
    }
  }, 2200);
  authPollers.set(engName, tid);
}

export function ensureUpgradePoller(
  engName: string,
  label: string,
  onRenderView: (data: HarnessesResponse) => void
): void {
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
        if (appState.cachedHarnesses) onRenderView(appState.cachedHarnesses);
      }
    } catch {
      // transient poll error; next tick retries
    } finally {
      upgradeInFlight.delete(engName);
    }
  }, 3000);
  upgradePollers.set(engName, tid);
}
