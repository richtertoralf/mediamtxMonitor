import assert from "node:assert/strict";

// Kopfband: Server und Adressen, MediaMTX-Version, Streamzahl; Datenalter mit Uhrzeit.
// Normale Werte ohne Zustandsfarbe; Warnung und stale als Warnung mit Text; unbekannt grau.

class FakeElement {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.className = "";
    this.text = "";
    this.attributes = {};
    this.hidden = false;
    this.dataset = {};
  }

  // Wie im Browser ersetzt gesetzter Text die Kindelemente.
  set textContent(value) {
    this.text = value;
    this.children = [];
  }

  get textContent() {
    return this.text;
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

const elements = {
  "topbar-ctx": new FakeElement("div"),
  "topbar-conn": new FakeElement("div"),
  "foot-version": new FakeElement("span"),
  fault: new FakeElement("div"),
};
globalThis.document = {
  createElement: tagName => new FakeElement(tagName),
  getElementById: id => elements[id] ?? null,
};

const {faultMessage, renderFaultBlock, renderFooterVersion, renderTopBarConnection, renderTopBarContext} =
  await import("../static/js/topbar.js");

const contextTexts = () => elements["topbar-ctx"].children.map(item =>
  item.children.map(child => child.textContent).join(" "));

renderTopBarContext({systeminfo: {host: "mediamtx-01", server_ips: ["192.0.2.10"]}, mediamtx_version: "1.21.0"}, 2);
assert.deepEqual(contextTexts(), ["Server mediamtx-01 · 192.0.2.10", "MediaMTX v1.21.0", "Streams 2 aktiv"]);

renderTopBarContext({systeminfo: {host: "mediamtx-01",
  server_ips: ["203.0.113.9", "192.0.2.3", "198.51.100.17", "10.0.0.9"]}}, 0);
assert.equal(contextTexts()[0], "Server mediamtx-01 · 203.0.113.9 · 192.0.2.3 · 198.51.100.17");
assert.equal(contextTexts()[1], "MediaMTX unbekannt");
assert.equal(contextTexts()[2], "Streams 0 aktiv");

renderTopBarContext({}, 0);
assert.equal(contextTexts()[0], "Server – · –");

// MediaMTX liefert die Version mit führendem "v" (/v3/info); kein doppeltes Präfix.
renderTopBarContext({mediamtx_version: "v1.21.3"}, 1);
assert.equal(contextTexts()[1], "MediaMTX v1.21.3");

const conn = elements["topbar-conn"];
const connTexts = () => conn.children.map(child => child.textContent);
const now = Date.UTC(2026, 10, 7, 9, 0, 10);

renderTopBarConnection(now / 1000 - 1.2, now);
assert.equal(conn.className, "topbar-conn data-age-fresh");
assert.equal(connTexts()[0], "Daten aktuell · 1.2\u00a0s");
assert.equal(conn.children[0].attributes["aria-live"], "polite");
assert.match(connTexts()[1], /^\d{2}:\d{2}:\d{2}$/);

renderTopBarConnection(now / 1000 - 6.2, now);
assert.equal(conn.className, "topbar-conn data-age-warning");
assert.equal(connTexts()[0], "Daten aktuell · 6.2\u00a0s");

renderTopBarConnection(now / 1000 - 42, now);
assert.equal(conn.className, "topbar-conn data-age-stale");
assert.equal(connTexts()[0], "Keine aktuellen Daten · seit 42.0\u00a0s");

renderTopBarConnection(null, now);
assert.equal(conn.className, "topbar-conn data-age-unknown");
assert.deepEqual(connTexts(), ["Datenalter unbekannt", "–"]);

// Browser erreicht die Monitor-API nicht: eigener Zustand statt Datenalter;
// die Uhrzeit bleibt die des zuletzt empfangenen Stands.
const clockOf = seconds => new Date(seconds * 1000).toLocaleTimeString("de-DE", {hour12: false});
// Auf schmalen Bildschirmen nur das Zustandswort (#76): Lang- und Kurzform stehen als
// eigene Elemente, CSS zeigt je nach Breite eine davon; der ganze Satz bleibt Tooltip.
const failedSince = now / 1000 - 30;
const connForms = () => conn.children[0].children.map(child =>
  [child.className, child.textContent, child.attributes.title]);
renderTopBarConnection(now / 1000 - 42, now, {since: failedSince, status: null});
assert.equal(conn.className, "topbar-conn connection-lost");
const lostSentence = `Verbindung zum Monitor unterbrochen seit ${clockOf(failedSince)}`;
assert.deepEqual(connForms(), [
  ["data-age-long", lostSentence, undefined],
  ["data-age-short", "Unterbrochen", lostSentence],
]);
assert.equal(connTexts()[1], clockOf(now / 1000 - 42));
assert.equal(conn.children[0].attributes["aria-live"], "polite");
renderTopBarConnection(now / 1000 - 42, now, {since: failedSince, status: 502});
const httpSentence = `Monitor-API antwortet mit HTTP 502 seit ${clockOf(failedSince)}`;
assert.deepEqual(connForms(), [
  ["data-age-long", httpSentence, undefined],
  ["data-age-short", "API-Fehler · HTTP 502", httpSentence],
]);
renderTopBarConnection(null, now, {since: failedSince, status: null});
assert.equal(connTexts()[1], "–");
// Ohne Störung gibt es nur eine Form.
renderTopBarConnection(now / 1000 - 1.2, now);
assert.equal(conn.children[0].children.length, 0);

// Störungsblock (#66): Grund, seit wann, angezeigter Stand, Handlung; ohne Störung keiner.
assert.equal(faultMessage(now / 1000 - 1.2, now), null);
assert.equal(faultMessage(now / 1000 - 6.2, now), null);
const command = "mediamtx-monitor --status";
assert.deepEqual(faultMessage(now / 1000 - 42, now), {level: "warning", command,
  text: `Keine aktuellen Daten seit ${clockOf(now / 1000 - 42)}. Erfassungsdienst prüfen: mediamtx-monitor --status`});
assert.deepEqual(faultMessage(null, now), {level: "warning", command,
  text: "Keine aktuellen Daten. Erfassungsdienst prüfen: mediamtx-monitor --status"});
assert.deepEqual(faultMessage(now / 1000 - 42, now, {since: failedSince, status: null}), {level: "error", command,
  text: `Verbindung zum Monitor unterbrochen seit ${clockOf(failedSince)}. `
    + `Angezeigt wird der Stand von ${clockOf(now / 1000 - 42)}. `
    + "Netzwerk zum Monitor prüfen; auf dem Server: mediamtx-monitor --status"});
assert.deepEqual(faultMessage(now / 1000 - 42, now, {since: failedSince, status: 503}), {level: "error", command,
  text: `Monitor-API antwortet mit HTTP 503 seit ${clockOf(failedSince)}. `
    + `Angezeigt wird der Stand von ${clockOf(now / 1000 - 42)}. `
    + "Monitor-Dienst und Redis prüfen: mediamtx-monitor --status"});
// Ohne empfangenen Stand entfällt der Satz zum angezeigten Stand.
assert.doesNotMatch(faultMessage(null, now, {since: failedSince, status: null}).text, /Angezeigt/);

const fault = elements.fault;
renderFaultBlock(now / 1000 - 42, now, {since: failedSince, status: null});
assert.equal(fault.hidden, false);
assert.equal(fault.className, "fault-block fault-error");
assert.match(fault.textContent, /^Verbindung zum Monitor unterbrochen seit .*auf dem Server: $/);
// The command is its own element so it never breaks at its hyphen.
assert.equal(fault.children.length, 1);
assert.equal(fault.children[0].tagName, "code");
assert.equal(fault.children[0].textContent, command);
renderFaultBlock(now / 1000 - 42, now);
assert.equal(fault.className, "fault-block fault-warning");
assert.match(fault.textContent, /^Keine aktuellen Daten seit /);
renderFaultBlock(now / 1000 - 1, now);
assert.equal(fault.hidden, true);
assert.equal(fault.className, "fault-block");
assert.equal(fault.textContent, "");
assert.equal(fault.children.length, 0);

renderFooterVersion("0.8.8");
assert.equal(elements["foot-version"].textContent, "MediaMTX Monitor v0.8.8");
renderFooterVersion(undefined);
assert.equal(elements["foot-version"].textContent, "MediaMTX Monitor");
