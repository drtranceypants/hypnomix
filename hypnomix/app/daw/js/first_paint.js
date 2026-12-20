/* Simple layout (the default) shows the Library and the Devices panel folded and the Assistant along the bottom: set
   that up before the first paint. index.html loads this file (no defer) straight after the opening <div id="app">.
   Done only later, by js/layout_mode.js and js/assistant.js, the page opened with both panels and the Assistant at the
   side, then jumped as they moved (a layout shift of 0.5). js/layout_mode.js lifts .as-dock-pending once it has run. */
(function () {
  try {
    var m = document.documentElement.dataset.layoutMode || localStorage.getItem('hx_layout_mode');
    if (m === 'advanced') return;
    var pref = function (k, d) { var v = localStorage.getItem('hx.pref.' + k); return v == null ? d : JSON.parse(v); };
    if (pref('asFloating', false) === true) return;       /* a floating Assistant sizes itself from the first layout: left as it was */
    var app = document.getElementById('app');
    if (!app) return;
    app.classList.add('browser-min', 'bottom-min');
    /* the Assistant docks at the bottom unless it was moved to the side (js/assistant.js) */
    if (pref('asBottomDock', true) !== false) app.classList.add('as-dock-pending');
  } catch (e) {}
})();
