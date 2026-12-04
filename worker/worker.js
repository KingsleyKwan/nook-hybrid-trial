/**
 * hybrid-ui.ksl-nook-box.workers.dev
 *
 * PIN-gated wake + reverse-proxy + idle-stop for the private Nook
 * hybrid trial on Runpod. Live Nook is never touched.
 *
 * Secrets (never log or print): RUNPOD_API_KEY, ACCESS_PIN,
 * DEMO_PIN_HASHES (sha256 hex, comma or whitespace separated; no plaintext),
 * UPDATE_KEY, optional JUPYTER_PASSWORD, cookies, origin session.
 */
import {
  computeIdleMs,
  formatGpuLine,
  catalogGpus,
  pickGpu,
  planAfterExistingStart,
  startFailPhase,
  createPodBody,
  createdPodId,
  listPods,
  canTerminateSupersededPod,
  resolvePodId,
  podNameForPick,
  isForbiddenPodId,
  isGpuWakeLocked,
  acquireGpuWakeLock,
  decideWakeAction,
  selectReusablePod,
  podRecordId,
  podRecordStatus,
} from "./gpu-policy.js";
import {
  PIN_SUCCESS_STARTS_GPU,
  requestNeedsGpu,
  normalizeWriter,
  gpuStatusMessage,
  isAppDocumentPath,
  isImagePath,
  isJobStatusPoll,
  runpodStartBlockedByLock,
} from "./gpu-defer.js";
import {
  stripStateSidecar,
  mergeSceneState,
  sanitizeSceneState,
  companionPanel,
} from "./story-status.js";
import {
  lookupDemoAccount,
  ownerAccount,
  accountById,
  xaiKeyFromEnv,
  missingXaiMessage,
  defaultSettings,
  publicWriters,
  offpodStatus,
  formatSse,
  grokClientPayload,
  gatedChatPayload,
  looksDisallowed,
  REFUSAL_TEXT,
  buildXaiBody,
  initialCasePublic,
  companionOpening,
  STORY_MODE_PROMPT,
  stripStoryChoices,
  defaultStoryChoices,
  OFFPOD_INSPECTIONS,
  XAI_URL,
} from "./offpod.js";
import { lookupAsset } from "./static-assets.js";
import {
  shouldUseFreeImagePath,
  isFreeImagePostPath,
  runFreeImagePipeline,
  publicFreeJob,
  freeImageMessage,
  jobKindFromPath,
  HORDE_ANONYMOUS_KEY,
} from "./free-image.js";

export { requestNeedsGpu, PIN_SUCCESS_STARTS_GPU, normalizeWriter, gpuStatusMessage };

const SET_PATH = "/__set-origin";
const GET_PATH = "/__origin";
const WAKE_PATH = "/api/wake";
const STATUS_PATH = "/api/wake-status";
const COOKIE_WAKE = "nook_wake_session";
const COOKIE_UI = "nook_trial_session";
const COOKIE_ACCT = "nook_trial_account";
const SESSION_TTL_S = 7 * 24 * 3600;
const IDLE_DEFAULT_MS = 5 * 60 * 1000;
const KV_STATE = "wake_state";
const KV_ATTEMPTS_PREFIX = "pin_attempts:";
const MAX_PIN_ATTEMPTS = 8;
const ATTEMPT_WINDOW_MS = 15 * 60 * 1000;
const API = "https://api.runpod.io";
const START_ALL = "/workspace/nook-local-llm-trial/start-all.sh";

const STATE_HEADERS = {
  "cache-control": "no-store",
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
  "x-robots-tag": "noindex, nofollow",
};

function podId(env, state) {
  return resolvePodId(env, state);
}

function uiOrigin(env, state) {
  return `https://${podId(env, state)}-9932.proxy.runpod.net`;
}

function jupyterOrigin(env, state) {
  return `https://${podId(env, state)}-8888.proxy.runpod.net`;
}

function idleMs(env, state) {
  const fromState = state && Number(state.idleMs);
  if (Number.isFinite(fromState) && fromState >= 30_000) return fromState;
  const n = Number(env.IDLE_MS);
  return Number.isFinite(n) && n >= 30_000 ? n : IDLE_DEFAULT_MS;
}

function gpuInfoFromState(state, podData) {
  const gpu = podData && podData.gpu;
  const name =
    (state && (state.gpuName || state.gpuId)) ||
    (gpu && (gpu.name || gpu.id)) ||
    "";
  const cost = Number((podData && podData.cost) || (state && state.cost));
  const idle =
    (state && Number(state.idleMs)) ||
    (Number.isFinite(cost) && cost > 0 ? computeIdleMs(cost) : undefined);
  return {
    gpuName: name,
    gpuId: (gpu && gpu.id) || (state && state.gpuId) || "",
    cost: Number.isFinite(cost) && cost > 0 ? cost : undefined,
    idleMs: Number.isFinite(Number(idle)) ? Number(idle) : undefined,
  };
}

function rememberGpu(state, podData, fallbackCost, fallbackName) {
  const cost = Number(
    (podData && podData.cost) || fallbackCost || (state && state.cost),
  );
  if (Number.isFinite(cost) && cost > 0) {
    state.cost = cost;
    state.idleMs = computeIdleMs(cost);
  }
  const gpu = podData && podData.gpu;
  if (gpu && (gpu.id || gpu.name)) {
    state.gpuId = gpu.id || state.gpuId;
    state.gpuName = gpu.name || gpu.id || state.gpuName;
  } else if (fallbackName) {
    state.gpuName = state.gpuName || fallbackName;
  }
}

function jsonResponse(obj, status = 200, extra = {}) {
  const headers = new Headers({
    "content-type": "application/json; charset=utf-8",
    ...STATE_HEADERS,
  });
  for (const [k, v] of Object.entries(extra || {})) {
    if (v == null) continue;
    if (k.toLowerCase() === "set-cookie" && Array.isArray(v)) {
      for (const c of v) headers.append("set-cookie", c);
    } else {
      headers.set(k, v);
    }
  }
  return new Response(JSON.stringify(obj), { status, headers });
}

function htmlResponse(html, status = 200, extra = {}) {
  return new Response(html, {
    status,
    headers: {
      "content-type": "text/html; charset=utf-8",
      ...STATE_HEADERS,
      ...extra,
    },
  });
}


/** True when the client clearly asked for JSON (PIN-page fetch, API clients). */
export function wantsJson(request) {
  const accept = (request.headers.get("accept") || "").toLowerCase();
  const ctype = (request.headers.get("content-type") || "").toLowerCase();
  return accept.includes("application/json") || ctype.includes("application/json");
}

/** Document / in-app navigation — not an API or job JSON client. */
export function isDocumentNavigation(request, { pathname = "", jobKind = "" } = {}) {
  if (jobKind) return false;
  if (pathname.startsWith("/api/")) return false;
  return !wantsJson(request);
}

/** Origin responses that a phone would download or show as a blank/error page. */
export function shouldReplaceOriginDocument({
  status,
  contentType,
  bodyLength,
  isRedirect = false,
} = {}) {
  if (isRedirect) return false;
  if ([404, 502, 503, 521, 522, 523, 524, 530].includes(Number(status))) return true;
  const ctype = (contentType || "").toLowerCase();
  if (!ctype || ctype.includes("text/plain")) return true;
  if (bodyLength === 0) return true;
  return false;
}

function clientIp(request) {
  return (
    request.headers.get("CF-Connecting-IP") ||
    (request.headers.get("X-Forwarded-For") || "").split(",")[0].trim() ||
    "unknown"
  );
}


async function getSecret(env, name) {
  if (env[name]) return env[name];
  return (await env.ORIGIN.get("secret:" + name)) || "";
}

async function sha256Bytes(text) {
  const buf = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(text),
  );
  return new Uint8Array(buf);
}

