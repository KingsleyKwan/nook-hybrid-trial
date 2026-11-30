#!/usr/bin/env node
/**
 * Local generator: rewrite worker/static-assets.js TEXT_ASSETS["/index.html"]
 * from hybrid-ui/static/index.html and /case.html, and upsert companion opening stills in
 * IMAGE_ASSETS_B64. Leaves /login.html, other images,
 * TINY_JPEG_B64, and lookupAsset unchanged.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const assetsPath = path.join(here, "static-assets.js");
const indexPath = path.resolve(here, "../nook-local-llm-trial/hybrid-ui/static/index.html");
const casePath = path.resolve(here, "../nook-local-llm-trial/hybrid-ui/static/case.html");
const companionDir = path.resolve(
  here,
  "../nook-local-llm-trial/hybrid-ui/static/story-openings/companion"
);

function replaceQuotedValue(src, startNeedle) {
  const start = src.indexOf(startNeedle);
  if (start < 0) {
    throw new Error(`entry not found: ${startNeedle}`);
  }
  const valueStart = start + startNeedle.length;
  if (src[valueStart] !== '"') {
    throw new Error(`expected a double-quoted JS string after ${startNeedle}`);
  }
  let i = valueStart + 1;
  let escaped = false;
  for (; i < src.length; i++) {
    const ch = src[i];
    if (escaped) {
      escaped = false;
      continue;
    }
    if (ch === "\\") {
      escaped = true;
      continue;
    }
    if (ch === '"') break;
  }
  if (i >= src.length) {
    throw new Error(`unterminated string after ${startNeedle}`);
  }
  const after = src.slice(i + 1);
  const next = after.trimStart();
  if (!next.startsWith(",") && !next.startsWith("}")) {
    throw new Error(`unexpected text after ${startNeedle}: ${JSON.stringify(after.slice(0, 40))}`);
  }
  return { valueStart, valueEnd: i };
}

function upsertImageAsset(src, assetPath, filePath) {
  const bytes = fs.readFileSync(filePath);
  const b64 = bytes.toString("base64");
  const needle = `  ${JSON.stringify(assetPath)}: `;
  const entry = `${needle}${JSON.stringify(b64)}`;
  if (src.includes(needle)) {
    const { valueStart, valueEnd } = replaceQuotedValue(src, needle);
    return src.slice(0, valueStart) + JSON.stringify(b64) + src.slice(valueEnd + 1);
  }
  const objStart = src.indexOf("export const IMAGE_ASSETS_B64 = {");
  if (objStart < 0) throw new Error("IMAGE_ASSETS_B64 not found");
  const brace = src.indexOf("{", objStart);
  return src.slice(0, brace + 1) + "\n" + entry + "," + src.slice(brace + 1);
}

let src = fs.readFileSync(assetsPath, "utf8");
const indexHtml = fs.readFileSync(indexPath, "utf8");
const caseHtml = fs.readFileSync(casePath, "utf8");

const indexNeedle = '  "/index.html": ';
const indexSpan = replaceQuotedValue(src, indexNeedle);
src = src.slice(0, indexSpan.valueStart) + JSON.stringify(indexHtml) + src.slice(indexSpan.valueEnd + 1);

const caseNeedle = '  "/case.html": ';
const caseSpan = replaceQuotedValue(src, caseNeedle);
src = src.slice(0, caseSpan.valueStart) + JSON.stringify(caseHtml) + src.slice(caseSpan.valueEnd + 1);

const companionImages = [
  ["/static/story-openings/companion/ward-window.jpg", path.join(companionDir, "ward-window.jpg")],
  ["/static/story-openings/companion/ward-bedside.jpg", path.join(companionDir, "ward-bedside.jpg")],
];
for (const [assetPath, filePath] of companionImages) {
  if (!fs.existsSync(filePath)) {
    console.error("missing still", filePath);
    process.exit(1);
  }
  src = upsertImageAsset(src, assetPath, filePath);
}

fs.writeFileSync(assetsPath, src);
console.log(
  "updated",
  assetsPath,
  "index.html bytes",
  Buffer.byteLength(indexHtml),
  "case.html bytes",
  Buffer.byteLength(caseHtml),
  "bundle bytes",
  Buffer.byteLength(src)
);
