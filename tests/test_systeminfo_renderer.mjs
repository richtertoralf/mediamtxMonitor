import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";


class FakeElement {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.className = "";
    this.textContent = "";
    this.attributes = {};
  }

  appendChild(child) {
    this.children.push(child);
  }

  setAttribute(name, value) {
    this.attributes[name] = value;
  }

  set innerHTML(value) {
    assert.equal(value, "");
    this.children = [];
  }
}

const container = new FakeElement("section");
globalThis.document = {
  createElement: tagName => new FakeElement(tagName),
  getElementById: id => {
    assert.equal(id, "systeminfo");
    return container;
  },
};

const source = await readFile(
  new URL("../static/js/systeminfo.js", import.meta.url),
  "utf8",
);
const {renderSystemInfo} = await import(
  `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`
);

// Host, Adressen und Datenalter stehen im Kopfband (test_topbar_renderer.mjs); der Block
// enthält das Schlüssel/Wert-Raster und Hinweise (#68).
renderSystemInfo(null);
assert.equal(container.children[0].children.length, 1);
assert.equal(container.children[0].children[0].tagName, "div");
assert.equal(container.children[0].children[0].className, "kv-grid");
assert.doesNotMatch(source, /system-identity|data-age|info-column/);

// Je Spalte eine Gruppe (#74): jede Gruppe ist eine eigene Beschreibungsliste mit Namen
// für Screenreader; „Je Kern“ steht als volle Zeile am Ende.
const groupsOf = grid => grid.children.map(group => {
  assert.equal(group.tagName, "dl");
  return group;
});
// Jedes Paar ist ein eigenes Element: Beschriftung und Wert direkt nebeneinander.
const pairs = group => group.children.map(item => {
  assert.equal(item.tagName, "div");
  assert.equal(item.className, "kv");
  assert.deepEqual(item.children.map(child => child.tagName), ["dt", "dd"]);
  return [item.children[0].textContent, item.children[1].textContent.replace(/\s/gu, " ")];
});
const entries = grid => Object.fromEntries(groupsOf(grid).flatMap(pairs));

// CPU mit Bezugsbasis, Werten je Kern, getrennter Steal-Zeit, PSI und Hinweisen.
renderSystemInfo({
  host: "mediamtx-01",
  cpu_percent: 87.5,
  cpu: {
    logical_cores: 4,
    per_core: [{busy: 99.4}, {busy: 97.0}, {busy: 98.2}, {busy: 96.1}],
    busy_percent: 97.7, steal_percent: 12.3, iowait_percent: 0.4,
    pressure: {some_avg10: 31.2, some_avg60: 18.0},
    hints: ["saturation", "steal", "pressure", "unbekannt"],
  },
}, 3);
const section = container.children[0];
const grid = section.children[0];
const groups = groupsOf(grid);
assert.deepEqual(groups.map(group => [group.className, group.attributes.role, group.attributes["aria-label"]]), [
  ["kv-group", "group", "CPU"],
  ["kv-group", "group", "Speicher"],
  ["kv-group", "group", "Netzwerk"],
  ["kv-group", "group", "Sonstiges"],
  ["kv-group kv-wide", undefined, undefined],
]);
assert.deepEqual(groups.map(group => pairs(group).map(([label]) => label)), [
  ["CPU-Auslastung", "CPU-Druck (PSI)", "Steal / I/O-Wait", "Load Average"],
  ["RAM (genutzt)", "Swap", "Festplatte"],
  ["Netzwerk RX", "Netzwerk TX"],
  ["Temperatur", "Vorschau-Transcoder"],
  ["Je Kern"],
]);
const values = entries(grid);
assert.equal(values["CPU-Auslastung"], "87.5 % von 4 vCPU");
assert.equal(values["Je Kern"], "99 · 97 · 98 · 96 %");
// The per-core values take a full row at the end and wrap between values only:
// no-break space before each separator (#38, #68).
const perCoreValue = groups.at(-1).children[0].children[1];
assert.equal(perCoreValue.className, "per-core");
assert.equal(perCoreValue.textContent, "99 · 97 · 98 · 96 %");
assert.equal(values["Steal / I/O-Wait"], "12.3 % / 0.4 %");
assert.equal(values["CPU-Druck (PSI)"], "10s 31.2 % · 60s 18.0 %");
assert.equal(groups[0].children[1].children[1].textContent, "10s 31.2 % · 60s 18.0 %");
assert.equal(values["Vorschau-Transcoder"], "3");
const hints = section.children.slice(1).map(child => child.textContent);
assert.equal(hints.length, 3);
assert.match(hints[0], /CPU-Sättigung/);
assert.match(hints[1], /Steal-Zeit/);
assert.match(hints[2], /CPU-Druck/);

// Ohne neue Felder bleibt die bisherige Anzeige erhalten.
renderSystemInfo({cpu_percent: 12});
const plain = entries(container.children[0].children[0]);
assert.equal(plain["CPU-Auslastung"], "12.0 %");
assert.equal(plain["CPU-Druck (PSI)"], "nicht verfügbar");
assert.equal(plain["Vorschau-Transcoder"], "–");
assert.equal(plain["Je Kern"], "–");
assert.equal(container.children[0].children.length, 1);

// A line never separates a number from its unit; value lists wrap only after "/" (#89).
renderSystemInfo({
  cpu_percent: 70.9,
  cpu: {logical_cores: 16, steal_percent: 0.1, iowait_percent: 2.5},
  loadavg: [2.37, 1.77, 1.51],
  memory: {used: 3 * 1024 ** 3, total: 16 * 1024 ** 3},
  temperature_celsius: 48,
});
const rawValues = Object.fromEntries(groupsOf(container.children[0].children[0])
  .flatMap(group => group.children.map(item => [item.children[0].textContent, item.children[1].textContent])));
assert.equal(rawValues["CPU-Auslastung"], "70.9\u202f% von 16\u202fvCPU");
assert.equal(rawValues["Steal / I/O-Wait"], "0.1\u202f%\u00a0/ 2.5\u202f%");
assert.equal(rawValues["Load Average"], "2.37\u00a0/ 1.77\u00a0/ 1.51");
assert.equal(rawValues["RAM (genutzt)"], "3.0\u202fGB\u00a0/ 16.0\u202fGB");
assert.equal(rawValues["Temperatur"], "48\u202f°C");
