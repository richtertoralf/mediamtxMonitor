/**
 * MediaMTX Monitor - Hauptablauf des Dashboards.
 *
 * Fragt `/api/streams` im konfigurierten Intervall ab, rendert die Karten und
 * unterscheidet drei Zustände, die alle den letzten Stand sichtbar lassen:
 * - Stream weg: Die Karte bleibt mit „KEIN STREAM seit“ stehen, bis der Stream
 *   zurückkehrt, der Betrachter sie ausblendet oder sie die eingestellte Zeit
 *   (`inactive_card_timeout_seconds`, 0 = unbegrenzt) ohne Stream war. Diese
 *   Zeit zählt ab dem ersten frischen Stand ohne den Stream, gemessen an der
 *   Erfassungszeit des Collectors; ausgeblendet wird nur bei einem frischen
 *   Stand, der den Stream weiterhin nicht zeigt.
 * - Serverdaten veraltet: Der Collector liefert keinen frischen Snapshot.
 * - Browser ohne Verbindung: Der Abruf der Monitor-API scheitert.
 * In den beiden letzten Fällen sind die Karten als veraltet gekennzeichnet und
 * zeigen kein LIVE, auch nicht in der Leiste „Was sendet“. Abrufe überlappen
 * nicht; der nächste startet erst nach dem vorigen.
 */

import {fetchStreamsFromApi} from "./api.js";
import {dataAgeStatusClass} from "./format-utils.js";
import {effectivePreviewBase} from "./preview.js";
import {
  isStreamActive,
  recordSnapshotTelemetry,
  renderMonitorTitle,
  renderStreamCard,
  updateStreamCard,
} from "./renderer.js";
import {renderSystemInfo} from "./systeminfo.js";
import {renderTallyBar} from "./tally-bar.js";
import {initModeToggle} from "./theme.js";
import {renderFaultBlock, renderTopBarConnection, renderTopBarContext} from "./topbar.js";

initModeToggle(document.getElementById("mode-toggle"));

const container = document.getElementById("streams");
const noStreams = document.getElementById("no-streams");
const pageTitle = document.getElementById("page-title");
const streamCards = new Map(); // Name → Karte
const lostSince = new Map(); // Name → collected_at des ersten Snapshots ohne laufenden Stream
const inactiveSince = new Map(); // Name → collected_at des ersten frischen Snapshots ohne ihn

const DEFAULT_INACTIVE_CARD_TIMEOUT_SECONDS = 360;

let refreshIntervalMs = 1000;
let lastResult = null;
let connectionError = null; // {since, status} seit dem ersten fehlgeschlagenen Abruf

/** Configured seconds until a card without its stream disappears; 0 keeps it. */
function inactiveCardTimeoutSeconds(value) {
  return typeof value === "number" && Number.isFinite(value) && value >= 0
    ? value : DEFAULT_INACTIVE_CARD_TIMEOUT_SECONDS;
}

/** Remove a card from the dashboard only; a returning stream gets a new one. */
function removeCard(name) {
  streamCards.get(name)?.remove();
  streamCards.delete(name);
  lostSince.delete(name);
  inactiveSince.delete(name);
}

function showStaleState(stale) {
  container.classList.toggle("streams-stale", stale);
  noStreams.textContent = stale ? "Keine aktuellen Streamdaten." : "Keine Streams aktiv.";
  noStreams.style.display = streamCards.size === 0 ? "block" : "none";
}

function renderConnectionError(error) {
  connectionError = {since: connectionError?.since ?? Date.now() / 1000, status: error?.status ?? null};
  console.error("Abruf der Monitor-API fehlgeschlagen:", error);
  renderTopBarConnection(lastResult?.collected_at, Date.now(), connectionError);
  renderFaultBlock(lastResult?.collected_at, Date.now(), connectionError);
  renderTallyBar(lastResult?.streams, false);
  showStaleState(true);
}

function renderResult(result) {
  connectionError = null;
  lastResult = result;
  renderMonitorTitle(pageTitle, result.monitor_version);
  refreshIntervalMs = result.streamlist_refresh_ms ?? 1000;

  const streams = Array.isArray(result.streams) ? result.streams : [];
  recordSnapshotTelemetry(streams, result.collected_at);
  // MediaMTX lists configured but inactive paths; only running streams get a card.
  const activeStreams = streams.filter(isStreamActive);
  renderTopBarContext(result, activeStreams.length);
  renderTopBarConnection(result.collected_at);
  renderFaultBlock(result.collected_at);
  const age = dataAgeStatusClass(result.collected_at);
  const stale = age === "data-age-stale" || age === "data-age-unknown";
  renderTallyBar(streams, !stale);
  renderSystemInfo(result.systeminfo || {}, result.preview_path_count);

  const previewBase = effectivePreviewBase(result);
  const previewConfigured = result.webrtc_base_url_configured !== false;
  const seen = new Set();
  for (const stream of activeStreams) {
    seen.add(stream.name);
    lostSince.delete(stream.name);
    inactiveSince.delete(stream.name);
    const card = streamCards.get(stream.name);
    if (card) {
      updateStreamCard(card, stream, previewBase, {previewConfigured});
    } else {
      const newCard = renderStreamCard(stream, previewBase, {previewConfigured});
      newCard.dataset.stream = stream.name;
      container.appendChild(newCard);
      streamCards.set(stream.name, newCard);
    }
  }

  // A stream that stopped keeps its card with what MediaMTX reports now: the
  // inactive path, or no path at all. Only fresh snapshots confirm the loss
  // for the timeout; a stale snapshot neither starts nor ends it.
  const timeoutSeconds = inactiveCardTimeoutSeconds(result.inactive_card_timeout_seconds);
  const byName = new Map(streams.map(stream => [stream.name, stream]));
  for (const [name, card] of streamCards) {
    if (seen.has(name)) continue;
    if (!lostSince.has(name)) lostSince.set(name, result.collected_at ?? Date.now() / 1000);
    if (!stale) {
      if (!inactiveSince.has(name)) inactiveSince.set(name, result.collected_at);
      if (timeoutSeconds > 0 && result.collected_at - inactiveSince.get(name) >= timeoutSeconds) {
        removeCard(name);
        continue;
      }
    }
    const current = byName.get(name) || {name, available: false, online: false};
    updateStreamCard(card, current, previewBase, {previewConfigured, lostSince: lostSince.get(name)});
  }

  showStaleState(stale);
}

async function refresh() {
  try {
    let result;
    try {
      result = await fetchStreamsFromApi();
    } catch (error) {
      renderConnectionError(error);
      return;
    }
    renderResult(result);
  } finally {
    setTimeout(refresh, refreshIntervalMs);
  }
}

container.addEventListener("click", event => {
  const card = event.target.closest?.(".stream-dismiss")?.closest(".stream-card");
  const name = card?.dataset.stream;
  if (name == null) return;
  removeCard(name);
  showStaleState(container.classList.contains("streams-stale"));
});

refresh();
