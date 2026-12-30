import {
  assert,
  isStreamActive,
  rendererExportNames,
  rendererSource,
  rendererStyles,
  renderForwardDestination,
  renderMonitorTitle,
  renderReader,
  renderStreamCard,
  renderStreamLeft,
  updateStreamCard,
} from "./renderer-test-helpers.mjs";

assert.deepEqual(rendererExportNames, [
  "dataAgeStatusClass",
  "formatDataAge",
  "formatRelativeTime",
  "isStreamActive",
  "recordSnapshotTelemetry",
  "renderForwardDestination",
  "renderMonitorTitle",
  "renderReader",
  "renderSrtHealth",
  "renderStreamCard",
  "renderStreamLeft",
  "resetTelemetryHistories",
  "telemetryHistoryFor",
  "telemetryScaleState",
  "telemetryTrendY",
  "telemetryVariationY",
  "updateStreamCard",
]);

// Brand bold, the version after it in its own muted element, without a dot.
class FakeTitleElement {
  constructor() { this.text = ""; this.children = []; this.className = ""; }
  set textContent(value) { this.text = value; this.children = []; }
  get textContent() { return this.text + this.children.map(child => child.textContent).join(""); }
  appendChild(child) { this.children.push(child); }
}
const originalDocument = globalThis.document;
const pageTitle = new FakeTitleElement();
globalThis.document = {title: "", createElement: () => new FakeTitleElement()};
renderMonitorTitle(pageTitle, "0.8.0");
assert.equal(pageTitle.text, "MediaMTX Monitor");
assert.equal(pageTitle.children.length, 1);
assert.equal(pageTitle.children[0].className, "topbar-version");
assert.equal(pageTitle.children[0].textContent, "v0.8.0");
assert.equal(document.title, "MediaMTX Monitor v0.8.0");
assert.equal(pageTitle.children[0].title, "Version dieses Monitors");
// A leading "v" from the source is not doubled (#91).
renderMonitorTitle(pageTitle, " v0.9.4 ");
assert.equal(pageTitle.children.at(-1).textContent, "v0.9.4");
assert.equal(document.title, "MediaMTX Monitor v0.9.4");
pageTitle.textContent = "";
renderMonitorTitle(pageTitle, undefined);
assert.equal(pageTitle.textContent, "MediaMTX Monitor");
assert.equal(pageTitle.children.length, 0);
assert.equal(document.title, "MediaMTX Monitor");
globalThis.document = originalDocument;

assert.doesNotMatch(rendererSource, /protocol-marker|marker-srt|marker-rtmp/);
assert.doesNotMatch(rendererStyles, /protocol-marker|marker-srt|marker-rtmp/);
assert.match(rendererStyles, /\.metric dd\s*\{[^}]*font-variant-numeric:\s*tabular-nums;/s);
assert.match(rendererStyles, /\.metric dd\s*\{[^}]*text-align:\s*right;/s);
// #62: a value may move below its label and break between sub-values, never overflow.
assert.match(rendererStyles, /\.metric dd\s*\{[^}]*overflow-wrap:\s*break-word;/s);
assert.match(rendererStyles, /\.metric dt\s*\{[^}]*white-space:\s*nowrap;/s);
// #81: the unit moves below the label only when needed, so the value stays on the
// first line as long as label and value fit side by side, at every width.
assert.match(rendererStyles, /\.metric dt\s*\{[^}]*flex:\s*1 1 0;[^}]*flex-wrap:\s*wrap;[^}]*min-width:\s*min-content;/s);
assert.match(rendererStyles, /\.metric-unit\s*\{[^}]*white-space:\s*nowrap;/s);
assert.doesNotMatch(rendererStyles, /\.metric-unit\s*\{[^}]*display:\s*block;/s);
assert.doesNotMatch(rendererStyles, /\.metric dt\s*\{[^}]*display:\s*block;/s);
assert.match(rendererStyles, /\.metric-label\s*\{[^}]*white-space:\s*nowrap;/s);
assert.match(rendererStyles, /\.metric-grid\s*\{[^}]*border:\s*1px solid var\(--border\);/s);
assert.match(rendererStyles, /\.metric-full-row\s*\{[^}]*grid-column:\s*1 \/ -1;/s);
assert.match(rendererStyles, /\.metric\s*\{[^}]*flex-wrap:\s*wrap;/s);
assert.match(rendererStyles, /\.metric-with-assessment\s*\{[^}]*flex-wrap:\s*wrap;/s);
assert.match(rendererStyles, /\.srt-rtt-track\s*\{[^}]*flex:\s*1 1 auto;/s);
// #64: the critical SRT Impact dot does not pulse; word and colour carry the state.
assert.doesNotMatch(rendererStyles, /impact-pulse|animation:/);
assert.match(rendererStyles, /\.sparkline-graph\s*\{[^}]*height:\s*24px;/s);
assert.match(rendererStyles, /\.trend-line\s*\{[^}]*fill:\s*none;/s);
assert.match(rendererStyles, /\.trend-end-marker\s*\{[^}]*stroke-width:\s*1;/s);
assert.match(rendererStyles, /\.rate-trend\s*\{[^}]*display:\s*grid;/s);
assert.match(rendererStyles, /\.trend-rate\s*\{[^}]*stroke:\s*var\(--accent\);/s);
assert.doesNotMatch(
  rendererStyles,
  /(?:^|\n)\.trend-(?:current|variation-10|variation-60)\s*\{[^}]*fill:/s,
);
assert.match(
  rendererStyles,
  /\.srt-impact-warn \.srt-impact-dot,[\s\S]*?\.srt-impact-recent \.srt-impact-dot\s*\{[^}]*background:\s*var\(--status-warning\);/s,
);
const injectionPayloads = [
  ["<script>alert(1)</script>", "&lt;script&gt;alert(1)&lt;/script&gt;"],
  ["<img src=x onerror=alert(1)>", "&lt;img src=x onerror=alert(1)&gt;"],
  ['"><svg onload=alert(1)>', "&quot;&gt;&lt;svg onload=alert(1)&gt;"],
  [`STREAM<&>"'`, "STREAM&lt;&amp;&gt;&quot;&#39;"],
];

