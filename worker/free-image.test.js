import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  shouldUseFreeImagePath,
  runFreeImagePipeline,
  buildFreeImagePrompt,
  buildPollinationsPrompt,
  pollinationsUrl,
  pickHordeModels,
  buildHordeBody,
  sniffImage,
  isUsableImage,
  hordeNsfwFlag,
  jobKindFromPath,
  freeImageMessage,
  publicFreeJob,
  POLLINATIONS_ORIGIN,
  HORDE_API_BASE,
  HORDE_ANONYMOUS_KEY,
  POLLINATIONS_SIZE,
  HORDE_SIZE,
  FREE_IMAGE_COPY,
  lockedLook,
} from "./free-image.js";
import { requestNeedsGpu } from "./gpu-defer.js";

const jpeg = Uint8Array.from([0xff, 0xd8, 0xff, 0xe0, ...new Array(1200).fill(0x11)]);
const workerSrc = readFileSync(new URL("./worker.js", import.meta.url), "utf8");
const indexSrc = readFileSync(
  new URL("../nook-local-llm-trial/hybrid-ui/static/index.html", import.meta.url),
  "utf8",
);

function owner() {
  return { id: "owner", mode: "companion", nsfw: null };
}
function demo() {
  return { id: "demo-01", mode: "case", nsfw: false };
}

function mockFetch(handler) {
  const calls = [];
  const fetchImpl = async (url, init = {}) => {
    calls.push({ url: String(url), init });
    return handler(String(url), init, calls.length);
  };
  return { fetchImpl, calls };
}

