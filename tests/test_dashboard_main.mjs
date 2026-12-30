import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

// Ablauf des Dashboards (main.js) mit nachgebildetem DOM, fetch und Timer (#37):
// Abruffehler leeren die Liste nicht, veraltete Stände sind gekennzeichnet,
// die Karte eines gestoppten Streams bleibt mit „KEIN STREAM seit“ stehen.

class FakeElement {
  constructor(tagName = "div") {
    this.tagName = tagName;
    this.children = [];
    this.parent = null;
    this.className = "";
    this.textContent = "";
    this.html = "";
    this.outerHTML = "";
    this.hidden = false;
    this.checked = false;
    this.style = {};
    this.dataset = {};
    this.attributes = new Map();
    this.listeners = {};
    this.parts = new Map();
    const classes = new Set();
    this.classList = {
      toggle: (name, force) => (force ? classes.add(name) : classes.delete(name)),
      contains: name => classes.has(name),
    };
  }

  get innerHTML() { return this.html; }

  // Wie im Browser ersetzt neues Markup die bisherigen Kindelemente.
  set innerHTML(value) {
    this.html = value;
    this.children = [];
  }

  appendChild(child) {
    child.parent = this;
    this.children.push(child);
    return child;
  }

  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this);
    this.parent = null;
  }

  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }
  removeAttribute(name) { this.attributes.delete(name); }
  addEventListener(type, listener) { (this.listeners[type] ||= []).push(listener); }

  // Teile einer Karte (Kopf, Spalten, Vorschau) entstehen beim ersten Zugriff.
  querySelector(selector) {
    if (!this.parts.has(selector)) this.parts.set(selector, new FakeElement());
    return this.parts.get(selector);
  }
}

// Wie im Browser ersetzt gesetzter Text die Kindelemente (Leiste „Was sendet“).
class FakeTextElement extends FakeElement {
  set textContent(value) {
    this.text = value;
    this.children = [];
  }

  get textContent() { return this.text; }
}

const requestedIds = new Set();
const elements = Object.fromEntries(
  ["streams", "no-streams", "page-title", "topbar-ctx", "topbar-conn", "systeminfo",
    "mode-toggle", "fault"]
    .map(id => [id, new FakeElement()]),
);
elements["tally-bar"] = new FakeTextElement();
elements["tally-bar"].hidden = true;
globalThis.document = {
  title: "",
  createElement: tagName => new FakeElement(tagName),
  getElementById: id => { requestedIds.add(id); return elements[id] ?? null; },
  documentElement: new FakeElement("html"),
};
globalThis.window = {location: {hostname: "monitor.example"}};

const scheduled = [];
globalThis.setTimeout = callback => scheduled.push(callback);
const responses = [];
globalThis.fetch = async url => {
  if (String(url).includes("/__preview__/")) return {status: 200}; // Adressprüfung der Vorschau
  const next = responses.shift();
  if (next instanceof Error) throw next;
  return next;
};
console.error = () => {};

const flush = () => new Promise(resolve => setImmediate(resolve));
const ok = data => ({ok: true, status: 200, json: async () => data});
const failing = status => ({ok: false, status, json: async () => ({})});
const now = () => Date.now() / 1000;
const clock = seconds => new Date(seconds * 1000).toLocaleTimeString("de-DE", {hour12: false});
const running = (name, extra = {}) => ({name, available: true, online: true, readers: [], ...extra});
const snapshot = (streams, collectedAt = now()) => ({
  streams, collected_at: collectedAt, streamlist_refresh_ms: 1000, webrtc_base_url: "http://monitor.example:8889",
});

async function poll(response) {
  responses.push(response);
  const next = scheduled.shift();
  assert.equal(typeof next, "function", "der nächste Abruf ist geplant");
  next();
  await flush();
  await flush();
}

const container = elements.streams;
const noStreams = elements["no-streams"];
const conn = elements["topbar-conn"];
// Bei einer Verbindungsstörung stehen Lang- und Kurzform als eigene Elemente (#76).
const connText = () => conn.children[0]?.textContent;
const connForms = () => conn.children[0].children.map(child => child.textContent);
const cards = () => container.children;
const cardOf = name => cards().find(card => card.dataset.stream === name);
const headerOf = name => cardOf(name).querySelector(".stream-header").innerHTML;
const stale = () => container.classList.contains("streams-stale");
const fault = elements.fault;
const tallyBar = elements["tally-bar"];
const tallyTexts = () => tallyBar.children.filter(child => !child.hidden).map(child => child.textContent);

