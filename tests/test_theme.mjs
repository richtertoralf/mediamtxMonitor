import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

// Display mode (#38): applies without reload, stored per browser, no server state.

globalThis.document = {documentElement: {dataset: {}}};
const {initModeToggle, MODE_STORAGE_KEY} = await import("../static/js/theme.js");

class FakeButton {
  constructor() { this.textContent = ""; this.title = ""; this.listeners = []; }
  addEventListener(type, listener) { assert.equal(type, "click"); this.listeners.push(listener); }
  click() { this.listeners.forEach(listener => listener()); }
}

function memoryStorage(initial = {}) {
  const values = new Map(Object.entries(initial));
  return {getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), values};
}

// Without a stored choice the default mode of the page stays (dark).
{
  const root = {dataset: {mode: "dark"}};
  const button = new FakeButton();
  const storage = memoryStorage();
  assert.equal(initModeToggle(button, {root, storage}), "dark");
  assert.equal(button.textContent, "Darstellung: Dunkel");
  assert.equal(button.title, "Auf helle Darstellung umschalten");
  assert.equal(storage.values.size, 0);

  // A click switches immediately and stores the choice.
  button.click();
  assert.equal(root.dataset.mode, "light");
  assert.equal(button.textContent, "Darstellung: Hell");
  assert.equal(button.title, "Auf dunkle Darstellung umschalten");
  assert.equal(storage.values.get(MODE_STORAGE_KEY), "light");
  button.click();
  assert.equal(root.dataset.mode, "dark");
  assert.equal(storage.values.get(MODE_STORAGE_KEY), "dark");
}

// After a reload the stored choice applies; unknown values are ignored.
{
  const root = {dataset: {mode: "dark"}};
  assert.equal(initModeToggle(new FakeButton(), {root, storage: memoryStorage({[MODE_STORAGE_KEY]: "light"})}), "light");
  assert.equal(root.dataset.mode, "light");
  const other = {dataset: {mode: "dark"}};
  assert.equal(initModeToggle(new FakeButton(), {root: other, storage: memoryStorage({[MODE_STORAGE_KEY]: "neon"})}), "dark");
}

// Blocked storage (privacy settings): switching still works for the page.
{
  const blocked = {getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); }};
  const root = {dataset: {}};
  const button = new FakeButton();
  assert.equal(initModeToggle(button, {root, storage: blocked}), "dark");
  button.click();
  assert.equal(root.dataset.mode, "light");
}

// The button is in the page; both modes are defined by the tokens, the focus ring
// is neutral in the text colour of each mode (#50).
const html = await readFile(new URL("../static/index.html", import.meta.url), "utf8");
assert.match(html, /<button type="button" id="mode-toggle"/);
const tokens = await readFile(new URL("../static/css/ui-tokens.css", import.meta.url), "utf8");
const block = selector => tokens.split(selector)[1].split("}")[0];
for (const [selector, foreground] of [[':root, [data-mode="dark"] {', "#e6ebef"], ['[data-mode="light"] {', "#16212b"]]) {
  assert.match(block(selector), new RegExp(`--rp-fg: ${foreground};`));
  assert.match(block(selector), new RegExp(`--rp-focus: ${foreground};`));
}

// Font sizes come from the tokens (#38).
const css = await readFile(new URL("../static/css/style.css", import.meta.url), "utf8");
const sizes = [...css.matchAll(/font-size:\s*([^;]+);/gu)].map(match => match[1]);
assert.ok(sizes.length > 20);
assert.deepEqual(sizes.filter(size => !/^var\(--rp-size(-xs|-sm|-lg)?\)$/u.test(size)), []);