function equalBytes(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

async function pinMatches(candidate, expected) {
  if (typeof candidate !== "string" || typeof expected !== "string") return false;
  const left = await sha256Bytes(candidate.trim());
  const right = await sha256Bytes(expected.trim());
  return equalBytes(left, right);
}

export async function sha256Hex(text) {
  const bytes = await sha256Bytes(text);
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function hexToBytes(hex) {
  if (typeof hex !== "string" || !/^[0-9a-f]{64}$/.test(hex)) return null;
  const out = new Uint8Array(32);
  for (let i = 0; i < 32; i += 1) {
    out[i] = Number.parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

/** Owner plaintext PIN, or any sha256 hex listed in DEMO_PIN_HASHES. Never log either. */
export async function pinAccepted(candidate, ownerPin, demoHashesBlob) {
  if (typeof candidate !== "string") return false;
  const pin = candidate.trim();
  if (!pin) return false;
  let ok = false;
  if (typeof ownerPin === "string" && ownerPin.trim()) {
    if (await pinMatches(pin, ownerPin)) ok = true;
  }
  const left = hexToBytes(await sha256Hex(pin));
  const zero = new Uint8Array(32);
  const parts = String(demoHashesBlob || "")
    .split(/[\s,]+/)
    .map((part) => part.trim().toLowerCase())
    .filter(Boolean);
  if (parts.length === 0) {
    if (left) equalBytes(left, zero);
    return ok;
  }
  for (const part of parts) {
    const right = hexToBytes(part);
    if (left && right) {
      if (equalBytes(left, right)) ok = true;
    } else if (left) {
      equalBytes(left, zero);
    }
  }
  return ok;
}

const PIN_STORE = "nook_ui_pin";

function sessionKey(env) {
  return env.UPDATE_KEY || env.ACCESS_PIN || "";
}

async function hmacHex(key, msg) {
  const raw = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(key),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const sig = await crypto.subtle.sign("HMAC", raw, new TextEncoder().encode(msg));
  return [...new Uint8Array(sig)]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

async function issueWakeToken(env) {
  const exp = String(Math.floor(Date.now() / 1000) + SESSION_TTL_S);
  const sig = await hmacHex(sessionKey(env), "wake:" + exp);
  return `${exp}.${sig}`;
}

async function validWakeToken(env, token) {
  if (!token || !token.includes(".")) return false;
  const key = sessionKey(env);
  if (!key) return false;
  const [exp, sig] = token.split(".", 2);
  const n = Number(exp);
  if (!Number.isFinite(n) || n < Date.now() / 1000) return false;
  const expect = await hmacHex(key, "wake:" + exp);
  const a = new TextEncoder().encode(sig);
  const b = new TextEncoder().encode(expect);
  return equalBytes(a, b);
}

function cookieValue(request, name) {
  const raw = request.headers.get("Cookie") || "";
  for (const part of raw.split(";")) {
    const [k, ...rest] = part.trim().split("=");
    if (k === name) return rest.join("=");
  }
  return "";
}

async function hasWakeSession(env, request) {
  return validWakeToken(env, cookieValue(request, COOKIE_WAKE));
}

function wakeCookieHeader(token) {
  return `${COOKIE_WAKE}=${token}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${SESSION_TTL_S}`;
}

function allowedOrigin(value) {
  try {
    const u = new URL(value);
    return (
      u.protocol === "https:" &&
      /^[a-z0-9-]+\.trycloudflare\.com$/.test(u.hostname) &&
      (u.pathname === "" || u.pathname === "/") &&
      !u.search &&
      !u.hash
    );
  } catch {
    return false;
  }
}

async function loadState(env) {
  try {
    const raw = await env.ORIGIN.get(KV_STATE);
    if (!raw) return {};
    const obj = JSON.parse(raw);
    return obj && typeof obj === "object" ? obj : {};
  } catch {
    return {};
  }
}

async function saveState(env, state) {
  await env.ORIGIN.put(KV_STATE, JSON.stringify(state), {
    expirationTtl: 60 * 60 * 24 * 14,
  });
}

async function runpod(env, method, path, body) {
  const key = await getSecret(env, "RUNPOD_API_KEY");
  if (!key) throw new Error("missing_runpod_key");
  const init = {
    method,
    headers: {
      Authorization: "Bearer " + key,
      Accept: "application/json",
    },
  };
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const res = await fetch(`${API}${path}`, init);
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  return { ok: res.ok, status: res.status, data };
}

function publicPodStatus(data) {
  if (!data || typeof data !== "object") return { status: "UNKNOWN" };
  return { status: String(data.status || "UNKNOWN") };
}

function phaseFromPod(status, uiReady, jupyterUp) {
  const s = (status || "").toUpperCase();
  if (uiReady) return "ready";
  if (s === "EXITED" || s === "STOPPED") return "stopped";
  if (s === "PROVISIONING" || s === "QUEUED") return "queued";
  if (s === "STARTING") return "starting";
  if (s === "RUNNING") return jupyterUp ? "booting" : "starting";
  if (s === "ERROR") return "error";
  return "starting";
}

function waitCopy(phase, info) {
  const gpuLine = formatGpuLine(info);
  switch (phase) {
    case "no_capacity":
      return "而家開唔到：呢個機房暫時冇空閒 GPU。唔使喺度等，稍後再打開書籤試一次即可。";
    case "queued":
      return gpuLine
        ? `已經排到開機（${gpuLine}），大約 1–2 分鐘。`
        : "已經排到開機，大約 1–2 分鐘。";
    case "starting":
      return gpuLine
        ? `已經有 GPU 喺度開緊（${gpuLine}），大約 1–2 分鐘。`
        : "已經有 GPU 喺度開緊，大約 1–2 分鐘。";
    case "booting":
      return gpuLine
        ? `GPU 已開，服務啟動中（${gpuLine}），大約 1–2 分鐘。`
        : "GPU 已開，服務啟動中，大約 1–2 分鐘。";
    case "error":
      return "開機遇到問題，請稍後再試。唔使一直接住呢頁等。";
    case "stopped":
      return "機仲未開到，我再幫你試緊。";
    default:
      return gpuLine
        ? `已經有 GPU 喺度開緊（${gpuLine}），大約 1–2 分鐘。`
        : "已經有 GPU 喺度開緊，大約 1–2 分鐘。";
  }
}

function waitTitle(phase) {
  if (phase === "no_capacity") return "而家開唔到";
  if (phase === "error") return "開機遇到問題";
  if (phase === "booting") return "服務啟動中";
  if (phase === "queued") return "排隊開機中";
  if (phase === "ready") return "已經準備好";
  return "開緊機";
}

function waitHint(phase) {
  if (phase === "no_capacity" || phase === "error") {
    return "你可以離開呢頁。想再試一次，撳下面個掣。";
  }
  return "頁面會自動繼續，唔使重新輸入通行碼。";
}

function isWaitingOnGpu(phase) {
  return phase === "queued" || phase === "starting" || phase === "booting";
}

function pageShell(title, body, script = "") {
  return `<!DOCTYPE html>
<html lang="zh-HK">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="robots" content="noindex,nofollow" />
  <title>${title}</title>
  <style>
    :root {
      --bg: #0b1016;
      --bg-soft: #1b2530;
      --line: rgba(201, 162, 122, 0.22);
      --gold: #c9a27a;
      --gold-2: #e8d3b5;
      --text: #ece7de;
      --muted: #8b93a0;
      --err: #d98989;
    }
    * { box-sizing: border-box; }
    html, body {
      margin: 0; height: 100%;
      background:
        radial-gradient(1200px 500px at 50% -10%, rgba(201,162,122,0.10), transparent 60%),
        var(--bg);
      color: var(--text);
      font: 16px/1.65 "Noto Sans TC", "Noto Sans HK", "PingFang HK", "PingFang TC",
        "Microsoft JhengHei", "Source Han Sans HC", sans-serif;
    }
    .wrap {
      min-height: 100%;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 24px 18px;
    }
    .card {
      width: 100%;
      max-width: 360px;
      background: #141c24;
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 22px 20px 20px;
    }
    .kicker { color: var(--gold); letter-spacing: 0.14em; font-size: 11px; text-transform: uppercase; }
    h1 { margin: 6px 0 8px; font-size: 22px; font-weight: 600; }
    p { margin: 0 0 16px; color: var(--muted); font-size: 13.5px; }
    input {
      width: 100%;
      background: var(--bg-soft);
      color: var(--text);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 12px 12px;
      font: inherit;
      letter-spacing: 0.08em;
    }
    input:focus { outline: 1px solid var(--gold); }
    button {
      margin-top: 12px;
      width: 100%;
      background: var(--gold);
      color: #1a120a;
      border: 0;
      border-radius: 12px;
      padding: 12px 16px;
      font: inherit;
      font-weight: 650;
      cursor: pointer;
    }
    button:disabled { opacity: 0.5; }
    #err, .status { min-height: 1.4em; margin: 10px 0 0; font-size: 13px; }
    #err { color: var(--err); }
    .status { color: var(--gold-2); }
    .spin {
      width: 28px; height: 28px; border-radius: 50%;
      border: 3px solid rgba(201,162,122,0.2);
      border-top-color: var(--gold);
      animation: spin 0.9s linear infinite;
      margin: 8px 0 16px;
    }
    .spin.hide, #retry.hide { display: none; }
    #retry { margin-top: 8px; }
    @keyframes spin { to { transform: rotate(360deg); } }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      ${body}
    </div>
  </div>
  ${script}
</body>
</html>`;
}

function pinPage(error = "") {
  const body = `
      <div class="kicker">Only you · 本機混合對話試驗</div>
      <h1>輸入通行碼</h1>
      <p>輸入通行碼之後就會即時進入。用 Grok 主筆傾計唔使開顯示卡；要出圖或者揀「本機 7B」先會喺背景開卡，畫面唔會卡住等開機。用咗顯示卡之後，會按卡價調整閒置停機時間。</p>
      <form id="form" method="post" action="${WAKE_PATH}">
        <input id="pin" name="pin" type="password" inputmode="text" autocomplete="current-password" autofocus placeholder="通行碼" />
        <button type="submit" id="go">進入</button>
        <div id="err">${error ? escapeHtml(error) : ""}</div>
      </form>`;
  const script = `<script>
    const form = document.getElementById("form");
    const err = document.getElementById("err");
    const go = document.getElementById("go");
    const pinKey = ${JSON.stringify(PIN_STORE)};
    async function loginAndEnter() {
      let pin = "";
      try { pin = sessionStorage.getItem(pinKey) || ""; } catch {}
      try {
        if (pin) {
          await fetch("/api/login", {
            method: "POST",
            credentials: "same-origin",
            headers: { "content-type": "application/json", "accept": "application/json" },
            body: JSON.stringify({ pin }),
          });
        }
      } catch {}
      // Keep the PIN in this tab so a later image / 本機 7B request can
      // log the same session into the GPU origin without asking again.
      location.replace("/");
    }
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.textContent = "";
      go.disabled = true;
      const pin = document.getElementById("pin").value;
      try { sessionStorage.setItem(pinKey, pin); } catch {}
      try {
        const res = await fetch(${JSON.stringify(WAKE_PATH)}, {
          method: "POST",
          headers: { "content-type": "application/json", "accept": "application/json" },
          body: JSON.stringify({ pin }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) {
          try { sessionStorage.removeItem(pinKey); } catch {}
          err.textContent = data.error || "通行碼不正確";
          go.disabled = false;
          return;
        }
        if (data.ok) {
          await loginAndEnter();
          return;
        }
        location.replace("/");
      } catch {
        err.textContent = "暫時連唔到，請再試。";
        go.disabled = false;
      }
    });
  </script>`;
  return pageShell("本機試驗 · 通行碼", body, script);
}

function waitPage(phase, info) {
  const initial = phase || "starting";
  const initialCopy = waitCopy(initial, info);
  const body = `
      <div class="kicker">Only you · 本機混合對話試驗</div>
      <h1 id="title">${escapeHtml(waitTitle(initial))}</h1>
      <div class="spin${isWaitingOnGpu(initial) ? "" : " hide"}" id="spin" aria-hidden="true"></div>
      <p class="status" id="status">${escapeHtml(initialCopy)}</p>
      <p id="hint">${escapeHtml(waitHint(initial))}</p>
      <button type="button" id="retry" class="${isWaitingOnGpu(initial) || initial === "ready" ? "hide" : ""}">再試開機</button>`;
  const script = `<script>
    const title = document.getElementById("title");
    const el = document.getElementById("status");
    const hint = document.getElementById("hint");
    const spin = document.getElementById("spin");
    const retry = document.getElementById("retry");
    const copy = ${JSON.stringify({
      no_capacity: "而家開唔到：呢個機房暫時冇空閒 GPU。唔使喺度等，稍後再打開書籤試一次即可。",
      queued: "已經排到開機，大約 1–2 分鐘。",
      starting: "已經有 GPU 喺度開緊，大約 1–2 分鐘。",
      booting: "GPU 已開，服務啟動中，大約 1–2 分鐘。",
      ready: "已經準備好，而家帶你入去。",
      error: "開機遇到問題，請稍後再試。唔使一直接住呢頁等。",
      stopped: "機仲未開到，我再幫你試緊。",
    })};
    const titles = ${JSON.stringify({
      no_capacity: "而家開唔到",
      error: "開機遇到問題",
      booting: "服務啟動中",
      queued: "排隊開機中",
      ready: "已經準備好",
      starting: "開緊機",
      stopped: "而家開唔到",
    })};
    const hints = ${JSON.stringify({
      no_capacity: "你可以離開呢頁。想再試一次，撳下面個掣。",
      error: "你可以離開呢頁。想再試一次，撳下面個掣。",
      stopped: "你可以離開呢頁。想再試一次，撳下面個掣。",
      queued: "頁面會自動繼續，唔使重新輸入通行碼。",
      starting: "頁面會自動繼續，唔使重新輸入通行碼。",
      booting: "頁面會自動繼續，唔使重新輸入通行碼。",
      ready: "頁面會自動繼續，唔使重新輸入通行碼。",
    })};
    function waiting(phase) {
      return phase === "queued" || phase === "starting" || phase === "booting";
    }
    function apply(phase, ready, message) {
      const p = ready ? "ready" : (phase || "starting");
      title.textContent = titles[p] || titles.starting;
      el.textContent = message || copy[p] || copy.starting;
      hint.textContent = hints[p] || hints.starting;
      spin.classList.toggle("hide", !waiting(p));
      retry.classList.toggle("hide", waiting(p) || p === "ready");
      document.title = title.textContent;
    }
    const pinKey = ${JSON.stringify(PIN_STORE)};
    async function loginAndEnter() {
      let pin = "";
      try { pin = sessionStorage.getItem(pinKey) || ""; } catch {}
      try {
        if (pin) {
          await fetch("/api/login", {
            method: "POST",
            credentials: "same-origin",
            headers: { "content-type": "application/json", "accept": "application/json" },
            body: JSON.stringify({ pin }),
          });
        }
      } catch {}
      try { sessionStorage.removeItem(pinKey); } catch {}
      location.replace("/");
    }
    apply(${JSON.stringify(initial)}, false, ${JSON.stringify(initialCopy)});
    async function tick() {
      try {
        const res = await fetch(${JSON.stringify(STATUS_PATH)}, {
          headers: { "accept": "application/json" },
          cache: "no-store",
        });
        if (res.status === 401) {
          try { sessionStorage.removeItem(pinKey); } catch {}
          location.replace("/");
          return;
        }
        const data = await res.json().catch(() => ({}));
        if (data.ready) {
          apply("ready", true, data.message);
          await loginAndEnter();
          return;
        }
        apply(data.phase, false, data.message);
      } catch {}
      setTimeout(tick, 2000);
    }
    retry.addEventListener("click", async () => {
      retry.disabled = true;
      try {
        const res = await fetch(${JSON.stringify(STATUS_PATH)}, {
          headers: { "accept": "application/json", "x-nook-retry-start": "1" },
          cache: "no-store",
        });
        const data = await res.json().catch(() => ({}));
        if (data.ready) {
          await loginAndEnter();
          return;
        }
        apply(data.phase, false, data.message);
      } catch {}
      retry.disabled = false;
    });
    setTimeout(tick, 400);
  </script>`;
  return pageShell(waitTitle(initial), body, script);
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function checkPinAttempts(env, request) {
  const ip = clientIp(request);
  const key = KV_ATTEMPTS_PREFIX + ip;
  const raw = await env.ORIGIN.get(key);
  let hits = [];
  try {
    hits = raw ? JSON.parse(raw) : [];
  } catch {
    hits = [];
  }
  const now = Date.now();
  hits = hits.filter((t) => now - t < ATTEMPT_WINDOW_MS);
  return { key, hits, blocked: hits.length >= MAX_PIN_ATTEMPTS };
}

async function recordPinAttempt(env, bag) {
  bag.hits.push(Date.now());
  await env.ORIGIN.put(bag.key, JSON.stringify(bag.hits), {
    expirationTtl: Math.ceil(ATTEMPT_WINDOW_MS / 1000) + 60,
  });
}

async function probeUrl(url, timeoutMs = 4000) {
  const ac = new AbortController();
  const t = setTimeout(() => ac.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      method: "GET",
      redirect: "manual",
      signal: ac.signal,
      headers: { "cache-control": "no-store" },
    });
    return { status: res.status, okish: true };
  } catch {
    return { status: 0, okish: false };
  } finally {
    clearTimeout(t);
  }
}

function isUiHealthy(probe) {
  if (!probe.okish) return false;
  if ([502, 503, 504, 521, 522, 523, 524, 525, 526, 530, 1016, 1033].includes(probe.status)) {
    return false;
  }
  return [200, 302, 303, 401, 403].includes(probe.status);
}

async function checkUi(env, state) {
  const origin = uiOrigin(env, state);
  const login = await probeUrl(origin + "/login", 4000);
  if (isUiHealthy(login)) return true;
  const status = await probeUrl(origin + "/api/status", 4000);
  return isUiHealthy(status);
}

async function checkJupyter(env, state) {
  const origin = jupyterOrigin(env, state);
  const login = await probeUrl(origin + "/login?next=%2Flab", 4000);
  return isUiHealthy(login) || login.status === 405;
}

function readSetCookies(res) {
  if (typeof res.headers.getSetCookie === "function") {
    return res.headers.getSetCookie();
  }
  const single = res.headers.get("set-cookie");
  return single ? [single] : [];
}

function parseCookiePair(setCookie, name) {
  const first = (setCookie || "").split(";", 1)[0];
  const eq = first.indexOf("=");
  if (eq < 0) return "";
  if (first.slice(0, eq).trim() !== name) return "";
  return first.slice(eq + 1);
}

async function loginOrigin(env, state) {
  const origin = uiOrigin(env, state);
  const pin = await getSecret(env, "ACCESS_PIN");
  if (!pin) return { ok: false, token: "" };
  const res = await fetch(origin + "/api/login", {
    method: "POST",
    redirect: "manual",
    headers: {
      "content-type": "application/json",
      accept: "application/json",
    },
    body: JSON.stringify({ pin }),
  });
  if (!res.ok) return { ok: false, token: "" };
  let token = "";
  for (const c of readSetCookies(res)) {
    const v = parseCookiePair(c, COOKIE_UI);
    if (v) token = v;
  }
  return { ok: Boolean(token), token };
}

function uiCookieHeader(token) {
  return `${COOKIE_UI}=${token}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${SESSION_TTL_S}`;
}

async function ensureOriginSession(env, state) {
  if (state.originSession) return state;
  const login = await loginOrigin(env, state);
  if (login.ok) {
    state.originSession = login.token;
    state.originSessionAt = Date.now();
    await saveState(env, state);
  }
  return state;
}

async function jupyterKick(env, state) {
  const now = Date.now();
  if (state.jupyterKickAt && now - state.jupyterKickAt < 20_000) {
    return { kicked: false, reason: "cooldown" };
  }
  state.jupyterKickAt = now;
  await saveState(env, state);

  const base = jupyterOrigin(env, state);
  let password = await getSecret(env, "JUPYTER_PASSWORD");
  if (!password) {
    const pod = await runpod(env, "GET", `/v2/pods/${podId(env, state)}`);
    password = (pod.data && pod.data.env && pod.data.env.JUPYTER_PASSWORD) || "";
  }
  if (!password) return { kicked: false, reason: "no_jupyter_password" };

  const jar = new Map();
  const takeCookies = (res) => {
    for (const c of readSetCookies(res)) {
      const first = c.split(";", 1)[0];
      const eq = first.indexOf("=");
      if (eq > 0) jar.set(first.slice(0, eq).trim(), first.slice(eq + 1));
    }
  };
  const cookieHeader = () =>
    [...jar.entries()].map(([k, v]) => `${k}=${v}`).join("; ");

  const loginPage = await fetch(base + "/login?next=%2Flab", {
    redirect: "manual",
  });
  takeCookies(loginPage);
  const loginHtml = await loginPage.text();
  let xsrf = jar.get("_xsrf") || "";
  if (!xsrf) {
    const m = loginHtml.match(/name="_xsrf"\s+value="([^"]+)"/);
    if (m) xsrf = m[1];
  }
  if (!xsrf) return { kicked: false, reason: "no_xsrf" };

  const body = new URLSearchParams();
  body.set("_xsrf", xsrf);
  body.set("password", password);
  const posted = await fetch(base + "/login?next=%2Flab", {
    method: "POST",
    redirect: "manual",
    headers: {
      "content-type": "application/x-www-form-urlencoded",
      cookie: cookieHeader(),
      "X-XSRFToken": xsrf,
    },
    body,
  });
  takeCookies(posted);
  xsrf = jar.get("_xsrf") || xsrf;

  const chk = await fetch(base + "/api/status", {
    headers: { cookie: cookieHeader(), "X-XSRFToken": xsrf },
  });
  if (chk.status !== 200) {
    const chk2 = await fetch(base + "/api/sessions", {
      headers: { cookie: cookieHeader(), "X-XSRFToken": xsrf },
    });
    if (chk2.status !== 200) return { kicked: false, reason: "jupyter_auth" };
  }

  const kr = await fetch(base + "/api/kernels", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      cookie: cookieHeader(),
      "X-XSRFToken": xsrf,
    },
    body: JSON.stringify({ name: "python3" }),
  });
  if (!kr.ok) return { kicked: false, reason: "kernel" };
  const kinfo = await kr.json();
  const kid = kinfo && kinfo.id;
  if (!kid) return { kicked: false, reason: "kernel_id" };

  const wsUrl = `${base.replace(/^https:/, "wss:")}/api/kernels/${kid}/channels`;
  const wsRes = await fetch(wsUrl, {
    headers: {
      Upgrade: "websocket",
      Connection: "Upgrade",
      Cookie: cookieHeader(),
      "X-XSRFToken": xsrf,
      Origin: base,
    },
  });
  const ws = wsRes.webSocket;
  if (!ws) {
    await fetch(base + "/api/kernels/" + kid, {
      method: "DELETE",
      headers: { cookie: cookieHeader(), "X-XSRFToken": xsrf },
    }).catch(() => {});
    return { kicked: false, reason: "websocket" };
  }
  ws.accept();

  const msgId = crypto.randomUUID();
  const session = crypto.randomUUID();
  const payload = {
    header: {
      msg_id: msgId,
      username: "nook-wake",
      session,
      date: new Date().toISOString(),
      msg_type: "execute_request",
      version: "5.3",
    },
    parent_header: {},
    metadata: {},
    content: {
      code:
        "import pathlib, subprocess\n" +
        "pathlib.Path('/workspace/nook-local-llm-trial/logs').mkdir(parents=True, exist_ok=True)\n" +
        "log = open('/workspace/nook-local-llm-trial/logs/start-all-boot.log', 'ab')\n" +
        "subprocess.Popen(['bash', " + JSON.stringify(START_ALL) + "], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)\n" +
        "print('kick=ok')\n",
      silent: false,
      store_history: false,
      user_expressions: {},
      allow_stdin: false,
      stop_on_error: true,
    },
    channel: "shell",
    buffers: [],
  };
  ws.send(JSON.stringify(payload));

  const done = await new Promise((resolve) => {
    const timer = setTimeout(() => resolve(false), 8000);
    ws.addEventListener("message", (ev) => {
      try {
        const msg = JSON.parse(typeof ev.data === "string" ? ev.data : "");
        const parent = (msg.parent_header || {}).msg_id;
        if (parent && parent !== msgId) return;
        const typ = (msg.header || {}).msg_type;
        if (typ === "execute_reply") {
          clearTimeout(timer);
          resolve(true);
        }
      } catch {}
    });
    ws.addEventListener("error", () => {
      clearTimeout(timer);
      resolve(false);
    });
  });
  try {
    ws.close();
  } catch {}
  await fetch(base + "/api/kernels/" + kid, {
    method: "DELETE",
    headers: { cookie: cookieHeader(), "X-XSRFToken": xsrf },
  }).catch(() => {});
  if (done) {
    state.jupyterKickOk = true;
    await saveState(env, state);
  }
  return { kicked: done, reason: done ? "ok" : "timeout" };
}

async function startPod(env, state) {
  const id = podId(env, state);
  if (isForbiddenPodId(id)) {
    return { ok: false, status: 403, data: { detail: "forbidden_pod" } };
  }
  return runpod(env, "POST", `/v2/pods/${id}/action`, { action: "start" });
}

async function stopPod(env, state) {
  const id = podId(env, state);
  if (isForbiddenPodId(id)) {
    return { ok: false, status: 403, data: { detail: "forbidden_pod" } };
  }
  return runpod(env, "POST", `/v2/pods/${id}/action`, { action: "stop" });
}

async function getPod(env, state) {
  const id = podId(env, state);
  if (isForbiddenPodId(id)) {
    return { ok: false, status: 403, data: { detail: "forbidden_pod" } };
  }
  return runpod(env, "GET", `/v2/pods/${id}`);
}

async function copyTrialEnv(env) {
  const out = {};
  const password = await getSecret(env, "JUPYTER_PASSWORD");
  const fallbackId = resolvePodId(env, {});
  if (fallbackId && !isForbiddenPodId(fallbackId)) {
    try {
      const pod = await runpod(env, "GET", `/v2/pods/${fallbackId}`);
      const src = pod.data && pod.data.env;
      if (src && typeof src === "object") {
        for (const [k, v] of Object.entries(src)) {
          if (typeof v === "string") out[k] = v;
        }
      }
    } catch {}
  }
  if (password) out.JUPYTER_PASSWORD = password;
  return out;
}

async function fetchCatalogPick(env) {
  const res = await runpod(
    env,
    "GET",
    "/v2/catalog/gpus?include=AVAILABILITY&product=POD&count=1",
  );
  if (!res.ok) return null;
  return pickGpu(catalogGpus(res.data));
}

async function createPickedPod(env, state, pick) {
  if (!pick || !pick.id) return { ok: false, phase: "no_capacity" };
  const now = Date.now();
  if (runpodStartBlockedByLock(state, now) || isGpuWakeLocked(state, now)) {
    return { ok: false, phase: "starting", deferred: true };
  }
  // Hard cap = 1: never create if a live trial pod or volume-mounted A40 exists.
  const list = await runpod(env, "GET", "/v2/pods");
  if (!list.ok) {
    return { ok: false, phase: "starting", deferred: true };
  }
  const pods = listPods(list.data);
  const existing = selectReusablePod(pods, { preferredId: podId(env, state) });
  if (existing.action === "reuse") {
    const id = podRecordId(existing.pod);
    if (id) state.activePodId = id;
    rememberGpu(state, existing.pod);
    state.lastStartPhase = null;
    return { ok: true, phase: "starting", id, reused: true };
  }
  if (existing.action === "resume") {
    const id = podRecordId(existing.pod);
    if (id) state.activePodId = id;
    rememberGpu(state, existing.pod);
    return { ok: false, phase: "starting", deferred: true, resumeId: id };
  }
  acquireGpuWakeLock(state, now);
  state.createAttemptAt = now;
  await saveState(env, state);
  const envVars = await copyTrialEnv(env);
  const body = createPodBody({
    gpuId: pick.id,
    env: Object.keys(envVars).length ? envVars : undefined,
    name: podNameForPick(pick),
  });
  const created = await runpod(env, "POST", "/v2/pods", body);
  const newId = createdPodId(created.data);
  if (!created.ok || !newId || isForbiddenPodId(newId)) {
    const fail = startFailPhase(created) || "error";
    state.lastStartPhase = fail === "no_capacity" ? "no_capacity" : "error";
    return { ok: false, phase: state.lastStartPhase };
  }
  state.activePodId = newId;
  state.gpuId = pick.id;
  state.gpuName = pick.name || pick.id;
  state.cost = pick.hourlyUsd;
  state.idleMs = computeIdleMs(pick.hourlyUsd);
  state.gpuClass = pick.class;
  state.lastStartPhase = null;
  state.startedByWake = true;
  state.startAt = Date.now();
  state.lastStartAt = Date.now();
  return { ok: true, phase: "starting", id: newId };
}

async function wakeOrCreate(env, state, { force = false } = {}) {
  const now = Date.now();
  if (!force && (runpodStartBlockedByLock(state, now) || isGpuWakeLocked(state, now))) {
    return { phase: "starting", locked: true };
  }

  const list = await runpod(env, "GET", "/v2/pods");
  const pods = list.ok ? listPods(list.data) : [];
  const decision = decideWakeAction({
    state,
    now,
    pods,
    preferredId: podId(env, state),
    force,
    listOk: list.ok,
  });

  if (decision.action === "wait") {
    return { phase: "starting", locked: true, reason: decision.reason };
  }

  if (decision.action === "reuse") {
    const reuseId = podRecordId(decision.pod);
    if (reuseId) state.activePodId = reuseId;
    rememberGpu(state, decision.pod);
    state.lastStartPhase = null;
    const st = podRecordStatus(decision.pod);
    return {
      phase: phaseFromPod(st, false, false) || "starting",
      reused: true,
      pod: { ok: true, data: decision.pod },
    };
  }

  if (decision.action === "resume") {
    const resumeId = podRecordId(decision.pod);
    if (isForbiddenPodId(resumeId, decision.pod && decision.pod.name)) {
      state.lastStartPhase = "error";
      return { phase: "error" };
    }
    if (resumeId) state.activePodId = resumeId;
    rememberGpu(state, decision.pod);
    acquireGpuWakeLock(state, now);
    state.lastStartAt = now;
    await saveState(env, state);
    const startResult = await startPod(env, state);
    state.lastStartAt = Date.now();
    state.startedByWake = true;
    state.startAt = state.startAt || Date.now();
    const fail = startFailPhase(startResult);
    if (!fail) {
      state.lastStartPhase = null;
      rememberGpu(state, decision.pod);
      return { phase: "starting", started: true, pod: { ok: true, data: decision.pod } };
    }
    if (fail === "no_capacity") {
      const list2 = await runpod(env, "GET", "/v2/pods");
      const pods2 = list2.ok ? listPods(list2.data) : [];
      const again = selectReusablePod(pods2, { preferredId: resumeId });
      if (again.action === "reuse") {
        const reuseId = podRecordId(again.pod);
        if (reuseId) state.activePodId = reuseId;
        rememberGpu(state, again.pod);
        state.lastStartPhase = null;
        return { phase: "starting", reused: true };
      }
      if (list2.ok && again.action === "create_allowed") {
        const pick = await fetchCatalogPick(env);
        const plan = planAfterExistingStart({
          startOk: false,
          startStatus: startResult.status,
          failPhase: fail,
          catalogPick: pick,
        });
        if (plan.action === "create") {
          const made = await createPickedPod(env, state, plan.pick);
          if (made.resumeId) {
            state.activePodId = made.resumeId;
            return { phase: "starting", started: false };
          }
          return { phase: made.phase, created: made.ok };
        }
      }
      state.lastStartPhase = "no_capacity";
      return { phase: "no_capacity" };
    }
    state.lastStartPhase = "error";
    return { phase: "error" };
  }

  // No reusable live/stopped A40. Fall through to start-or-create of the
  // bound id, but never create unless List Pods succeeded.
  const id = podId(env, state);
  if (isForbiddenPodId(id)) {
    state.lastStartPhase = "error";
    return { phase: "error" };
  }
  const pod = await getPod(env, state);
  const missing = !pod.ok && (pod.status === 404 || pod.status === 410);
  const status = publicPodStatus(pod.data).status.toUpperCase();
  rememberGpu(state, pod.data);

  if (!missing && ["RUNNING", "PROVISIONING", "STARTING", "QUEUED", "CREATED", "INITIALIZING"].includes(status)) {
    state.lastStartPhase = null;
    return { phase: phaseFromPod(status, false, false), pod };
  }

  const canStart =
    !missing &&
    pod.ok &&
    ["EXITED", "STOPPED", "ERROR", "UNKNOWN", ""].includes(status);

  if (canStart) {
    acquireGpuWakeLock(state, now);
    await saveState(env, state);
    const startResult = await startPod(env, state);
    state.lastStartAt = Date.now();
    state.startedByWake = true;
    state.startAt = state.startAt || Date.now();
    const fail = startFailPhase(startResult);
    if (!fail) {
      state.lastStartPhase = null;
      rememberGpu(state, pod.data);
      return { phase: "starting", pod, started: true };
    }
    const pick = fail === "no_capacity" ? await fetchCatalogPick(env) : null;
    const plan = planAfterExistingStart({
      startOk: false,
      startStatus: startResult.status,
      failPhase: fail,
      catalogPick: pick,
    });
    if (plan.action === "create" && list.ok) {
      const made = await createPickedPod(env, state, plan.pick);
      if (made.resumeId) {
        state.activePodId = made.resumeId;
        return { phase: "starting" };
      }
      return { phase: made.phase, created: made.ok };
    }
    state.lastStartPhase = plan.phase;
    return { phase: plan.phase, pod };
  }

  if (missing) {
    if (!list.ok) {
      return { phase: "starting", reason: "list_failed" };
    }
    const pick = await fetchCatalogPick(env);
    const plan = planAfterExistingStart({
      podMissing: true,
      catalogPick: pick,
    });
    if (plan.action === "create") {
      const made = await createPickedPod(env, state, plan.pick);
      if (made.resumeId) {
        state.activePodId = made.resumeId;
        return { phase: "starting" };
      }
      return { phase: made.phase, created: made.ok };
    }
    state.lastStartPhase = plan.phase;
    return { phase: plan.phase };
  }

  if (!pod.ok) {
    state.lastStartPhase = "error";
    return { phase: "error" };
  }
  return { phase: phaseFromPod(status, false, false), pod };
}

async function maybeTerminateSuperseded(env, state) {
  if (state.cleanedSupersededAt && Date.now() - state.cleanedSupersededAt < 6 * 3600 * 1000) {
    return { skipped: true };
  }
  const readyPod = podId(env, state);
  // Only clean up after a newer trial pod is the active one.
  if (!state.activePodId || state.activePodId === resolvePodId(env, {})) {
    return { skipped: true, reason: "same_pod" };
  }
  const list = await runpod(env, "GET", "/v2/pods");
  if (!list.ok) return { skipped: true, reason: "list" };
  const pods = listPods(list.data);
  let n = 0;
  for (const item of pods) {
    const id = item && (item.id || item.podId);
    const name = item && item.name;
    const status = item && (item.status || item.desiredStatus);
    if (!canTerminateSupersededPod({ id, name, status, activePodId: readyPod })) {
      continue;
    }
    const del = await runpod(env, "DELETE", `/v2/pods/${id}`);
    if (del.ok || del.status === 204 || del.status === 404) n += 1;
  }
  state.cleanedSupersededAt = Date.now();
  await saveState(env, state);
  return { terminated: n };
}

async function originDownloadBusy(env, state) {
  try {
    await ensureOriginSession(env, state);
    const origin = uiOrigin(env, state);
    const headers = { accept: "application/json", "cache-control": "no-store" };
    if (state.originSession) {
      headers.Cookie = `${COOKIE_UI}=${state.originSession}`;
    }
    const res = await fetch(origin + "/api/status", { headers });
    if (!res.ok) return false;
    const j = await res.json();
    return Boolean(j && j.downloadInProgress);
  } catch {
    return false;
  }
}

async function handleWake(request, env) {
  const json = wantsJson(request);
  if (request.method !== "POST") {
    // Never return a bare JSON 405 that an in-app browser will save as document.txt.
    if (json) return jsonResponse({ ok: false, error: "method" }, 405);
    if (request.method === "GET" || request.method === "HEAD") {
      const h = new Headers({
        "content-type": "text/html; charset=utf-8",
        ...STATE_HEADERS,
        location: "/",
      });
      const body = request.method === "HEAD" ? null : pinPage();
      return new Response(body, { status: 303, headers: h });
    }
    return htmlResponse(pinPage(), 405);
  }
  const bag = await checkPinAttempts(env, request);
  if (bag.blocked) {
    if (json) {
      return jsonResponse(
        { ok: false, error: "嘗試次數太多，請稍後再試。" },
        429,
      );
    }
    return htmlResponse(pinPage("嘗試次數太多，請稍後再試。"), 429);
  }

  let pin = "";
  const ctype = (request.headers.get("content-type") || "").toLowerCase();
  if (ctype.includes("application/json")) {
    try {
      const body = await request.json();
      pin = typeof body.pin === "string" ? body.pin : "";
    } catch {
      return jsonResponse({ ok: false, error: "通行碼不正確" }, 400);
    }
  } else {
    const text = await request.text();
    const params = new URLSearchParams(text);
    pin = params.get("pin") || "";
  }

  if (!(await pinAccepted(pin, await getSecret(env, "ACCESS_PIN"), await getSecret(env, "DEMO_PIN_HASHES")))) {
    await recordPinAttempt(env, bag);
    if (!json) {
      return htmlResponse(pinPage("通行碼不正確"), 403);
    }
    return jsonResponse({ ok: false, error: "通行碼不正確" }, 403);
  }

  const token = await issueWakeToken(env);
  const cookie = wakeCookieHeader(token);
  const account = await resolveAccountFromPin(pin, env);
  const acctCookie = accountCookieHeader(await issueAccountToken(env, account));
  const state = await loadState(env);
  // PIN success never starts or creates a GPU, and must not arm idle-stop
  // as if a card were running. A leftover gpuRequested session is left alone.
  state.lastPinAt = Date.now();
  await saveState(env, state);

  const headers = { "set-cookie": cookie };
  if (!json) {
    const h = new Headers({
      "content-type": "text/html; charset=utf-8",
      ...STATE_HEADERS,
    });
    h.append("set-cookie", cookie);
    h.append("set-cookie", acctCookie);
    h.set("location", account.mode === "case" ? "/case" : "/");
    return new Response(null, { status: 303, headers: h });
  }
  return jsonResponse(
    {
      ok: true,
      ready: true,
      phase: "app",
      deferredGpu: true,
      mode: account.mode || "companion",
      account_id: account.id,
      message: gpuStatusMessage("deferred"),
    },
    200,
    { "set-cookie": [cookie, acctCookie] },
  );
}

async function handleWakeStatus(request, env, ctx) {
  if (!(await hasWakeSession(env, request))) {
    return jsonResponse({ ok: false, error: "需要通行碼", login: "/" }, 401);
  }
  const state = await loadState(env);
  const forceRetry = request.headers.get("x-nook-retry-start") === "1";
  if (!state.gpuRequested) {
    return jsonResponse({
      ok: true,
      ready: false,
      phase: "deferred",
      deferredGpu: true,
      message: gpuStatusMessage("deferred"),
    });
  }
  let pod = await getPod(env, state);
  let status = publicPodStatus(pod.data).status.toUpperCase();
  let phaseHint = null;

  if (!pod.ok || !["RUNNING", "PROVISIONING", "STARTING", "QUEUED"].includes(status)) {
    const result = await wakeOrCreate(env, state, { force: forceRetry });
    phaseHint = result.phase;
    if (result.created) {
      pod = await getPod(env, state);
      status = publicPodStatus(pod.data).status.toUpperCase();
    } else if (result.pod) {
      pod = result.pod;
      status = publicPodStatus(pod.data).status.toUpperCase();
    }
  } else {
    rememberGpu(state, pod.data);
    state.lastStartPhase = null;
  }

  const uiReady = status === "RUNNING" ? await checkUi(env, state) : false;
  let jupyterUp = false;
  if (status === "RUNNING" && !uiReady) {
    jupyterUp = await checkJupyter(env, state);
    if (jupyterUp) {
      ctx.waitUntil(jupyterKick(env, state).catch(() => {}));
    }
  }
  if (uiReady) {
    state.uiReadyAt = Date.now();
    state.lastStartPhase = null;
    ctx.waitUntil(maybeTerminateSuperseded(env, state).catch(() => {}));
  }
  let phase = phaseFromPod(status, uiReady, jupyterUp);
  if (!uiReady && ["EXITED", "STOPPED", "ERROR", "UNKNOWN"].includes(status)) {
    phase = phaseHint || state.lastStartPhase || phase;
  }
  // Waiting users keep the idle clock from firing mid-boot only while a GPU is actually coming up.
  if (!uiReady && state.idleArmed && isWaitingOnGpu(phase)) {
    state.lastActivityMs = Date.now();
  }
  await saveState(env, state);
  const info = gpuInfoFromState(state, pod && pod.data);
  return jsonResponse({
    ok: true,
    ready: uiReady,
    phase,
    message: waitCopy(phase, info),
    gpu: info.gpuName || undefined,
    cost: info.cost,
    idleMs: info.idleMs,
  });
}

function hopHop(name) {
  return [
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "cf-connecting-ip",
    "cf-ray",
    "cf-visitor",
    "cf-ew-via",
    "cf-worker",
    "x-real-ip",
  ].includes(name);
}

function rewriteLocation(location, request, origin) {
  try {
    const base = new URL(request.url);
    const dest = new URL(location, origin);
    if (dest.origin === new URL(origin).origin) {
      dest.protocol = base.protocol;
      dest.host = base.host;
      return dest.toString();
    }
  } catch {}
  return location;
}

function rewriteSetCookie(raw) {
  return raw
    .split(";")
    .map((p) => p.trim())
    .filter((p) => p && !/^domain=/i.test(p))
    .join("; ");
}


function jobPathKind(pathname, method) {
  const p = pathname || "";
  const isChat =
    method === "POST" && (p === "/api/chat" || p.startsWith("/api/chat"));
  if (isChat) return "until-response";
  const isImageApi =
    p === "/api/image" ||
    p.startsWith("/api/image/") ||
    p.startsWith("/api/scene-images/") ||
    p === "/api/identity" ||
    p.startsWith("/api/identity/") ||
    p === "/api/case/still" ||
    p.startsWith("/api/case/stills/");
  if (!isImageApi) return null;
  // A starting POST must hold busy after the short 202/200 returns, so a
  // long gen is not killed mid-job by the 5-minute idle cron (~100s Runpod
  // proxy timeout is why these jobs are async + polled).
  if (method === "POST") return "hold";
  return "peek";
}


export async function releaseWhenBodyEnds(body, onEnd) {
  if (!body) {
    await onEnd();
    return { readable: null, done: Promise.resolve() };
  }
  const [toClient, toWatch] = body.tee();
  const done = (async () => {
    try {
      await toWatch.pipeTo(new WritableStream());
    } catch {
      // Client abort or proxy cancel still releases the in-flight hold.
    } finally {
      await onEnd();
    }
  })();
  return { readable: toClient, done };
}

async function proxyToUi(request, env, ctx, state) {
  const origin = uiOrigin(env, state);
  const inUrl = new URL(request.url);
  const target = new URL(inUrl.pathname + inUrl.search, origin + "/");
  const headers = new Headers();
  for (const [k, v] of request.headers) {
    if (hopHop(k.toLowerCase())) continue;
    if (k.toLowerCase() === "host") continue;
    headers.append(k, v);
  }
  headers.set("Host", new URL(origin).host);
  headers.set("X-Forwarded-Host", inUrl.host);
  headers.set("X-Forwarded-Proto", "https");
  const cookies = [];
  const wake = cookieValue(request, COOKIE_WAKE);
  if (wake) cookies.push(`${COOKIE_WAKE}=${wake}`);
  const ui = cookieValue(request, COOKIE_UI);
  if (ui) cookies.push(`${COOKIE_UI}=${ui}`);
  if (cookies.length) headers.set("Cookie", cookies.join("; "));

  const jobKind = jobPathKind(inUrl.pathname, request.method);
  const isChat = jobKind === "until-response";
  const now = Date.now();
  state.lastActivityMs = now;
  if (isChat || jobKind === "hold") state.busyUntilMs = now + 15 * 60 * 1000;
  state.idleArmed = true;
  await saveState(env, state);

  const init = {
    method: request.method,
    headers,
    redirect: "manual",
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = request.body;
    init.duplex = "half";
  }

  let res;
  try {
    res = await fetch(target, init);
  } catch {
    if (isChat) {
      state.busyUntilMs = Date.now();
      ctx.waitUntil(saveState(env, state));
    }
    // HTML wait pages must be 200: a 502 body is often shown as a black/blank
    // error screen in Safari and some mobile browsers.
    if (jobKind || inUrl.pathname.startsWith("/api/")) {
      return jsonResponse({ ok: false, ready: false, phase: "booting" }, 503);
    }
    return htmlResponse(waitPage("booting", gpuInfoFromState(state)), 200);
  }

  const out = new Headers();
  for (const [k, v] of res.headers) {
    const lk = k.toLowerCase();
    if (hopHop(lk) || lk === "set-cookie") continue;
    if (lk === "location") {
      out.set("Location", rewriteLocation(v, request, origin));
      continue;
    }
    out.append(k, v);
  }
  for (const c of readSetCookies(res)) {
    out.append("set-cookie", rewriteSetCookie(c));
  }
  if (!out.has("cache-control")) out.set("cache-control", "no-store");
  out.set("x-robots-tag", "noindex, nofollow");

  let outBody = res.body;
  if (isChat) {
    const hooked = await releaseWhenBodyEnds(res.body, async () => {
      state.lastActivityMs = Date.now();
      // Chat: clear the in-flight hold only after the stream body finishes.
      state.busyUntilMs = Date.now();
      await saveState(env, state);
    });
    outBody = hooked.readable;
    ctx.waitUntil(hooked.done);
  } else if (jobKind === "hold" || jobKind === "peek") {
    ctx.waitUntil(
      (async () => {
        state.lastActivityMs = Date.now();
        if (jobKind === "peek") {
          try {
            const ct = (res.headers.get("content-type") || "").toLowerCase();
            if (ct.includes("application/json")) {
              const j = await res.clone().json();
              const st = String(j.status || j.job_status || "");
              if (j.running || st === "queued" || st === "running") {
                state.busyUntilMs = Date.now() + 15 * 60 * 1000;
              } else if (st === "done" || st === "error" || st === "unavailable" || st === "blocked") {
                state.busyUntilMs = Date.now();
              }
            }
          } catch {}
        }
        // hold: keep busyUntilMs from the request start (do not clear here).
        await saveState(env, state);
      })(),
    );
  }

  const documentNav = isDocumentNavigation(request, {
    pathname: inUrl.pathname,
    jobKind,
  });
  if (documentNav) {
    const status = res.status;
    const ctype = res.headers.get("content-type") || "";
    const isRedirect = [301, 302, 303, 307, 308].includes(status);
    const cl = res.headers.get("content-length");
    let bodyLength = cl === "" || cl == null ? null : Number(cl);
    const looksBad =
      !isRedirect &&
      shouldReplaceOriginDocument({
        status,
        contentType: ctype,
        bodyLength: bodyLength === 0 ? 0 : bodyLength == null ? -1 : bodyLength,
        isRedirect,
      });
    // Peek when content-length is missing so an empty body cannot slip through.
    if (!isRedirect && (looksBad || bodyLength == null)) {
      const buf = await new Response(outBody ?? res.body).arrayBuffer();
      if (
        shouldReplaceOriginDocument({
          status,
          contentType: ctype,
          bodyLength: buf.byteLength,
          isRedirect,
        })
      ) {
        return htmlResponse(waitPage("booting", gpuInfoFromState(state)), 200);
      }
      return new Response(buf, {
        status: res.status,
        statusText: res.statusText,
        headers: out,
      });
    }
    if (looksBad) {
      return htmlResponse(waitPage("booting", gpuInfoFromState(state)), 200);
    }
  } else if ([502, 530, 503, 521, 522, 523, 524].includes(res.status)) {
    if (jobKind || inUrl.pathname.startsWith("/api/")) {
      return jsonResponse({ ok: false, ready: false, phase: "booting" }, 503);
    }
  }

  return new Response(outBody ?? res.body, {
    status: res.status,
    statusText: res.statusText,
    headers: out,
  });
}

async function maybeIdleStop(env) {
  const state = await loadState(env);
  if (!state.idleArmed) return { stopped: false, reason: "not_armed" };
  const now = Date.now();
  if (state.busyUntilMs && now < state.busyUntilMs) {
    return { stopped: false, reason: "in_flight" };
  }
  if (await originDownloadBusy(env, state)) {
    return { stopped: false, reason: "download" };
  }
  const last = state.lastActivityMs || state.wakeAt || 0;
  if (!last || now - last < idleMs(env, state)) {
    return { stopped: false, reason: "active" };
  }
  // Price-scaled idle on H100 is 60s; container start often takes longer.
  // Do not stop mid-boot until the UI has been ready, or 10 minutes have passed.
  const bootStart = Number(state.startAt || 0);
  if (!state.uiReadyAt && bootStart && now - bootStart < 10 * 60 * 1000) {
    return { stopped: false, reason: "booting_grace" };
  }
  const pod = await getPod(env, state);
  const status = publicPodStatus(pod.data).status.toUpperCase();
  if (["EXITED", "STOPPED"].includes(status)) {
    state.idleArmed = false;
    state.originSession = "";
    await saveState(env, state);
    return { stopped: false, reason: "already_stopped" };
  }
  if (!["RUNNING", "PROVISIONING", "STARTING"].includes(status)) {
    return { stopped: false, reason: "status" };
  }
  const act = await stopPod(env, state);
  state.idleArmed = false;
  state.originSession = "";
  state.uiReadyAt = 0;
  state.stoppedAt = Date.now();
  await saveState(env, state);
  return { stopped: act.ok || act.status === 409, reason: act.ok ? "ok" : "api" };
}


async function handleSetSecrets(request, env) {
  const auth = request.headers.get("Authorization") || "";
  const expect = "Bearer " + (env.UPDATE_KEY || "");
  if (!env.UPDATE_KEY || !(await pinMatches(auth, expect))) {
    return new Response("unauthorized", { status: 401, headers: STATE_HEADERS });
  }
  let body;
  try {
    body = await request.json();
  } catch {
    return new Response("bad json", { status: 400, headers: STATE_HEADERS });
  }
  const allowed = ["ACCESS_PIN", "RUNPOD_API_KEY", "JUPYTER_PASSWORD", "DEMO_PIN_HASHES", "XAI_API_KEY", "GROK_API_KEY"];
  const stored = [];
  for (const name of allowed) {
    if (typeof body[name] === "string" && body[name].length > 0) {
      await env.ORIGIN.put("secret:" + name, body[name]);
      stored.push(name);
    }
  }
  return jsonResponse({ ok: true, stored });
}

async function handleSetOrigin(request, env) {
  const auth = request.headers.get("Authorization") || "";
  const expect = "Bearer " + (env.UPDATE_KEY || "");
  if (!env.UPDATE_KEY || !(await pinMatches(auth, expect))) {
    return new Response("unauthorized", { status: 401, headers: STATE_HEADERS });
  }
  let body;
  try {
    body = await request.json();
  } catch {
    return new Response("bad json", { status: 400, headers: STATE_HEADERS });
  }
  const origin = String(body.origin || "")
    .trim()
    .replace(/\/$/, "");
  if (!allowedOrigin(origin)) {
    return new Response("invalid origin", { status: 400, headers: STATE_HEADERS });
  }
  await env.ORIGIN.put("url", origin);
  return jsonResponse({ ok: true });
}


async function issueAccountToken(env, account) {
  const exp = String(Math.floor(Date.now() / 1000) + SESSION_TTL_S);
  const id = String((account && account.id) || "owner");
  const mode = String((account && account.mode) || "companion");
  const payload = `${exp}.${id}.${mode}`;
  const sig = await hmacHex(sessionKey(env), "acct:" + payload);
  return `${payload}.${sig}`;
}

async function parseAccountToken(env, token) {
  if (!token || token.split(".").length < 4) return null;
  const parts = token.split(".");
  const sig = parts.pop();
  const payload = parts.join(".");
  const [exp, id, mode] = payload.split(".", 3);
  const n = Number(exp);
  if (!Number.isFinite(n) || n < Date.now() / 1000) return null;
  const expect = await hmacHex(sessionKey(env), "acct:" + payload);
  const a = new TextEncoder().encode(sig);
  const b = new TextEncoder().encode(expect);
  if (!equalBytes(a, b)) return null;
  if (id === "owner") return ownerAccount();
  const listed = accountById(id);
  if (listed && listed.id !== "owner") return { ...listed, mode: mode || listed.mode };
  return { id, mode: mode || "companion", label: id, nsfw: mode === "case" ? false : null };
}

function accountCookieHeader(token) {
  return `${COOKIE_ACCT}=${token}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${SESSION_TTL_S}`;
}

const COOKIE_OWNER_MODE = "nook_owner_mode";

function ownerModeCookieHeader(mode) {
  return `${COOKIE_OWNER_MODE}=${mode}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${SESSION_TTL_S}`;
}

async function baseAccountFromRequest(env, request) {
  const token = cookieValue(request, COOKIE_ACCT);
  const parsed = await parseAccountToken(env, token);
  return parsed || ownerAccount();
}

async function accountFromRequest(env, request) {
  const base = await baseAccountFromRequest(env, request);
  if (!base || base.id !== "owner") return base;
  const rawMode = String(cookieValue(request, COOKIE_OWNER_MODE) || "").trim().toLowerCase();
  if (rawMode === "case") {
    return {
      id: "owner-case",
      label: "主人（查案）",
      mode: "case",
      case_id: "sea-mist-inn",
      nsfw: false,
      can_switch_mode: true,
    };
  }
  return {
    ...base,
    play_style: rawMode === "story" ? "story" : "companion",
    can_switch_mode: true,
  };
}

async function resolveAccountFromPin(pin, env) {
  const ownerPin = await getSecret(env, "ACCESS_PIN");
  if (typeof ownerPin === "string" && ownerPin.trim() && (await pinMatches(pin, ownerPin))) {
    return ownerAccount();
  }
  const digest = await sha256Hex(String(pin || "").trim());
  const demo = lookupDemoAccount(digest);
  if (demo) return demo;
  return ownerAccount();
}

function nowHkt() {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Hong_Kong",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    })
      .format(new Date())
      .replace(",", "");
  } catch {
    return new Date().toISOString();
  }
}

