/**
 * Off-pod NSFW stills: try documented free public APIs first, and only
 * ask the Worker to start a Runpod card if both fail.
 *
 * Order (owner-confirmed): Pollinations → AI Horde → existing A40 path.
 * Official sources relied on:
 *   - Pollinations Classic API (APIDOCS.md): GET
 *     https://image.pollinations.ai/prompt/{prompt}
 *     Documented query: width, height, seed, safe (default false;
 *     true applies stricter filtering). Area at most 768×768; aspect
 *     kept. Some prompts are refused. Free anonymous use is rate-limited
 *     (one image at a time, ≥45s apart; 402 + Retry-After when over).
 *     No undocumented jailbreak parameters.
 *   - AI Horde v2 (https://aihorde.net/api and swagger):
 *     POST /api/v2/generate/async, poll GET /api/v2/generate/check/{id}
 *     (no images), then GET /api/v2/generate/status/{id} once complete
 *     (max 10 status reads/min). Header apikey is required; official
 *     anonymous key is 0000000000 (public, not a secret). Send
 *     Client-Agent. nsfw=true only on the NSFW path. Dimensions in
 *     multiples of 64. Anonymous requests have lowest priority and may
 *     need upfront kudos above ~1024px/side. Async jobs go stale after
 *     about 10 minutes; this client caps its own wait well below that.
 *
 * SFW / NSFW-off, demo PINs, kids/teens, and text-only Grok turns must
 * not call these APIs. Never log or commit API keys.
 */

export const POLLINATIONS_ORIGIN = "https://image.pollinations.ai";
export const HORDE_API_BASE = "https://aihorde.net/api/v2";
/** Official public anonymous key from AI Horde docs. Not a secret. */
export const HORDE_ANONYMOUS_KEY = "0000000000";
export const POLLINATIONS_USER_AGENT =
  "NookHybridTrial/1.0 (+https://github.com/KingsleyKwan/nook-hybrid-trial)";
export const HORDE_CLIENT_AGENT =
  "NookHybridTrial:1.0:https://github.com/KingsleyKwan/nook-hybrid-trial";

/** Classic Pollinations: max area 768×768, keep 3:4 (opening stills are 864×1152). */
export const POLLINATIONS_SIZE = Object.freeze({ width: 576, height: 768 });
/** Horde: multiples of 64, each side ≤1024 to stay in the anonymous free allowance. */
export const HORDE_SIZE = Object.freeze({ width: 768, height: 1024 });

export const POLLINATIONS_TIMEOUT_MS = 18_000;
export const HORDE_SUBMIT_TIMEOUT_MS = 10_000;
export const HORDE_WAIT_MS = 16_000;
export const HORDE_CHECK_TIMEOUT_MS = 8_000;
/** Bail out fast if anonymous Horde queue exceeds 3 minutes so Worker waitUntil is never killed before fallback. */
export const HORDE_MAX_ACCEPTABLE_WAIT_S = 180;

export const FREE_IMAGE_COPY = Object.freeze({
  starting: "免費出圖緊……",
  pollinations: "免費出圖緊（Pollinations）……",
  horde: "免費出圖緊（Horde）……",
  horde_wait: "免費出圖排隊中（Horde）……",
  success: "免費出圖完成。",
  fallback: "免費出圖唔成，顯示卡開緊……",
});

