/* HypnoDAW — Genre Modes panel (HypnoMix Genre FX live rack)
 * One renderer for every genre in HX.GENRE_DATA. The plug-in is only inserted once the user turns the
 * panel's power on (off by default). Port numbers are fixed by the plug-in (see docs/design/genre-modes.md).
 */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};

  const PLUGIN_NAME = 'HypnoMix Genre FX';
  const BUSES = [['master', 'Master'], ['bass', 'Bass'], ['drums', 'Drums'], ['music', 'Music']];
  const PHRASES = ['Genre default', '4 bars', '8 bars', '16 bars', '32 bars', '64 bars'];
  const BIG_KNOBS = [
    { id: 'intensity', port: 2, label: 'Intensity', min: 0, max: 1, def: 0.6 },
    { id: 'callResp', port: 4, label: 'Call & Response', min: 0, max: 1, def: 0.5 },
    { id: 'throwChance', port: 5, label: 'Throw Chance', min: 0, max: 1, def: 0.5 },
    { id: 'drywet', port: 6, label: 'Dry/Wet', min: 0, max: 1, def: 1 },
  ];
  const TRIMS = ['Filter', 'Drive', 'Crush', 'Mod', 'Tremolo', 'Gate', 'Delay', 'Reverb', 'Pump', 'Width', 'Tape', 'Glue']
    .map((label, i) => ({ id: 'trim' + i, port: 10 + i, label, min: -1, max: 1, def: 0 }));
  const PORT_CEILING = 22;
  const COUNTER_PORTS = { throw: 23, tapeStop: 24, snapHome: 25 };

  const state = {
    enabled: false,        // OFF by default: nothing is inserted until the user powers it on
    connected: false,
    genreId: null,
    bus: null,
    programs: {},          // genre id -> program index (0 = Static)
    intensity: 0.6, callResp: 0.5, throwChance: 0.5, drywet: 1,
    keepLows: true, splitHz: 110, phraseIdx: 0, ceiling: -1,
    counters: { throw: 0, tapeStop: 0, snapHome: 0 },
    missing: false,
  };
  TRIMS.forEach(t => { state[t.id] = 0; });
  const link = { targets: [], bypassedOthers: [], syncing: false, sessionKey: null, bpm: null, warnedBus: null };
  let _root = null;
  let _onSwitch = null;

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  function sess() { return HX.S && HX.S.session; }
  function mcpAlive() { return !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function'); }
  function list() { return typeof HX.djGenreList === 'function' ? HX.djGenreList() : (Array.isArray(HX.GENRE_DATA) ? HX.GENRE_DATA : []); }
  function genre() { return list().find(g => g && g.id === state.genreId) || null; }
  function genreIndex() { return Math.max(0, list().findIndex(g => g && g.id === state.genreId)); }
  function bpm() { return clamp(+((sess() && (sess().tempo || sess().bpm)) || 120) || 120, 40, 240); }
  function progIdx() { return state.programs[state.genreId] != null ? state.programs[state.genreId] : 1; }
  /* which session the linked track / plug-in positions belong to */
  function sessionKey() { const s = sess(); return s ? String(s.path || s.name || '') : ''; }

  function busTracks(busId) {
    const s = sess();
    if (!s) return [];
    if (busId === 'master') return s.master ? [s.master] : [];
    const re = busId === 'bass' ? /bass|sub|808/i : busId === 'drums' ? /drum|perc|kick/i : /music|synth|inst/i;
    const active = (s.tracks || []).filter(t => t && !t.isMaster && !t.isReturn && !t.mute && !t.muted && re.test(t.name || ''));
    if (!active.length) return s.master ? [s.master] : [];
    const grp = active.find(t => t.isGroup || /bus|group/i.test(t.name || ''));
    if (grp) return [grp];
    return active.slice(0, 4);
  }

  /* Pure mapping: panel settings -> { port: value }. */
  function portValues() {
    const v = {};
    v[0] = genreIndex();
    v[1] = progIdx();
    BIG_KNOBS.forEach(k => { v[k.port] = +state[k.id]; });
    v[3] = state.phraseIdx;
    v[7] = state.keepLows ? 1 : 0;
    v[8] = state.splitHz;
    v[9] = bpm();
    TRIMS.forEach(t => { v[t.port] = +state[t.id]; });
    v[PORT_CEILING] = state.ceiling;
    v[COUNTER_PORTS.throw] = state.counters.throw;
    v[COUNTER_PORTS.tapeStop] = state.counters.tapeStop;
    v[COUNTER_PORTS.snapHome] = state.counters.snapHome;
    return v;
  }

  async function setPort(port, value) {
    if (!state.connected || !mcpAlive()) return;
    if (!Number.isFinite(+value)) return;   /* never send NaN to a plug-in parameter */
    if (port === 9) link.bpm = +value;
    for (const t of link.targets.slice()) {
      try {
        await HX.mcp.call('plugin_set_parameter_by_index_value', { id: t.trackId, pluginIndex: t.pluginIndex, parameterIndex: port, value });
      } catch (_) {}
    }
  }
  async function pushAll() {
    const v = portValues();
    for (const p of Object.keys(v).map(Number).sort((a, b) => a - b)) await setPort(p, v[p]);
  }

  function bumpCounter(key) {
    state.counters[key] = (state.counters[key] + 1) % 1000;
    setPort(COUNTER_PORTS[key], state.counters[key]);
  }

  async function bypassGenrePlugins() {
    if (!mcpAlive()) return;
    for (const t of link.targets) {
      try { await HX.mcp.call('plugin_set_enabled', { id: t.trackId, pluginIndex: t.pluginIndex, enabled: false }); } catch (_) {}
    }
  }
  async function restoreBypassedOthers() {
    const others = link.bypassedOthers.slice();
    link.bypassedOthers = [];
    for (const o of others) {
      try { await HX.mcp.call('plugin_set_enabled', { id: o.trackId, pluginIndex: o.pluginIndex, enabled: true }); } catch (_) {}
    }
  }

  /* one pass of linking; false when it did not run at all (off, already linking, or no engine) */
  async function attachOnce() {
    if (!state.enabled || link.syncing || !mcpAlive()) { if (!mcpAlive()) state.connected = false; render(); return false; }
    link.syncing = true;
    link.sessionKey = sessionKey();
    try {
      const targetsList = busTracks(state.bus);
      if (!targetsList.length) {
        state.connected = false;
        /* said once per bus: the engine's live updates retry this and must not repeat the message */
        if (HX.toast && link.warnedBus !== state.bus) HX.toast('No track to link on this Target Bus yet: pick another bus or add a matching track.', 2800);
        link.warnedBus = state.bus;
        return true;
      }
      const avail = await HX.mcp.call('plugin_list_available', {});
      const plugins = (avail && avail.plugins) || (Array.isArray(avail) ? avail : []);
      const found = plugins.find(p => p && (p.name === PLUGIN_NAME || p.displayName === PLUGIN_NAME));
      if (!found) {
        state.connected = false;
        state.missing = true;
        if (HX.toast) HX.toast('HypnoMix Genre FX is not installed in this engine yet.', 3200);
        return true;
      }
      state.missing = false;
      link.warnedBus = null;
      const attached = [];
      for (const tr of targetsList) {
        const info = await HX.mcp.call('track_get_info', { id: tr.id });
        const chain = (info && info.plugins) || [];
        for (const other of chain) {
          if (!other || !other.active) continue;
          const oname = String(other.displayName || other.name || '');
          if (/hypnomix\s+(entrancer|turnaround|dubstep)/i.test(oname)) {
            try {
              await HX.mcp.call('plugin_set_enabled', { id: tr.id, pluginIndex: other.index, enabled: false });
              link.bypassedOthers.push({ trackId: tr.id, pluginIndex: other.index, name: oname });
            } catch (_) {}
          }
        }
        // remove duplicates, then insert one fresh instance
        const dups = chain.filter(x => x && ((x.displayName || x.name) === PLUGIN_NAME)).sort((a, b) => b.index - a.index);
        for (const d of dups) { try { await HX.mcp.call('plugin_remove', { id: tr.id, pluginIndex: d.index }); } catch (_) {} }
        let a;
        try {
          a = await HX.mcp.call('plugin_add_by_plugin_id', { id: tr.id, pluginId: found.pluginId || found.id });
        } catch (_) {
          a = await HX.mcp.call('plugin_add_by_unique_id', { id: tr.id, uniqueId: found.uniqueId, type: 'lua' });
        }
        let pIdx = a && typeof a.pluginIndex === 'number' ? a.pluginIndex : null;
        if (pIdx == null) {
          const info2 = await HX.mcp.call('track_get_info', { id: tr.id });
          const here = ((info2 && info2.plugins) || []).filter(x => x && (x.displayName || x.name) === PLUGIN_NAME).pop();
          if (here && typeof here.index === 'number') pIdx = here.index;
        }
        if (pIdx == null) continue;
        if (tr.isMaster) {
          try {
            const info3 = await HX.mcp.call('track_get_info', { id: tr.id });
            const lim = ((info3 && info3.plugins) || []).find(x => x && typeof x.index === 'number' && x.index < pIdx && (/\b(pro-?l|limiter|maximizer|l[123]\b|weiss|fg-?x|invisible|loudmax|master\s*plan)\b/i.test(String(x.displayName || x.name || '')) || (HX.lowLatency && HX.lowLatency.isMasterSuite && HX.lowLatency.isMasterSuite(x.displayName || x.name))));
            if (lim) {
              await HX.mcp.call('plugin_reorder', { id: tr.id, fromIndex: pIdx, toIndex: lim.index });
              pIdx = lim.index;
            }
          } catch (_) {}
        }
        try { await HX.mcp.call('plugin_set_enabled', { id: tr.id, pluginIndex: pIdx, enabled: true }); } catch (_) {}
        if (HX.emit) { HX.emit('devices', tr.id); HX.emit('session-light'); }
        attached.push({ trackId: tr.id, pluginIndex: pIdx, name: tr.name || state.bus });
      }
      if (!state.enabled) {
        /* turned OFF while the plug-in was being inserted: leave it bypassed, as the OFF button promises */
        link.targets = attached;
        state.connected = false;
        await bypassGenrePlugins();
        await restoreBypassedOthers();
      } else if (attached.length) {
        link.targets = attached;
        state.connected = true;
        await pushAll();
        if (HX.toast) HX.toast('Genre FX ON: ' + attached[0].name, 2000);
      } else {
        link.targets = [];
        state.connected = false;
      }
    } catch (_) {
      state.connected = false;
    } finally {
      link.syncing = false;
      render();
    }
    return true;
  }

  async function attachToEngine() {
    const busAtStart = state.bus;
    const ran = await attachOnce();
    /* the Target Bus changed while the plug-in was being inserted (the bus menu's own link attempt was turned
       away because this one was running): move to the bus that is chosen now. Also after an early stop. */
    if (ran && state.enabled && state.bus !== busAtStart && mcpAlive()) {
      await bypassGenrePlugins();
      await restoreBypassedOthers();
      state.connected = false;
      await attachToEngine();
    }
  }

  /* A song that was saved with Genre FX on opens with the effect playing: show it as on, with the settings it has,
     so it can be changed and turned off. Asked once per opened song. */
  async function adoptFromSong() {
    const s = sess(), key = sessionKey();
    if (link.askedKey === key || state.enabled || link.syncing || !mcpAlive() || !s || !Array.isArray(s.tracks) || !s.tracks.length) return;
    link.askedKey = key;
    const found = [];
    for (const tr of s.tracks.concat(s.master ? [s.master] : [])) {
      if (!tr) continue;
      if (!tr.isMaster && Array.isArray(tr.devices) && !tr.devices.some(d => d && d.name === PLUGIN_NAME)) continue;
      try {
        const info = await HX.mcp.call('track_get_info', { id: tr.id });
        const here = ((info && info.plugins) || []).find(x => x && x.active && (x.displayName || x.name) === PLUGIN_NAME);
        if (here) found.push({ trackId: tr.id, pluginIndex: here.index, name: tr.name });
      } catch (_) {}
    }
    if (!found.length) return;
    const v = {};
    try {
      const d = await HX.mcp.call('plugin_get_description', { id: found[0].trackId, pluginIndex: found[0].pluginIndex });
      ((d && d.parameters) || []).forEach(x => { if (x && Number.isFinite(+x.currentValue)) v[x.index] = +x.currentValue; });
    } catch (_) {}
    if (v[COUNTER_PORTS.snapHome] == null || state.enabled || sessionKey() !== key) return;
    const saved = list()[Math.round(v[0])];
    BIG_KNOBS.concat(TRIMS).forEach(k => { state[k.id] = v[k.port]; });
    if (saved) state.programs[saved.id] = Math.round(v[1]);
    state.phraseIdx = Math.round(v[3]);
    state.keepLows = v[7] > 0.5;
    state.splitHz = v[8];
    state.ceiling = v[PORT_CEILING];
    Object.keys(COUNTER_PORTS).forEach(k => { state.counters[k] = Math.round(v[COUNTER_PORTS[k]]); });
    state.bus = found[0].trackId === (s.master && s.master.id) ? 'master' : (['bass', 'drums', 'music'].find(b => busTracks(b).some(t => t.id === found[0].trackId)) || state.bus);
    link.targets = found;
    link.sessionKey = key;
    state.enabled = state.connected = true;
    if (!saved || saved.id !== state.genreId) await pushAll();   /* another genre was picked just now: it takes over */
    render();
  }

  /* After the session changes: another session unlinks (its track and plug-in positions are not ours); the same
     session re-reads where the plug-in sits (plug-ins added or removed above it move it) and follows the tempo. */
  let resyncTimer = null;
  async function resync() {
    resyncTimer = null;
    if (!state.enabled || !state.connected || link.syncing || !mcpAlive()) return;
    link.syncing = true;
    let lost = false;
    try {
      for (const t of link.targets) {
        const info = await HX.mcp.call('track_get_info', { id: t.trackId }, { quiet: true });
        const here = ((info && info.plugins) || []).filter(x => x && (x.displayName || x.name) === PLUGIN_NAME && typeof x.index === 'number');
        if (!here.length) { lost = true; break; }
        if (!here.some(x => x.index === t.pluginIndex)) t.pluginIndex = here[here.length - 1].index;
      }
    } catch (_) {
      lost = true;
    } finally {
      link.syncing = false;
    }
    if (lost) {
      link.targets = [];
      state.connected = false;
      render();
      return;
    }
    const b = bpm();
    if (b !== link.bpm) setPort(9, b);
  }
  function onSession() {
    if (!link.targets.length && !link.bypassedOthers.length) return;
    if (link.sessionKey != null && sessionKey() !== link.sessionKey) {
      link.targets = [];
      link.bypassedOthers = [];
      link.sessionKey = null;
      link.bpm = null;
      state.connected = false;
      if (resyncTimer) { clearTimeout(resyncTimer); resyncTimer = null; }
      render();
      return;
    }
    if (!state.connected || resyncTimer) return;
    resyncTimer = setTimeout(resync, 250);
  }

  async function setEnabled(on) {
    state.enabled = on == null ? !state.enabled : !!on;
    link.askedKey = sessionKey();
    if (state.enabled) {
      await attachToEngine();
    } else {
      await bypassGenrePlugins();
      await restoreBypassedOthers();
      state.connected = false;
      if (HX.toast) HX.toast('Genre FX OFF (bypassed)', 1600);
    }
    render();
  }

  function fmt(k, v) { return k.min < 0 ? (v > 0 ? '+' : '') + v.toFixed(2) : Math.round(v * 100) + '%'; }

  function knob(k, big) {
    const h = HX.h;
    const val = clamp(Number.isFinite(+state[k.id]) ? +state[k.id] : k.def, k.min, k.max);
    const norm = (val - k.min) / (k.max - k.min);
    const valEl = h('span.gen-knob-val', null, fmt(k, val));
    const ring = h('div.dub-dial-ring', { style: { '--deg': (-135 + norm * 270) + 'deg', '--norm': String(norm), '--min-n': '0', '--max-n': '1' } }, h('div.dub-dial-needle', null));
    const dial = h('div.dub-dial.gen-dial' + (big ? '.big' : ''), {
      role: 'slider', tabindex: '0',
      'aria-label': k.label, 'aria-valuemin': String(k.min), 'aria-valuemax': String(k.max), 'aria-valuenow': String(val),
      title: k.label + ' · drag vertically · double-click to reset' + (k.min < 0 ? ' to 0' : ''),
    }, ring);
    const apply = (next) => {
      if (!Number.isFinite(+next)) next = k.def;
      const nv = clamp(+(+next).toFixed(2), k.min, k.max);
      state[k.id] = nv;
      const n = (nv - k.min) / (k.max - k.min);
      ring.style.setProperty('--deg', (-135 + n * 270) + 'deg');
      ring.style.setProperty('--norm', String(n));
      dial.setAttribute('aria-valuenow', String(nv));
      valEl.textContent = fmt(k, nv);
      setPort(k.port, nv);
    };
    dial.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      const startY = e.clientY, startVal = Number.isFinite(+state[k.id]) ? +state[k.id] : k.def;
      const range = k.max - k.min;
      const move = (ev) => apply(startVal + (startY - ev.clientY) * (ev.shiftKey ? 0.0018 : 0.0055) * range);
      /* a cancelled drag (touch taken over, window loses focus) ends too, or the knob keeps following the pointer */
      const up = () => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
        window.removeEventListener('blur', up);
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
      window.addEventListener('pointercancel', up);
      window.addEventListener('blur', up);
    });
    dial.addEventListener('dblclick', (e) => { e.stopPropagation(); apply(k.def); });
    dial.addEventListener('keydown', (e) => {
      const step = (k.max - k.min) / 50;
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); e.stopPropagation(); apply(+state[k.id] + step); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); e.stopPropagation(); apply(+state[k.id] - step); }
      else if (e.key === 'Home' || e.key === 'Delete') { e.preventDefault(); apply(k.def); }
    });
    return h('div.gen-knob' + (big ? '.big' : ''), null, h('span.gen-knob-lbl', null, k.label), dial, valEl);
  }

  function render() {
    const root = _root || document.getElementById('viewDj');
    const g = genre();
    if (!root || !HX.h || HX.djRackMode !== 'genre' || !g) return;
    const h = HX.h;
    /* the plug-in's Program port: 0 = Static, 1..7 = the genre's programs. genre_data.js already lists Static
       first, so only add it when the data lacks it (else Static shows twice and every pill is one program off). */
    const all = g.programs || [];
    const hasStatic = !!(all[0] && /^static$/i.test(all[0].name || ''));
    const progs = (hasStatic ? all : [{ name: 'Static', blurb: 'Only the genre\'s base sound, no motion.' }].concat(all)).slice(0, 8);
    /* the class goes in the selector: a class attribute would replace gen-pill and leave the pill unstyled */
    const pills = progs.map((p, i) => h('button.gen-pill' + (progIdx() === i ? '.active' : ''), {
      type: 'button', title: p.blurb || null, 'aria-pressed': String(progIdx() === i),
      onclick: () => { state.programs[state.genreId] = i; setPort(1, i); render(); },
    }, p.name));

    const menu = typeof HX.djGenresMenu === 'function' ? HX.djGenresMenu(_onSwitch || (() => {}), 'genre', state.genreId) : null;
    const modeSeg = h('div.dj-mode-seg', { role: 'group', 'aria-label': 'DJ Rack Mode' },
      h('button#djModeBtnDj', { type: 'button', onclick: () => { if (_onSwitch) _onSwitch('dj'); } }, 'DJ'),
      menu);

    const status = !state.enabled ? 'Bypassed (OFF)'
      : (state.missing ? 'Genre FX not installed' : (state.connected ? 'Linked · ' + ((link.targets[0] && link.targets[0].name) || state.bus) : 'Click to Link Engine'));

    const top = h('div.dj-top.dub-top.gen-top', null,
      h('div.dj-top-left', null,
        modeSeg,
        h('button#genPowerToggle', {
          type: 'button', class: 'dj-power-btn' + (state.enabled ? ' on' : ''), 'aria-pressed': String(!!state.enabled),
          title: state.enabled ? 'Genre FX is ON — click to bypass and save CPU' : 'Genre FX is OFF by default — click to enable',
          onclick: () => setEnabled(!state.enabled),
        }, h('span.dj-power-dot', { 'aria-hidden': 'true' }), state.enabled ? 'Genre: ON' : 'Genre: OFF'),
        h('span.dj-title.dub-title', null, g.name),
        h('span', {
          class: 'dub-status gen-status ' + (state.enabled && state.connected ? 'on' : ''),
          onclick: () => { if (!state.enabled) setEnabled(true); else if (!state.connected) attachToEngine(); },
        }, status),
        h('select.dj-bus-sel#genBusSel', {
          'aria-label': 'Target Bus',
          onchange: async (e) => {
            state.bus = e.target.value;
            if (state.enabled) { await bypassGenrePlugins(); await restoreBypassedOthers(); await attachToEngine(); }
            render();
          },
        }, BUSES.map(([id, lbl]) => h('option', { value: id, selected: state.bus === id }, 'Bus: ' + lbl)))));

    const bigRow = h('div.gen-panel.gen-big-row', null,
      BIG_KNOBS.map(k => knob(k, true)),
      h('div.gen-opts', null,
        h('label.gen-opt', null, 'Phrase Bars ', h('select#genPhrase', {
          'aria-label': 'Phrase Bars',
          onchange: (e) => { state.phraseIdx = +e.target.value; setPort(3, state.phraseIdx); },
        }, PHRASES.map((p, i) => h('option', { value: String(i), selected: state.phraseIdx === i }, p)))),
        h('label.gen-opt', null, h('input#genKeepLows', {
          type: 'checkbox', checked: state.keepLows ? '' : null,
          onchange: (e) => { state.keepLows = !!e.target.checked; setPort(7, state.keepLows ? 1 : 0); },
        }), ' Keep Lows'),
        h('label.gen-opt', null, 'Split Hz ', h('input#genSplit', {
          type: 'number', min: '60', max: '200', step: '5', value: String(state.splitHz),
          onchange: (e) => { state.splitHz = clamp(+e.target.value || 110, 60, 200); e.target.value = String(state.splitHz); setPort(8, state.splitHz); },
        })),
        h('label.gen-opt', null, 'Ceiling dB ', h('input#genCeiling', {
          type: 'number', min: '-6', max: '0', step: '0.5', value: String(state.ceiling),
          onchange: (e) => { state.ceiling = clamp(+e.target.value, -6, 0); if (!Number.isFinite(state.ceiling)) state.ceiling = -1; e.target.value = String(state.ceiling); setPort(PORT_CEILING, state.ceiling); },
        }))));

    const trims = h('div.gen-panel', null,
      h('div.gen-sec', null, 'Trims (0 = the genre\'s own sound)'),
      h('div.gen-trims', null, TRIMS.map(t => knob(t, false))));

    const actions = h('div.gen-panel.gen-actions', null,
      h('button#genThrow.gen-btn', { type: 'button', title: 'Fire a throw on the next beat', onclick: () => bumpCounter('throw') }, 'Throw'),
      h('button#genTapeStop.gen-btn', { type: 'button', title: 'Tape stop on the next beat, restart on the next bar', onclick: () => bumpCounter('tapeStop') }, 'Tape Stop'),
      h('button#genSnapHome.gen-btn', { type: 'button', title: 'All motion back to the genre\'s base sound', onclick: () => bumpCounter('snapHome') }, 'Snap Home'));

    root.replaceChildren(h('div.dub-wrap.gen-wrap', null,
      top,
      h('div.gen-panel', null, h('p.gen-blurb', null, g.blurb || ''), h('div.gen-pills', { role: 'group', 'aria-label': 'Program' }, pills)),
      bigRow, trims, actions));
  }

  function renderInto(rootEl, onSwitchToDj, genreId) {
    _root = rootEl;
    _onSwitch = onSwitchToDj || null;
    if (genreId && genreId !== state.genreId) {
      const first = !state.genreId;
      state.genreId = genreId;
      const g = genre();
      if (g && g.bus && (first || !state.bus)) state.bus = g.bus;
      if (!state.bus) state.bus = 'master';
      if (state.connected) pushAll();   /* pushAll sends the genre (port 0) too */
    }
    if (!state.bus) state.bus = (genre() && genre().bus) || 'master';
    render();
    if (state.enabled && !state.connected && mcpAlive()) attachToEngine();
    adoptFromSong();
  }

  if (typeof HX.on === 'function') {
    HX.on('live', () => {
      /* engine gone: the link is not live any more (a restarted engine has no record of our plug-in positions) */
      if (!mcpAlive() && state.connected) { state.connected = false; link.targets = []; link.bypassedOthers = []; link.sessionKey = null; render(); }
      if (HX.djRackMode === 'genre' && state.enabled && mcpAlive() && !state.connected) attachToEngine();
    });
    HX.on('session', onSession);
  }

  HX.genres = { state, renderInto, adoptFromSong, attachToEngine, render, setEnabled, portValues };
})();
