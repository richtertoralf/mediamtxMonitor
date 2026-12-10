/**
 * MediaMTX Monitor - Leiste „Was sendet“ unter dem Kopfband.
 *
 * Zeigt je Pfad mit nachweislich sendender Weiterleitung einen roten Eintrag
 * „LIVE · Pfad → SRT, RTMP“, damit sichtbar ist, was hinausgeht, ohne zu
 * scrollen. Nachweis ist allein `transmission.status` `sending` (wie das
 * LIVE-Kennzeichen der Karte). Die Leiste erscheint, sobald ein Pfad
 * Forward-Ziele hat, und bleibt bis zum Neuladen in Höhe und Lage gleich.
 * Bei veraltetem Stand zeigt sie kein LIVE. Ziel-URLs nennt sie nicht, nur den
 * Typ des Ziels.
 */

import {isForwardSending} from "./stream-card.js";

/** Paths with at least one sending forward, with the forwards' types. */
export function sendingEntries(streams) {
  return (Array.isArray(streams) ? streams : []).flatMap(stream => {
    const sending = (stream?.forwardDestinations || []).filter(isForwardSending);
    if (!sending.length) return [];
    return [{
      name: String(stream?.name ?? "—"),
      types: sending.map(destination => String(destination?.type || "forward").toUpperCase()),
    }];
  });
}

/** Whether any path has forward targets: from then on the bar is shown. */
export function hasForwardTargets(streams) {
  return (Array.isArray(streams) ? streams : [])
    .some(stream => (stream?.forwardDestinations?.length ?? 0) > 0);
}

function mutedText(className, text) {
  const span = document.createElement("span");
  span.className = className;
  span.textContent = text;
  return span;
}

const ENTRY_CLASS = "tally tally-entry";

/**
 * Hide entries from the end while the bar overflows; the rest is counted in
 * "… +N". The first entry always stays and is shortened with "…" if it does
 * not fit on its own. Without layout (no widths) nothing is hidden.
 */
function fitEntries(element, entries, more) {
  for (const entry of entries) {
    entry.hidden = false;
    entry.className = ENTRY_CLASS;
  }
  more.hidden = true;
  const overflowing = () => element.scrollWidth > element.clientWidth;
  let hiddenCount = 0;
  while (overflowing() && hiddenCount < entries.length - 1) {
    hiddenCount += 1;
    entries[entries.length - hiddenCount].hidden = true;
    more.textContent = `… +${hiddenCount}`;
    more.hidden = false;
  }
  if (overflowing()) entries[0].className = `${ENTRY_CLASS} tally-entry-cut`;
}

/**
 * Render the bar. `current` is false while the shown data is stale or the
 * browser has no connection: then no LIVE, only "Kein aktueller Nachweis".
 */
export function renderTallyBar(streams, current) {
  const element = document.getElementById("tally-bar");
  if (!element) return;
  if (element.hidden && !hasForwardTargets(streams)) return;
  element.hidden = false;

  const entries = current ? sendingEntries(streams) : [];
  const key = current ? JSON.stringify(entries) : "stale";
  if (element.dataset.key !== key) {
    element.dataset.key = key;
    element.textContent = "";
    if (!current) {
      element.appendChild(mutedText("tally-none", "Kein aktueller Nachweis"));
    } else if (!entries.length) {
      element.appendChild(mutedText("tally-none", "Keine Weiterleitung sendet"));
    } else {
      for (const {name, types} of entries) {
        const entry = document.createElement("span");
        entry.className = ENTRY_CLASS;
        entry.textContent = `LIVE · ${name} → ${types.join(", ")}`;
        entry.title = entry.textContent;
        element.appendChild(entry);
      }
      element.appendChild(mutedText("tally-more", ""));
    }
  }
  if (current && entries.length) {
    const children = [...element.children];
    fitEntries(element, children.slice(0, -1), children.at(-1));
  }
}
