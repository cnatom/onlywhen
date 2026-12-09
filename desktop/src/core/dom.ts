/** Pure DOM utilities, HTML escaping, SVG icons, time formatting, and image compression. */

export const ICONS = {
  mail: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/></svg>`,
  plugin: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>`,
  cpu: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>`,
  globe: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>`,
};

export const ENGINE_ICONS: Record<string, string> = {
  hermes: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M4 17c3.5-1 6-3.5 8-7 2-3.5 5-5.5 8-6-1 3.5-2.5 6.5-5.5 8.5-2.5 1.7-5 2.5-7.5 3"/><path d="M4 12c2.5-.7 4.5-2.2 6-4.5"/><path d="M8 20c3-.6 6-2 8.5-4.5"/></svg>`,
  codex: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a4.5 4.5 0 0 1 4.3 3.2A4.5 4.5 0 0 1 20 10.5a4.5 4.5 0 0 1-1.5 3.4 4.5 4.5 0 0 1-2.2 5.4 4.5 4.5 0 0 1-4.3 1.7 4.5 4.5 0 0 1-4.3-3.2A4.5 4.5 0 0 1 4 13.5a4.5 4.5 0 0 1 1.5-3.4 4.5 4.5 0 0 1 2.2-5.4A4.5 4.5 0 0 1 12 3Z"/><circle cx="12" cy="12" r="2.2"/></svg>`,
  claude: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 2.5v19M2.5 12h19M5.3 5.3l13.4 13.4M18.7 5.3 5.3 18.7"/></svg>`,
  opencode: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="m8 10 3 2-3 2M13 14h3"/></svg>`,
  gemini: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round"><path d="M12 2.5c1.2 5.2 4.3 8.3 9.5 9.5-5.2 1.2-8.3 4.3-9.5 9.5-1.2-5.2-4.3-8.3-9.5-9.5 5.2-1.2 8.3-4.3 9.5-9.5Z"/></svg>`,
};

export const ICON_COPY = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`;
export const ICON_REPLY = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="9 14 4 9 9 4"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/></svg>`;
export const ICON_IMAGE = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></svg>`;

export function engineIcon(name: string): string {
  return ENGINE_ICONS[name] || ICONS.cpu;
}

export function esc(s: unknown): string {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c] || c)
  );
}

export function fmtTime(ts: number): string {
  if (!ts) return "";
  try {
    const d = new Date(ts * 1000);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

/**
 * Run an async button action with explicit loading text, double-click protection,
 * and automatic rollback on failure.
 */
export async function withButtonLoading<T>(
  btn: HTMLButtonElement,
  loadingText: string,
  action: () => Promise<T>,
  opts?: { restoreOnSuccess?: boolean }
): Promise<T | undefined> {
  const origText = btn.textContent || "";
  btn.disabled = true;
  btn.textContent = loadingText;
  try {
    const res = await action();
    if (opts?.restoreOnSuccess) {
      btn.disabled = false;
      btn.textContent = origText;
    }
    return res;
  } catch (err) {
    btn.disabled = false;
    btn.textContent = origText;
    throw err;
  }
}

/**
 * Inline two-step confirmation helper (never use window.confirm in Tauri WKWebView).
 * First click arms the button with `confirmText` and auto-resets after `timeoutMs`;
 * second click within the window returns `true` so the caller proceeds immediately.
 */
export function armInlineConfirm(
  btn: HTMLButtonElement,
  confirmText: string,
  timeoutMs = 4000
): boolean {
  if (btn.dataset.confirmArmed === "1") {
    const prevTimer = Number(btn.dataset.confirmTimer || "0");
    if (prevTimer) window.clearTimeout(prevTimer);
    delete btn.dataset.confirmArmed;
    delete btn.dataset.confirmTimer;
    const orig = btn.dataset.confirmOrig;
    if (orig !== undefined) {
      btn.textContent = orig;
      delete btn.dataset.confirmOrig;
    }
    return true;
  }
  const origText = btn.textContent || "";
  btn.dataset.confirmArmed = "1";
  btn.dataset.confirmOrig = origText;
  btn.textContent = confirmText;
  const tid = window.setTimeout(() => {
    if (btn.dataset.confirmArmed === "1") {
      delete btn.dataset.confirmArmed;
      delete btn.dataset.confirmTimer;
      if (!btn.disabled && btn.dataset.confirmOrig !== undefined) {
        btn.textContent = btn.dataset.confirmOrig;
      }
      delete btn.dataset.confirmOrig;
    }
  }, timeoutMs);
  btn.dataset.confirmTimer = String(tid);
  return false;
}

export function compressImageFile(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("读取图片失败"));
    reader.onload = () => {
      const img = new Image();
      img.onerror = () => resolve(String(reader.result || ""));
      img.onload = () => {
        const maxSide = 1280;
        let w = img.width;
        let h = img.height;
        if (w > maxSide || h > maxSide) {
          const scale = maxSide / Math.max(w, h);
          w = Math.round(w * scale);
          h = Math.round(h * scale);
        }
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext("2d");
        if (!ctx) {
          resolve(String(reader.result || ""));
          return;
        }
        ctx.drawImage(img, 0, 0, w, h);
        resolve(canvas.toDataURL("image/jpeg", 0.85));
      };
      img.src = String(reader.result || "");
    };
    reader.readAsDataURL(file);
  });
}