const LOCKED_LOOK = Object.freeze({
  id: "lin_wanqing",
  name_zh: "林晚晴",
  age: 28,
  band: "大人",
  style: "柔光細緻動漫",
  tags: Object.freeze([
    "adult woman",
    "28 years old",
    "18+ years old",
    "mature face",
    "grown woman",
    "1girl",
    "oval face",
    "soft jawline",
    "pink-rose eyes",
    "medium-large eyes",
    "wavy copper-auburn hair",
    "hair past the shoulders",
    "long wavy hair",
    "side-swept bangs",
    "face-framing strands",
    "round glasses",
    "fair skin",
    "slender adult figure",
    "soft calm expression",
    "stand-collar white nurse uniform",
    "pale blue cardigan over the uniform",
    "soft luminous anime illustration",
    "fine hair strands",
    "detailed fabric and lighting",
    "bright lively eyes with gentle bloom",
    "delicate skin shading",
    "semi-realistic anime illustration",
  ]),
  scene: Object.freeze([
    "nighttime luxury hospital VIP room",
    "rooftop ward",
    "large windows",
    "city lights bokeh",
    "warm bedside lamp",
    "soft linens",
  ]),
  portrait: Object.freeze([
    "head-and-shoulders portrait",
    "3:4 crop",
    "face large in frame",
    "looking toward the viewer",
    "one person",
    "plain soft background",
  ]),
  negative: Object.freeze([
    "child",
    "loli",
    "shota",
    "teen",
    "teenager",
    "underage",
    "young girl",
    "kid",
    "toddler",
    "little girl",
    "schoolgirl",
    "sailor uniform",
    "school uniform",
    "seifuku",
    "sailor collar",
    "silver hair",
    "white hair",
    "photorealistic",
    "photograph",
    "lowres",
    "worst quality",
    "watermark",
    "logo",
    "text",
    "letters",
  ]),
});

const ANIME_MODEL_RE =
  /animagine|anime|pony|niji|nova\s*anime|anything|hassaku|wai.?illustrious|counterfeit/i;

export function lockedLook() {
  return LOCKED_LOOK;
}

export function freeImageMessage(phase) {
  const key = String(phase || "starting");
  return FREE_IMAGE_COPY[key] || FREE_IMAGE_COPY.starting;
}

function isDemoAccount(account) {
  if (!account) return false;
  if (account.mode === "case") return true;
  const id = String(account.id || "");
  return id.startsWith("demo-");
}

function isAdultCompanion(account, settings) {
  const band = String((settings && settings.band) || (account && account.band) || "大人");
  const age = Number((settings && (settings.age ?? settings.character_age)) || (account && account.age) || 28);
  if (band && band !== "大人") return false;
  if (Number.isFinite(age) && age < 18) return false;
  return true;
}

function nsfwEnabled(account, settings) {
  if (!account || isDemoAccount(account)) return false;
  if (account.nsfw === false) return false;
  if (settings && settings.nsfw === false) return false;
  return true;
}

export function isFreeImagePostPath(pathname) {
  const p = pathname || "";
  return p === "/api/image" || p === "/api/identity/candidates";
}

/**
 * True when this POST may try Pollinations then Horde off-pod, and must
 * not start a Runpod card until both free APIs have failed.
 */
export function shouldUseFreeImagePath({ account, settings, pathname, method, payload } = {}) {
  const m = String(method || "GET").toUpperCase();
  if (m !== "POST") return false;
  if (payload && payload.wake_only) return false;
  if (!isFreeImagePostPath(pathname)) return false;
  if (!nsfwEnabled(account, settings)) return false;
  if (!isAdultCompanion(account, settings)) return false;
  return true;
}

export function jobKindFromPath(pathname) {
  const p = pathname || "";
  if (p === "/api/identity/candidates") return "candidates";
  return "scene";
}

export function hordeNsfwFlag(kind, { nsfwOn, cover } = {}) {
  if (kind === "candidates") return false;
  return nsfwOn !== false && !cover;
}

export function sanitizeHint(text) {
  return String(text || "")
    .replace(/[<>]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 400);
}

export function buildFreeImagePrompt({ kind = "scene", hint = "" } = {}) {
  const look = LOCKED_LOOK;
  const isPortrait = kind === "candidates" || kind === "portrait";
  const parts = [
    "adult woman, 28 years old, 18+ years old, mature face, not a child, not underage, not a teen",
    ...look.tags,
  ];
  if (isPortrait) parts.push(...look.portrait);
  else parts.push(...look.scene, "medium shot, room visible around the character");
  const clean = sanitizeHint(hint);
  if (clean && !isPortrait) parts.push(clean);
  const positive = parts.join(", ");
  const negative = look.negative.join(", ");
  return { positive, negative, character_id: look.id, style: look.style };
}

