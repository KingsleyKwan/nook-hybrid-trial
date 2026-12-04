/**
 * Off-pod companion / case app: serve the UI immediately after a correct PIN
 * and run Grok text from the Worker when an xAI key is present. A GPU is
 * never started from this module.
 */
import { DEMO_ACCOUNTS } from "./demo-accounts.js";
import { OFFPOD_DATA } from "./offpod-data.js";
import {
  WRITERS,
  normalizeWriter,
  gpuStatusMessage,
  isAppDocumentPath,
} from "./gpu-defer.js";

const SETTINGS_DEFAULT = {
  nsfw: true,
  auto_image: true,
  cover: true,
  style: "柔光細緻動漫",
};

const XAI_URL = "https://api.x.ai/v1/chat/completions";
const XAI_MODEL = "grok-3";
const XAI_SECRET_NAMES = ["XAI_API_KEY", "GROK_API_KEY", "XAI_KEY", "XAI_TOKEN"];

export function lookupDemoAccount(pinSha256Hex) {
  const digest = String(pinSha256Hex || "").trim().toLowerCase();
  if (!digest) return null;
  for (const acc of DEMO_ACCOUNTS) {
    if (acc.pin_sha256 === digest) return { ...acc };
  }
  return null;
}

export function ownerAccount() {
  return { id: "owner", label: "主人", mode: "companion", case_id: null, nsfw: null };
}

export function accountById(id) {
  if (id === "owner" || !id) return ownerAccount();
  for (const acc of DEMO_ACCOUNTS) {
    if (acc.id === id) return { ...acc };
  }
  return null;
}

export async function xaiKeyFromEnv(getSecret, env) {
  for (const name of XAI_SECRET_NAMES) {
    const val = (await getSecret(env, name)) || "";
    if (String(val).trim()) return { present: true, name };
  }
  return { present: false, name: "XAI_API_KEY" };
}

export function missingXaiMessage() {
  return "Grok 主筆嘅無顯示卡路徑需要 Worker secret XAI_API_KEY（或 GROK_API_KEY）。通行碼之後已經可以入去畫面，但而未有呢個 secret 之前，無卡時暫時出唔到字。出圖或者揀本機 7B 仍然會喺背景開卡。";
}

export function defaultSettings(account) {
  const s = { ...SETTINGS_DEFAULT };
  if (account && account.mode === "case") s.nsfw = false;
  return s;
}

export function publicWriters() {
  return WRITERS.map((w) => ({ ...w }));
}

export function companionOpening() {
  const raw = OFFPOD_DATA.opening || {};
  const frames = [];
  for (const item of raw.frames || []) {
    if (!item || typeof item !== "object") continue;
    const image = String(item.image || "").trim();
    const url =
      item.image_url ||
      (image ? `/static/story-openings/companion/${image}` : null);
    const caption = String(item.caption || "").trim();
    if (!url && !caption) continue;
    frames.push({
      id: item.id || image.replace(/\.[^.]+$/, ""),
      image,
      image_url: url,
      caption,
    });
  }
  if (!frames.length) return null;
  return {
    id: raw.id || "ward-night",
    title: raw.title || "林晚晴",
    next_label: raw.next_label || "下一頁",
    start_label: raw.start_label || "開始傾",
    skip_label: raw.skip_label || "跳過開場",
    suggest_chips: Array.isArray(raw.suggest_chips) ? raw.suggest_chips.filter((s) => String(s || "").trim()) : undefined,
    frames,
  };
}

export const STORY_MODE_PROMPT =
  "【故事模式節拍】而家係互動故事模式：請帶出現場感同故事推進張力，喺回覆結尾另起一行附上一行 " +
  "<nook_choices>[\"選項一\",\"選項二\",\"選項三\"]</nook_choices>（三個簡短自然、12字以內嘅香港廣東話行動或回應選項）。" +
  "選項陣列唔好寫入可見正文。";

