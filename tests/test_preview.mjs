/**
 * Vorschau im Dashboard (#107): Adresse für diesen Browser, Prüfung der
 * Erreichbarkeit, Ursache und Abhilfe statt eines leeren Rahmens.
 */

import assert from "node:assert/strict";

import {effectivePreviewBase, updatePreview} from "../static/js/preview.js";

const at = (hostname, protocol = "http:") => ({hostname, protocol});
const derived = {webrtc_base_url: "http://192.0.2.10:8889", webrtc_base_url_configured: false};

// Ohne eingestellte Adresse gilt der Host, über den der Browser hereinkam.
assert.equal(effectivePreviewBase(derived, at("198.51.100.7")), "http://198.51.100.7:8889");
assert.equal(effectivePreviewBase(derived, at("monitor.example")), "http://monitor.example:8889");
assert.equal(effectivePreviewBase(derived, at("[2001:db8::7]")), "http://[2001:db8::7]:8889");
assert.equal(
  effectivePreviewBase({...derived, webrtc_base_url: "https://192.0.2.10:9443"}, at("monitor.example")),
  "https://monitor.example:9443",
);
// Ein lokaler Tunnel sagt nichts über den Server; dann bleibt dessen Adresse.
for (const host of ["localhost", "127.0.0.1", "[::1]", ""]) {
  assert.equal(effectivePreviewBase(derived, at(host)), "http://192.0.2.10:8889");
}
// Eine eingestellte Adresse gilt immer unverändert, auch bei älterer API ohne das Feld.
for (const configured of [true, undefined]) {
  assert.equal(
    effectivePreviewBase(
      {webrtc_base_url: "https://media.example/webrtc", webrtc_base_url_configured: configured},
      at("198.51.100.7"),
    ),
    "https://media.example/webrtc",
  );
}
assert.equal(effectivePreviewBase({webrtc_base_url: "", webrtc_base_url_configured: false}, at("a.example")), "");
assert.equal(effectivePreviewBase({webrtc_base_url: null}, at("a.example")), "");

function fakeCard(base, {configured = true, stream = {name: "cam/a", available: true}} = {}) {
  const attributes = new Map();
  const parts = {
    ".preview-frame": {
      getAttribute: name => attributes.get(name) ?? null,
      setAttribute: (name, value) => attributes.set(name, value),
      removeAttribute: name => attributes.delete(name),
    },
    ".preview-toggle": {checked: true},
    ".preview-paused": {hidden: true, textContent: ""},
    ".preview-fault": {hidden: true, textContent: ""},
  };
  return {
    querySelector: selector => parts[selector] ?? null,
    previewContext: {stream, webrtcBaseUrl: base, lostSince: null, previewConfigured: configured},
    src: () => attributes.get("src") ?? null,
    fault: () => (parts[".preview-fault"].hidden ? null : parts[".preview-fault"].textContent),
    toggle: parts[".preview-toggle"],
  };
}

const settle = async () => { for (let i = 0; i < 12; i++) await new Promise(setImmediate); };
const realNow = Date.now;
let clock = 1_000_000;
Date.now = () => clock;
let requests = [];
/** `answers` maps an address to a status, "timeout", "refused" or "no-cors". */
function network(answers) {
  requests = [];
  globalThis.fetch = async (url, options) => {
    requests.push({url, ...options});
    const answer = answers[new URL(url).origin];
    if (answer === "timeout") throw Object.assign(new Error("timeout"), {name: "TimeoutError"});
    if (answer === "refused" || (answer === "no-cors" && options.mode === "cors")) {
      throw new TypeError("Failed to fetch");
    }
    return {status: typeof answer === "number" ? answer : 0};
  };
}
async function start(card) {
  updatePreview(card);
  await settle();
  return card;
}

globalThis.window = {location: at("198.51.100.7")};
const A = "http://192.0.2.10:8889";
const B = "http://198.51.100.7:8889";
const SRC = `${A}/__preview__/cam/a?controls=false&muted=true&autoplay=true&playsInline=true`;

