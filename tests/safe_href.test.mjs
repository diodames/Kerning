import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { safeHref as mailSafeHref, isHttpUrl as mailIsHttpUrl } from "../scripts/weekly_email.mjs";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(import.meta.url);

function loadIndexSafeHref() {
  const html = readFileSync(join(ROOT, "index.html"), "utf8");
  const start = html.indexOf("function isHttpUrl(url)");
  const end = html.indexOf("function fetchRead(id)");
  assert.ok(start >= 0 && end > start, "index.html must define isHttpUrl and safeHref");
  return new Function(html.slice(start, end) + "; return { isHttpUrl, safeHref };")();
}

const CASES = {
  ok: ["https://example.com/a", "http://example.com/a", "HTTPS://Example.COM/a", "HTTP://example.com"],
  bad: [
    "javascript:alert(1)",
    "JAVASCRIPT:alert(1)",
    "data:text/html,hi",
    "DATA:text/html,hi",
    " https://example.com/a",
    "https://example.com/a ",
    "https://example.com/a b",
    "//example.com/a",
    "",
  ],
};

function assertSafe(isHttpUrl, safeHref, fallback) {
  for (const url of CASES.ok) {
    assert.equal(isHttpUrl(url), true, url);
    assert.equal(safeHref(url), url);
  }
  for (const url of CASES.bad) {
    assert.equal(isHttpUrl(url), false, url);
    assert.equal(safeHref(url), fallback, url);
  }
}

test("index.html safeHref allows only http(s)", () => {
  const { isHttpUrl, safeHref } = loadIndexSafeHref();
  assertSafe(isHttpUrl, safeHref, "./");
});

test("analytics.js safeHref allows only http(s)", () => {
  const api = require("../analytics.js");
  assertSafe(api.isHttpUrl, api.safeHref, "./");
});

test("weekly email safeHref allows only http(s)", () => {
  assertSafe(mailIsHttpUrl, mailSafeHref, "#");
});