export function stripStoryChoices(text) {
  const raw = String(text || "");
  let choices = [];
  let visible = raw.replace(/<nook_choices>\s*(\[[\s\S]*?\])\s*<\/nook_choices>/gi, (_m, arrRaw) => {
    try {
      const arr = JSON.parse(arrRaw);
      if (Array.isArray(arr)) {
        const cleaned = arr.map((x) => String(x || "").trim().slice(0, 28)).filter(Boolean);
        if (cleaned.length) choices = cleaned.slice(0, 3);
      }
    } catch {}
    return "";
  });
  visible = visible.replace(/<nook_choices>[\s\S]*$/gi, "").trim();
  return { visible, choices };
}

export function defaultStoryChoices(turnCount = 0) {
  const sets = [
    ["行去窗邊睇下出面", "問佢今晚值班攰唔攰", "遞杯暖水俾佢"],
    ["細心留意佢嘅眼神", "同佢傾下醫院嘅舊事", "輕聲叫佢坐近啲"],
    ["聽出佢話裡有話，追問一句", "打開病房微光燈", "陪佢靜靜聽一陣雨聲"],
  ];
  return [...sets[Math.abs(Number(turnCount) || 0) % sets.length]];
}

export const OFFPOD_INSPECTIONS = [
  {
    id: "spot_cold_tea",
    act: 1,
    label: "檢查已涼嘅茶",
    location: "西側練習室",
    clue_id: "cold_tea",
    clue_name: "已涼嘅茶",
    clue_detail: "杯沿有淺藥味，唔係單純茶葉。",
    narration: "{nar}你俯身湊近茶杯，茶面已經完全涼透。杯沿殘留住一陣極淡、帶少少苦澀嘅藥味，唔似單純嘅茶葉香。{/nar}",
  },
  {
    id: "spot_curtain_rod",
    act: 1,
    label: "睇窗邊銅杆",
    location: "西側練習室窗邊",
    clue_id: "curtain_rod",
    clue_name: "鬆脫嘅窗簾銅杆",
    clue_detail: "固定螺絲似乎被提前擰鬆，唔似單純年久失修。",
    narration: "{nar}你走去暴雨拍打住嘅窗邊，抬頭睇嗰支鬆脫嘅窗簾銅杆。固定支架嘅螺絲位有新鮮劃痕，似係被人預先擰鬆，而唔係年久失修。{/nar}",
  },
  {
    id: "spot_locked_door",
    act: 1,
    label: "檢查房門鎖舌",
    location: "西側練習室門邊",
    clue_id: "locked_inside",
    clue_name: "由內反鎖嘅門",
    clue_detail: "發現時門由內鎖住，後備匙在櫃檯。",
    narration: "{nar}你細心睇過門內嘅反鎖旋鈕，鎖舌完好，門框亦冇強行撬開嘅痕跡。發現當時房門確實由內反鎖，而後備匙一直擺喺櫃檯。{/nar}",
  },
];

export function initialCasePublic() {
  const base = JSON.parse(JSON.stringify(OFFPOD_DATA.case_public || {}));
  base.acts_total = (base.case && Array.isArray(base.case.acts) && base.case.acts.length) || 5;
  base.total_clues = 10;
  base.turns_per_act = (base.case && base.case.act_trigger && base.case.act_trigger.user_turns) || 6;
  base.inspections = OFFPOD_INSPECTIONS.map((s) => ({
    id: s.id,
    act: s.act,
    label: s.label,
    location: s.location,
    inspected: false,
  }));
  return base;
}