for (const [payload, visibleText] of injectionPayloads) {
  const streamHtml = renderStreamLeft({
    source: {type: payload, details: {remoteAddr: payload}},
  });
  const readerHtml = renderReader({type: payload, details: {remoteAddr: payload}});

  for (const html of [streamHtml, readerHtml]) {
    assert.doesNotMatch(html, /<(?:script|img|svg)\b/i);
    assert.doesNotMatch(html, /<[^>]*\son(?:error|load)\s*=/i);
    assert.ok(html.includes(visibleText));
  }
}


class FakeIframe {
  constructor() {
    this.attributes = new Map();
    this.srcWrites = 0;
    this.srcRemovals = 0;
  }

  getAttribute(name) {
    return this.attributes.has(name) ? this.attributes.get(name) : null;
  }

  setAttribute(name, value) {
    if (name === "src") this.srcWrites += 1;
    this.attributes.set(name, String(value));
  }

  removeAttribute(name) {
    if (name === "src" && this.attributes.has(name)) this.srcRemovals += 1;
    this.attributes.delete(name);
  }
}

class FakePanel {
  constructor() {
    this.innerHTML = "";
    this.outerHTML = "";
  }
}

class FakeToggle {
  constructor() {
    this.checked = false;
    this.listeners = [];
  }

  addEventListener(type, listener) {
    if (type === "change") this.listeners.push(listener);
  }

  set(checked) {
    this.checked = checked;
    for (const listener of this.listeners) listener();
  }
}

class FakeCard {
  constructor() {
    this.iframe = new FakeIframe();
    this.toggle = new FakeToggle();
    this.paused = {hidden: true, textContent: ""};
    this.fault = {hidden: true, textContent: ""};
    this.innerHTML = "";
    this.panels = new Map(
      [".stream-header", ".stream-left", ".stream-center", ".media-summary", ".stream-right"]
        .map(selector => [selector, new FakePanel()]),
    );
  }

  querySelector(selector) {
    if (selector === ".preview-frame") return this.iframe;
    if (selector === ".preview-toggle") return this.toggle;
    if (selector === ".preview-paused") return this.paused;
    if (selector === ".preview-fault") return this.fault;
    return this.panels.get(selector) || null;
  }
}

globalThis.document = {createElement: () => new FakeCard()};
globalThis.window = {location: {hostname: "monitor.example"}};
globalThis.fetch = async () => ({status: 200}); // Adressprüfung der Vorschau

const noReaderCard = renderStreamCard({
  name: "camera/main",
  available: true,
  online: true,
  source: {type: "rtmpConn", bitrate_mbps: null, details: {}},
  media: {video: [{displayCodec: "H.264", width: 1920, height: 1080}]},
  readers: [],
});
assert.match(noReaderCard.innerHTML, /AKTIV\u00a0· 0\u00a0OUT/);
assert.match(noReaderCard.innerHTML, /Keine OUT-Verbindung/);
assert.match(noReaderCard.innerHTML, /stream-left/);
assert.match(noReaderCard.innerHTML, /stream-center/);
assert.match(noReaderCard.innerHTML, /stream-right/);
assert.equal((noReaderCard.innerHTML.match(/H\.264 · 1920×1080/g) || []).length, 1);

