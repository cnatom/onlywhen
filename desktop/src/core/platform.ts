/** Platform seam isolating Tauri native capabilities from browser / Playwright fallbacks. */

import { invoke } from "@tauri-apps/api/core";
import { api } from "./api";
import { appState, type ThemePref } from "./state";

export const isTauriRuntime = Boolean((window as any).__TAURI_INTERNALS__);

let webPetFrame: HTMLIFrameElement | null = null;

export function getTheme(): ThemePref {
  const v = localStorage.getItem("ow_theme");
  return v === "light" || v === "dark" ? v : "system";
}

export function applyTheme(t: ThemePref): void {
  localStorage.setItem("ow_theme", t);
  if (t === "light" || t === "dark") {
    document.documentElement.setAttribute("data-theme", t);
  } else {
    document.documentElement.removeAttribute("data-theme");
  }
  const frame = document.querySelector<HTMLIFrameElement>(".md-plugin-frame");
  try {
    frame?.contentWindow?.postMessage({ type: "onlywhen:theme", theme: t }, "*");
  } catch {}
  try {
    const petFrame = document.getElementById("web-pet-overlay") as HTMLIFrameElement | null;
    petFrame?.contentWindow?.postMessage({ type: "onlywhen:theme", theme: t }, "*");
  } catch {}
}

export async function copyText(text: string): Promise<void> {
  const s = String(text || "");
  if (!s) return;
  try {
    await navigator.clipboard.writeText(s);
    return;
  } catch {
    // Fallback for restricted clipboard contexts
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = s;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  } catch {}
}

export async function openExternalUrl(url: string): Promise<void> {
  const target = (url || "").trim();
  if (!target) return;
  try {
    await invoke("open_external_url", { url: target });
    return;
  } catch {
    // Non-Tauri browser fallback (e.g. Playwright E2E)
  }
  window.open(target, "_blank", "noopener,noreferrer");
}

export function ensureWebPetOverlay(visible: boolean): void {
  if (isTauriRuntime) return;
  if (!webPetFrame) {
    webPetFrame = document.createElement("iframe");
    webPetFrame.id = "web-pet-overlay";
    webPetFrame.src = `/pet.html?theme=${encodeURIComponent(getTheme())}`;
    webPetFrame.title = "OnlyWhen Pet";
    webPetFrame.setAttribute("allowtransparency", "true");
    Object.assign(webPetFrame.style, {
      position: "fixed",
      right: "12px",
      bottom: "12px",
      width: "116px",
      height: "116px",
      border: "0",
      background: "transparent",
      colorScheme: "normal",
      zIndex: "90",
      transition: "width 0.16s ease, height 0.16s ease",
    });
    document.body.appendChild(webPetFrame);
  }
  webPetFrame.style.display = visible ? "block" : "none";
}

export function resizeWebPetOverlay(expanded: boolean): void {
  if (!webPetFrame) return;
  webPetFrame.style.width = expanded ? "310px" : "116px";
  webPetFrame.style.height = expanded ? "340px" : "116px";
}

export async function setPetVisible(next: boolean): Promise<void> {
  const petBtn = document.getElementById("btn-pet-toggle");
  appState.cachedPetVisible = next;
  petBtn?.classList.toggle("active", next);
  if (isTauriRuntime) {
    try {
      await invoke("set_pet_visible", { visible: next });
    } catch {}
  } else {
    localStorage.setItem("ow_web_pet_visible", next ? "1" : "0");
    ensureWebPetOverlay(next);
  }
  try {
    await api("/api/outputs/toggle", { name: "pet", enabled: next });
  } catch {}
}

export function initDesktopChrome(): void {
  applyTheme(getTheme());

  // macOS: ensure clicking any input/textarea activates the Tauri window as key window
  document.addEventListener(
    "mousedown",
    (e) => {
      const t = e.target as HTMLElement | null;
      if (!document.hasFocus() || (t && t.closest("input, textarea, select, [contenteditable]"))) {
        invoke("focus_window").catch(() => {});
      }
    },
    true
  );

  // Suppress default WebView context menu (Reload / Inspect Element) on non-text areas
  document.addEventListener("contextmenu", (e) => {
    const t = e.target as HTMLElement | null;
    if (t && t.closest("input, textarea, [contenteditable='true']")) return;
    const sel = window.getSelection()?.toString().trim();
    if (sel) return;
    e.preventDefault();
  });

  const petBtn = document.getElementById("btn-pet-toggle")!;
  if (isTauriRuntime) {
    invoke<boolean>("get_pet_visible")
      .then((v) => {
        appState.cachedPetVisible = v;
        petBtn.classList.toggle("active", v);
      })
      .catch(() => {});
  } else {
    appState.cachedPetVisible = localStorage.getItem("ow_web_pet_visible") !== "0";
    petBtn.classList.toggle("active", appState.cachedPetVisible);
    ensureWebPetOverlay(appState.cachedPetVisible);
  }

  petBtn.addEventListener("click", () => {
    setPetVisible(!petBtn.classList.contains("active"));
  });
}
