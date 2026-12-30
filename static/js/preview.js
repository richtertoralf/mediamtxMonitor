/**
 * MediaMTX Monitor - Browser-Vorschau einer Streamkarte.
 *
 * Bestimmt die Adresse der Vorschau, setzt und entfernt die iframe-Quelle und
 * nennt Ursache und Abhilfe, wenn der Browser MediaMTX nicht erreicht. Was
 * danach in MediaMTX geschieht (Transcoder, Verbindungsaufbau), meldet dessen
 * eigene Wiedergabeseite im iframe.
 */

import {formatClock} from "./format-utils.js";

const PROBE_TIMEOUT_MS = 6000;
const PROBE_RETRY_MS = 15000;

function isLoopback(hostname) {
  return hostname === "localhost" || hostname === "[::1]" || /^127\./.test(hostname || "");
}

/** Return the base on the host the browser used for the dashboard, or null. */
function baseOnDashboardHost(base, location) {
  const hostname = location?.hostname;
  // Through a local tunnel "localhost" says nothing about the server.
  if (!hostname || isLoopback(hostname)) return null;
  try {
    const url = new URL(base);
    url.hostname = hostname;
    return url.href.replace(/\/$/, "");
  } catch {
    return null;
  }
}

/**
 * Return the preview base for this browser.
 *
 * A configured `webrtc_base_url` always applies as it is. Without one, the host
 * that just delivered the dashboard is known to be reachable; the server can
 * only guess one of its addresses.
 */
export function effectivePreviewBase(result, location = globalThis.window?.location) {
  const base = result?.webrtc_base_url || "";
  if (!base || result.webrtc_base_url_configured !== false) return base;
  return baseOnDashboardHost(base, location) || base;
}

function previewPageUrl(streamName, webrtcBaseUrl) {
  const encodedPath = String(streamName || "")
    .split("/")
    .map(segment => encodeURIComponent(segment))
    .join("/");
  let base;
  try {
    base = new URL(webrtcBaseUrl);
    if (!["http:", "https:"].includes(base.protocol) || base.username || base.password
        || base.search || base.hash) return null;
  } catch {
    return null;
  }
  return `${base.href.replace(/\/$/, "")}/__preview__/${encodedPath}`;
}

/**
 * Ask MediaMTX for the playback page only; this starts no transcoder.
 *
 * @returns {Promise<"ok"|"auth"|"unreachable">}
 */
async function probe(pageUrl) {
  const request = mode => fetch(`${pageUrl}/`, {
    mode, credentials: "omit", cache: "no-store", signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
  });
  try {
    return (await request("cors"))?.status === 401 ? "auth" : "ok";
  } catch (error) {
    if (error?.name === "TimeoutError") return "unreachable";
  }
  // A server that answers without permitting this origin is still reachable.
  try {
    await request("no-cors");
    return "ok";
  } catch {
    return "unreachable";
  }
}

async function checkAddress(card, session, configured) {
  session.checking = true;
  let state = await probe(session.pageUrl);
  let alternative = null;
  if (state === "unreachable" && configured) {
    const base = baseOnDashboardHost(session.base, globalThis.window?.location);
    if (base && base !== session.base
        && await probe(previewPageUrl(session.streamName, base)) !== "unreachable") {
      alternative = base;
    }
  }
  session.checking = false;
  session.checkedAt = Date.now();
  session.state = state;
  session.alternative = alternative;
  if (card.previewSession === session) updatePreview(card);
}

function mixedContent(base) {
  if (globalThis.window?.location?.protocol !== "https:") return false;
  const url = new URL(base);
  return url.protocol === "http:" && !isLoopback(url.hostname);
}

const SET_ADDRESS = "webrtc_base_url in der collector.yaml";
const RESTART = "danach mediamtx-api neu starten";

