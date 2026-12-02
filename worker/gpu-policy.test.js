import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  BASELINE_IDLE_MS,
  IDLE_CEILING_MS,
  IDLE_FLOOR_MS,
  canTerminateSupersededPod,
  computeIdleMs,
  createPodBody,
  formatIdleZh,
  pickGpu,
  planAfterExistingStart,
  podNameForPick,
  startFailPhase,
  VOLUME_ID,
  DATACENTER_ID,
  FALLBACK_POD_ID,
  WAKE_LOCK_TTL_MS,
  isGpuWakeLocked,
  acquireGpuWakeLock,
  selectReusablePod,
  decideWakeAction,
} from "./gpu-policy.js";
import { runpodStartBlockedByLock } from "./gpu-defer.js";

function gpu(id, name, { mtl, other, price, secure = true, memory } = {}) {
  const dataCenters = [];
  if (other) {
    dataCenters.push({
      id: other.id || "EU-SE-1",
      name: other.id || "EU-SE-1",
      availability: other.availability || "HIGH",
    });
  }
  if (mtl) {
    dataCenters.push({
      id: "CA-MTL-1",
      name: "CA-MTL-1",
      availability: mtl,
    });
  }
  return {
    id,
    name,
    memory,
    secure,
    availability: mtl || (other && other.availability) || "NONE",
    price: { secure: price, community: 0.1 },
    dataCenters: dataCenters.length ? dataCenters : undefined,
  };
}

describe("computeIdleMs", () => {
  it("keeps the A40 baseline at 5 minutes", () => {
    assert.equal(computeIdleMs(0.59), 300000);
    assert.equal(computeIdleMs(0.59), BASELINE_IDLE_MS);
  });

  it("scales L40 $0.82 to about 3.6 minutes", () => {
    const ms = computeIdleMs(0.82);
    assert.equal(ms, Math.round((300000 * 0.59) / 0.82));
    assert.ok(ms > 3.5 * 60000 && ms < 3.7 * 60000);
    assert.equal(formatIdleZh(ms), "約 3.6 分鐘");
  });

  it("scales A5000 $0.27 to about 11 minutes (under the 12-minute ceiling)", () => {
    const ms = computeIdleMs(0.27);
    assert.equal(ms, Math.round((300000 * 0.59) / 0.27));
    assert.ok(ms < IDLE_CEILING_MS);
    assert.ok(ms > 10 * 60000 && ms < 12 * 60000);
    assert.equal(formatIdleZh(ms), "約 10.9 分鐘");
  });

  it("floors H100 SXM $4.39 at 60 seconds", () => {
    const raw = Math.round((300000 * 0.59) / 4.39);
    assert.ok(raw < IDLE_FLOOR_MS);
    assert.equal(computeIdleMs(4.39), IDLE_FLOOR_MS);
    assert.equal(formatIdleZh(IDLE_FLOOR_MS), "1 分鐘");
  });

  it("ceilings a very cheap card at 12 minutes", () => {
    assert.equal(computeIdleMs(0.1), IDLE_CEILING_MS);
    assert.equal(formatIdleZh(IDLE_CEILING_MS), "12 分鐘");
  });

  it("falls back to 5 minutes when the price is missing", () => {
    assert.equal(computeIdleMs(0), BASELINE_IDLE_MS);
    assert.equal(computeIdleMs(NaN), BASELINE_IDLE_MS);
    assert.equal(computeIdleMs(undefined), BASELINE_IDLE_MS);
  });
});