// Ohne Häkchen setzt das Dashboard nie eine Vorschau-Quelle (kein Transcoder).
const offlineCard = renderStreamCard({name: "offline", available: false, readers: []});
assert.match(offlineCard.innerHTML, /class="preview-toggle"/);
assert.match(offlineCard.innerHTML, /Vorschau anzeigen/);
assert.doesNotMatch(offlineCard.innerHTML, /class="preview-toggle" checked/);
assert.equal(offlineCard.iframe.attributes.has("src"), false);
updateStreamCard(offlineCard, {name: "offline", available: true, readers: []}, "http://monitor.example:8889");
assert.equal(offlineCard.iframe.attributes.has("src"), false);
offlineCard.toggle.set(true);
assert.equal(
  offlineCard.iframe.attributes.get("src"),
  "http://monitor.example:8889/__preview__/offline?controls=false&muted=true&autoplay=true&playsInline=true",
);
updateStreamCard(offlineCard, {name: "offline", available: false, readers: []});
assert.equal(offlineCard.iframe.attributes.has("src"), false);

// Preview-Lebenszyklus: ein normaler Metrics-Refresh darf die bestehende
// WebRTC-Sitzung nicht neu starten.
const previewBase = "http://monitor.example:8889";
const previewSrc = path =>
  `${previewBase}/__preview__/${path}?controls=false&muted=true&autoplay=true&playsInline=true`;
const activeStream = extra => ({name: "camera/main", available: true, readers: [], ...extra});

const lifecycleCard = renderStreamCard(activeStream(), previewBase);
const lifecycleIframe = lifecycleCard.iframe;
const otherCard = renderStreamCard(activeStream({name: "camera/other"}), previewBase);
assert.equal(lifecycleIframe.srcWrites, 0);
lifecycleCard.toggle.set(true);
assert.equal(lifecycleIframe.srcWrites, 1);
assert.equal(lifecycleIframe.getAttribute("src"), previewSrc("camera/main"));
// Nur der ausgewählte Stream erhält eine Vorschau.
assert.equal(otherCard.iframe.srcWrites, 0);

updateStreamCard(lifecycleCard, activeStream(), previewBase);
assert.equal(lifecycleCard.querySelector(".preview-frame"), lifecycleIframe);
assert.equal(lifecycleIframe.srcWrites, 1);
assert.equal(lifecycleIframe.srcRemovals, 0);

for (const bitrate of [4.8, 5.1, 6.2]) {
  updateStreamCard(
    lifecycleCard,
    activeStream({source: {type: "srtConn", bitrate_mbps: bitrate, details: {}}}),
    previewBase,
  );
}
assert.equal(lifecycleCard.querySelector(".preview-frame"), lifecycleIframe);
assert.equal(lifecycleIframe.srcWrites, 1);
assert.equal(lifecycleIframe.srcRemovals, 0);
assert.match(lifecycleCard.panels.get(".stream-left").outerHTML, /stream-left/);
assert.match(lifecycleCard.panels.get(".stream-right").innerHTML, /Keine OUT-Verbindung/);
assert.equal(lifecycleCard.panels.get(".stream-center").innerHTML, "");

updateStreamCard(lifecycleCard, activeStream({available: false}), previewBase);
assert.equal(lifecycleIframe.getAttribute("src"), null);
assert.equal(lifecycleIframe.srcRemovals, 1);
updateStreamCard(lifecycleCard, activeStream({available: false}), previewBase);
assert.equal(lifecycleIframe.srcRemovals, 1);

updateStreamCard(lifecycleCard, activeStream(), previewBase);
assert.equal(lifecycleIframe.srcWrites, 2);
assert.equal(lifecycleIframe.getAttribute("src"), previewSrc("camera/main"));
updateStreamCard(lifecycleCard, activeStream(), previewBase);
assert.equal(lifecycleIframe.srcWrites, 2);

updateStreamCard(lifecycleCard, activeStream({name: "camera/backup"}), previewBase);
assert.equal(lifecycleIframe.srcWrites, 3);
assert.equal(lifecycleIframe.getAttribute("src"), previewSrc("camera/backup"));
updateStreamCard(lifecycleCard, activeStream({name: "camera/backup"}), previewBase);
assert.equal(lifecycleIframe.srcWrites, 3);
assert.equal(lifecycleIframe.srcRemovals, 1);

// Abwählen gibt den Browser-Reader sofort frei; Refreshes starten ihn nicht neu.
lifecycleCard.toggle.set(false);
assert.equal(lifecycleIframe.getAttribute("src"), null);
assert.equal(lifecycleIframe.srcRemovals, 2);
updateStreamCard(lifecycleCard, activeStream({name: "camera/backup"}), previewBase);
assert.equal(lifecycleIframe.srcWrites, 3);

