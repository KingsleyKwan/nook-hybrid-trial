/**
 * Off-pod 「現場手記」 (public story-status panel) for pure Grok / no-card mode.
 *
 * Mirrors the pod-side pair:
 *   - scene_state.py  strip_state_sidecar(): pull the trailing <nook_state> JSON
 *                     sidecar out of the writer reply and keep it out of the bubble.
 *   - story_status.py ledger_from_scene_state() + public_panel(): map the hidden
 *                     scene state to the reader-facing panel
 *                     { ok, title, ended, fields:[{key,label,value}], ledger }.
 *
 * Lightweight on purpose: no rule overlays, no long-term memory, no GPU.
 * Safe to import from Node tests.
 */

const STARTER_KEYS = new Set([
  "location",
  "clothing",
  "pose_action",
  "who_present",
  "unfinished_beat",
  "user_condition",
  "mood",
  "affection",
  "embarrassment",
  "relationship_stage",
  "arousal",
  "boundaries_promises",
]);
const SCENE_TEXT_KEYS = new Set([
  "location",
  "clothing",
  "pose_action",
  "who_present",
  "unfinished_beat",
  "user_condition",
  "mood",
]);
const NUMERIC_KEYS = new Set(["affection", "embarrassment", "arousal"]);
const SCENE_TEXT_MAX = 160;
const MAX_DELTA = 8;

export const DEFAULT_SCENE_STATE = Object.freeze({
  location: "醫院頂樓 VIP 病房",
  clothing: "白色護士制服，淺藍色外套，低跟工作鞋，素色名牌",
  pose_action: "站在病床側，準備照料",
  who_present: "你、林晚晴",
  unfinished_beat: "",
  user_condition: "",
  mood: "平靜而略為緊張，盡力保持專業",
  affection: 32,
  embarrassment: 28,
  relationship_stage: "professional-care",
  boundaries_promises: [],
});

const FIELD_LABELS = [
  ["location", "位置"],
  ["time", "時間"],
  ["condition", "狀況"],
  ["items", "隨身"],
  ["abilities", "能力"],
  ["relations", "關係"],
  ["schedule", "行程"],
];
const LEDGER_TEXT_KEYS = ["location", "time", "condition", "schedule"];
const LEDGER_LIST_KEYS = ["items", "abilities"];
const TEXT_MAX = 80;
const LIST_MAX_ITEMS = 6;
const ITEM_MAX = 40;
const REL_MAX = 6;
const REL_NOTE_MAX = 48;
const NAME_MAX = 24;

export const COMPANION_PANEL_TITLE = "現場手記";

export const RELATION_STAGE_LABELS = Object.freeze({
  "professional-care": "護理關係",
  warming: "逐漸熟絡",
  trusted: "已有信任",
  "intimate-adult": "親密（成人）",
});

const DEFAULT_COMPANION = {
  location: "醫院頂樓 VIP 病房",
  time: "夜深",
  condition: "",
  items: [],
  abilities: [],
  relations: [{ name: "林晚晴", note: "當值護士" }],
  schedule: "",
};

const STATE_RE = /<nook_state>\s*([\s\S]*?)\s*<\/nook_state>/gi;
const STATE_OPEN_RE = /<nook_state>/gi;
const MEMORY_RE = /<nook_memory>[\s\S]*?<\/nook_memory>/gi;
const MEMORY_OPEN_RE = /<nook_memory>[\s\S]*$/gi;
const STATUS_RE = /<nook_status>[\s\S]*?<\/nook_status>/gi;
const STATUS_OPEN_RE = /<nook_status>[\s\S]*$/gi;
const TRAILING_JSON_RE = /\n\s*(\{[\s\S]*\})\s*$/;

function tryParseObject(raw) {
  const blob = String(raw || "").trim();
  if (!blob) return null;
  try {
    const data = JSON.parse(blob);
    return data && typeof data === "object" && !Array.isArray(data) ? data : null;
  } catch {
    return null;
  }
}

/**
 * Strip <nook_state> (and any <nook_memory> / <nook_status>) from model text.
 * Returns { visible, delta } where delta is the last parsed <nook_state>
 * object, or null. Unclosed openers drop everything from the opener on, so
 * bookkeeping never leaks into the bubble.
 */