describe("pickGpu order", () => {
  it("prefers in-stock A40 over a more expensive strong card", () => {
    const pick = pickGpu([
      gpu("NVIDIA H100 80GB HBM3", "H100 SXM", { mtl: "LOW", price: 4.39 }),
      gpu("NVIDIA A40", "A40", { mtl: "LOW", price: 0.59 }),
    ]);
    assert.ok(pick);
    assert.equal(pick.id, "NVIDIA A40");
    assert.equal(pick.class, "standard");
    assert.equal(pick.hourlyUsd, 0.59);
  });

  it("picks the cheapest in-stock standard card (A6000 over L40)", () => {
    const pick = pickGpu([
      gpu("NVIDIA L40", "L40", { mtl: "HIGH", price: 0.82 }),
      gpu("NVIDIA RTX A6000", "RTX A6000", { mtl: "MEDIUM", price: 0.69 }),
    ]);
    assert.equal(pick.id, "NVIDIA RTX A6000");
    assert.equal(pick.hourlyUsd, 0.69);
  });

  it("steps up to L40 when A40 is out in CA-MTL-1", () => {
    const pick = pickGpu([
      gpu("NVIDIA A40", "A40", { mtl: "NONE", price: 0.59 }),
      gpu("NVIDIA L40", "L40", { mtl: "LOW", price: 0.82 }),
      gpu("NVIDIA H100 80GB HBM3", "H100 SXM", { mtl: "LOW", price: 4.39 }),
    ]);
    assert.equal(pick.id, "NVIDIA L40");
  });

  it("ignores stock in other datacenters even if cheaper", () => {
    const pick = pickGpu([
      gpu("NVIDIA A40", "A40", {
        other: { id: "EU-SE-1", availability: "HIGH" },
        price: 0.59,
      }),
      gpu("NVIDIA RTX A6000", "RTX A6000", {
        other: { id: "US-GA-2", availability: "HIGH" },
        price: 0.69,
      }),
      gpu("NVIDIA H100 80GB HBM3", "H100 SXM", { mtl: "LOW", price: 4.39 }),
    ]);
    assert.equal(pick.id, "NVIDIA H100 80GB HBM3");
    assert.equal(pick.class, "strong");
  });

  it("uses budget 24GB only when no standard 48GB card is in stock in CA-MTL-1", () => {
    const withStandard = pickGpu([
      gpu("NVIDIA A40", "A40", { mtl: "LOW", price: 0.59 }),
      gpu("NVIDIA RTX A5000", "RTX A5000", { mtl: "HIGH", price: 0.27 }),
    ]);
    assert.equal(withStandard.id, "NVIDIA A40");

    const budgetOnly = pickGpu([
      gpu("NVIDIA A40", "A40", { other: { id: "EU-SE-1", availability: "HIGH" }, price: 0.59 }),
      gpu("NVIDIA RTX A5000", "RTX A5000", { mtl: "LOW", price: 0.27 }),
      gpu("NVIDIA H100 80GB HBM3", "H100 SXM", { mtl: "LOW", price: 4.39 }),
    ]);
    assert.equal(budgetOnly.id, "NVIDIA RTX A5000");
    assert.equal(budgetOnly.class, "budget");
  });

  it("within budget, prefers the cheaper A5000 over a 4090", () => {
    const pick = pickGpu([
      gpu("NVIDIA GeForce RTX 4090", "RTX 4090", { mtl: "LOW", price: 0.89 }),
      gpu("NVIDIA RTX A5000", "RTX A5000", { mtl: "MEDIUM", price: 0.27 }),
    ]);
    assert.equal(pick.id, "NVIDIA RTX A5000");
  });

  it("uses an in-stock 80GB card when nothing cheaper is in CA-MTL-1", () => {
    const pick = pickGpu([
      gpu("NVIDIA A40", "A40", { price: 0.59 }),
      gpu("NVIDIA H100 80GB HBM3", "H100 SXM", { mtl: "LOW", price: 4.39 }),
    ]);
    assert.equal(pick.id, "NVIDIA H100 80GB HBM3");
    assert.equal(pick.hourlyUsd, 4.39);
  });

  it("skips cards above the $5/hr cap even if they are in stock in CA-MTL-1", () => {
    const pick = pickGpu([
      {
        id: "NVIDIA B200",
        name: "B200",
        secure: true,
        price: { secure: 7.99 },
        dataCenters: [{ id: "CA-MTL-1", name: "CA-MTL-1", availability: "LOW" }],
      },
      gpu("NVIDIA H100 80GB HBM3", "H100 SXM", { mtl: "LOW", price: 4.39 }),
    ]);
    assert.equal(pick.id, "NVIDIA H100 80GB HBM3");
  });

  it("returns null when nothing allowlisted is in stock in CA-MTL-1", () => {
    const pick = pickGpu([
      gpu("NVIDIA A40", "A40", { other: { id: "EU-SE-1", availability: "HIGH" }, price: 0.59 }),
      gpu("NVIDIA B200", "B200", { mtl: "LOW", price: 7.99 }),
      gpu("NVIDIA L40", "L40", { mtl: "NONE", price: 0.82 }),
    ]);
    assert.equal(pick, null);
  });

  it("matches the RTX PRO 5000 Blackwell catalog id as a standard card", () => {
    const pick = pickGpu([
      gpu("NVIDIA RTX PRO 5000 Blackwell", "RTX PRO 5000", {
        mtl: "LOW",
        price: 0.96,
      }),
      gpu("NVIDIA H100 PCIe", "H100 PCIe", { mtl: "LOW", price: 2.89 }),
    ]);
    assert.equal(pick.id, "NVIDIA RTX PRO 5000 Blackwell");
    assert.equal(pick.class, "standard");
  });

  it("ignores a community-only / secure:false card", () => {
    const pick = pickGpu([
      gpu("NVIDIA A40", "A40", { mtl: "HIGH", price: 0.59, secure: false }),
      gpu("NVIDIA L40", "L40", { mtl: "LOW", price: 0.82 }),
    ]);
    assert.equal(pick.id, "NVIDIA L40");
  });
});