async function kvJson(env, key, fallback) {
  try {
    const raw = await env.ORIGIN.get(key);
    if (!raw) return fallback;
    const obj = JSON.parse(raw);
    return obj == null ? fallback : obj;
  } catch {
    return fallback;
  }
}

async function kvPutJson(env, key, value) {
  await env.ORIGIN.put(key, JSON.stringify(value));
}

function historyKey(account) {
  return "offpod:history:" + ((account && account.id) || "owner");
}
function settingsKey(account) {
  return "offpod:settings:" + ((account && account.id) || "owner");
}
function openingKey(account) {
  return "offpod:openingSeen:" + ((account && account.id) || "owner");
}
function jobKey(id) {
  return "offpod:job:" + id;
}
function sceneStateKey(account) {
  return "offpod:scene:" + ((account && account.id) || "owner");
}

/** Hidden short-scene state for off-pod 現場手記 (defaults when nothing stored). */
async function loadOffpodSceneState(env, account) {
  const saved = await kvJson(env, sceneStateKey(account), null);
  return sanitizeSceneState(saved);
}

async function offpodStoryStatus(env, account) {
  if (account && account.mode === "case") return null;
  return companionPanel(await loadOffpodSceneState(env, account));
}

/**
 * Parse a trailing <nook_state> JSON sidecar from a Grok reply, merge it into
 * the KV scene state, and return the visible text plus the public 現場手記
 * panel. Never starts a GPU.
 */
