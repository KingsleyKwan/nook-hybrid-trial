import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  PIN_SUCCESS_STARTS_GPU,
  requestNeedsGpu,
  normalizeWriter,
  gpuStatusMessage,
  grokOnlyTraffic,
  isAppDocumentPath,
  isGpuJobPath,
} from "./gpu-defer.js";
import {
  PIN_SUCCESS_STARTS_GPU as fromWorker,
  requestNeedsGpu as needsFromWorker,
  wantsJson,
} from "./worker.js";

const src = readFileSync(new URL("./worker.js", import.meta.url), "utf8");

describe("deferred GPU policy", () => {
  it("never starts a card on PIN success", () => {
    assert.equal(PIN_SUCCESS_STARTS_GPU, false);
    assert.equal(fromWorker, false);
    const wake = src.slice(
      src.indexOf("async function handleWake("),
      src.indexOf("async function handleWakeStatus"),
    );
    assert.equal(wake.includes("wakeOrCreate"), false);
    assert.equal(wake.includes("startPod("), false);
    assert.equal(wake.includes("createPickedPod"), false);
    assert.equal(wake.includes("requestGpuWake"), false);
    assert.match(wake, /deferredGpu: true/);
    assert.match(wake, /ready: true/);
  });

  it("does not start a card from wake-status unless gpuRequested is set", () => {
    const status = src.slice(
      src.indexOf("async function handleWakeStatus"),
      src.indexOf("function hopHop"),
    );
    assert.match(status, /if \(!state\.gpuRequested\)/);
    assert.match(status, /phase: "deferred"/);
    const before = status.slice(0, status.indexOf("if (!state.gpuRequested)"));
    assert.equal(before.includes("wakeOrCreate"), false);
  });

  it("classifies image and local-7B requests as GPU, Grok-only as not", () => {
    assert.equal(requestNeedsGpu("/api/image", "POST", { hint: "場面" }), true);
    assert.equal(requestNeedsGpu("/api/identity/candidates", "POST", { count: 4 }), true);
    assert.equal(requestNeedsGpu("/api/case/still", "GET", null), true);
    assert.equal(requestNeedsGpu("/api/case/stills/x/y.jpg", "GET", null), true);
    assert.equal(requestNeedsGpu("/api/scene-images/1.jpg", "GET", null), true);
    assert.equal(
      requestNeedsGpu("/api/chat", "POST", { message: "你好", writer: "local" }),
      true,
    );
    assert.equal(
      requestNeedsGpu("/api/chat", "POST", { message: "你好", writer: "本機 7B" }),
      true,
    );
    assert.equal(requestNeedsGpu("/api/writer", "POST", { writer: "local" }), true);
    // GET job polls are status-only and must not be classed as GPU work.
    assert.equal(requestNeedsGpu("/api/jobs/abc", "GET", null), false);
    assert.equal(requestNeedsGpu("/api/image/jobs/abc", "GET", null), false);
    assert.equal(isGpuJobPath("/api/jobs/abc"), true);
    assert.equal(needsFromWorker("/api/image", "POST", {}), true);
    assert.equal(needsFromWorker("/api/writer", "POST", { writer: "local" }), true);

    assert.equal(requestNeedsGpu("/api/chat", "POST", { message: "你好", writer: "grok" }), false);
    assert.equal(requestNeedsGpu("/api/chat", "POST", { message: "你好" }), false);
    assert.equal(requestNeedsGpu("/api/wake", "POST", { pin: "x" }), false);
    assert.equal(requestNeedsGpu("/api/wake-status", "GET", null), false);
    assert.equal(requestNeedsGpu("/api/login", "POST", { pin: "x" }), false);
    assert.equal(requestNeedsGpu("/", "GET", null), false);
    assert.equal(requestNeedsGpu("/case", "GET", null), false);
    assert.equal(requestNeedsGpu("/api/status", "GET", null), false);
    assert.equal(requestNeedsGpu("/api/history", "GET", null), false);
    assert.equal(requestNeedsGpu("/api/case/auto-image", "POST", { auto_image: true }), false);
    assert.equal(requestNeedsGpu("/api/settings", "POST", { auto_image: false }), false);
    assert.equal(grokOnlyTraffic("/api/chat", "POST", { writer: "grok" }), true);
  });

  it("normalizes local writer labels and gpu status copy", () => {
    assert.equal(normalizeWriter("本機 7B"), "local");
    assert.equal(normalizeWriter("qwen2.5-7b"), "local");
    assert.equal(normalizeWriter("grok"), "grok");
    assert.equal(normalizeWriter(""), "grok");
    assert.equal(gpuStatusMessage("starting"), "顯示卡開緊……");
    assert.equal(gpuStatusMessage("generating"), "出緊圖……");
    assert.ok(isAppDocumentPath("/"));
    assert.ok(isAppDocumentPath("/case"));
    assert.ok(isAppDocumentPath("/static/puppet-placeholder.jpg"));
  });
});

