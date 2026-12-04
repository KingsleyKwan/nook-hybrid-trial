import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";

import worker from "./worker.js";
import { requestNeedsGpu } from "./gpu-defer.js";
import { stripStoryChoices } from "./offpod.js";

function sha256Hex(s) {
  return createHash("sha256").update(s).digest("hex");
}

function makeEnv(extra = {}) {
  const store = new Map();
  return {
    ACCESS_PIN: "OWNER-TEST-PIN",
    DEMO_PIN_HASHES: sha256Hex("DEMO-TEST-PIN"),
    ORIGIN: {
      async get(k) {
        return store.has(k) ? store.get(k) : null;
      },
      async put(k, v) {
        store.set(k, String(v));
      },
      async delete(k) {
        store.delete(k);
      },
    },
    _store: store,
    ...extra,
  };
}

function makeCtx() {
  const pending = [];
  return {
    waitUntil(p) {
      pending.push(Promise.resolve(p));
    },
    async flush() {
      await Promise.all(pending);
    },
  };
}

describe("multi-mode switching, offpod inspection, and story choices", () => {
  it("never classifies /api/mode or /api/case/inspect as needing a GPU", () => {
    assert.equal(requestNeedsGpu("/api/mode", "POST", { mode: "case" }), false);
    assert.equal(requestNeedsGpu("/api/mode", "POST", { mode: "story" }), false);
    assert.equal(requestNeedsGpu("/api/case/inspect", "POST", { spot_id: "spot_cold_tea" }), false);
  });

  it("strips <nook_choices> cleanly and returns up to 3 choices", () => {
    const out = stripStoryChoices('「仲醒？」\n<nook_choices>["行去窗邊","問佢攰唔攰","遞杯暖水"]</nook_choices>');
    assert.equal(out.visible, "「仲醒？」");
    assert.deepEqual(out.choices, ["行去窗邊", "問佢攰唔攰", "遞杯暖水"]);
  });

  it("allows owner to switch mode and inspect case offpod without waking a GPU", async () => {
    const env = makeEnv();
    const ctx = makeCtx();

    // Login as owner via /api/wake
    const loginRes = await worker.fetch(
      new Request("https://hybrid-ui.example/api/wake", {
        method: "POST",
        headers: { "content-type": "application/json", accept: "application/json" },
        body: JSON.stringify({ pin: "OWNER-TEST-PIN" }),
      }),
      env,
      ctx,
    );
    assert.equal(loginRes.status, 200);
    const setCookies = loginRes.headers.getSetCookie
      ? loginRes.headers.getSetCookie()
      : [loginRes.headers.get("set-cookie") || ""];
    const cookieHeader = setCookies.map((c) => c.split(";")[0]).filter(Boolean).join("; ");

    // Switch owner to case mode
    const modeRes = await worker.fetch(
      new Request("https://hybrid-ui.example/api/mode", {
        method: "POST",
        headers: { "content-type": "application/json", accept: "application/json", cookie: cookieHeader },
        body: JSON.stringify({ mode: "case" }),
      }),
      env,
      ctx,
    );
    assert.equal(modeRes.status, 200);
    const modeData = await modeRes.json();
    assert.equal(modeData.ok, true);
    assert.equal(modeData.redirect, "/case");
    const modeCookie = (modeRes.headers.get("set-cookie") || "").split(";")[0];
    assert.equal(modeCookie, "nook_owner_mode=case");

    // Inspect a scene hotspot offpod
    const inspRes = await worker.fetch(
      new Request("https://hybrid-ui.example/api/case/inspect", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          accept: "application/json",
          cookie: cookieHeader + "; " + modeCookie,
        },
        body: JSON.stringify({ spot_id: "spot_cold_tea" }),
      }),
      env,
      ctx,
    );
    assert.equal(inspRes.status, 200);
    const inspData = await inspRes.json();
    assert.equal(inspData.ok, true);
    assert.equal(inspData.discovered[0].id, "cold_tea");
    assert.equal(inspData.state.can_switch_mode, true);
    await ctx.flush();
  });
});