async function applyOffpodStorySidecar(env, account, rawText) {
  const { visible, delta } = stripStateSidecar(rawText);
  if (account && account.mode === "case") return { visible, storyStatus: null };
  let scene = await loadOffpodSceneState(env, account);
  if (delta) {
    scene = mergeSceneState(scene, delta);
    await kvPutJson(env, sceneStateKey(account), scene);
  }
  return { visible, storyStatus: companionPanel(scene) };
}

async function loadHistory(env, account) {
  const data = await kvJson(env, historyKey(account), { messages: [] });
  return Array.isArray(data.messages) ? data.messages : [];
}

async function saveHistory(env, account, messages) {
  const trimmed = (messages || []).slice(-80);
  await kvPutJson(env, historyKey(account), { messages: trimmed });
}

async function loadSettings(env, account) {
  const saved = await kvJson(env, settingsKey(account), null);
  return { ...defaultSettings(account), ...(saved && typeof saved === "object" ? saved : {}) };
}

let gpuWakeInFlight = null;

async function requestGpuWake(env, state, { force = false } = {}) {
  state.gpuRequested = true;
  state.idleArmed = true;
  state.lastActivityMs = Date.now();
  if (!state.startAt) state.startAt = Date.now();
  // Persist the request before talking to Runpod so /api/status does not
  // still look deferred if wakeOrCreate throws or is still in flight.
  await saveState(env, state);
  const now = Date.now();
  if (!force && (runpodStartBlockedByLock(state, now) || isGpuWakeLocked(state, now))) {
    return { phase: "starting", locked: true };
  }
  if (gpuWakeInFlight && !force) {
    return { phase: "starting", locked: true };
  }
  const run = (async () => {
    try {
      const result = await wakeOrCreate(env, state, { force });
      if (result && (result.phase === "no_capacity" || result.phase === "error")) {
        state.lastStartPhase = result.phase;
      }
      await saveState(env, state);
      return result;
    } catch (err) {
      state.lastStartPhase = state.lastStartPhase || "error";
      try {
        await saveState(env, state);
      } catch {}
      throw err;
    }
  })();
  gpuWakeInFlight = run;
  try {
    return await run;
  } finally {
    if (gpuWakeInFlight === run) gpuWakeInFlight = null;
  }
}

