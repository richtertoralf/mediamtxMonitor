/**
 * 🖥️ systeminfo.js – Rendert Systeminformationen im Dashboard
 *
 * Dieses Modul erzeugt die Systemübersicht als Schlüssel/Wert-Raster: die
 * Beschriftung in einer schmalen Spalte, der Wert direkt daneben; bis zu vier
 * Spalten je nach Breite. Reihenfolge: CPU (Auslastung, Steal, CPU-Druck),
 * Load, RAM, Swap, Festplatte, Netzwerk, Temperatur, aktive Vorschauen; die
 * Werte je Kern stehen als volle Zeile am Ende. Darunter verständliche Hinweise
 * auf CPU-Sättigung oder Host-Engpässe.
 * Host, Adressen und Datenalter stehen im Kopfband (topbar.js).
 *
 * Autor: snowgames.live
 * Lizenz: MIT
 */

const CPU_HINTS = {
  saturation: "Alle Kerne ausgelastet: CPU-Sättigung, Prozesse warten auf Rechenzeit.",
  steal: "Hohe Steal-Zeit: Der Host gibt dieser VM CPU-Zeit nicht (Host-Engpass).",
  pressure: "Hoher CPU-Druck (PSI): Prozesse warten spürbar auf einen freien Kern.",
};

function keyValue(label, value, className = "", valueClassName = "") {
  const item = document.createElement("div");
  item.className = className ? `kv ${className}` : "kv";
  const dt = document.createElement("dt");
  dt.textContent = label;
  const dd = document.createElement("dd");
  dd.textContent = value;
  if (valueClassName) dd.className = valueClassName;
  item.appendChild(dt);
  item.appendChild(dd);
  return item;
}

export function renderSystemInfo(systeminfo = {}, previewPathCount = null) {
  const container = document.getElementById("systeminfo");
  container.innerHTML = ""; // vorherigen Inhalt löschen
  const info = systeminfo || {};

  const section = document.createElement("section");
  section.className = "systeminfo";
  const grid = document.createElement("dl");
  grid.className = "kv-grid";

  const cpu = info.cpu || {};
  const cores = Array.isArray(cpu.per_core) ? cpu.per_core : [];
  const pressure = cpu.pressure;
  const entries = [
    ["CPU-Auslastung", formatPercent(info.cpu_percent)
      + (cpu.logical_cores ? ` von ${cpu.logical_cores} vCPU` : "")],
    ["Steal / I/O-Wait", cpu.steal_percent == null
      ? "–"
      : `${formatPercent(cpu.steal_percent)} / ${formatPercent(cpu.iowait_percent)}`],
    // Line break only after "·"; formatPercent already keeps "%" with its number.
    ["CPU-Druck (PSI)", pressure
      ? `10s\u00a0${formatPercent(pressure.some_avg10)}\u00a0· 60s\u00a0${formatPercent(pressure.some_avg60)}`
      : "nicht verfügbar"],
    ["Load Average", info.loadavg?.map(n => n.toFixed(2)).join(" / ") ?? "–"],
    ["RAM (genutzt)", formatBytes(info.memory?.used) + " / " + formatBytes(info.memory?.total)],
    ["Swap", formatBytes(info.swap?.used) + " / " + formatBytes(info.swap?.total)],
    ["Festplatte", formatBytes(info.disk?.used) + " / " + formatBytes(info.disk?.total)],
    ["Netzwerk RX", formatMbit(info.net_mbit_rx)],
    ["Netzwerk TX", formatMbit(info.net_mbit_tx)],
    ["Temperatur", (info.temperature_celsius ?? "–") + " °C"],
    ["Vorschau-Transcoder", typeof previewPathCount === "number" ? String(previewPathCount) : "–"],
  ];
  for (const [label, value] of entries) grid.appendChild(keyValue(label, value));

  // Per-core values as a full row; line breaks only between values
  // (no-break space before each separator).
  grid.appendChild(keyValue("Je Kern", cores.length
    ? cores.map(core => formatNumber(core.busy, 0)).join("\u00a0· ") + "\u00a0%"
    : "–", "kv-wide", "per-core"));

  section.appendChild(grid);
  for (const hint of Array.isArray(cpu.hints) ? cpu.hints : []) {
    if (!CPU_HINTS[hint]) continue;
    const note = document.createElement("p");
    note.className = "system-hint";
    note.textContent = `Hinweis: ${CPU_HINTS[hint]}`;
    section.appendChild(note);
  }
  container.appendChild(section);
}

// 📐 Formatierungsfunktionen

function formatMbit(val) {
  return (typeof val === "number" && !isNaN(val)) ? val.toFixed(2) + " Mbit/s" : "–";
}

function formatBytes(bytes) {
  if (!bytes || isNaN(bytes)) return "–";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (bytes >= 1024 && i < units.length - 1) {
    bytes /= 1024;
    i++;
  }
  return bytes.toFixed(1) + " " + units[i];
}

function formatNumber(val, digits) {
  return (typeof val === "number" && !isNaN(val)) ? val.toFixed(digits) : "–";
}

function formatPercent(val) {
  return (typeof val === "number" && !isNaN(val)) ? val.toFixed(1) + " %" : "–";
}
