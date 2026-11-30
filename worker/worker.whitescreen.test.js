import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  wantsJson,
  isDocumentNavigation,
  shouldReplaceOriginDocument,
} from "./worker.js";

function req(headers, url = "https://hybrid-ui.ksl-nook-box.workers.dev/api/wake") {
  return new Request(url, { method: "POST", headers });
}

describe("wantsJson / document wake", () => {
  it("treats an in-app-browser Accept */* form POST as a document, not JSON", () => {
    const r = req({
      accept: "*/*",
      "content-type": "application/x-www-form-urlencoded",
    });
    assert.equal(wantsJson(r), false);
  });

  it("keeps JSON when the PIN-page fetch asks for JSON", () => {
    const r = req({
      accept: "application/json",
      "content-type": "application/json",
    });
    assert.equal(wantsJson(r), true);
  });

  it("keeps JSON for Accept application/json without a JSON content-type", () => {
    const r = new Request("https://example.com/api/wake", {
      method: "GET",
      headers: { accept: "application/json" },
    });
    assert.equal(wantsJson(r), true);
  });

  it("treats a typical navigation Accept with text/html as a document", () => {
    const r = req({
      accept: "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
      "content-type": "application/x-www-form-urlencoded",
    });
    assert.equal(wantsJson(r), false);
  });
});

describe("isDocumentNavigation", () => {
  it("is false for API and job JSON clients", () => {
    const nav = new Request("https://example.com/", {
      headers: { accept: "text/html" },
    });
    assert.equal(isDocumentNavigation(nav, { pathname: "/", jobKind: "" }), true);
    const api = new Request("https://example.com/api/status", {
      headers: { accept: "*/*" },
    });
    assert.equal(
      isDocumentNavigation(api, { pathname: "/api/status", jobKind: "" }),
      false,
    );
    const job = new Request("https://example.com/api/chat", {
      headers: { accept: "text/html" },
    });
    assert.equal(
      isDocumentNavigation(job, { pathname: "/api/chat", jobKind: "until-response" }),
      false,
    );
  });
});

describe("shouldReplaceOriginDocument", () => {
  it("replaces non-HTML 404 and 502, missing content-type, text/plain, and empty bodies", () => {
    assert.equal(
      shouldReplaceOriginDocument({
        status: 404,
        contentType: "text/plain",
        bodyLength: 12,
      }),
      true,
    );
    assert.equal(
      shouldReplaceOriginDocument({
        status: 502,
        contentType: "text/plain; charset=utf-8",
        bodyLength: 11,
      }),
      true,
    );
    assert.equal(
      shouldReplaceOriginDocument({
        status: 502,
        contentType: "text/html",
        bodyLength: 40,
      }),
      true,
    );
    assert.equal(
      shouldReplaceOriginDocument({
        status: 200,
        contentType: "",
        bodyLength: 20,
      }),
      true,
    );
    assert.equal(
      shouldReplaceOriginDocument({
        status: 200,
        contentType: "text/plain",
        bodyLength: 5,
      }),
      true,
    );
    assert.equal(
      shouldReplaceOriginDocument({
        status: 200,
        contentType: "text/html; charset=utf-8",
        bodyLength: 0,
      }),
      true,
    );
    assert.equal(
      shouldReplaceOriginDocument({
        status: 200,
        contentType: "text/html; charset=utf-8",
        bodyLength: 800,
      }),
      false,
    );
    assert.equal(
      shouldReplaceOriginDocument({
        status: 302,
        contentType: "",
        bodyLength: 0,
        isRedirect: true,
      }),
      false,
    );
    assert.equal(
      shouldReplaceOriginDocument({
        status: 530,
        contentType: "text/html",
        bodyLength: 40,
      }),
      true,
    );
  });
});

describe("handleWake and proxyToUi source", () => {
  const src = readFileSync(new URL("./worker.js", import.meta.url), "utf8");
  const wake = src.slice(
    src.indexOf("async function handleWake("),
    src.indexOf("async function handleWakeStatus"),
  );
  const proxy = src.slice(
    src.indexOf("async function proxyToUi"),
    src.indexOf("async function maybeIdleStop"),
  );

  it("uses wantsJson so a */* form POST cannot return a JSON body", () => {
    assert.match(wake, /const json = wantsJson\(request\)/);
    assert.match(wake, /if \(!json\)/);
    assert.match(wake, /status: 303/);
    assert.match(wake, /location", account.mode === "case" \? "\/case" : "\/"/);
    assert.doesNotMatch(wake, /wakeOrCreate/);
    assert.match(wake, /deferredGpu: true/);
    assert.match(wake, /htmlResponse\(pinPage\("通行碼不正確"\), 403\)/);
    // GET /api/wake is not a bare JSON 405 for browsers
    assert.match(wake, /request\.method === "GET"/);
    assert.match(wake, /location: "\/"/);
    assert.doesNotMatch(
      wake.replace(/if \(json\) return jsonResponse\(\{ ok: false, error: "method" \}, 405\);/, ""),
      /return jsonResponse\(\{ ok: false, error: "method" \}, 405\)/,
    );
  });

  it("replaces non-HTML 404/502 and empty or typeless origin bodies on document navigations", () => {
    assert.match(proxy, /isDocumentNavigation/);
    assert.match(proxy, /shouldReplaceOriginDocument/);
    assert.match(proxy, /htmlResponse\(waitPage\("booting"/);
    assert.match(proxy, /jobKind \|\| inUrl\.pathname\.startsWith\("\/api\/"\)/);
  });
});