function gpuJobKind(pathname, payload) {
  if (payload && payload.wake_only) return "wake";
  if (pathname === "/api/writer" || pathname === "/api/writers") return "wake";
  if (pathname === "/api/chat" || (pathname && pathname.startsWith("/api/chat")) || pathname === "/api/case/talk") {
    return "chat";
  }
  return "image";
}

function gpuFailBody(job, phase) {
  const message = gpuStatusMessage(phase);
  return {
    ok: false,
    pending: false,
    gpu_starting: false,
    job_id: job && job.id,
    status: phase,
    phase,
    message,
    error: message,
    live_nook_untouched: true,
  };
}

async function readJsonClone(request) {
  const ctype = (request.headers.get("content-type") || "").toLowerCase();
  if (request.method === "GET" || request.method === "HEAD" || !ctype.includes("application/json")) {
    return { payload: null, request };
  }
  const buf = await request.arrayBuffer();
  let payload = null;
  try {
    const parsed = JSON.parse(new TextDecoder().decode(buf) || "{}");
    if (parsed && typeof parsed === "object") payload = parsed;
  } catch {}
  return { payload, request: new Request(request, { body: buf, duplex: "half" }) };
}

function serveAsset(pathname, extra = {}) {
  const asset = lookupAsset(pathname);
  if (!asset) return null;
  return new Response(asset.body, {
    status: asset.status || 200,
    headers: {
      "content-type": asset.contentType,
      ...STATE_HEADERS,
      ...extra,
    },
  });
}