describe("host-full vs no-stock", () => {
  const hostFull = startFailPhase({
    ok: false,
    status: 400,
    data: { detail: "There are not enough free GPUs on the host machine" },
  });

  it("classifies a full host as no_capacity", () => {
    assert.equal(hostFull, "no_capacity");
  });

  it("does not treat a 409 (already starting) as a failure", () => {
    assert.equal(startFailPhase({ ok: false, status: 409, data: {} }), null);
    assert.deepEqual(
      planAfterExistingStart({ startOk: false, startStatus: 409 }),
      { action: "use_existing", phase: "starting" },
    );
  });

  it("creates a new pod when the host is full but CA-MTL-1 has stock", () => {
    const pick = pickGpu([
      gpu("NVIDIA H100 80GB HBM3", "H100 SXM", { mtl: "LOW", price: 4.39 }),
    ]);
    const plan = planAfterExistingStart({
      startOk: false,
      startStatus: 400,
      failPhase: hostFull,
      catalogPick: pick,
    });
    assert.equal(plan.action, "create");
    assert.equal(plan.phase, "starting");
    assert.equal(plan.pick.id, "NVIDIA H100 80GB HBM3");
  });

  it("keeps 而家開唔到 when the host is full and nothing is in stock", () => {
    const plan = planAfterExistingStart({
      startOk: false,
      startStatus: 400,
      failPhase: hostFull,
      catalogPick: pickGpu([
        gpu("NVIDIA A40", "A40", { other: { id: "EU-SE-1", availability: "HIGH" }, price: 0.59 }),
      ]),
    });
    assert.equal(plan.action, "none");
    assert.equal(plan.phase, "no_capacity");
  });

  it("creates when the existing pod is gone and stock exists", () => {
    const pick = pickGpu([
      gpu("NVIDIA L40S", "L40S", { mtl: "MEDIUM", price: 1.09 }),
    ]);
    const plan = planAfterExistingStart({
      podMissing: true,
      catalogPick: pick,
    });
    assert.equal(plan.action, "create");
    assert.equal(plan.pick.id, "NVIDIA L40S");
  });

  it("uses the existing pod when start succeeds", () => {
    const plan = planAfterExistingStart({
      startOk: true,
      startStatus: 200,
      catalogPick: pickGpu([
        gpu("NVIDIA H100 80GB HBM3", "H100 SXM", { mtl: "LOW", price: 4.39 }),
      ]),
    });
    assert.equal(plan.action, "use_existing");
  });

  it("returns error (and does not create) on a non-capacity start failure", () => {
    const failPhase = startFailPhase({
      ok: false,
      status: 500,
      data: { message: "internal error" },
    });
    assert.equal(failPhase, "error");
    const plan = planAfterExistingStart({
      startOk: false,
      startStatus: 500,
      failPhase,
      catalogPick: pickGpu([
        gpu("NVIDIA A40", "A40", { mtl: "LOW", price: 0.59 }),
      ]),
    });
    assert.equal(plan.action, "none");
    assert.equal(plan.phase, "error");
  });
});

