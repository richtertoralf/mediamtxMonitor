/**
 * MediaMTX Monitor - Kopfband des Dashboards.
 *
 * Links Anwendung und Monitor-Version (renderMonitorTitle), Mitte Host des
 * Monitors, Version des MediaMTX-Servers (mit dem Namen der Komponente
 * beschriftet) und Streamzahl, rechts Datenalter mit Uhrzeit der Erfassung.
 * Die Monitor-Version steht nur links; die Fußzeile trägt keine.
 * Zustand zuerst, dann das Alter: „Daten aktuell · 0.9 s“ (bis 3 s neutral mit
 * Punkt, bis 10 s bernstein), älter „Keine aktuellen Daten · seit … s“
 * (bernstein), unbekannt grau. Keine Zustandsfarbe für normale Werte. Erreicht der
 * Browser die Monitor-API nicht, steht dort statt des Datenalters die
 * Unterbrechung (kritisch, hohler Punkt); das sagt nichts über die Streams.
 * Auf schmalen Bildschirmen steht dort dann nur das Zustandswort
 * („Unterbrochen“, „API-Fehler · HTTP 503“), damit das Kopfband nicht umbricht.
 *
 * Bei einer Störung (Browser ohne Verbindung, Serverdaten veraltet) steht
 * zusätzlich unter dem Kopfband ein Störungsblock mit Grund, Zeitpunkt und
 * Handlung (renderFaultBlock). Er verschwindet erst mit frischen Daten.
 */

import {dataAgeStatusClass, formatClock, formatDataAge} from "./format-utils.js";

function item(label, value, title = null) {
  const wrapper = document.createElement("span");
  wrapper.className = "topbar-item";
  if (title) wrapper.title = title;
  const labelElement = document.createElement("span");
  labelElement.className = "topbar-label";
  labelElement.textContent = label;
  const valueElement = document.createElement("span");
  valueElement.textContent = value;
  wrapper.appendChild(labelElement);
  wrapper.appendChild(valueElement);
  return wrapper;
}

/** Host, MediaMTX-Version und Streamzahl in der Mitte des Kopfbands. */
export function renderTopBarContext(result = {}, activeStreamCount = 0) {
  const container = document.getElementById("topbar-ctx");
  if (!container) return;
  container.innerHTML = "";
  const info = result?.systeminfo || {};
  const serverIps = Array.isArray(info.server_ips)
    ? info.server_ips.filter(value => typeof value === "string" && value).slice(0, 3)
    : [];
  // Name and addresses of the monitor's own machine; the system overview below is for it too.
  container.appendChild(item("Host", `${info.host || "–"} · ${serverIps.join(" · ") || "–"}`,
    "Rechner, auf dem der Monitor läuft; bei einer Standardinstallation auch MediaMTX"));
  // MediaMTX reports its version with a leading "v" (e.g. "v1.21.3"); show it once.
  const rawVersion = typeof result?.mediamtx_version === "string" ? result.mediamtx_version.trim() : "";
  const version = rawVersion ? `v${rawVersion.replace(/^v/i, "")}` : "unbekannt";
  // Labelled with the component's name; the monitor's own version stands at the left.
  container.appendChild(item("MediaMTX", version, "Version des MediaMTX-Servers"));
  container.appendChild(item("Streams", `${activeStreamCount} aktiv`));
}

/**
 * Datenalter mit Uhrzeit der Erfassung rechts im Kopfband.
 *
 * `connectionError` ({since, status}) meldet fehlgeschlagene Abrufe des
 * Browsers seit `since` (Unix-Sekunden); die Uhrzeit bleibt die des zuletzt
 * empfangenen Stands.
 */
