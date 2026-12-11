import assert from "node:assert/strict";
import test from "node:test";

import {
  dataAgeStatusClass,
  escapeHtml,
  formatBytes,
  formatConnectionAge,
  formatDataAge,
  formatRelativeTime,
  formatUntil,
  formatWindowPair,
} from "../static/js/format-utils.js";

test("format utilities are directly importable and side-effect free", () => {
  assert.equal(escapeHtml(`<&>"'`), "&lt;&amp;&gt;&quot;&#39;");
  assert.equal(formatBytes(4096), "4.00\u00a0KB");
  assert.equal(formatDataAge(1000, 1000400), "0.4\u00a0s");
  assert.equal(dataAgeStatusClass(989.9, 1000000), "data-age-stale");
  assert.equal(
    formatRelativeTime("2026-08-16T20:08:22Z", Date.parse("2026-08-16T20:08:23Z")),
    "vor 1\u00a0s",
  );
});
assert.equal(formatDataAge(1000, 1000400), "0.4\u00a0s");
assert.equal(formatDataAge(1001, 1000000), "0.0\u00a0s");

// Number and unit are joined by NBSP, so a line never separates them (#89).
const now = Date.parse("2026-08-16T20:08:23Z");
assert.equal(formatBytes(5 * 1024 ** 3), "5.00\u00a0GB");
assert.equal(formatBytes(512), "512\u00a0B");
assert.equal(formatConnectionAge("2026-08-16T20:08:20Z", now), "3\u00a0s");
assert.equal(formatConnectionAge("2026-08-16T19:03:23Z", now), "1\u00a0h");
assert.equal(formatRelativeTime("2026-08-14T20:08:23Z", now), "vor 2\u00a0d");
assert.equal(formatUntil("2026-08-16T20:20:23Z", now), "in 12\u00a0min");

// Window pairs break only after "·" (#62): each part is held together by NBSP.
assert.equal(formatWindowPair("0", "12"), "10s\u00a00\u00a0· 60s\u00a012");
assert.equal(formatWindowPair(null, undefined), "10s\u00a0—\u00a0· 60s\u00a0—");
assert.deepEqual(formatWindowPair("1", "2").split(" "), ["10s\u00a01\u00a0·", "60s\u00a02"]);
assert.equal(formatDataAge(null, 1000000), null);
assert.equal(formatDataAge("invalid", 1000000), null);
assert.equal(dataAgeStatusClass(997.1, 1000000), "data-age-fresh");
assert.equal(dataAgeStatusClass(997, 1000000), "data-age-warning");
assert.equal(dataAgeStatusClass(990, 1000000), "data-age-warning");
assert.equal(dataAgeStatusClass(989.9, 1000000), "data-age-stale");
assert.equal(dataAgeStatusClass(null, 1000000), "data-age-unknown");
