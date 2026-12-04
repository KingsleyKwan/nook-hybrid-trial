import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";
import worker from "./worker.js";
import { isJobStatusPoll, requestNeedsGpu } from "./gpu-defer.js";

// Fake UPDATE_KEY for test HMAC only; not a real secret.
const TEST_KEY = "unit-test-key";

function memoryKv(initial = {}) {
  const store = new Map(Object.entries(initial));
  return {
    store,
    async get(key, opts) {
      if (!store.has(key)) return null;
      const v = store.get(key);
      if (opts && opts.type === "arrayBuffer") return v;
      return typeof v === "string" ? v : JSON.stringify(v);
    },
    async put(key, value) {
      store.set(key, value);
    },
    async delete(key) {
      store.delete(key);
    },
  };
}

async function wakeCookie() {
  const exp = Math.floor(Date.now() / 1000) + 3600;
  const raw = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(TEST_KEY),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const sig = await crypto.subtle.sign("HMAC", raw, new TextEncoder().encode("wake:" + exp));
  const hex = [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
  return `nook_wake_session=${exp}.${hex}`;
}

function ctxRecorder() {
  const tasks = [];
  return { tasks, waitUntil(p) { tasks.push(Promise.resolve(p).catch(() => {})); } };
}

const realFetch = globalThis.fetch;
let calls = [];

beforeEach(() => {
  calls = [];
  globalThis.fetch = async (input, init = {}) => {
    const url = typeof input === "string" ? input : input.url;
    const method = (init.method || (input && input.method) || "GET").toUpperCase();
    calls.push({ url, method });
    if (url.startsWith("https://api.runpod.io")) {
      return new Response(JSON.stringify({ id: "c7bc4h867c1x1q", status: "EXITED" }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }
    // Pod proxy probes: card is stopped.
    return new Response("stopped", { status: 502 });
  };
});

afterEach(() => {
  globalThis.fetch = realFetch;
});

function runpodMutations() {
  return calls.filter(
    (c) =>
      c.url.startsWith("https://api.runpod.io") &&
      (c.method !== "GET" || /\/(start|resume)/.test(c.url)),
  );
}

describe("job-status polling never wakes a card", () => {
  it("classifies GET / HEAD job polls as not needing a GPU", () => {
    for (const path of ["/api/jobs/abc", "/api/image/jobs/abc", "/api/jobs/abc/"]) {
      assert.equal(isJobStatusPoll(path, "GET"), true, path);
      assert.equal(requestNeedsGpu(path, "GET", null), false, path);
      assert.equal(requestNeedsGpu(path, "HEAD", null), false, path);
    }
    assert.equal(isJobStatusPoll("/api/jobs/abc", "POST"), false);
    // POST image generation and switching to 本機 7B still request a card.
    assert.equal(requestNeedsGpu("/api/image", "POST", { hint: "場面" }), true);
    assert.equal(requestNeedsGpu("/api/writer", "POST", { writer: "local" }), true);
  });

  it("GET /api/jobs/:id for a queued GPU job reports 顯示卡開緊 without starting a pod", async () => {
    const kv = memoryKv({
      "offpod:job:job-1": JSON.stringify({
        id: "job-1",
        kind: "image",
        status: "queued",
        phase: "starting",
        createdAt: Date.now(),
      }),
    });
    const env = { ORIGIN: kv, UPDATE_KEY: TEST_KEY, RUNPOD_POD_ID: "c7bc4h867c1x1q", RUNPOD_API_KEY: "unit" };
    const ctx = ctxRecorder();
    for (let i = 0; i < 3; i++) {
      const res = await worker.fetch(
        new Request("https://hybrid-ui.example/api/jobs/job-1", {
          headers: { cookie: await wakeCookie(), accept: "application/json" },
        }),
        env,
        ctx,
      );
      const body = await res.json();
      assert.equal(res.status, 200);
      assert.equal(body.job_id, "job-1");
      assert.equal(body.gpu_starting, true);
      assert.match(String(body.message), /顯示卡開緊/);
    }
    await Promise.all(ctx.tasks);
    assert.deepEqual(runpodMutations(), []);
    const state = JSON.parse((await kv.get("wake_state")) || "{}");
    assert.notEqual(state.gpuRequested, true, "a poll must not mark a GPU request");
  });

  it("GET /api/image/jobs/:id for an unknown job returns 404 without starting a pod", async () => {
    const kv = memoryKv();
    const env = { ORIGIN: kv, UPDATE_KEY: TEST_KEY, RUNPOD_POD_ID: "c7bc4h867c1x1q", RUNPOD_API_KEY: "unit" };
    const ctx = ctxRecorder();
    const res = await worker.fetch(
      new Request("https://hybrid-ui.example/api/image/jobs/missing", {
        headers: { cookie: await wakeCookie(), accept: "application/json" },
      }),
      env,
      ctx,
    );
    assert.equal(res.status, 404);
    await Promise.all(ctx.tasks);
    assert.deepEqual(runpodMutations(), []);
  });

  it("GET poll of a free-image job that fell back does not wake a card", async () => {
    const kv = memoryKv({
      "offpod:job:free-1": JSON.stringify({
        id: "free-1",
        kind: "scene",
        free_image: true,
        gpu_fallback: false,
        status: "running",
        phase: "pollinations",
        freeLockUntil: 0,
        payload: {},
        createdAt: Date.now(),
      }),
    });
    const env = { ORIGIN: kv, UPDATE_KEY: TEST_KEY, RUNPOD_POD_ID: "c7bc4h867c1x1q", RUNPOD_API_KEY: "unit" };
    const ctx = ctxRecorder();
    const res = await worker.fetch(
      new Request("https://hybrid-ui.example/api/jobs/free-1", {
        headers: { cookie: await wakeCookie(), accept: "application/json" },
      }),
      env,
      ctx,
    );
    assert.equal(res.status, 200);
    await Promise.all(ctx.tasks);
    assert.deepEqual(runpodMutations(), []);
  });
});
