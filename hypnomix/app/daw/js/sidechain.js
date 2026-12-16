/* Hypnomix · the sidechain source picker on a device (a compressor keyed from another track, like Live's
   Sidechain section). Shown on every engine plug-in that can take a key (plugin_get_sidechain: canSidechain):
   "Sidechain: none / <track>". Choosing a track calls plugin_set_sidechain (a pre-fader send from that track
   into the plug-in's key input, and the plug-in's own Sidechain switch on); "none" takes the send away.
   It is an op like any other ({param: 'sidechain'}), so ⌘Z puts the previous source back (the engine keeps
   routing out of its own undo history, so undo re-sends the old source). devices.js calls decorate() once per device. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const SC = (HX.sidechain = { info: new Map() });   // trackId|pluginIndex → plugin_get_sidechain entry
  const TAP_OPTIONS = [
    { value: 'pre_fx', label: 'Pre-FX' },
    { value: 'pre_fader', label: 'Pre-Fader (Post-FX)' },
    { value: 'post_fader', label: 'Post-Fader' },
  ];
  SC.TAP_OPTIONS = TAP_OPTIONS;
  const key = (tid, idx) => tid + '|' + idx;
  const pending = new Set();

  SC.available = () => !!(HX.mcp.connected && HX.mcp.has('plugin_set_sidechain') && HX.mcp.has('plugin_get_sidechain'));

  async function read(t, d) {
    const k = key(t.id, d.index);
    if (pending.has(k)) return;
    pending.add(k);
    try {
      const r = await HX.liveEngine.quiet('plugin_get_sidechain', { track_id: t.id, plugin_index: d.index });
      const e = r && r.sidechains && r.sidechains[0];
      const before = JSON.stringify(SC.info.get(k) || null);
      if (e) SC.info.set(k, e); else SC.info.delete(k);
      if (JSON.stringify(e || null) !== before) { if (HX.renderDevices) HX.renderDevices(); }
    } catch (err) { /* an older engine: no picker */ } finally { pending.delete(k); }
  }
  const sourceOf = (e) => (e && e.sources && e.sources[0] && e.sources[0].trackId) || '';
  const tapOf = (e) => (e && e.sources && e.sources[0] && e.sources[0].tap) || 'pre_fader';

  function parseSidechainVal(v) {
    if (v && typeof v === 'object') {
      return { source: String(v.source || ''), tap: String(v.tap || 'pre_fader') };
    }
    return { source: String(v || ''), tap: 'pre_fader' };
  }

  /* the op: value = source route id string OR { source, tap } ('' = none) */
  HX.opHandlers = HX.opHandlers || {};
  /* storeOwned: the store sends it through liveEngine.send (hooked below), not as a region op */
  HX.opHandlers.sidechain = {
    storeOwned: true,
    /* the value carries its tap: a tap-only change (same source) is a real change, and undo puts the old tap back */
    get: (op) => {
      const e = SC.info.get(key(op.trackId, op.key));
      const src = sourceOf(e);
      return src ? { source: src, tap: tapOf(e) } : '';
    },
    apply: (op, v) => {
      const k = key(op.trackId, op.key), e = SC.info.get(k);
      const parsed = parseSidechainVal(v);
      const tap = (v && typeof v === 'object' && v.tap) || (op && op.tap) || tapOf(e) || 'pre_fader';
      if (e) SC.info.set(k, Object.assign({}, e, { sources: parsed.source ? [{ trackId: parsed.source, name: (HX.track(parsed.source) || {}).name || parsed.source, kind: 'send', tap }] : [] }));
      if (HX.renderDevices) HX.renderDevices();
    },
  };
  /* what it calls, for change cards and the log */
  const describe0 = HX.describeOp;
  HX.describeOp = function (op) {
    if (op.param !== 'sidechain') return describe0(op);
    const parsed = parseSidechainVal(op.after);
    const args = { track_id: op.trackId, plugin_index: op.key, source_track_id: parsed.source || 'none' };
    if (op.tap || (op.after && typeof op.after === 'object' && op.after.tap)) {
      args.tap = (op.after && typeof op.after === 'object' && op.after.tap) || op.tap;
    }
    return { tool: 'plugin_set_sidechain', args };
  };
  /* the store sends ops it does not know through liveEngine.send: take ours there */
  function hook() {
    const L = HX.liveEngine; if (!L || L._scHooked) return;
    const prev = L.send;
    L.send = function (op, value) {
      if (op.param !== 'sidechain') return prev.apply(this, arguments);
      const t = HX.track(op.trackId);
      const parsed = parseSidechainVal(value);
      const tap = (value && typeof value === 'object' && value.tap) || (op && op.tap) || null;   /* the value's own tap first: undo sends the old one */
      const args = { track_id: op.trackId, plugin_index: op.key, source_track_id: parsed.source || 'none' };
      if (tap && parsed.source) args.tap = tap;
      if (!HX.mcp.connected || !t || !t.real) { HX.log('mock', 'plugin_set_sidechain ' + JSON.stringify(args)); return Promise.resolve(); }
      return HX.mcp.call('plugin_set_sidechain', args)
        .catch((err) => {
          if (args.tap && err && (err.code === -32602 || /unknown argument/i.test(String(err.message || '')))) {
            const fallback = { track_id: args.track_id, plugin_index: args.plugin_index, source_track_id: args.source_track_id };
            return HX.mcp.call('plugin_set_sidechain', fallback);
          }
          throw err;
        })
        .then((r) => { if (r && r.sidechain) SC.info.set(key(op.trackId, op.key), r.sidechain); if (HX.renderDevices) HX.renderDevices(); return r; });
    };
    L._scHooked = true;
  }
  hook();
  HX.on('live', hook);
  HX.on('session', () => SC.info.clear());

  function findSidechainFilterParams(d) {
    const params = (d && Array.isArray(d.params)) ? d.params : [];
    const found = { hpf: null, lpf: null, gain: null };
    params.forEach((p, idx) => {
      if (!p) return;
      const n = String(p.n || p.label || p.name || '').toLowerCase();
      if (!found.hpf && /(sc|sidechain|key).*?(hpf|high[\s-]?pass|hp\b)|^hpf$/i.test(n)) found.hpf = { p, idx };
      else if (!found.lpf && /(sc|sidechain|key).*?(lpf|low[\s-]?pass|lp\b)|^lpf$/i.test(n)) found.lpf = { p, idx };
      else if (!found.gain && /(sc|sidechain|key).*?(gain|level|trim)/i.test(n)) found.gain = { p, idx };
    });
    return found;
  }

  function makeScParamSlider(t, d, entry, shortLabel, unitFallback) {
    const p = entry.p;
    const min = typeof p.min === 'number' ? p.min : 0;
    const max = typeof p.max === 'number' ? p.max : 1;
    const cur = typeof p.v === 'number' ? p.v : min;
    const step = (max - min) > 50 ? 1 : Math.max(1e-4, (max - min) / 100);   /* min === max: never step="0" */
    const valSpan = h('span.sc-param-val', null, Math.round(cur * 10) / 10 + (p.unit || unitFallback || ''));
    const inp = h('input.sc-param-rng', {
      type: 'range',
      min: String(min),
      max: String(max),
      step: String(step),
      value: String(cur),
      'aria-label': d.name + ' Sidechain ' + shortLabel,
    });
    const di = t && Array.isArray(t.devices) ? t.devices.indexOf(d) : d.index;
    const devPos = di >= 0 ? di : d.index;
    const opBase = { trackId: t.id, param: 'devParam', key: [devPos, entry.idx], realIndex: p.realIndex };
    let beforeVal = cur;
    inp.addEventListener('pointerdown', () => { beforeVal = typeof p.v === 'number' ? p.v : cur; });
    inp.addEventListener('input', () => {
      const nv = Number(inp.value);
      valSpan.textContent = Math.round(nv * 10) / 10 + (p.unit || unitFallback || '');
      if (HX.live) HX.live(opBase, nv);
    });
    inp.addEventListener('change', () => {
      const nv = Number(inp.value);
      if (HX.commit) HX.commit(d.name + ' SC ' + shortLabel, [Object.assign({}, opBase, { before: beforeVal, after: nv })]);
      beforeVal = nv;
    });
    return h('label.sc-param', null, h('span', null, shortLabel), inp, valSpan);
  }

  SC.decorate = function (t, d, body) {
    if (!d.real || !t.real || !SC.available()) return;
    const e = SC.info.get(key(t.id, d.index));
    if (!e) { read(t, d); return; }
    if (!e.canSidechain) return;
    const cur = sourceOf(e);
    const curTap = tapOf(e);
    const sel = h('select.sc-src', { 'aria-label': 'Sidechain source for ' + d.name, 'data-info': d.name + ' · Sidechain: the track that keys it' });
    sel.append(h('option', { value: '' }, 'none'));
    const own = HX.groups && HX.groups.ofMember(t);   /* its own group bus: the engine refuses (feedback) */
    HX.allTracks().filter((x) => x.real && x.id !== t.id && !x.isMaster && !(own && own.busId === x.id)).forEach((x) => {
      const o = h('option', { value: x.id }, x.name);
      if (x.id === cur) o.selected = true;
      sel.append(o);
    });
    if (cur && !HX.track(cur)) sel.append(h('option', { value: cur, selected: true }, (e.sources[0].name || cur)));

    const tapSel = h('select.sc-tap', { 'aria-label': 'Sidechain tap point for ' + d.name, 'data-info': 'Sidechain tap point: Pre-FX, Pre-Fader (Post-FX), or Post-Fader' });
    TAP_OPTIONS.forEach((opt) => {
      const o = h('option', { value: opt.value }, opt.label);
      if (opt.value === curTap) o.selected = true;
      tapSel.append(o);
    });
    tapSel.disabled = !cur;

    const commitSc = () => {
      const v = sel.value, src = HX.track(v), tap = tapSel.value || 'pre_fader';
      tapSel.disabled = !v;
      HX.edit({ trackId: t.id, param: 'sidechain', key: d.index, tap }, v ? { source: v, tap } : '', d.name + ' on ' + t.name + ' keyed from ' + (src ? src.name + ' (' + tap + ')' : 'nothing'));
    };
    sel.addEventListener('change', commitSc);
    tapSel.addEventListener('change', () => { if (sel.value) commitSc(); });

    const sw = e.switch ? h('span.sc-sw' + (e.switch.on ? '.on' : ''), { 'data-info': 'The plug-in’s own “' + e.switch.label + '” switch: ' + (e.switch.on ? 'on (it listens to the key)' : 'off (it listens to its own track)') }, e.switch.on ? 'key on' : 'key off') : null;
    body.append(h('div.sc-row', null, h('span.label', null, 'Sidechain'), sel, tapSel, sw));

    /* Sidechain HPF / LPF / Gain controls when exposed by upgraded compressor ports (e.g. a-comp) */
    const scParams = findSidechainFilterParams(d);
    if (scParams.hpf || scParams.lpf || scParams.gain) {
      const controls = [];
      if (scParams.hpf) controls.push(makeScParamSlider(t, d, scParams.hpf, 'HPF', ' Hz'));
      if (scParams.lpf) controls.push(makeScParamSlider(t, d, scParams.lpf, 'LPF', ' Hz'));
      if (scParams.gain) controls.push(makeScParamSlider(t, d, scParams.gain, 'Gain', ' dB'));
      body.append(h('div.sc-eq-row', null, ...controls));
    }
  };
})();
