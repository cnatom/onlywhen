/** Typed HTTP API client, server endpoint resolution, and toast notifications. */

export const DEFAULT_SERVER =
  window.location.protocol.startsWith("http") && window.location.port !== "1420"
    ? window.location.origin
    : "http://127.0.0.1:18790";

let toastTimer: number | null = null;

export class ApiError extends Error {
  constructor(message: string, readonly code?: string) {
    super(message);
  }
}

export function getServerUrl(): string {
  return (localStorage.getItem("ow_server_url") || DEFAULT_SERVER).replace(/\/+$/, "");
}

export function getServerToken(): string {
  return localStorage.getItem("ow_server_token") || "";
}

async function requestJson<T>(baseUrl: string, token: string, path: string, body?: Record<string, unknown>): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;
  const opts: RequestInit = { headers };
  if (body !== undefined) {
    opts.method = "POST";
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(`${baseUrl}${path}`, opts);
  const rawText = await res.text();
  let parsed: any = null;
  if (rawText) {
    try {
      parsed = JSON.parse(rawText);
    } catch {
      parsed = null;
    }
  }
  if (!res.ok) {
    const errMsg = parsed && typeof parsed === "object" && parsed.error ? String(parsed.error) : `HTTP ${res.status}`;
    throw new ApiError(errMsg, typeof parsed?.code === "string" ? parsed.code : undefined);
  }
  if (parsed === null || typeof parsed !== "object") {
    throw new Error(`Invalid JSON response (HTTP ${res.status})`);
  }
  if (parsed.ok === false) {
    throw new ApiError(String(parsed.error || `HTTP ${res.status}`), parsed.code);
  }
  return parsed as T;
}

/** Request against the currently selected server (local or direct remote). */
export async function api<T = any>(
  path: string,
  body?: Record<string, unknown>,
  overrideBase?: { baseUrl: string; token: string }
): Promise<T> {
  const baseUrl = overrideBase ? overrideBase.baseUrl : getServerUrl();
  const token = overrideBase ? overrideBase.token : getServerToken();
  return requestJson<T>(baseUrl, token, path, body);
}

/** Request always routed to the local control plane (e.g. device management /api/hosts/*). */
export async function localApi<T = any>(path: string, body?: Record<string, unknown>): Promise<T> {
  return requestJson<T>(DEFAULT_SERVER, "", path, body);
}

export function clearToast(): void {
  if (toastTimer) {
    window.clearTimeout(toastTimer);
    toastTimer = null;
  }
  const el = document.getElementById("toast");
  if (el) {
    el.classList.remove("show");
    el.textContent = "";
    el.hidden = true;
  }
}

export function toast(msg: string): void {
  const el = document.getElementById("toast");
  if (!el) return;
  el.hidden = false;
  el.textContent = msg;
  el.classList.add("show");
  if (toastTimer) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toastTimer = null;
    el.classList.remove("show");
    window.setTimeout(() => {
      if (!el.classList.contains("show")) {
        el.textContent = "";
        el.hidden = true;
      }
    }, 200);
  }, 2200);
}
