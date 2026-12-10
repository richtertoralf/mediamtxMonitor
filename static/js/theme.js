/**
 * Light/dark display mode of the dashboard.
 *
 * Sets `data-mode` on the root element (ui-tokens.css defines both modes) and
 * stores the viewer's choice per browser in localStorage. There is no server
 * state; without a stored choice the page stays in its default mode (dark).
 * The button names the mode it switches to. `mode-init.js` applies the stored
 * mode before the first paint, with the same storage key.
 * Does not change routes, API calls or other settings.
 */

export const MODE_STORAGE_KEY = "mediamtx-monitor.mode";
const MODE_NAMES = {dark: "Dunkel", light: "Hell"};

function readStoredMode(storage) {
  try {
    const mode = storage?.getItem(MODE_STORAGE_KEY);
    return mode in MODE_NAMES ? mode : null;
  } catch {
    return null; // storage blocked, e.g. by privacy settings
  }
}

function storeMode(storage, mode) {
  try {
    storage?.setItem(MODE_STORAGE_KEY, mode);
  } catch {
    // The mode then applies until the page is reloaded.
  }
}

function defaultStorage() {
  try {
    return globalThis.localStorage;
  } catch {
    return null;
  }
}

/** Apply the stored mode and let the button switch it; returns the mode. */
export function initModeToggle(button, {root = document.documentElement, storage = defaultStorage()} = {}) {
  let mode = readStoredMode(storage) ?? (root.dataset.mode === "light" ? "light" : "dark");

  const show = () => {
    root.dataset.mode = mode;
    const target = mode === "dark" ? "light" : "dark";
    const label = `Auf ${target === "light" ? "helle" : "dunkle"} Darstellung umschalten`;
    button.textContent = MODE_NAMES[target];
    button.title = label;
    button.setAttribute("aria-label", label);
  };

  button.addEventListener("click", () => {
    mode = mode === "dark" ? "light" : "dark";
    storeMode(storage, mode);
    show();
  });
  show();
  return mode;
}