export function buildPollinationsPrompt({ kind = "scene", hint = "" } = {}) {
  const isPortrait = kind === "candidates" || kind === "portrait";
  const core = [
    "anime illustration",
    "28yo adult woman",
    "wavy copper-auburn hair",
    "round glasses",
    "pink-rose eyes",
    "stand-collar white nurse uniform",
    "pale blue cardigan",
  ];
  if (isPortrait) {
    core.push("head-and-shoulders portrait", "soft luminous lighting", "looking at viewer");
  } else {
    core.push(
      "nighttime luxury hospital VIP ward",
      "rain on window",
      "warm bedside lamp",
      "medium shot",
      "soft luminous art",
    );
    const clean = sanitizeHint(hint).slice(0, 120);
    if (clean) core.push(clean);
  }
  return core.join(", ");
}

export function pollinationsUrl(prompt, { width, height, seed } = {}) {
  const size = width && height ? { width, height } : POLLINATIONS_SIZE;
  const text = encodeURIComponent(String(prompt || "").slice(0, 420));
  const params = new URLSearchParams({
    width: String(size.width),
    height: String(size.height),
    seed: String(seed == null ? 42 : seed),
    safe: "false",
  });
  return `${POLLINATIONS_ORIGIN}/prompt/${text}?${params.toString()}`;
}

export function pickHordeModels(models) {
  const items = (models || [])
    .map((m) =>
      typeof m === "string"
        ? { name: m, count: 1, eta: 30 }
        : {
            name: m && m.name,
            count: m && typeof m.count === "number" ? m.count : 1,
            eta: m && typeof m.eta === "number" ? m.eta : 30,
          },
    )
    .filter((m) => m.name && m.count > 0);
  const scored = items
    .filter((m) => ANIME_MODEL_RE.test(m.name))
    .map((m) => {
      let score = 1;
      if (/animagine/i.test(m.name)) score += 4;
      if (/xl/i.test(m.name)) score += 1;
      if (/nova\s*anime/i.test(m.name)) score += 2;
      // Gently prefer models with shorter queue ETAs when available.
      if (m.eta <= 15) score += 1.5;
      else if (m.eta >= 120) score -= 1.5;
      return { n: m.name, score, eta: m.eta };
    })
    .sort((a, b) => b.score - a.score || a.eta - b.eta);
  const unique = [];
  const seen = new Set();
  for (const item of scored) {
    if (seen.has(item.n)) continue;
    seen.add(item.n);
    unique.push(item.n);
    if (unique.length >= 4) break;
  }
  return unique;
}

export function sniffImage(bytes) {
  if (!bytes) return null;
  const u = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (u.byteLength < 12) return null;
  if (u[0] === 0xff && u[1] === 0xd8 && u[2] === 0xff) return "image/jpeg";
  if (u[0] === 0x89 && u[1] === 0x50 && u[2] === 0x4e && u[3] === 0x47) return "image/png";
  if (u[0] === 0x47 && u[1] === 0x49 && u[2] === 0x46) return "image/gif";
  if (
    u[0] === 0x52 &&
    u[1] === 0x49 &&
    u[2] === 0x46 &&
    u[3] === 0x46 &&
    u[8] === 0x57 &&
    u[9] === 0x45 &&
    u[10] === 0x42 &&
    u[11] === 0x50
  ) {
    return "image/webp";
  }
  return null;
}

export function isUsableImage(bytes) {
  const type = sniffImage(bytes);
  if (!type) return false;
  const len = bytes instanceof Uint8Array ? bytes.byteLength : bytes.byteLength;
  return len >= 800;
}

function randomSeed(now = Date.now) {
  return Math.floor((now() % 1e9) + Math.random() * 1e6);
}

async function fetchWithTimeout(fetchImpl, url, init, timeoutMs) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    return await fetchImpl(url, { ...init, signal: ctrl.signal });
  } finally {
    clearTimeout(timer);
  }
}

async function readErrorText(res) {
  try {
    const ct = (res.headers && res.headers.get && res.headers.get("content-type")) || "";
    if (ct.includes("application/json")) {
      const data = await res.json();
      const msg = (data && (data.error || data.message || data.detail)) || "";
      return String(msg || JSON.stringify(data)).slice(0, 240);
    }
    const text = await res.text();
    return String(text || "").replace(/<[^>]+>/g, " ").slice(0, 240);
  } catch {
    return "";
  }
}

