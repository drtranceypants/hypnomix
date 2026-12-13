/* Gain Staging & Headroom Assistant (Option+Shift+H)
 * Visualizes per-track fader & peak headroom against a target mix ceiling (-6 dB / -12 dB / -18 dB),
 * flags hot/clipping or buried channels, and applies proportional mix-preserving trim in ONE undoable HX.commit batch.
 */
(() => {
  'use strict';
  const HX = (window.HX = window.HX || {});

  function h(tag, attrs, ...children) {
    if (typeof HX.h === 'function') return HX.h(tag, attrs, ...children);
    const parts = tag.split(/(?=[.#])/);
    const el = document.createElement(parts[0] || 'div');
    for (let i = 1; i < parts.length; i++) {
      if (parts[i][0] === '#') el.id = parts[i].slice(1);
      else if (parts[i][0] === '.') el.classList.add(parts[i].slice(1));
    }
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        const v = attrs[k];
        if (v == null || v === false) return;
        if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else el.setAttribute(k, v === true ? '' : String(v));
      });
    }
    children.flat(Infinity).forEach((c) => {
      if (c == null || c === false) return;
      el.append(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
    });
    return el;
  }

  const TARGETS = [
    { id: -6, label: '-6 dB Master Headroom', desc: 'Standard pre-mastering headroom' },
    { id: -12, label: '-12 dB Tracking / Mixing', desc: 'Extra dynamic range for bus processing' },
    { id: -18, label: '-18 dB Analog Sweet Spot', desc: 'Classic console / analog-modeled plugin calibration' },
  ];

  const state = {
    open: false,
    targetDb: -6,
    el: null,
  };

  function allMixTracks() {
    const sess = (HX.S && HX.S.session) || {};
    const tracks = Array.isArray(sess.tracks) ? sess.tracks : [];
    return tracks.filter((t) => t && !t.isMaster && !t.isReturn);
  }

  function trackFaderDb(t) {
    const v = Number(t && t.faderDb);
    return Number.isFinite(v) ? v : 0;
  }

  function trackPeakDb(t) {
    const m = (HX.meters && t && HX.meters[t.id]) || (t && t.meter) || null;
    if (!m) return trackFaderDb(t) - 6;
    const pL = Number(m.peakL != null ? m.peakL : m.l);
    const pR = Number(m.peakR != null ? m.peakR : m.r);
    const pk = Math.max(Number.isFinite(pL) ? pL : -60, Number.isFinite(pR) ? pR : -60);
    return pk > -59 ? pk : (trackFaderDb(t) - 6);
  }

  function clampFader(db) {
    return Math.max(-60, Math.min(12, Math.round(db * 10) / 10));
  }

  async function applyDeltaToAll(deltaDb, label) {
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (typeof HX.refuseEdit === 'function') HX.refuseEdit([]);
      return;
    }
    const tracks = allMixTracks();
    const ops = [];
    tracks.forEach((t) => {
      const before = trackFaderDb(t);
      const after = clampFader(before + deltaDb);
      if (Math.abs(after - before) >= 0.05) {
        ops.push({ trackId: t.id, param: 'fader', before, after });
      }
    });
    if (!ops.length) {
      if (HX.toast) HX.toast('All tracks are already at target headroom.', 2000);
      return;
    }
    try {
      const ok = await HX.commit(label, ops);
      if (ok !== false && HX.toast) HX.toast(label + ' (' + ops.length + ' tracks · ⌘Z to undo)', 2600);
    } catch (_) {}
    render();
  }

  async function normalizeMixHeadroom() {
    const tracks = allMixTracks();
    if (!tracks.length) return;
    const hottest = tracks.reduce((m, t) => Math.max(m, trackPeakDb(t)), -60);
    const delta = Math.round((state.targetDb - hottest) * 10) / 10;
    if (Math.abs(delta) < 0.2) {
      if (HX.toast) HX.toast('Mix headroom is already right on ' + state.targetDb + ' dB!', 2200);
      return;
    }
    const sign = delta > 0 ? '+' : '';
    await applyDeltaToAll(delta, 'Gain-Stage Mix (' + sign + delta.toFixed(1) + ' dB → ' + state.targetDb + ' dB target)');
  }

  async function zeroAllFaders() {
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (typeof HX.refuseEdit === 'function') HX.refuseEdit([]);
      return;
    }
    const tracks = allMixTracks();
    const ops = [];
    tracks.forEach((t) => {
      const before = trackFaderDb(t);
      if (Math.abs(before) >= 0.05) {
        ops.push({ trackId: t.id, param: 'fader', before, after: 0 });
      }
    });
    if (!ops.length) {
      if (HX.toast) HX.toast('All faders are already at 0.0 dB.', 2000);
      return;
    }
    try {
      const ok = await HX.commit('Zero All Faders (0.0 dB)', ops);
      if (ok !== false && HX.toast) HX.toast('Reset ' + ops.length + ' faders to 0.0 dB (⌘Z to undo)', 2400);
    } catch (_) {}
    render();
  }

  async function trimSingleTrack(t, deltaDb) {
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (typeof HX.refuseEdit === 'function') HX.refuseEdit([]);
      return;
    }
    const before = trackFaderDb(t);
    const after = clampFader(before + deltaDb);
    if (Math.abs(after - before) < 0.05) return;
    try {
      await HX.commit('Trim ' + t.name + ' (' + (deltaDb > 0 ? '+' : '') + deltaDb + ' dB)', [
        { trackId: t.id, param: 'fader', before, after },
      ]);
    } catch (_) {}
    render();
  }

  function ensureDrawer() {
    if (state.el) return state.el;
    state.el = h('aside.hx-gs-drawer#hxGainStaging', {
      hidden: true,
      role: 'dialog',
      'aria-label': 'Gain Staging & Headroom Assistant',
    });
    document.body.append(state.el);
    return state.el;
  }

  function render() {
    if (!state.open || !state.el) return;
    const tracks = allMixTracks();
    const hotCount = tracks.filter((t) => trackPeakDb(t) > -3.0).length;
    const lowCount = tracks.filter((t) => trackPeakDb(t) < -30.0).length;
    const hottest = tracks.length ? tracks.reduce((m, t) => Math.max(m, trackPeakDb(t)), -60) : -60;
    const suggestedTrim = Math.round((state.targetDb - hottest) * 10) / 10;

    const rows = tracks.map((t) => {
      const fdb = trackFaderDb(t);
      const pk = trackPeakDb(t);
      const status = pk > -3.0 ? 'hot' : (pk < -30.0 ? 'low' : 'ok');
      const pct = Math.max(4, Math.min(100, Math.round(((pk + 48) / 54) * 100)));
      return h('div.hx-gs-row.' + status, null,
        h('span.hx-gs-name', { title: t.name }, t.name || ('Track ' + t.id)),
        h('div.hx-gs-bar-wrap', null,
          h('div.hx-gs-bar-fill.' + status, { style: { width: pct + '%' } })),
        h('span.hx-gs-val', null, (fdb >= 0 ? '+' : '') + fdb.toFixed(1) + ' dB'),
        h('div.hx-gs-trims', null,
          h('button.btn.xs', { type: 'button', title: 'Trim -3 dB', onclick: () => trimSingleTrack(t, -3) }, '-3'),
          h('button.btn.xs', { type: 'button', title: 'Boost +3 dB', onclick: () => trimSingleTrack(t, 3) }, '+3')));
    });

    const content = h('div.hx-gs-inner', null,
      h('div.hx-gs-head', null,
        h('div.hx-gs-title-wrap', null,
          h('h3.hx-gs-title', null, 'Gain Staging & Headroom'),
          h('span.hx-gs-kbd', null, '⌥⇧W')),
        h('button.hx-gs-close', { type: 'button', 'aria-label': 'Close Gain Staging', onclick: () => close() }, '×')),
      h('div.hx-gs-kpis', null,
        h('span.hx-gs-pill' + (hotCount > 0 ? '.hot' : '.ok'), null, hotCount > 0 ? (hotCount + ' hot (> -3 dB)') : 'No hot tracks'),
        h('span.hx-gs-pill', null, lowCount + ' quiet (< -30 dB)'),
        h('span.hx-gs-pill', null, 'Suggested trim: ' + (suggestedTrim > 0 ? '+' : '') + suggestedTrim.toFixed(1) + ' dB')),
      h('div.hx-gs-targets', { role: 'group', 'aria-label': 'Headroom Target' },
        ...TARGETS.map((tg) =>
          h('button.hx-gs-tbtn' + (state.targetDb === tg.id ? '.on' : ''), {
            type: 'button',
            'aria-pressed': state.targetDb === tg.id ? 'true' : 'false',
            title: tg.desc,
            onclick: () => { state.targetDb = tg.id; render(); },
          }, tg.id + ' dB'))),
      h('div.hx-gs-actions', null,
        h('button.btn.sm.prim#hxGsNormalizeBtn', { type: 'button', onclick: () => normalizeMixHeadroom() },
          'Balance to ' + state.targetDb + ' dB'),
        h('button.btn.sm#hxGsTrim3Btn', { type: 'button', onclick: () => applyDeltaToAll(-3, 'Trim All Faders -3.0 dB') }, 'All -3 dB'),
        h('button.btn.sm#hxGsZeroBtn', { type: 'button', onclick: () => zeroAllFaders() }, 'Zero All')),
      h('div.hx-gs-list', null, rows.length ? rows : h('div.hx-gs-empty', null, 'No audio or MIDI tracks in session.')),
      h('div.hx-gs-foot', null, 'Proportional trim preserves your mix balance · 1-step undoable (⌘Z)'));

    state.el.replaceChildren(content);
  }

  function open() {
    ensureDrawer();
    state.open = true;
    state.el.hidden = false;
    render();
  }

  function close() {
    state.open = false;
    if (state.el) state.el.hidden = true;
  }

  function toggle() {
    if (state.open) close();
    else open();
  }

  ['session', 'edit', 'param', 'history'].forEach((ev) => {
    if (typeof HX.on === 'function') HX.on(ev, () => { if (state.open) render(); });
  });

  document.addEventListener('keydown', (e) => {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (e.key === 'Escape' && state.open) {
      e.preventDefault();
      e.stopImmediatePropagation();
      close();
      return;
    }
    const tag = e.target && e.target.tagName;
    const typing = tag === 'INPUT' && !['range', 'checkbox', 'button'].includes(e.target.type) || tag === 'TEXTAREA' || (e.target && e.target.isContentEditable);
    if (typing) return;
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyW') {
      e.preventDefault();
      toggle();
    }
  });

  HX.gainStaging = { open, close, toggle, render, state };

  const bindMenuBtn = () => {
    const btn = document.getElementById('btnOptGainStaging');
    if (btn && !btn._hxGsBound) {
      btn._hxGsBound = true;
      btn.addEventListener('click', () => {
        if (typeof HX.closeTopMenus === 'function') HX.closeTopMenus();
        toggle();
      });
    }
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindMenuBtn);
  else bindMenuBtn();
})();
