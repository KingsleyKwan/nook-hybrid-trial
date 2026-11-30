/**
 * Pure GPU pick / idle / create-body helpers for the hybrid-ui Worker.
 * Safe to import from Node tests. Never logs secrets.
 */
export const DATACENTER_ID = "CA-MTL-1";
export const VOLUME_ID = "caibw5rf7f";
export const FALLBACK_POD_ID = "bfcqdqgp5b5q6o";
export const FORBIDDEN_POD_IDS = Object.freeze(["hupmwssi0x66u7"]);
export const FORBIDDEN_POD_NAMES = Object.freeze(["bitter_pink_gull"]);
export const PRICE_CAP_USD = 5;
export const BASELINE_USD = 0.59;
export const BASELINE_IDLE_MS = 300000;
export const IDLE_FLOOR_MS = 60 * 1000;
export const IDLE_CEILING_MS = 12 * 60 * 1000;
export const IMAGE =
  "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404";
export const ENTRYPOINT = Object.freeze(["/opt/nvidia/nvidia_entrypoint.sh"]);
export const CMD = Object.freeze([
  "/bin/bash",
  "-lc",
  "mkdir -p /workspace/nook-local-llm-trial/logs; setsid /workspace/nook-local-llm-trial/start-all.sh >/workspace/nook-local-llm-trial/logs/start-all-boot.log 2>&1 </dev/null & exec /start.sh",
]);
export const IN_STOCK = Object.freeze(["LOW", "MEDIUM", "HIGH"]);
export const CLASS_ORDER = Object.freeze(["standard", "budget", "strong"]);

/** Allowlist: cheapest suitable class first; step up only if that class is out. */
export const GPU_ALLOWLIST = Object.freeze([
  {
    id: "NVIDIA A40",
    name: "A40",
    class: "standard",
    typicalUsd: 0.59,
    aliases: ["a40"],
  },
  {
    id: "NVIDIA RTX A6000",
    name: "RTX A6000",
    class: "standard",
    typicalUsd: 0.69,
    aliases: ["rtx a6000", "a6000"],
  },
  {
    id: "NVIDIA L40",
    name: "L40",
    class: "standard",
    typicalUsd: 0.82,
    aliases: ["l40"],
  },
  {
    id: "NVIDIA L40S",
    name: "L40S",
    class: "standard",
    typicalUsd: 1.09,
    aliases: ["l40s"],
  },
  {
    id: "NVIDIA RTX 6000 Ada Generation",
    name: "RTX 6000 Ada",
    class: "standard",
    typicalUsd: 1.09,
    aliases: ["rtx 6000 ada generation", "rtx 6000 ada", "6000 ada"],
  },
  {
    id: "NVIDIA RTX PRO 5000",
    name: "RTX PRO 5000",
    class: "standard",
    typicalUsd: 0.96,
    aliases: [
      "rtx pro 5000",
      "nvidia rtx pro 5000 blackwell",
      "rtx pro 5000 blackwell",
    ],
  },
  {
    id: "NVIDIA RTX A5000",
    name: "RTX A5000",
    class: "budget",
    typicalUsd: 0.27,
    aliases: ["rtx a5000", "a5000"],
  },
  {
    id: "NVIDIA GeForce RTX 4090",
    name: "RTX 4090",
    class: "budget",
    typicalUsd: 0.89,
    aliases: ["geforce rtx 4090", "rtx 4090"],
  },
  {
    id: "NVIDIA A100 80GB PCIe",
    name: "A100 PCIe",
    class: "strong",
    typicalUsd: 2.09,
    aliases: ["a100 80gb pcie", "a100 pcie"],
  },
  {
    id: "NVIDIA A100-SXM4-80GB",
    name: "A100 SXM",
    class: "strong",
    typicalUsd: 2.19,
    aliases: ["a100-sxm4-80gb", "a100 sxm", "a100 sxm 80gb"],
  },
  {
    id: "NVIDIA H100 PCIe",
    name: "H100 PCIe",
    class: "strong",
    typicalUsd: 2.89,
    aliases: ["h100 pcie"],
  },
  {
    id: "NVIDIA H100 80GB HBM3",
    name: "H100 SXM",
    class: "strong",
    typicalUsd: 4.39,
    aliases: ["h100 80gb hbm3", "h100 sxm", "h100 80gb hbm3 (h100 sxm)"],
  },
]);