function serveAppDocument(pathname, account) {
  let path = pathname || "/";
  if (path === "/favicon.ico") {
    return new Response(null, { status: 204, headers: STATE_HEADERS });
  }
  if (path === "/" || path === "/index.html") {
    if (account && account.mode === "case") {
      return new Response(null, {
        status: 302,
        headers: { ...STATE_HEADERS, "content-type": "text/html; charset=utf-8", location: "/case" },
      });
    }
    path = "/index.html";
  } else if (path === "/case" || path === "/case.html") {
    if (!account || account.mode !== "case") {
      return new Response(null, {
        status: 302,
        headers: { ...STATE_HEADERS, "content-type": "text/html; charset=utf-8", location: "/" },
      });
    }
    path = "/case.html";
  }
  const res = serveAsset(path);
  if (res) return res;
  return htmlResponse(pinPage("頁面暫時未備齊。"), 404);
}

function pendingGpuBody(job, phase, extra = {}) {
  return {
    ok: true,
    pending: true,
    gpu_starting: true,
    job_id: job && job.id,
    status: "queued",
    phase: phase || "starting",
    message: gpuStatusMessage(phase || "starting"),
    live_nook_untouched: true,
    ...extra,
  };
}

async function putJob(env, job) {
  await env.ORIGIN.put(jobKey(job.id), JSON.stringify(job), { expirationTtl: 60 * 60 });
  return job;
}

async function getJob(env, id) {
  return kvJson(env, jobKey(id), null);
}


function storedImageKey(id) {
  return "offpod:img:" + id;
}
function offpodIdentityKey(account) {
  return "offpod:identity:" + ((account && account.id) || "owner");
}
function candidateJobKey(account) {
  return "offpod:candjob:" + ((account && account.id) || "owner");
}

async function hordeKeyFromEnv(env) {
  for (const name of ["HORDE_API_KEY", "AI_HORDE_API_KEY"]) {
    const val = (await getSecret(env, name)) || "";
    const trimmed = String(val).trim();
    if (trimmed) return trimmed;
  }
  return HORDE_ANONYMOUS_KEY;
}

async function putStoredImage(env, id, bytes, contentType) {
  const body = bytes instanceof ArrayBuffer ? bytes : bytes.buffer ? bytes : bytes;
  await env.ORIGIN.put(storedImageKey(id), body, {
    expirationTtl: 60 * 60 * 24,
    metadata: { contentType: contentType || "image/jpeg" },
  });
}

async function getStoredImage(env, id) {
  if (!id || !env.ORIGIN) return null;
  if (typeof env.ORIGIN.getWithMetadata === "function") {
    const got = await env.ORIGIN.getWithMetadata(storedImageKey(id), { type: "arrayBuffer" });
    if (got && got.value) {
      return {
        bytes: got.value,
        contentType: (got.metadata && got.metadata.contentType) || "image/jpeg",
      };
    }
    return null;
  }
  const value = await env.ORIGIN.get(storedImageKey(id), { type: "arrayBuffer" });
  if (!value) return null;
  return { bytes: value, contentType: "image/jpeg" };
}

function sceneImageIdFromPath(pathname) {
  const m = String(pathname || "").match(/^\/api\/scene-images\/([^/]+?)\.(?:jpg|jpeg|png|webp)$/i);
  return m ? decodeURIComponent(m[1]) : null;
}

async function serveStoredImage(env, account, pathname) {
  let imageId = sceneImageIdFromPath(pathname);
  if (!imageId && (pathname === "/api/identity/portrait.jpg" || pathname === "/api/identity/portrait")) {
    const ident = await kvJson(env, offpodIdentityKey(account), null);
    imageId = ident && ident.image_id;
  }
  if (!imageId) return null;
  const stored = await getStoredImage(env, imageId);
  if (!stored) return null;
  return new Response(stored.bytes, {
    status: 200,
    headers: {
      "content-type": stored.contentType || "image/jpeg",
      "cache-control": "private, max-age=300",
      ...STATE_HEADERS,
    },
  });
}

async function applyOffpodIdentity(env, account, body) {
  const ident = await kvJson(env, offpodIdentityKey(account), null);
  if (ident && ident.has_portrait && body) {
    body.identity = {
      ready_for_scene: true,
      has_portrait: true,
      message: "已記住呢個樣貌。而家可以出「呢個場面」。",
      character_id: ident.character_id || "lin_wanqing",
    };
  }
  return body;
}

async function handleOffpodKeep(env, account, payload) {
  const candJobId = await env.ORIGIN.get(candidateJobKey(account));
  if (!candJobId) return null;
  const job = await getJob(env, candJobId);
  if (!job || !Array.isArray(job.candidates) || !job.candidates.length) return null;
  const wanted = payload && payload.candidate_id;
  const pick = job.candidates.find((c) => c.id === wanted) || job.candidates[0];
  if (!pick || !pick.id) return null;
  const ident = {
    has_portrait: true,
    ready_for_scene: true,
    image_id: pick.id,
    url: "/api/identity/portrait.jpg",
    character_id: job.character_id || "lin_wanqing",
    candidate_id: pick.id,
  };
  await kvPutJson(env, offpodIdentityKey(account), ident);
  return jsonResponse({
    ok: true,
    has_portrait: true,
    ready_for_scene: true,
    message: "已記住呢個樣貌。而家可以出「呢個場面」。",
    character_id: ident.character_id,
    candidate_id: pick.id,
  });
}

async function persistFreeResult(env, account, job, result) {
  const images = result.images || [];
  const publicImages = [];
  const candidates = [];
  for (let i = 0; i < images.length; i++) {
    const img = images[i];
    const id = job.kind === "candidates" || images.length > 1 ? `c${i}-${job.id}` : job.id;
    const ext = (img.contentType || "").includes("png")
      ? "png"
      : (img.contentType || "").includes("webp")
        ? "webp"
        : "jpg";
    const url = `/api/scene-images/${id}.${ext}`;
    await putStoredImage(env, id, img.bytes, img.contentType);
    publicImages.push({ url, id });
    if (job.kind === "candidates") candidates.push({ id, url });
  }
  job.status = "done";
  job.pending = false;
  job.phase = "done";
  job.provider = result.provider;
  job.message = freeImageMessage("success");
  job.image_url = (publicImages[0] && publicImages[0].url) || null;
  job.images = publicImages;
  job.candidates = candidates;
  job.character_id = result.character_id || job.character_id;
  job.backend_mode = result.provider;
  if (job.kind === "candidates" && candidates.length) {
    await env.ORIGIN.put(candidateJobKey(account), job.id, { expirationTtl: 60 * 60 * 24 });
  }
  await putJob(env, job);
  return job;
}

async function advanceFreeJob(env, state, job, ctx, account, { allowGpuWake = true } = {}) {
  if (!job || job.gpu_fallback || job.status === "done" || job.status === "error") return job;
  if (job.freeLockUntil && Date.now() < job.freeLockUntil) return job;
  job.freeLockUntil = Date.now() + 25000;
  job.status = "running";
  await putJob(env, job);
  try {
    const result = await runFreeImagePipeline(
      {
        kind: job.kind || "scene",
        hint: (job.payload && job.payload.hint) || "",
        nsfwOn: job.nsfwOn !== false,
        cover: !!(job.payload && job.payload.cover),
        apiKey: await hordeKeyFromEnv(env),
        hordeId: job.hordeId || undefined,
        onStatus: async (tick) => {
          job.phase = tick.phase || job.phase;
          job.provider = tick.phase === "horde_wait" ? "horde" : tick.phase || job.provider;
          job.message = tick.message || job.message;
          if (tick.id) job.hordeId = tick.id;
          await putJob(env, job);
        },
      },
    );
    if (result && result.ok) {
      return persistFreeResult(env, account, job, result);
    }
    if (!allowGpuWake) {
      job.status = "error";
      job.phase = "error";
      job.pending = false;
      job.freeLockUntil = 0;
      job.error = "免費出圖暫時忙碌（Pollinations 冷卻／Horde 排隊過長），請稍候再撳「呢個場面」試一次。";
      job.message = job.error;
      await putJob(env, job);
      return job;
    }
    job.gpu_fallback = true;
    job.free_image = true;
    job.phase = "starting";
    job.status = "queued";
    job.message = freeImageMessage("fallback");
    job.freeLockUntil = 0;
    await putJob(env, job);
    try {
      await requestGpuWake(env, state);
    } catch {}
    return job;
  } catch {
    if (!allowGpuWake) {
      job.status = "error";
      job.phase = "error";
      job.pending = false;
      job.freeLockUntil = 0;
      job.error = "免費出圖暫時連唔到，請稍候再撳「呢個場面」試一次。";
      job.message = job.error;
      await putJob(env, job);
      return job;
    }
    job.gpu_fallback = true;
    job.phase = "starting";
    job.status = "queued";
    job.message = freeImageMessage("fallback");
    job.freeLockUntil = 0;
    await putJob(env, job);
    try {
      await requestGpuWake(env, state);
    } catch {}
    return job;
  } finally {
    if (job && !job.gpu_fallback && job.status !== "done" && job.status !== "error") {
      job.freeLockUntil = 0;
      await putJob(env, job);
    }
  }
}

async function handleFreeJobPoll(env, state, job, ctx, account) {
  // Status-only with respect to the GPU: a poll may resume the free-image
  // pipeline (Pollinations / Horde, no card) if its lock expired, but it
  // passes allowGpuWake: false so a fallback recorded from a poll never
  // calls requestGpuWake. The POST that created the job owns the GPU wake.
  if (job.status !== "done" && job.status !== "error" && !job.gpu_fallback) {
    if (!job.freeLockUntil || Date.now() >= job.freeLockUntil) {
      const opts = { allowGpuWake: false };
      if (ctx && ctx.waitUntil) ctx.waitUntil(advanceFreeJob(env, state, job, ctx, account, opts).catch(() => {}));
      else await advanceFreeJob(env, state, job, ctx, account, opts);
      job = (await getJob(env, job.id)) || job;
    }
  }
  if (job.gpu_fallback) {
    return handleJobPoll(env, state, job.id, ctx);
  }
  return jsonResponse(publicFreeJob(job));
}

async function handleFreeImagePost(env, state, account, pathname, payload, ctx, settings) {
  const hint = (payload && payload.hint) || "";
  if (looksDisallowed(hint)) {
    return jsonResponse({ ok: false, status: "blocked", error: REFUSAL_TEXT, free_image: true }, 403);
  }
  const kind = jobKindFromPath(pathname);
  const job = await putJob(env, {
    id: newJobId(),
    kind,
    path: pathname,
    payload: payload || {},
    status: "queued",
    phase: "pollinations",
    provider: "pollinations",
    free_image: true,
    gpu_fallback: false,
    nsfwOn: !(settings && settings.nsfw === false),
    message: freeImageMessage("pollinations"),
    createdAt: Date.now(),
    accountId: account && account.id,
    character_id: "lin_wanqing",
  });
  if (ctx && ctx.waitUntil) {
    ctx.waitUntil(advanceFreeJob(env, state, job, ctx, account).catch(() => {}));
  } else {
    await advanceFreeJob(env, state, job, ctx, account);
  }
  const latest = (await getJob(env, job.id)) || job;
  if (latest.gpu_fallback) {
    return jsonResponse(
      pendingGpuBody(latest, "starting", { free_failed: true, free_image: true, message: freeImageMessage("fallback") }),
      202,
    );
  }
  return jsonResponse(publicFreeJob(latest), 202);
}


/**
 * GET / HEAD /api/jobs/:id and /api/image/jobs/:id.
 * Status-only query. Never calls requestGpuWake / wakeOrCreate / startPod /
 * createPickedPod. It reports the stored job and, read-only, whether the
 * display card is ready or a wake is already in progress, so the client
 * keeps showing 「顯示卡開緊」 instead of being overwritten.
 */
async function handleJobStatusPoll(env, state, req, ctx, account, inUrl) {
  const m = inUrl.pathname.match(/^\/api\/(?:image\/)?jobs\/([^/]+)\/?$/);
  const jobId = m ? decodeURIComponent(m[1]) : "";
  const existing = jobId ? await getJob(env, jobId) : null;
  if (existing) {
    if (existing.free_image && !existing.gpu_fallback) {
      return handleFreeJobPoll(env, state, existing, ctx, account);
    }
    return handleJobPoll(env, state, existing.id, ctx);
  }
  // Not a Worker-side job. If the pod UI is already up, the job may live on
  // the pod (for example an image job created while the card was running):
  // proxy the status read only. checkUi is a read-only probe; no wake.
  let ready = false;
  try {
    ready = await checkUi(env, state);
  } catch {
    ready = false;
  }
  if (ready) return proxyToUi(req, env, ctx, state);
  return jsonResponse({ ok: false, error: "找不到呢個工作。" }, 404);
}