// Start: zwei laufende Streams, frischer Stand.
const sending = {id: "f1", type: "srt", state: "forwarding", bitrate_mbps: 2, transmission: {status: "sending"}};
responses.push(ok({...snapshot([running("cam/a", {forwardDestinations: [sending]}), running("cam/b")]),
  monitor_version: "0.9.4", mediamtx_version: "v1.21.3"}));
await import("../static/js/main.js");
await flush();
await flush();
// Monitor and MediaMTX versions differ and each appears once, in its own place (#91):
// the monitor version beside the name, the MediaMTX version labelled with its name.
const pageTitle = elements["page-title"];
assert.equal(pageTitle.textContent, "MediaMTX Monitor");
assert.deepEqual(pageTitle.children.map(child => child.textContent), ["v0.9.4"]);
assert.equal(document.title, "MediaMTX Monitor v0.9.4");
const contextTexts = elements["topbar-ctx"].children.map(item => item.children.map(child => child.textContent).join(" "));
assert.ok(contextTexts.includes("MediaMTX v1.21.3"), contextTexts.join(" | "));
assert.ok(contextTexts.some(text => text.startsWith("Host ")), contextTexts.join(" | "));
assert.ok(!contextTexts.some(text => text.includes("0.9.4")));
assert.equal(requestedIds.has("foot-version"), false);
{
  const html = await readFile(new URL("../static/index.html", import.meta.url), "utf8");
  const footer = html.match(/<footer[\s\S]*?<\/footer>/)[0];
  assert.doesNotMatch(footer, /foot-version|Monitor v|\d+\.\d+\.\d+/);
  assert.match(footer, /href="\/api\/streams"/);
  assert.match(footer, /Dokumentation/);
}
assert.deepEqual(cards().map(card => card.dataset.stream), ["cam/a", "cam/b"]);
assert.match(cardOf("cam/a").innerHTML, /LIVE · 1 Forward/);
assert.equal(stale(), false);
assert.equal(noStreams.style.display, "none");
assert.equal(conn.className, "topbar-conn data-age-fresh");
assert.equal(fault.hidden, true);
// Leiste „Was sendet“ unter dem Kopfband (#70).
assert.equal(tallyBar.hidden, false);
assert.deepEqual(tallyTexts(), ["LIVE · cam/a → SRT"]);

// Browser ohne Verbindung: Liste bleibt, als veraltet gekennzeichnet; kein „Keine Streams aktiv“.
const lastCollected = now();
await poll(ok(snapshot([running("cam/a", {forwardDestinations: [sending]}), running("cam/b")], lastCollected)));
const failedAt = now();
await poll(new TypeError("Failed to fetch"));
assert.equal(cards().length, 2);
assert.equal(stale(), true);
assert.equal(noStreams.style.display, "none");
assert.equal(conn.className, "topbar-conn connection-lost");
assert.equal(connForms().length, 2);
assert.match(connForms()[0], /^Verbindung zum Monitor unterbrochen seit \d{2}:\d{2}:\d{2}$/);
assert.ok(connForms()[0].endsWith(clock(failedAt)) || connForms()[0].endsWith(clock(failedAt + 1)));
assert.equal(connForms()[1], "Unterbrochen");
assert.equal(conn.children[1].textContent, clock(lastCollected));
// Störungsblock unter dem Kopfband: Grund, seit wann, angezeigter Stand, Handlung (#66).
assert.equal(fault.hidden, false);
assert.equal(fault.className, "fault-block fault-error");
assert.match(fault.textContent, new RegExp(`^Verbindung zum Monitor unterbrochen seit \\d{2}:\\d{2}:\\d{2}\\. `
  + `Angezeigt wird der Stand von ${clock(lastCollected)}\\. Netzwerk zum Monitor prüfen`));
// Ohne Verbindung kein LIVE, auch nicht in der Leiste.
assert.deepEqual(tallyTexts(), ["Kein aktueller Nachweis"]);

// HTTP-Fehler der API: eigener Text, der Beginn der Unterbrechung bleibt.
const sinceText = connForms()[0].slice(-8);
await poll(failing(500));
assert.deepEqual(connForms(), [`Monitor-API antwortet mit HTTP 500 seit ${sinceText}`, "API-Fehler · HTTP 500"]);
assert.match(fault.textContent, new RegExp(`^Monitor-API antwortet mit HTTP 500 seit ${sinceText}\\. `
  + `Angezeigt wird der Stand von ${clock(lastCollected)}\\. Monitor-Dienst und Redis prüfen`));