/** Return [cause, remedy] for the current state, or null while all is well. */
function previewFault(base, session, configured) {
  if (!session) {
    return [
      "Keine Vorschau-Adresse: WebRTC ist in MediaMTX abgeschaltet oder MediaMTX antwortet dem Monitor nicht.",
      "Abhilfe: „mediamtx-monitor --status“ auf dem Server zeigt den Grund.",
    ];
  }
  if (mixedContent(base)) {
    return [
      `Der Browser blockiert die Vorschau: Das Dashboard läuft über HTTPS, ${base} nicht.`,
      `Abhilfe: ${SET_ADDRESS} auf eine HTTPS-Adresse setzen, ${RESTART}.`,
    ];
  }
  if (session.state === "auth") {
    return [
      "MediaMTX verlangt für die Vorschau eine Anmeldung.",
      "Abhilfe ohne Anmeldung: Leserecht für „__preview__/…“ in der MediaMTX-Konfiguration erlauben.",
    ];
  }
  if (session.state !== "unreachable") return null;
  const url = new URL(base);
  const port = url.port || (url.protocol === "https:" ? "443" : "80");
  return [
    `Dieser Browser erreicht MediaMTX nicht unter ${base}.`,
    session.alternative
      ? `Unter ${session.alternative} antwortet es. Abhilfe: ${SET_ADDRESS} leeren oder auf diese Adresse setzen, ${RESTART}.`
      : `Abhilfe: TCP-Port ${port} für diesen Zugangsweg freigeben oder ${SET_ADDRESS} `
        + `auf eine erreichbare Adresse ${configured ? "ändern" : "setzen"}, ${RESTART}.`,
  ];
}

function showFault(card, fault) {
  const element = card.querySelector(".preview-fault");
  if (!element) return;
  element.hidden = !fault;
  element.textContent = fault ? fault.join("\n") : "";
}

/**
 * Apply the wanted preview source without restarting an unchanged session.
 *
 * Re-assigning an unchanged `src` reloads the iframe and therefore rebuilds the
 * WebRTC session, so the attribute is only written on an actual change.
 * Removing `src` closes this browser's WebRTC reader; MediaMTX stops the shared
 * transcoder itself once no reader is left (`runOnDemandCloseAfter`).
 *
 * The preview starts at once; the address check runs beside it and replaces the
 * frame only when the address cannot work. It repeats until it succeeds.
 */
export function updatePreview(card) {
  const preview = card?.querySelector(".preview-frame");
  if (!preview) return;
  const {stream, webrtcBaseUrl, lostSince, previewConfigured} = card.previewContext || {};
  const wanted = card.querySelector(".preview-toggle")?.checked === true;
  const lost = lostSince != null;
  const missing = lost || stream?.available === false;
  preview.setAttribute("title", `Preview: ${stream?.name || ""}`);
  // A pause sign instead of an empty or frozen frame; the preview restarts by
  // itself when the stream returns, because the ticked box stays on the card.
  const paused = card.querySelector(".preview-paused");
  if (paused) {
    paused.hidden = !(wanted && missing);
    paused.textContent = lost ? `Kein Stream seit ${formatClock(lostSince)}` : "Kein Stream";
  }
  const active = wanted && !missing;
  const pageUrl = active ? previewPageUrl(stream?.name, webrtcBaseUrl) : null;
  if (!pageUrl) {
    card.previewSession = null;
  } else if (card.previewSession?.pageUrl !== pageUrl) {
    card.previewSession = {pageUrl, base: webrtcBaseUrl, streamName: stream?.name, checkedAt: null};
  }
  const session = card.previewSession;
  const blocked = session != null && (session.state === "unreachable" || mixedContent(webrtcBaseUrl));
  const wantedSrc = session && !blocked
    ? `${pageUrl}?controls=false&muted=true&autoplay=true&playsInline=true`
    : null;
  const currentSrc = preview.getAttribute("src");
  if (!wantedSrc) {
    if (currentSrc !== null) preview.removeAttribute("src");
  } else if (currentSrc !== wantedSrc) {
    preview.setAttribute("src", wantedSrc);
  }
  showFault(card, active ? previewFault(webrtcBaseUrl, session, previewConfigured) : null);
  if (session && !session.checking && !mixedContent(webrtcBaseUrl)
      && (session.checkedAt === null
        || session.state === "unreachable" && Date.now() - session.checkedAt >= PROBE_RETRY_MS)) {
    void checkAddress(card, session, previewConfigured);
  }
}