function newJobId() {
  if (globalThis.crypto && crypto.randomUUID) return crypto.randomUUID();
  return "job-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
}

async function handleJobPoll(env, state, jobId, ctx) {
  const job = await getJob(env, jobId);
  if (!job) {
    return jsonResponse({ ok: false, error: "找不到呢個工作。" }, 404);
  }
  let ready = false;
  try {
    ready = await checkUi(env, state);
  } catch {
    ready = false;
  }
  if (!ready) {
    let phase = "starting";
    if (state.lastStartPhase === "no_capacity" || state.lastStartPhase === "error") {
      phase = state.lastStartPhase;
    } else {
      try {
        const pod = await getPod(env, state);
        const status = publicPodStatus(pod.data).status.toUpperCase();
        phase = phaseFromPod(status, false, false);
        if (["EXITED", "STOPPED"].includes(status)) phase = state.lastStartPhase || "starting";
      } catch {}
    }
    if (phase === "no_capacity" || phase === "error") {
      job.phase = phase;
      job.status = phase;
      job.message = gpuStatusMessage(phase);
      await putJob(env, job);
      return jsonResponse(gpuFailBody(job, phase));
    }
    job.phase = phase;
    job.message = gpuStatusMessage(phase);
    await putJob(env, job);
    return jsonResponse(pendingGpuBody(job, phase));
  }
  if (job.kind === "wake") {
    job.status = "done";
    job.phase = "ready";
    job.message = gpuStatusMessage("ready");
    job.pending = false;
    job.gpu_starting = false;
    await putJob(env, job);
    return jsonResponse({
      ok: true,
      status: "done",
      phase: "ready",
      message: job.message,
      job_id: job.id,
    });
  }
  if (ready && !job.originJobId && job.status !== "done") {
    return jsonResponse({
      ok: true,
      status: "retry",
      retry: true,
      job_id: job.id,
      phase: "ready",
      message: "顯示卡已就緒。",
    });
  }
  if (job.originJobId) {
    try {
      const origin = uiOrigin(env, state);
      const res = await fetch(origin + "/api/image/jobs/" + job.originJobId, {
        headers: { accept: "application/json", "cache-control": "no-store" },
      });
      const data = await res.json().catch(() => ({}));
      return jsonResponse({ ...data, job_id: job.id, origin_job_id: job.originJobId });
    } catch {
      return jsonResponse({ ...job, ok: true, status: "running", message: "出緊圖……", phase: "generating" });
    }
  }
  if (job.kind === "chat") {
    if (job.status === "done" || job.status === "error") {
      return jsonResponse(job);
    }
    ctx.waitUntil(forwardChatJob(env, state, job).catch(() => {}));
    return jsonResponse({
      ...job,
      ok: true,
      status: "running",
      phase: "booting",
      message: "顯示卡已開，本機 7B 撰寫中……",
    });
  }
  ctx.waitUntil(forwardImageJob(env, state, job).catch(() => {}));
  return jsonResponse({
    ...pendingGpuBody(job, "booting"),
    message: "顯示卡已開，出緊圖……",
    phase: "generating",
    status: "running",
  });
}

async function forwardImageJob(env, state, job) {
  try {
    await ensureOriginSession(env, state);
    const origin = uiOrigin(env, state);
    const headers = { accept: "application/json", "content-type": "application/json" };
    if (state.originSession) headers.Cookie = `${COOKIE_UI}=${state.originSession}`;
    const res = await fetch(origin + (job.path || "/api/image"), {
      method: "POST",
      headers,
      body: JSON.stringify(job.payload || {}),
    });
    const data = await res.json().catch(() => ({}));
    if (data && data.job_id) {
      job.originJobId = data.job_id;
      job.status = "running";
      job.message = data.message || "出緊圖……";
    } else if (data && data.status) {
      Object.assign(job, data);
    } else {
      job.status = "error";
      job.error = (data && data.error) || "出圖工作開唔到。";
    }
  } catch (err) {
    job.status = "error";
    job.error = "顯示卡已開但轉送出圖失敗，請再試。";
  }
  await putJob(env, job);
}

async function forwardChatJob(env, state, job) {
  try {
    await ensureOriginSession(env, state);
    const origin = uiOrigin(env, state);
    const headers = { accept: "application/json", "content-type": "application/json" };
    if (state.originSession) headers.Cookie = `${COOKIE_UI}=${state.originSession}`;
    const res = await fetch(origin + (job.path || "/api/chat"), {
      method: "POST",
      headers,
      body: JSON.stringify(job.payload || {}),
    });
    const data = await res.json().catch(() => ({}));
    if (data && (data.text || data.ok !== false)) {
      Object.assign(job, data, { status: "done", pending: false, gpu_starting: false });
    } else {
      job.status = "error";
      job.error = (data && data.error) || "本機 7B 回覆失敗。";
    }
  } catch {
    job.status = "error";
    job.error = "顯示卡已開但本機 7B 暫時用唔到，可改用 Grok 主筆。";
  }
  await putJob(env, job);
}

function sseResponse(chunks) {
  return new Response(chunks, {
    status: 200,
    headers: {
      "content-type": "text/event-stream; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
      "x-robots-tag": "noindex, nofollow",
    },
  });
}

async function handleGrokChat(request, env, account, payload) {
  const message = String((payload && (payload.message || payload.text)) || "").trim();
  if (!message) return jsonResponse({ ok: false, error: "empty message" }, 400);
  if (message.length > 4000) return jsonResponse({ ok: false, error: "message too long" }, 400);
  const wantsStream =
    (request.headers.get("accept") || "").toLowerCase().includes("text/event-stream") ||
    payload.stream === true ||
    payload.stream === "1" ||
    payload.stream === "true";

  if (looksDisallowed(message)) {
    const body = grokClientPayload(REFUSAL_TEXT, { path: "guard_refuse" });
    if (!wantsStream) return jsonResponse(body);
    return sseResponse(formatSse("status", { text: "對緊稿……", stage: "start" }) + formatSse("done", body));
  }

  const probe = await xaiKeyFromEnv(getSecret, env);
  if (!probe.present) {
    const body = gatedChatPayload();
    if (!wantsStream) return jsonResponse(body, 200);
    return sseResponse(formatSse("error", body));
  }

  const history = await loadHistory(env, account);
  const messages = [];
  for (const item of history.slice(-16)) {
    const role = item.role === "assistant" ? "assistant" : "user";
    const text = item.text || item.content || "";
    if (text) messages.push({ role, content: text });
  }
  messages.push({ role: "user", content: message });

  const playStyle =
    String((payload && payload.play_style) || (account && account.play_style) || "companion")
      .trim()
      .toLowerCase() === "story"
      ? "story"
      : "companion";
  const storySystem =
    playStyle === "story" && (!account || account.mode !== "case")
      ? (buildXaiBody({ messages: [] }).messages[0].content || "") + "\n\n" + STORY_MODE_PROMPT
      : undefined;

  const key = await getSecret(env, probe.name);
  let upstream;
  try {
    upstream = await fetch(XAI_URL, {
      method: "POST",
      headers: {
        authorization: "Bearer " + key,
        "content-type": "application/json",
      },
      body: JSON.stringify(buildXaiBody({ system: storySystem, messages, stream: wantsStream })),
    });
  } catch {
    return jsonResponse({ ok: false, error: "暫時連唔到 Grok，請稍後再試。", offpod: true }, 502);
  }
  if (!upstream.ok) {
    return jsonResponse(
      { ok: false, error: "Grok 主筆暫時回覆唔到，請稍後再試。", offpod: true, status: upstream.status },
      502,
    );
  }

  if (!wantsStream) {
    const data = await upstream.json().catch(() => ({}));
    const text =
      (((data.choices || [])[0] || {}).message || {}).content ||
      (((data.choices || [])[0] || {}).text || "") ||
      "";
    const stripped = stripStoryChoices(String(text || ""));
    const { visible, storyStatus } = await applyOffpodStorySidecar(env, account, stripped.visible);
    const rec = grokClientPayload(visible || "（空白回覆）");
    if (storyStatus) rec.story_status = storyStatus;
    if (stripped.choices.length) rec.story_choices = stripped.choices;
    else if (playStyle === "story" && (!account || account.mode !== "case")) {
      rec.story_choices = defaultStoryChoices(Math.floor(history.length / 2));
    }
    if (visible) {
      history.push({ role: "user", text: message });
      history.push({ role: "assistant", text: visible, path: "grok_write" });
      await saveHistory(env, account, history);
    }
    return jsonResponse(rec);
  }

  const encoder = new TextEncoder();
  let acc = "";
  const stream = new ReadableStream({
    async start(controller) {
      controller.enqueue(encoder.encode(formatSse("status", { text: "Grok 主筆撰寫中……", stage: "grok_write" })));
      try {
        const reader = upstream.body.getReader();
        const decoder = new TextDecoder();
        let buf = "";
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
          let idx;
          while ((idx = buf.indexOf("\n\n")) >= 0) {
            const raw = buf.slice(0, idx);
            buf = buf.slice(idx + 2);
            for (const line of raw.split("\n")) {
              if (!line.startsWith("data:")) continue;
              const dataRaw = line.slice(5).trim();
              if (!dataRaw || dataRaw === "[DONE]") continue;
              let obj = null;
              try {
                obj = JSON.parse(dataRaw);
              } catch {
                continue;
              }
              const delta =
                ((((obj.choices || [])[0] || {}).delta || {}).content) ||
                ((((obj.choices || [])[0] || {}).message || {}).content) ||
                "";
              if (delta) {
                acc += delta;
                controller.enqueue(encoder.encode(formatSse("delta", { text: delta })));
              }
            }
          }
        }
      } catch {
        // fall through and finish with whatever we have
      }
      const stripped = stripStoryChoices(acc.trim());
      const { visible, storyStatus } = await applyOffpodStorySidecar(env, account, stripped.visible);
      const done = grokClientPayload(visible || "（空白回覆）");
      if (storyStatus) done.story_status = storyStatus;
      if (stripped.choices.length) done.story_choices = stripped.choices;
      else if (playStyle === "story" && (!account || account.mode !== "case")) {
        done.story_choices = defaultStoryChoices(Math.floor(history.length / 2));
      }
      if (visible) {
        history.push({ role: "user", text: message });
        history.push({ role: "assistant", text: visible, path: "grok_write" });
        await saveHistory(env, account, history);
      }
      if (storyStatus) {
        controller.enqueue(encoder.encode(formatSse("story_status", storyStatus)));
      }
      controller.enqueue(encoder.encode(formatSse("done", done)));
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: {
      "content-type": "text/event-stream; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
      "x-robots-tag": "noindex, nofollow",
    },
  });
}

