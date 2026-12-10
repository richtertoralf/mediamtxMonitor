/**
 * MediaMTX Monitor - Abruf der Streamdaten von der Monitor-API.
 *
 * `fetchStreamsFromApi` liefert die Antwort von `/api/streams` oder wirft einen
 * `MonitorApiError`. Ein Abruffehler ist nie eine leere Streamliste: Der
 * Aufrufer behält den letzten Stand und kennzeichnet ihn als veraltet.
 */

/** Abruf gescheitert: `status` ist der HTTP-Status oder null ohne Antwort. */
export class MonitorApiError extends Error {
  constructor(message, status = null) {
    super(message);
    this.name = "MonitorApiError";
    this.status = status;
  }
}

/** Antwort bleibt höchstens so lange offen, damit ein Ausfall sichtbar wird. */
const REQUEST_TIMEOUT_MS = 5000;

export async function fetchStreamsFromApi(fetchImpl = globalThis.fetch) {
  let response;
  try {
    // Browsers without AbortSignal.timeout fall back to their own network timeout.
    const signal = typeof globalThis.AbortSignal?.timeout === "function" ? AbortSignal.timeout(REQUEST_TIMEOUT_MS) : undefined;
    response = await fetchImpl("/api/streams", {signal});
  } catch (error) {
    throw new MonitorApiError(`Monitor nicht erreichbar: ${error?.message || error}`);
  }
  if (!response.ok) {
    throw new MonitorApiError(`Monitor-API antwortete mit HTTP ${response.status}`, response.status);
  }
  try {
    return await response.json();
  } catch (error) {
    throw new MonitorApiError(`Ungültige Antwort der Monitor-API: ${error?.message || error}`, response.status);
  }
}
