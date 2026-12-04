/**
 * Pure policy helpers: when the hybrid-ui Worker may start or create a GPU.
 * PIN success never starts a card. Grok-only traffic never starts a card.
 * A card is requested only after a correct-PIN session asks for image
 * generation or the local 7B writer. Safe to import from Node tests.
 */

import { isGpuWakeLocked } from "./gpu-policy.js";

export const WRITERS = Object.freeze([
  { id: "grok", label: "Grok 主筆", hint: "主寫" },
  { id: "local", label: "本機 7B", hint: "較快" },
]);

export const PIN_SUCCESS_STARTS_GPU = false;

export const GPU_START_COPY = {
  starting: "顯示卡開緊……",
  queued: "顯示卡開緊……",
  booting: "顯示卡開緊，服務啟動中……",
  generating: "出緊圖……",
  ready: "顯示卡已就緒。",
  no_capacity: "而家開唔到顯示卡。用 Grok 主筆仍然可以傾計。",
  error: "顯示卡開機遇到問題。用 Grok 主筆仍然可以傾計。",
  stopped: "顯示卡仲未開到。用 Grok 主筆仍然可以傾計。",
  deferred: "而家用緊 Grok 主筆，未開顯示卡。",
};

export function normalizeWriter(value) {
  const raw = String(value || "")
    .trim()
    .toLowerCase();
  if (
    raw === "local" ||
    raw === "qwen" ||
    raw === "qwen2.5" ||
    raw === "qwen2.5-7b" ||
    raw === "7b" ||
    raw === "本機" ||
    raw === "本機7b" ||
    raw === "本機 7b"
  ) {
    return "local";
  }
  return "grok";
}

export function isImagePath(pathname) {
  const p = pathname || "";
  return (
    p === "/api/image" ||
    p.startsWith("/api/image/") ||
    p.startsWith("/api/scene-images/") ||
    p === "/api/identity" ||
    p.startsWith("/api/identity/") ||
    p === "/api/case/still" ||
    p.startsWith("/api/case/stills/")
  );
}

export function isLocalWriterRequest(pathname, method, payload) {
  const p = pathname || "";
  const m = String(method || "GET").toUpperCase();
  if (m !== "POST") return false;
  if (p === "/api/writer" || p === "/api/writers") {
    return normalizeWriter(payload && (payload.writer || payload.model)) === "local";
  }
  if (p === "/api/settings" && normalizeWriter(payload && (payload.writer || payload.model)) === "local") {
    return true;
  }
  if (
    p === "/api/chat" ||
    p.startsWith("/api/chat") ||
    p === "/api/case/talk"
  ) {
    return normalizeWriter(payload && (payload.writer || payload.model)) === "local";
  }
  return false;
}

/**
 * True when this request, in an already-authenticated session, may start or
 * create a CA-MTL-1 GPU. PIN / wake / Grok-only chat / static UI must be false.
 */
export function isGpuJobPath(pathname) {
  const p = pathname || "";
  return p.startsWith("/api/jobs/") || p.startsWith("/api/image/jobs/");
}

/**
 * GET / HEAD /api/jobs/:id and /api/image/jobs/:id are status-only polls
 * (the client polls every 2s). They may report that a wake is in progress,
 * but must never start or create a card themselves.
 */
export function isJobStatusPoll(pathname, method) {
  const m = String(method || "GET").toUpperCase();
  if (m !== "GET" && m !== "HEAD") return false;
  return /^\/api\/(?:image\/)?jobs\/[^/]+\/?$/.test(pathname || "");
}

export function requestNeedsGpu(pathname, method, payload) {
  const p = pathname || "";
  if (
    p === "/api/wake" ||
    p === "/api/wake-status" ||
    p === "/api/login" ||
    p === "/login" ||
    p === "/" ||
    p === "/index.html" ||
    p === "/case" ||
    p === "/case.html" ||
    p === "/favicon.ico"
  ) {
    return false;
  }
  if (p.startsWith("/static/") || p.startsWith("/__")) return false;
  if (isJobStatusPoll(p, method)) return false;
  if (isImagePath(p)) return true;
  if (isGpuJobPath(p)) return true;
  if (isLocalWriterRequest(p, method, payload)) return true;
  return false;
}

export function grokOnlyTraffic(pathname, method, payload) {
  return !requestNeedsGpu(pathname, method, payload);
}

export function gpuStatusMessage(phase) {
  const key = String(phase || "starting");
  return GPU_START_COPY[key] || GPU_START_COPY.starting;
}

/** Paths the Worker should serve itself (app shell) without waiting on a pod. */
export function isAppDocumentPath(pathname) {
  const p = pathname || "";
  return (
    p === "/" ||
    p === "/index.html" ||
    p === "/case" ||
    p === "/case.html" ||
    p === "/login" ||
    p === "/login.html" ||
    p === "/favicon.ico" ||
    p.startsWith("/static/")
  );
}

/**
 * While a create/start is in flight or the 180s cooldown is held, the Worker
 * must return 顯示卡開緊 and must not call the Runpod create/start API again.
 */
export function runpodStartBlockedByLock(state, now = Date.now()) {
  return isGpuWakeLocked(state, now);
}