export async function tryPollinations({ prompt, seed, fetchImpl, timeoutMs } = {}) {
  const fetchFn = fetchImpl || fetch;
  const url = pollinationsUrl(prompt, {
    ...POLLINATIONS_SIZE,
    seed: seed == null ? randomSeed() : seed,
  });
  let res;
  try {
    res = await fetchWithTimeout(
      fetchFn,
      url,
      {
        method: "GET",
        headers: {
          accept: "image/jpeg,image/png,image/webp,image/*,application/json;q=0.8,*/*;q=0.5",
          "user-agent": POLLINATIONS_USER_AGENT,
        },
      },
      timeoutMs || POLLINATIONS_TIMEOUT_MS,
    );
  } catch (err) {
    const aborted = err && (err.name === "AbortError" || /abort/i.test(String(err)));
    return { ok: false, provider: "pollinations", error: aborted ? "timeout" : "network" };
  }
  if (!res || !res.ok) {
    const detail = res ? await readErrorText(res) : "";
    const status = res && res.status;
    if (status === 402 || status === 429) {
      return { ok: false, provider: "pollinations", error: "rate_limited", status };
    }
    if (status === 403 || status === 422 || /safe|refus|nsfw|content/i.test(detail)) {
      return { ok: false, provider: "pollinations", error: "refused", status, detail };
    }
    return { ok: false, provider: "pollinations", error: "http", status, detail };
  }
  const buf = await res.arrayBuffer();
  if (!isUsableImage(buf)) {
    return { ok: false, provider: "pollinations", error: "invalid_image" };
  }
  return {
    ok: true,
    provider: "pollinations",
    bytes: buf,
    contentType: sniffImage(buf),
  };
}

