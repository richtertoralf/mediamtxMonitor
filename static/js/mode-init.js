/*
 * MediaMTX Monitor - display mode before the first paint.
 *
 * Classic script in <head>: applies the mode stored per browser (key as in
 * theme.js) to <html data-mode> before the page is drawn, so a stored light
 * mode does not flash dark on reload. Unknown values and blocked storage leave
 * the default. Does nothing else; the toggle itself lives in theme.js.
 */
(function () {
  try {
    var mode = window.localStorage.getItem("mediamtx-monitor.mode");
    if (mode === "light" || mode === "dark") {
      document.documentElement.setAttribute("data-mode", mode);
    }
  } catch (error) {
    // Storage blocked: keep the default mode.
  }
})();
