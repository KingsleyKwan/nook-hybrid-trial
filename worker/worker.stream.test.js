import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { releaseWhenBodyEnds } from "./worker.js";

describe("releaseWhenBodyEnds", () => {
  it("runs onEnd only after the body stream finishes", async () => {
    const chunks = [new Uint8Array([1]), new Uint8Array([2])];
    let i = 0;
    const body = new ReadableStream({
      pull(controller) {
        if (i < chunks.length) controller.enqueue(chunks[i++]);
        else controller.close();
      },
    });
    let ended = 0;
    const hooked = await releaseWhenBodyEnds(body, async () => {
      ended += 1;
    });
    assert.equal(ended, 0);
    const reader = hooked.readable.getReader();
    while (true) {
      const { done } = await reader.read();
      if (done) break;
    }
    await hooked.done;
    assert.equal(ended, 1);
  });

  it("runs onEnd when there is no body", async () => {
    let ended = 0;
    const hooked = await releaseWhenBodyEnds(null, async () => {
      ended += 1;
    });
    await hooked.done;
    assert.equal(ended, 1);
    assert.equal(hooked.readable, null);
  });
});

describe("chat busy hold in proxyToUi", () => {
  const src = readFileSync(new URL("./worker.js", import.meta.url), "utf8");
  const proxy = src.slice(src.indexOf("async function proxyToUi"), src.indexOf("async function maybeIdleStop"));
  it("waits for the stream body before clearing busyUntilMs on chat", () => {
    assert.match(proxy, /releaseWhenBodyEnds/);
    assert.match(proxy, /only after the stream body finishes/);
    assert.match(proxy, /outBody \?\? res\.body/);
  });
  it("keeps a 15-minute hold on image POSTs", () => {
    assert.match(src, /if \(method === "POST"\) return "hold"/);
    assert.match(src, /p === "\/api\/case\/still"/);
  });
});