export function stripStateSidecar(text) {
  if (!text) return { visible: "", delta: null };
  const deltas = [];
  let visible = String(text).replace(STATE_RE, (_m, body) => {
    const parsed = tryParseObject(body);
    if (parsed) deltas.push(parsed);
    return "";
  });
  let lastOpen = -1;
  STATE_OPEN_RE.lastIndex = 0;
  let m;
  while ((m = STATE_OPEN_RE.exec(visible))) lastOpen = m.index;
  if (lastOpen >= 0) {
    const tail = visible.slice(lastOpen).replace(/^<nook_state>/i, "");
    visible = visible.slice(0, lastOpen);
    const parsed = tryParseObject(tail);
    if (parsed) deltas.push(parsed);
  }
  visible = visible
    .replace(MEMORY_RE, "")
    .replace(MEMORY_OPEN_RE, "")
    .replace(STATUS_RE, "")
    .replace(STATUS_OPEN_RE, "")
    .trim();
  const trail = TRAILING_JSON_RE.exec(visible);
  if (trail) {
    const parsed = tryParseObject(trail[1]);
    if (parsed && Object.keys(parsed).some((k) => STARTER_KEYS.has(k))) {
      deltas.push(parsed);
      visible = visible.slice(0, trail.index).trim();
    }
  }
  return { visible, delta: deltas.length ? deltas[deltas.length - 1] : null };
}

function cleanSceneText(value, limit = SCENE_TEXT_MAX) {
  if (value === null || value === undefined) return "";
  if (!["string", "number"].includes(typeof value)) return null;
  let text = String(value).trim();
  if (text.length > limit) text = text.slice(0, limit).trimEnd();
  return text;
}

function clampInt(value) {
  if (typeof value === "boolean") return null;
  const n = Number(value);
  if (!Number.isFinite(n)) return null;
  return Math.max(0, Math.min(100, Math.round(n)));
}

function cleanStage(value) {
  const text = cleanSceneText(value, 40);
  if (!text) return null;
  let stage = text.toLowerCase().replace(/_/g, "-").replace(/ /g, "-");
  const aliases = {
    professional: "professional-care",
    professionalcare: "professional-care",
    care: "professional-care",
    warm: "warming",
    trust: "trusted",
    intimate: "intimate-adult",
    intimateadult: "intimate-adult",
  };
  stage = aliases[stage] || stage;
  return Object.prototype.hasOwnProperty.call(RELATION_STAGE_LABELS, stage) ? stage : null;
}

function cleanPromises(value) {
  if (value === null || value === undefined) return [];
  const items = typeof value === "string" ? [value] : Array.isArray(value) ? value : null;
  if (!items) return null;
  const out = [];
  for (const item of items) {
    const text = cleanSceneText(item, 80);
    if (text) out.push(text);
    if (out.length >= 6) break;
  }
  return out;
}

/** Keep only starter keys, with defaults filled in (scene_state.sanitize_state). */
export function sanitizeSceneState(state) {
  const out = JSON.parse(JSON.stringify(DEFAULT_SCENE_STATE));
  if (!state || typeof state !== "object") return out;
  for (const key of STARTER_KEYS) {
    if (!(key in state)) continue;
    if (NUMERIC_KEYS.has(key)) {
      const n = clampInt(state[key]);
      if (n !== null) out[key] = n;
    } else if (key === "relationship_stage") {
      const stage = cleanStage(state[key]);
      if (stage) out[key] = stage;
    } else if (key === "boundaries_promises") {
      const promises = cleanPromises(state[key]);
      if (promises) out[key] = promises;
    } else if (SCENE_TEXT_KEYS.has(key)) {
      const text = cleanSceneText(state[key]);
      if (text !== null) out[key] = text;
    }
  }
  return out;
}

/** Overlay a sidecar delta; numeric meters move at most ±8 per turn. */
export function mergeSceneState(previous, delta) {
  const merged = sanitizeSceneState(previous);
  if (!delta || typeof delta !== "object") return merged;
  const major = delta.major_event === true || delta.major_event === "true" || delta.major_event === 1;
  for (const [key, value] of Object.entries(delta)) {
    if (key === "major_event" || !STARTER_KEYS.has(key)) continue;
    if (NUMERIC_KEYS.has(key)) {
      let next = clampInt(value);
      if (next === null) continue;
      const old = clampInt(merged[key]) || 0;
      if (!major) next = Math.max(old - MAX_DELTA, Math.min(old + MAX_DELTA, next));
      merged[key] = next;
    } else if (key === "relationship_stage") {
      const stage = cleanStage(value);
      if (stage) merged[key] = stage;
    } else if (key === "boundaries_promises") {
      const promises = cleanPromises(value);
      if (promises) merged[key] = promises;
    } else if (SCENE_TEXT_KEYS.has(key)) {
      const text = cleanSceneText(value);
      if (text !== null) merged[key] = text;
    }
  }
  return merged;
}

