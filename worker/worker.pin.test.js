import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { pinAccepted, sha256Hex } from "./worker.js";

const OWNER = "OWNER-FAKE-234";
const DEMO = "DEMO-FAKE-5678";

function between(src, startSig, endSig) {
  const start = src.indexOf(startSig);
  assert.ok(start >= 0, startSig);
  const end = src.indexOf(endSig, start + startSig.length);
  assert.ok(end > start, endSig);
  return src.slice(start, end);
}

describe("pinAccepted", () => {
  it("accepts the owner pin or a listed demo hash, not the hash text", async () => {
    const demoHash = await sha256Hex(DEMO);
    const other = await sha256Hex("OTHER-FAKE-999");
    const blob = `  ${other},\n${demoHash}  `;
    assert.equal(await pinAccepted(OWNER, OWNER, blob), true);
    assert.equal(await pinAccepted(DEMO, OWNER, blob), true);
    assert.equal(await pinAccepted(DEMO, "", demoHash), true);
    assert.equal(await pinAccepted(demoHash, OWNER, demoHash), false);
    assert.equal(await pinAccepted("WRONG-FAKE", OWNER, blob), false);
    assert.equal(await pinAccepted("", OWNER, blob), false);
    assert.equal(await pinAccepted("   ", OWNER, blob), false);
    assert.equal(await pinAccepted(OWNER, OWNER, ""), true);
    assert.equal(await pinAccepted(DEMO, OWNER, "not-a-hash"), false);
  });
});

describe("worker session split", () => {
  const src = readFileSync(new URL("./worker.js", import.meta.url), "utf8");

  it("does not attach the owner UI cookie or retry a 401 as the owner", () => {
    const proxy = between(src, "async function proxyToUi", "async function maybeIdleStop");
    assert.equal(proxy.includes("state.originSession"), false);
    assert.equal(proxy.includes("loginOrigin"), false);
    assert.equal(proxy.includes("ensureOriginSession"), false);
    const wake = between(src, "async function handleWake(", "async function handleWakeStatus");
    assert.equal(wake.includes("ensureOriginSession"), false);
    assert.equal(wake.includes("uiCookieHeader"), false);
    const status = between(src, "async function handleWakeStatus", "function hopHop");
    assert.equal(status.includes("ensureOriginSession"), false);
    assert.equal(status.includes("uiCookieHeader"), false);
    assert.doesNotMatch(src, /if \(ready\) \{\s*await ensureOriginSession/);
  });

  it("keeps the typed pin in sessionStorage and posts it to login", () => {
    assert.match(src, /sessionStorage\.setItem\(pinKey, pin\)/);
    assert.match(src, /sessionStorage\.removeItem\(pinKey\)/);
    assert.match(src, /\/api\/login/);
    assert.doesNotMatch(src, /location\.replace\([^)]*pin/);
    assert.doesNotMatch(src, /[?&]pin=/);
  });
});