export function renderTopBarConnection(collectedAt, nowMs = Date.now(), connectionError = null) {
  const container = document.getElementById("topbar-conn");
  if (!container) return;
  const statusClass = connectionError ? "connection-lost" : dataAgeStatusClass(collectedAt, nowMs);
  const ageText = formatDataAge(collectedAt, nowMs);
  container.className = `topbar-conn ${statusClass}`;
  container.innerHTML = "";
  const text = document.createElement("span");
  text.className = "data-age";
  text.setAttribute("aria-live", "polite");
  if (connectionError) {
    const since = formatClock(connectionError.since);
    const sentence = connectionError.status
      ? `Monitor-API antwortet mit HTTP ${connectionError.status} seit ${since}`
      : `Verbindung zum Monitor unterbrochen seit ${since}`;
    // Narrow screens show only the state word (CSS); the fault block below and
    // the tooltip keep the full sentence. Hidden text is not read out.
    const long = document.createElement("span");
    long.className = "data-age-long";
    long.textContent = sentence;
    const short = document.createElement("span");
    short.className = "data-age-short";
    short.setAttribute("title", sentence);
    short.textContent = connectionError.status ? `API-Fehler · HTTP ${connectionError.status}` : "Unterbrochen";
    text.appendChild(long);
    text.appendChild(short);
  } else {
    text.textContent = ageText == null
      ? "Datenalter unbekannt"
      : statusClass === "data-age-stale"
        ? `Keine aktuellen Daten · seit ${ageText}`
        : `Daten aktuell · ${ageText}`;
  }
  const clock = document.createElement("span");
  clock.className = "topbar-clock";
  clock.setAttribute("title", "Erfassungszeit des angezeigten Stands");
  clock.textContent = formatClock(collectedAt);
  container.appendChild(text);
  container.appendChild(clock);
}

const STATUS_COMMAND = "mediamtx-monitor --status";

/**
 * Text des Störungsblocks oder null ohne Störung: Grund, seit wann, angezeigter
 * Stand und Handlung. `level` ist "error" (Browser erreicht keine Daten) oder
 * "warning" (Server liefert nur einen alten Stand). Der Text endet mit dem
 * Prüfbefehl `command`.
 */
export function faultMessage(collectedAt, nowMs = Date.now(), connectionError = null) {
  if (connectionError) {
    const since = formatClock(connectionError.since);
    const reason = connectionError.status
      ? `Monitor-API antwortet mit HTTP ${connectionError.status} seit ${since}.`
      : `Verbindung zum Monitor unterbrochen seit ${since}.`;
    const shown = formatClock(collectedAt) === "–" ? "" : ` Angezeigt wird der Stand von ${formatClock(collectedAt)}.`;
    const action = connectionError.status
      ? " Monitor-Dienst und Redis prüfen: "
      : " Netzwerk zum Monitor prüfen; auf dem Server: ";
    return {level: "error", text: `${reason}${shown}${action}${STATUS_COMMAND}`, command: STATUS_COMMAND};
  }
  const status = dataAgeStatusClass(collectedAt, nowMs);
  if (status === "data-age-stale") {
    return {level: "warning", text: `Keine aktuellen Daten seit ${formatClock(collectedAt)}. `
      + `Erfassungsdienst prüfen: ${STATUS_COMMAND}`, command: STATUS_COMMAND};
  }
  if (status === "data-age-unknown") {
    return {level: "warning", text: `Keine aktuellen Daten. Erfassungsdienst prüfen: ${STATUS_COMMAND}`,
      command: STATUS_COMMAND};
  }
  return null;
}

/** Störungsblock unter dem Kopfband; ohne Störung verborgen. Der Befehl bricht nicht um. */
export function renderFaultBlock(collectedAt, nowMs = Date.now(), connectionError = null) {
  const element = document.getElementById("fault");
  if (!element) return;
  const message = faultMessage(collectedAt, nowMs, connectionError);
  element.hidden = message == null;
  element.className = message ? `fault-block fault-${message.level}` : "fault-block";
  const text = message?.text ?? "";
  // Unveränderter Text wird nicht neu gesetzt, damit Screenreader nicht wiederholen.
  if (element.dataset.text === text) return;
  element.dataset.text = text;
  element.textContent = message ? text.slice(0, text.length - message.command.length) : "";
  if (message) {
    const command = document.createElement("code");
    command.textContent = message.command;
    element.appendChild(command);
  }
}