function cleanLedgerText(value, limit) {
  if (value === null || value === undefined) return "";
  if (!["string", "number"].includes(typeof value)) return "";
  const text = String(value).replace(/\s+/g, " ").trim();
  return text.length > limit ? text.slice(0, limit).trimEnd() : text;
}

function cleanLedgerList(value) {
  if (value === null || value === undefined || value === "") return [];
  const parts = typeof value === "string" ? value.split(/[,，、/|]/) : Array.isArray(value) ? value : [];
  const out = [];
  for (const item of parts) {
    const text = cleanLedgerText(item, ITEM_MAX);
    if (text && !out.includes(text)) out.push(text);
    if (out.length >= LIST_MAX_ITEMS) break;
  }
  return out;
}

function cleanRelations(value) {
  if (!value) return [];
  let raw;
  if (Array.isArray(value)) raw = value;
  else if (typeof value === "object") raw = Object.entries(value).map(([k, v]) => ({ name: k, note: v }));
  else if (typeof value === "string") raw = value.split(/[,，、]/).filter((p) => p.trim()).map((p) => ({ name: p, note: "" }));
  else return [];
  const out = [];
  const seen = new Set();
  for (const item of raw) {
    let name;
    let note;
    if (typeof item === "string") {
      name = item;
      note = "";
    } else if (item && typeof item === "object") {
      name = item.name || item.who || item.id || "";
      note = item.note || item.status || item.relation || "";
    } else continue;
    name = cleanLedgerText(name, NAME_MAX);
    note = cleanLedgerText(note, REL_NOTE_MAX);
    if (!name || seen.has(name)) continue;
    seen.add(name);
    out.push({ name, note });
    if (out.length >= REL_MAX) break;
  }
  return out;
}

function sanitizeLedger(raw) {
  const out = { location: "", time: "", condition: "", items: [], abilities: [], relations: [], schedule: "" };
  if (!raw || typeof raw !== "object") return out;
  for (const key of LEDGER_TEXT_KEYS) if (key in raw) out[key] = cleanLedgerText(raw[key], TEXT_MAX);
  for (const key of LEDGER_LIST_KEYS) if (key in raw) out[key] = cleanLedgerList(raw[key]);
  if ("relations" in raw) out.relations = cleanRelations(raw.relations);
  return out;
}

/** story_status.ledger_from_scene_state */
export function ledgerFromSceneState(sceneState) {
  const out = JSON.parse(JSON.stringify(DEFAULT_COMPANION));
  if (!sceneState || typeof sceneState !== "object") return sanitizeLedger(out);
  const loc = cleanLedgerText(sceneState.location, TEXT_MAX);
  if (loc) out.location = loc;
  const cond = [];
  for (const key of ["user_condition", "mood"]) {
    const piece = cleanLedgerText(sceneState[key], TEXT_MAX);
    if (piece) cond.push(piece);
  }
  if (cond.length) out.condition = cond.join("；").slice(0, TEXT_MAX);
  const items = [];
  const clothing = cleanLedgerText(sceneState.clothing, ITEM_MAX);
  const pose = cleanLedgerText(sceneState.pose_action, ITEM_MAX);
  if (clothing) items.push(clothing);
  if (pose) items.push(pose);
  if (items.length) out.items = items.slice(0, LIST_MAX_ITEMS);
  const stageLabel = RELATION_STAGE_LABELS[String(sceneState.relationship_stage || "")] || "";
  const present = cleanLedgerText(sceneState.who_present, TEXT_MAX);
  if (stageLabel || present) {
    out.relations = [{ name: "林晚晴", note: [stageLabel, present].filter(Boolean).join("、").slice(0, REL_NOTE_MAX) }];
  }
  const beat = cleanLedgerText(sceneState.unfinished_beat, TEXT_MAX);
  if (beat) out.schedule = beat;
  return sanitizeLedger(out);
}

/** story_status.public_panel for the companion (現場手記). */
export function companionPanel(sceneState) {
  const clean = ledgerFromSceneState(sceneState);
  const fields = [];
  for (const [key, label] of FIELD_LABELS) {
    const value = clean[key];
    let text = "";
    if (LEDGER_LIST_KEYS.includes(key)) {
      text = (value || []).join("、");
    } else if (key === "relations") {
      text = (value || [])
        .map((rel) => {
          const name = rel.name || "";
          const note = rel.note || "";
          return note ? `${name}（${note}）` : name;
        })
        .filter(Boolean)
        .join("、");
    } else {
      text = String(value || "").trim();
    }
    if (text) fields.push({ key, label, value: text });
  }
  return { ok: true, title: COMPANION_PANEL_TITLE, ended: false, fields, ledger: clean };
}