function norm(s) {
  return String(s || "")
    .toLowerCase()
    .replace(/^nvidia\s+/, "")
    .replace(/[()]/g, " ")
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function isForbiddenPodId(id, name) {
  const sid = String(id || "").trim().toLowerCase();
  const sname = String(name || "").trim().toLowerCase();
  if (sid && FORBIDDEN_POD_IDS.includes(sid)) return true;
  if (sname && FORBIDDEN_POD_NAMES.includes(sname)) return true;
  if (sid && FORBIDDEN_POD_NAMES.includes(sid)) return true;
  return false;
}

export function computeIdleMs(hourlyUsd) {
  const p = Number(hourlyUsd);
  if (!Number.isFinite(p) || p <= 0) return BASELINE_IDLE_MS;
  const ms = Math.round((BASELINE_IDLE_MS * BASELINE_USD) / p);
  return Math.min(IDLE_CEILING_MS, Math.max(IDLE_FLOOR_MS, ms));
}

export function formatIdleZh(idleMs) {
  const ms = Number(idleMs);
  if (!Number.isFinite(ms) || ms <= 0) return "5 分鐘";
  const minutes = ms / 60000;
  if (Math.abs(minutes - Math.round(minutes)) < 0.05) {
    return `${Math.round(minutes)} 分鐘`;
  }
  const one = Math.round(minutes * 10) / 10;
  return `約 ${one} 分鐘`;
}

export function formatUsdHr(hourlyUsd) {
  const p = Number(hourlyUsd);
  if (!Number.isFinite(p) || p <= 0) return "";
  return p.toFixed(2).replace(/0$/, "").replace(/\.0$/, ".00") === p.toFixed(2)
    ? `US$${p.toFixed(2)}`
    : `US$${String(p)}`;
}

export function formatUsdHrSimple(hourlyUsd) {
  const p = Number(hourlyUsd);
  if (!Number.isFinite(p) || p <= 0) return "";
  const t = p.toFixed(2);
  return `US$${t}`;
}

export function formatGpuLine(info) {
  if (!info) return "";
  const name = String(info.gpuName || info.name || info.gpuId || "").trim();
  const cost = formatUsdHrSimple(info.cost || info.hourlyUsd);
  const idle = formatIdleZh(info.idleMs || computeIdleMs(info.cost || info.hourlyUsd));
  if (!name && !cost) return "";
  const bits = [];
  if (name) bits.push(name);
  if (cost) bits.push(`每小時 ${cost}`);
  if (idle) bits.push(`閒置 ${idle}會停機`);
  return bits.join("，");
}

export function matchAllowlist(gpu) {
  if (!gpu) return null;
  const id = norm(gpu.id);
  const name = norm(gpu.name);
  for (const spec of GPU_ALLOWLIST) {
    const ids = [norm(spec.id), norm(spec.name), ...(spec.aliases || []).map(norm)];
    if (ids.includes(id) || (name && ids.includes(name))) return spec;
  }
  return null;
}

export function mtlAvailability(gpu) {
  const dcs = gpu && gpu.dataCenters;
  if (!Array.isArray(dcs)) return "";
  for (const dc of dcs) {
    if (!dc || typeof dc !== "object") continue;
    const id = dc.id || dc.dataCenterId || dc.name;
    if (id === DATACENTER_ID) {
      return String(dc.availability || "").toUpperCase();
    }
  }
  return "";
}

export function inStockInMtl(gpu) {
  return IN_STOCK.includes(mtlAvailability(gpu));
}

export function catalogPriceUsd(gpu) {
  if (!gpu || typeof gpu !== "object") return null;
  const p = gpu.price;
  if (p && typeof p.secure === "number" && Number.isFinite(p.secure) && p.secure > 0) {
    return p.secure;
  }
  if (typeof gpu.securePrice === "number" && gpu.securePrice > 0) return gpu.securePrice;
  return null;
}

export function catalogGpus(data) {
  if (!data) return [];
  if (Array.isArray(data)) return data;
  if (Array.isArray(data.gpus)) return data.gpus;
  if (Array.isArray(data.items)) return data.items;
  if (data.data && Array.isArray(data.data.gpus)) return data.data.gpus;
  if (Array.isArray(data.data)) return data.data;
  return [];
}

/**
 * Pick the cheapest in-stock allowlisted GPU in CA-MTL-1, class by class.
 * Ignores global availability and other datacenters. Skips cards above $5/hr.
 */
export function pickGpu(gpus) {
  const candidates = [];
  for (const gpu of gpus || []) {
    if (!gpu || gpu.secure === false) continue;
    const spec = matchAllowlist(gpu);
    if (!spec) continue;
    if (!inStockInMtl(gpu)) continue;
    const price = catalogPriceUsd(gpu) ?? spec.typicalUsd;
    if (!Number.isFinite(price) || price <= 0 || price > PRICE_CAP_USD) continue;
    candidates.push({
      id: gpu.id || spec.id,
      name: gpu.name || spec.name,
      class: spec.class,
      hourlyUsd: price,
      memory: gpu.memory,
      availability: mtlAvailability(gpu),
    });
  }
  for (const cls of CLASS_ORDER) {
    const group = candidates.filter((c) => c.class === cls);
    if (!group.length) continue;
    group.sort(
      (a, b) => a.hourlyUsd - b.hourlyUsd || String(a.id).localeCompare(String(b.id)),
    );
    return group[0];
  }
  return null;
}

export function startFailPhase(act) {
  if (!act || act.ok || act.status === 409) return null;
  const detail = [
    act.data && act.data.detail,
    act.data && act.data.title,
    act.data && act.data.message,
    typeof act.data === "string" ? act.data : "",
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  if (
    detail.includes("not enough free gpu") ||
    (detail.includes("not enough") && detail.includes("gpu")) ||
    detail.includes("no available gpu") ||
    (detail.includes("insufficient") && detail.includes("gpu")) ||
    (act.status === 400 && detail.includes("gpu"))
  ) {
    return "no_capacity";
  }
  return "error";
}

/**
 * After the existing pod failed to start (or is gone), decide whether to
 * create a new CA-MTL-1 pod or keep the wait page on 而家開唔到.
 */
export function planAfterExistingStart({
  startOk,
  startStatus,
  failPhase,
  catalogPick,
  podMissing,
} = {}) {
  if (startOk || startStatus === 409) {
    return { action: "use_existing", phase: "starting" };
  }
  if (failPhase === "no_capacity" || podMissing) {
    if (catalogPick) {
      return { action: "create", pick: catalogPick, phase: "starting" };
    }
    return { action: "none", phase: "no_capacity" };
  }
  if (failPhase === "error") {
    return { action: "none", phase: "error" };
  }
  return { action: "none", phase: failPhase || "error" };
}

export function podNameForPick(pick) {
  const raw = String((pick && (pick.name || pick.id)) || "gpu")
    .toLowerCase()
    .replace(/^nvidia\s+/, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 24);
  return raw ? `nook-hybrid-trial-${raw}` : "nook-hybrid-trial";
}

export function createPodBody({ gpuId, env, name } = {}) {
  const body = {
    name: name || "nook-hybrid-trial",
    image: IMAGE,
    cloud: "SECURE",
    gpu: { id: gpuId, count: 1 },
    dataCenterIds: [DATACENTER_ID],
    disk: 30,
    ports: ["9932/http", "8888/http"],
    startJupyter: true,
    mounts: { network: [{ volumeId: VOLUME_ID, path: "/workspace" }] },
    entrypoint: [...ENTRYPOINT],
    cmd: [...CMD],
  };
  if (env && typeof env === "object") body.env = env;
  return body;
}

export function createdPodId(data) {
  if (!data || typeof data !== "object") return "";
  const id = data.id || data.podId || (data.pod && data.pod.id) || "";
  return String(id).trim();
}

export function listPods(data) {
  if (!data) return [];
  if (Array.isArray(data)) return data;
  if (Array.isArray(data.pods)) return data.pods;
  if (Array.isArray(data.items)) return data.items;
  if (data.data && Array.isArray(data.data.pods)) return data.data.pods;
  if (Array.isArray(data.data)) return data.data;
  return [];
}

export function canTerminateSupersededPod({
  id,
  name,
  status,
  activePodId,
} = {}) {
  if (!id || isForbiddenPodId(id, name)) return false;
  if (activePodId && id === activePodId) return false;
  const st = String(status || "").toUpperCase();
  if (st !== "EXITED" && st !== "STOPPED") return false;
  const n = String(name || "");
  if (!n.startsWith("nook-hybrid-trial")) return false;
  return true;
}

export function resolvePodId(env, state) {
  const active =
    state && typeof state.activePodId === "string" ? state.activePodId.trim() : "";
  if (active && !isForbiddenPodId(active)) return active;
  const fallback = String((env && env.RUNPOD_POD_ID) || FALLBACK_POD_ID).trim();
  if (fallback && !isForbiddenPodId(fallback)) return fallback;
  return FALLBACK_POD_ID;
}
