import assert from "node:assert/strict";

// Leiste „Was sendet“ (#70): je Pfad mit sendender Weiterleitung ein LIVE-Eintrag,
// sichtbar ab dem ersten Forward-Ziel, ohne LIVE bei veraltetem Stand, Überlauf „… +N“.

class FakeElement {
  constructor(tagName = "div") {
    this.tagName = tagName;
    this.children = [];
    this.className = "";
    this.text = "";
    this.hidden = false;
    this.dataset = {};
    this.width = 0; // gerenderte Breite eines Eintrags
    this.clientWidth = undefined; // ohne Layout: undefined
  }

  // Wie im Browser ersetzt gesetzter Text die Kindelemente.
  set textContent(value) {
    this.text = value;
    this.children = [];
  }

  get textContent() {
    return this.text + this.children.map(child => child.textContent).join("");
  }

  appendChild(child) {
    this.children.push(child);
    return child;
  }

  // Breite aller sichtbaren Kinder; nur gesetzt, wenn der Test ein Layout vorgibt.
  get scrollWidth() {
    if (this.clientWidth === undefined) return undefined;
    return this.children.filter(child => !child.hidden).reduce((sum, child) => sum + child.width, 0);
  }
}

const bar = new FakeElement();
bar.hidden = true;
globalThis.document = {
  createElement: tagName => new FakeElement(tagName),
  getElementById: id => (id === "tally-bar" ? bar : null),
};

const {hasForwardTargets, renderTallyBar, sendingEntries} = await import("../static/js/tally-bar.js");

const sending = type => ({id: `${type}-1`, type, state: "forwarding", transmission: {status: "sending"}});
const idle = type => ({id: `${type}-2`, type, state: "idle", transmission: {status: "not_sending"}});
const stream = (name, forwardDestinations = []) => ({name, available: true, online: true, forwardDestinations});
const texts = () => bar.children.filter(child => !child.hidden).map(child => [child.className, child.textContent]);

// Nachweis ist allein transmission.status "sending"; Ziele nur mit ihrem Typ.
assert.deepEqual(sendingEntries([
  stream("srtcam", [sending("srt"), sending("rtmp"), idle("rtsp"), {type: "srt", transmission: {status: "unknown"}}]),
  stream("rtmpcam", [idle("srt")]),
  stream("cam/b"),
  stream("whipcam", [sending("webRTC")]),
]), [
  {name: "srtcam", types: ["SRT", "RTMP"]},
  {name: "whipcam", types: ["WEBRTC"]},
]);
assert.deepEqual(sendingEntries(null), []);
assert.equal(hasForwardTargets([stream("a"), stream("b", [idle("srt")])]), true);
assert.equal(hasForwardTargets([stream("a")]), false);
assert.equal(hasForwardTargets(undefined), false);

// Ohne Forward-Ziele bleibt die Leiste verborgen, auch bei veraltetem Stand.
renderTallyBar([stream("cam")], true);
assert.equal(bar.hidden, true);
renderTallyBar([stream("cam")], false);
assert.equal(bar.hidden, true);
assert.deepEqual(bar.children, []);

// Forward-Ziele ohne Übertragung: Leiste erscheint gedämpft.
renderTallyBar([stream("srtcam", [idle("srt")])], true);
assert.equal(bar.hidden, false);
assert.deepEqual(texts(), [["tally-none", "Keine Weiterleitung sendet"]]);

// Sendende Weiterleitungen: ein roter Eintrag je Pfad, Pfadname als Text.
const live = [stream("srtcam", [sending("srt"), sending("rtmp")]), stream("<b>x</b>", [sending("srt")])];
renderTallyBar(live, true);
assert.deepEqual(texts(), [
  ["tally tally-entry", "LIVE · srtcam → SRT, RTMP"],
  ["tally tally-entry", "LIVE · <b>x</b> → SRT"],
]);
// The full text is also the tooltip, for a shortened first entry.
assert.equal(bar.children[0].title, "LIVE · srtcam → SRT, RTMP");
// The overflow marker exists but stays hidden while everything fits.
assert.equal(bar.children.at(-1).className, "tally-more");
assert.equal(bar.children.at(-1).hidden, true);

// Unveränderte Einträge werden nicht neu aufgebaut.
const firstEntry = bar.children[0];
renderTallyBar(live, true);
assert.equal(bar.children[0], firstEntry);

// Veralteter Stand oder keine Verbindung: kein LIVE, gedämpft „Kein aktueller Nachweis“.
renderTallyBar(live, false);
assert.equal(bar.hidden, false);
assert.deepEqual(texts(), [["tally-none", "Kein aktueller Nachweis"]]);

// Einmal sichtbar, bleibt die Leiste bis zum Neuladen, auch ohne Forward-Ziele.
renderTallyBar([stream("cam")], true);
assert.equal(bar.hidden, false);
assert.deepEqual(texts(), [["tally-none", "Keine Weiterleitung sendet"]]);
renderTallyBar([], false);
assert.deepEqual(texts(), [["tally-none", "Kein aktueller Nachweis"]]);

// Überlauf: Einträge vom Ende her ausblenden, Rest als „… +N“.
const many = ["a", "b", "c", "d", "e"].map(name => stream(name, [sending("srt")]));
renderTallyBar(many, true);
for (const child of bar.children) child.width = child.className === "tally-more" ? 30 : 100;
bar.clientWidth = 330;
renderTallyBar(many, true);
assert.deepEqual(texts(), [
  ["tally tally-entry", "LIVE · a → SRT"],
  ["tally tally-entry", "LIVE · b → SRT"],
  ["tally tally-entry", "LIVE · c → SRT"],
  ["tally-more", "… +2"],
]);
// Wider again: all entries return.
bar.clientWidth = 600;
renderTallyBar(many, true);
assert.equal(texts().length, 5);
assert.equal(bar.children.at(-1).hidden, true);
// Too narrow for a single entry: the first stays, shortened with "…", the rest is counted.
bar.clientWidth = 50;
renderTallyBar(many, true);
assert.deepEqual(texts(), [["tally tally-entry tally-entry-cut", "LIVE · a → SRT"], ["tally-more", "… +4"]]);
// Wider again: no longer shortened.
bar.clientWidth = 600;
renderTallyBar(many, true);
assert.equal(bar.children[0].className, "tally tally-entry");
assert.equal(texts().length, 5);

// A single entry that does not fit is shortened, no "… +N".
const single = [stream("a-very-long-path-name", [sending("srt")])];
renderTallyBar(single, true);
bar.children[0].width = 400;
bar.clientWidth = 300;
renderTallyBar(single, true);
assert.deepEqual(texts(), [["tally tally-entry tally-entry-cut", "LIVE · a-very-long-path-name → SRT"]]);