function jsonRes(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function imageRes(bytes = jpeg, type = "image/jpeg") {
  return new Response(bytes, { status: 200, headers: { "content-type": type } });
}

describe("free-image policy", () => {
  it("uses the free path only for owner NSFW image posts", () => {
    const settings = { nsfw: true, auto_image: true };
    assert.equal(
      shouldUseFreeImagePath({
        account: owner(),
        settings,
        pathname: "/api/image",
        method: "POST",
        payload: { hint: "呢個場面" },
      }),
      true,
    );
    assert.equal(
      shouldUseFreeImagePath({
        account: owner(),
        settings,
        pathname: "/api/identity/candidates",
        method: "POST",
        payload: { count: 4 },
      }),
      true,
    );
    assert.equal(
      shouldUseFreeImagePath({
        account: owner(),
        settings: { nsfw: false },
        pathname: "/api/image",
        method: "POST",
        payload: { hint: "場面" },
      }),
      false,
    );
    assert.equal(
      shouldUseFreeImagePath({
        account: demo(),
        settings: { nsfw: true },
        pathname: "/api/image",
        method: "POST",
        payload: { hint: "場面" },
      }),
      false,
    );
    assert.equal(
      shouldUseFreeImagePath({
        account: owner(),
        settings,
        pathname: "/api/chat",
        method: "POST",
        payload: { message: "你好" },
      }),
      false,
    );
    assert.equal(
      shouldUseFreeImagePath({
        account: owner(),
        settings,
        pathname: "/api/image",
        method: "POST",
        payload: { wake_only: true },
      }),
      false,
    );
    assert.equal(
      shouldUseFreeImagePath({
        account: { id: "owner", mode: "companion", band: "小孩", age: 12 },
        settings: { nsfw: true, band: "小孩", age: 12 },
        pathname: "/api/image",
        method: "POST",
        payload: {},
      }),
      false,
    );
    assert.equal(jobKindFromPath("/api/identity/candidates"), "candidates");
    assert.equal(hordeNsfwFlag("candidates", { nsfwOn: true }), false);
    assert.equal(hordeNsfwFlag("scene", { nsfwOn: true }), true);
    assert.equal(hordeNsfwFlag("scene", { nsfwOn: false }), false);
  });

  it("does not classify text-only Grok turns as GPU work", () => {
    assert.equal(requestNeedsGpu("/api/chat", "POST", { message: "你好", writer: "grok" }), false);
    assert.equal(
      shouldUseFreeImagePath({
        account: owner(),
        settings: { nsfw: true },
        pathname: "/api/chat",
        method: "POST",
        payload: { message: "你好", writer: "grok" },
      }),
      false,
    );
  });
});

describe("prompts, sizes and official endpoints", () => {
  it("locks the cafe look and stays 18+", () => {
    const look = lockedLook();
    assert.equal(look.name_zh, "林晚晴");
    assert.equal(look.name_zh.includes("\u665A"), true);
    assert.equal(look.name_zh.includes("\u6669"), false);
    assert.equal(look.age, 28);
    const { positive, negative } = buildFreeImagePrompt({ kind: "scene", hint: "bedside lamp" });
    assert.match(positive, /wavy copper-auburn hair/);
    assert.match(positive, /round glasses/);
    assert.match(positive, /pink-rose eyes/);
    assert.match(positive, /pale blue cardigan/);
    assert.match(positive, /18\+ years old/);
    assert.match(positive, /bedside lamp/);
    assert.match(negative, /child/);
    assert.match(negative, /silver hair/);
    assert.equal(positive.includes("official smoke"), false);
  });

  it("uses documented Pollinations and Horde sizes", () => {
    assert.equal(POLLINATIONS_SIZE.width * POLLINATIONS_SIZE.height <= 768 * 768, true);
    assert.equal(POLLINATIONS_SIZE.width / POLLINATIONS_SIZE.height, 3 / 4);
    assert.equal(HORDE_SIZE.width % 64, 0);
    assert.equal(HORDE_SIZE.height % 64, 0);
    assert.ok(HORDE_SIZE.width <= 1024 && HORDE_SIZE.height <= 1024);
    const url = pollinationsUrl("adult woman still life", { width: 576, height: 768, seed: 7 });
    assert.equal(url.startsWith(`${POLLINATIONS_ORIGIN}/prompt/`), true);
    assert.match(url, /safe=false/);
    assert.match(url, /width=576/);
    assert.match(url, /height=768/);
    const body = buildHordeBody({ prompt: "adult woman", negative: "child", nsfw: true, n: 1 });
    assert.equal(body.nsfw, true);
    assert.equal(body.censor_nsfw, false);
    assert.equal(body.params.width, 768);
    assert.equal(body.params.height, 1024);
    assert.match(body.prompt, /###/);
    assert.equal(HORDE_ANONYMOUS_KEY, "0000000000");
    const models = pickHordeModels([
      { name: "AlbedoBase XL" },
      { name: "Animagine XL 3.1" },
      { name: "stable_diffusion" },
      { name: "Nova Anime XL" },
    ]);
    assert.equal(models[0], "Animagine XL 3.1");
    assert.ok(models.includes("Nova Anime XL"));
    assert.equal(models.includes("stable_diffusion"), false);
  });

  it("sniffs usable image bytes", () => {
    assert.equal(sniffImage(jpeg), "image/jpeg");
    assert.equal(isUsableImage(jpeg), true);
    assert.equal(isUsableImage(new Uint8Array([0xff, 0xd8, 0xff])), false);
    assert.equal(sniffImage(new TextEncoder().encode("<html>nope</html>")), null);
  });
});

describe("NSFW free-image order", () => {
  it("succeeds on Pollinations and never starts a GPU or calls Horde", async () => {
    const { fetchImpl, calls } = mockFetch((url) => {
      if (url.startsWith(POLLINATIONS_ORIGIN)) return imageRes();
      throw new Error("unexpected " + url);
    });
    let gpu = 0;
    const result = await runFreeImagePipeline(
      { kind: "scene", hint: "VIP ward", nsfwOn: true },
      { fetchImpl },
    );
    assert.equal(result.ok, true);
    assert.equal(result.gpu, false);
    assert.equal(result.provider, "pollinations");
    assert.equal(calls.some((c) => c.url.startsWith(HORDE_API_BASE)), false);
    assert.equal(gpu, 0);
  });

  it("falls through to Horde after Pollinations fails and still does not start a GPU", async () => {
    const { fetchImpl, calls } = mockFetch((url) => {
      if (url.startsWith(POLLINATIONS_ORIGIN)) return new Response("no", { status: 502 });
      if (url.includes("/status/models")) return jsonRes([{ name: "Animagine XL 3.1" }]);
      if (url.endsWith("/generate/async")) return jsonRes({ id: "horde-1" }, 202);
      if (url.includes("/generate/check/")) return jsonRes({ done: true, finished: 1, faulted: false });
      if (url.includes("/generate/status/")) {
        return jsonRes({ done: true, faulted: false, generations: [{ img: "https://r2.example/a.webp", censored: false }] });
      }
      if (url.startsWith("https://r2.example/")) return imageRes();
      throw new Error("unexpected " + url);
    });
    const result = await runFreeImagePipeline(
      { kind: "scene", hint: "bedside", nsfwOn: true },
      { fetchImpl, sleep: async () => {} },
    );
    assert.equal(result.ok, true);
    assert.equal(result.gpu, false);
    assert.equal(result.provider, "horde");
    assert.equal(calls[0].url.startsWith(POLLINATIONS_ORIGIN), true);
    assert.ok(calls.some((c) => c.url.endsWith("/generate/async")));
    const asyncCall = calls.find((c) => c.url.endsWith("/generate/async"));
    const body = JSON.parse(asyncCall.init.body);
    assert.equal(body.nsfw, true);
    assert.equal(asyncCall.init.headers.apikey, HORDE_ANONYMOUS_KEY);
    assert.equal(asyncCall.init.headers["Client-Agent"], "NookHybridTrial:1.0:https://github.com/KingsleyKwan/nook-hybrid-trial");
    assert.ok(calls.some((c) => c.url.includes("/generate/check/")));
    const statusCalls = calls.filter((c) => c.url.includes("/generate/status/"));
    assert.equal(statusCalls.length, 1);
  });

  it("starts the existing GPU path only after both free APIs fail", async () => {
    const { fetchImpl, calls } = mockFetch((url) => {
      if (url.startsWith(POLLINATIONS_ORIGIN)) {
        return new Response("refused", { status: 403, headers: { "content-type": "application/json" } });
      }
      if (url.includes("/status/models")) return jsonRes([]);
      if (url.endsWith("/generate/async")) return jsonRes({ message: "busy" }, 429);
      throw new Error("unexpected " + url);
    });
    const result = await runFreeImagePipeline(
      { kind: "scene", hint: "場面", nsfwOn: true },
      { fetchImpl, sleep: async () => {} },
    );
    assert.equal(result.ok, false);
    assert.equal(result.gpu, true);
    assert.equal(result.provider, null);
    assert.deepEqual(
      result.attempts.map((a) => a.provider),
      ["pollinations", "horde"],
    );
    assert.ok(calls[0].url.startsWith(POLLINATIONS_ORIGIN));
  });

  it("treats empty or HTML Pollinations bodies as failure", async () => {
    const { fetchImpl } = mockFetch(() => new Response("<html>limit</html>", { status: 200, headers: { "content-type": "text/html" } }));
    const result = await runFreeImagePipeline(
      { kind: "scene", nsfwOn: true, hordeWaitMs: 1 },
      {
        fetchImpl: async (url, init) => {
          if (String(url).startsWith(POLLINATIONS_ORIGIN)) return fetchImpl(url, init);
          return jsonRes({ message: "down" }, 503);
        },
        sleep: async () => {},
      },
    );
    assert.equal(result.ok, false);
    assert.equal(result.gpu, true);
    assert.equal(result.attempts[0].error, "invalid_image");
  });

  it("keeps Pollinations prompt concise and fails fast when Horde queue exceeds 3 minutes", async () => {
    const pol = buildPollinationsPrompt({ kind: "scene", hint: "standing by the rainy window holding a warm cup" });
    assert.ok(pol.length <= 420, `prompt too long: ${pol.length}`);
    assert.match(pol, /wavy copper-auburn hair/);
    assert.match(pol, /round glasses/);
    assert.match(pol, /pale blue cardigan/);

    let checks = 0;
    const { fetchImpl } = mockFetch((url) => {
      if (url.startsWith(POLLINATIONS_ORIGIN)) return new Response("rate limit", { status: 402 });
      if (url.includes("/status/models")) return jsonRes([{ name: "Animagine XL", count: 1, eta: 6 }]);
      if (url.endsWith("/generate/async")) return jsonRes({ id: "horde-slow" }, 202);
      if (url.includes("/generate/check/")) {
        checks += 1;
        return jsonRes({ done: false, processing: 0, wait_time: 1600, queue_position: 1020, faulted: false });
      }
      throw new Error("unexpected " + url);
    });
    const result = await runFreeImagePipeline(
      { kind: "scene", hint: "VIP ward", nsfwOn: true, hordeWaitMs: 60_000 },
      { fetchImpl, sleep: async () => {} },
    );
    assert.equal(result.ok, false);
    assert.equal(result.gpu, true);
    assert.equal(checks, 1, "should bail on first check when wait_time > 180s");
    assert.equal(result.attempts[1].error, "queue_too_long");
  });
});

describe("Worker and UI wiring", () => {
  it("tries the free path in the Worker before requestGpuWake", () => {
    assert.match(workerSrc, /shouldUseFreeImagePath/);
    assert.match(workerSrc, /runFreeImagePipeline/);
    assert.match(workerSrc, /handleFreeImagePost/);
    assert.match(workerSrc, /requestGpuWake/);
    const fetch = workerSrc.slice(workerSrc.indexOf("export default {"));
    const freeIdx = fetch.indexOf("shouldUseFreeImagePath");
    const wakeIdx = fetch.indexOf("requestGpuWake");
    assert.ok(freeIdx >= 0 && wakeIdx > freeIdx);
    assert.match(workerSrc, /freeImageMessage\("fallback"\)/);
    assert.match(workerSrc, /handleFreeImagePost/);
    assert.doesNotMatch(workerSrc, /aurora-bolt-royal-prairie/);
  });

  it("keeps free-image status off the GPU pending flag until fallback", () => {
    assert.match(indexSrc, /免費出圖緊/);
    assert.match(indexSrc, /function isFreeImageStatus/);
    assert.match(indexSrc, /function markGpuStart/);
    const mark = indexSrc.slice(indexSrc.indexOf("function markGpuStart"), indexSrc.indexOf("async function followGpuStart"));
    assert.match(mark, /isFreeImageStatus/);
    assert.match(mark, /gpu_fallback/);
  });

  it("exposes Traditional Chinese status copy", () => {
    assert.equal(freeImageMessage("pollinations"), "免費出圖緊（Pollinations）……");
    assert.equal(freeImageMessage("fallback"), "免費出圖唔成，顯示卡開緊……");
    const job = publicFreeJob({ id: "abc", status: "running", phase: "free", message: FREE_IMAGE_COPY.pollinations });
    assert.equal(job.free_image, true);
    assert.equal(job.gpu_starting, false);
    assert.equal(job.job_id, "abc");
  });
});
