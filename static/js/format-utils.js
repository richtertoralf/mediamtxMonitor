/**
 * MediaMTX Monitor - Shared formatting utilities.
 *
 * Provides side-effect-free value formatting and safe HTML string handling.
 */

export function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, character => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

export function optionalNumber(value) {
  if (value == null || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function firstAvailable(...values) {
  return values.find(value => value !== null && value !== undefined) ?? null;
}

export function formatNumber(value, digits) {
  const number = optionalNumber(value);
  return number == null ? null : number.toFixed(digits);
}

export function formatCount(value) {
  const number = optionalNumber(value);
  return number == null ? null : `${number}`;
}

// Number and unit are joined by a no-break space so a line never separates them.

export function formatBytes(bytes) {
  let value = optionalNumber(bytes);
  if (value == null) return null;
  const units = ["B", "KB", "MB", "GB", "TB"];
  let unitIndex = 0;
  while (Math.abs(value) >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex++;
  }
  return `${value.toFixed(unitIndex === 0 ? 0 : 2)}\u00a0${units[unitIndex]}`;
}

export function formatConnectionAge(created, nowMs = Date.now()) {
  if (!created) return null;
  const createdAt = Date.parse(created);
  if (!Number.isFinite(createdAt)) return null;
  const seconds = Math.max(0, Math.floor((nowMs - createdAt) / 1000));
  if (seconds < 60) return `${seconds}\u00a0s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}\u00a0min`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}\u00a0h`;
  return `${Math.floor(seconds / 86400)}\u00a0d`;
}

export function formatRelativeTime(value, nowMs = Date.now()) {
  if (!value) return null;
  const timestamp = Date.parse(value);
  const currentTime = optionalNumber(nowMs);
  if (!Number.isFinite(timestamp) || currentTime == null) return null;
  const seconds = Math.max(0, Math.floor((currentTime - timestamp) / 1000));
  if (seconds < 60) return `vor ${seconds}\u00a0s`;
  if (seconds < 3600) return `vor ${Math.floor(seconds / 60)}\u00a0min`;
  if (seconds < 86400) return `vor ${Math.floor(seconds / 3600)}\u00a0h`;
  return `vor ${Math.floor(seconds / 86400)}\u00a0d`;
}

/** Format a future native timestamp, for example a session expiry. */
export function formatUntil(value, nowMs = Date.now()) {
  if (!value) return null;
  const timestamp = Date.parse(value);
  const currentTime = optionalNumber(nowMs);
  if (!Number.isFinite(timestamp) || currentTime == null) return null;
  const seconds = Math.floor((timestamp - currentTime) / 1000);
  if (seconds <= 0) return "abgelaufen";
  if (seconds < 60) return `in ${seconds}\u00a0s`;
  if (seconds < 3600) return `in ${Math.floor(seconds / 60)}\u00a0min`;
  if (seconds < 86400) return `in ${Math.floor(seconds / 3600)}\u00a0h`;
  return `in ${Math.floor(seconds / 86400)}\u00a0d`;
}

/** Local clock time (HH:MM:SS) of a Unix timestamp in seconds, "–" if unknown. */
export function formatClock(seconds) {
  const timestamp = optionalNumber(seconds);
  if (timestamp == null) return "–";
  return new Date(timestamp * 1000).toLocaleTimeString("de-DE", {hour12: false});
}

export function formatDataAge(collectedAt, nowMs = Date.now()) {
  const timestamp = optionalNumber(collectedAt);
  const currentTime = optionalNumber(nowMs);
  if (timestamp == null || currentTime == null) return null;
  const ageSeconds = Math.max(0, currentTime / 1000 - timestamp);
  return `${ageSeconds.toFixed(1)}\u00a0s`;
}

/**
 * 10-s/60-s window pair, e.g. "10s 0 · 60s 3". Non-breaking spaces keep each
 * part together; a line may break only after "·".
 */
export function formatWindowPair(recent, minute) {
  return `10s\u00a0${recent ?? "—"}\u00a0· 60s\u00a0${minute ?? "—"}`;
}

export function dataAgeStatusClass(collectedAt, nowMs = Date.now()) {
  const timestamp = optionalNumber(collectedAt);
  const currentTime = optionalNumber(nowMs);
  if (timestamp == null || currentTime == null) return "data-age-unknown";
  const ageSeconds = Math.max(0, currentTime / 1000 - timestamp);
  if (ageSeconds < 3) return "data-age-fresh";
  if (ageSeconds <= 10) return "data-age-warning";
  return "data-age-stale";
}