// Stream weg (#37): Die Karte zeigt „KEIN STREAM seit“ mit der Erfassungszeit,
// die angehakte Vorschau ein Pausezeichen statt des letzten Bildes; kehrt der
// Stream zurück, startet die Vorschau ohne neues Anhaken.
{
  const lostAt = Date.UTC(2026, 11, 10, 13, 2, 11) / 1000;
  const clock = new Date(lostAt * 1000).toLocaleTimeString("de-DE", {hour12: false});
  const running = activeStream({online: true});
  const gone = {name: "camera/main", available: false, online: false};
  const card = renderStreamCard(running, previewBase);
  assert.match(card.innerHTML, /<div class="preview-paused" hidden><\/div>/);
  card.toggle.set(true);
  assert.equal(card.iframe.getAttribute("src"), previewSrc("camera/main"));
  assert.equal(card.paused.hidden, true);

  updateStreamCard(card, gone, previewBase, {lostSince: lostAt});
  const header = card.panels.get(".stream-header").innerHTML;
  assert.match(header, new RegExp(`<div class="stream-status stream-status-lost">\\s*`
    + `<span class="live-dot"></span>KEIN STREAM seit ${clock}\u00a0· 0\u00a0OUT`
    + `<button type="button" class="stream-dismiss"[^>]*>Ausblenden</button>`));
  assert.doesNotMatch(header, /INAKTIV|AKTIV seit/);
  assert.equal(card.iframe.getAttribute("src"), null);
  assert.equal(card.paused.hidden, false);
  assert.equal(card.paused.textContent, `Kein Stream seit ${clock}`);

  updateStreamCard(card, running, previewBase);
  assert.equal(card.iframe.getAttribute("src"), previewSrc("camera/main"));
  assert.equal(card.paused.hidden, true);
  assert.doesNotMatch(card.panels.get(".stream-header").innerHTML, /stream-status-lost|Ausblenden/);

  // Ohne Häkchen gibt es keine Vorschau, also auch kein Pausezeichen.
  card.toggle.set(false);
  updateStreamCard(card, gone, previewBase, {lostSince: lostAt});
  assert.equal(card.paused.hidden, true);
  assert.equal(card.iframe.getAttribute("src"), null);

  // lostSince gilt nur für einen nicht laufenden Stream.
  updateStreamCard(card, running, previewBase, {lostSince: lostAt});
  assert.match(card.panels.get(".stream-header").innerHTML, /<\/span>AKTIV/);
  assert.match(rendererStyles, /\.preview-paused\[hidden\]\s*\{[^}]*display:\s*none;/s);
  // #64: a lost stream is an error (red text, red card frame), not a warning.
  assert.match(rendererStyles, /\.stream-status-lost\s*\{[^}]*color:\s*var\(--status-critical\);/s);
}

// Veralteter Stand: gedämpfte Karten und kein LIVE; Browser ohne Verbindung
// ist im Kopfband kritisch und damit von stale (Warnung) unterscheidbar.
assert.match(rendererStyles, /\.streams-stale \.tally\s*\{[^}]*display:\s*none;/s);
assert.match(rendererStyles, /\.streams-stale \.stream-card\s*\{[^}]*opacity:/s);
assert.match(rendererStyles, /\.topbar-conn\.connection-lost\s*\{[^}]*color:\s*var\(--status-critical\);/s);