async function handleOffpodApi(request, env, account, pathname, payload, ctx) {
  const method = request.method.toUpperCase();

  if (pathname === "/api/login" && method === "POST") {
    const pin = payload && typeof payload.pin === "string" ? payload.pin : "";
    if (!(await pinAccepted(pin, await getSecret(env, "ACCESS_PIN"), await getSecret(env, "DEMO_PIN_HASHES")))) {
      return jsonResponse({ ok: false, error: "通行碼不正確" }, 403);
    }
    const acc = await resolveAccountFromPin(pin, env);
    const cookie = accountCookieHeader(await issueAccountToken(env, acc));
    const cookies = [cookie];
    try {
      const state = await loadState(env);
      if (await checkUi(env, state)) {
        const origin = uiOrigin(env, state);
        const res = await fetch(origin + "/api/login", {
          method: "POST",
          headers: { "content-type": "application/json", accept: "application/json" },
          body: JSON.stringify({ pin }),
        });
        for (const raw of readSetCookies(res)) {
          cookies.push(rewriteSetCookie(raw));
        }
      }
    } catch {}
    return jsonResponse({ ok: true, mode: acc.mode || "companion", account_id: acc.id }, 200, {
      "set-cookie": cookies,
    });
  }

  if (pathname === "/api/status" && method === "GET") {
    const settings = await loadSettings(env, account);
    const history = await loadHistory(env, account);
    const openingSeen = !!(await env.ORIGIN.get(openingKey(account)));
    const probe = await xaiKeyFromEnv(getSecret, env);
    const state = await loadState(env);
    let gpu = { phase: "deferred", requested: !!state.gpuRequested, ready: false };
    if (state.gpuRequested) {
      try {
        const ready = await checkUi(env, state);
        const pod = await getPod(env, state);
        const status = publicPodStatus(pod.data).status.toUpperCase();
        let phase = ready ? "ready" : phaseFromPod(status, ready, false);
        if (!ready && (state.lastStartPhase === "no_capacity" || state.lastStartPhase === "error")) {
          phase = state.lastStartPhase;
        } else if (!ready && (phase === "stopped" || phase === "error") && state.lastStartPhase) {
          phase = state.lastStartPhase;
        }
        gpu = {
          phase,
          requested: true,
          ready,
          gpuName: gpuInfoFromState(state, pod && pod.data).gpuName,
        };
      } catch {
        const phase =
          state.lastStartPhase === "no_capacity" || state.lastStartPhase === "error"
            ? state.lastStartPhase
            : "starting";
        gpu = { phase, requested: true, ready: false };
      }
    }
    const statusBody = offpodStatus({
      account,
      settings,
      historyTurns: history.filter((m) => m.role === "user").length,
      xaiPresent: probe.present,
      gpu,
      openingSeen,
      nowHkt: nowHkt(),
      storyStatus: await offpodStoryStatus(env, account),
    });
    await applyOffpodIdentity(env, account, statusBody);
    return jsonResponse(statusBody);
  }

  if (pathname === "/api/writers" && method === "GET") {
    const probe = await xaiKeyFromEnv(getSecret, env);
    return jsonResponse({ ok: true, writers: publicWriters(), xai_api: probe.present, offpod: true });
  }

  if (pathname === "/api/writer" && method === "POST") {
    const writer = normalizeWriter(payload && (payload.writer || payload.model));
    if (writer !== "local") {
      return jsonResponse({ ok: true, writer, deferredGpu: true, message: gpuStatusMessage("deferred") });
    }
    // Safety net: never return a fake "starting" body without actually waking.
    const state = await loadState(env);
    if (ctx && ctx.waitUntil) {
      ctx.waitUntil(requestGpuWake(env, state).catch(() => {}));
    } else {
      try {
        await requestGpuWake(env, state);
      } catch {}
    }
    const job = await putJob(env, {
      id: newJobId(),
      kind: "wake",
      path: pathname,
      payload: payload || { writer: "local" },
      status: "queued",
      phase: "starting",
      createdAt: Date.now(),
      accountId: account && account.id,
    });
    return jsonResponse(pendingGpuBody(job, "starting", { writer: "local" }), 202);
  }

  if (pathname === "/api/history" && method === "GET") {
    const messages = await loadHistory(env, account);
    if (account.mode === "case") {
      return jsonResponse({ ok: true, nsfw: false, messages, history_turns: messages.length });
    }
    return jsonResponse({ ok: true, messages });
  }

  if (pathname === "/api/settings" && method === "POST") {
    const settings = await loadSettings(env, account);
    if (payload && typeof payload === "object") {
      if (typeof payload.nsfw === "boolean") settings.nsfw = payload.nsfw;
      if (typeof payload.auto_image === "boolean") settings.auto_image = payload.auto_image;
      if (typeof payload.cover === "boolean") settings.cover = payload.cover;
      if (typeof payload.style === "string") settings.style = payload.style;
    }
    await kvPutJson(env, settingsKey(account), settings);
    return jsonResponse(settings);
  }

  if ((pathname === "/api/opening-done" || pathname === "/api/case/opening-done") && method === "POST") {
    await env.ORIGIN.put(openingKey(account), "1");
    return jsonResponse({ ok: true });
  }

  if (pathname === "/api/reset" && method === "POST") {
    await saveHistory(env, account, []);
    await env.ORIGIN.delete(openingKey(account));
    // 開新對話 starts a new scene: drop the off-pod 現場手記 scene state too.
    await env.ORIGIN.delete(sceneStateKey(account));
    if (account.mode === "case") {
      const view = initialCasePublic();
      return jsonResponse({ ok: true, state: view, illustrated_opening: view && view.illustrated_opening });
    }
    return jsonResponse({
      ok: true,
      mode: "companion",
      illustrated_opening: companionOpening(),
      story_status: await offpodStoryStatus(env, account),
    });
  }

  if (pathname === "/api/ime") {
    return jsonResponse({ ok: false, label: "", remote: true });
  }

  if (pathname === "/api/mode" && method === "POST") {
    const base = await baseAccountFromRequest(env, request);
    if (!base || base.id !== "owner") {
      return jsonResponse({ ok: false, error: "呢個示範戶口只開放解謎模式。", nsfw: false }, 403);
    }
    const target = String((payload && payload.mode) || "companion").trim().toLowerCase();
    if (!["companion", "story", "case"].includes(target)) {
      return jsonResponse({ ok: false, error: "未知嘅模式。" }, 400);
    }
    return jsonResponse(
      {
        ok: true,
        mode: target === "case" ? "case" : "companion",
        play_style: target,
        redirect: target === "case" ? "/case" : "/",
        can_switch_mode: true,
      },
      200,
      { "set-cookie": ownerModeCookieHeader(target) },
    );
  }

  if (pathname === "/api/case" && method === "GET") {
    if (!account || account.mode !== "case") {
      return jsonResponse({ ok: false, error: "呢個戶口唔係案件模式。" }, 404);
    }
    const view = initialCasePublic();
    const settings = await loadSettings(env, account);
    if (typeof settings.auto_image === "boolean") view.auto_image = settings.auto_image;
    const inspected = await kvJson(env, "offpod:caseinspect:" + account.id, []);
    const inspSet = new Set(Array.isArray(inspected) ? inspected : []);
    view.inspections = OFFPOD_INSPECTIONS.map((s) => ({
      id: s.id,
      act: s.act,
      label: s.label,
      location: s.location,
      inspected: inspSet.has(s.id),
    }));
    view.clues = OFFPOD_INSPECTIONS.filter((s) => inspSet.has(s.id)).map((s) => ({
      id: s.clue_id,
      name: s.clue_name,
      detail: s.clue_detail,
    }));
    if (account.can_switch_mode) view.can_switch_mode = true;
    return jsonResponse(view);
  }

  if (pathname === "/api/case/inspect" && method === "POST") {
    if (!account || account.mode !== "case") {
      return jsonResponse({ ok: false, error: "呢個戶口唔係案件模式。" }, 404);
    }
    const spotId = String((payload && payload.spot_id) || "").trim();
    const spot = OFFPOD_INSPECTIONS.find((s) => s.id === spotId);
    if (!spot) {
      return jsonResponse({ ok: false, error: "而家仲未搜查到呢個位置。", nsfw: false }, 400);
    }
    const key = "offpod:caseinspect:" + account.id;
    const prev = await kvJson(env, key, []);
    const list = Array.isArray(prev) ? prev : [];
    const already = list.includes(spot.id);
    if (!already) {
      list.push(spot.id);
      await kvPutJson(env, key, list);
      const hist = await loadHistory(env, account);
      hist.push({ role: "scene", kind: "inspection", text: spot.narration, act_id: "act1" });
      await saveHistory(env, account, hist);
    }
    const inspSet = new Set(list);
    const view = initialCasePublic();
    view.inspections = OFFPOD_INSPECTIONS.map((s) => ({
      id: s.id,
      act: s.act,
      label: s.label,
      location: s.location,
      inspected: inspSet.has(s.id),
    }));
    view.clues = OFFPOD_INSPECTIONS.filter((s) => inspSet.has(s.id)).map((s) => ({
      id: s.clue_id,
      name: s.clue_name,
      detail: s.clue_detail,
    }));
    if (account.can_switch_mode) view.can_switch_mode = true;
    return jsonResponse({
      ok: true,
      nsfw: false,
      spot_id: spot.id,
      label: spot.label,
      narration: spot.narration,
      discovered: already ? [] : [{ id: spot.clue_id, name: spot.clue_name, detail: spot.clue_detail }],
      already_inspected: already,
      state: view,
    });
  }

  if (pathname === "/api/case/recap" && method === "GET") {
    return jsonResponse({ ok: true, recap: "", nsfw: false });
  }

  if (pathname === "/api/case/auto-image" && method === "POST") {
    const settings = await loadSettings(env, account);
    if (payload && typeof payload.auto_image === "boolean") settings.auto_image = payload.auto_image;
    await kvPutJson(env, settingsKey(account), settings);
    return jsonResponse({ ok: true, auto_image: settings.auto_image });
  }

  if (pathname === "/api/case/talk" && method === "POST") {
    return jsonResponse({
      ok: false,
      error: "完整查案對話引擎喺顯示卡開咗之後先有。而家可以用下面輸入框，以 Grok 主筆傾計。",
      nsfw: false,
    }, 409);
  }

  if (pathname === "/api/case/accuse" && method === "POST") {
    return jsonResponse({
      ok: false,
      error: "指認要等案件引擎喺顯示卡開咗之後先用得。而家仍然可以用 Grok 主筆傾計。",
      nsfw: false,
    }, 409);
  }

  if (pathname === "/api/chat" && method === "POST") {
    return handleGrokChat(request, env, account, payload || {});
  }

  if (pathname === "/api/puppet" && method === "GET") {
    return jsonResponse({ image_url: "/static/story-openings/companion/ward-bedside.jpg" });
  }

  return jsonResponse({ ok: false, error: "not found", offpod: true }, 404);
}


export default {
  async fetch(request, env, ctx) {
    const inUrl = new URL(request.url);

    if (inUrl.pathname === GET_PATH && request.method === "GET") {
      const auth = request.headers.get("Authorization") || "";
      const expect = "Bearer " + (env.UPDATE_KEY || "");
      if (!env.UPDATE_KEY || !(await pinMatches(auth, expect))) {
        return new Response("unauthorized", { status: 401, headers: STATE_HEADERS });
      }
      const origin = (await env.ORIGIN.get("url")) || "";
      return jsonResponse({ origin });
    }

    if (inUrl.pathname === SET_PATH && request.method === "POST") {
      return handleSetOrigin(request, env);
    }

    if (inUrl.pathname === "/__set-secrets" && request.method === "POST") {
      return handleSetSecrets(request, env);
    }


    if (inUrl.pathname === WAKE_PATH) {
      return handleWake(request, env);
    }

    if (inUrl.pathname === STATUS_PATH) {
      return handleWakeStatus(request, env, ctx);
    }

    const authed = await hasWakeSession(env, request);

    if (!authed) {
      if (inUrl.pathname.startsWith("/api/") && inUrl.pathname !== "/") {
        return jsonResponse({ ok: false, error: "需要通行碼", login: "/" }, 401);
      }
      if (inUrl.pathname.startsWith("/static/")) {
        const asset = serveAsset(inUrl.pathname);
        if (asset) return asset;
      }
      return htmlResponse(pinPage());
    }

    const account = await accountFromRequest(env, request);

    // Authed document navigations go straight into the app. Never hold on 開緊機.
    if (inUrl.searchParams.get("waking") === "1" && isAppDocumentPath(inUrl.pathname)) {
      const dest = account.mode === "case" ? "/case" : "/";
      return new Response(null, {
        status: 303,
        headers: { ...STATE_HEADERS, "content-type": "text/html; charset=utf-8", location: dest },
      });
    }
    if (isAppDocumentPath(inUrl.pathname) && isDocumentNavigation(request, { pathname: inUrl.pathname })) {
      return serveAppDocument(inUrl.pathname, account);
    }
    if (inUrl.pathname.startsWith("/static/")) {
      const asset = serveAsset(inUrl.pathname);
      if (asset) return asset;
    }

    const cloned = await readJsonClone(request);
    let req = cloned.request;
    const payload = cloned.payload;
    const state = await loadState(env);

    if (req.method === "GET") {
      const stored = await serveStoredImage(env, account, inUrl.pathname);
      if (stored) return stored;
    }

    // Job-status polls are status-only: they never start or wake a card.
    // (2026-12-02: the 2s client poll of /api/jobs/ was treated as GPU work.)
    if (isJobStatusPoll(inUrl.pathname, req.method)) {
      return handleJobStatusPoll(env, state, req, ctx, account, inUrl);
    }

    if (req.method === "POST" && inUrl.pathname === "/api/identity/keep") {
      const kept = await handleOffpodKeep(env, account, payload);
      if (kept) return kept;
    }

    if (isFreeImagePostPath(inUrl.pathname) && req.method === "POST") {
      const settingsForFree = await loadSettings(env, account);
      if (shouldUseFreeImagePath({
        account,
        settings: settingsForFree,
        pathname: inUrl.pathname,
        method: req.method,
        payload,
      })) {
        return handleFreeImagePost(env, state, account, inUrl.pathname, payload, ctx, settingsForFree);
      }
    }

    if (requestNeedsGpu(inUrl.pathname, req.method, payload)) {
      ctx.waitUntil(requestGpuWake(env, state).catch(() => {}));
      let ready = false;
      try {
        ready = await checkUi(env, state);
      } catch {
        ready = false;
      }
      if (ready) {
        return proxyToUi(req, env, ctx, state);
      }
      if (req.method === "GET" && (inUrl.pathname === "/api/case/still" || inUrl.pathname.startsWith("/api/case/stills/") || inUrl.pathname.startsWith("/api/scene-images/") || inUrl.pathname.startsWith("/api/identity/"))) {
        if (inUrl.pathname.endsWith(".jpg")) {
          const fallback = serveAsset("/static/puppet-placeholder.jpg");
          if (fallback) return fallback;
        }
        return jsonResponse({
          ok: true,
          status: "queued",
          placeholder: true,
          pending: true,
          gpu_starting: true,
          phase: "starting",
          message: gpuStatusMessage("starting"),
        });
      }
      if (req.method === "POST") {
        const job = await putJob(env, {
          id: newJobId(),
          kind: gpuJobKind(inUrl.pathname, payload),
          path: inUrl.pathname,
          payload: payload || {},
          status: "queued",
          phase: "starting",
          createdAt: Date.now(),
          accountId: account.id,
        });
        const extra = {};
        if (inUrl.pathname === "/api/writer" || inUrl.pathname === "/api/writers") {
          extra.writer = "local";
        }
        return jsonResponse(pendingGpuBody(job, "starting", extra), 202);
      }
      return jsonResponse({
        ok: true,
        pending: true,
        gpu_starting: true,
        phase: "starting",
        message: gpuStatusMessage("starting"),
      }, 202);
    }

    // Grok-only and other non-GPU APIs run on the Worker. Do not proxy just
    // because a leftover pod happens to be running (that would keep it billed).
    return handleOffpodApi(req, env, account, inUrl.pathname, payload, ctx);
  },

  async scheduled(event, env, ctx) {
    ctx.waitUntil(
      maybeIdleStop(env).then((r) => {
        console.log("idle_stop", r.reason, r.stopped ? "stopped" : "kept");
      }),
    );
  },
};
