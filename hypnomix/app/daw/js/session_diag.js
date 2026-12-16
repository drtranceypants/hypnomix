/* HypnoDAW · Session Diagnostics, Latency & Resource Manager (v1.8.0)
 * Live overview of every track's plugin count, latency (ms/samples), clip count,
 * bypassed devices, solo/mute hygiene, and 1-click Low-Latency / Clear-Solos controls.
 * Shortcut: Option+Shift+I
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;

  const state = {
    open: false,
    sortBy: 'order', // 'order' | 'plugins' | 'latency' | 'clips'
  };

  let drawerEl = null;

  function sampleRate() {
    const s = HX.S && HX.S.session;
    const sr = Number((s && (s.sampleRate || s.sr)) || 48000);
    return Number.isFinite(sr) && sr >= 8000 ? sr : 48000;
  }

  function trackLatencySamples(tr) {
    if (!tr) return 0;
    if (Number.isFinite(tr.latencySamples) && tr.latencySamples > 0) return Math.round(tr.latencySamples);
    const devs = Array.isArray(tr.devices) ? tr.devices : [];
    let sum = 0;
    for (let i = 0; i < devs.length; i++) {
      const d = devs[i];
      if (!d || d.on === false || d.bypassed) continue;
      if (Number.isFinite(d.latencySamples) && d.latencySamples > 0) sum += d.latencySamples;
      else if (Number.isFinite(d.latencyMs) && d.latencyMs > 0) sum += Math.round((d.latencyMs / 1000) * sampleRate());
    }
    return Math.round(sum);
  }

  function gatherReport() {
    const s = (HX.S && HX.S.session) || {};
    const returnIds = new Set((Array.isArray(s.returns) ? s.returns : []).map((r) => r && r.id).filter(Boolean));
    /* a null slot (track mid-delete) used to throw on tr.clips and blank the whole drawer */
    const tracks = ((typeof HX.allTracks === 'function' ? HX.allTracks() : []) || []).filter(Boolean);
    const sr = sampleRate();
    let totalClips = 0;
    let activePlugins = 0;
    let bypassedPlugins = 0;
    let maxLatSamp = 0;
    let soloed = 0;
    let muted = 0;
    let emptyTracks = 0;

    const rows = tracks.map((tr, idx) => {
      const clips = Array.isArray(tr.clips) ? tr.clips.length : 0;
      const devs = Array.isArray(tr.devices) ? tr.devices : [];
      const act = devs.filter((d) => d && d.on !== false && !d.bypassed).length;
      const byp = devs.length - act;
      const latSamp = trackLatencySamples(tr);
      const latMs = (latSamp / sr) * 1000;
      const isReturn = tr.kind === 'return' || tr.isReturn || returnIds.has(tr.id);
      const isBusOrGroup = isReturn || tr.kind === 'bus' || tr.kind === 'group' || tr.isGroup;
      totalClips += clips;
      activePlugins += act;
      bypassedPlugins += byp;
      if (latSamp > maxLatSamp) maxLatSamp = latSamp;
      if (!tr.isMaster) {
        if (tr.solo) soloed += 1;
        if (tr.mute) muted += 1;
        if (!isBusOrGroup && tr.kind !== 'midi' && clips === 0) emptyTracks += 1;
      }
      return {
        idx,
        id: tr.id,
        name: String(tr.name || tr.id || 'Track'),
        color: tr.color || '#61afef',
        kind: tr.isMaster ? 'MASTER' : (isReturn ? 'RET' : (tr.kind === 'midi' ? 'MIDI' : 'AUDIO')),
        clips,
        activePlugins: act,
        bypassedPlugins: byp,
        latSamp,
        latMs,
        mute: !!tr.mute,
        solo: !!tr.solo,
        frozen: !!tr.frozen,
      };
    });

    if (state.sortBy === 'plugins') rows.sort((a, b) => (b.activePlugins - a.activePlugins) || (a.idx - b.idx));
    else if (state.sortBy === 'latency') rows.sort((a, b) => (b.latSamp - a.latSamp) || (a.idx - b.idx));
    else if (state.sortBy === 'clips') rows.sort((a, b) => (b.clips - a.clips) || (a.idx - b.idx));

    return {
      sr,
      bpm: (Number.isFinite(Number(s.tempo)) && Number(s.tempo) > 0) ? Number(s.tempo) : 120,
      trackCount: tracks.length,
      totalClips,
      activePlugins,
      bypassedPlugins,
      maxLatSamp,
      maxLatMs: (maxLatSamp / sr) * 1000,
      soloed,
      muted,
      emptyTracks,
      rows,
    };
  }

  function ensureDrawer() {
    if (drawerEl && drawerEl.isConnected) return drawerEl;
    drawerEl = h('aside.hx-sd-drawer#hxSessionDiag', {
      role: 'dialog',
      'aria-label': 'Session Diagnostics and Latency Manager',
      hidden: true,
    });
    document.body.appendChild(drawerEl);
    return drawerEl;
  }

  function render() {
    const el = ensureDrawer();
    el.hidden = !state.open;
    if (!state.open) return;

    const rep = gatherReport();
    const llOn = !!(HX.lowLatency && HX.lowLatency.state && HX.lowLatency.state.enabled);

    const kpis = h('div.hx-sd-kpis', null,
      h('div.hx-sd-kpi', null, h('span.hx-sd-k', null, 'Tracks'), h('strong.hx-sd-v', null, String(rep.trackCount))),
      h('div.hx-sd-kpi', null, h('span.hx-sd-k', null, 'Clips'), h('strong.hx-sd-v', null, String(rep.totalClips))),
      h('div.hx-sd-kpi', null, h('span.hx-sd-k', null, 'Plugins'), h('strong.hx-sd-v', null, rep.activePlugins + (rep.bypassedPlugins ? (' (+' + rep.bypassedPlugins + ' byp)') : ''))),
      h('div.hx-sd-kpi', null, h('span.hx-sd-k', null, 'Max Latency'), h('strong.hx-sd-v' + (rep.maxLatMs > 20 ? '.warn' : '.ok'), null, rep.maxLatMs.toFixed(1) + ' ms')));

    const alerts = [];
    if (rep.soloed > 0) alerts.push(rep.soloed + ' track' + (rep.soloed === 1 ? '' : 's') + ' soloed');
    if (rep.muted > 0) alerts.push(rep.muted + ' muted');
    if (rep.bypassedPlugins > 0) alerts.push(rep.bypassedPlugins + ' bypassed plugin' + (rep.bypassedPlugins === 1 ? '' : 's'));
    if (rep.emptyTracks > 0) alerts.push(rep.emptyTracks + ' empty track' + (rep.emptyTracks === 1 ? '' : 's'));

    const actions = h('div.hx-sd-actions', null,
      h('span.hx-sd-meta', null, (rep.sr / 1000).toFixed(1) + ' kHz · ' + rep.bpm.toFixed(1) + ' BPM' + (alerts.length ? (' · ' + alerts.join(' · ')) : ' · All clean')),
      h('div.hx-sd-act-btns', null,
        rep.soloed > 0 ? h('button.btn.sm#hxSdClearSolos', {
          type: 'button',
          onclick: () => { if (HX.clearAllSolos) HX.clearAllSolos(); setTimeout(render, 60); },
        }, 'Clear Solos (' + rep.soloed + ')') : null,
        h('button.btn.sm' + (llOn ? '.primary' : ''), {
          type: 'button',
          id: 'hxSdLowLatBtn',
          onclick: () => {
            if (!(HX.lowLatency && HX.lowLatency.toggle)) return;
            /* re-render when the toggle settles (the 'low-latency' event), not after a guessed 60 ms */
            Promise.resolve().then(() => HX.lowLatency.toggle()).catch((e) => {
              if (HX.toast) HX.toast('Low Latency mode failed: ' + ((e && e.message) || e), 3200);
            }).then(() => { if (state.open) render(); });
          },
        }, llOn ? 'Low-Latency: ON' : 'Low-Latency: OFF')));

    const sortBar = h('div.hx-sd-sort', null,
      h('span.hx-sd-sort-lbl', null, 'Sort:'),
      [['order', 'Track Order'], ['plugins', 'Most Plugins'], ['latency', 'Highest Latency'], ['clips', 'Most Clips']].map(([k, lbl]) =>
        h('button.hx-sd-chip' + (state.sortBy === k ? '.on' : ''), {
          type: 'button',
          onclick: () => { state.sortBy = k; render(); },
        }, lbl)));

    const list = h('div.hx-sd-list', null,
      rep.rows.map((r) => h('button.hx-sd-row', {
        type: 'button',
        onclick: () => { if (HX.select) HX.select(r.id); },
      },
        h('span.hx-sd-dot', { style: { background: r.color } }),
        h('span.hx-sd-name', null, r.name),
        h('span.hx-sd-kind', null, r.kind),
        h('span.hx-sd-stat', null, r.clips + ' clips'),
        h('span.hx-sd-stat', null, r.activePlugins + ' fx'),
        h('span.hx-sd-lat' + (r.latMs > 20 ? '.warn' : ''), null, r.latMs.toFixed(1) + ' ms'),
        r.solo ? h('span.hx-sd-flag.solo', null, 'S') : null,
        r.mute ? h('span.hx-sd-flag.mute', null, 'M') : null,
        r.frozen ? h('span.hx-sd-flag.frz', null, '❄') : null)));

    el.replaceChildren(
      h('div.hx-sd-head', null,
        h('div.hx-sd-title', null,
          h('span.hx-sd-ico', { 'aria-hidden': 'true' }, '▤'),
          h('strong', null, 'Session Diagnostics & Latency'),
          h('span.hx-sd-kbd', null, '⌥⇧I')),
        h('button.btn.ghost.sm', { type: 'button', 'aria-label': 'Close Session Diagnostics', onclick: close }, '×')),
      kpis,
      actions,
      sortBar,
      list);
  }

  function open() { state.open = true; render(); }
  function close() { state.open = false; render(); }
  function toggle() { if (state.open) close(); else open(); }

  function isTextEditable(el) {
    if (!el) return false;
    const tag = String(el.tagName || '').toUpperCase();
    if (tag === 'TEXTAREA') return true;
    if (tag === 'INPUT') {
      const t = String(el.type || 'text').toLowerCase();
      return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range'].includes(t);
    }
    return !!el.isContentEditable;
  }

  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('keydown', (e) => {
      if (HX.modalOpen && HX.modalOpen()) return;
      if (HX.noEngineScreen && HX.noEngineScreen()) return;
      if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyI') {
        if (isTextEditable(document.activeElement)) return;
        e.preventDefault();
        toggle();
        return;
      }
      if (e.key === 'Escape' && state.open && !isTextEditable(document.activeElement)) {
        e.preventDefault();
        close();
      }
    });
  }

  if (HX.on) {
    /* every fader move fires 'param': coalesce into one rebuild per frame instead of one per event */
    let renderQueued = false;
    const scheduleRender = () => {
      if (!state.open || renderQueued) return;
      renderQueued = true;
      const run = () => { renderQueued = false; if (state.open) render(); };
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(run); else setTimeout(run, 16);
    };
    HX.on('session', scheduleRender);
    HX.on('edit', scheduleRender);
    HX.on('param', scheduleRender);
    HX.on('history', scheduleRender);
    HX.on('low-latency', scheduleRender);
  }

  function wireMenuBtn() {
    const btn = typeof document !== 'undefined' && document.getElementById('btnOptSessionDiag');
    if (btn && !btn._hxSdWired) {
      btn._hxSdWired = true;
      btn.addEventListener('click', () => {
        if (HX.closeTopPopovers) HX.closeTopPopovers();
        toggle();
      });
    }
  }
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireMenuBtn);
    else wireMenuBtn();
  }

  HX.sessionDiag = { open, close, toggle, gatherReport, state };
})();