async function listHordeModels(fetchImpl, timeoutMs = 5_000) {
  try {
    const res = await fetchWithTimeout(
      fetchImpl,
      `${HORDE_API_BASE}/status/models?type=image`,
      { headers: { accept: "application/json", "Client-Agent": HORDE_CLIENT_AGENT, apikey: HORDE_ANONYMOUS_KEY } },
      timeoutMs,
    );
    if (!res || !res.ok) return [];
    const data = await res.json();
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

function hordeHeaders(apiKey) {
  return {
    accept: "application/json",
    "content-type": "application/json",
    apikey: apiKey || HORDE_ANONYMOUS_KEY,
    "Client-Agent": HORDE_CLIENT_AGENT,
  };
}

export function buildHordeBody({ prompt, negative, nsfw, n = 1, models, seed } = {}) {
  const fullPrompt = negative ? `${prompt} ### ${negative}` : prompt;
  const body = {
    prompt: String(fullPrompt || "").slice(0, 4000),
    nsfw: !!nsfw,
    censor_nsfw: !nsfw,
    r2: true,
    shared: false,
    replacement_filter: true,
    params: {
      width: HORDE_SIZE.width,
      height: HORDE_SIZE.height,
      steps: 20,
      n: Math.max(1, Math.min(2, Number(n) || 1)),
      cfg_scale: 7,
      sampler_name: "k_euler_a",
      karras: true,
    },
  };
  if (seed != null) body.params.seed = String(seed);
  if (models && models.length) body.models = models.slice(0, 4);
  return body;
}

async function fetchHordeImage(fetchImpl, img, timeoutMs) {
  if (!img) return null;
  const raw = String(img);
  if (/^https?:\/\//i.test(raw)) {
    try {
      const res = await fetchWithTimeout(
        fetchImpl,
        raw,
        { headers: { accept: "image/*,*/*", "Client-Agent": HORDE_CLIENT_AGENT } },
        timeoutMs || HORDE_CHECK_TIMEOUT_MS,
      );
      if (!res || !res.ok) return null;
      const buf = await res.arrayBuffer();
      if (!isUsableImage(buf)) return null;
      return { bytes: buf, contentType: sniffImage(buf) };
    } catch {
      return null;
    }
  }
  try {
    const bin = atob(raw.replace(/^data:[^,]+,/, ""));
    const u = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
    if (!isUsableImage(u)) return null;
    return { bytes: u.buffer, contentType: sniffImage(u) };
  } catch {
    return null;
  }
}

export async function tryHorde(options = {}, deps = {}) {
  const fetchFn = deps.fetchImpl || fetch;
  const sleep = deps.sleep || ((ms) => new Promise((r) => setTimeout(r, ms)));
  const now = deps.now || Date.now;
  const apiKey = options.apiKey || HORDE_ANONYMOUS_KEY;
  const waitMs = options.waitMs || HORDE_WAIT_MS;
  const onStatus = typeof options.onStatus === "function" ? options.onStatus : null;
  const started = now();
  let requestId = options.existingId || null;

  if (!requestId) {
    let models = options.models;
    if (!models) models = pickHordeModels(await listHordeModels(fetchFn));
    const body = buildHordeBody({
      prompt: options.prompt,
      negative: options.negative,
      nsfw: options.nsfw,
      n: options.n,
      models,
      seed: options.seed,
    });
    let res;
    try {
      res = await fetchWithTimeout(
        fetchFn,
        `${HORDE_API_BASE}/generate/async`,
        { method: "POST", headers: hordeHeaders(apiKey), body: JSON.stringify(body) },
        HORDE_SUBMIT_TIMEOUT_MS,
      );
    } catch (err) {
      const aborted = err && (err.name === "AbortError" || /abort/i.test(String(err)));
      return { ok: false, provider: "horde", error: aborted ? "timeout" : "network" };
    }
    if (!res || !res.ok) {
      // Unknown model names: retry once with no model constraint.
      if (res && res.status === 400 && models && models.length) {
        return tryHorde({ ...options, models: [] }, deps);
      }
      const detail = res ? await readErrorText(res) : "";
      return {
        ok: false,
        provider: "horde",
        error: res && (res.status === 429 || res.status === 402) ? "rate_limited" : "http",
        status: res && res.status,
        detail,
      };
    }
    const queued = await res.json().catch(() => ({}));
    requestId = queued && queued.id;
    if (!requestId) {
      return { ok: false, provider: "horde", error: "no_id", detail: queued && queued.message };
    }
    if (onStatus) onStatus({ phase: "horde_wait", id: requestId, message: freeImageMessage("horde_wait") });
  }

  let delay = 2000;
  while (now() - started < waitMs) {
    await sleep(delay);
    delay = Math.min(10_000, Math.round(delay * 1.5));
    let check;
    try {
      const res = await fetchWithTimeout(
        fetchFn,
        `${HORDE_API_BASE}/generate/check/${requestId}`,
        { headers: hordeHeaders(apiKey) },
        HORDE_CHECK_TIMEOUT_MS,
      );
      if (!res || !res.ok) {
        if (res && res.status === 404) return { ok: false, provider: "horde", error: "expired", id: requestId };
        continue;
      }
      check = await res.json().catch(() => ({}));
    } catch {
      continue;
    }
    if (onStatus) {
      onStatus({
        phase: "horde_wait",
        id: requestId,
        message: freeImageMessage("horde_wait"),
        wait_time: check.wait_time,
        queue_position: check.queue_position,
      });
    }
    if (check.faulted) return { ok: false, provider: "horde", error: "faulted", id: requestId };
    if (
      !check.done &&
      !check.processing &&
      Number.isFinite(Number(check.wait_time)) &&
      Number(check.wait_time) > HORDE_MAX_ACCEPTABLE_WAIT_S
    ) {
      return {
        ok: false,
        provider: "horde",
        error: "queue_too_long",
        wait_time: Number(check.wait_time),
        queue_position: check.queue_position,
        id: requestId,
      };
    }
    if (check.done) {
      let statusRes;
      try {
        statusRes = await fetchWithTimeout(
          fetchFn,
          `${HORDE_API_BASE}/generate/status/${requestId}`,
          { headers: hordeHeaders(apiKey) },
          HORDE_CHECK_TIMEOUT_MS,
        );
      } catch {
        return { ok: false, provider: "horde", error: "status_timeout", id: requestId };
      }
      if (!statusRes || !statusRes.ok) {
        return { ok: false, provider: "horde", error: "status_http", id: requestId, status: statusRes && statusRes.status };
      }
      const data = await statusRes.json().catch(() => ({}));
      if (data.faulted) return { ok: false, provider: "horde", error: "faulted", id: requestId };
      const gens = Array.isArray(data.generations) ? data.generations : [];
      const images = [];
      for (const g of gens) {
        if (g.censored) continue;
        const got = await fetchHordeImage(fetchFn, g.img, HORDE_CHECK_TIMEOUT_MS);
        if (got) images.push(got);
      }
      if (!images.length) return { ok: false, provider: "horde", error: "empty", id: requestId };
      return { ok: true, provider: "horde", images, id: requestId };
    }
    if (check.is_possible === false && now() - started > 20_000) {
      return { ok: false, provider: "horde", error: "impossible", id: requestId };
    }
  }
  return { ok: false, provider: "horde", error: "timeout", id: requestId };
}

/**
 * Run Pollinations then Horde. Never starts a GPU. Caller starts the
 * existing deferred wake path only when this returns { ok: false, gpu: true }.
 */
export async function runFreeImagePipeline(input = {}, deps = {}) {
  const kind = input.kind || "scene";
  const built = input.prompt
    ? { positive: input.prompt, negative: input.negative || "", character_id: LOCKED_LOOK.id }
    : buildFreeImagePrompt({ kind, hint: input.hint || "" });
  const polPrompt = input.prompt ? input.prompt : buildPollinationsPrompt({ kind, hint: input.hint || "" });
  const onStatus = typeof input.onStatus === "function" ? input.onStatus : null;
  const attempts = [];
  const seed = input.seed == null ? randomSeed(deps.now) : input.seed;

  if (onStatus) onStatus({ phase: "pollinations", message: freeImageMessage("pollinations") });
  const pol = await tryPollinations({
    prompt: polPrompt,
    seed,
    fetchImpl: deps.fetchImpl,
    timeoutMs: input.pollinationsTimeoutMs,
  });
  attempts.push({ provider: "pollinations", ok: !!pol.ok, error: pol.error || null });
  if (pol.ok) {
    return {
      ok: true,
      gpu: false,
      provider: "pollinations",
      images: [{ bytes: pol.bytes, contentType: pol.contentType }],
      character_id: built.character_id,
      attempts,
    };
  }

  if (onStatus) onStatus({ phase: "horde", message: freeImageMessage("horde") });
  const horde = await tryHorde(
    {
      prompt: built.positive,
      negative: built.negative,
      nsfw: hordeNsfwFlag(kind, { nsfwOn: input.nsfwOn, cover: input.cover }),
      n: kind === "candidates" ? 2 : 1,
      apiKey: input.apiKey,
      seed,
      waitMs: input.hordeWaitMs,
      existingId: input.hordeId,
      models: input.models,
      onStatus,
    },
    deps,
  );
  attempts.push({ provider: "horde", ok: !!horde.ok, error: horde.error || null, id: horde.id || null });
  if (horde.ok) {
    return {
      ok: true,
      gpu: false,
      provider: "horde",
      images: horde.images,
      character_id: built.character_id,
      attempts,
    };
  }
  return {
    ok: false,
    gpu: true,
    provider: null,
    error: "free_failed",
    character_id: built.character_id,
    attempts,
    hordeId: horde.id || null,
  };
}

export function publicFreeJob(job, extra = {}) {
  const pending = job && (job.status === "queued" || job.status === "running");
  return {
    ok: true,
    job_id: job && job.id,
    kind: job && job.kind,
    status: (job && job.status) || "queued",
    pending: !!pending,
    free_image: true,
    gpu_starting: !!job?.gpu_fallback,
    gpu_fallback: !!job?.gpu_fallback,
    phase: (job && job.phase) || "free",
    provider: job && job.provider,
    message: (job && job.message) || freeImageMessage("starting"),
    error: job && job.error,
    image_url: job && job.image_url,
    images: (job && job.images) || [],
    candidates: (job && job.candidates) || [],
    character_id: (job && job.character_id) || LOCKED_LOOK.id,
    used_reference: false,
    backend_mode: job && job.provider,
    live_nook_untouched: true,
    ...extra,
  };
}
