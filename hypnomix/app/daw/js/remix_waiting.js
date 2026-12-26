/* ── New versions an AI agent made (window.HX) ──
   A small card in the corner says that a version waits for a yes or a no. "Listen and decide" opens the Listening Zone
   (/listening.js, the same page part HypnoMix has without the DAW) as a window: play the version, compare it with the
   original at the same loudness, then Approve, Not this one, or Send back with a note. Data: /api/remix/ (listening_api.py).
   Also in Tools › Listening Zone…, whether something waits or not. */
(() => {
  'use strict';
  const HX = window.HX;
  if (!HX || !HX.api || !HX.api.inApp) return;
  const h = HX.h, EVERY = 60000;
  let card = null, ov = null, zone = null, opener = null, loading = null, waiting = [], timer = null;
  const later = new Set();                                          // put off until the page is loaded again
  const key = (v) => v.slug + '/' + v.letter + '/' + v.version;
  const isOpen = () => !!ov && !ov.hidden;

  function draw() {
    const open = waiting.filter((v) => !later.has(key(v)));
    if (!open.length || isOpen()) { if (card) card.hidden = true; return; }
    const v = open[0], more = open.length - 1;
    if (!card) { card = h('div#hxWaiting', { role: 'status' }); document.body.append(card); }
    card.replaceChildren(
      h('b', null, more ? open.length + ' new versions wait for your OK' : 'A new version waits for your OK'),
      h('span', null, v.song + (v.remix && v.remix !== v.song ? ' · ' + v.remix : '') + ', version ' + v.version + (more ? ' and ' + more + ' more' : '') + '. Nothing is chosen until you say so.'),
      h('div.acts', null,
        h('button.btn.sm.primary', { type: 'button', onclick: () => show(v) }, 'Listen and decide'),
        h('button.btn.sm', { type: 'button', onclick: () => { open.forEach((x) => later.add(key(x))); draw(); } }, 'Later')));
    const upd = document.getElementById('hxupd');                   // the update card has the same corner
    card.style.top = upd && !upd.hidden ? Math.round(upd.getBoundingClientRect().bottom + 10) + 'px' : '';
    card.hidden = false;
  }

  async function look() {
    clearTimeout(timer);
    if (!document.hidden) {
      try { waiting = (await HX.api.get('/api/remix/waiting')).waiting || []; draw(); } catch (e) { /* the next look asks again */ }
    }
    timer = setTimeout(look, EVERY);
  }

  function load() {
    if (window.Listening) return Promise.resolve();
    if (!loading) {
      loading = new Promise((ok, no) => {
        const s = document.createElement('script'); s.src = '/listening.js';
        s.onload = ok; s.onerror = () => { loading = null; s.remove(); no(new Error('the Listening Zone could not be loaded')); };
        document.head.appendChild(s);
      });
    }
    return loading;
  }

  function build() {
    zone = h('div.lw-zone');
    ov = h('div.overlay#listenOverlay', { hidden: true },
      h('div.lw-box', { role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'listenTitle' },
        h('div.lw-head', null, h('h3#listenTitle', null, 'Listening Zone'), h('button.btn.sm#listenClose', { type: 'button', onclick: close }, 'Close')), zone));
    ov.addEventListener('pointerdown', (e) => { if (e.target === ov) close(); });
    document.addEventListener('keydown', (e) => {                   // on the page: a button that was pressed may be gone, and the focus with it
      if (!isOpen() || e.defaultPrevented) return;                  // the order box closes itself first
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); return close(); }
      if (e.key !== 'Tab') return;
      const all = [...ov.querySelectorAll('button, input, select, textarea, a[href]')].filter((el) => !el.disabled && el.tabIndex >= 0 && el.getClientRects().length);
      if (!all.length) return;
      const at = all.indexOf(document.activeElement), to = at < 0 ? 0 : e.shiftKey ? (at <= 0 ? all.length - 1 : -1) : (at === all.length - 1 ? 0 : -1);
      if (to >= 0) { e.preventDefault(); all[to].focus(); }
    });
    document.body.append(ov);
  }

  async function show(v) {
    try { await load(); } catch (e) { return HX.toast('Could not open it: ' + e.message, 4200); }
    if (!ov) build();
    if (!isOpen()) opener = document.activeElement;
    ov.hidden = false; draw();
    window.Listening.mount(zone, { mode: 'browser', compact: false, over: ov });
    document.getElementById('listenClose').focus();
    if (v && !(await window.Listening.choose(v.slug, v.letter, v.version))) HX.toast('That version is not here any more.', 3600);
  }

  function close() {
    if (!isOpen()) return;
    window.Listening.pause(); window.Listening.unmount();
    ov.hidden = true;
    const back = opener && opener.isConnected && opener.getClientRects().length ? opener : document.getElementById('btnToolsMenu');
    if (back) back.focus();
    look();
  }

  document.addEventListener('listening:now', (e) => {               // one sound at a time
    if (isOpen() && e.detail && e.detail.playing && HX.T && HX.T.playing) HX.stop();
  });
  const row = document.getElementById('btnToolListening');
  if (row) row.addEventListener('click', () => { HX.closeTopPopovers(); const menu = document.getElementById('btnToolsMenu'); if (menu) menu.focus(); show(); });

  HX.remixWaiting = { open: show, close, look };
  setTimeout(look, 4000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) look(); });
})();