describe("deferred GPU fetch wiring", () => {
  it("serves the app after PIN and only wakes a card for GPU work", () => {
    assert.match(src, /isAppDocumentPath\(inUrl\.pathname\)/);
    assert.match(src, /serveAppDocument/);
    assert.match(src, /requestNeedsGpu\(/);
    assert.match(src, /requestGpuWake\(/);
    assert.match(src, /handleGrokChat/);
    assert.match(src, /handleOffpodApi/);
    assert.match(src, /handleJobPoll/);
    // leftover stopped pods must not bounce an authed user back to the PIN page
    const fetch = src.slice(src.indexOf("export default {"));
    assert.doesNotMatch(
      fetch,
      /If pod is stopped, ask for PIN again even with a leftover session/,
    );
    // default 開緊機 wait is no longer the authed path
    assert.doesNotMatch(fetch, /return htmlResponse\(waitPage\("starting"\)\);/);
  });

  it("keeps JSON vs HTML wake behaviour and does not prefetch a card", () => {
    const wake = src.slice(
      src.indexOf("async function handleWake("),
      src.indexOf("async function handleWakeStatus"),
    );
    assert.match(wake, /const json = wantsJson\(request\)/);
    assert.match(wake, /htmlResponse\(pinPage\("通行碼不正確"\), 403\)/);
    assert.doesNotMatch(src, /setInterval\(/);
    assert.doesNotMatch(src, /prefetch/i);
    assert.ok(wantsJson);
  });
});

describe("GPU start persistence and surfacing", () => {
  it("persists gpuRequested before wakeOrCreate and keeps it if wake throws", () => {
    const fn = src.slice(
      src.indexOf("async function requestGpuWake"),
      src.indexOf("function gpuJobKind"),
    );
    const firstSave = fn.indexOf("await saveState");
    const wake = fn.indexOf("await wakeOrCreate");
    assert.ok(firstSave >= 0, "requestGpuWake must saveState");
    assert.ok(wake >= 0, "requestGpuWake must call wakeOrCreate");
    assert.ok(firstSave < wake, "gpuRequested must be persisted before wakeOrCreate");
    assert.match(fn, /gpuRequested\s*=\s*true/);
    const catchPart = fn.slice(fn.indexOf("catch"));
    assert.match(catchPart, /saveState/);
    assert.match(catchPart, /lastStartPhase/);
    assert.match(catchPart, /error/);
  });

  it("surfaces no_capacity or error on /api/status and job poll", () => {
    const status = src.slice(
      src.indexOf('if (pathname === "/api/status" && method === "GET")'),
      src.indexOf('if (pathname === "/api/writers" && method === "GET")'),
    );
    assert.match(status, /lastStartPhase/);
    assert.match(status, /no_capacity/);
    const poll = src.slice(
      src.indexOf("async function handleJobPoll"),
      src.indexOf("async function forwardImageJob"),
    );
    assert.match(poll, /no_capacity/);
    assert.match(poll, /lastStartPhase/);
    assert.match(poll, /gpuFailBody|status: phase/);
  });

  it("local writer offpod path wakes instead of faking a start-only response", () => {
    const off = src.slice(
      src.indexOf('if (pathname === "/api/writer" && method === "POST")'),
      src.indexOf('if (pathname === "/api/history" && method === "GET")'),
    );
    assert.match(off, /requestGpuWake/);
    assert.match(off, /putJob|pendingGpuBody/);
    assert.doesNotMatch(
      off,
      /return jsonResponse\(\{ ok: true, writer, deferredGpu: writer !== "local"/,
    );
  });

  it("does not start a card for Grok-only writer changes or chat", () => {
    assert.equal(requestNeedsGpu("/api/writer", "POST", { writer: "grok" }), false);
    assert.equal(requestNeedsGpu("/api/chat", "POST", { message: "你好", writer: "grok" }), false);
    assert.equal(grokOnlyTraffic("/api/writer", "POST", { writer: "grok" }), true);
    assert.equal(grokOnlyTraffic("/api/chat", "POST", { message: "你好" }), true);
  });
});

describe("wake lock and list-before-create wiring", () => {
  it("wakeOrCreate lists pods and uses the 180s lock before create/start", () => {
    const fn = src.slice(
      src.indexOf("async function wakeOrCreate"),
      src.indexOf("async function maybeTerminateSuperseded"),
    );
    assert.match(fn, /decideWakeAction/);
    assert.match(fn, /isGpuWakeLocked|runpodStartBlockedByLock/);
    assert.match(fn, /GET", "\/v2\/pods"/);
    assert.match(fn, /acquireGpuWakeLock/);
    const createAt = fn.lastIndexOf("createPickedPod");
    const listAt = fn.indexOf("/v2/pods");
    assert.ok(listAt >= 0 && (createAt < 0 || listAt < createAt), "list pods before create");
  });

  it("requestGpuWake returns starting when the lock is held and does not skip persist", () => {
    const fn = src.slice(
      src.indexOf("async function requestGpuWake"),
      src.indexOf("function gpuJobKind"),
    );
    assert.match(fn, /runpodStartBlockedByLock|isGpuWakeLocked/);
    assert.match(fn, /phase: "starting"/);
    const firstSave = fn.indexOf("await saveState");
    const lockCheck = fn.search(/runpodStartBlockedByLock|isGpuWakeLocked/);
    assert.ok(firstSave >= 0 && lockCheck > firstSave);
  });

  it("/api/status still does not call wakeOrCreate", () => {
    const status = src.slice(
      src.indexOf('if (pathname === "/api/status" && method === "GET")'),
      src.indexOf('if (pathname === "/api/writers" && method === "GET")'),
    );
    assert.equal(status.includes("wakeOrCreate"), false);
    assert.equal(status.includes("startPod("), false);
    assert.equal(status.includes("createPickedPod"), false);
  });
});