assert.equal(cards().length, 2);

// Wieder erreichbar, cam/b fehlt: Karte bleibt mit Erfassungszeit des ersten Stands ohne Stream.
const lostAt = now();
await poll(ok(snapshot([running("cam/a")], lostAt)));
assert.equal(stale(), false);
assert.equal(conn.className, "topbar-conn data-age-fresh");
assert.equal(fault.hidden, true);
assert.equal(fault.textContent, "");
// Die Leiste bleibt sichtbar, auch wenn keine Weiterleitung mehr sendet.
assert.equal(tallyBar.hidden, false);
assert.deepEqual(tallyTexts(), ["Keine Weiterleitung sendet"]);
assert.equal(cards().length, 2);
assert.match(headerOf("cam/b"), new RegExp(`stream-status-lost[\\s\\S]*KEIN STREAM seit ${clock(lostAt)}\u00a0· 0\u00a0OUT`));
assert.equal(cardOf("cam/b").querySelector(".preview-frame").getAttribute("src"), null);

// Weitere Stände ohne cam/b behalten den ersten Zeitpunkt; ein inaktiver Pfad
// liefert seine aktuellen Daten.
await poll(ok(snapshot([running("cam/a"), {name: "cam/b", available: false, online: false,
  readers: [], forwardDestinations: [{id: "f2", type: "rtmp", state: "idle"}]}], lostAt + 5)));
assert.match(headerOf("cam/b"), new RegExp(`KEIN STREAM seit ${clock(lostAt)}\u00a0· 1\u00a0OUT`));

// Rückkehr: dieselbe Karte, wieder AKTIV, angehakte Vorschau startet neu.
const cardB = cardOf("cam/b");
cardB.querySelector(".preview-toggle").checked = true;
await poll(ok(snapshot([running("cam/a"), running("cam/b")])));
assert.equal(cardOf("cam/b"), cardB);
assert.match(headerOf("cam/b"), /<\/span>AKTIV/);
assert.equal(cardB.querySelector(".preview-frame").getAttribute("src"),
  "http://monitor.example:8889/__preview__/cam/b?controls=false&muted=true&autoplay=true&playsInline=true");

// Ohne eingestellte Adresse gilt der Host des Dashboards, nicht der des Servers (#107).
for (const [configured, host] of [[false, "monitor.example"], [true, "192.0.2.10"]]) {
  await poll(ok({
    ...snapshot([running("cam/a"), running("cam/b")]),
    webrtc_base_url: "http://192.0.2.10:8889", webrtc_base_url_configured: configured,
  }));
  assert.equal(new URL(cardB.querySelector(".preview-frame").getAttribute("src")).host, `${host}:8889`);
}

// Ausblenden entfernt nur die Karte; kehrt der Stream zurück, entsteht eine neue.
await poll(ok(snapshot([running("cam/a")])));
const dismissButton = {closest: selector => (selector === ".stream-card" ? cardB : null)};
container.listeners.click[0]({target: {closest: selector => (selector === ".stream-dismiss" ? dismissButton : null)}});
assert.deepEqual(cards().map(card => card.dataset.stream), ["cam/a"]);
container.listeners.click[0]({target: {closest: () => null}});
assert.equal(cards().length, 1);
await poll(ok(snapshot([running("cam/a"), running("cam/b")])));
assert.notEqual(cardOf("cam/b"), cardB);
assert.match(headerOf("cam/a"), /<\/span>AKTIV/);

// Server liefert nur einen alten Stand: veraltet, aber kein Verbindungsfehler.
await poll(ok(snapshot([running("cam/a"), running("cam/b")], now() - 60)));
assert.equal(stale(), true);
assert.equal(conn.className, "topbar-conn data-age-stale");
assert.match(connText(), /^Keine aktuellen Daten · seit 6\d\.\d\u00a0s$/);
assert.equal(fault.hidden, false);
assert.equal(fault.className, "fault-block fault-warning");
assert.match(fault.textContent, /^Keine aktuellen Daten seit \d{2}:\d{2}:\d{2}\. Erfassungsdienst prüfen/);
assert.deepEqual(tallyTexts(), ["Kein aktueller Nachweis"]);