describe("create pod body and cleanup guards", () => {
  it("builds a Secure Cloud CA-MTL-1 body on the trial volume", () => {
    const body = createPodBody({
      gpuId: "NVIDIA H100 80GB HBM3",
      name: "nook-hybrid-trial-h100-sxm",
    });
    assert.equal(body.cloud, "SECURE");
    assert.deepEqual(body.dataCenterIds, [DATACENTER_ID]);
    assert.deepEqual(body.mounts.network, [
      { volumeId: VOLUME_ID, path: "/workspace" },
    ]);
    assert.equal(body.gpu.count, 1);
    assert.equal(body.gpu.id, "NVIDIA H100 80GB HBM3");
    assert.ok(!("queue" in body));
    assert.equal(body.startJupyter, true);
    assert.deepEqual(body.ports, ["9932/http", "8888/http"]);
  });

  it("names a new pod with the nook-hybrid-trial prefix", () => {
    assert.equal(
      podNameForPick({ name: "H100 SXM", id: "NVIDIA H100 80GB HBM3" }),
      "nook-hybrid-trial-h100-sxm",
    );
  });

  it("only terminates superseded EXITED nook-hybrid-trial pods", () => {
    assert.equal(
      canTerminateSupersededPod({
        id: FALLBACK_POD_ID,
        name: "nook-hybrid-trial",
        status: "EXITED",
        activePodId: "newpod123",
      }),
      true,
    );
    assert.equal(
      canTerminateSupersededPod({
        id: FALLBACK_POD_ID,
        name: "nook-hybrid-trial",
        status: "RUNNING",
        activePodId: "newpod123",
      }),
      false,
    );
    assert.equal(
      canTerminateSupersededPod({
        id: "hupmwssi0x66u7",
        name: "bitter_pink_gull",
        status: "EXITED",
        activePodId: "newpod123",
      }),
      false,
    );
    assert.equal(
      canTerminateSupersededPod({
        id: "newpod123",
        name: "nook-hybrid-trial-h100-sxm",
        status: "EXITED",
        activePodId: "newpod123",
      }),
      false,
    );
    assert.equal(
      canTerminateSupersededPod({
        id: "sd5mb75m4rk6yr",
        name: "nook-hybrid-trial-h100-sxm",
        status: "EXITED",
        activePodId: "c7bc4h867c1x1q",
      }),
      false,
    );
  });
});