// main.js legt Karten nur für laufende Streams an. Was mit Karten eines
// gestoppten Streams und bei Abruffehlern geschieht, prüft
// tests/test_dashboard_main.mjs am echten Ablauf.
assert.match(rendererSource, /const activeStreams = streams\.filter\(isStreamActive\);/);
assert.match(rendererSource, /for \(const stream of activeStreams\) \{\s*\n\s*seen\.add\(stream\.name\);/);

// Sichtbarkeitsvertrag: nur tatsaechlich laufende Pfade sind Streams.
assert.equal(isStreamActive({available: true, online: true}), true);
for (const state of [
  {available: false, online: false},
  {available: false, online: true},
  {available: true, online: false},
  {},
  null,
]) {
  assert.equal(isStreamActive(state), false);
}

// Die Zustandszeile zeigt AKTIV (laufender Pfad, kein Tally) und zaehlt Reader plus Forwards.
const activeHeader = renderStreamCard(
  {name: "aktiv", available: true, online: true, readers: [], forwardDestinations: []},
  previewBase,
).innerHTML;
assert.match(activeHeader, /<span class="live-dot"><\/span>AKTIV\u00a0· 0\u00a0OUT/);
assert.doesNotMatch(activeHeader, /LIVE/);
assert.doesNotMatch(activeHeader, /stream-status-idle/);

const idleHeader = renderStreamCard(
  {name: "inaktiv", available: false, online: false, readers: []},
  previewBase,
).innerHTML;
assert.match(idleHeader, /stream-status-idle/);
assert.match(idleHeader, /<span class="live-dot"><\/span>INAKTIV\u00a0· 0\u00a0OUT/);
assert.doesNotMatch(idleHeader, /<\/span>AKTIV ·/);
assert.match(rendererStyles, /\.stream-status-idle \.live-dot\s*\{[^}]*background:\s*var\(--text-muted\);/s);

// Forward-/Push-Ziele erscheinen zusaetzlich zu den Readern unter OUT.
const forwardOnly = renderStreamCard({
  name: "forward-only",
  available: true,
  online: true,
  readers: [],
  forwardDestinations: [
    {id: "fw-1", pos: 0, type: "rtmp", state: "forwarding",
      outboundBytes: 2048, created: "2026-08-16T20:08:22Z"},
  ],
}, previewBase);
assert.match(forwardOnly.innerHTML, /<h3>Forward 1<\/h3>/);
assert.match(forwardOnly.innerHTML, /<span>RTMP<\/span>/);
assert.match(forwardOnly.innerHTML, /class="forward-state">·\u00a0forwarding</);
assert.doesNotMatch(forwardOnly.innerHTML, /Keine OUT-Verbindung/);
assert.match(forwardOnly.innerHTML, /AKTIV\u00a0· 1\u00a0OUT/);
// Eine Weiterleitung ohne gemeldete Datenrate ist kein Nachweis: kein LIVE-Tally.
assert.doesNotMatch(forwardOnly.innerHTML, /class="tally"/);

const readersAndForwards = renderStreamCard({
  name: "beides",
  available: true,
  online: true,
  source: {type: "srtConn", bitrate_mbps: 1, details: {}},
  readers: [{type: "rtmpConn", bitrate_mbps: 1, details: {}}],
  forwardDestinations: [
    {id: "fw-1", pos: 0, type: "rtmp", state: "forwarding", outboundBytes: 1024},
    {id: "fw-2", pos: 1, type: "srt", state: "error", outboundBytes: 0},
  ],
}, previewBase);
assert.equal((readersAndForwards.innerHTML.match(/<h3>Reader 1<\/h3>/g) || []).length, 1);
assert.equal((readersAndForwards.innerHTML.match(/<h3>Forward [12]<\/h3>/g) || []).length, 2);
assert.match(readersAndForwards.innerHTML, /class="forward-state">·\u00a0error</);
assert.match(readersAndForwards.innerHTML, /AKTIV\u00a0· 3\u00a0OUT/);
assert.ok(
  readersAndForwards.innerHTML.indexOf("Reader 1")
    < readersAndForwards.innerHTML.indexOf("Forward 1"),
);

// Ein leeres Forward-Array laesst die bisherige Reader-Anzeige unveraendert.
const readersOnly = renderStreamCard({
  name: "nur-reader",
  available: true,
  online: true,
  readers: [{type: "rtmpConn", bitrate_mbps: 1, details: {}}],
  forwardDestinations: [],
}, previewBase);
assert.match(readersOnly.innerHTML, /<h3>Reader 1<\/h3>/);
assert.doesNotMatch(readersOnly.innerHTML, /Forward/);
assert.doesNotMatch(readersOnly.innerHTML, /Keine OUT-Verbindung/);
assert.match(readersOnly.innerHTML, /AKTIV\u00a0· 1\u00a0OUT/);
assert.match(
  renderStreamCard({name: "leer", available: true, online: true, readers: []}, previewBase).innerHTML,
  /Keine OUT-Verbindung/,
);

// Nur sanitisierte Felder erreichen das HTML; Secrets sind nicht Teil des Vertrags.
const forwardHtml = renderForwardDestination({
  id: "fw-secret",
  pos: 0,
  type: "rtmps",
  state: "forwarding",
  outboundBytes: 4096,
  created: "2026-08-16T20:08:22Z",
  url: "rtmps://live.example/app/SUPERSECRETKEY?token=abc",
  streamKey: "SUPERSECRETKEY",
  password: "hunter2",
});
for (const secret of ["SUPERSECRETKEY", "hunter2", "token=abc", "rtmps://live.example"]) {
  assert.ok(!forwardHtml.includes(secret), `Secret im HTML: ${secret}`);
}
assert.match(forwardHtml, /<span>RTMPS<\/span>/);

const forwardInjection = renderForwardDestination({
  type: '"><svg onload=alert(1)>',
  state: '"><img src=x onerror=alert(1)>',
  outboundBytes: 1,
});
assert.doesNotMatch(forwardInjection, /<(?:script|img|svg)\b/i);
assert.doesNotMatch(forwardInjection, /<[^>]*\son(?:error|load)\s*=/i);

// Fehlende Felder erfinden keine Zustaende.
const sparseForward = renderForwardDestination({id: "fw-3"});
assert.match(sparseForward, /<span>—<\/span>/);
assert.match(sparseForward, /class="forward-state">·\u00a0—</);

const multiReaderCard = renderStreamCard({
  name: "multi",
  available: true,
  online: true,
  source: {type: "srtConn", bitrate_mbps: 1, details: {}},
  media: {audio: [{displayCodec: "AAC", sampleRate: 48000, channelCount: 2}]},
  readers: [
    {type: "hlsSession", bitrate_mbps: 1, details: {}},
    {type: "rtmpConn", bitrate_mbps: 1, details: {}},
    {type: "srtConn", bitrate_mbps: 1, details: {}},
  ],
});
assert.match(multiReaderCard.innerHTML, /AKTIV\u00a0· 3\u00a0OUT/);
assert.equal((multiReaderCard.innerHTML.match(/<h3>Reader [123]<\/h3>/g) || []).length, 3);
assert.ok(
  multiReaderCard.innerHTML.indexOf("SRT") < multiReaderCard.innerHTML.indexOf("RTMP")
  && multiReaderCard.innerHTML.indexOf("RTMP") < multiReaderCard.innerHTML.indexOf("HLS"),
);
assert.equal((multiReaderCard.innerHTML.match(/AAC · 48\u00a0kHz · Stereo/g) || []).length, 1);

const originalDateNow = Date.now;
Date.now = () => Date.parse("2026-08-16T20:08:23Z");
const twoHlsReadersCard = renderStreamCard({
  name: "hls-multi",
  available: true,
  online: true,
  source: {type: "rtmpConn", details: {}},
  hls_muxer: {
    scope: "hls_muxer",
    lastRequest: "2026-08-16T20:08:22Z",
    window_metrics: {protocol_counters: {
      "10s": {mux_discard: 2}, "60s": {mux_discard: 5},
    }},
  },
  readers: [
    {
      type: "hlsSession",
      id: "hls-a",
      bitrate_mbps: 4.8,
      rate_metrics: {"10s": {average_mbps: 4.12, sample_count: 5}},
      details: {remoteAddr: "192.0.2.50:5000", userAgent: "A"},
    },
    {
      type: "hlsSession",
      id: "hls-b",
      bitrate_mbps: 0.2,
      rate_metrics: {"10s": {average_mbps: 4.08, sample_count: 5}},
      details: {remoteAddr: "192.0.2.51:5001", userAgent: "B"},
    },
  ],
});
Date.now = originalDateNow;
assert.equal((twoHlsReadersCard.innerHTML.match(/<h3>HLS Muxer<\/h3>/g) || []).length, 1);
assert.equal((twoHlsReadersCard.innerHTML.match(/metric-label">Mux Discard/g) || []).length, 1);
assert.equal((twoHlsReadersCard.innerHTML.match(/metric-label">Last Request/g) || []).length, 1);
assert.equal((twoHlsReadersCard.innerHTML.match(/metric-label">TX Ø10s/g) || []).length, 2);
assert.equal((twoHlsReadersCard.innerHTML.match(/<h3>Reader [12]<\/h3>/g) || []).length, 2);
assert.match(twoHlsReadersCard.innerHTML, /<dd title="2026-08-16T20:08:22Z">vor 1\u00a0s<\/dd>/);
assert.match(twoHlsReadersCard.innerHTML, /192\.0\.2\.50:5000/);
assert.match(twoHlsReadersCard.innerHTML, /192\.0\.2\.51:5001/);

const previewPayload = '"><svg onload=alert(1)>';
const injectionCard = renderStreamCard({
  name: previewPayload,
  available: true,
  online: true,
  source: {type: "rtmpConn", details: {}},
  media: {other: [{displayCodec: previewPayload}]},
  readers: [],
}, "http://monitor.example:8889");
assert.doesNotMatch(injectionCard.innerHTML, /<svg\b/i);
assert.doesNotMatch(injectionCard.innerHTML, /<[^>]*\sonload\s*=/i);
assert.equal(injectionCard.iframe.attributes.get("title"), `Preview: ${previewPayload}`);
injectionCard.toggle.set(true);
assert.equal(
  injectionCard.iframe.attributes.get("src"),
  "http://monitor.example:8889/__preview__/%22%3E%3Csvg%20onload%3Dalert(1)%3E?controls=false&muted=true&autoplay=true&playsInline=true",
);

for (const base of ["http://media.example:8899", "https://media.example:9443/preview-proxy/"]) {
  const card = renderStreamCard({name: "camera/main", available: true}, base);
  card.toggle.set(true);
  assert.equal(card.iframe.attributes.get("src"),
    `${base.replace(/\/$/, "")}/__preview__/camera/main?controls=false&muted=true&autoplay=true&playsInline=true`);
}
for (const base of ["", "javascript:alert(1)", "https://user:secret@example.test", "https://example.test?token=secret"]) {
  const card = renderStreamCard({name: "camera", available: true}, base);
  card.toggle.set(true);
  assert.equal(card.iframe.attributes.has("src"), false);
}

// Forward-Ziele verwenden die vorhandenen OUT-Darstellungen ihres Protokolls.
const srtForward = renderForwardDestination({
  id: "fw-srt", pos: 0, type: "srt", state: "forwarding",
  connection_type: "srtConn", outboundBytes: 2048,
  created: "2026-10-29T10:00:00Z", bitrate_mbps: 3.5,
  transport_rtt_ms: 42.5, srt_latency_ms: 300,
  srt_health: {tx_mbps: 3.5, rtt_ms: 42.5},
  details: {msRTT: 42.5, msSendTsbPdDelay: 300, mbpsSendRate: 3.5, bytesSent: 2048},
});
assert.match(srtForward, /<span>SRT<\/span>/);
assert.match(srtForward, /TX/);
assert.match(srtForward, /3\.50/);
assert.match(srtForward, /RTT/);

const rtmpForward = renderForwardDestination({
  id: "fw-rtmp", pos: 1, type: "rtmp", state: "forwarding",
  connection_type: "rtmpConn", outboundBytes: 1048576, bitrate_mbps: 2,
  created: "2026-10-29T10:00:00Z", details: {outboundBytes: 1048576},
});
assert.match(rtmpForward, /TX/);
assert.match(rtmpForward, /2\.00/);
assert.match(rtmpForward, /1\.00\u00a0MB/);

// Statische Quellen zeigen Pull-Zustand und gefilterten Fehler im IN-Block.
const staticSource = renderStreamLeft({
  name: "pull",
  source: {
    type: "rtspSource", id: "", connection_type: "rtspSession",
    bitrate_mbps: 1.5,
    protocol_metrics: {family: "rtsp", gauges: {jitter_ms: 5.5}},
    details: {state: "error", remoteAddr: "192.0.2.20:554",
      last_error: '<img src=x onerror=alert(1)> connection refused'},
  },
});
assert.match(staticSource, /RTSP Pull/);
assert.match(staticSource, /Pull/);
assert.match(staticSource, />error</);
assert.match(staticSource, /Jitter/);
assert.match(staticSource, /connection refused/);
assert.doesNotMatch(staticSource, /<img\b/);

// Statusfelder: verfügbar seit, Konfigurationsregel, User-Agent und Sessionende.
{
  const availableTime = new Date(Date.now() - 5 * 60_000).toISOString();
  const expiresAt = new Date(Date.now() + 12 * 60_000 + 5_000).toISOString();
  const card = renderStreamCard({
    name: "cam/1", available: true, online: true,
    availableTime, onlineTime: availableTime, confName: "~^cam/.*$",
    source: {type: "rtmpConn", id: "p", details: {userAgent: '<b>OBS</b> 30', created: availableTime}},
    readers: [{type: "webRTCSession", id: "r",
      details: {userAgent: "Mozilla/5.0", expiresAt, remoteAddr: "192.0.2.1:1"}}],
    forwardDestinations: [],
  }, "http://127.0.0.1:8889").innerHTML;
  assert.match(card, /AKTIV seit 5\u00a0min\u00a0· 1\u00a0OUT/);
  assert.match(card, /title="verfügbar seit [^"]+ · online seit [^"]+"/);
  assert.match(card, /class="stream-rule"[^>]*>Regel ~\^cam\/\.\*\$</);
  assert.match(card, /Agent: &lt;b&gt;OBS&lt;\/b&gt; 30/);
  assert.match(card, /Agent: Mozilla\/5\.0/);
  assert.match(card, /Session endet: in 12\u00a0min/);
  assert.doesNotMatch(card, /<b>OBS/);

  const sameRule = renderStreamCard({
    name: "cam/2", available: false, confName: "cam/2", readers: [], forwardDestinations: [],
  }, "http://127.0.0.1:8889").innerHTML;
  assert.doesNotMatch(sameRule, /stream-rule/);
  assert.match(sameRule, /INAKTIV\u00a0· 0\u00a0OUT/);
}

// Hervorhebung vorhandener Störungszähler im Stream-Kopf.
{
  const {streamDiscards60s, isForwardAnomalous} = await import("../static/js/stream-card.js");
  const stream = {
    name: "cam", available: true, online: true,
    readers: [
      {type: "rtmpConn", window_metrics: {frame_discard: {"10s": 1, "60s": 4}}},
      {type: "webRTCSession", window_metrics: {protocol_counters: {"60s": {frame_discard: 2}}}},
      {type: "srtConn", window_metrics: {events: {"60s": {discarded_frames: 3}}}},
      {type: "rtspSession", window_metrics: {protocol_counters: {"60s": {discard: 0}}}},
    ],
    hls_muxer: {window_metrics: {protocol_counters: {"60s": {mux_discard: 1}}}},
    forwardDestinations: [
      {id: "a", type: "rtmp", state: "forwarding", bitrate_mbps: 2.5, transmission: {status: "sending"}},
      {id: "b", type: "srt", state: "error"},
      {id: "c", type: "rtmp", state: "forwarding", bitrate_mbps: 0},
    ],
  };
  assert.equal(streamDiscards60s(stream), 10);
  assert.equal(isForwardAnomalous(stream.forwardDestinations[0]), false);
  assert.equal(isForwardAnomalous(stream.forwardDestinations[1]), true);
  assert.equal(isForwardAnomalous(stream.forwardDestinations[2]), true);
  const html = renderStreamCard(stream, "http://127.0.0.1:8889").innerHTML;
  assert.match(html, /stream-badge-warn[^>]*>Discard 60s: 10</);
  assert.match(html, /class="stream-badge stream-badge-error" title="Zustand: error, forwarding"[^>]*>Forward auffällig: 2</);
  assert.doesNotMatch(html, /stream-badge-warn[^>]*>Forward auffällig/);
  assert.match(html, /forward-block forward-block-warn/);
  // LIVE-Tally nur für die Weiterleitung mit Übertragungsbeleg, im Kopf und im Block.
  assert.match(html, /class="stream-badge tally" title="Weiterleitung sendet: RTMP">LIVE · 1 Forward</);
  assert.equal((html.match(/<h3>Forward \d <span class="tally">LIVE<\/span><\/h3>/g) || []).length, 1);

  const quiet = renderStreamCard({name: "ruhig", available: true, online: true, readers: [],
    forwardDestinations: [{id: "a", state: "forwarding", bitrate_mbps: 1, transmission: {status: "sending"}}]}, "").innerHTML;
  assert.doesNotMatch(quiet, /stream-badge-warn/);
  assert.match(quiet, /LIVE · 1 Forward/);
  const noForward = renderStreamCard({name: "still", available: true, online: true, readers: [],
    forwardDestinations: []}, "").innerHTML;
  assert.doesNotMatch(noForward, /stream-badge|tally|LIVE/);
}

// LIVE genau bei transmission.status "sending" (#52): forwarding mit positiver
// Datenrate allein ist kein Beleg; Zustand und Datenrate bleiben sichtbar.
{
  const {isForwardSending} = await import("../static/js/stream-card.js");
  const forward = transmission => ({id: "a", type: "srt", connection_type: "srtConn", state: "forwarding",
    bitrate_mbps: 3.2, outboundBytes: 4096, details: {mbpsSendRate: 3.2},
    ...(transmission === undefined ? {} : {transmission})});
  const card = transmission => renderStreamCard({name: "fw", available: true, online: true,
    readers: [], forwardDestinations: [forward(transmission)]}, "").innerHTML;

  assert.equal(isForwardSending(forward({status: "sending", reason: "bytes_advanced"})), true);
  const sending = card({status: "sending", reason: "bytes_advanced"});
  assert.match(sending, /class="stream-badge tally" title="Weiterleitung sendet: SRT">LIVE · 1 Forward</);
  assert.match(sending, /<h3>Forward 1 <span class="tally">LIVE<\/span><\/h3>/);

  for (const transmission of [{status: "not_sending", reason: "bytes_stalled"},
    {status: "unknown", reason: "first_sample"}, {status: "unknown", reason: "sample_gap"},
    {status: "unknown", reason: "counter_reset"}, null, undefined, {}]) {
    assert.equal(isForwardSending(forward(transmission)), false);
    const html = card(transmission);
    assert.doesNotMatch(html, /tally|LIVE/);
    assert.match(html, /class="forward-state">·\u00a0forwarding</);
    assert.match(html, /3\.2/);
  }
}

// Aufnahmestatus von MediaMTX ab v1.22: REC nur bei recording === true.
{
  const card = recording => renderStreamCard({name: "cam", available: true, online: true,
    readers: [], forwardDestinations: [], ...(recording === undefined ? {} : {recording})}, "").innerHTML;
  assert.match(card(true), /class="stream-badge stream-badge-rec" title="MediaMTX meldet einen aktiven Recorder für diesen Pfad">REC</);
  for (const value of [false, undefined, "true", 1]) {
    assert.doesNotMatch(card(value), /stream-badge-rec|>REC</);
  }
}
