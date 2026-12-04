import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";
import worker from "./worker.js";
import {
  stripStateSidecar,
  mergeSceneState,
  sanitizeSceneState,
  companionPanel,
} from "./story-status.js";

describe("off-pod <nook_state> parsing and 現場手記 panel", () => {
  it("strips a trailing sidecar and returns the parsed delta", () => {
    const raw = '「喂，你醒喇。」\n<nook_state>{"location":"套房洗手間","relationship_stage":"warming"}</nook_state>';
    const { visible, delta } = stripStateSidecar(raw);
    assert.equal(visible, "「喂，你醒喇。」");
    assert.deepEqual(delta, { location: "套房洗手間", relationship_stage: "warming" });
  });

  it("drops an unclosed sidecar and memory blocks from the visible text", () => {
    assert.equal(stripStateSidecar('正文<nook_state>{"location":').visible, "正文");
    const r = stripStateSidecar('正文\n<nook_state>{"mood":"平靜"}</nook_state>\n<nook_memory>{"a":1}</nook_memory>');
    assert.equal(r.visible, "正文");
    assert.deepEqual(r.delta, { mood: "平靜" });
    const bad = stripStateSidecar("正文\n<nook_state>{not json}</nook_state>");
    assert.equal(bad.visible, "正文");
    assert.equal(bad.delta, null);
  });

  it("matches the pod story_status.py companion panel shape", () => {
    const merged = mergeSceneState(sanitizeSceneState(null), {
      location: "套房洗手間",
      relationship_stage: "warming",
    });
    const panel = companionPanel(merged);
    assert.equal(panel.ok, true);
    assert.equal(panel.title, "現場手記");
    assert.equal(panel.ended, false);
    const rel = panel.fields.find((f) => f.key === "relations");
    assert.equal(rel.label, "關係");
    assert.equal(rel.value, "林晚晴（逐漸熟絡、你、林晚晴）");
    assert.equal(panel.fields.find((f) => f.key === "location").value, "套房洗手間");
    assert.deepEqual(Object.keys(panel.ledger).sort(), [
      "abilities", "condition", "items", "location", "relations", "schedule", "time",
    ]);
  });

  it("clamps numeric meter jumps to ±8 per turn", () => {
    const merged = mergeSceneState(sanitizeSceneState(null), { affection: 90 });
    assert.equal(merged.affection, 40);
  });
});

// ---- Worker integration: Grok chat (mocked xAI) + /api/status ----

const TEST_KEY = "unit-test-key";

function memoryKv() {
  const store = new Map();
  return {
    async get(key) {
      return store.has(key) ? store.get(key) : null;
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

const realFetch = globalThis.fetch;
let calls = [];
let grokReply = "";

beforeEach(() => {
  calls = [];
  globalThis.fetch = async (input, init = {}) => {
    const url = typeof input === "string" ? input : input.url;
    calls.push(url);
    if (url.startsWith("https://api.x.ai/")) {
      return new Response(
        JSON.stringify({ choices: [{ message: { content: grokReply } }] }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    }
    return new Response("stopped", { status: 502 });
  };
});

afterEach(() => {
  globalThis.fetch = realFetch;
});

async function chat(env, cookie, message) {
  const res = await worker.fetch(
    new Request("https://hybrid-ui.example/api/chat", {
      method: "POST",
      headers: { cookie, "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({ message }),
    }),
    env,
    { waitUntil() {} },
  );
  return res.json();
}

async function status(env, cookie) {
  const res = await worker.fetch(
    new Request("https://hybrid-ui.example/api/status", { headers: { cookie, accept: "application/json" } }),
    env,
    { waitUntil() {} },
  );
  return res.json();
}

describe("off-pod Grok chat updates 現場手記", () => {
  it("parses the sidecar, strips it, stores it in KV, and /api/status returns it", async () => {
    const env = { ORIGIN: memoryKv(), UPDATE_KEY: TEST_KEY, XAI_API_KEY: "unit-test-xai" };
    const cookie = await wakeCookie();

    const before = await status(env, cookie);
    assert.equal(before.story_status.title, "現場手記");
    assert.equal(
      before.story_status.fields.find((f) => f.key === "relations").value,
      "林晚晴（護理關係、你、林晚晴）",
    );

    grokReply = '「慢慢嚟，我扶住你。」\n<nook_state>{"location":"套房洗手間","relationship_stage":"warming"}</nook_state>';
    const reply = await chat(env, cookie, "扶我去廁所");
    assert.equal(reply.ok, true);
    assert.equal(reply.text, "「慢慢嚟，我扶住你。」");
    assert.equal(reply.text.includes("nook_state"), false);
    assert.equal(reply.story_status.title, "現場手記");
    assert.equal(
      reply.story_status.fields.find((f) => f.key === "relations").value,
      "林晚晴（逐漸熟絡、你、林晚晴）",
    );

    const stored = JSON.parse(await env.ORIGIN.get("offpod:scene:owner"));
    assert.equal(stored.location, "套房洗手間");
    assert.equal(stored.relationship_stage, "warming");

    const after = await status(env, cookie);
    assert.equal(after.story_status.fields.find((f) => f.key === "location").value, "套房洗手間");

    const hist = JSON.parse(await env.ORIGIN.get("offpod:history:owner"));
    assert.equal(JSON.stringify(hist).includes("nook_state"), false);

    // 開新對話 resets the scene.
    const reset = await worker.fetch(
      new Request("https://hybrid-ui.example/api/reset", {
        method: "POST",
        headers: { cookie, "content-type": "application/json" },
        body: "{}",
      }),
      env,
      { waitUntil() {} },
    );
    const resetBody = await reset.json();
    assert.equal(resetBody.story_status.fields.find((f) => f.key === "location").value, "醫院頂樓 VIP 病房");
    assert.equal(await env.ORIGIN.get("offpod:scene:owner"), null);

    assert.equal(calls.some((u) => u.startsWith("https://api.runpod.io")), false);
  });
});