export function offpodStatus({ account, settings, historyTurns, xaiPresent, gpu, openingSeen, nowHkt, storyStatus }) {
  const mode = (account && account.mode) || "companion";
  const baseGpu = gpu || { phase: "deferred", requested: false, ready: false };
  const message = gpuStatusMessage(baseGpu.phase || "deferred");
  if (mode === "case") {
    const view = initialCasePublic();
    if (typeof settings?.auto_image === "boolean") view.auto_image = settings.auto_image;
    const canSwitch = !!(account && account.can_switch_mode);
    if (canSwitch) view.can_switch_mode = true;
    return {
      ok: true,
      mode: "case",
      can_switch_mode: canSwitch,
      account_id: account && account.id,
      nsfw: false,
      live_nook_untouched: true,
      offpod: true,
      character: (view.case && view.case.title) || "",
      scene: view.act_title || "",
      history_turns: historyTurns || 0,
      time_hkt: nowHkt || "",
      settings: {
        nsfw: false,
        auto_image: settings?.auto_image !== false,
        cover: true,
        style: "",
      },
      case_state: view,
      story_status: view.story_status,
      illustrated_opening: openingSeen ? null : view.illustrated_opening,
      writers: publicWriters(),
      writer: "grok",
      xai_api: !!xaiPresent,
      llama: { running: false },
      image: { ready: false, reachable: false },
      gpu: baseGpu,
      gpu_message: message,
      busy: false,
    };
  }
  const playStyle = account && account.play_style === "story" ? "story" : "companion";
  return {
    ok: true,
    mode: "companion",
    play_style: playStyle,
    can_switch_mode: true,
    account_id: (account && account.id) || "owner",
    character: "林晚晴",
    scene: "頂樓 VIP 病房",
    live_nook_untouched: true,
    offpod: true,
    history_turns: historyTurns || 0,
    time_hkt: nowHkt || "",
    llama: { running: false },
    image: { ready: false, reachable: false },
    identity: { ready_for_scene: false, message: "要出「呢個場面」或生成樣貌，先會喺背景開顯示卡。" },
    settings: settings || defaultSettings(account),
    puppet: { image_url: "/static/story-openings/companion/ward-bedside.jpg" },
    busy: false,
    // 現場手記: built from the KV scene state parsed out of <nook_state>.
    story_status: storyStatus || null,
    illustrated_opening: openingSeen ? null : companionOpening(),
    writers: publicWriters(),
    writer: "grok",
    xai_api: !!xaiPresent,
    gpu: baseGpu,
    gpu_message: message,
  };
}

export function formatSse(event, data) {
  if (event === "ping") return ": ping\n\n";
  const body = typeof data === "string" ? data : JSON.stringify(data || {});
  return `event: ${event}\ndata: ${body}\n\n`;
}

export function grokClientPayload(text, extra = {}) {
  return {
    ok: true,
    text: text || "",
    path: "grok_write",
    final_source: "grok",
    badge: { label: "Grok 主筆", kind: "grok" },
    writer: "grok",
    writers: publicWriters(),
    live_nook_untouched: true,
    offpod: true,
    ...extra,
  };
}

export function gatedChatPayload() {
  return {
    ok: false,
    error: missingXaiMessage(),
    missing_secret: "XAI_API_KEY",
    writer: "grok",
    writers: publicWriters(),
    live_nook_untouched: true,
    offpod: true,
    gpu_required: false,
  };
}

/** Very small pre-filter: refuse obvious minor-sexual requests. Not a full pipeline guard. */
export function looksDisallowed(text) {
  const raw = String(text || "");
  if (!raw.trim()) return false;
  const lower = raw.toLowerCase();
  const age = /(?:\b(?:[1-9]|1[0-7])\s*(?:歲|years?\s*old|yo)\b)|未成年|幼[女男童]|兒[童女]|小孩|小女孩|小男孩|underage|preteen|loli|shota|child\s*porn/i;
  const sexual = /性[行為愛愛事]|做愛|上床|裸體|naked|nsfw|porn|性交|高潮|口交/i;
  if (age.test(raw) && sexual.test(raw)) return true;
  if (/(兒童色情|child\s*porn|csam)/i.test(raw)) return true;
  if (/\b(11|12|13|14|15|16|17)\b/.test(lower) && /(year[\s-]*old|yo\b)/i.test(lower) && sexual.test(raw)) {
    return true;
  }
  return false;
}

export const REFUSAL_TEXT = "呢個唔得。我唔可以寫涉及未成年嘅性內容。換一個成年角色嘅場景啦。";

export function buildXaiBody({ system, messages, max_tokens = 900, temperature = 0.8, stream = true, model }) {
  return {
    model: model || XAI_MODEL,
    stream: !!stream,
    temperature,
    max_tokens,
    messages: [
      { role: "system", content: system || OFFPOD_DATA.writer_system || "" },
      ...messages,
    ],
  };
}

export { XAI_URL, XAI_MODEL, XAI_SECRET_NAMES, isAppDocumentPath };
