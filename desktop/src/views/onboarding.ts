/** First-launch minimal onboarding modal (decided after first confirmed overview). */

import { DEFAULT_SERVER, getServerUrl } from "../core/api";
import { appState, navigateTab } from "../core/state";
import type { OverviewResponse } from "../core/types";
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