// Leerer frischer Stand: Karten bleiben als verloren, bis sie ausgeblendet sind.
await poll(ok(snapshot([])));
assert.equal(fault.hidden, true);
assert.equal(cards().length, 2);
assert.equal(noStreams.style.display, "none");
for (const card of [...cards()]) {
  container.listeners.click[0]({target: {closest: selector => (selector === ".stream-dismiss"
    ? {closest: () => card} : null)}});
}
assert.equal(cards().length, 0);
assert.equal(noStreams.style.display, "block");
assert.equal(noStreams.textContent, "Keine Streams aktiv.");

// Abruffehler ohne Karten: nicht „Keine Streams aktiv“, sondern kein aktueller Stand.
await poll(new TypeError("Failed to fetch"));
assert.equal(noStreams.style.display, "block");
assert.equal(noStreams.textContent, "Keine aktuellen Streamdaten.");
assert.equal(conn.className, "topbar-conn connection-lost");

// Karten ohne Stream verschwinden nach der eingestellten Zeit (#95). Die Uhr des
// Browsers steht im Test auf ganzen Sekunden und läuft nur mit advance() vor;
// Stände sind frisch, wenn collected_at = now().
const realDateNow = Date.now;
const frozenMs = Math.floor(realDateNow() / 1000) * 1000;
let clockOffsetSeconds = 0;
Date.now = () => frozenMs + clockOffsetSeconds * 1000;
const advance = seconds => { clockOffsetSeconds += seconds; };
const names = () => cards().map(card => card.dataset.stream);
const dismiss = name => container.listeners.click[0]({target: {closest: selector => (selector === ".stream-dismiss"
  ? {closest: () => cardOf(name)} : null)}});

// Ohne Feld in der Antwort (ältere Konfiguration): Standard 360 s ab dem ersten frischen Stand ohne Stream.
await poll(ok(snapshot([running("cam/c")])));
assert.deepEqual(names(), ["cam/c"]);
advance(1);
const lostC = now();
await poll(ok(snapshot([])));
assert.match(headerOf("cam/c"), new RegExp(`KEIN STREAM seit ${clock(lostC)}`));
advance(359);
await poll(ok(snapshot([])));
assert.deepEqual(names(), ["cam/c"], "kurz vor Ablauf noch sichtbar");
advance(1);
await poll(ok(snapshot([])));
assert.deepEqual(names(), [], "bei Ablauf ausgeblendet");
assert.equal(noStreams.style.display, "block");
assert.equal(noStreams.textContent, "Keine Streams aktiv.");
// Rückkehr nach dem Ausblenden: sofort wieder eine Karte.
advance(1);
await poll(ok(snapshot([running("cam/c")])));
assert.deepEqual(names(), ["cam/c"]);
assert.match(cardOf("cam/c").innerHTML, /<\/span>AKTIV/);
assert.equal(noStreams.style.display, "none");

// Rückkehr vor Ablauf setzt die Zeit zurück; der nächste Verlust zählt neu.
const withTimeout = (streams, seconds) => ({...snapshot(streams), inactive_card_timeout_seconds: seconds});
advance(1);
await poll(ok(withTimeout([], 360)));
advance(300);
await poll(ok(withTimeout([], 360)));
advance(1);
const cardC = cardOf("cam/c");
await poll(ok(withTimeout([running("cam/c")], 360)));
assert.equal(cardOf("cam/c"), cardC, "dieselbe Karte, wieder aktiv");
advance(1);
await poll(ok(withTimeout([], 360)));
advance(359);
await poll(ok(withTimeout([], 360)));
assert.deepEqual(names(), ["cam/c"], "Zeit läuft ab dem neuen Verlust");
advance(1);
await poll(ok(withTimeout([], 360)));
assert.deepEqual(names(), []);

// Andere eingestellte Zeit.
advance(1);
await poll(ok(withTimeout([running("cam/c")], 30)));
advance(1);
await poll(ok(withTimeout([], 30)));
advance(29);
await poll(ok(withTimeout([], 30)));
assert.deepEqual(names(), ["cam/c"]);
advance(1);
await poll(ok(withTimeout([], 30)));
assert.deepEqual(names(), []);

// 0 = unbegrenzt: die Karte bleibt, bis sie ausgeblendet wird; Ausblenden bleibt möglich.
advance(1);
await poll(ok(withTimeout([running("cam/c")], 0)));
advance(1);
await poll(ok(withTimeout([], 0)));
advance(86400);
await poll(ok(withTimeout([], 0)));
assert.deepEqual(names(), ["cam/c"]);
dismiss("cam/c");
assert.deepEqual(names(), []);