describe("wake lock and hard cap", () => {
  const now = Date.parse("2026-12-02T02:41:37Z");

  it("holds a 180s cooldown and reports 顯示卡開緊 phase", () => {
    assert.equal(WAKE_LOCK_TTL_MS, 180000);
    const state = {};
    assert.equal(isGpuWakeLocked(state, now), false);
    acquireGpuWakeLock(state, now);
    assert.equal(isGpuWakeLocked(state, now + 179000), true);
    assert.equal(runpodStartBlockedByLock(state, now + 179000), true);
    assert.equal(isGpuWakeLocked(state, now + 180000), false);
    const locked = decideWakeAction({
      state,
      now: now + 1000,
      pods: [],
      force: false,
      listOk: true,
    });
    assert.equal(locked.action, "wait");
    assert.equal(locked.phase, "starting");
    assert.equal(locked.reason, "cooldown");
  });

  it("concurrent later requests do not get a create action while locked", () => {
    const state = acquireGpuWakeLock({}, now);
    const a40 = {
      id: "c7bc4h867c1x1q",
      name: "nook-hybrid-trial-a40",
      status: "EXITED",
      gpu: { id: "NVIDIA A40" },
      mounts: { network: [{ volumeId: VOLUME_ID, path: "/workspace" }] },
    };
    const decision = decideWakeAction({
      state,
      now: now + 5000,
      pods: [a40],
      preferredId: "c7bc4h867c1x1q",
      listOk: true,
    });
    assert.equal(decision.action, "wait");
    assert.notEqual(decision.action, "create_allowed");
    assert.notEqual(decision.action, "resume");
  });

  it("reuses a RUNNING or CREATED A40 and will not allow a second create", () => {
    const running = {
      id: "live-a40",
      name: "nook-hybrid-trial-a40",
      status: "RUNNING",
      gpu: { id: "NVIDIA A40" },
      mounts: { network: [{ volumeId: VOLUME_ID, path: "/workspace" }] },
    };
    const created = {
      id: "created-a40",
      name: "nook-hybrid-trial-a40",
      status: "CREATED",
      gpuId: "NVIDIA A40",
      createdAt: "2026-12-02T02:41:38Z",
    };
    const stopped = {
      id: "c7bc4h867c1x1q",
      name: "nook-hybrid-trial-a40",
      status: "EXITED",
      gpu: { id: "NVIDIA A40" },
      networkVolumeId: VOLUME_ID,
      createdAt: "2026-11-26T16:17:56Z",
    };
    const reuseRun = selectReusablePod([running, stopped]);
    assert.equal(reuseRun.action, "reuse");
    assert.equal(reuseRun.pod.id, "live-a40");
    const reuseCreated = selectReusablePod([created, stopped]);
    assert.equal(reuseCreated.action, "reuse");
    assert.equal(reuseCreated.pod.id, "created-a40");
    const decided = decideWakeAction({
      state: {},
      now,
      pods: [running, created, stopped],
      listOk: true,
    });
    assert.equal(decided.action, "reuse");
    assert.notEqual(decided.action, "create_allowed");
  });

  it("resumes the unique volume-mounted STOPPED A40 instead of creating", () => {
    const main = {
      id: "c7bc4h867c1x1q",
      name: "nook-hybrid-trial-a40",
      status: "EXITED",
      gpu: { id: "NVIDIA A40" },
      mounts: { network: [{ volumeId: VOLUME_ID, path: "/workspace" }] },
      createdAt: "2026-11-26T16:17:56Z",
    };
    const later = {
      id: "d76k58vpx9uzf7",
      name: "nook-hybrid-trial-a40",
      status: "STOPPED",
      gpu: { id: "NVIDIA A40" },
      networkVolumeId: VOLUME_ID,
      createdAt: "2026-12-02T02:41:37Z",
    };
    const h100 = {
      id: "sd5mb75m4rk6yr",
      name: "nook-hybrid-trial-h100-sxm",
      status: "EXITED",
      gpu: { id: "NVIDIA H100 80GB HBM3" },
      networkVolumeId: VOLUME_ID,
    };
    const stray = {
      id: "hupmwssi0x66u7",
      name: "bitter_pink_gull",
      status: "EXITED",
      gpu: { id: "NVIDIA RTX A5000" },
      networkVolumeId: VOLUME_ID,
    };
    const pick = selectReusablePod([later, h100, stray, main], {
      preferredId: "bfcqdqgp5b5q6o",
    });
    assert.equal(pick.action, "resume");
    assert.equal(pick.pod.id, "c7bc4h867c1x1q");
    const decided = decideWakeAction({
      state: {},
      now,
      pods: [later, h100, stray, main],
      preferredId: "bfcqdqgp5b5q6o",
      listOk: true,
    });
    assert.equal(decided.action, "resume");
    assert.equal(decided.pod.id, "c7bc4h867c1x1q");
  });

  it("does not create when the pod list cannot be read", () => {
    const decided = decideWakeAction({
      state: {},
      now,
      pods: [],
      listOk: false,
    });
    assert.equal(decided.action, "wait");
    assert.equal(decided.reason, "list_failed");
    assert.equal(decided.phase, "starting");
  });
});
