import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

// Dashboard styles (#64, #62): calm values, unambiguous state colours, no motion.

const css = await readFile(new URL("../static/css/style.css", import.meta.url), "utf8");
// The last top-level rule that starts with exactly this selector.
const rule = selector => {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const matches = [...css.matchAll(new RegExp(`^${escaped} \\{`, "gm"))];
  assert.ok(matches.length, `rule ${selector} missing`);
  const start = matches.at(-1).index;
  return css.slice(start, css.indexOf("}", start));
};

// Green marks a state dot, never the text of a normal value.
assert.doesNotMatch(css, /(^|[^-])color:\s*var\(--(status-good|live|rp-ok)\)/m);
assert.match(rule(".srt-rtt-good"), /color: var\(--text-muted\)/);

// Lost stream in error form: red text and a red card frame, no red surface.
assert.match(rule(".stream-status-lost"), /color: var\(--status-critical\)/);
assert.match(rule(".stream-card:has(.stream-status-lost)"), /border-color: var\(--status-critical\)/);
assert.doesNotMatch(rule(".stream-card:has(.stream-status-lost)"), /background/);

// Warning and error badges look different.
assert.match(rule(".stream-badge-warn"), /var\(--status-warning\)/);
assert.doesNotMatch(rule(".stream-badge-warn"), /status-critical/);
assert.match(rule(".stream-badge-error"), /var\(--status-critical\)/);
// Badges move to the next line as a whole and keep a closed frame (#83); when name,
// badges and status do not fit side by side, the status moves to the next line.
assert.match(rule(".stream-header"), /flex-wrap: wrap;[\s\S]*gap: var\(--rp-s1\) var\(--rp-s4\);/);
// The status never runs past the card: alone on its line it wraps between words.
assert.match(rule(".stream-status"), /flex: 0 1 auto;\n  min-width: 0;/);
assert.doesNotMatch(rule(".stream-status"), /nowrap/);
assert.match(rule(".stream-badge"), /display: inline-block;\n  max-width: calc\(100% - 0\.6em\);\n  margin-left: 0\.6em;/);

// Connection heading (#89): the address moves below the protocol as a whole, the
// protocol name never breaks inside; the ICE pair spans the metric grid.
assert.match(rule(".connection-heading"), /display: flex;\n  flex-wrap: wrap;\n  align-items: baseline;\n  column-gap: 0\.3em;/);
for (const selector of [".remote-address", ".forward-state"]) assert.doesNotMatch(rule(selector), /margin-left/);
assert.match(rule(".metric-wide"), /grid-column: 1 \/ -1;/);
assert.match(rule(".metric-part"), /display: inline-block;\n  max-width: 100%;/);

// Values: monospace, base size, normal weight; they may wrap inside their cell.
for (const selector of [".metric dd", ".systeminfo dd"]) {
  assert.match(rule(selector), /font-family: var\(--rp-mono\)/);
  assert.match(rule(selector), /font-size: var\(--rp-size\);/);
  assert.match(rule(selector), /font-weight: 400/);
}
assert.match(rule(".metric"), /flex-wrap: wrap/);
assert.doesNotMatch(rule(".metric dd"), /nowrap/);
assert.match(rule(".metric dd"), /min-width: 0/);

// Section titles look like labels.
assert.match(rule(".panel-title"), /font-size: var\(--rp-size-xs\)/);
assert.match(rule(".panel-title"), /font-weight: 600/);

// Fault block (#66) below the top bar and the "Was sendet" bar (#70), so the bar
// keeps its position: state colour for text and frame, surface at most 10 %.
const html = await readFile(new URL("../static/index.html", import.meta.url), "utf8");
assert.match(html, /<\/header>\s*<div id="tally-bar"[^>]*><\/div>\s*<div id="fault" class="fault-block" role="alert" hidden><\/div>/);
for (const [selector, colour] of [[".fault-error", "status-critical"], [".fault-warning", "status-warning"]]) {
  assert.match(rule(selector), new RegExp(`color: var\\(--${colour}\\)`));
  assert.match(rule(selector), new RegExp(`background: color-mix\\(in srgb, var\\(--${colour}\\) 10%, transparent\\)`));
}
assert.match(rule(".fault-block"), /border: var\(--rp-line-w\) solid currentColor/);

// Connection fault in the top bar (#76): the full sentence on wide screens, only the
// state word where the top bar wraps (760 px); the fault block keeps the sentence.
assert.match(rule(".data-age-short"), /display: none;/);
const narrow = css.slice(css.indexOf("@media (max-width: 760px)"), css.indexOf("@media (max-width: 430px)"));
assert.match(narrow, /\.data-age-long \{\n    display: none;\n  \}/);
assert.match(narrow, /\.data-age-short \{\n    display: inline;\n  \}/);

// System overview (#68): key/value pairs, the value right beside a narrow label;
// at most four columns, the per-core row across the full width.
assert.match(rule(".kv-grid"), /repeat\(auto-fill, minmax\(max\(260px, calc\(\(100% - 3 \* var\(--rp-s5\)\) \/ 4\)\), 1fr\)\)/);
assert.match(rule(".kv-grid"), /gap: var\(--rp-s3\) var\(--rp-s5\)/);
// One group per column, read top to bottom (#74); no default dl margin.
assert.match(rule(".kv-group"), /display: grid;[\s\S]*align-content: start;[\s\S]*margin: 0;/);
assert.match(rule(".kv"), /grid-template-columns: 11\.5em minmax\(0, 1fr\)/);
assert.match(rule(".kv-wide"), /grid-column: 1 \/ -1/);
assert.doesNotMatch(rule(".systeminfo dd"), /text-align: right/);

// "Was sendet" bar (#70): directly below the top bar, fixed height and position,
// one line, hidden entries really disappear.
assert.match(html, /<\/header>\s*<div id="tally-bar" class="tally-bar" hidden><\/div>\s*<div id="fault"/);
assert.match(rule(".tally-bar"), /min-height: calc\(var\(--rp-control-h\) \+ 2px\)/);
assert.match(rule(".tally-bar"), /background: var\(--rp-panel-2\)/);
// A band like the top bar (#75): directly below it, edge to edge, only the line below.
assert.match(rule(".tally-bar"), /margin: calc\(-1 \* var\(--rp-gap\)\) calc\(-1 \* var\(--rp-pad-x\)\) var\(--rp-gap\);/);
assert.match(rule(".topbar"), /margin: 0 calc\(-1 \* var\(--rp-pad-x\)\) var\(--rp-gap\);/);
assert.match(rule(".tally-bar"), /border-bottom: var\(--rp-line-w\) solid var\(--border\)/);
assert.doesNotMatch(rule(".tally-bar"), /border:|border-radius/);
assert.match(rule(".tally-bar"), /overflow: hidden/);
assert.match(rule(".tally-bar"), /white-space: nowrap/);
assert.match(css, /\.tally-bar\[hidden\],\n\.tally-bar \[hidden\] \{\n  display: none;/);
assert.match(css, /\.tally-none,\n\.tally-more \{\n  color: var\(--text-muted\);/);
assert.match(rule(".tally-entry-cut"), /min-width: 0;[\s\S]*text-overflow: ellipsis/);

// No pulsing or other animation; content uses the full width.
assert.doesNotMatch(css, /@keyframes|animation:/);
assert.doesNotMatch(css, /1500px/);