// Ungültige Werte in der Antwort gelten als Standard.
for (const invalid of [-5, "30", null, Number.NaN]) {
  advance(1);
  await poll(ok(withTimeout([running("cam/c")], invalid)));
  advance(1);
  await poll(ok(withTimeout([], invalid)));
  advance(359);
  await poll(ok(withTimeout([], invalid)));
  assert.deepEqual(names(), ["cam/c"], `Wert ${invalid}`);
  advance(1);
  await poll(ok(withTimeout([], invalid)));
  assert.deepEqual(names(), [], `Wert ${invalid}`);
}

// Von Hand ausgeblendet vor Ablauf: die Rückkehr zeigt sofort eine Karte, und
// ein neuer Verlust zählt die volle Zeit.
advance(1);
await poll(ok(withTimeout([running("cam/c")], 360)));
advance(1);
await poll(ok(withTimeout([], 360)));
advance(100);
await poll(ok(withTimeout([], 360)));
dismiss("cam/c");
assert.deepEqual(names(), []);
advance(1);
await poll(ok(withTimeout([running("cam/c")], 360)));
assert.deepEqual(names(), ["cam/c"]);
advance(1);
await poll(ok(withTimeout([], 360)));
advance(300);
await poll(ok(withTimeout([], 360)));
assert.deepEqual(names(), ["cam/c"]);
dismiss("cam/c");

// Abruffehler und veraltete Stände blenden nicht aus; erst ein frischer Stand,
// der den Stream weiterhin nicht zeigt, tut es.
advance(1);
await poll(ok(withTimeout([running("cam/c")], 360)));
advance(1);
const lostAgain = now();
await poll(ok(withTimeout([], 360)));
advance(400);
await poll(new TypeError("Failed to fetch"));
await poll(failing(503));
assert.deepEqual(names(), ["cam/c"], "kein Ausblenden ohne Verbindung");
await poll(ok({...withTimeout([], 360), collected_at: lostAgain + 30}));
assert.equal(stale(), true);
assert.deepEqual(names(), ["cam/c"], "kein Ausblenden bei veraltetem Stand");
await poll(ok(withTimeout([], 360)));
assert.deepEqual(names(), [], "frischer Stand bestätigt den Verlust");

// Ein veralteter Stand ohne den Stream startet die Zeit nicht; sie beginnt mit
// dem ersten frischen Stand ohne ihn.
advance(1);
await poll(ok(withTimeout([running("cam/c")], 360)));
advance(1);
await poll(ok({...withTimeout([], 360), collected_at: now() - 60}));
assert.equal(stale(), true);
assert.deepEqual(names(), ["cam/c"]);
advance(400);
await poll(ok({...withTimeout([], 360), collected_at: now() - 60}));
assert.deepEqual(names(), ["cam/c"]);
await poll(ok(withTimeout([], 360)));
assert.deepEqual(names(), ["cam/c"], "Zeit beginnt erst jetzt");
advance(359);
await poll(ok(withTimeout([], 360)));
assert.deepEqual(names(), ["cam/c"]);
advance(1);
await poll(ok(withTimeout([], 360)));
assert.deepEqual(names(), []);
Date.now = realDateNow;

// api.js meldet jeden Abruffehler als MonitorApiError statt als leere Liste.
{
  const {fetchStreamsFromApi, MonitorApiError} = await import("../static/js/api.js");
  const data = {streams: [running("cam/a")], collected_at: 1};
  assert.deepEqual(await fetchStreamsFromApi(async () => ok(data)), data);
  let requestOptions;
  await fetchStreamsFromApi(async (url, options) => { requestOptions = {url, options}; return ok(data); });
  assert.equal(requestOptions.url, "/api/streams");
  assert.ok(requestOptions.options.signal, "Abruf hat ein Zeitlimit");
  for (const [fetchImpl, status] of [
    [async () => { throw new TypeError("Failed to fetch"); }, null],
    [async () => failing(503), 503],
    [async () => ({ok: true, status: 200, json: async () => { throw new SyntaxError("bad json"); }}), 200],
  ]) {
    await assert.rejects(fetchStreamsFromApi(fetchImpl), error => error instanceof MonitorApiError && error.status === status);
  }
}