// Erreichbar: Der Rahmen startet sofort, die Prüfung läuft genau einmal daneben.
network({[A]: 200});
let card = fakeCard(A);
updatePreview(card);
assert.equal(card.src(), SRC, "kein Warten auf die Prüfung");
await settle();
for (let i = 0; i < 3; i++) { clock += 60_000; await start(card); }
assert.equal(card.src(), SRC);
assert.equal(card.fault(), null);
assert.equal(requests.length, 1);
assert.equal(requests[0].url, `${A}/__preview__/cam/a/`, "nur die Seite, kein Verbindungsaufbau");
assert.equal(requests[0].credentials, "omit");

// Ohne Häkchen gibt es weder Anfrage noch Meldung.
network({[A]: "timeout"});
card = fakeCard(A);
card.toggle.checked = false;
await start(card);
assert.equal(requests.length, 0);
assert.equal(card.fault(), null);

// Eingestellte Adresse nicht erreichbar, der Host des Dashboards schon.
network({[A]: "timeout", [B]: 200});
card = await start(fakeCard(A));
assert.equal(card.src(), null, "kein leerer Rahmen");
assert.match(card.fault(), /erreicht MediaMTX nicht unter http:\/\/192\.0\.2\.10:8889\./);
assert.match(card.fault(), /Unter http:\/\/198\.51\.100\.7:8889 antwortet es\. Abhilfe: webrtc_base_url .* leeren/);
assert.deepEqual(requests.map(request => new URL(request.url).origin), [A, B]);

// Keine der beiden: Port freigeben oder Adresse ändern; ein falscher Rat entfällt.
network({[A]: "timeout", [B]: "refused"});
card = await start(fakeCard(A));
assert.match(card.fault(), /Abhilfe: TCP-Port 8889 .* freigeben oder webrtc_base_url .* ändern/);
assert.doesNotMatch(card.fault(), /antwortet es/);

// Abgeleitete Adresse: nur eine Prüfung, Hinweis auf das Setzen der Adresse.
network({[B]: "refused"});
card = await start(fakeCard(B, {configured: false}));
assert.match(card.fault(), /webrtc_base_url .* setzen/);
assert.ok(requests.every(request => new URL(request.url).origin === B));

// Die Prüfung wiederholt sich und startet die Vorschau von selbst wieder.
network({[B]: 200});
clock += 14_000;
await start(card);
assert.equal(requests.length, 0);
clock += 1_000;
await start(card);
assert.equal(card.fault(), null);
assert.match(card.src(), /^http:\/\/198\.51\.100\.7:8889\/__preview__\/cam\/a\?/);

// Antwortet MediaMTX nur ohne CORS-Freigabe, funktioniert der Rahmen trotzdem.
network({[A]: "no-cors"});
card = await start(fakeCard(A));
assert.equal(card.fault(), null);
assert.equal(card.src(), SRC);

// Anmeldung verlangt: Ursache nennen, den Rahmen für die Anmeldung behalten.
network({[A]: 401});
card = await start(fakeCard(A));
assert.match(card.fault(), /verlangt für die Vorschau eine Anmeldung/);
assert.equal(card.src(), SRC);

// Keine Adresse bekannt.
network({});
card = await start(fakeCard(""));
assert.match(card.fault(), /Keine Vorschau-Adresse/);
assert.equal(card.src(), null);
assert.equal(requests.length, 0);

// HTTPS-Dashboard mit HTTP-Vorschau: Der Browser blockiert, eine Prüfung hilft nicht.
globalThis.window = {location: at("monitor.example", "https:")};
card = await start(fakeCard(A));
assert.match(card.fault(), /blockiert die Vorschau: Das Dashboard läuft über HTTPS/);
assert.equal(card.src(), null);
assert.equal(requests.length, 0);
network({"https://media.example": 200});
card = await start(fakeCard("https://media.example"));
assert.equal(card.fault(), null);
globalThis.window = {location: at("198.51.100.7")};

// Ein überholtes Ergebnis einer abgewählten Vorschau ändert nichts mehr.
network({[A]: "timeout", [B]: "timeout"});
card = fakeCard(A);
updatePreview(card);
card.toggle.checked = false;
updatePreview(card);
await settle();
assert.equal(card.fault(), null);
assert.equal(card.src(), null);

// Stream weg: Pausezeichen, keine Fehlermeldung.
card = await start(fakeCard(A, {stream: {name: "cam/a", available: false}}));
assert.equal(card.fault(), null);
assert.equal(card.querySelector(".preview-paused").hidden, false);

Date.now = realNow;
