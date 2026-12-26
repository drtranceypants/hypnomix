/* Hypnomix · bottom panel: the selected track's device chain (left to right, Live-style),
   or the selected clip's detail. Knobs are CSS conic arcs; curves are drawn on canvas.
   On the engine's session the chain is the track's real plug-ins: knobs set their parameters
   (plugin_set_parameter_by_index_value), the light bypasses (plugin_set_enabled), drag a title to move a device
   (plugin_reorder), × twice removes it (plugin_remove), + adds one from the engine's list. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const plugName = (n) => (HX.plugName ? HX.plugName(n) : String(n));   // our plug-ins read "HypnoMix …" (util.js)
  const plugMaker = (p) => (HX.plugMaker ? HX.plugMaker(p) : p.creator || p.maker || '');
  let root, headT, chain, tabs, chainsBtn, macrosBtn, knobRefs = [], knobRefMap = new Map(), devResizeObs = null;
  function addKnobRef(ref) {
    knobRefs.push(ref);
    const key = ref.di + ':' + ref.pi;
    let list = knobRefMap.get(key);
    if (!list) { list = []; knobRefMap.set(key, list); }
    list.push(ref);
  }
  function syncKnobRef(di, pi) {
    const list = knobRefMap.get(di + ':' + pi);
    if (!list) return;
    for (let i = 0; i < list.length; i++) list[i].sync();
  }

  const SVG_NS = 'http://www.w3.org/2000/svg';
  function svgNode(tag, attrs, kids) {
    if (typeof document === 'undefined' || typeof document.createElementNS !== 'function') return null;
    const el = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const k in attrs) {
        if (attrs[k] != null) el.setAttribute(k, String(attrs[k]));
      }
    }
    if (kids) {
      for (let i = 0; i < kids.length; i++) {
        if (kids[i]) el.appendChild(kids[i]);
      }
    }
    return el;
  }

  let knobTicksProto = null;
  function makeKnobTicks() {
    if (typeof document === 'undefined' || typeof document.createElementNS !== 'function') return null;
    if (!knobTicksProto) {
      const lines = [];
      for (let i = 0; i < 11; i++) {
        const deg = -135 + i * 27;
        const rad = (deg * Math.PI) / 180;
        const maj = i === 0 || i === 5 || i === 10;
        const r1 = maj ? 15.2 : 16.4;
        const r2 = maj ? 19.2 : 19.0;
        const sx = Math.sin(rad);
        const cy = -Math.cos(rad);
        lines.push(svgNode('line', {
          class: maj ? 'kt maj' : 'kt',
          x1: (20 + sx * r1).toFixed(2),
          y1: (20 + cy * r1).toFixed(2),
          x2: (20 + sx * r2).toFixed(2),
          y2: (20 + cy * r2).toFixed(2),
        }));
      }
      knobTicksProto = svgNode('svg', {
        class: 'knob-ticks',
        width: '40',
        height: '40',
        viewBox: '0 0 40 40',
        'aria-hidden': 'true',
        focusable: 'false',
      }, lines);
    }
    return knobTicksProto ? knobTicksProto.cloneNode(true) : null;
  }

  function makeMicroIcon(shapes, size) {
    const s = size || 12;
    const kids = shapes.map((sh) => svgNode(sh[0], sh[1]));
    return svgNode('svg', {
      class: 'hx-ico',
      viewBox: '0 0 ' + s + ' ' + s,
      width: s,
      height: s,
      fill: 'none',
      stroke: 'currentColor',
      'stroke-width': s > 14 ? '1.5' : '1.35',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      'aria-hidden': 'true',
      focusable: 'false',
    }, kids);
  }

  const CLIP_TAB_SHAPES = {
    sample: [
      ['path', { d: 'M1.5 5v2M3.75 3.2v5.6M6 1.8v8.4M8.25 3.2v5.6M10.5 5v2' }],
    ],
    trans: [
      ['path', { d: 'M1.5 8.5h1.8l1.3-6 1.6 7 1.3-4.3 1 3.3h2' }],
    ],
    tune: [
      ['path', { d: 'M3.5 2v3a2.5 2.5 0 0 0 5 0V2M6 7.5v2.8M4.5 10.3h3' }],
    ],
    env: [
      ['path', { d: 'M1.5 9.5L4.2 3.5L7.8 6.8L10.5 2.5' }],
      ['circle', { cx: '4.2', cy: '3.5', r: '1.1', fill: 'currentColor', stroke: 'none' }],
      ['circle', { cx: '7.8', cy: '6.8', r: '1.1', fill: 'currentColor', stroke: 'none' }],
    ],
    fx: [
      ['path', { d: 'M1.5 3.5h1.7M6.3 3.5h4.2M1.5 8.5h4.2M8.8 8.5h1.7' }],
      ['circle', { cx: '4.7', cy: '3.5', r: '1.3' }],
      ['circle', { cx: '7.3', cy: '8.5', r: '1.3' }],
    ],
  };

  function makeClipTabIcon(id) {
    const shapes = CLIP_TAB_SHAPES[id];
    return shapes ? makeMicroIcon(shapes, 12) : null;
  }

  function makeEmptyRackIcon() {
    return makeMicroIcon([
      ['rect', { x: '2.5', y: '3.5', width: '19', height: '7', rx: '1.5' }],
      ['rect', { x: '2.5', y: '13.5', width: '19', height: '7', rx: '1.5' }],
      ['circle', { cx: '6.5', cy: '7', r: '1.1' }],
      ['path', { d: 'M10.5 7h7' }],
      ['circle', { cx: '6.5', cy: '17', r: '1.1' }],
      ['path', { d: 'M10.5 17h7' }],
    ], 24);
  }

  function deviceCategory(d) {
    if (!d) return 'mod';
    const k = String(d.kind || '').toLowerCase();
    const n = String(d.name || '').toLowerCase();
    if (k === 'midifx' || k === 'midi_fx' || k === 'midi-fx') return 'midifx';
    if (k === 'comp' || k === 'limiter' || k === 'deess' || k === 'dynamics' || k === 'gate' || k === 'expander') return 'dynamics';
    if (k === 'eq' || k === 'filter') return 'eq';
    if (k === 'reverb' || k === 'delay' || k === 'space') return 'space';
    if (k === 'sat' || k === 'saturator' || k === 'drive' || k === 'distortion') return 'sat';
    if (k === 'mod' || k === 'lfo' || k === 'chorus' || k === 'flanger' || k === 'phaser') return 'mod';
    if (k === 'instrument' || k === 'inst' || k === 'synth' || k === 'sampler' || k === 'drum_rack' || d.isInstrument) return 'inst';
    if (/\b(midi[\s_-]*fx|arpeggiator|chord|scale|note\s*length|microtuner|midi\s*(?:velocity|pitch|random|echo|cc|mpe|monitor))\b/.test(n)) return 'midifx';
    if (/\b(comp\w*|limit\w*|gate|expander|de-?ess\w*|dyn\w*|maxim\w*|sidechain|transient|drum\s*buss)\b/.test(n)) return 'dynamics';
    if (/\b(eq|eq8|equaliz\w*|filter|pass|hpf|lpf|tilt|shelf)\b/.test(n)) return 'eq';
    if (/\b(reverb\w*|conv\w*|delay|echo|space|plate|hall|room|spring|shimmer|ambient|chamber|slapback|looper)\b/.test(n)) return 'space';
    if (/\b(sat\w*|dist\w*|drive|overdrive|fuzz|amp|tape|tube|warm\w*|crunch|clipper|bitcrush\w*|lo-?fi|console|exciter)\b/.test(n)) return 'sat';
    if (/\b(chorus|flang\w*|phas\w*|trem\w*|vibr\w*|lfo|rotar\w*|mod\w*|entrancer|turnaround|ring\s*mod|auto[\s-]*pan|shifter|vocoder|tuner|ensemble|detune)\b/.test(n)) return 'mod';
    if (/\b(synth\w*|piano|drum[\s_-]*rack|sampler|simpler|sfizz|instrument|bass|keys|organ|pad|strings|brass|fluidsynth|clean\s*kit)\b/.test(n)) return 'inst';
    if (k === 'hx') return 'mod';
    return 'eq';
  }
  HX.deviceCategory = deviceCategory;

  const QUICK_STARTERS = [
    {
      id: 'eq',
      label: '+ EQ',
      info: 'Add stock EQ to this track',
      exact: /^ace\s+eq$/i,
      uid: 'urn:ardour:a-eq',
      match: /\b(eq|equaliz\w*)\b/i,
      fallback: {
        name: 'ACE EQ',
        params: [
          { n: 'Low', v: 0, min: -15, max: 15, unit: 'dB', def: 0 },
          { n: 'Mid', v: 0, min: -15, max: 15, unit: 'dB', def: 0 },
          { n: 'High', v: 0, min: -15, max: 15, unit: 'dB', def: 0 },
          { n: 'Out', v: 0, min: -12, max: 12, unit: 'dB', def: 0 },
        ],
      },
    },
    {
      id: 'comp',
      label: '+ Compressor',
      info: 'Add stock Compressor to this track',
      exact: /^ace\s+compressor$/i,
      uid: 'urn:ardour:a-comp',
      match: /\b(compressor|comp)\b/i,
      fallback: {
        name: 'ACE Compressor',
        params: [
          { n: 'Thresh', v: -18, min: -48, max: 0, unit: 'dB', def: -18 },
          { n: 'Ratio', v: 3, min: 1, max: 20, unit: ':1', def: 3 },
          { n: 'Attack', v: 10, min: 0.1, max: 100, unit: 'ms', def: 10 },
          { n: 'Release', v: 80, min: 10, max: 500, unit: 'ms', def: 80 },
        ],
      },
    },
    {
      id: 'reverb',
      label: '+ Reverb',
      info: 'Add stock Reverb to this track',
      exact: /^ace\s+reverb$/i,
      uid: 'urn:ardour:a-reverb',
      match: /\breverb\b/i,
      fallback: {
        name: 'ACE Reverb',
        params: [
          { n: 'Room', v: 50, min: 0, max: 100, unit: '%', def: 50 },
          { n: 'Decay', v: 1.8, min: 0.2, max: 8, unit: 's', def: 1.8 },
          { n: 'Wet', v: 25, min: 0, max: 100, unit: '%', def: 25 },
        ],
      },
    },
  ];

  function findQuickStarterPlugin(spec, isLive) {
    const pool = isLive ? ((HX.liveEngine && HX.liveEngine.plugins) || []) : (HX.MOCK_FX_PLUGINS || []);
    const fx = pool.filter((p) => p && !p.isInstrument && !p.needsMidiInput);
    const hit = fx.find((p) => (p.uniqueId && p.uniqueId === spec.uid) || (p.pluginId && p.pluginId.includes(spec.uid)) || spec.exact.test(String(p.name || '')))
      || fx.find((p) => spec.match.test(String(p.name || '')) && /^ace\b|^hypnomix\b/i.test(String(p.name || '')))
      || fx.find((p) => spec.match.test(String(p.name || '')));
    if (hit) return hit;
    return isLive ? null : spec.fallback;
  }

  /* ── live device displays (gated on engine tools device_watch, device_unwatch, device_response) ── */
  const MAX_WATCH = 4;
  const DYN_BLOCKS = 60;          /* 60 * 50 ms = 3.0 s scrolling trace */
  const PEAK_HOLD_MS = 400;
  const PEAK_FALL_DB_S = 24;
  const RESP_DEBOUNCE_MS = 150;
  const watched = new Map();      /* "route/index" -> { route, device, kind } */
  const tapState = new Map();     /* "route/index" -> { kind, pre, post, peak, peakAt, blocks, lastAt } */
  const respTimers = new Map();   /* "route/index" -> timeout id */
  let liveRolling = false;
  let rafId = null;

  function tapsAvailable() {
    return !!(HX.mcp && HX.mcp.connected && HX.mcp.tools && HX.mcp.tools.length &&
      HX.mcp.has('device_watch') && HX.mcp.has('device_unwatch') && HX.mcp.has('device_response'));
  }

  function tapKind(d) {
    if (!d) return null;
    if (d.kind === 'eq' || d.kind === 'sat') return 'spectrum';
    if (d.kind === 'comp' || d.kind === 'limiter') return 'dynamics';
    if (d.kind === 'plugin') {
      const n = String(d.name || '');
      if (/\b(delay|reverb|utility)\b/i.test(n)) return null;
      if (/\b(ace\s+eq|eq|equaliz\w*|saturat\w*)\b/i.test(n)) return 'spectrum';
      if (/\b(ace\s+compressor|ace\s+expander|compressor|expander|limiter)\b/i.test(n)) return 'dynamics';
    }
    return null;
  }

  function devKey(t, d) {
    return t.id + '/' + (d.real ? d.index : d.id);
  }

  function unwatchAll(useBeacon) {
    for (const [k, w] of watched.entries()) {
      watched.delete(k); tapState.delete(k);
      if (useBeacon && HX.mcp && HX.mcp.beacon) {
        HX.mcp.beacon('device_unwatch', { route: w.route, device: w.device });
      } else if (HX.mcp && HX.mcp.call) {
        HX.mcp.call('device_unwatch', { route: w.route, device: w.device }, { quiet: true }).catch(() => {});
      }
    }
  }

  function syncWatches(t) {
    if (!tapsAvailable() || S.ui.bottom !== 'devices' || !t || !t.real || (typeof document !== 'undefined' && document.hidden)) {
      unwatchAll(false);
      return;
    }
    const want = new Map();
    for (const d of (t.devices || [])) {
      if (want.size >= MAX_WATCH) break;
      const k = tapKind(d);
      if (!k || !d.real) continue;
      want.set(devKey(t, d), { route: t.id, device: d.index, kind: k });
    }
    for (const [key, w] of watched.entries()) {
      if (!want.has(key)) {
        watched.delete(key); tapState.delete(key);
        HX.mcp.call('device_unwatch', { route: w.route, device: w.device }, { quiet: true }).catch(() => {});
      }
    }
    for (const [key, w] of want.entries()) {
      if (!watched.has(key) && watched.size < MAX_WATCH) {
        watched.set(key, w);
        HX.mcp.call('device_watch', { route: w.route, device: w.device, kinds: [w.kind] }, { quiet: true }).catch(() => {});
      }
    }
  }

  function fetchResponse(t, d, cv) {
    if (!tapsAvailable() || !t || !t.real || !d || !d.real || d._noResp) return;
    if (tapKind(d) !== 'spectrum') return;
    HX.mcp.call('device_response', { route: t.id, device: d.index }, { quiet: true }).then((r) => {
      if (r && Array.isArray(r.freqs) && Array.isArray(r.db) && r.freqs.length && r.db.length) {
        d._resp = { freqs: r.freqs, db: r.db };
        if (cv && cv.isConnected) drawViz(cv, d, t);
      }
    }).catch((e) => {
      if (e && /no response/i.test(String(e.message || e))) d._noResp = true;
    });
  }

  function scheduleResponseFetch(t, d, cv) {
    if (!tapsAvailable() || !t || !t.real || !d || !d.real || d._noResp) return;
    if (tapKind(d) !== 'spectrum') return;
    const key = devKey(t, d);
    clearTimeout(respTimers.get(key));
    respTimers.set(key, setTimeout(() => {
      respTimers.delete(key);
      fetchResponse(t, d, cv);
    }, RESP_DEBOUNCE_MS));
  }

  function onMeterFrame(m) {
    if (!tapsAvailable() || !m || m.type !== 'meters') return;
    const wasRolling = liveRolling;
    liveRolling = !!m.rolling;
    if (!liveRolling) {
      if (tapState.size) tapState.clear();
      if (wasRolling) scheduleDraw();
      return;
    }
    if (!m.devices || typeof m.devices !== 'object') {
      if (wasRolling !== liveRolling) scheduleDraw();
      return;
    }
    const now = typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
    let updated = false;
    for (const key of Object.keys(m.devices)) {
      if (!watched.has(key)) continue;
      const p = m.devices[key];
      if (!p || typeof p !== 'object') continue;
      if (Array.isArray(p.pre) || Array.isArray(p.post)) {
        const st = tapState.get(key) || { kind: 'spectrum', pre: null, post: null, peak: new Array(64).fill(-120), peakAt: new Array(64).fill(0), lastAt: now };
        const dt = Math.max(0, (now - (st.lastAt || now)) / 1000);
        st.pre = Array.isArray(p.pre) ? p.pre : st.pre;
        st.post = Array.isArray(p.post) ? p.post : st.post;
        if (st.post) {
          for (let i = 0; i < Math.min(64, st.post.length); i++) {
            const v = Number.isFinite(st.post[i]) ? st.post[i] : -120;
            if (v >= st.peak[i]) {
              st.peak[i] = v;
              st.peakAt[i] = now;
            } else if (now - st.peakAt[i] > PEAK_HOLD_MS) {
              st.peak[i] = Math.max(v, st.peak[i] - PEAK_FALL_DB_S * dt);
            }
          }
        }
        st.lastAt = now;
        tapState.set(key, st);
        updated = true;
      } else if (Array.isArray(p.blocks) || typeof p.in_rms === 'number') {
        const st = tapState.get(key) || { kind: 'dynamics', blocks: [], lastAt: now };
        const incoming = Array.isArray(p.blocks) ? p.blocks : [p];
        for (const b of incoming) {
          if (b && typeof b === 'object') st.blocks.push(b);
        }
        if (st.blocks.length > DYN_BLOCKS) st.blocks.splice(0, st.blocks.length - DYN_BLOCKS);
        st.lastAt = now;
        tapState.set(key, st);
        updated = true;
      }
    }
    if (updated || (wasRolling !== liveRolling)) scheduleDraw();
  }

  function scheduleDraw() {
    if (typeof document !== 'undefined' && document.hidden) return;
    if (rafId != null) return;
    rafId = requestAnimationFrame(() => {
      rafId = null;
      if (typeof document !== 'undefined' && document.hidden) return;
      redrawLive();
    });
  }

  function redrawLive() {
    if (!chain || S.ui.bottom !== 'devices') return;
    const t = HX.track(S.ui.trackId);
    if (!t) return;
    const kids = chain.children || chain.childNodes || [];
    for (let i = 0; i < kids.length; i++) {
      const el = kids[i];
      if (el && el._viz && el._viz.cv && el._viz.cv.isConnected) {
        drawViz(el._viz.cv, el._viz.d, t);
      }
    }
  }

  HX.on('meter-frame', onMeterFrame);
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        if (rafId != null && typeof cancelAnimationFrame === 'function') { cancelAnimationFrame(rafId); rafId = null; }
        if (lfoRaf != null && typeof cancelAnimationFrame === 'function') { cancelAnimationFrame(lfoRaf); lfoRaf = null; }
        unwatchAll(false);   /* no taps cost the engine while nobody can see them; showing the tab again watches again */
      } else {
        const t = HX.track(S.ui.trackId);
        syncWatches(t);
        scheduleDraw();
        if (chain && S.ui.bottom === 'devices' && chain.querySelectorAll && chain.querySelectorAll('canvas.lfo-cv').length) {
          startLfoAnim();
        }
      }
    });
  }
  if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('pagehide', () => unwatchAll(true));
  }

  HX.liveDevices = {
    MAX_WATCH,
    tapsAvailable,
    tapKind,
    watched,
    tapState,
    isRolling: () => liveRolling,
    lfoAnimRunning: () => lfoRaf != null,      /* the modulator cards are asking for animation frames right now */
    onMeterFrame,
    syncWatches,
    fetchResponse,
    scheduleResponseFetch,
    unwatchAll,
  };

  HX.mountDevices = function () {
    root = HX.$('#devices');
    root.innerHTML = '';
    headT = h('div.t');
    chainsBtn = h('button.rack-chains-toggle', {
      type: 'button',
      'aria-pressed': 'false',
      'data-info': 'Toggle parallel effect rack chains (Dry/Wet, Mute, Solo, Gain, Pan, Chain Selector, Zones)',
      onclick: () => {
        const t = HX.track(S.ui.trackId);
        if (t && HX.racks && HX.racks.isSupported(t)) HX.racks.toggleOpen(t);
      },
    }, 'Chains');
    macrosBtn = h('button.rack-chains-toggle.rack-macros-toggle', {
      type: 'button',
      'aria-pressed': 'false',
      'data-info': 'Toggle 1–16 Macro Knob Bank & Macro Variations for this track',
      onclick: () => {
        const t = HX.track(S.ui.trackId);
        if (t && HX.macros && HX.macros.toggleOpen) HX.macros.toggleOpen(t);
      },
    }, 'Macros');
    tabs = h('div.seg', null,
      h('button', { 'data-b': 'devices', onclick: () => { S.ui.bottom = 'devices'; render(); }, 'data-info': 'Device chain of the selected track' }, 'Devices'),
      h('button', { 'data-b': 'clip', onclick: () => { S.ui.bottom = 'clip'; render(); }, 'data-info': 'Detail of the selected clip' }, 'Clip'));
    root.append(h('div.dev-head', null, headT, h('span.sub#devSub'), h('span', { style: { marginLeft: 'auto' } }), macrosBtn, chainsBtn, HX.fxChains ? HX.fxChains.makeButton() : null, tabs));
    chain = h('div.dev-chain');
    root.append(chain);
    chain.addEventListener('contextmenu', (e) => {
      if (e.defaultPrevented || !HX.openContextMenu) return;
      if (e.target && e.target.closest && e.target.closest('input, textarea, select, canvas, button, .dev, .dev-t, .dev-b, .rack-macros-panel, .rack-chains-panel')) return;
      const t = HX.track ? HX.track(S.ui && S.ui.trackId) : null;
      if (!t || (S.ui && S.ui.bottom !== 'devices')) return;
      e.preventDefault();
      HX.openContextMenu(e.clientX, e.clientY, [
        { header: t.name + ' · Device Rack' },
        HX.askAIForSelection && { label: '✦ Ask AI about ' + t.name + '…', run: () => HX.askAIForSelection({ kind: 'track', track: t }) },
        { sep: true },
        HX.openDevicePicker && { label: 'Add Plug-in / Device…', run: () => HX.openDevicePicker(t, chain) },
        HX.modularPlugin && { label: 'Open Modular Rack Plug-in', run: () => HX.modularPlugin.open({ mode: 'half' }) },
        { sep: true },
        !t.isMaster && HX.macros && typeof HX.macros.toggleOpen === 'function' && { label: 'Toggle Macro Knobs (1–16)', run: () => HX.macros.toggleOpen(t) },
        HX.racks && HX.racks.isSupported && HX.racks.isSupported(t) && { label: 'Toggle Parallel Rack Chains', run: () => HX.racks.toggleOpen(t) },
        { sep: true },
        HX.gainStaging && { label: 'Gain Staging & Headroom…', kbd: '⌥⇧W', run: () => HX.gainStaging.open() },
        HX.sendMatrix && { label: 'Send & Sidechain Matrix…', kbd: '⌥⇧Y', run: () => HX.sendMatrix.open() },
        !t.isMaster && !t.isReturn && { label: t.frozen ? 'Unfreeze Track' : 'Freeze Track', checked: !!t.frozen, run: () => (HX.toggleFreeze ? HX.toggleFreeze(t) : HX.edit({ trackId: t.id, param: 'frozen' }, !t.frozen, (t.frozen ? 'Unfreeze ' : 'Freeze ') + t.name)) },
      ], t.name + ' device rack options');
    });
    const hasPluginDrag = (e) => {
      if (HX._dragPlugin) return true;
      const types = e.dataTransfer && e.dataTransfer.types;
      if (!types) return false;
      const list = typeof types.includes === 'function' ? types : Array.from(types);
      return list.includes('application/x-hx-plugin') || list.includes('application/x-hypnomix-plugin');
    };
    const onPlugDragOver = (e) => {
      if (!hasPluginDrag(e)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
      chain.classList.add('drop-plug');
    };
    const onPlugDragLeave = (e) => {
      if (!e.relatedTarget || !root.contains(e.relatedTarget)) chain.classList.remove('drop-plug');
    };
    const onPlugDrop = (e) => {
      if (!hasPluginDrag(e)) return;
      e.preventDefault();
      chain.classList.remove('drop-plug');
      let info = HX._dragPlugin || null;
      HX._dragPlugin = null;
      if (!info) {
        let raw = '';
        try {
          raw = e.dataTransfer.getData('application/x-hx-plugin') || e.dataTransfer.getData('application/x-hypnomix-plugin');
        } catch (_) {}
        if (!raw) return;
        try { info = JSON.parse(raw); } catch (_) { return; }
      }
      const t = HX.track(S.ui.trackId);
      if (!t || !info) return;
      const catalog = HX.mcp.connected ? (HX.liveEngine.plugins || []) : (HX.MOCK_FX_PLUGINS || []);
      const found = catalog.find((p) => (info.uniqueId && p.uniqueId === info.uniqueId)
        || (info.pluginId && p.pluginId === info.pluginId)
        || (info.name && p.name === info.name)) || info;
      if (HX.mcp.connected && HX.liveEngine && HX.liveEngine.addPlugin) {
        HX.liveEngine.addPlugin(t, found);
      } else if (HX.liveEngine && HX.liveEngine.addPlugin) {
        HX.liveEngine.addPlugin(t, found);
      }
    };
    root.addEventListener('dragover', onPlugDragOver);
    root.addEventListener('dragleave', onPlugDragLeave);
    root.addEventListener('drop', onPlugDrop);
    let vizRaf = 0;
    const syncDensity = () => {
      if (!root || !root.dataset) return 'normal';
      const rh = root.clientHeight || (root.getBoundingClientRect ? root.getBoundingClientRect().height : 0) || 220;
      const density = rh >= 176 ? 'normal' : rh >= 128 ? 'compact' : 'skinny';
      if (root.dataset.density !== density) root.dataset.density = density;
      return density;
    };
    const syncDevScale = () => {
      const density = syncDensity();
      if (!chain || !chain.style || !chain.style.setProperty) return;
      const ch = chain.clientHeight || 195;
      const uiSc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
      const headH = Math.round((density === 'skinny' ? 18 : density === 'compact' ? 19 : 24) * Math.min(1.25, uiSc));
      const scRowH = Math.round(26 * Math.min(1.25, uiSc));
      const padH = density === 'skinny' ? 6 : density === 'compact' ? 10 : 14;
      const labelAndValPerRow = density === 'skinny' ? 6 : density === 'compact' ? 30 : 40;
      const rowGapPx = density === 'skinny' ? 2 : density === 'compact' ? 4 : 6;
      const knobMax = density === 'skinny' ? 24 : density === 'compact' ? 30 : 46;
      const calcMetrics = (extraH, rowCap) => {
        /* Inner vertical space actually available inside .params after card title, optional sidechain bar, group header, and padding */
        const innerH = Math.max(36, ch - headH - extraH - padH);
        const maxRows = density === 'skinny'
          ? (innerH >= 48 ? 2 : 1)
          : density === 'compact'
            ? (innerH >= 96 ? 2 : 1)
            : (innerH >= 196 ? 3 : innerH >= 116 ? 2 : 1);
        const effRows = rowCap ? Math.max(1, Math.min(rowCap, maxRows)) : maxRows;
        const rowGaps = Math.max(0, effRows - 1) * rowGapPx;
        const availForKnobs = Math.max(18, innerH - effRows * labelAndValPerRow - rowGaps);
        const knobPx = HX.clamp(Math.floor(availForKnobs / effRows), 18, knobMax);
        const sc = HX.clamp(innerH / 156, 0.62, 1.65);
        const colW = Math.round(HX.clamp(Math.max(knobPx + 24, 62 * Math.min(1.12, uiSc) * Math.min(1.15, Math.max(0.84, sc))), 58, 92));
        return { innerH, maxRows, effRows, knobPx, sc, colW };
      };
      const base = calcMetrics(0, 0);
      chain.style.setProperty('--dev-scale', base.sc.toFixed(3));
      chain.style.setProperty('--dev-knob', base.knobPx.toFixed(1) + 'px');
      chain.style.setProperty('--dev-rows', String(base.maxRows));
      chain.style.setProperty('--dev-col-w', base.colW + 'px');
      if (chain.querySelectorAll) {
        const cards = chain.querySelectorAll('.dev');
        cards.forEach((card) => {
          const cardHasSc = !!(card.querySelector && card.querySelector('.dev-sc-row:not([hidden]), .sc-row:not([hidden])'));
          const cardHasPg = !!(card.querySelector && card.querySelector('.pgroup > .pg-h'));
          const extraH = (cardHasSc ? scRowH : 0) + (cardHasPg && density !== 'skinny' ? 18 : 0);
          const paramLists = card.querySelectorAll ? Array.from(card.querySelectorAll('.params')) : [];
          const readMaxRows = (ps) => {
            const attr = (ps.dataset && ps.dataset.maxRows) || (ps.getAttribute && ps.getAttribute('data-max-rows')) || (ps.attrs && ps.attrs['data-max-rows']);
            const raw = attr ? parseInt(attr, 10) : 0;
            if (raw > 0) return raw;
            const n = (ps.children && ps.children.length) || (ps.kids && ps.kids.length) || 0;
            return n <= 3 ? 1 : n <= 4 ? 2 : 3;
          };
          let cardWantRows = 0;
          paramLists.forEach((ps) => {
            const want = readMaxRows(ps);
            if (want > cardWantRows) cardWantRows = want;
          });
          const m = (extraH || cardWantRows) ? calcMetrics(extraH, cardWantRows) : base;
          if (card.style && card.style.setProperty) {
            if (extraH || (cardWantRows && m.knobPx !== base.knobPx) || m.sc !== base.sc) {
              card.style.setProperty('--dev-scale', m.sc.toFixed(3));
              card.style.setProperty('--dev-knob', m.knobPx.toFixed(1) + 'px');
              card.style.setProperty('--dev-rows', String(m.effRows));
              card.style.setProperty('--dev-col-w', m.colW + 'px');
            } else if (card.style.removeProperty) {
              card.style.removeProperty('--dev-scale');
              card.style.removeProperty('--dev-knob');
              card.style.removeProperty('--dev-rows');
              card.style.removeProperty('--dev-col-w');
            }
          }
          paramLists.forEach((ps) => {
            const want = readMaxRows(ps);
            if (ps.style && ps.style.setProperty) {
              ps.style.setProperty('--eff-rows', String(Math.max(1, Math.min(want, m.maxRows))));
            }
          });
        });
      }
      if (!vizRaf && typeof requestAnimationFrame === 'function') {
        vizRaf = requestAnimationFrame(() => {
          vizRaf = 0;
          chain.querySelectorAll('.dev').forEach((card) => {
            if (card._viz) drawViz(card._viz.cv, card._viz.d, card._viz.t);
            if (card._stockVis && card._stockVis.sync) card._stockVis.sync();
            if (card._hxCrtWidget && card._hxCrtWidget.sync) card._hxCrtWidget.sync();
            if (card._samplerRedraw) card._samplerRedraw();
          });
          if (chain.querySelectorAll) {
            const lfoCvs = chain.querySelectorAll('canvas.lfo-cv');
            for (let i = 0; i < lfoCvs.length; i++) {
              if (lfoCvs[i]._lfo) drawLfoCanvas(lfoCvs[i], lfoCvs[i]._lfo, Date.now() / 1000);
            }
            if (lfoCvs.length) startLfoAnim();      /* opened or resized during playback: move again */
          }
          if (S.ui.bottom === 'clip' && chain._redrawClip) chain._redrawClip();
        });
      }
    };
    root._syncDevScale = syncDevScale;
    if (devResizeObs) { try { devResizeObs.disconnect(); } catch (_) {} devResizeObs = null; }
    if (typeof ResizeObserver === 'function') {
      let devRoRaf = 0;
      const ro = new ResizeObserver(() => {
        if (devRoRaf) return;
        if (typeof requestAnimationFrame === 'function') {
          devRoRaf = requestAnimationFrame(() => { devRoRaf = 0; syncDevScale(); });
        } else {
          syncDevScale();
        }
      });
      ro.observe(root);
      ro.observe(chain);
      devResizeObs = ro;
    }
    if (HX.on) HX.on('scale', () => { if (typeof requestAnimationFrame === 'function') requestAnimationFrame(syncDevScale); });
    const MIN_BOTTOM_H = 220;
    HX.MIN_BOTTOM_H = MIN_BOTTOM_H;
    loadUserPresetsFromServer();
    syncDensity();
    render();
  };

  const toN = (p, v) => {
    const lo = Number.isFinite(p.min) ? p.min : 0;
    const hi = Number.isFinite(p.max) ? p.max : 1;
    const val = Number.isFinite(v) ? v : lo;
    if (!(hi > lo)) return 0;
    if (p.log && lo > 0 && hi > 0 && val > 0) {
      const n = Math.log(val / lo) / Math.log(hi / lo);
      return Number.isFinite(n) ? n : 0;
    }
    const n = (val - lo) / (hi - lo);
    return Number.isFinite(n) ? n : 0;
  };
  const fromN = (p, n) => {
    const lo = Number.isFinite(p.min) ? p.min : 0;
    const hi = Number.isFinite(p.max) ? p.max : 1;
    const u = Number.isFinite(n) ? n : 0;
    if (p.log && lo > 0 && hi > 0) {
      const val = lo * Math.pow(hi / lo, u);
      return Number.isFinite(val) ? val : lo;
    }
    const val = lo + u * (hi - lo);
    return Number.isFinite(val) ? val : lo;
  };
  function fmt(p, v) {
    if (p.labels) return p.labels[Math.round(v)] || v;
    if (p.points) { let b = p.points[0]; p.points.forEach((q) => { if (Math.abs(q.value - v) < Math.abs(b.value - v)) b = q; }); return b.label; }
    if (p.toggle) return v > (p.min + p.max) / 2 ? 'On' : 'Off';
    if (p.marks) { const m = p.marks.find((q) => Math.abs(q.value - v) <= (p.max - p.min) * 1e-4); if (m) return m.label; }
    const a = Math.abs(v);
    let s = a >= 1000 ? (v / 1000).toFixed(a >= 10000 ? 1 : 2) + 'k' : a >= 100 ? v.toFixed(0) : a >= 10 ? v.toFixed(1) : v.toFixed(2);
    if (p.unit === 'dB' && v > 0) s = '+' + s;
    return s + (p.unit && p.unit !== ':1' ? ' ' + p.unit : p.unit);
  }

  let _lastChainTrackId = null;

  let devicesDirty = false;
  function isDevicesVisible() {
    if (!root) return false;
    if (typeof document === 'undefined' || !document.getElementById) return true;
    const app = document.getElementById('app');
    if (app && app.classList && app.classList.contains('bottom-min')) return false;
    const v = S && S.ui && S.ui.view;
    if (v === 'review' || v === 'dj' || v === 'looper' || v === 'modular') return false;
    return true;
  }
  function render() {
    const t = HX.track(S.ui.trackId); if (!t || !root) { syncWatches(null); return; }
    if (!isDevicesVisible()) { devicesDirty = true; syncWatches(null); return; }
    devicesDirty = false;
    /* the engine's read-back redraws the Clip view: keep the keyboard focus on Normalize… if it was there */
    const hadClipNormFocus = S.ui.bottom === 'clip' && typeof document !== 'undefined' && document.activeElement && document.activeElement.id === 'clipNormBtn';
    const sameTrack = (_lastChainTrackId === t.id);
    const savedScrollLeft = (sameTrack && chain) ? chain.scrollLeft : 0;
    _lastChainTrackId = t.id;
    headT.innerHTML = ''; headT.append(h('i', { style: { background: t.color } }), t.name);
    HX.prefs.set('bottom', S.ui.bottom);
    if (root && root.dataset) root.dataset.emuBottomTab = S.ui.bottom || 'devices';
    HX.$$('button', tabs).forEach((b) => b.classList.toggle('on', b.dataset.b === S.ui.bottom));
    if (chain && chain.children) {
      for (let ci = 0; ci < chain.children.length; ci++) {
        const ch = chain.children[ci];
        if (ch && ch._hxCrtWidget && typeof ch._hxCrtWidget.destroy === 'function') {
          try { ch._hxCrtWidget.destroy(); } catch (_) {}
          ch._hxCrtWidget = null;
        }
        if (ch && ch._stockVis && typeof ch._stockVis.destroy === 'function') {
          try { ch._stockVis.destroy(); } catch (_) {}
          ch._stockVis = null;
        }
      }
    }
    chain.innerHTML = ''; knobRefs = []; knobRefMap.clear();
    if (S.ui.bottom === 'clip') {
      if (chainsBtn) chainsBtn.hidden = true;
      if (macrosBtn) macrosBtn.hidden = true;
      syncWatches(null);
      const res = renderClip(t);
      if (hadClipNormFocus) {
        const b = document.getElementById('clipNormBtn');
        if (b && typeof b.focus === 'function') b.focus();
      }
      return res;
    }
    const rackOk = !!(HX.racks && HX.racks.isSupported(t));
    const rackOpen = rackOk && HX.racks.isOpen(t);
    const macrosOk = !!(HX.macros && !t.isMaster);
    const macrosOpen = macrosOk && HX.macros.isOpen(t);
    if (chainsBtn) {
      chainsBtn.hidden = !rackOk;
      chainsBtn.classList.toggle('on', rackOpen);
      if (chainsBtn.setAttribute) chainsBtn.setAttribute('aria-pressed', String(rackOpen));
    }
    if (macrosBtn) {
      macrosBtn.hidden = !macrosOk;
      macrosBtn.classList.toggle('on', macrosOpen);
      if (macrosBtn.setAttribute) macrosBtn.setAttribute('aria-pressed', String(macrosOpen));
    }
    syncWatches(t);
    const mfxCount = (t.kind === 'midi' && HX.midiFx) ? HX.midiFx.getTrackChain(t).length : 0;
    const totalDevs = t.devices.length + mfxCount;
    HX.$('#devSub').textContent = totalDevs + ' device' + (totalDevs === 1 ? '' : 's') + ' · Devices (left → right)';
    if (macrosOpen) chain.append(HX.macros.renderPanel(t));
    if (t.kind === 'midi' && HX.midiFx) {
      chain.append(renderMidiFxRack(t));
    }
    if (HX.drumRack && HX.drumRack.isDrumTrack(t) && !t.devices.some((d) => HX.drumRack.isDrumDevice(d))) {
      chain.append(HX.drumRack.buildCard(t));
    }
    if (rackOpen) chain.append(HX.racks.renderPanel(t));
    t.devices.forEach((d, di) => {
      if (d.real && !d.loaded && !(isExternalPlugin(d) && !d._showRawParams)) HX.loadDeviceParams(t, d);
      chain.append(device(t, d, di));
    });
    const live = HX.mcp.connected && t.real && HX.liveEngine.plugins;
    if (HX.lfo && !t.isMaster) {
      const legacyMod = !!(HX.lfo.isLegacyEngine && HX.lfo.isLegacyEngine());
      if (legacyMod) {
        chain.append(h('div.lfo-legacy-notice', {
          role: 'status',
          'data-engine-backed': 'false',
          style: { fontSize: '11px', padding: '6px 8px', borderRadius: '6px', border: '1px solid rgba(245,158,11,0.45)', background: 'rgba(245,158,11,0.12)', color: 'var(--warn, #f59e0b)', maxWidth: '210px', alignSelf: 'center' },
        },
          h('div', null, HX.lfo.LEGACY_MOD_NOTICE || 'Upgrade to Engine 0.6.0 for real-time modulation (or use Automation Shapes)'),
          h('button.btn.lfo-add-btn', {
            type: 'button',
            disabled: true,
            title: HX.lfo.LEGACY_MOD_NOTICE,
            style: { marginTop: '4px', opacity: '0.5' },
          }, '+ LFO')
        ));
      } else {
        if (HX.lfo.hasEngineModTools && HX.lfo.hasEngineModTools() && !t._modsHydrated) {
          t._modsHydrated = true;
          HX.lfo.hydrateTrack(t.id);
        }
        HX.lfo.forTrack(t.id).forEach((mod) => chain.append(lfoCard(t, mod)));
        const addLfo = h('button.btn.lfo-add-btn', {
          type: 'button',
          'data-info': 'Add a real-time LFO modulator to ' + t.name,
          onclick: () => { HX.lfo.add(t.id, { mode: 'lfo', fromUi: true }); render(); },
        }, '+ LFO');
        const addEnv = h('button.btn.lfo-add-btn.lfo-add-env', {
          type: 'button',
          'data-info': 'Add a real-time audio Envelope Follower modulator to ' + t.name,
          onclick: () => { HX.lfo.add(t.id, { mode: 'env', fromUi: true }); render(); },
        }, '+ Env');
        const addShaper = h('button.btn.lfo-add-btn.lfo-add-shaper', {
          type: 'button',
          'data-info': 'Add a real-time MSEG Shaper modulator to ' + t.name,
          onclick: () => { HX.lfo.add(t.id, { mode: 'shaper', fromUi: true }); render(); },
        }, '+ Shaper');
        chain.append(h('div.lfo-add-group', { style: { display: 'flex', flexDirection: 'column', gap: '4px', alignSelf: 'center' } }, addLfo, addEnv, addShaper));
        startLfoAnim();
      }
    }
    const addDeviceToTrack = (p) => {
      if (HX.mcp && HX.mcp.connected && HX.liveEngine && HX.liveEngine.addPlugin) return HX.liveEngine.addPlugin(t, p);
      const kind = /reverb/i.test(p.name) ? 'reverb' : /delay/i.test(p.name) ? 'delay' : /sat|dist|drive/i.test(p.name) ? 'sat' : /comp|limit/i.test(p.name) ? 'comp' : /eq/i.test(p.name) ? 'eq' : 'plugin';
      const params = (p.params || [{ n: 'Mix', v: 50, min: 0, max: 100, unit: '%', def: 50 }]).map((q) => Object.assign({}, q));
      const newDev = { id: 'dev_' + Date.now() + '_' + Math.floor(Math.random() * 999), name: p.name, kind, on: true, params };
      t.devices = t.devices || [];
      t.devices.push(newDev);
      if (HX.emit) { HX.emit('devices', t.id); HX.emit('session-light'); }
      render();
      if (HX.toast) HX.toast('Added ' + p.name + ' to ' + t.name, 2200);
    };
    const add = totalDevs === 0
      ? h('div.dev-add.live.hx-empty', {
        onclick: () => picker(t, add, live ? null : addDeviceToTrack),
        'data-info': live ? ('Add a plug-in from the engine\'s list to ' + t.name) : ('Add a device to ' + t.name + ' (or double-click one in the browser)'),
      },
        h('div.hx-empty-ico', null, makeEmptyRackIcon()),
        h('b.hx-empty-title', null, 'No devices on ' + t.name),
        h('p.hx-empty-sub', null, 'Drop in a starter below or double-click any plug-in in the browser.'),
        h('div.hx-empty-acts', null,
          ...QUICK_STARTERS.map((spec) => h('button.btn.sm', {
            type: 'button',
            'data-info': spec.info,
            onclick: (e) => {
              e.stopPropagation();
              const found = findQuickStarterPlugin(spec, !!live);
              if (found) addDeviceToTrack(found);
              else picker(t, e.currentTarget, live ? null : addDeviceToTrack);
            },
          }, spec.label)),
          h('button.btn.sm', {
            type: 'button',
            'data-info': 'Browse all available plug-ins for ' + t.name,
            onclick: (e) => {
              e.stopPropagation();
              picker(t, add, live ? null : addDeviceToTrack);
            },
          }, '+ Browse All…')))
      : h('div.dev-add.live', {
        onclick: () => picker(t, add, live ? null : addDeviceToTrack),
        'data-info': live ? ('Add a plug-in from the engine\'s list to ' + t.name) : ('Add a device to ' + t.name + ' (or double-click one in the browser)'),
      }, h('b', null, '+'), 'Add a plug-in', h('br'), h('span', { style: { color: 'var(--tx3)' } }, 'or double-click one in the browser'));
    chain.append(add);
    if (root && root._syncDevScale) root._syncDevScale();
    if (savedScrollLeft > 0 && chain) {
      chain.scrollLeft = savedScrollLeft;
      if (typeof requestAnimationFrame === 'function') {
        requestAnimationFrame(() => { if (chain && _lastChainTrackId === t.id) chain.scrollLeft = savedScrollLeft; });
      }
    }
  }
  HX.renderDevices = render;
  HX._clipBeatsToWarpAnchors = (clipObj, beatPairs) => {
    const b2s = typeof HX.beatsToSec === 'function' ? HX.beatsToSec : (b) => (b * 60) / ((S && S.session && S.session.tempo) || 120);
    const startB = Number(clipObj && clipObj.start) || 0;
    const startSec = b2s(startB);
    const rawOff = HX.warp && HX.warp.sourceOffset ? HX.warp.sourceOffset(clipObj) : 0;
    const srcOff = typeof rawOff === 'number' && Number.isFinite(rawOff) ? rawOff : 0;
    return (beatPairs || []).map((p) => {
      const sb = Number(p.sourceBeat != null ? p.sourceBeat : p) || 0;
      const tb = Number(p.targetBeat != null ? p.targetBeat : sb) || 0;
      return {
        source_time: Math.max(0, Math.round((srcOff + (b2s(startB + sb) - startSec)) * 1e6) / 1e6),
        timeline_time: Math.max(0, Math.round(b2s(startB + tb) * 1e6) / 1e6),
      };
    });
  };
  HX.openDevicePicker = (t, anchor) => {
    const tr = t || (HX.track && HX.track(S.ui.trackId)) || (S.session && S.session.master);
    if (!tr || !anchor) return;
    const isLive = !!(HX.mcp && HX.mcp.connected && HX.liveEngine && HX.liveEngine.plugins && HX.liveEngine.plugins.length);
    const onPick = isLive ? null : (p) => {
      if (p && (p.pluginId === 'hx:modular-rack' || p.isModularPlugin)) {
        tr.devices = tr.devices || [];
        if (!tr.devices.some((d) => d && (d.pluginId === 'hx:modular-rack' || /^modular rack$/i.test(String(d.name || ''))))) {
          tr.devices.push({ id: 'dev_' + Date.now() + '_' + Math.floor(Math.random() * 999), name: 'Modular Rack', pluginId: 'hx:modular-rack', kind: 'synth', on: true, params: (p.params || []).map((q) => Object.assign({}, q)) });
          if (HX.emit) { HX.emit('devices', tr.id); HX.emit('session-light'); }
          render();
        }
        if (HX.modularPlugin && typeof HX.modularPlugin.open === 'function') HX.modularPlugin.open({ mode: 'full' });
        if (HX.toast) HX.toast('Opened Modular Rack Plug-in on ' + tr.name, 2200);
        return;
      }
      const kind = /reverb/i.test(p.name) ? 'reverb' : /delay/i.test(p.name) ? 'delay' : /sat|dist|drive/i.test(p.name) ? 'sat' : /comp|limit/i.test(p.name) ? 'comp' : /eq/i.test(p.name) ? 'eq' : 'plugin';
      const params = (p.params || [{ n: 'Mix', v: 50, min: 0, max: 100, unit: '%', def: 50 }]).map((q) => Object.assign({}, q));
      tr.devices = tr.devices || [];
      tr.devices.push({ id: 'dev_' + Date.now() + '_' + Math.floor(Math.random() * 999), name: p.name, kind, on: true, params });
      if (HX.select) HX.select(tr.id);
      if (HX.emit) { HX.emit('devices', tr.id); HX.emit('session-light'); }
      render();
      if (HX.toast) HX.toast('Added ' + p.name + ' to ' + tr.name, 2200);
    };
    picker(tr, anchor, onPick);
  };

  let midiFxPickerOpen = false;

  function renderMidiFxRack(t) {
    const MFX = HX.midiFx;
    const fxList = MFX.getTrackChain(t);
    const activeCount = fxList.filter((f) => f && f.enabled !== false).length;
    const targetClip = MFX.resolveTargetClip(t);
    const rack = h('div.midi-fx-rack', { 'aria-label': 'MIDI Effects Rack' });

    const liveMode = !!(HX.mcp && HX.mcp.connected && MFX.REALTIME_CATALOG && typeof MFX.addRealtimeEffect === 'function');
    const pickerList = liveMode ? MFX.REALTIME_CATALOG : MFX.CATALOG;
    const pickerBox = midiFxPickerOpen
      ? h('div.midi-fx-picker', { role: 'menu', 'aria-label': 'Add MIDI effect' },
        ...pickerList.map((def) => h('button.btn.sm.midi-fx-pick', {
          type: 'button',
          'data-midi-fx-add': def.type,
          'data-realtime': liveMode ? 'true' : 'false',
          onclick: (e) => {
            e.stopPropagation();
            midiFxPickerOpen = false;
            if (liveMode) {
              MFX.addRealtimeEffect(t, def.type);
            } else {
              MFX.addEffect(t, def.type);
            }
          },
        }, def.name)))
      : null;

    const addBtn = h('button.btn.sm.midi-fx-add', {
      type: 'button',
      'aria-expanded': String(midiFxPickerOpen),
      'data-info': liveMode
        ? 'Insert a real-time Lua MIDI FX processor before the instrument on ' + t.name
        : 'Add a built-in MIDI effect (Arpeggiator, Chord, Scale, Velocity, Note Length, Pitch)',
      onclick: (e) => {
        e.stopPropagation();
        midiFxPickerOpen = !midiFxPickerOpen;
        render();
      },
    }, '+ MIDI FX');

    const printBtn = h('button.btn.sm.midi-fx-print', {
      type: 'button',
      disabled: !(activeCount > 0 && targetClip),
      'data-info': activeCount > 0 && targetClip
        ? 'Print active MIDI FX chain to ' + (targetClip.name || targetClip.id) + ' (one undo step)'
        : 'Add and enable at least one MIDI FX on a track with a MIDI clip to print',
      onclick: (e) => {
        e.stopPropagation();
        const res = MFX.printToClip(t, targetClip);
        if (res && HX.toast) HX.toast('Printed MIDI FX (' + res.beforeCount + ' → ' + res.afterCount + ' notes)', 2600);
      },
    }, 'Print to Clip');

    rack.append(h('div.midi-fx-bar', null, addBtn, printBtn, pickerBox));

    fxList.forEach((fx) => {
      const def = MFX.BY_TYPE[fx.type];
      if (!def) return;
      const flip = (e) => {
        if (e) e.stopPropagation();
        MFX.toggleEffect(t, fx.id);
      };
      const card = h('div.dev.midi-fx-dev' + (fx.enabled ? '' : '.off'), {
        'data-midi-fx-id': fx.id,
        'data-midi-fx-type': fx.type,
        'data-cat': 'midifx',
      });
      const title = h('div.dev-t', null,
        h('button.led', {
          type: 'button',
          'aria-label': (fx.enabled ? 'Bypass ' : 'Enable ') + fx.name,
          'aria-pressed': String(!!fx.enabled),
          onclick: flip,
        }),
        h('span.dev-act', { onclick: flip }, fx.enabled ? 'Active' : 'Bypassed'),
        h('b', null, fx.name),
        h('small', null, 'MIDI FX'),
        h('button.dev-x', {
          type: 'button',
          'aria-label': 'Remove ' + fx.name,
          onclick: (e) => { e.stopPropagation(); MFX.removeEffect(t, fx.id); },
        }, '×'));
      const body = h('div.dev-b');
      const ps = h('div.params');
      def.params.forEach((p) => {
        const cur = fx.params[p.key];
        if (p.kind === 'select') {
          const sel = h('select', {
            'aria-label': fx.name + ' ' + p.label,
            'data-midi-fx-param': p.key,
            onchange: (e) => MFX.setParam(t, fx.id, p.key, e.target.value),
          }, ...p.options.map((opt) => {
            const o = h('option', { value: opt.value }, opt.label);
            if (String(opt.value) === String(cur)) o.selected = true;
            return o;
          }));
          ps.append(h('div.param', null, h('span.pn', null, p.label), sel));
        } else {
          const fmt = (v) => (Number.isInteger(v) ? String(v) : Number(v).toFixed(2)) + (p.unit ? ' ' + p.unit : '');
          const pv = h('span.pv', null, fmt(cur));
          const inp = h('input', {
            type: 'range',
            min: p.min,
            max: p.max,
            step: p.step,
            value: cur,
            'aria-label': fx.name + ' ' + p.label,
            'data-midi-fx-param': p.key,
            oninput: (e) => { pv.textContent = fmt(parseFloat(e.target.value)); },
            onchange: (e) => MFX.setParam(t, fx.id, p.key, parseFloat(e.target.value)),
          });
          ps.append(h('div.param', null, h('span.pn', null, p.label), inp, pv));
        }
      });
      body.append(ps);
      card.append(title, body);
      rack.append(card);
    });
    return rack;
  }

  /* ── Real-Time LFO / Envelope Follower / MSEG Shaper modulator cards ── */
  let lfoRaf = null;
  function drawLfoCanvas(cv, mod, timeSec, track) {
    if (!cv || !cv.getContext || !HX.lfo) return;
    if (cv.style) { cv.style.width = ''; cv.style.height = ''; }
    const w = Math.max(80, Math.round(cv.clientWidth || cv.width || 168));
    const ht = Math.max(24, Math.round(cv.clientHeight || cv.height || 46));
    const ctx = typeof HX.fitCanvas === 'function' ? HX.fitCanvas(cv, w, ht) : cv.getContext('2d');
    if (cv.style) { cv.style.width = ''; cv.style.height = ''; }
    if (!ctx) return;
    ctx.clearRect(0, 0, w, ht);
    const bpm = (S.session && S.session.tempo) || 120;
    const tr = track || cv._lfoTrack || null;
    const pts = HX.lfo.samplePreview(mod, 48, timeSec, bpm, tr);
    ctx.strokeStyle = 'rgba(255,255,255,0.12)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, ht * 0.5);
    ctx.lineTo(w, ht * 0.5);
    ctx.stroke();
    ctx.strokeStyle = mod.enabled ? (mod.mode === 'env' ? '#7cbf8e' : mod.mode === 'shaper' ? '#f2c94c' : '#57c7ff') : '#666';
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      const x = (i / (pts.length - 1)) * w;
      const y = (1 - pts[i]) * (ht - 6) + 3;
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.stroke();
    if (mod.mode === 'shaper' && Array.isArray(mod.points)) {
      ctx.fillStyle = '#f2c94c';
      mod.points.forEach((pt) => {
        const px = HX.clamp(pt.x, 0, 1) * w;
        const py = (1 - HX.clamp(pt.y, 0, 1)) * (ht - 6) + 3;
        ctx.beginPath();
        ctx.arc(px, py, 3, 0, Math.PI * 2);
        ctx.fill();
      });
    }
  }
  /* The modulator cards only move while someone can see them AND something is moving: playback, a drag, a
     just-made edit, or sound on a track an Envelope Follower listens to. Stopped, folded away, behind the Start
     screen or in a hidden window they hold a still picture and ask for no frames at all. */
  const LFO_WAKE_MS = 400;
  let lfoWakeUntil = 0;
  function lfoNowMs() {
    return typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
  }
  function lfoVisible() {
    if (!chain || S.ui.bottom !== 'devices') return false;
    if (typeof document !== 'undefined' && document.hidden) return false;
    if (HX.mode === 'noengine') return false;       /* the Start screen covers the app */
    return isDevicesVisible();
  }
  function lfoEnvLive(cvs) {
    for (let i = 0; i < cvs.length; i++) {
      const mod = cvs[i]._lfo, tr = cvs[i]._lfoTrack;
      if (!mod || mod.mode !== 'env' || mod.enabled === false || !tr || !tr.meter || tr.mute) continue;
      const m = tr.meter;
      if ((Number.isFinite(m.l) && m.l > -66) || (Number.isFinite(m.r) && m.r > -66)) return true;
    }
    return false;
  }
  function lfoMoving(cvs) {
    if ((HX.T && HX.T.playing) || liveRolling || HX.dragging) return true;
    if (lfoNowMs() < lfoWakeUntil) return true;
    return lfoEnvLive(cvs);
  }
  function startLfoAnim() {
    if (lfoRaf != null || typeof requestAnimationFrame !== 'function') return;
    if (!lfoVisible()) return;
    const tick = (now) => {
      lfoRaf = null;
      if (!lfoVisible()) return;
      const cvs = chain.querySelectorAll ? chain.querySelectorAll('canvas.lfo-cv') : [];
      if (!cvs.length) return;
      const tSec = (now || Date.now()) / 1000;
      for (let i = 0; i < cvs.length; i++) {
        if (cvs[i]._lfo) drawLfoCanvas(cvs[i], cvs[i]._lfo, tSec, cvs[i]._lfoTrack);
      }
      if (lfoMoving(cvs)) lfoRaf = requestAnimationFrame(tick);     /* else: this frame stays as the still picture */
    };
    lfoRaf = requestAnimationFrame(tick);
  }
  /* something just changed (play, stop, a parameter, the panel opening): animate again, for a moment if stopped */
  function wakeLfoAnim() {
    if (!chain || !chain.querySelectorAll) return;
    lfoWakeUntil = lfoNowMs() + LFO_WAKE_MS;
    startLfoAnim();
  }
  if (HX.on) {
    ['transport', 'play', 'param', 'bottom', 'view', 'mode'].forEach((ev) => HX.on(ev, wakeLfoAnim));
    /* sound arriving on a followed track while stopped: the engine's meter stream says so */
    HX.on('meter-frame', () => {
      if (lfoRaf != null || !chain || !chain.querySelectorAll || !lfoVisible()) return;
      const cvs = chain.querySelectorAll('canvas.lfo-cv');
      if (cvs.length && lfoEnvLive(cvs)) startLfoAnim();
    });
  }
  function lfoCard(t, mod) {
    const el = h('div.dev.dev-lfo' + (mod.enabled ? '' : '.off'), { 'data-lfo': mod.id, 'data-mod-mode': mod.mode || 'lfo', 'data-cat': 'mod' });
    const led = h('button.led', {
      type: 'button',
      'aria-label': (mod.enabled ? 'Bypass ' : 'Enable ') + (HX.lfo.MODE_LABELS[mod.mode] || 'LFO') + ' on ' + t.name,
      'aria-pressed': String(!!mod.enabled),
      onclick: () => { HX.lfo.update(t.id, mod.id, { enabled: !mod.enabled }); render(); },
    });
    const modeList = HX.lfo.MODES || ['lfo', 'env', 'shaper'];
    const modeBtn = h('button.lfo-mode', {
      type: 'button',
      'data-info': 'Cycle modulator mode: LFO / Env Follower / MSEG Shaper',
      onclick: () => {
        const nextIdx = (modeList.indexOf(mod.mode || 'lfo') + 1) % modeList.length;
        HX.lfo.update(t.id, mod.id, { mode: modeList[nextIdx] });
        render();
      },
    }, mod.mode === 'env' ? 'Env' : mod.mode === 'shaper' ? 'Shaper' : 'LFO');
    const del = h('button.dev-x', {
      type: 'button',
      'aria-label': 'Remove modulator from ' + t.name,
      onclick: () => { HX.lfo.remove(t.id, mod.id); render(); },
    }, '×');
    const cv = h('canvas.lfo-cv', {
      width: 168, height: 46,
      style: mod.mode === 'shaper' ? { cursor: 'crosshair' } : null,
      'data-info': mod.mode === 'shaper' ? 'MSEG Shaper: click to add/move breakpoints, double-click to remove' : 'Live modulator waveform',
    });
    cv._lfo = mod;
    cv._lfoTrack = t;
    drawLfoCanvas(cv, mod, 0, t);

    if (mod.mode === 'shaper') {
      let shDragIdx = -1;
      const cvNorm = (ev) => {
        const r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : { left: 0, top: 0, width: 168, height: 46 };
        const x = HX.clamp((ev.clientX - r.left) / Math.max(1, r.width), 0, 1);
        const y = HX.clamp(1 - (ev.clientY - r.top) / Math.max(1, r.height), 0, 1);
        return { x: Math.round(x * 1000) / 1000, y: Math.round(y * 1000) / 1000 };
      };
      cv.addEventListener('pointerdown', (ev) => {
        const pt = cvNorm(ev);
        const pts = HX.lfo.normShaperPoints(mod.points);
        let hit = -1, best = 0.1;
        for (let i = 0; i < pts.length; i++) {
          const d = Math.hypot(pts[i].x - pt.x, pts[i].y - pt.y);
          if (d < best) { best = d; hit = i; }
        }
        if (hit < 0) {
          pts.push(pt);
          pts.sort((a, b) => a.x - b.x);
          hit = pts.indexOf(pt);
          HX.lfo.update(t.id, mod.id, { points: pts });
        }
        shDragIdx = hit;
        drawLfoCanvas(cv, mod, 0, t);
      });
      cv.addEventListener('pointermove', (ev) => {
        if (shDragIdx < 0) return;
        const pt = cvNorm(ev);
        const pts = HX.lfo.normShaperPoints(mod.points);
        if (shDragIdx === 0) pts[0].y = pt.y;
        else if (shDragIdx === pts.length - 1) pts[pts.length - 1].y = pt.y;
        else { pts[shDragIdx].x = pt.x; pts[shDragIdx].y = pt.y; }
        HX.lfo.update(t.id, mod.id, { points: pts });
        drawLfoCanvas(cv, mod, 0, t);
      });
      const endSh = () => { shDragIdx = -1; };
      cv.addEventListener('pointerup', endSh);
      cv.addEventListener('pointercancel', endSh);
      cv.addEventListener('dblclick', (ev) => {
        const pt = cvNorm(ev);
        const pts = HX.lfo.normShaperPoints(mod.points);
        if (pts.length <= 2) return;
        let hit = -1, best = 0.12;
        for (let i = 1; i < pts.length - 1; i++) {
          const d = Math.hypot(pts[i].x - pt.x, pts[i].y - pt.y);
          if (d < best) { best = d; hit = i; }
        }
        if (hit > 0) {
          pts.splice(hit, 1);
          HX.lfo.update(t.id, mod.id, { points: pts });
          drawLfoCanvas(cv, mod, 0, t);
        }
      });
    }

    const depthIn = h('input.lfo-rng', {
      type: 'range', min: '0', max: '1', step: '0.01', value: String(mod.depth),
      'aria-label': 'Modulator depth',
      oninput: (e) => { HX.lfo.update(t.id, mod.id, { depth: Number(e.target.value) }); },
    });
    const offsetIn = h('input.lfo-rng', {
      type: 'range', min: '0', max: '1', step: '0.01', value: String(mod.offset),
      'aria-label': 'Modulator offset',
      oninput: (e) => { HX.lfo.update(t.id, mod.id, { offset: Number(e.target.value) }); },
    });

    const params = HX.lfo.mappableParamsAllTracks ? HX.lfo.mappableParamsAllTracks(t) : HX.lfo.mappableParams(t);
    const mapSel = h('select.lfo-map', {
      'aria-label': 'Map modulator to parameter (current or cross-track)',
      onchange: (e) => {
        if (HX.lfo.mapTarget) HX.lfo.mapTarget(t.id, mod.id, e.target.value);
        else HX.lfo.update(t.id, mod.id, { targetParam: e.target.value });
      },
    }, ...params.map((p) => h('option', { value: p.value, selected: mod.targetParam === p.value }, p.label)));

    const gridKids = [];
    if (mod.mode === 'env') {
      const atkIn = h('input.lfo-rng', {
        type: 'range', min: '1', max: '500', step: '1', value: String(mod.attackMs || 15),
        'aria-label': 'Envelope Follower attack (ms)',
        oninput: (e) => { HX.lfo.update(t.id, mod.id, { attackMs: Number(e.target.value) }); },
      });
      const relIn = h('input.lfo-rng', {
        type: 'range', min: '5', max: '2000', step: '5', value: String(mod.releaseMs || 120),
        'aria-label': 'Envelope Follower release (ms)',
        oninput: (e) => { HX.lfo.update(t.id, mod.id, { releaseMs: Number(e.target.value) }); },
      });
      const gainIn = h('input.lfo-rng', {
        type: 'range', min: '0', max: '4', step: '0.05', value: String(mod.gain != null ? mod.gain : 1),
        'aria-label': 'Envelope Follower gain',
        oninput: (e) => { HX.lfo.update(t.id, mod.id, { gain: Number(e.target.value) }); },
      });
      const sensIn = h('input.lfo-rng', {
        type: 'range', min: '0.05', max: '1', step: '0.01', value: String(mod.sensitivity != null ? mod.sensitivity : 0.5),
        'aria-label': 'Envelope Follower sensitivity',
        oninput: (e) => { HX.lfo.update(t.id, mod.id, { sensitivity: Number(e.target.value) }); },
      });
      gridKids.push(
        h('label', null, 'Attack', atkIn),
        h('label', null, 'Release', relIn),
        h('label', null, 'Gain', gainIn),
        h('label', null, 'Sens', sensIn),
        h('label', null, 'Depth', depthIn),
        h('label', null, 'Offset', offsetIn)
      );
    } else {
      if (mod.mode !== 'shaper') {
        const shapeSel = h('select.lfo-sel', {
          'aria-label': 'LFO shape',
          onchange: (e) => { HX.lfo.update(t.id, mod.id, { shape: e.target.value }); render(); },
        }, ...HX.lfo.SHAPES.map((s) => h('option', { value: s, selected: mod.shape === s }, HX.lfo.SHAPE_LABELS[s] || s)));
        gridKids.push(h('label', null, 'Shape', shapeSel));
      }
      const syncSel = h('select.lfo-sel', {
        'aria-label': 'Modulator rate sync',
        onchange: (e) => { HX.lfo.update(t.id, mod.id, { syncRate: e.target.value }); render(); },
      }, ...HX.lfo.SYNC_RATES.map((r) => h('option', { value: r, selected: mod.syncRate === r }, r === 'free' ? mod.rateHz.toFixed(1) + ' Hz' : r)));
      const rateIn = h('input.lfo-rng', {
        type: 'range', min: '0.05', max: '20', step: '0.05', value: String(mod.rateHz || 1),
        disabled: mod.syncRate !== 'free',
        'aria-label': 'Modulator rate (Hz)',
        oninput: (e) => { HX.lfo.update(t.id, mod.id, { rateHz: Number(e.target.value) }); },
      });
      const phaseIn = h('input.lfo-rng', {
        type: 'range', min: '0', max: '1', step: '0.01', value: String(mod.phase || 0),
        'aria-label': 'Modulator phase',
        oninput: (e) => { HX.lfo.update(t.id, mod.id, { phase: Number(e.target.value) }); },
      });
      const smoothIn = h('input.lfo-rng', {
        type: 'range', min: '0', max: '1', step: '0.01', value: String(mod.smooth || 0),
        'aria-label': 'Modulator smooth',
        oninput: (e) => { HX.lfo.update(t.id, mod.id, { smooth: Number(e.target.value) }); },
      });
      gridKids.push(
        h('label', null, 'Sync', syncSel),
        h('label', null, 'Hz', rateIn),
        h('label', null, 'Depth', depthIn),
        h('label', null, 'Offset', offsetIn),
        h('label', null, 'Phase', phaseIn),
        h('label', null, 'Smooth', smoothIn)
      );
    }
    gridKids.push(h('label.lfo-map-row', null, 'Map', mapSel));

    const titleText = mod.mode === 'env' ? 'Env Follower' : mod.mode === 'shaper' ? 'Shaper' : 'LFO';
    el.append(
      h('div.dev-t', null, led, h('b', null, titleText), modeBtn, del),
      cv,
      h('div.lfo-grid', null, ...gridKids));
    return el;
  }

  HX.REMOVE_ARM_MS = 4000;
  const removeArm = { key: null, until: 0, timer: null };      // the one armed Remove? button (track|device)

  function hasEditorTools() {
    if (HX.mcp && HX.mcp.connected) {
      return HX.mcp.has('plugin_editor_state') && HX.mcp.has('plugin_editor_open') && HX.mcp.has('plugin_editor_close');
    }
    return !!HX.mockDeviceTools;
  }
  function callDeviceTool(name, args) {
    if (HX.mcp && HX.mcp.connected) return HX.mcp.call(name, args || {});
    if (HX.mockDeviceTools) return HX.mockDeviceTools.call(name, args || {});
    return Promise.reject(new Error('Tool unavailable: ' + name));
  }
  function isHxDevice(d) {
    if (!d) return false;
    if (d.kind === 'hx') return true;
    const n = (d.name || '').trim();
    return /^(hx|hypnomix)\b/i.test(n) || !!(d.maker && /hypnomix/i.test(d.maker));   // the engine's own: 'Hypnomix Probe' (live.js isHx)
  }
  function pluginCatalogMeta(d) {
    if (!d || !d.real || !HX.liveEngine || !Array.isArray(HX.liveEngine.plugins)) return null;
    const nm = String(d.name || '').trim().toLowerCase();
    return HX.liveEngine.plugins.find((p) => p && (
      (d.uri && (p.uniqueId === d.uri || p.id === d.uri)) ||
      String(p.name || '').trim().toLowerCase() === nm
    )) || null;
  }
  function isExternalPlugin(d) {
    if (!d || !d.real) return false;
    if (isHxDevice(d)) return false;
    const nm = String(d.name || '').trim();
    if (/^(ACE\b|a-|Reasonable|General MIDI|FluidSynth|Clean Kit|HypnoMix|HX\b|Dragonfly|LSP\b|Calf\b|x42\b|Zita\b|MDA\b)/i.test(nm)) return false;
    const meta = pluginCatalogMeta(d);
    const ptype = String((meta && (meta.type || meta.typeLabel)) || d.pluginType || '').toLowerCase();
    if (/vst|audiounit|\bau\b/.test(ptype)) return true;
    /* If the plugin catalog hasn't been fetched yet, treat any real non-stock plugin (e.g. a mastering or vocal suite) as external */
    if (!meta && !ptype) return true;
    return false;
  }
  function focusEngineWindow() {
    if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
      HX.api.post('/api/daw/focus-engine', {}).catch(() => {});
    }
  }
  function loadEditorState(t, d, di) {
    if (!hasEditorTools() || d._editorLoading || (d._editor && d._editor.loaded)) return Promise.resolve(d._editor || null);
    d._editorLoading = true;
    const pluginIndex = d.real ? d.index : di;
    return callDeviceTool('plugin_editor_state', { track: t.id, plugin: pluginIndex }).then((st) => {
      const hasEd = (st && typeof st.hasEditor === 'boolean') ? st.hasEditor : !isHxDevice(d);
      d._editor = { hasEditor: hasEd, open: !!(st && st.open), loaded: true };
      d._editorLoading = false;
      render();
      return d._editor;
    }).catch(() => {
      d._editor = { hasEditor: false, open: false, loaded: true };
      d._editorLoading = false;
      return d._editor;
    });
  }
  let openDeviceModal = null;
  function closeInAppDeviceWindow(t, d) {
    if (openDeviceModal) {
      if (openDeviceModal.onKey && typeof document !== 'undefined' && document.removeEventListener) {
        document.removeEventListener('keydown', openDeviceModal.onKey);
      }
      if (openDeviceModal.onVis && typeof document !== 'undefined' && document.removeEventListener) {
        document.removeEventListener('visibilitychange', openDeviceModal.onVis);
      }
      if (openDeviceModal.meterRaf) cancelAnimationFrame(openDeviceModal.meterRaf);
      if (openDeviceModal.sv && openDeviceModal.sv.destroy) openDeviceModal.sv.destroy();
      if (openDeviceModal.el && openDeviceModal.el.remove) openDeviceModal.el.remove();
      openDeviceModal = null;
    }
    if (d && d._editor) d._editor.open = false;
  }

  /* Category-matched studio factory presets for any plugin pop-out window (normalized 0..1 or absolute matches) */
  const POPUP_PRESETS = {
    comp: [
      { name: 'Vocal Leveler', match: { thresh: -18, ratio: 3.0, attack: 8, release: 95, makeup: 3, mix: 100 } },
      { name: 'Warm Bus Glue', match: { thresh: -14, ratio: 2.0, attack: 22, release: 180, makeup: 2, mix: 75 } },
      { name: 'Drum Punch', match: { thresh: -20, ratio: 4.5, attack: 18, release: 65, makeup: 4.5, mix: 100 } },
      { name: 'Parallel Smash', match: { thresh: -30, ratio: 8.0, attack: 2, release: 55, makeup: 8, mix: 38 } },
    ],
    deess: [
      { name: 'Smooth Vocal', match: { freq: 6800, amount: 4.5, thresh: -22, q: 2.4, range: 8 } },
      { name: 'Bright Pop S', match: { freq: 8200, amount: 6.0, thresh: -26, q: 3.0, range: 10 } },
      { name: 'Warm Broadcast', match: { freq: 5400, amount: 3.5, thresh: -20, q: 1.8, range: 6 } },
      { name: 'Cymbal Tamer', match: { freq: 9600, amount: 5.0, thresh: -18, q: 1.4, range: 9 } },
    ],
    reverb: [
      { name: 'Vocal Plate', match: { decay: 1.8, pre: 28, size: 62, damp: 45, mix: 22 } },
      { name: 'Lush Hall', match: { decay: 3.6, pre: 42, size: 88, damp: 35, mix: 34 } },
      { name: 'Tight Studio Room', match: { decay: 0.7, pre: 10, size: 32, damp: 60, mix: 16 } },
      { name: 'Ambient Wash', match: { decay: 6.5, pre: 60, size: 96, damp: 22, mix: 52 } },
    ],
    delay: [
      { name: 'Slapback Vocal', match: { time: 110, feedback: 18, mix: 20, tone: 4200 } },
      { name: 'Dotted 1/8 Dub', match: { time: 375, feedback: 46, mix: 28, tone: 2800 } },
      { name: 'Wide Ping-Pong', match: { time: 250, feedback: 38, mix: 26, spread: 85 } },
      { name: 'Tape Echo', match: { time: 320, feedback: 52, mix: 30, tone: 2100 } },
    ],
    filter: [
      { name: 'Warm Lowpass', match: { cutoff: 1800, res: 24, drive: 4, mix: 100 } },
      { name: 'Telephone Band', match: { cutoff: 1400, res: 48, drive: 6, mix: 100 } },
      { name: 'Sub Clean HP', match: { cutoff: 95, res: 12, drive: 0, mix: 100 } },
      { name: 'Resonant Sweep', match: { cutoff: 760, res: 72, drive: 8, mix: 100 } },
    ],
    saturator: [
      { name: 'Warm Tape', match: { drive: 5.5, tone: 55, mix: 65, output: -1.5 } },
      { name: 'Tube Console', match: { drive: 9.0, tone: 62, mix: 80, output: -3.0 } },
      { name: 'Sub Harmonics', match: { drive: 12.0, tone: 35, mix: 50, output: -2.0 } },
      { name: 'Crisp Crunch', match: { drive: 16.0, tone: 75, mix: 90, output: -4.5 } },
    ],
    mod: [
      { name: 'Lush Stereo Chorus', match: { rate: 0.7, depth: 48, mix: 42 } },
      { name: 'Slow Jet Phaser', match: { rate: 0.25, depth: 75, feedback: 55, mix: 50 } },
      { name: 'Subtle Detune', match: { rate: 1.4, depth: 22, mix: 28 } },
    ],
    instrument: [
      { name: 'Warm Studio', match: { tone: 62, cutoff: 4200, attack: 0.02, release: 420, mix: 100 } },
      { name: 'Bright & Present', match: { tone: 84, cutoff: 9500, attack: 0.01, release: 300, mix: 100 } },
      { name: 'Deep & Soft', match: { tone: 34, cutoff: 1400, attack: 0.08, release: 780, mix: 100 } },
      { name: 'Pluck / Percussive', match: { tone: 72, cutoff: 6200, attack: 0.005, release: 140, mix: 100 } },
    ],
    generic: [
      { name: 'Subtle Polish', scale: 0.35 },
      { name: 'Balanced Mix', scale: 0.55 },
      { name: 'Forward & Rich', scale: 0.72 },
      { name: 'Heavy Character', scale: 0.88 },
    ],
  };

  function makePopupKnob(opts) {
    let val = opts.value;
    const min = Number.isFinite(opts.min) ? opts.min : 0;
    const max = Number.isFinite(opts.max) ? opts.max : 1;
    const def = opts.def !== undefined ? opts.def : (min + max) / 2;
    const step = opts.step || ((max - min) / 200);
    const bi = !!(min < 0 && max > 0);
    const norm = (v) => max > min ? HX.clamp((v - min) / (max - min), 0, 1) : 0.5;
    const snap = (v) => {
      const c = HX.clamp(v, min, max);
      return step ? Math.round(c / step) * step : c;
    };
    const knobEl = h('div.knob.dw-knob' + (bi ? '.bi' : '') + (opts.mini ? '.dw-knob-sm' : ''), {
      role: 'slider',
      tabindex: '0',
      'aria-label': opts.label,
      'aria-valuemin': String(min),
      'aria-valuemax': String(max),
      'aria-valuenow': String(val),
      title: opts.label + ' · drag up/down (Shift: fine) · double-click: reset',
    });
    const valEl = h('button.dw-kval', {
      type: 'button',
      title: 'Click to type exact value',
    }, opts.format(val));
    const paint = (v) => {
      val = v;
      knobEl.style.setProperty('--v', String(norm(v)));
      knobEl.setAttribute('aria-valuenow', String(v));
      valEl.textContent = opts.format(v);
    };
    paint(val);

    let drag = null;
    knobEl.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      drag = { y0: e.clientY, start: val };
      HX.dragging = true;
      knobEl.classList.add('dragging');
      if (knobEl.setPointerCapture) try { knobEl.setPointerCapture(e.pointerId); } catch (_) {}
    });
    knobEl.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const dy = drag.y0 - e.clientY;
      const span = max - min;
      const mult = e.shiftKey ? 0.0018 : 0.0065;
      const nv = snap(drag.start + dy * span * mult);
      if (nv !== val) {
        paint(nv);
        if (opts.onLive) opts.onLive(nv);
      }
    });
    const finishDrag = () => {
      if (!drag) return;
      const before = drag.start;
      drag = null;
      HX.dragging = false;
      knobEl.classList.remove('dragging');
      if (before !== val && opts.onCommit) opts.onCommit(before, val);
    };
    knobEl.addEventListener('pointerup', finishDrag);
    knobEl.addEventListener('pointercancel', finishDrag);
    knobEl.addEventListener('dblclick', () => {
      const before = val;
      const nv = snap(def);
      paint(nv);
      if (opts.onLive) opts.onLive(nv);
      if (opts.onCommit) opts.onCommit(before, nv);
    });
    knobEl.addEventListener('wheel', (e) => {
      e.preventDefault();
      const before = val;
      const dir = e.deltaY < 0 ? 1 : -1;
      const delta = (max - min) * (e.shiftKey ? 0.005 : 0.025) * dir;
      const nv = snap(val + delta);
      paint(nv);
      if (opts.onLive) opts.onLive(nv);
      if (opts.onCommit) opts.onCommit(before, nv);
    }, { passive: false });
    knobEl.addEventListener('keydown', (e) => {
      if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown' && e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      e.preventDefault();
      const before = val;
      const dir = (e.key === 'ArrowUp' || e.key === 'ArrowRight') ? 1 : -1;
      const nv = snap(val + (max - min) * (e.shiftKey ? 0.01 : 0.04) * dir);
      paint(nv);
      if (opts.onLive) opts.onLive(nv);
      if (opts.onCommit) opts.onCommit(before, nv);
    });
    valEl.addEventListener('click', async () => {
      if (typeof HX.promptDialog !== 'function') return;
      const raw = await HX.promptDialog({
        title: String(opts.label || 'Set Value'),
        label: 'Value (' + min + ' to ' + max + '):',
        defaultValue: String(Math.round(val * 100) / 100),
      });
      if (raw == null || raw === '') return;
      const parsed = parseFloat(raw);
      if (!Number.isFinite(parsed)) return;
      const before = val;
      const nv = snap(parsed);
      paint(nv);
      if (opts.onLive) opts.onLive(nv);
      if (opts.onCommit) opts.onCommit(before, nv);
    });

    const cell = h('div.dw-knob-cell' + (opts.mini ? '.mini' : ''), null,
      h('span.dw-klbl', { title: opts.label }, opts.label),
      knobEl,
      valEl);
    cell._sync = paint;
    return cell;
  }

  function openInAppDeviceWindow(t, d, di) {
    closeInAppDeviceWindow(t, null);
    if (typeof document === 'undefined' || !document.body) return false;
    const svKind = HX.stockVis && HX.stockVis.classify ? HX.stockVis.classify(d) : null;
    if (svKind === 'eq' && HX.stockVis && typeof HX.stockVis.openExpandedEq === 'function') {
      HX.stockVis.openExpandedEq(t, d, { deviceIndex: di });
      if (d._editor) d._editor.open = true;
      const modal = document.querySelector('.sv-modal-backdrop');
      if (modal) {
        const obs = typeof MutationObserver === 'function' ? new MutationObserver(() => {
          if (!modal.isConnected) {
            obs.disconnect();
            if (d._editor) { d._editor.open = false; render(); }
          }
        }) : null;
        if (obs) obs.observe(document.body, { childList: true });
      }
      return true;
    }

    const isLiveEngine = !!(HX.mcp && HX.mcp.connected);
    const popupKind = (HX.stockVis && HX.stockVis.classifyForPopup) ? HX.stockVis.classifyForPopup(d) : (svKind || 'generic');
    const mixParamIdx = (d.params || []).findIndex((p) => /^(mix|wet|dry\/wet|dry\s*wet)$/i.test(String(p.n || '')));
    const hasEngineMix = mixParamIdx >= 0;
    const UI_PREVIEW_HINT = "UI preview — use plugin's native controls for DSP";
    if (!d._dsp) {
      d._dsp = {
        mode: 'Stereo',
        os: '1x',
        autoGain: false,
        delta: false,
        inGain: 0,
        mix: hasEngineMix ? Number(d.params[mixParamIdx].v) : 100,
        outGain: 0,
      };
    }
    const snapParams = () => (d.params || []).map((p) => p.v);
    if (!d._ab) {
      d._ab = { active: 'A', A: snapParams(), B: snapParams() };
    }

    const ov = h('div.dev-win-ov', {
      role: 'dialog', 'aria-modal': 'true', 'aria-label': d.name + ' window',
      onclick: (e) => { if (e.target === ov) { closeInAppDeviceWindow(t, d); render(); } },
    });

    const visWrap = h('div.dev-win-vis');
    const sv = HX.stockVis && HX.stockVis.mount
      ? HX.stockVis.mount(visWrap, t, d, { deviceIndex: di, expanded: true, allowFallback: true })
      : null;

    const knobSyncs = [];
    const paramsGrid = h('div.dev-win-knobs');
    (d.params || []).forEach((p, pi) => {
      const makeOp = () => Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
      if (p.toggle || (p.min === 0 && p.max === 1 && p.step === 1)) {
        const isOn = () => Number(p.v) > 0.5;
        const togBtn = h('button.dw-tog-btn' + (isOn() ? '.on' : ''), {
          type: 'button',
          'aria-pressed': String(isOn()),
          onclick: () => {
            const nv = isOn() ? 0 : 1;
            if (HX.edit) HX.edit(makeOp(), nv, d.name + ' ' + p.n);
            else p.v = nv;
            togBtn.classList.toggle('on', isOn());
            togBtn.setAttribute('aria-pressed', String(isOn()));
            togBtn.textContent = isOn() ? 'ON' : 'OFF';
            if (sv && sv.sync) sv.sync();
          },
        }, isOn() ? 'ON' : 'OFF');
        const cell = h('div.dw-knob-cell.dw-tog-cell', null, h('span.dw-klbl', null, p.n), togBtn);
        knobSyncs.push(() => {
          togBtn.classList.toggle('on', isOn());
          togBtn.setAttribute('aria-pressed', String(isOn()));
          togBtn.textContent = isOn() ? 'ON' : 'OFF';
        });
        paramsGrid.append(cell);
        return;
      }
      const cell = makePopupKnob({
        label: p.n,
        value: Number(p.v),
        min: p.min,
        max: p.max,
        def: p.def,
        step: p.step,
        format: (v) => fmt(p, v),
        onLive: (nv) => {
          if (HX.live) HX.live(makeOp(), nv);
          else p.v = nv;
          if (pi === mixParamIdx) d._dsp.mix = nv;
          if (sv && sv.sync) sv.sync();
        },
        onCommit: (before, after) => {
          if (HX.commit) HX.commit(d.name + ' ' + p.n, [Object.assign({}, makeOp(), { before, after })]);
          else if (HX.edit) HX.edit(makeOp(), after, d.name + ' ' + p.n);
          if (sv && sv.sync) sv.sync();
        },
      });
      knobSyncs.push(() => cell._sync(Number(p.v)));
      paramsGrid.append(cell);
    });
    if (!(d.params || []).length) {
      paramsGrid.append(h('div.dw-empty-note', null, isLiveEngine
        ? "Use this plugin's native controls or rack parameters to shape DSP."
        : 'Use the interactive visualizer and Studio Output controls below to shape this device.'));
    }

    const syncAllControls = () => {
      knobSyncs.forEach((fn) => fn());
      if (sv && sv.sync) sv.sync();
    };

    /* Power / Bypass toggle (re-entrancy guarded for heavy PDC VST3 plugins like HypnoMaster) */
    const pwrBtn = h('button.dw-pwr-btn' + (d.on ? '.on' : ''), {
      type: 'button',
      'aria-pressed': String(!!d.on),
      title: 'Bypass / Enable ' + d.name,
      onclick: () => {
        if (d._onBusy) return;
        d._onBusy = true;
        setTimeout(() => { d._onBusy = false; }, 220);
        const next = !d.on;
        const op = Object.assign({ trackId: t.id, param: 'devOn', key: di }, d.real ? { pluginIndex: d.index } : null);
        if (HX.edit) HX.edit(op, next, (next ? 'Enable ' : 'Bypass ') + d.name);
        else d.on = next;
        pwrBtn.classList.toggle('on', !!d.on);
        pwrBtn.setAttribute('aria-pressed', String(!!d.on));
        pwrBtn.textContent = d.on ? '● Active' : '○ Bypassed';
        box.classList.toggle('bypassed', !d.on);
        if (sv && sv.sync) sv.sync();
      },
    }, d.on ? '● Active' : '○ Bypassed');

    /* A / B Compare Snapshot switcher */
    const applySnapshot = (vals) => {
      if (!Array.isArray(vals)) return;
      (d.params || []).forEach((p, pi) => {
        if (vals[pi] === undefined) return;
        const op = Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
        if (HX.live) HX.live(op, vals[pi]);
        else p.v = vals[pi];
      });
      syncAllControls();
    };
    const btnA = h('button.dw-ab-btn' + (d._ab.active === 'A' ? '.on' : ''), {
      type: 'button', title: 'Compare slot A',
      onclick: () => {
        if (d._ab.active === 'A') return;
        d._ab.B = snapParams();
        d._ab.active = 'A';
        applySnapshot(d._ab.A);
        btnA.classList.add('on'); btnB.classList.remove('on');
      },
    }, 'A');
    const btnB = h('button.dw-ab-btn' + (d._ab.active === 'B' ? '.on' : ''), {
      type: 'button', title: 'Compare slot B',
      onclick: () => {
        if (d._ab.active === 'B') return;
        d._ab.A = snapParams();
        d._ab.active = 'B';
        applySnapshot(d._ab.B);
        btnB.classList.add('on'); btnA.classList.remove('on');
      },
    }, 'B');
    const btnCopyAB = h('button.dw-ab-btn', {
      type: 'button', title: 'Copy active settings to the other A/B slot',
      onclick: () => {
        const cur = snapParams();
        if (d._ab.active === 'A') d._ab.B = cur; else d._ab.A = cur;
        if (HX.toast) HX.toast('Copied ' + d._ab.active + ' → ' + (d._ab.active === 'A' ? 'B' : 'A'), 1400);
      },
    }, 'A↔B');

    /* Factory Presets selector */
    const presetList = POPUP_PRESETS[popupKind] || POPUP_PRESETS.generic;
    const presetSel = h('select.dw-preset-sel', {
      'aria-label': d.name + ' presets',
      onchange: (e) => {
        const val = e.target.value;
        if (val && val.startsWith('user:')) {
          const pid = val.slice(5);
          const upr = userPresetsFor(d).find((x) => x.id === pid);
          if (upr) {
            applyUserPreset(t, d, upr).then(() => syncAllControls());
          }
          e.target.value = '';
          return;
        }
        const idx = parseInt(val, 10);
        if (idx === -1) {
          (d.params || []).forEach((p, pi) => {
            if (p.def !== undefined) {
              const op = Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
              if (HX.edit) HX.edit(op, p.def, d.name + ' Init'); else p.v = p.def;
            }
          });
          syncAllControls();
          return;
        }
        const pr = presetList[idx];
        if (!pr) return;
        (d.params || []).forEach((p, pi) => {
          let target = null;
          if (pr.match) {
            const nm = String(p.n || '').toLowerCase();
            for (const key in pr.match) {
              if (nm.includes(key)) { target = HX.clamp(pr.match[key], p.min, p.max); break; }
            }
          } else if (pr.scale != null && !p.toggle && Number.isFinite(p.min) && Number.isFinite(p.max)) {
            target = p.min + (p.max - p.min) * pr.scale;
          }
          if (target != null) {
            const op = Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
            if (HX.edit) HX.edit(op, target, d.name + ' · ' + pr.name); else p.v = target;
          }
        });
        syncAllControls();
        if (HX.toast) HX.toast(d.name + ': ' + pr.name, 1600);
      },
    },
      h('option', { value: '' }, 'Presets ▾'),
      h('option', { value: '-1' }, 'Init (Default)'),
      ...userPresetsFor(d).map((upr) => h('option', { value: 'user:' + upr.id }, '★ ' + upr.title)),
      ...presetList.map((pr, idx) => h('option', { value: String(idx) }, pr.name)));

    const saveWinPresetBtn = h('button.btn', {
      type: 'button',
      'data-win-preset-btn': '1',
      title: 'Save current settings as a custom-titled preset for ' + d.name,
      onclick: (e) => {
        e.stopPropagation();
        presetMenu(t, d, e.currentTarget, { openSave: true, onSaved: () => openInAppDeviceWindow(t, d, di) });
      },
    }, '+ Save Preset');

    const resetBtn = h('button.btn', {
      type: 'button',
      onclick: () => {
        (d.params || []).forEach((p, pi) => {
          if (p.def !== undefined) {
            const op = Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
            if (HX.edit) HX.edit(op, p.def, d.name + ' default');
            else p.v = p.def;
          }
        });
        d._dsp.inGain = 0; d._dsp.outGain = 0; d._dsp.mix = mixParamIdx >= 0 ? Number(d.params[mixParamIdx].v) : 100;
        openInAppDeviceWindow(t, d, di);
      },
    }, 'Reset');
    const closeBtn = h('button.btn', {
      type: 'button', 'aria-label': 'Close ' + d.name + ' window',
      onclick: () => { closeInAppDeviceWindow(t, d); render(); },
    }, 'Close ×');

    /* Studio DSP Strip: when connected to the real engine, omit unbacked preview-only controls & fake IN/OUT bars
       (keep engine-backed Dry/Wet only when the plugin exposes a Mix/Wet parameter). */
    const mkSeg = (label, options, getVal, setVal) => {
      const btns = options.map((opt) => h('button.dw-seg-btn' + (getVal() === opt ? '.on' : ''), {
        type: 'button',
        'data-engine-backed': 'false',
        title: UI_PREVIEW_HINT,
        onclick: () => {
          setVal(opt);
          btns.forEach((b, i) => b.classList.toggle('on', options[i] === opt));
          if (sv && sv.sync) sv.sync();
        },
      }, opt));
      return h('div.dw-setting-grp', { 'data-engine-backed': 'false', title: UI_PREVIEW_HINT }, h('span.dw-set-lbl', null, label), h('div.dw-seg', null, btns));
    };
    const previewHint = h('span.dw-preview-hint', {
      'data-engine-backed': 'false',
      title: UI_PREVIEW_HINT,
    }, UI_PREVIEW_HINT);

    const mixParam = hasEngineMix ? d.params[mixParamIdx] : null;
    const mixMin = mixParam && Number.isFinite(mixParam.min) ? mixParam.min : 0;
    const mixMax = mixParam && Number.isFinite(mixParam.max) ? mixParam.max : 100;
    const mixDef = mixParam && Number.isFinite(mixParam.def) ? mixParam.def : mixMax;
    const mixKnob = makePopupKnob({
      label: 'Dry/Wet',
      value: mixParam ? Number(mixParam.v) : (d._dsp.mix != null ? d._dsp.mix : 100),
      min: mixMin,
      max: mixMax,
      def: mixDef,
      step: mixParam && mixParam.step ? mixParam.step : (mixMax > mixMin ? (mixMax - mixMin) / 100 : 1),
      mini: true,
      format: (v) => (mixParam ? fmt(mixParam, v) : (Math.round(v) + '%')),
      onLive: (nv) => {
        d._dsp.mix = nv;
        if (hasEngineMix) {
          const op = Object.assign({ trackId: t.id, param: 'devParam', key: [di, mixParamIdx], realIndex: mixParam.realIndex }, d.real ? { pluginIndex: d.index } : null);
          if (HX.live) HX.live(op, nv); else mixParam.v = nv;
          syncAllControls();
        } else if (sv && sv.sync) sv.sync();
      },
      onCommit: hasEngineMix ? (before, after) => {
        const op = Object.assign({ trackId: t.id, param: 'devParam', key: [di, mixParamIdx], realIndex: mixParam.realIndex }, d.real ? { pluginIndex: d.index } : null);
        if (HX.commit) HX.commit(d.name + ' ' + mixParam.n, [Object.assign({}, op, { before, after })]);
        else if (HX.edit) HX.edit(op, after, d.name + ' ' + mixParam.n);
        syncAllControls();
      } : null,
    });
    mixKnob.setAttribute('data-engine-backed', hasEngineMix ? 'true' : 'false');
    if (!hasEngineMix) mixKnob.setAttribute('title', UI_PREVIEW_HINT);

    let inBar = null, outBar = null, dspStrip = null;
    if (isLiveEngine) {
      dspStrip = h('div.dev-win-dsp', { 'data-engine-backed': hasEngineMix ? 'partial' : 'false' },
        h('div.dw-dsp-left', null, previewHint),
        h('div.dw-dsp-right', null, hasEngineMix ? mixKnob : null));
    } else {
      const chModeGrp = mkSeg('Mode', ['Stereo', 'M/S', 'L/R'], () => d._dsp.mode, (v) => { d._dsp.mode = v; });
      const osGrp = mkSeg('Quality', ['1x', '2x', '4x'], () => d._dsp.os, (v) => { d._dsp.os = v; });
      const autoGainBtn = h('button.dw-chip-btn' + (d._dsp.autoGain ? '.on' : ''), {
        type: 'button', 'aria-pressed': String(!!d._dsp.autoGain), 'data-engine-backed': 'false', title: UI_PREVIEW_HINT,
        onclick: () => { d._dsp.autoGain = !d._dsp.autoGain; autoGainBtn.classList.toggle('on', d._dsp.autoGain); autoGainBtn.setAttribute('aria-pressed', String(d._dsp.autoGain)); },
      }, 'Auto-Gain');
      const deltaBtn = h('button.dw-chip-btn' + (d._dsp.delta ? '.on' : ''), {
        type: 'button', 'aria-pressed': String(!!d._dsp.delta), 'data-engine-backed': 'false', title: UI_PREVIEW_HINT,
        onclick: () => { d._dsp.delta = !d._dsp.delta; deltaBtn.classList.toggle('on', d._dsp.delta); deltaBtn.setAttribute('aria-pressed', String(d._dsp.delta)); },
      }, 'Δ Delta');
      const inKnob = makePopupKnob({
        label: 'Input', value: d._dsp.inGain || 0, min: -18, max: 18, def: 0, step: 0.1, mini: true,
        format: (v) => (v >= 0 ? '+' : '') + v.toFixed(1) + ' dB',
        onLive: (nv) => { d._dsp.inGain = nv; if (sv && sv.sync) sv.sync(); },
      });
      inKnob.setAttribute('data-engine-backed', 'false');
      inKnob.setAttribute('title', UI_PREVIEW_HINT);
      const outKnob = makePopupKnob({
        label: 'Output', value: d._dsp.outGain || 0, min: -18, max: 18, def: 0, step: 0.1, mini: true,
        format: (v) => (v >= 0 ? '+' : '') + v.toFixed(1) + ' dB',
        onLive: (nv) => { d._dsp.outGain = nv; if (sv && sv.sync) sv.sync(); },
      });
      outKnob.setAttribute('data-engine-backed', 'false');
      outKnob.setAttribute('title', UI_PREVIEW_HINT);
      inBar = h('i.dw-mbar-fill');
      outBar = h('i.dw-mbar-fill');
      const ioMeters = h('div.dw-io-meters', { 'data-engine-backed': 'false', title: UI_PREVIEW_HINT },
        h('div.dw-mcol', null, h('span.dw-mtrack', null, inBar), h('span.dw-mlbl', null, 'IN')),
        h('div.dw-mcol', null, h('span.dw-mtrack', null, outBar), h('span.dw-mlbl', null, 'OUT')));
      dspStrip = h('div.dev-win-dsp', { 'data-engine-backed': hasEngineMix ? 'partial' : 'false' },
        h('div.dw-dsp-left', null, chModeGrp, osGrp, h('div.dw-dsp-chips', null, autoGainBtn, deltaBtn), previewHint),
        h('div.dw-dsp-right', null, inKnob, mixKnob, outKnob, ioMeters));
    }

    const latMs = (HX.lowLatency && typeof HX.lowLatency.getDeviceLatencyMs === 'function') ? HX.lowLatency.getDeviceLatencyMs(d) : 0;
    const box = h('div.dev-win-box' + (d.on ? '' : '.bypassed'), null,
      h('div.dev-win-head', null,
        h('div.dev-win-title-row', null,
          pwrBtn,
          h('div.dev-win-title', null,
            h('b', null, plugName(d.name)),
            h('small', null, t.name + ' · ' + kindLabel(d.kind) + (latMs > 0 ? ' · ' + latMs.toFixed(1) + ' ms' : '')))),
        h('div.dev-win-acts', null,
          h('div.dw-ab-grp', { role: 'group', 'aria-label': 'A/B compare' }, btnA, btnB, btnCopyAB),
          presetSel,
          saveWinPresetBtn,
          resetBtn,
          closeBtn)),
      visWrap,
      paramsGrid,
      dspStrip);
    ov.append(box);
    document.body.append(ov);

    /* Demo-only IN / OUT meter preview animation (never rendered or run when connected to the real engine) */
    let meterRaf = 0;
    let onVis = null;
    if (!isLiveEngine && inBar && outBar && typeof requestAnimationFrame === 'function') {
      const tickMeters = () => {
        meterRaf = 0;
        if (openDeviceModal) openDeviceModal.meterRaf = 0;
        if (!ov.isConnected || (typeof document !== 'undefined' && document.hidden)) return;
        const m = t && t.meter;
        const playing = !!((HX.T && HX.T.playing) || (HX.S && HX.S.transport && HX.S.transport.playing));
        const rawDb = m ? Math.max(m.l, m.r) : -90;
        const active = playing && rawDb > -60;
        const base = active ? (HX.meterPos ? HX.meterPos(rawDb) : 0.2) : 0;
        const inH = active ? HX.clamp(base + (d._dsp.inGain || 0) / 48, 0, 1) : 0;
        const outH = active ? (d.on ? HX.clamp(inH + (d._dsp.outGain || 0) / 48, 0, 1) : inH) : 0;
        const inStr = Math.round(inH * 100) + '%';
        const outStr = Math.round(outH * 100) + '%';
        if (inBar.style.height !== inStr) inBar.style.height = inStr;
        if (outBar.style.height !== outStr) outBar.style.height = outStr;
        meterRaf = requestAnimationFrame(tickMeters);
        if (openDeviceModal) openDeviceModal.meterRaf = meterRaf;
      };
      onVis = () => {
        if (!ov.isConnected) return;
        if (document.hidden) {
          if (meterRaf && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(meterRaf);
          meterRaf = 0;
          if (openDeviceModal) openDeviceModal.meterRaf = 0;
        } else if (!meterRaf) {
          meterRaf = requestAnimationFrame(tickMeters);
          if (openDeviceModal) openDeviceModal.meterRaf = meterRaf;
        }
      };
      if (typeof document !== 'undefined' && document.addEventListener) {
        document.addEventListener('visibilitychange', onVis);
      }
      if (!(typeof document !== 'undefined' && document.hidden)) {
        meterRaf = requestAnimationFrame(tickMeters);
      }
    }

    const onKey = (e) => {
      if (e && e.key === 'Escape') {
        if (e.preventDefault) e.preventDefault();
        if (e.stopPropagation) e.stopPropagation();
        closeInAppDeviceWindow(t, d);
        render();
      }
    };
    if (typeof document !== 'undefined' && document.addEventListener) {
      document.addEventListener('keydown', onKey);
    }

    openDeviceModal = { el: ov, sv, t, d, meterRaf, onKey, onVis };
    HX.closeDeviceWindow = () => { closeInAppDeviceWindow(t, d); render(); };
    if (d._editor) d._editor.open = true;
    return true;
  }
  HX.openInAppDeviceWindow = openInAppDeviceWindow;

  async function toggleEditor(t, d, di) {
    if (!hasEditorTools()) {
      if (!d._editor) d._editor = { hasEditor: true, open: false, loaded: true };
      if (d._editor.open) {
        closeInAppDeviceWindow(t, d);
        const eqOv = typeof document !== 'undefined' && document.querySelector && document.querySelector('.sv-modal-backdrop');
        if (eqOv) eqOv.remove();
        d._editor.open = false;
      } else {
        openInAppDeviceWindow(t, d, di);
      }
      render();
      return;
    }
    if (!d._editor) d._editor = { hasEditor: true, open: false, loaded: true, busy: false };
    if (!d._editor.hasEditor || d._editor.busy) return;
    d._editor.busy = true;
    const pluginIndex = d.real ? d.index : di;
    const nextOpen = !d._editor.open;
    const isNativeEnginePlugin = !!(d.real && HX.mcp && HX.mcp.connected);
    try {
      const r = await callDeviceTool(nextOpen ? 'plugin_editor_open' : 'plugin_editor_close', { track: t.id, plugin: pluginIndex });
      d._editor.open = r && typeof r.open === 'boolean' ? r.open : nextOpen;
      if (isNativeEnginePlugin && d._editor.open) {
        focusEngineWindow();
      }
      if (!isNativeEnginePlugin) {
        if (d._editor.open) openInAppDeviceWindow(t, d, di);
        else {
          closeInAppDeviceWindow(t, d);
          const eqOv = typeof document !== 'undefined' && document.querySelector && document.querySelector('.sv-modal-backdrop');
          if (eqOv) eqOv.remove();
        }
      }
      render();
    } catch (e) {
      const msg = (e && e.message) ? e.message : String(e);
      if (nextOpen && /no (editor|window)/i.test(msg)) {
        /* Fallback to in-app interactive device window for stock LV2 / headless plugins */
        if (HX.stockVis && openInAppDeviceWindow(t, d, di)) {
          render();
          return;
        }
        d._editor.hasEditor = false;
        d._editor.open = false;
        render();
      } else if (isNativeEnginePlugin && /abort|timeout|timed out/i.test(msg)) {
        try {
          const st = await callDeviceTool('plugin_editor_state', { track: t.id, plugin: pluginIndex });
          if (st && typeof st.open === 'boolean') {
            d._editor.open = st.open;
            render();
            if (st.open === nextOpen) return;
          }
        } catch (_e) {}
      }
      HX.toast && HX.toast(msg, 3200);
    } finally {
      d._editor.busy = false;
    }
  }
  async function openPluginFromMixer(t, d, di) {
    if (!t) return;
    if (HX.select) HX.select(t.id);
    const devIndex = typeof di === 'number' && di >= 0 ? di : (t.devices ? t.devices.indexOf(d) : -1);
    const openBottomChain = () => {
      const app = typeof document !== 'undefined' ? document.getElementById('app') : null;
      if (app && app.classList.contains('bottom-min') && typeof HX.toggleBottom === 'function') {
        HX.toggleBottom();
      }
      S.ui.bottom = 'devices';
      HX.emit('bottom');
      if (devIndex >= 0 && typeof requestAnimationFrame === 'function') {
        requestAnimationFrame(() => {
          const card = chain && chain.querySelector && chain.querySelector('.dev[data-di="' + devIndex + '"]');
          if (card && card.scrollIntoView) card.scrollIntoView({ behavior: 'smooth', inline: 'nearest', block: 'nearest' });
        });
      }
    };
    if (!d) { openBottomChain(); return; }
    if (d.pluginId === 'hx:modular-rack' || d.uid === 'hx.modular' || /^modular rack$/i.test(String(d.name || ''))) {
      if (HX.modularPlugin && typeof HX.modularPlugin.open === 'function') {
        HX.modularPlugin.open({ mode: 'full' });
        return;
      }
    }
    const isNativeEnginePlugin = !!(d.real && HX.mcp && HX.mcp.connected);
    const ext = isExternalPlugin(d);
    if (isNativeEnginePlugin && hasEditorTools() && ext) {
      if (!d._editor) d._editor = { hasEditor: true, open: false, loaded: true, busy: false };
      else d._editor.hasEditor = true;
      if (d._editor.busy) return;
      d._editor.busy = true;
      const pluginIndex = d.real ? d.index : devIndex;
      try {
        const r = await callDeviceTool('plugin_editor_open', { track: t.id, plugin: pluginIndex });
        const opened = r && typeof r.open === 'boolean' ? r.open : true;
        d._editor.open = opened;
        if (opened) focusEngineWindow();
        render();
        if (opened) return;
      } catch (e) {
        const msg = (e && e.message) ? e.message : String(e);
        if (/no (editor|window)/i.test(msg)) {
          d._editor.hasEditor = false;
          d._editor.open = false;
        } else {
          if (/abort|timeout|timed out/i.test(msg)) {
            try {
              const st = await callDeviceTool('plugin_editor_state', { track: t.id, plugin: pluginIndex });
              if (st && typeof st.open === 'boolean') {
                d._editor.open = st.open;
                render();
                if (st.open) return;
              }
            } catch (_e) {}
          }
          HX.toast && HX.toast(msg, 3200);
        }
      } finally {
        d._editor.busy = false;
      }
    }
    openBottomChain();
  }
  HX.isExternalPlugin = isExternalPlugin;
  HX.openPluginFromMixer = openPluginFromMixer;
  HX.loadPluginEditorState = loadEditorState;
  HX.togglePluginEditor = toggleEditor;

  function isSidechainDevice(t, d) {
    if (!t || t.isMaster || !d || d._scUnsupported) return false;
    if (d.kind === 'comp') return true;
    const text = [d.name || '', d.uid || '', d.uri || '', d.id || ''].join(' ');
    if (/\b(comp|compressor|expander|sidechain|gate)\b/i.test(text)) return true;
    return Array.isArray(d.params) && d.params.some((p) => p && /sidechain/i.test(p.n || ''));
  }

  function hasAudioOutputTrack(x) {
    if (!x) return false;
    if (x.hasAudio === false || x.audioOutputs === 0 || x.nAudioOut === 0) return false;
    if (x.kind === 'midi') {
      if (x.hasAudio === true || (typeof x.audioOutputs === 'number' && x.audioOutputs > 0) || (typeof x.nAudioOut === 'number' && x.nAudioOut > 0)) {
        return true;
      }
      const devs = Array.isArray(x.devices) ? x.devices : [];
      const hasInst = devs.some((dev) => {
        if (!dev || dev.on === false) return false;
        if (dev.isInstrument || deviceCategory(dev) === 'inst') return true;
        const meta = pluginCatalogMeta(dev);
        return !!(meta && meta.isInstrument);
      });
      if (!hasInst) return false;
    }
    return true;
  }

  function sidechainCandidates(t) {
    const own = HX.groups && typeof HX.groups.ofMember === 'function' ? HX.groups.ofMember(t) : null;
    const raw = (S && S.session && Array.isArray(S.session.tracks) && S.session.tracks.length)
      ? S.session.tracks
      : (HX.allTracks ? HX.allTracks() : []);
    const extra = HX.allTracks ? HX.allTracks() : [];
    const seen = new Set();
    const out = [];
    raw.concat(extra).forEach((x) => {
      if (!x || x.id == null || seen.has(String(x.id))) return;
      seen.add(String(x.id));
      if (String(x.id) === String(t.id) || x.isMaster) return;
      if (own && String(own.busId) === String(x.id)) return;
      if (t.real && d_isLiveSession() && !x.real) return;
      if (!hasAudioOutputTrack(x)) return;
      out.push(x);
    });
    return out;
  }

  function d_isLiveSession() {
    return !!(HX.mcp && HX.mcp.connected);
  }

  function findScSwitchParamIndex(d) {
    if (!d || !Array.isArray(d.params)) return -1;
    return d.params.findIndex((p) => p && /^sidechain(\s+(enable|active|on|listen|key))?$/i.test(String(p.n || '').trim()) && p.min === 0 && p.max === 1);
  }

  function syncScSwitchOnDevice(d, di, nextVal) {
    const scPi = findScSwitchParamIndex(d);
    if (scPi < 0) return;
    d.params[scPi].v = nextVal ? 1 : 0;
    syncKnobRef(di, scPi);
  }

  function syncDeviceSidechainRow(di, d) {
    const el = findDeviceCard(di);
    const row = el && el.querySelector ? el.querySelector('.dev-sc-row') : null;
    if (row && typeof row._sync === 'function') row._sync();
    else if (d && typeof d._scSync === 'function') d._scSync();
  }

  if (HX.opHandlers || typeof HX.commit === 'function' || typeof HX.edit === 'function') {
    HX.opHandlers = HX.opHandlers || {};
    HX.opHandlers.devSidechain = {
      storeOwned: true,
      get: (op) => {
        const tr = HX.track && HX.track(op.trackId);
        const dev = tr && Array.isArray(tr.devices) ? tr.devices[op.key] : null;
        return (dev && dev.sidechainSourceId != null) ? String(dev.sidechainSourceId) : '';
      },
      apply: (op, v) => {
        const tr = HX.track && HX.track(op.trackId);
        const dev = tr && Array.isArray(tr.devices) ? tr.devices[op.key] : null;
        if (!dev) return;
        const nextId = v ? String(v) : '';
        dev._scGen = (dev._scGen || 0) + 1;
        dev.sidechainSourceId = nextId;
        dev.sidechainOn = !!nextId;
        if (nextId) {
          dev._lastScSourceId = nextId;
          const src = HX.track && HX.track(nextId);
          if (src && src.name) dev._sidechainSourceName = src.name;
        } else if (op && op.failed && op._prevLast !== undefined) {
          dev._lastScSourceId = op._prevLast;
          dev._sidechainSourceName = op._prevName;
        }
        syncScSwitchOnDevice(dev, op.key, nextId ? 1 : 0);
        syncDeviceSidechainRow(op.key, dev);
      },
      send: async (op, value) => {
        const tr = HX.track && HX.track(op.trackId);
        const dev = tr && Array.isArray(tr.devices) ? tr.devices[op.key] : null;
        const nextId = value ? String(value) : '';
        const pIdx = op.pluginIndex != null ? op.pluginIndex : (dev && dev.index != null ? dev.index : op.key);
        const liveOk = !!(HX.mcp && HX.mcp.connected && dev && dev.real && tr && !tr.isMaster && pIdx != null);
        if (!liveOk) {
          if (HX.log) {
            HX.log('mock', 'plugin_set_sidechain ' + JSON.stringify({
              track_id: String(op.trackId),
              plugin_index: pIdx,
              source_track_id: nextId || 'none',
            }));
          }
          return { ok: true };
        }
        try {
          const r = await HX.mcp.call('plugin_set_sidechain', {
            track_id: String(op.trackId),
            plugin_index: pIdx,
            source_track_id: nextId || 'none',
          });
          if (r && r.sidechain && HX.sidechain && HX.sidechain.info) {
            HX.sidechain.info.set(tr.id + '|' + pIdx, r.sidechain);
          }
          if (r && r.sidechain && r.sidechain.switch && dev) {
            dev.sidechainOn = !!r.sidechain.switch.on;
            syncDeviceSidechainRow(op.key, dev);
          }
          if (dev && dev.real && HX.loadDeviceParams && dev.loaded) {
            HX.loadDeviceParams(tr, dev);
          }
          return r;
        } catch (err) {
          if (dev) {
            dev._lastScSourceId = op._prevLast;
            dev._sidechainSourceName = op._prevName;
          }
          if (dev && dev.real && HX.loadDeviceParams && dev.loaded) {
            HX.loadDeviceParams(tr, dev);
          }
          const e = new Error('Sidechain routing failed: ' + ((err && err.message) || err));
          e.plain = true;
          e.cause = err;
          throw e;
        }
      },
    };
  }
  if (HX.describeOp) {
    const describePrevSc = HX.describeOp;
    HX.describeOp = function (op) {
      if (op && op.param === 'devSidechain') {
        const tr = HX.track && HX.track(op.trackId);
        const dev = tr && Array.isArray(tr.devices) ? tr.devices[op.key] : null;
        const pIdx = op.pluginIndex != null ? op.pluginIndex : (dev && dev.index != null ? dev.index : op.key);
        return {
          tool: 'plugin_set_sidechain',
          args: { track_id: String(op.trackId), plugin_index: pIdx, source_track_id: op.after || 'none' },
        };
      }
      return describePrevSc(op);
    };
  }

  function buildSidechainBar(t, d, di) {
    if (!isSidechainDevice(t, d)) return null;
    const candidates = sidechainCandidates(t);
    let curId = d.sidechainSourceId != null ? String(d.sidechainSourceId) : '';
    if (!curId && HX.sidechain && HX.sidechain.info && d.index != null) {
      const cached = HX.sidechain.info.get(t.id + '|' + d.index);
      if (cached && Array.isArray(cached.sources) && cached.sources[0] && cached.sources[0].trackId != null) {
        curId = String(cached.sources[0].trackId);
        d.sidechainSourceId = curId;
      }
    }
    const sel = h('select.dev-sc-sel', {
      'aria-label': 'Sidechain key source for ' + d.name,
      'data-info': d.name + ' · choose external key track for sidechain ducking / compression',
    });
    sel.append(h('option', { value: '' }, 'None (Internal)'));
    candidates.forEach((x) => {
      const opt = h('option', { value: String(x.id) }, x.name || String(x.id));
      if (String(x.id) === curId) opt.selected = true;
      sel.append(opt);
    });
    if (curId && !candidates.some((x) => String(x.id) === curId)) {
      sel.append(h('option', { value: curId, selected: true }, d._sidechainSourceName || curId));
    }
    sel.value = curId;

    const pill = h('button.dev-sc-pill' + (curId ? '.on' : ''), {
      type: 'button',
      'aria-pressed': String(!!curId),
      'aria-label': 'Toggle sidechain key on ' + d.name,
      'data-info': 'Sidechain key routing (' + (curId ? 'Active' : 'Internal') + ')',
    }, 'SC');

    const row = h('div.dev-sc-row' + (curId ? '.active' : ''), {
      onpointerdown: (e) => e.stopPropagation(),
    }, pill, h('span.dev-sc-lbl', null, 'Key From:'), sel);

    function syncPill() {
      const active = !!(d.sidechainSourceId);
      pill.classList.toggle('on', active);
      pill.setAttribute('aria-pressed', String(active));
      pill.setAttribute('data-info', 'Sidechain key routing (' + (active ? 'Active' : 'Internal') + ')');
      row.classList.toggle('active', active);
    }

    function syncScSwitchParam(nextVal) {
      syncScSwitchOnDevice(d, di, nextVal);
    }

    function syncBar() {
      const cur = d.sidechainSourceId != null ? String(d.sidechainSourceId) : '';
      const opts = sel.options ? Array.from(sel.options) : (sel.children || sel.kids || []);
      if (cur && !opts.some((o) => o && String(o.value) === cur)) {
        sel.append(h('option', { value: cur }, d._sidechainSourceName || cur));
      }
      sel.value = cur;
      syncPill();
    }
    row._sync = syncBar;
    d._scSync = syncBar;

    function applySource(val) {
      const prevId = d.sidechainSourceId != null ? String(d.sidechainSourceId) : '';
      const prevOn = !!d.sidechainOn;
      const prevLast = d._lastScSourceId;
      const prevName = d._sidechainSourceName;
      const nextId = val ? String(val) : '';
      if (nextId === prevId) return;

      const srcTrack = nextId
        ? (candidates.find((x) => String(x.id) === nextId) || (HX.track && HX.track(nextId)) || null)
        : null;
      const opts = sel.options ? Array.from(sel.options) : (sel.children || sel.kids || []);
      const matchedOpt = opts.find((o) => o && String(o.value) === nextId);
      const optText = (sel.options && sel.selectedIndex >= 0 && sel.options[sel.selectedIndex])
        ? sel.options[sel.selectedIndex].textContent
        : (matchedOpt ? matchedOpt.textContent : '');
      const srcName = srcTrack ? srcTrack.name : (optText || nextId);
      const msg = nextId
        ? ('Sidechain of ' + d.name + ' fed by ' + srcName)
        : ('Sidechain of ' + d.name + ' set to internal');

      const liveOk = !!(HX.mcp && HX.mcp.connected && d.real && !t.isMaster && d.index != null);
      const canOp = !!(HX.opHandlers && HX.opHandlers.devSidechain && (typeof HX.edit === 'function' || typeof HX.commit === 'function'));

      if (canOp) {
        if (nextId && srcName) d._sidechainSourceName = srcName;
        const op = {
          trackId: t.id,
          param: 'devSidechain',
          key: di,
          before: prevId,
          after: nextId,
          _prevLast: prevLast,
          _prevName: prevName,
        };
        if (d.real) op.pluginIndex = d.index;
        const p = typeof HX.commit === 'function'
          ? HX.commit(msg, [op])
          : HX.edit(op, nextId, msg);
        if (!liveOk) {
          if (HX.toast) HX.toast(msg);
        } else if (p && typeof p.then === 'function') {
          p.then(() => {
            if (!op.failed && HX.toast) HX.toast(msg);
          });
        }
        return;
      }

      if (nextId) d._lastScSourceId = nextId;
      if (nextId && srcName) d._sidechainSourceName = srcName;
      d._scGen = (d._scGen || 0) + 1;
      d.sidechainSourceId = nextId;
      d.sidechainOn = !!nextId;
      sel.value = nextId;
      syncPill();
      syncScSwitchParam(nextId ? 1 : 0);

      if (liveOk) {
        HX.mcp.call('plugin_set_sidechain', {
          track_id: String(t.id),
          plugin_index: d.index,
          source_track_id: nextId || 'none',
        }).then((r) => {
          if (r && r.sidechain && HX.sidechain && HX.sidechain.info) {
            HX.sidechain.info.set(t.id + '|' + d.index, r.sidechain);
          }
          if (r && r.sidechain && r.sidechain.switch) {
            d.sidechainOn = !!r.sidechain.switch.on;
            syncPill();
          }
          if (d.real && HX.loadDeviceParams && d.loaded) HX.loadDeviceParams(t, d);
          if (HX.toast) HX.toast(msg);
        }).catch((err) => {
          d.sidechainSourceId = prevId;
          d.sidechainOn = prevOn;
          d._lastScSourceId = prevLast;
          d._sidechainSourceName = prevName;
          sel.value = prevId;
          syncPill();
          syncScSwitchParam(prevId ? 1 : 0);
          if (d.real && HX.loadDeviceParams && d.loaded) HX.loadDeviceParams(t, d);
          if (HX.toast) HX.toast('Sidechain routing failed: ' + ((err && err.message) || err));
        });
      } else {
        if (HX.log) {
          HX.log('mock', 'plugin_set_sidechain ' + JSON.stringify({
            track_id: String(t.id),
            plugin_index: d.index != null ? d.index : di,
            source_track_id: nextId || 'none',
          }));
        }
        if (HX.toast) HX.toast(msg);
      }
    }

    sel.addEventListener('change', (e) => {
      e.stopPropagation();
      applySource(sel.value);
    });

    pill.addEventListener('click', (e) => {
      e.stopPropagation();
      if (d.sidechainSourceId) {
        applySource('');
      } else if (d._lastScSourceId && candidates.some((x) => String(x.id) === String(d._lastScSourceId))) {
        applySource(d._lastScSourceId);
      } else if (sel.focus) {
        sel.focus();
      }
    });

    const canFetchLive = !!(HX.mcp && HX.mcp.connected && d.real && !t.isMaster && d.index != null && (!HX.mcp.has || HX.mcp.has('plugin_get_sidechain')));
    if (canFetchLive && !d._scLoaded && !d._scLoading) {
      d._scLoading = true;
      const fetchGen = d._scGen || 0;
      HX.mcp.call('plugin_get_sidechain', {
        track_id: String(t.id),
        plugin_index: d.index,
      }, { quiet: true }).then((r) => {
        d._scLoaded = true;
        d._scLoading = false;
        const sc = r && Array.isArray(r.sidechains) ? r.sidechains[0] : (r && r.sidechain ? r.sidechain : null);
        if (sc && HX.sidechain && HX.sidechain.info) {
          HX.sidechain.info.set(t.id + '|' + d.index, sc);
        }
        if (sc && sc.canSidechain === false) {
          d._scUnsupported = true;
          row.hidden = true;
          return;
        }
        if ((d._scGen || 0) !== fetchGen) return;
        const src = sc && Array.isArray(sc.sources) && sc.sources[0] ? sc.sources[0] : null;
        const fetchedId = src && src.trackId != null ? String(src.trackId) : '';
        const fetchedName = src && src.name ? String(src.name) : '';
        d.sidechainSourceId = fetchedId;
        if (fetchedId) {
          d._lastScSourceId = fetchedId;
          if (fetchedName) d._sidechainSourceName = fetchedName;
          const opts = sel.options ? Array.from(sel.options) : (sel.children || sel.kids || []);
          const exists = opts.some((o) => o && o.value === fetchedId);
          if (!exists) sel.append(h('option', { value: fetchedId }, fetchedName || fetchedId));
        }
        d.sidechainOn = !!(sc && sc.switch ? sc.switch.on : fetchedId);
        sel.value = fetchedId;
        syncPill();
      }).catch(() => {
        d._scLoaded = true;
        d._scLoading = false;
      });
    }

    return row;
  }

  function device(t, d, di) {
    const touched = HX.preview && HX.preview.touchesDevice(t.id, di);
    const el = h('div.dev' + (d.on ? '' : '.off') + (touched ? '.ai-touch' : ''), { 'data-di': di, 'data-cat': deviceCategory(d) });
    const flip = () => HX.edit(Object.assign({ trackId: t.id, param: 'devOn', key: di }, d.real ? { pluginIndex: d.index } : null), !d.on, (d.on ? 'Bypass ' : 'Enable ') + d.name + ' on ' + t.name);
    const led = h('button.led', { 'aria-label': (d.on ? 'Bypass ' : 'Turn on ') + d.name + ' on ' + t.name, 'aria-pressed': String(!!d.on), 'data-info': 'Active · ' + (d.on ? 'click to bypass ' : 'bypassed: click to turn on ') + d.name, onclick: flip });
    const del = h('button.dev-x', { 'aria-label': 'Remove ' + d.name + ' from ' + t.name + ' (press twice)', 'data-info': 'Remove ' + d.name + ' (click twice)' }, '×');
    /* the confirm stays armed for REMOVE_ARM_MS or until the pointer leaves the button; it is kept by track and
       device, so a refresh of the panel (the 3-second read) does not disarm it */
    const ak = t.id + '|' + d.id;
    const show = (on) => { del.classList.toggle('arm', on); del.textContent = on ? 'Remove?' : '×'; };
    const disarm = () => { if (removeArm.key === ak) { clearTimeout(removeArm.timer); removeArm.key = null; } show(false); };
    if (removeArm.key === ak && Date.now() < removeArm.until) show(true);
    del.addEventListener('click', (e) => {
      e.stopPropagation();
      if (!(removeArm.key === ak && Date.now() < removeArm.until)) {
        clearTimeout(removeArm.timer);
        Object.assign(removeArm, { key: ak, until: Date.now() + HX.REMOVE_ARM_MS });
        removeArm.timer = setTimeout(() => { if (removeArm.key === ak) removeArm.key = null; const b = document.querySelector('.dev-x.arm'); if (b) { b.classList.remove('arm'); b.textContent = '×'; } }, HX.REMOVE_ARM_MS);
        show(true);
        return;
      }
      disarm();
      HX.liveEngine.removePlugin(t, d);
    });
    del.addEventListener('pointerleave', () => { if (del.isConnected) disarm(); });   // not when a refresh took the button away
    let edBtn = null;
    if (hasEditorTools()) {
      if (!d._editor || !d._editor.loaded) loadEditorState(t, d, di);
      if (d._editor && d._editor.hasEditor) {
        edBtn = h('button.dev-ed' + (d._editor.open ? '.open' : ''), {
          'data-editor-di': di,
          'aria-pressed': String(!!d._editor.open),
          'data-info': (d._editor.open ? 'Close ' : 'Open ') + d.name + ' editor window',
          onclick: (e) => { e.stopPropagation(); toggleEditor(t, d, di); },
        }, d._editor.open ? 'Close window' : 'Open window');
      }
    }
    const what = d.real ? (HX.liveEngine.plugins && HX.liveEngine.whatFor(d.name)) || '' : '';
    const mpe = d.real ? (HX.liveEngine.plugins && HX.liveEngine.mpeFor && HX.liveEngine.mpeFor(d.name)) || '' : '';
    const hasDef = d.params.some((p) => p.def !== undefined);
    const savedCount = userPresetsFor(d).length;
    if (!d._ab) {
      const snap = (d.params || []).map((p) => p.v);
      d._ab = { active: 'A', A: snap.slice(), B: snap.slice() };
    }
    const abBtn = (d.params && d.params.length)
      ? h('button.dev-ab' + (d._ab.active === 'B' ? '.on' : ''), {
          type: 'button',
          title: 'A/B Compare ' + d.name + ' (click to toggle A/B · Shift+click to copy current state to other slot)',
          'aria-label': 'A/B compare ' + d.name + ' (' + d._ab.active + ')',
          onclick: (e) => {
            e.stopPropagation();
            const curSnap = (d.params || []).map((p) => p.v);
            if (e.shiftKey) {
              if (d._ab.active === 'A') d._ab.B = curSnap.slice();
              else d._ab.A = curSnap.slice();
              HX.toast && HX.toast('Copied ' + d.name + ' slot ' + d._ab.active + ' → ' + (d._ab.active === 'A' ? 'B' : 'A'));
              return;
            }
            const nextSlot = d._ab.active === 'A' ? 'B' : 'A';
            d._ab[d._ab.active] = curSnap.slice();
            d._ab.active = nextSlot;
            const target = d._ab[nextSlot] || [];
            (d.params || []).forEach((p, pi) => {
              if (target[pi] === undefined) return;
              const op = Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
              if (HX.live) HX.live(op, target[pi]);
              else p.v = target[pi];
            });
            abBtn.textContent = nextSlot;
            abBtn.classList.toggle('on', nextSlot === 'B');
            if (HX.emit) HX.emit('devices', t.id);
          },
        }, d._ab.active)
      : null;
    const pre = h('button.dev-pre', {
      type: 'button',
      'data-preset-btn': String(di),
      'aria-label': 'Presets of ' + d.name,
      'data-info': d.name + ' · save custom-titled presets or load saved / factory presets' + (hasDef ? ' and default settings' : ''),
      onclick: (e) => { e.stopPropagation(); presetMenu(t, d, e.currentTarget); },
    }, savedCount > 0 ? ('Presets (' + savedCount + ')') : 'Presets');
    const llBadge = HX.lowLatency && HX.lowLatency.deviceBadge ? HX.lowLatency.deviceBadge(t, d) : null;
    const extPlugin = isExternalPlugin(d);
    const title = (extPlugin && !d._showRawParams)
      ? h('div.dev-t', { 'data-info': plugName(d.name) + (what ? ' · ' + what : '') + (mpe ? ' · ' + mpe : '') + (plugMaker(d) ? ' · ' + plugMaker(d) : '') + ' · drag the title to move it' }, led, h('b', null, plugName(d.name)), llBadge, abBtn, pre, del)
      : h('div.dev-t', { 'data-info': plugName(d.name) + (what ? ' · ' + what : '') + (mpe ? ' · ' + mpe : '') + (plugMaker(d) ? ' · ' + plugMaker(d) : '') + ' · drag the title to move it' }, led, h('span.dev-act', { onclick: flip, 'data-info': 'Active · ' + (d.on ? 'click to bypass ' : 'bypassed: click to turn on ') + plugName(d.name) }, d.on ? 'Active' : 'Bypassed'), h('b', null, plugName(d.name)), what ? h('span.dev-what', null, what) : null, llBadge, h('small', null, d.real ? (d.post ? 'post · ' : '') + (d.index + 1) : kindLabel(d.kind)), abBtn, pre, edBtn, del);
    title.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      if (!HX.openContextMenu) return;
      HX.openContextMenu(e.clientX, e.clientY, [
        { header: d.name },
        HX.askAIForSelection && { label: '✦ Ask AI to tweak ' + d.name + '…', run: () => HX.askAIForSelection({ kind: 'device', track: t, device: d }) },
        { sep: true },
        { label: d.on ? 'Deactivate / Bypass Device' : 'Activate Device', checked: !!d.on, run: flip },
        { label: 'Duplicate Device', kbd: '⌘D', run: async () => {
          if (d.real && HX.mcp && HX.mcp.connected && d.uniqueId && (!HX.mcp.has || HX.mcp.has('plugin_add_by_unique_id'))) {
            try {
              const targetPos = (typeof d.index === 'number' ? d.index + 1 : t.devices.length);
              const res = await HX.mcp.call('plugin_add_by_unique_id', {
                id: String(t.id),
                uniqueId: String(d.uniqueId),
                position: targetPos,
                enabled: !!d.on,
              });
              const newIdx = (res && typeof res.pluginIndex === 'number') ? res.pluginIndex : targetPos;
              if ((!HX.mcp.has || HX.mcp.has('plugin_set_parameter_by_index_value')) && Array.isArray(d.params)) {
                for (let pi = 0; pi < d.params.length; pi++) {
                  const p = d.params[pi];
                  const paramIdx = typeof p.realIndex === 'number' ? p.realIndex : pi;
                  if (typeof p.v === 'number' && isFinite(p.v)) {
                    await HX.mcp.call('plugin_set_parameter_by_index_value', {
                      id: String(t.id),
                      pluginIndex: newIdx,
                      parameterIndex: paramIdx,
                      value: p.v,
                    }).catch(() => {});
                  }
                }
              }
              if (HX.liveEngine && HX.liveEngine.refresh) HX.liveEngine.refresh();
              HX.toast('Duplicated ' + d.name);
              return;
            } catch (err) {
              HX.log && HX.log('err', 'duplicate device · ' + ((err && err.message) || err));
            }
          }
          if (d.real && HX.liveEngine && HX.liveEngine.addPlugin) {
            HX.toast('Add another ' + d.name + ' from the plug-in picker');
            if (HX.openDevicePicker) HX.openDevicePicker(t, title);
          } else {
            const copy = JSON.parse(JSON.stringify(d));
            copy.id = 'dev_' + Date.now();
            t.devices.splice(di + 1, 0, copy);
            if (HX.emit) HX.emit('devices', t.id);
            render();
            HX.toast('Duplicated ' + d.name);
          }
        } },
        { label: 'Reset Parameters to Default', run: () => {
          let changed = 0;
          (d.params || []).forEach((p, pi) => {
            if (p.def !== undefined && Math.abs(p.v - p.def) > 1e-6) {
              HX.edit(Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null), p.def, d.name + ' ' + p.n + ' default');
              changed++;
            }
          });
          HX.toast(changed ? ('Reset ' + d.name + ' to defaults') : (d.name + ' is already at defaults'));
        } },
        { label: 'Save Preset…', run: () => presetMenu(t, d, title, { openSave: true }) },
        { label: 'Presets…', run: () => presetMenu(t, d, title) },
        { sep: true },
        { label: 'Add Device After…', run: () => HX.openDevicePicker && HX.openDevicePicker(t, title) },
        { label: 'Map to DJ Macro…', run: () => {
          if (HX.setView) HX.setView('dj');
          setTimeout(() => { const b = document.getElementById('djMapMode'); if (b && !b.classList.contains('active')) b.click(); }, 80);
        } },
        { sep: true },
        { label: 'Delete Device', kbd: '⌫', danger: true, run: () => {
          if (d.real && HX.liveEngine && HX.liveEngine.removePlugin) HX.liveEngine.removePlugin(t, d);
          else { t.devices.splice(di, 1); if (HX.emit) HX.emit('devices', t.id); render(); HX.toast('Removed ' + d.name); }
        } },
      ], d.name + ' device options');
    });
    el.append(title);
    bindMove(title, el, t, di);
    const body = h('div.dev-b');
    if (extPlugin && !d._showRawParams) {
      el.classList.add('dev-ext');
      const meta = pluginCatalogMeta(d);
      const fmtLabel = (meta && (meta.typeLabel || meta.type)) || 'Plug-in';
      const maker = plugMaker(Object.assign({ name: d.name, maker: d.maker }, meta));
      const isOpen = !!(d._editor && d._editor.open);
      const openBtn = h('button.dev-ext-open' + (isOpen ? '.open' : ''), {
        type: 'button',
        'aria-pressed': String(isOpen),
        'data-info': (isOpen ? 'Close ' : 'Open ') + d.name + ' native plug-in window',
        onclick: (e) => {
          e.stopPropagation();
          if (!d._editor) d._editor = { hasEditor: true, open: false, loaded: true };
          else d._editor.hasEditor = true;
          if (!hasEditorTools()) {
            if (d._editor.open) {
              closeInAppDeviceWindow(t, d);
              const eqOv = typeof document !== 'undefined' && document.querySelector && document.querySelector('.sv-modal-backdrop');
              if (eqOv) eqOv.remove();
            } else {
              openInAppDeviceWindow(t, d, di);
            }
            render();
            return;
          }
          toggleEditor(t, d, di);
        },
      }, h('span.dev-ext-ico', { 'aria-hidden': 'true' }, '⊞'), h('span', null, isOpen ? 'Close Window' : 'Open Window'));
      const subTxt = [maker, fmtLabel].filter(Boolean).join(' · ') || 'External Plug-in';
      const rawTog = (d.real || (d.params && d.params.length))
        ? h('button.dev-ext-raw', {
          type: 'button',
          'data-info': 'Show raw parameter controls for automation',
          onclick: (e) => {
            e.stopPropagation();
            d._showRawParams = true;
            if (d.real && !d.loaded && HX.loadDeviceParams) HX.loadDeviceParams(t, d);
            render();
          },
        }, d.params && d.params.length ? ('Parameters (' + d.params.length + ')') : 'Parameters')
        : null;
      body.classList.add('dev-ext-body');
      body.append(h('div.dev-ext-card', null,
        h('div.dev-ext-meta', null, subTxt),
        openBtn,
        rawTog));
      if (HX.drumRack) HX.drumRack.decorate(t, d, body);
      el.append(body);
      const scBarExt = buildSidechainBar(t, d, di);
      if (scBarExt) el.append(scBarExt);
      else if (HX.sidechain) HX.sidechain.decorate(t, d, el);
      return el;
    }
    const vk = vizKind(d);
    const tk = tapsAvailable() ? tapKind(d) : null;
    const sv = HX.stockVis && HX.stockVis.mount ? HX.stockVis.mount(body, t, d, { deviceIndex: di }) : null;
    const svKind = sv && HX.stockVis && HX.stockVis.classify ? HX.stockVis.classify(d) : null;
    if (sv) {
      el._stockVis = sv;
      if (svKind === 'eq') body.classList.add('eq-viz-only');
    } else if (vk || tk) {
      const cv = h('canvas.viz' + (d.real ? '.real' : ''), d.real && vk ? { 'data-info': d.name + ' · drawn from its settings' + (vk === 'realdyn' ? '; the bar is the gain reduction it reports' : '') } : null);
      body.append(cv);
      requestAnimationFrame(() => drawViz(cv, d, t));
      el._viz = { cv, d, t };
      if (tk === 'spectrum' && d.real && !d._resp && !d._noResp) fetchResponse(t, d, cv);
    }
    /* every input control the plug-in declares, in its own groups (or by band / first word when it names none):
       knobs for ranges, a menu for a choice, a switch for a toggle. Columns of ROWS, so a big plug-in grows sideways
       and nothing is behind a button; past FOLD controls the groups after the first fold to their names. */
    if (d.real && !d.params.length) body.append(h('span.label', null, d.loaded ? 'No input controls' : 'Loading parameters…'));
    const groups = svKind === 'eq' ? [] : groupParams(d);
    const compactCard = !sv && !vk && !tk && groups.length === 1 && groups[0].items.length <= 4;
    if (compactCard) body.classList.add('compact');
    const fold = d.params.length > FOLD && groups.length > 1;
    if (groups.length > 1 && body.classList) body.classList.add('has-multi-groups');
    groups.forEach((g, gi) => {
      const og = d.openGroups && d.openGroups[g.name];   // a group the person shut stays shut after "All"
      const open = !fold || gi === 0 || (og === undefined ? !!d.expanded : !!og);
      const collapsible = groups.length > 1 && (!!g.name || (fold && gi > 0));
      const isOpen = collapsible && og !== undefined ? !!og : open;
      const box = h('div.pgroup' + (isOpen ? '' : '.shut'));
      if (g.name || groups.length > 1) {
        const gLabel = g.name || 'Main';
        const hd = collapsible
          ? h('button.pg-h', {
            type: 'button',
            'aria-expanded': String(isOpen),
            'data-info': (isOpen ? 'Hide ' : 'Show ') + (g.name || 'Other') + ' · ' + g.items.length + ' controls',
            onclick: () => { d.openGroups = d.openGroups || {}; d.openGroups[g.name] = !isOpen; render(); },
          },
            h('span.pg-chev', { 'aria-hidden': 'true' }, isOpen ? '▾' : '▸'),
            gLabel,
            h('i', null, String(g.items.length)))
          : h('div.pg-h', null, gLabel);
        box.append(hd);
      }
      if (isOpen) {
        const rows = g.items.length <= 3 ? 1 : g.items.length <= 4 ? 2 : Math.min(ROWS, g.items.length);
        const ps = h('div.params', { 'data-max-rows': String(rows), style: { '--rows': rows, '--eff-rows': Math.min(rows, 2) } });
        g.items.forEach((x) => ps.append(control(t, d, di, x.p, x.pi, el, x.short || x.p.n)));
        box.append(ps);
      }
      body.append(box);
    });
    if (fold) body.append(h('button.pmore', { onclick: () => { d.expanded = !d.expanded; d.openGroups = {}; render(); }, 'data-info': (d.expanded ? 'Fold the groups of ' : 'Open every group of ') + d.name + ' · ' + d.params.length + ' controls' }, d.expanded ? 'Fold' : 'All ' + d.params.length));
    if (d.outs && d.outs.length) {
      const visibleOuts = d.outs.filter((o) => !/^(?:signal\s+)?latency$/i.test(String(o && o.n || '').trim()));
      if (visibleOuts.length) {
        const outs = h('div.outs', { 'data-info': d.name + ' · readings from the plug-in (refreshed while shown)' });
        visibleOuts.slice(0, d.expanded ? 24 : 6).forEach((o) => { const v = h('span.mono'); o._el = v; const nm = o.n + (o.unit ? ' (' + o.unit + ')' : ''); outs.append(h('span.label', { 'data-info': nm }, nm), v); });
        el._outs = d;
        body.append(outs);
        syncOuts(d);
      }
    }
    if (HX.samplerUI) {
      const smp = HX.samplerUI.decorate(t, d, body);   /* Simpler/Sampler waveform & MPE panel: js/sampler_ui.js */
      if (smp && smp._redraw) el._samplerRedraw = smp._redraw;
    }
    if (HX.drumRack) HX.drumRack.decorate(t, d, body);     /* 16-pad GM drum rack: js/drum_rack.js */
    el.append(body);
    const scBar = buildSidechainBar(t, d, di);
    if (scBar) el.append(scBar);
    else if (HX.sidechain) HX.sidechain.decorate(t, d, el);   /* sidechain source picker: js/sidechain.js */
    if (HX.crtMeters && typeof HX.crtMeters.decorateCard === 'function') {
      HX.crtMeters.decorateCard(el, t, d, { deviceIndex: di });
    }
    return el;
  }
  const ROWS = 3, FOLD = 36;
  /* the groups of a device's controls: the plug-in's own (LV2 port groups), else found in its labels: controls
     that end in the same band name ("Gain 1", "Frequency 1") or start with the same word (three or more) */
  const ownEnable = (p) => /^enabled?$/i.test(String(p.n || '').trim()) && p.min === 0 && p.max === 1;
  function groupParams(d) {
    const items = d.params.map((p, pi) => ({ p, pi })).filter((x) => !ownEnable(x.p));   // its own Enable is the header's Active button
    if (!items.length) return [];
    let key = (p) => p.group || '';
    const named = items.some((x) => x.p.group);
    if (!named && items.length > 8) {
      const tail = (n) => { const m = /^(.+?)[ _-]+([0-9]{1,2}|[A-Z])$/.exec(n); return m ? m[2] : ''; };
      const head = (n) => { const m = /^([A-Za-z][A-Za-z/-]{2,})[ _:-]+\S/.exec(n); return m ? m[1] : ''; };
      const count = (fn, of) => { const c = {}; of.forEach((x) => { const k = fn(x.p.n); if (k) c[k] = (c[k] || 0) + 1; }); return c; };
      const tc = count(tail, items), tails = Object.keys(tc).filter((k) => tc[k] >= 2);
      const banded = items.filter((x) => tails.includes(tail(x.p.n)));
      const useTail = banded.length >= items.length / 2;                 // bands first ("Gain 1", "Frequency 1" ...)
      const rest = useTail ? items.filter((x) => !banded.includes(x)) : items;
      const hc = count(head, rest), heads = Object.keys(hc).filter((k) => hc[k] >= 3);
      key = (p) => (useTail && tails.includes(tail(p.n)) ? 'Band ' + tail(p.n) : heads.includes(head(p.n)) ? '\u0001' + head(p.n) : '');
    }
    const out = [], by = new Map();
    items.forEach((x) => { const k = key(x.p); if (!by.has(k)) { by.set(k, { name: k, items: [] }); out.push(by.get(k)); } by.get(k).items.push(x); });
    /* in a group found in the labels, a control is called by what is left of its label: "Gain 1" in Band 1 is "Gain",
       "High Pass Slope" in High Pass is "Slope" (the whole label stays in the hint) */
    if (!named) out.forEach((g) => {
      if (/^Band /.test(g.name)) g.items.forEach((x) => { x.short = x.p.n.replace(/[ _-]+([0-9]{1,2}|[A-Z])$/, ''); });
      else if (g.name[0] === '\u0001') {
        const ws = g.items.map((x) => x.p.n.split(/[ _:-]+/)); let n = 0;
        while (ws.every((w) => w[n] !== undefined && w[n] === ws[0][n])) n++;
        g.name = ws[0].slice(0, Math.max(1, n)).join(' ');
        g.items.forEach((x, i) => { x.short = ws[i].slice(n).join(' ') || x.p.n; });
      }
    });
    const main = out.findIndex((g) => g.name === '');               // the controls of no group ("Main") come first
    if (main > 0) out.unshift(out.splice(main, 1)[0]);
    return out;
  }
  HX.devGroups = groupParams;
  const tip = (d, p, how) => d.name + ' · ' + p.n + (p.doc ? ' · ' + p.doc : '') + ' · ' + how;
  /* one control */
  function control(t, d, di, p, pi, el, name) {
    const op = () => Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
    const ai = HX.preview && HX.preview.touchesParam(t.id, di, pi);
    const mappedBy = HX.djMacroMap && HX.djMacroMap.mappedLabel ? HX.djMacroMap.mappedLabel(t.id, di, pi) : null;
    const attachMapHook = (wrapEl) => {
      if (mappedBy) {
        wrapEl.classList.add('dj-mapped');
        wrapEl.append(h('span.dj-mapped-tag', { title: 'Mapped to DJ Macro: ' + mappedBy }, mappedBy));
      }
      wrapEl.addEventListener('pointerdown', (ev) => {
        if (HX.djMacroMap && HX.djMacroMap.isArmed && HX.djMacroMap.isArmed()) {
          ev.preventDefault();
          ev.stopPropagation();
          HX.djMacroMap.bind(t, d, di, p, pi);
        }
      }, true);
      return wrapEl;
    };
    if (p.toggle) {
      const on = () => p.v > (p.min + p.max) / 2;
      const b = h('button.ptog' + (on() ? '.on' : ''), { 'aria-pressed': String(on()), title: name, 'data-info': tip(d, p, 'click to switch') }, name);
      b.addEventListener('click', () => HX.edit(op(), on() ? p.min : p.max, t.name + ' · ' + d.name + ' ' + p.n));
      addKnobRef({ t, di, pi, sync: () => { b.classList.toggle('on', on()); b.setAttribute('aria-pressed', String(on())); }, el });
      return attachMapHook(h('div.param' + (ai ? '.ai' : ''), null, b));
    }
    if (p.menu) {
      const pts = p.points;
      const near = (v) => { let b = 0; pts.forEach((q, i) => { if (Math.abs(q.value - v) < Math.abs(pts[b].value - v)) b = i; }); return b; };
      const sel = h('select.psel', { 'aria-label': d.name + ' ' + p.n, 'data-info': tip(d, p, 'choose one' + (p.def !== undefined ? ', double-click the name for the default' : '')) });
      pts.forEach((q, i) => sel.append(h('option', { value: String(i) }, q.label)));
      sel.value = String(near(p.v));
      sel.addEventListener('change', () => HX.edit(op(), pts[+sel.value].value, t.name + ' · ' + d.name + ' ' + p.n + ' ' + pts[+sel.value].label));
      sel.addEventListener('pointerdown', (e) => e.stopPropagation());
      addKnobRef({ t, di, pi, sync: () => { sel.value = String(near(p.v)); }, el });
      const lab = h('span.label', { title: p.n }, name);
      if (p.def !== undefined) lab.addEventListener('dblclick', () => HX.edit(op(), p.def, t.name + ' · ' + d.name + ' ' + p.n + ' default'));
      return attachMapHook(h('div.param.wide' + (ai ? '.ai' : ''), null, lab, sel));
    }
    const k = h('div.knob' + (p.min < 0 && p.max > 0 ? '.bi' : ''), { 'data-info': tip(d, p, 'drag, shift = fine' + (p.def !== undefined ? ', double-click = ' + fmt(p, p.def) : '')) });
    const knobTicks = makeKnobTicks();
    if (knobTicks) k.append(knobTicks);
    const pv = h('span.pv');
    const wrap = h('div.param' + (ai ? '.ai' : ''), null, h('span.label', { title: p.n }, name), k, pv);
    const sync = () => { k.style.setProperty('--v', HX.clamp(toN(p, p.v), 0, 1)); pv.textContent = fmt(p, p.v); };
    sync();
    addKnobRef({ t, di, pi, sync, el });
    const pts = p.points;
    const ix = (v) => { let b = 0; pts.forEach((q, i) => { if (Math.abs(q.value - v) < Math.abs(pts[b].value - v)) b = i; }); return b; };
    HX.bindDrag(k, op, {
      toPos: pts ? (v) => (pts.length > 1 ? ix(v) / (pts.length - 1) : 0) : (v) => HX.clamp(toN(p, v), 0, 1),
      fromPos: pts ? (n) => pts[Math.round(n * (pts.length - 1))].value : (n) => { const v = fromN(p, n); return p.labels || p.step ? Math.round(v) : Math.round(v * 1000) / 1000; },
      sens: pts ? 0.02 : 0.006,
      reset: p.def,
      label: (o, v) => t.name + ' · ' + d.name + ' ' + p.n + ' ' + fmt(p, v),
    });
    return attachMapHook(wrap);
  }
  /* ── Custom-titled User Presets (persisted to ~/.hypnomix/device-presets.json + localStorage mirror) ── */
  const USER_PRESETS_LS_KEY = 'hx.userDevicePresets';
  let userPresetStore = {};
  try {
    if (typeof localStorage !== 'undefined') {
      userPresetStore = JSON.parse(localStorage.getItem(USER_PRESETS_LS_KEY) || '{}') || {};
    }
  } catch (_) { userPresetStore = {}; }
  /* a damaged copy (a list, a number) would swallow every preset saved after it: start from an empty store instead */
  if (!userPresetStore || typeof userPresetStore !== 'object' || Array.isArray(userPresetStore)) userPresetStore = {};

  function persistUserPresetLocal() {
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(USER_PRESETS_LS_KEY, JSON.stringify(userPresetStore));
      }
    } catch (_) {}
  }

  function devicePresetKey(d) {
    if (!d) return 'device';
    const raw = String(d.uid || d.name || d.kind || 'device').trim();
    return raw.replace(/\s+\((LV2|Lua|VST3?|AU|LADSPA|CLAP)\)$/i, '') || 'device';
  }

  function userPresetsFor(d) {
    if (!d) return [];
    const k1 = devicePresetKey(d);
    const k2 = d.name ? String(d.name).trim() : '';
    const list1 = Array.isArray(userPresetStore[k1]) ? userPresetStore[k1] : [];
    if (k2 && k2 !== k1 && Array.isArray(userPresetStore[k2]) && !list1.length) return userPresetStore[k2];
    return list1;
  }

  async function loadUserPresetsFromServer() {
    if (!HX.api || !HX.api.inApp || typeof HX.api.post !== 'function') return userPresetStore;
    try {
      const r = await HX.api.post('/api/daw/device-presets', { action: 'list' });
      if (r && r.presets && typeof r.presets === 'object') {
        Object.keys(r.presets).forEach((k) => {
          if (Array.isArray(r.presets[k])) userPresetStore[k] = r.presets[k];
        });
        persistUserPresetLocal();
        render();
      }
    } catch (_) {}
    return userPresetStore;
  }

  async function ensureDeviceParamsLoaded(t, d) {
    if (!d) return [];
    if (d.real && !d.loaded && HX.loadDeviceParams) {
      try { await HX.loadDeviceParams(t, d); } catch (_) {}
    } else if (d.real && d.loaded && HX.liveEngine && HX.liveEngine.quiet && isExternalPlugin(d) && !d._showRawParams) {
      /* External AU/VST window may have tweaked parameters natively: refresh currentValue before saving preset */
      try {
        const desc = await HX.liveEngine.quiet('plugin_get_description', { id: t.id, pluginIndex: d.index });
        const byIx = new Map(((desc && desc.parameters) || []).map((q) => [q.index, q]));
        (d.params || []).forEach((p) => {
          const liveP = byIx.get(p.realIndex);
          if (liveP && Number.isFinite(liveP.currentValue)) p.v = liveP.currentValue;
        });
      } catch (_) {}
    }
    return d.params || [];
  }

  async function saveUserPreset(t, d, rawTitle, existingId) {
    const title = String(rawTitle || '').trim().slice(0, 120);
    if (!title) throw new Error('Enter a preset title first');
    await ensureDeviceParamsLoaded(t, d);
    /* a value the engine has not sent is left out, not saved as 0 (a 0 Hz cutoff or a muted level on load) */
    const params = (d.params || []).map((p, pi) => {
      if (!p || p.v == null || p.v === '' || !Number.isFinite(Number(p.v))) return null;
      const rec = { n: String(p.n || ''), pi, v: Number(p.v) };
      if (p.realIndex != null) rec.realIndex = Number(p.realIndex);
      return rec;
    }).filter(Boolean);
    const dkey = devicePresetKey(d);
    let savedRec = null;
    if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
      try {
        const r = await HX.api.post('/api/daw/device-presets', {
          action: 'save',
          device_key: dkey,
          device_name: d.name || dkey,
          uid: d.uid || '',
          id: existingId || '',
          title,
          params,
        });
        if (r && Array.isArray(r.items)) {
          userPresetStore[dkey] = r.items;
          savedRec = r.preset || r.items[r.items.length - 1];
        }
      } catch (_) {}
    }
    if (!savedRec) {
      const items = Array.isArray(userPresetStore[dkey]) ? userPresetStore[dkey].slice() : [];
      const pid = existingId || ('pre_' + Date.now() + '_' + Math.floor(Math.random() * 1000));
      savedRec = { id: pid, title, device_name: d.name || dkey, uid: d.uid || '', updated_at: Date.now() / 1000, params };
      const idx = items.findIndex((x) => x && x.id === pid);
      if (idx >= 0) items[idx] = savedRec; else items.push(savedRec);
      userPresetStore[dkey] = items;
    }
    persistUserPresetLocal();
    render();
    return savedRec;
  }

  async function renameUserPreset(d, pid, newTitle) {
    const title = String(newTitle || '').trim().slice(0, 120);
    if (!title) throw new Error('Preset title cannot be empty');
    const dkey = devicePresetKey(d);
    let updated = false;
    if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
      try {
        const r = await HX.api.post('/api/daw/device-presets', { action: 'rename', device_key: dkey, id: pid, title });
        if (r && Array.isArray(r.items)) {
          userPresetStore[dkey] = r.items;
          updated = true;
        }
      } catch (_) {}
    }
    if (!updated) {
      const items = Array.isArray(userPresetStore[dkey]) ? userPresetStore[dkey].slice() : [];
      const found = items.find((x) => x && x.id === pid);
      if (found) found.title = title;
      userPresetStore[dkey] = items;
    }
    persistUserPresetLocal();
    render();
  }

  async function deleteUserPreset(d, pid) {
    const dkey = devicePresetKey(d);
    let deleted = false;
    if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
      try {
        const r = await HX.api.post('/api/daw/device-presets', { action: 'delete', device_key: dkey, id: pid });
        if (r && Array.isArray(r.items)) {
          if (r.items.length) userPresetStore[dkey] = r.items;
          else delete userPresetStore[dkey];
          deleted = true;
        }
      } catch (_) {}
    }
    if (!deleted) {
      const items = (Array.isArray(userPresetStore[dkey]) ? userPresetStore[dkey] : []).filter((x) => x && x.id !== pid);
      if (items.length) userPresetStore[dkey] = items;
      else delete userPresetStore[dkey];
    }
    persistUserPresetLocal();
    render();
  }

  function applyParamPairs(t, d, values, label) {
    if (HX.liveEngine && typeof HX.liveEngine.applyValues === 'function') {
      return HX.liveEngine.applyValues(t, d, values, label);
    }
    const di = (t.devices || []).indexOf(d);
    if (di < 0) return 0;
    let changed = 0;
    values.forEach(([pi, v]) => {
      const p = d.params && d.params[pi];
      if (!p) return;
      /* a parameter whose range has not arrived yet keeps the saved value instead of clamping it to NaN */
      const lo = Number.isFinite(p.min) ? p.min : -Infinity;
      const hi = Number.isFinite(p.max) ? p.max : Infinity;
      const val = HX.clamp(Number(v), lo, hi);
      if (!Number.isFinite(val)) return;
      if (Math.abs((Number(p.v) || 0) - val) <= 1e-9) return;
      const op = Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
      if (HX.edit) HX.edit(op, val, label); else p.v = val;
      changed++;
    });
    render();
    return changed;
  }

  async function applyUserPreset(t, d, pr) {
    if (!pr || !Array.isArray(pr.params)) return 0;
    await ensureDeviceParamsLoaded(t, d);
    const ps = d.params || [];
    const pairs = [];
    const used = new Set();
    pr.params.forEach((saved) => {
      if (!saved || !Number.isFinite(Number(saved.v))) return;
      let pi = -1;
      if (saved.realIndex != null && saved.n) {
        pi = ps.findIndex((q, idx) => q && !used.has(idx) && q.realIndex === saved.realIndex && q.n === saved.n);
      }
      if (pi < 0 && saved.n) {
        pi = ps.findIndex((q, idx) => q && !used.has(idx) && q.n === saved.n);
      }
      if (pi < 0 && saved.realIndex != null) {
        pi = ps.findIndex((q, idx) => q && !used.has(idx) && q.realIndex === saved.realIndex);
      }
      if (pi < 0 && saved.pi != null && ps[saved.pi] && !used.has(saved.pi)) {
        pi = saved.pi;
      }
      if (pi >= 0) {
        used.add(pi);
        pairs.push([pi, Number(saved.v)]);
      }
    });
    const label = t.name + ' · ' + d.name + ' preset "' + pr.title + '"';
    const n = applyParamPairs(t, d, pairs, label);
    if (HX.toast) HX.toast(n ? ('Loaded preset "' + pr.title + '"') : (d.name + ' is already at "' + pr.title + '"'), 2200);
    return n;
  }

  HX.devicePresets = {
    keyFor: devicePresetKey,
    list: userPresetsFor,
    save: saveUserPreset,
    rename: renameUserPreset,
    delete: deleteUserPreset,
    apply: applyUserPreset,
    reload: loadUserPresetsFromServer,
  };

  function treeContains(rootEl, target) {
    if (!rootEl || !target) return false;
    if (rootEl === target) return true;
    const list = rootEl.children && rootEl.children.length ? rootEl.children : (rootEl.kids || []);
    for (let i = 0; i < list.length; i++) {
      if (treeContains(list[i], target)) return true;
    }
    return false;
  }

  function rectIsUsable(r) {
    return !!(r && (r.width > 0 || r.height > 0 || r.left > 0 || r.top > 0 || r.bottom > 0));
  }

  function readAnchorRect(el) {
    if (!el || typeof el.getBoundingClientRect !== 'function') return null;
    const r = el.getBoundingClientRect();
    if (!rectIsUsable(r)) return null;
    return {
      left: r.left,
      top: r.top,
      bottom: r.bottom || (r.top + (r.height || 24)),
      width: r.width || 0,
      height: r.height || 0,
    };
  }

  function isLivePresetElement(el) {
    if (!el) return false;
    if (el.isConnected === false) return false;
    const isWinBtn = !!(el.getAttribute && el.getAttribute('data-win-preset-btn') === '1');
    if (isWinBtn) {
      return !!(openDeviceModal && openDeviceModal.el && openDeviceModal.el.isConnected !== false && treeContains(openDeviceModal.el, el));
    }
    if (chain) {
      if (treeContains(chain, el)) return true;
      if (el.classList && (el.classList.contains('dev-pre') || el.classList.contains('dev-t') || el.classList.contains('dev-presets-btn'))) {
        return false;
      }
      if (el.getAttribute && el.getAttribute('data-preset-btn') != null) return false;
    }
    if (typeof document !== 'undefined' && document.body && typeof document.body.contains === 'function') {
      return document.body.contains(el);
    }
    return true;
  }

  function resolvePresetAnchor(t, d, anchor) {
    if (isLivePresetElement(anchor)) return anchor;
    const wantModal = !!(anchor && ((anchor.getAttribute && anchor.getAttribute('data-win-preset-btn') === '1') || (anchor.dataset && anchor.dataset.winPresetBtn === '1')));
    if (wantModal && openDeviceModal && openDeviceModal.el && openDeviceModal.el.isConnected !== false && openDeviceModal.d === d) {
      const mEl = openDeviceModal.el;
      let winBtn = null;
      if (mEl.querySelector) {
        try { winBtn = mEl.querySelector('[data-win-preset-btn]'); } catch (_) {}
      }
      if (!winBtn && mEl.querySelectorAll) {
        const btns = mEl.querySelectorAll('button');
        for (let i = 0; i < btns.length; i++) {
          const b = btns[i];
          if ((b.getAttribute && b.getAttribute('data-win-preset-btn') === '1') || (b.dataset && b.dataset.winPresetBtn === '1')) {
            winBtn = b;
            break;
          }
        }
      }
      if (winBtn && winBtn.isConnected !== false) return winBtn;
    }
    const devs = t && Array.isArray(t.devices) ? t.devices : [];
    let di = devs.indexOf(d);
    if (di < 0 && d && d.id != null) di = devs.findIndex((x) => x && x.id === d.id);
    const card = findDeviceCard(di);
    if (card && card.isConnected !== false) {
      const wantTitle = !!(anchor && anchor.classList && anchor.classList.contains('dev-t'));
      const findInCard = (pred) => {
        if (!card.querySelectorAll) return null;
        const els = card.querySelectorAll('button, div, span');
        for (let i = 0; i < els.length; i++) {
          if (pred(els[i]) && els[i].isConnected !== false) return els[i];
        }
        return null;
      };
      if (wantTitle) {
        const tEl = (card.querySelector && card.querySelector('.dev-t')) || findInCard((x) => x.classList && x.classList.contains('dev-t'));
        if (tEl && tEl.isConnected !== false) return tEl;
      }
      let btn = null;
      if (card.querySelector) {
        try { btn = card.querySelector('[data-preset-btn], .dev-pre, .dev-presets-btn'); } catch (_) {}
      }
      if (!btn) {
        btn = findInCard((x) => (x.getAttribute && x.getAttribute('data-preset-btn') != null) || (x.classList && (x.classList.contains('dev-pre') || x.classList.contains('dev-presets-btn'))));
      }
      if (btn && btn.isConnected !== false) return btn;
      const tEl = (card.querySelector && card.querySelector('.dev-t')) || findInCard((x) => x.classList && x.classList.contains('dev-t'));
      if (tEl && tEl.isConnected !== false) return tEl;
      return card;
    }
    return anchor;
  }

  /* Presets: user custom-titled presets + the plug-in's own presets and its declared defaults */
  function presetMenu(t, d, anchor, opts) {
    closePick();
    const o = opts || {};
    const liveAnchor = resolvePresetAnchor(t, d, anchor);
    const measuredRect = readAnchorRect(liveAnchor);
    const r = measuredRect || o._fallbackRect || { left: 24, top: 240, bottom: 260 };
    const reopen = (extra) => {
      const nextOpts = Object.assign({}, extra || {}, { _fallbackRect: r });
      presetMenu(t, d, resolvePresetAnchor(t, d, liveAnchor), nextOpts);
    };
    if (d.real && !d.loaded && HX.loadDeviceParams) {
      HX.loadDeviceParams(t, d).then(() => { if (pick) reopen(o); });
    }
    const wrap = h('div.pre-menu-wrap');
    const saveRow = h('div.pre-save-row', { hidden: !o.openSave });
    const titleInp = h('input.pre-save-inp', {
      type: 'text',
      placeholder: 'Preset title (e.g. Warm Vocal)…',
      'aria-label': 'Preset title for ' + d.name,
      maxlength: '120',
    });
    const doSave = async () => {
      const val = titleInp.value.trim();
      if (!val) { titleInp.focus(); return; }
      try {
        const rec = await saveUserPreset(t, d, val);
        if (HX.toast) HX.toast('Saved preset "' + rec.title + '" for ' + d.name, 2400);
        if (typeof o.onSaved === 'function') o.onSaved(rec);
        reopen();
      } catch (err) {
        if (HX.toast) HX.toast(err.message || 'Could not save preset', 2600);
      }
    };
    titleInp.addEventListener('keydown', (ev) => {
      ev.stopPropagation();
      if (ev.key === 'Enter') { ev.preventDefault(); doSave(); }
      else if (ev.key === 'Escape') { ev.preventDefault(); saveRow.hidden = true; }
    });
    const confirmSaveBtn = h('button.btn.primary.pre-save-go', { type: 'button', onclick: (ev) => { ev.stopPropagation(); doSave(); } }, 'Save');
    saveRow.append(titleInp, confirmSaveBtn);

    const openSaveBtn = h('button.pre-new-btn', {
      type: 'button',
      onclick: (ev) => {
        ev.stopPropagation();
        saveRow.hidden = !saveRow.hidden;
        if (!saveRow.hidden) setTimeout(() => titleInp.focus(), 0);
      },
    }, '+ Save Preset…');

    const head = h('div.pre-menu-head', null, h('span.label', null, 'Presets · ' + d.name), openSaveBtn);
    const ul = h('div.pick-list');

    const myList = userPresetsFor(d);
    if (myList.length) {
      ul.append(h('div.pre-sec-lbl', null, 'Saved Presets'));
      myList.forEach((upr) => {
        const itemRow = h('div.pick-item.pre-user-item');
        const mainBtn = h('div.pre-user-main', {
          onclick: () => { closePick(); applyUserPreset(t, d, upr); },
          title: 'Load "' + upr.title + '"',
        },
          h('span', null, upr.title),
          h('small', null, (upr.params ? upr.params.length : 0) + ' controls'));
        const renBtn = h('button.pre-act-btn', {
          type: 'button',
          title: 'Rename "' + upr.title + '"',
          'aria-label': 'Rename preset ' + upr.title,
          onclick: (ev) => {
            ev.stopPropagation();
            itemRow.innerHTML = '';
            const rinp = h('input.pre-save-inp', { type: 'text', value: upr.title, 'aria-label': 'New preset title', maxlength: '120' });
            const rgo = h('button.btn.primary.pre-save-go', {
              type: 'button',
              onclick: async (e2) => {
                e2.stopPropagation();
                if (!rinp.value.trim()) return;
                await renameUserPreset(d, upr.id, rinp.value.trim());
                if (HX.toast) HX.toast('Renamed preset to "' + rinp.value.trim() + '"', 2000);
                reopen();
              },
            }, 'OK');
            rinp.addEventListener('keydown', (ke) => {
              ke.stopPropagation();
              if (ke.key === 'Enter') { ke.preventDefault(); rgo.click(); }
              else if (ke.key === 'Escape') { ke.preventDefault(); reopen(); }
            });
            itemRow.append(rinp, rgo);
            setTimeout(() => { rinp.focus(); rinp.select && rinp.select(); }, 0);
          },
        }, '✎');
        const delBtn = h('button.pre-act-btn.danger', {
          type: 'button',
          title: 'Delete "' + upr.title + '"',
          'aria-label': 'Delete preset ' + upr.title,
          onclick: async (ev) => {
            ev.stopPropagation();
            await deleteUserPreset(d, upr.id);
            if (HX.toast) HX.toast('Deleted preset "' + upr.title + '"', 2000);
            reopen();
          },
        }, '×');
        itemRow.append(mainBtn, h('div.pre-user-acts', null, renBtn, delBtn));
        ul.append(itemRow);
      });
    }

    const defs = (d.params || []).map((p, pi) => [pi, p.def]).filter((x) => x[1] !== undefined);
    const factory = d.presets || [];
    if (defs.length || factory.length) {
      if (myList.length) ul.append(h('div.pre-sec-lbl', null, 'Factory & Defaults'));
      const row = (name, sub, values, label) => ul.append(h('div.pick-item', {
        onclick: () => {
          closePick();
          const n = applyParamPairs(t, d, values, label);
          if (HX.toast) HX.toast(n ? label : d.name + ' is already at these settings', 2200);
        },
      }, h('span', null, name), h('small', null, sub)));
      if (defs.length) row('Default settings', defs.length + ' of ' + d.params.length + ' controls have a declared default', defs, t.name + ' · ' + d.name + ' default settings');
      factory.forEach((pr) => row(pr.name, pr.values.length + ' control' + (pr.values.length === 1 ? '' : 's'), pr.values, t.name + ' · ' + d.name + ' preset ' + pr.name));
    }
    if (!myList.length && !defs.length && !factory.length) {
      ul.append(h('div.pick-item.none', null, h('small', null, d.real && !d.loaded ? 'Loading parameters… click + Save Preset… above' : 'Click "+ Save Preset…" above to save your first custom preset for ' + d.name)));
    }

    const winW = (typeof innerWidth === 'number' && innerWidth > 0) ? innerWidth : 1280;
    const winH = (typeof innerHeight === 'number' && innerHeight > 0) ? innerHeight : 800;
    const openAbove = r.top > 280;
    const posStyle = {
      left: Math.max(8, Math.min(r.left, winW - 336)) + 'px',
      width: '320px',
    };
    if (openAbove) posStyle.bottom = Math.max(8, winH - r.top + 6) + 'px';
    else posStyle.top = Math.max(8, (r.bottom || r.top + 24) + 6) + 'px';

    wrap.append(head, saveRow, ul);
    pick = h('div.hx-pick.hx-preset-pick', { style: posStyle }, wrap);
    document.body.append(pick);
    if (o.openSave) setTimeout(() => titleInp.focus(), 0);
  }
  /* which picture a device gets: the mock's by kind; a real plug-in's when its settings are enough to draw it */
  const REAL_VIZ = { 'urn:ardour:a-eq': 'realeq', 'urn:ardour:a-comp': 'realdyn', 'urn:ardour:a-comp#stereo': 'realdyn', 'urn:ardour:a-exp': 'realdyn', 'urn:ardour:a-exp#stereo': 'realdyn' };
  function vizKind(d) {
    if (d.real) return (d.loaded && REAL_VIZ[d.uid]) || null;
    return ['eq', 'comp', 'reverb', 'limiter', 'deess', 'hx', 'sat', 'delay', 'instrument'].includes(d.kind) ? d.kind : null;
  }
  const pval = (d, name, dflt) => { const p = d.params.find((q) => q.n === name); return p ? p.v : dflt; };
  /* the stock EQ's curve from its settings: a low shelf and a high shelf (Q 0.707), four bells (bandwidth in
     octaves) and its high-pass / low-pass (Butterworth, 12 / 24 / 48 dB per octave), the standard filter shapes */
  HX.eqResponseDb = function (d, f) {
    if (pval(d, 'Enable', 1) <= 0) return 0;
    const mag = (num, den) => 10 * Math.log10((num[0] * num[0] + num[1] * num[1]) / (den[0] * den[0] + den[1] * den[1]));
    let db = pval(d, 'Master Gain', 0);
    const shelf = (f0, g, hi) => {
      const A = Math.pow(10, g / 40), w = hi ? f0 / f : f / f0, w2 = w * w, k = Math.sqrt(A) / 0.7071068 * w;
      return mag([A - w2, k], [1 - A * w2, k]) + g / 2;   // |A(s²+..+A)/(As²+..+1)| in dB, mirrored for the high shelf
    };
    if (pval(d, 'Filter L', 0) > 0) db += shelf(pval(d, 'Frequency L', 160), pval(d, 'Gain L', 0), false);
    if (pval(d, 'Filter H', 0) > 0) db += shelf(pval(d, 'Frequency H', 9000), pval(d, 'Gain H', 0), true);
    for (let b = 1; b <= 4; b++) {
      if (pval(d, 'Filter ' + b, 0) <= 0) continue;
      const g = pval(d, 'Gain ' + b, 0), bw = pval(d, 'Bandwidth ' + b, 1), A = Math.pow(10, g / 40);
      const Q = Math.sqrt(Math.pow(2, bw)) / (Math.pow(2, bw) - 1), w = f / pval(d, 'Frequency ' + b, 1000);
      db += mag([1 - w * w, w * A / Q], [1 - w * w, w / (A * Q)]);
    }
    const cut = (on, fc, slope, hp) => { if (on <= 0) return 0; const n = slope < 18 ? 2 : slope < 36 ? 4 : 8, x = hp ? fc / f : f / fc; return -10 * Math.log10(1 + Math.pow(x, 2 * n)); };
    db += cut(pval(d, 'High Pass', 0), pval(d, 'High Pass Frequency', 20), pval(d, 'High Pass Slope', 12), true);
    db += cut(pval(d, 'Low Pass', 0), pval(d, 'Low Pass Frequency', 20000), pval(d, 'Low Pass Slope', 12), false);
    return db;
  };
  /* the stock compressor's or expander's output level for an input level (dB), from threshold, ratio, knee, makeup */
  HX.dynOutDb = function (d, inDb) {
    const thr = pval(d, 'Threshold', 0), ratio = Math.max(1, pval(d, 'Ratio', 1)), knee = pval(d, 'Knee', 0), mk = pval(d, 'Makeup', 0);
    const exp = /a-exp/.test(d.uid || ''), x = inDb - thr;
    let y;
    if (exp) y = x >= knee / 2 ? x : x <= -knee / 2 || !knee ? x * ratio : x + (ratio - 1) * -Math.pow(x - knee / 2, 2) / (2 * knee);
    else y = x <= -knee / 2 ? x : x >= knee / 2 || !knee ? x / ratio : x + (1 / ratio - 1) * Math.pow(x + knee / 2, 2) / (2 * knee);
    return thr + y + mk;
  };
  function syncOuts(d) {
    (d.outs || []).forEach((o) => {
      if (!o._el) return;
      const v = o.v, a = Math.abs(v);
      const txt = v <= -120 ? '−∞' : a >= 1000 ? v.toFixed(0) : a >= 10 ? v.toFixed(1) : v.toFixed(2);
      if (o._el.textContent !== txt) o._el.textContent = txt;
    });
  }
  HX.on('device-outs', (e) => {
    const t = HX.track(e.trackId); if (!t || e.trackId !== S.ui.trackId) return;
    syncOuts(t.devices[e.di]);
    const el = chain.children[e.di]; if (el && el._viz && vizKind(el._viz.d) === 'realdyn') drawViz(el._viz.cv, el._viz.d);   // the gain-reduction bar
  });

  /* drag a device's title sideways to move it in the chain */
  function bindMove(handle, el, t, di) {
    handle.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || e.target.closest('button')) return;
      e.preventDefault();
      const x0 = e.clientX; let on = false, target = di, mark = null;
      const move = (ev) => {
        if (!on && Math.abs(ev.clientX - x0) < 6) return;
        if (!on) { on = true; el.classList.add('dragging'); mark = h('div.dev-drop'); chain.append(mark); }
        const ds = HX.$$('.dev', chain);
        target = ds.length;
        for (let i = 0; i < ds.length; i++) { const b = ds[i].getBoundingClientRect(); if (ev.clientX < b.left + b.width / 2) { target = i; break; } }
        const cr = chain.getBoundingClientRect(), ref = (ds[target] || ds[ds.length - 1]).getBoundingClientRect();
        mark.style.left = ((ds[target] ? ref.left - 3 : ref.right + 1) - cr.left + chain.scrollLeft) + 'px';
      };
      const up = () => {
        removeEventListener('pointermove', move); removeEventListener('pointerup', up); removeEventListener('pointercancel', up);
        if (!on) return;
        el.classList.remove('dragging'); mark && mark.remove();
        const to = target > di ? target - 1 : target;
        if (to !== di) HX.liveEngine.movePlugin(t, di, Math.min(to, t.devices.length - 1));
      };
      addEventListener('pointermove', move); addEventListener('pointerup', up); addEventListener('pointercancel', up);
    });
  }

  /* + in the chain: the engine's plug-ins, Hypnomix devices first */
  let pick = null;
  function closePick() { if (pick) { pick.remove(); pick = null; } }
  document.addEventListener('pointerdown', (e) => { if (pick && !pick.contains(e.target)) closePick(); });
  document.addEventListener('keydown', (e) => { if (pick && e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closePick(); } }, true);
  HX.on('view', closePick);
  function picker(t, anchor, onPick) {
    closePick();
    const base = HX.mcp.connected ? (HX.liveEngine.plugins || []) : (HX.MOCK_FX_PLUGINS || []); // mock plug-ins only offline, never offered to a real engine
    const hasModular = base.some((p) => p && (p.pluginId === 'hx:modular-rack' || /^modular rack$/i.test(String(p.name || ''))));
    const all = hasModular ? base : [
      { pluginId: 'hx:modular-rack', name: 'Modular Rack', type: 'Built-in', typeLabel: 'Built-in', creator: 'HypnoDAW', isEffect: false, isInstrument: true, needsMidiInput: true, isModularPlugin: true, what: '10-Module Eurorack Synthesizer' },
      ...base,
    ];
    const midi = t.kind === 'midi';
    const rank = (p) => (/^hypnomix/i.test(p.name) ? 0 : p.isEffect ? 1 : p.isInstrument ? (midi ? 1 : 3) : 2);
    const list = all.filter((p) => midi || !p.isInstrument && !p.needsMidiInput).sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
    const indexed = list.map((p) => ({
      p,
      hay: (p.name + ' ' + (p.what || '') + ' ' + plugMaker(p) + ' ' + (p.typeLabel || p.type || '')).toLowerCase(),
      sub: (p.what ? p.what + ' · ' : '') + (p.mpe ? p.mpe + ' · ' : '') + (p.typeLabel || p.type) + (plugMaker(p) ? ' · ' + plugMaker(p) : ''),
    }));
    const choose = onPick || ((p) => {
      if (p && (p.pluginId === 'hx:modular-rack' || p.isModularPlugin)) {
        if (HX.modularPlugin && typeof HX.modularPlugin.open === 'function') HX.modularPlugin.open({ mode: 'full' });
        return;
      }
      return HX.liveEngine.addPlugin(t, p);
    });
    const r = anchor.getBoundingClientRect();
    const q = h('input', { placeholder: 'Search by name or kind (reverb, synth…)', spellcheck: 'false' });
    const ul = h('div.pick-list');
    let sel = 0, shown = [], rowEls = [];
    const updateSel = (nextSel) => {
      if (!rowEls.length) { sel = 0; return; }
      const clamped = HX.clamp(nextSel, 0, rowEls.length - 1);
      if (clamped === sel) return;
      if (rowEls[sel] && rowEls[sel].classList) rowEls[sel].classList.remove('sel');
      sel = clamped;
      if (rowEls[sel]) {
        if (rowEls[sel].classList) rowEls[sel].classList.add('sel');
        if (typeof rowEls[sel].scrollIntoView === 'function') rowEls[sel].scrollIntoView({ block: 'nearest' });
      }
    };
    const draw = () => {
      const raw = q.value.trim().toLowerCase();
      const toks = raw ? raw.split(/\s+/) : null;
      const matches = [];
      for (let i = 0; i < indexed.length && matches.length < 300; i++) {
        const entry = indexed[i];
        const hay = entry.hay;
        if (toks && !toks.every((tok) => hay.includes(tok))) continue;
        matches.push(entry);
      }
      shown = matches.map((m) => m.p);
      sel = Math.min(sel, Math.max(0, matches.length - 1));
      ul.innerHTML = '';
      rowEls = [];
      const frag = (typeof document !== 'undefined' && typeof document.createDocumentFragment === 'function')
        ? document.createDocumentFragment()
        : ul;
      for (let i = 0; i < matches.length; i++) {
        const entry = matches[i];
        const p = entry.p;
        const row = h('div.pick-item' + (i === sel ? '.sel' : ''), { onclick: () => { closePick(); choose(p); } },
          h('span', null, plugName(p.name)), h('small', null, entry.sub));
        rowEls.push(row);
        frag.append(row);
      }
      if (!matches.length) frag.append(h('div.pick-item', { style: { color: 'var(--tx3)' } }, 'No matches'));
      if (frag !== ul) ul.append(frag);
    };
    q.addEventListener('input', () => { sel = 0; draw(); });
    q.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Escape') { closePick(); if (anchor && anchor.focus) anchor.focus(); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); updateSel(sel + (e.key === 'ArrowDown' ? 1 : -1)); }
      else if (e.key === 'Enter' && shown[sel]) { const p = shown[sel]; closePick(); choose(p); }
    });
    const margin = 8;
    const sc = Math.max(1, Math.min(1.35, HX.getUiScaleValue ? HX.getUiScaleValue() : 1));
    const popW = Math.min(Math.round(290 * sc), Math.max(220, innerWidth - margin * 2));
    const spaceAbove = r.top - margin;
    const spaceBelow = innerHeight - r.bottom - margin;
    const openBelow = spaceBelow >= 240 || spaceBelow >= spaceAbove;
    const availH = Math.max(140, Math.min(360, (openBelow ? spaceBelow : spaceAbove) - 6));
    const left = Math.max(margin, Math.min(r.left, innerWidth - popW - margin));
    const posStyle = openBelow
      ? { left: left + 'px', top: Math.min(innerHeight - availH - margin, Math.max(margin, r.bottom + 6)) + 'px', width: popW + 'px', maxHeight: availH + 'px' }
      : { left: left + 'px', bottom: Math.max(margin, innerHeight - r.top + 6) + 'px', width: popW + 'px', maxHeight: availH + 'px' };
    pick = h('div.hx-pick', { style: posStyle }, q, ul);
    document.body.append(pick); draw(); q.focus();
  }
  const kindLabel = (k) => ({ eq: 'EQ', comp: 'Dynamics', deess: 'Dynamics', sat: 'Drive', delay: 'Delay', reverb: 'Reverb', limiter: 'Dynamics', instrument: 'Instrument', hx: 'HypnoMix', plugin: 'Plug-in' }[k] || '');

  /* ── device visualisations ── */
  function drawSpectrumOverlay(ctx, w, hh, st, acc, tx3) {
    const dbToY = (db) => hh - (HX.clamp((db + 96) / 96, 0, 1)) * hh;
    const drawBins = (bins, stroke, fillAlpha, strokeAlpha) => {
      if (!bins || !bins.length) return;
      const n = Math.min(64, bins.length);
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        const x = (i / Math.max(1, n - 1)) * w;
        const y = dbToY(Number.isFinite(bins[i]) ? bins[i] : -120);
        i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
      }
      ctx.strokeStyle = stroke; ctx.lineWidth = 1; ctx.globalAlpha = strokeAlpha; ctx.stroke();
      if (fillAlpha > 0) {
        ctx.lineTo(w, hh); ctx.lineTo(0, hh); ctx.closePath();
        ctx.fillStyle = stroke; ctx.globalAlpha = fillAlpha; ctx.fill();
      }
      ctx.globalAlpha = 1;
    };
    drawBins(st.pre, tx3, 0.14, 0.45);
    drawBins(st.post, acc, 0.25, 0.8);
    if (st.peak) drawBins(st.peak, acc, 0, 0.55);
  }

  function drawDynamicsTrace(ctx, w, hh, st, acc, tx3) {
    const blocks = st.blocks;
    if (!blocks || !blocks.length) return;
    const warn = HX.css('--warn') || '#e0a030';
    const dbToY = (db) => hh - (HX.clamp((db + 48) / 48, 0, 1)) * hh;
    const n = blocks.length;
    const xOf = (i) => (DYN_BLOCKS > 1 ? ((DYN_BLOCKS - n + i) / (DYN_BLOCKS - 1)) * w : w);
    /* gain reduction hanging from the top in warn colour */
    ctx.beginPath();
    ctx.moveTo(xOf(0), 0);
    for (let i = 0; i < n; i++) {
      const gr = Math.max(0, Math.abs(Number(blocks[i].gr) || 0));
      const y = HX.clamp(gr / 24, 0, 1) * (hh * 0.5);
      ctx.lineTo(xOf(i), y);
    }
    ctx.lineTo(xOf(n - 1), 0);
    ctx.closePath();
    ctx.fillStyle = warn; ctx.globalAlpha = 0.25; ctx.fill();
    ctx.strokeStyle = warn; ctx.lineWidth = 1; ctx.globalAlpha = 0.85; ctx.stroke();
    /* input trace (grey) */
    ctx.beginPath();
    for (let i = 0; i < n; i++) {
      const y = dbToY(Number.isFinite(blocks[i].in_rms) ? blocks[i].in_rms : -48);
      i ? ctx.lineTo(xOf(i), y) : ctx.moveTo(xOf(i), y);
    }
    ctx.strokeStyle = tx3; ctx.lineWidth = 1; ctx.globalAlpha = 0.65; ctx.stroke();
    /* output trace (accent) */
    ctx.beginPath();
    for (let i = 0; i < n; i++) {
      const y = dbToY(Number.isFinite(blocks[i].out_rms) ? blocks[i].out_rms : -48);
      i ? ctx.lineTo(xOf(i), y) : ctx.moveTo(xOf(i), y);
    }
    ctx.strokeStyle = acc; ctx.lineWidth = 1.25; ctx.globalAlpha = 0.85; ctx.stroke();
    /* live dot on the transfer curve */
    const last = blocks[n - 1];
    if (last && Number.isFinite(last.in_rms) && Number.isFinite(last.out_rms)) {
      const dx = HX.clamp((last.in_rms + 48) / 48, 0, 1) * w;
      const dy = dbToY(last.out_rms);
      ctx.beginPath();
      ctx.arc(dx, dy, 3, 0, Math.PI * 2);
      ctx.fillStyle = acc; ctx.globalAlpha = 1; ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  function drawViz(cv, d, t) {
    if (!cv.isConnected) return;
    cv.style.width = '';
    cv.style.height = '';
    const w = Math.max(120, Math.round(cv.clientWidth || 200)), hh = Math.max(38, Math.round(cv.clientHeight || 110));
    const ctx = HX.fitCanvas(cv, w, hh);
    cv.style.width = '';
    cv.style.height = '';
    const grid = HX.css('--grid2'), tx3 = HX.css('--tx3'), acc = d.on ? HX.css('--acc') : HX.css('--tx3');
    ctx.clearRect(0, 0, w, hh);
    ctx.strokeStyle = grid; ctx.lineWidth = 1;
    const vk = vizKind(d);
    const tk = tapsAvailable() ? tapKind(d) : null;
    const st = (tk && liveRolling && t) ? tapState.get(devKey(t, d)) : null;
    /* the engine's own response (device_response) wins over the curve from its settings: drawn below */
    if (vk === 'realeq' && !d._resp) {
      const X = (f) => (Math.log10(f) - Math.log10(20)) / 3 * w, R = 24;
      [100, 1000, 10000].forEach((f) => { const x = Math.round(X(f)) + 0.5; ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, hh); ctx.stroke(); });
      [-12, 0, 12].forEach((g) => { const y = Math.round(hh / 2 - g / R * (hh / 2)) + 0.5; ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke(); });
      if (st && st.kind === 'spectrum') drawSpectrumOverlay(ctx, w, hh, st, acc, tx3);
      ctx.beginPath();
      for (let x = 0; x <= w; x++) { const y = HX.clamp(hh / 2 - (HX.eqResponseDb(d, 20 * Math.pow(1000, x / w)) / R) * (hh / 2), -2, hh + 2); x ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
      ctx.strokeStyle = acc; ctx.lineWidth = 1.5; ctx.stroke();
      ctx.lineTo(w, hh / 2); ctx.lineTo(0, hh / 2); ctx.closePath(); ctx.globalAlpha = 0.12; ctx.fillStyle = acc; ctx.fill(); ctx.globalAlpha = 1;
      ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono'); ctx.fillText('100', X(100) + 2, hh - 3); ctx.fillText('1k', X(1000) + 2, hh - 3); ctx.fillText('10k', X(10000) + 2, hh - 3); ctx.fillText('+12', 2, hh / 2 - 12 / R * (hh / 2) - 2);
      return;
    }
    if (vk === 'realdyn') {
      const LO = -60, bar = 8, pw = w - bar - 3, X = (db) => (db - LO) / -LO * pw, Y = (db) => hh - (db - LO) / -LO * hh;
      for (let k = 1; k < 4; k++) { ctx.beginPath(); ctx.moveTo(Math.round(k * pw / 4) + 0.5, 0); ctx.lineTo(Math.round(k * pw / 4) + 0.5, hh); ctx.moveTo(0, Math.round(k * hh / 4) + 0.5); ctx.lineTo(pw, Math.round(k * hh / 4) + 0.5); ctx.stroke(); }
      ctx.beginPath(); ctx.strokeStyle = tx3; ctx.setLineDash([2, 3]); ctx.moveTo(0, hh); ctx.lineTo(pw, 0); ctx.stroke(); ctx.setLineDash([]);
      ctx.beginPath();
      for (let x = 0; x <= pw; x++) { const y = HX.clamp(Y(HX.dynOutDb(d, LO + (x / pw) * -LO)), -2, hh + 2); x ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
      ctx.strokeStyle = acc; ctx.lineWidth = 1.5; ctx.stroke();
      const thr = pval(d, 'Threshold', 0);
      ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono'); ctx.fillText('thr ' + thr.toFixed(1) + ' dB', 4, 11);
      /* the gain reduction the plug-in reports (its own output port), top down, 0 to 24 dB */
      const gr = (d.outs || []).find((o) => /gain reduction/i.test(o.n));
      ctx.strokeStyle = grid; ctx.strokeRect(pw + 3.5, 0.5, bar - 1, hh - 1);
      if (gr) { const a = HX.clamp(Math.abs(gr.v) / 24, 0, 1); ctx.fillStyle = HX.css('--warn') || acc; ctx.fillRect(pw + 4, 1, bar - 2, a * (hh - 2)); ctx.fillStyle = tx3; ctx.fillText('GR ' + Math.abs(gr.v).toFixed(1), 4, 22); }
      if (st && st.kind === 'dynamics') drawDynamicsTrace(ctx, pw, hh, st, acc, tx3);
      return;
    }
    if (d.kind === 'eq' || tk === 'spectrum') {
      [100, 1000, 10000].forEach((f) => { const x = Math.round((Math.log10(f) - Math.log10(20)) / 3 * w) + 0.5; ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, hh); ctx.stroke(); });
      ctx.beginPath(); ctx.moveTo(0, hh / 2 + 0.5); ctx.lineTo(w, hh / 2 + 0.5); ctx.stroke();
      if (st && st.kind === 'spectrum') drawSpectrumOverlay(ctx, w, hh, st, acc, tx3);
      if (d._resp && d._resp.freqs && d._resp.db && d._resp.freqs.length) {
        ctx.beginPath();
        for (let i = 0; i < d._resp.freqs.length; i++) {
          const f = Math.max(20, Math.min(20000, d._resp.freqs[i]));
          const x = (Math.log10(f) - Math.log10(20)) / 3 * w;
          const y = hh / 2 - (d._resp.db[i] / 18) * (hh / 2);
          i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        }
        ctx.strokeStyle = acc; ctx.lineWidth = 1.5; ctx.stroke();
        ctx.lineTo(w, hh / 2); ctx.lineTo(0, hh / 2); ctx.closePath(); ctx.globalAlpha = 0.12; ctx.fillStyle = acc; ctx.fill(); ctx.globalAlpha = 1;
      } else if (d.kind === 'eq' && d.params.length >= 6) {
        const [lo, lm, hm, hi, hpf, out] = d.params.map((p) => p.v);
        const resp = (f) => {
          const lf = Math.log2(f);
          let g = lo / (1 + Math.pow(f / 120, 2)) + hi / (1 + Math.pow(9000 / f, 2));
          g += lm * Math.exp(-Math.pow(lf - Math.log2(420), 2) / 1.2) + hm * Math.exp(-Math.pow(lf - Math.log2(3100), 2) / 0.9);
          g += -24 * Math.max(0, 1 - Math.pow(f / hpf, 2)) - 3 / (1 + Math.pow(f / hpf, 4));
          return g + out;
        };
        ctx.beginPath();
        for (let x = 0; x <= w; x++) { const f = 20 * Math.pow(1000, x / w), y = hh / 2 - (resp(f) / 18) * (hh / 2); x ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
        ctx.strokeStyle = acc; ctx.lineWidth = 1.5; ctx.stroke();
        ctx.lineTo(w, hh / 2); ctx.lineTo(0, hh / 2); ctx.closePath(); ctx.globalAlpha = 0.12; ctx.fillStyle = acc; ctx.fill(); ctx.globalAlpha = 1;
      }
      ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono'); ctx.fillText('100', (Math.log10(100) - Math.log10(20)) / 3 * w + 2, hh - 3); ctx.fillText('1k', (2 - Math.log10(20)) / 3 * w + 2, hh - 3); ctx.fillText('10k', (4 - Math.log10(20)) / 3 * w + 2, hh - 3);
    } else if (d.kind === 'comp' || d.kind === 'limiter' || tk === 'dynamics') {
      for (let k = 1; k < 4; k++) { ctx.beginPath(); ctx.moveTo(k * w / 4 + 0.5, 0); ctx.lineTo(k * w / 4 + 0.5, hh); ctx.moveTo(0, k * hh / 4 + 0.5); ctx.lineTo(w, k * hh / 4 + 0.5); ctx.stroke(); }
      ctx.beginPath(); ctx.strokeStyle = tx3; ctx.setLineDash([2, 3]); ctx.moveTo(0, hh); ctx.lineTo(w, 0); ctx.stroke(); ctx.setLineDash([]);
      if (d.kind === 'comp' || d.kind === 'limiter') {
        const thr = d.kind === 'comp' ? pval(d, 'Threshold', -18) : pval(d, 'Ceiling', -0.3) - pval(d, 'Gain', 0);
        const ratio = d.kind === 'comp' ? Math.max(1, pval(d, 'Ratio', 3)) : 30;
        ctx.beginPath();
        for (let x = 0; x <= w; x++) { const inDb = -48 + (x / w) * 48; const outDb = inDb < thr ? inDb : thr + (inDb - thr) / ratio; const y = hh - ((outDb + 48) / 48) * hh; x ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
        ctx.strokeStyle = acc; ctx.lineWidth = 1.5; ctx.stroke();
        ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono'); ctx.fillText((d.kind === 'comp' ? 'thr ' : 'ceil ') + thr.toFixed(1), 4, 11);
      }
      if (st && st.kind === 'dynamics') drawDynamicsTrace(ctx, w, hh, st, acc, tx3);
      cv._gr = true;
    } else if (d.kind === 'reverb') {
      const size = pval(d, 'Size', 64) / 100, decay = Math.max(0.1, pval(d, 'Decay', 2.4)), pre = pval(d, 'Pre-delay', 20);
      ctx.fillStyle = acc;
      const x0 = (pre / 1000) * w * 3;
      for (let x = Math.floor(x0); x < w; x += 2) { const tt = (x - x0) / w * 3; const a = Math.exp(-tt * (6.9 / decay)) * (0.55 + 0.45 * size); const r = Math.sin(x * 12.9898) * 43758.5453; const n = 0.55 + 0.45 * (r - Math.floor(r)); ctx.globalAlpha = 0.7; ctx.fillRect(x, hh - a * n * (hh - 6), 1, a * n * (hh - 6)); }
      ctx.globalAlpha = 1; ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono'); ctx.fillText('RT60 ' + decay.toFixed(1) + ' s', 4, 11);
    } else if (d.kind === 'deess') {
      const freq = pval(d, 'Freq', 6800), amt = pval(d, 'Amount', 4.5), thr = pval(d, 'Threshold', -22), q = Math.max(0.5, pval(d, 'Q', 2.4)), range = pval(d, 'Range', 8), listen = pval(d, 'Listen', 0) > 0.5;
      const fMin = 500, fMax = 16000, logSpan = Math.log10(fMax / fMin);
      const X = (f) => HX.clamp(Math.log10(Math.max(fMin, f) / fMin) / logSpan, 0, 1) * w;
      [1000, 3000, 6000, 12000].forEach((f) => { const x = Math.round(X(f)) + 0.5; ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, hh); ctx.stroke(); });
      const baseY = Math.round(hh * 0.28) + 0.5;
      ctx.beginPath(); ctx.moveTo(0, baseY); ctx.lineTo(w, baseY); ctx.stroke();
      /* focus sibilance band highlight */
      const fx = X(freq), bw = Math.max(10, w / (q * 2.4));
      ctx.fillStyle = acc; ctx.globalAlpha = listen ? 0.2 : 0.08; ctx.fillRect(fx - bw / 2, 0, bw, hh); ctx.globalAlpha = 1;
      /* threshold dashed line */
      const thrY = HX.clamp(baseY + ((-thr) / 48) * (hh * 0.62), baseY + 6, hh - 14);
      ctx.beginPath(); ctx.strokeStyle = tx3; ctx.setLineDash([2, 3]); ctx.moveTo(0, thrY); ctx.lineTo(w, thrY); ctx.stroke(); ctx.setLineDash([]);
      /* dynamic reduction notch curve */
      const dipDb = Math.min(amt, range || amt);
      ctx.beginPath();
      for (let x = 0; x <= w; x++) {
        const f = fMin * Math.pow(fMax / fMin, x / w);
        const oct = Math.log2(f / freq);
        const shape = Math.exp(-Math.pow(oct * q * 1.4, 2));
        const y = listen ? (hh - 14) - shape * (hh * 0.58) : baseY + (dipDb / 14) * (hh * 0.56) * shape;
        x ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
      }
      ctx.strokeStyle = acc; ctx.lineWidth = 1.6; ctx.stroke();
      ctx.lineTo(w, listen ? hh - 14 : baseY); ctx.lineTo(0, listen ? hh - 14 : baseY); ctx.closePath();
      ctx.fillStyle = acc; ctx.globalAlpha = 0.16; ctx.fill(); ctx.globalAlpha = 1;
      ctx.beginPath(); ctx.arc(fx, listen ? (hh - 14) - hh * 0.58 : baseY + (dipDb / 14) * (hh * 0.56), 3, 0, Math.PI * 2); ctx.fillStyle = acc; ctx.fill();
      ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono');
      const compactDeess = w < 140;
      ctx.fillText((freq / 1000).toFixed(1) + 'k Hz · -' + dipDb.toFixed(1) + ' dB' + (!compactDeess && listen ? ' · LISTEN' : ''), 4, 11);
      if (compactDeess) {
        ctx.fillText('1k', X(1000) + 2, hh - 3); ctx.fillText('10k', Math.min(w - 18, X(10000) + 2), hh - 3);
      } else {
        ctx.fillText('1k', X(1000) + 2, hh - 3); ctx.fillText('6k', X(6000) + 2, hh - 3); ctx.fillText('12k', X(12000) + 2, hh - 3);
      }
    } else if (d.kind === 'hx') {
      const aiCol = d.on ? (HX.css('--ai') || acc) : tx3;
      if (/sidechain/i.test(d.name || '')) {
        const depth = pval(d, 'Depth', 0), att = pval(d, 'Attack', 5), hold = pval(d, 'Hold', 18), rel = pval(d, 'Release', 90), curve = pval(d, 'Curve', 50) / 100;
        const kp = d.params.find((q) => q.n === 'Key');
        const keyLbl = (kp && kp.labels && kp.labels[Math.round(kp.v)]) || 'Key';
        for (let b = 1; b < 4; b++) { const x = Math.round((b / 4) * w) + 0.5; ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, hh); ctx.stroke(); }
        const topY = Math.round(hh * 0.22) + 0.5;
        ctx.beginPath(); ctx.moveTo(0, topY); ctx.lineTo(w, topY); ctx.stroke();
        const attF = HX.clamp(att / 400, 0.015, 0.16), holdF = HX.clamp(hold / 450, 0.01, 0.22), relF = HX.clamp(rel / 460, 0.12, 0.68);
        const dipPx = HX.clamp(depth / 12, 0, 1) * (hh * 0.64);
        ctx.beginPath();
        for (let x = 0; x <= w; x++) {
          const ph = ((x / w) * 2) % 1;
          let g = 0;
          if (ph < attF) g = ph / attF;
          else if (ph < attF + holdF) g = 1;
          else if (ph < attF + holdF + relF) {
            const u = (ph - attF - holdF) / relF;
            g = Math.pow(1 - u, 0.7 + curve * 2.2);
          }
          const y = topY + g * dipPx;
          x ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        }
        ctx.strokeStyle = aiCol; ctx.lineWidth = 1.6; ctx.stroke();
        ctx.lineTo(w, topY); ctx.lineTo(0, topY); ctx.closePath();
        ctx.fillStyle = aiCol; ctx.globalAlpha = 0.18; ctx.fill(); ctx.globalAlpha = 1;
        ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono');
        ctx.fillText(keyLbl + ' · -' + depth.toFixed(1) + ' dB', 4, 11);
        ctx.fillText('1', 3, hh - 3); ctx.fillText('2', w * 0.25 + 3, hh - 3); ctx.fillText('3', w * 0.5 + 3, hh - 3); ctx.fillText('4', w * 0.75 + 3, hh - 3);
      } else {
        const amt = pval(d, 'Amount', 22) / 100, focus = pval(d, 'Focus', 3200), sharp = pval(d, 'Sharpness', 55) / 100, sel = pval(d, 'Selectivity', 60) / 100, mix = pval(d, 'Mix', 100) / 100, delta = pval(d, 'Delta', 0) > 0.5;
        const fMin = 200, fMax = 16000, logSpan = Math.log10(fMax / fMin);
        const X = (f) => HX.clamp(Math.log10(Math.max(fMin, f) / fMin) / logSpan, 0, 1) * w;
        [500, 1000, 3000, 10000].forEach((f) => { const x = Math.round(X(f)) + 0.5; ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, hh); ctx.stroke(); });
        const baseY = Math.round(hh * 0.32) + 0.5;
        ctx.beginPath(); ctx.moveTo(0, baseY); ctx.lineTo(w, baseY); ctx.stroke();
        /* subtle harsh-resonance reference trace */
        const peaks = [0.72, 1.0, 1.38, 1.85];
        ctx.beginPath();
        for (let x = 0; x <= w; x++) {
          const f = fMin * Math.pow(fMax / fMin, x / w);
          let pk = 0;
          peaks.forEach((m, idx) => { const oct = Math.log2(f / (focus * m)); pk += (idx === 1 ? 1 : 0.65) * Math.exp(-Math.pow(oct * (3.2 + sharp * 3.5), 2)); });
          const y = baseY - pk * (hh * 0.22);
          x ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        }
        ctx.strokeStyle = tx3; ctx.globalAlpha = 0.45; ctx.lineWidth = 1; ctx.stroke(); ctx.globalAlpha = 1;
        /* dynamic resonance-smoothing attenuation curve */
        const eff = amt * mix;
        ctx.beginPath();
        for (let x = 0; x <= w; x++) {
          const f = fMin * Math.pow(fMax / fMin, x / w);
          const env = Math.exp(-Math.pow(Math.log2(f / focus) * (0.9 + sel * 1.4), 2));
          let cut = 0;
          peaks.forEach((m, idx) => { const oct = Math.log2(f / (focus * m)); cut += (idx === 1 ? 1 : 0.65) * Math.exp(-Math.pow(oct * (2.6 + sharp * 4), 2)); });
          const dip = env * (0.35 + 0.65 * cut) * eff * (hh * 0.56);
          const y = delta ? (hh - 14) - dip : baseY + dip;
          x ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        }
        ctx.strokeStyle = aiCol; ctx.lineWidth = 1.6; ctx.stroke();
        ctx.lineTo(w, delta ? hh - 14 : baseY); ctx.lineTo(0, delta ? hh - 14 : baseY); ctx.closePath();
        ctx.fillStyle = aiCol; ctx.globalAlpha = 0.18; ctx.fill(); ctx.globalAlpha = 1;
        ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono');
        const compactHx = w < 140;
        ctx.fillText((focus / 1000).toFixed(1) + 'k Hz · ' + Math.round(amt * 100) + '%' + (!compactHx && delta ? ' · DELTA' : ''), 4, 11);
        if (compactHx) {
          ctx.fillText('1k', X(1000) + 2, hh - 3); ctx.fillText('10k', Math.min(w - 18, X(10000) + 2), hh - 3);
        } else {
          ctx.fillText('1k', X(1000) + 2, hh - 3); ctx.fillText('3k', X(3000) + 2, hh - 3); ctx.fillText('10k', X(10000) + 2, hh - 3);
        }
      }
    } else if (d.kind === 'sat') {
      const drive = pval(d, 'Drive', 3.5), color = pval(d, 'Color', 40) / 100, bias = pval(d, 'Bias', 15) / 100, mix = pval(d, 'Mix', 35) / 100;
      const cx = Math.round(w / 2) + 0.5, cy = Math.round(hh / 2) + 0.5;
      ctx.beginPath(); ctx.moveTo(cx, 0); ctx.lineTo(cx, hh); ctx.moveTo(0, cy); ctx.lineTo(w, cy); ctx.stroke();
      ctx.beginPath(); ctx.strokeStyle = tx3; ctx.setLineDash([2, 3]); ctx.moveTo(8, hh - 8); ctx.lineTo(w - 8, 8); ctx.stroke(); ctx.setLineDash([]);
      const gain = Math.pow(10, drive / 20), bOff = bias * 0.45, norm = Math.tanh(gain + bOff) || 1;
      ctx.beginPath();
      for (let x = 8; x <= w - 8; x++) {
        const u = ((x - 8) / (w - 16)) * 2 - 1;
        const shaped = (Math.tanh(u * gain + bOff) - Math.tanh(bOff)) / norm;
        const out = u * (1 - mix) + shaped * mix;
        const y = hh / 2 - HX.clamp(out, -1, 1) * (hh / 2 - 8);
        x === 8 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.strokeStyle = acc; ctx.lineWidth = 1.7; ctx.stroke();
      /* subtle harmonic warmth bars in lower right (hidden when narrow to avoid colliding with transfer curve) */
      if (w >= 135) {
        const hCount = 5;
        for (let i = 0; i < hCount; i++) {
          const hAmt = HX.clamp((drive / 24) * (0.4 + 0.6 * color) * Math.pow(0.72, i) * (i % 2 === 1 ? (0.4 + bias) : 1), 0.05, 1);
          const bh = hAmt * (hh * 0.34);
          ctx.fillStyle = acc; ctx.globalAlpha = 0.25 + 0.35 * (1 - i / hCount);
          ctx.fillRect(w - 42 + i * 7, hh - 6 - bh, 4, bh);
        }
      }
      ctx.globalAlpha = 1; ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono');
      ctx.fillText('+' + drive.toFixed(1) + ' dB · ' + Math.round(mix * 100) + '%', 4, 11);
    } else if (d.kind === 'delay') {
      const time = Math.max(0.125, pval(d, 'Time', 0.75)), fb = HX.clamp(pval(d, 'Feedback', 28) / 100, 0, 0.96), spread = pval(d, 'Spread', 45) / 100, mix = pval(d, 'Mix', 20) / 100;
      const beats = 4;
      for (let b = 1; b < beats; b++) { const x = Math.round((b / beats) * w) + 0.5; ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, hh); ctx.stroke(); }
      const midY = Math.round(hh * 0.55) + 0.5;
      ctx.beginPath(); ctx.moveTo(0, midY); ctx.lineTo(w, midY); ctx.stroke();
      /* dry impulse + decaying stereo echo taps */
      ctx.fillStyle = tx3; ctx.fillRect(6, midY - hh * 0.32, 3, hh * 0.64);
      let amp = Math.max(0.28, 0.35 + 0.65 * mix);
      for (let k = 1; k <= 12; k++) {
        const bt = k * time; if (bt > beats) break;
        const x = 6 + (bt / beats) * (w - 14);
        const hBar = amp * (hh * 0.34);
        const dir = k % 2 === 0 ? 1 : -1;
        const off = dir * spread * 6;
        ctx.fillStyle = acc; ctx.globalAlpha = HX.clamp(0.28 + amp * 0.68, 0.15, 0.95);
        ctx.fillRect(Math.round(x) - 1, midY - hBar + off * 0.3, 3, hBar * 2);
        amp *= Math.max(0.15, fb);
      }
      ctx.globalAlpha = 1; ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono');
      ctx.fillText(time.toFixed(2) + ' beat · ' + Math.round(fb * 100) + '% fb', 4, 11);
      ctx.fillText('1b', w * 0.25 + 2, hh - 3); ctx.fillText('2b', w * 0.5 + 2, hh - 3); ctx.fillText('3b', w * 0.75 + 2, hh - 3);
    } else if (d.kind === 'instrument') {
      const tone = pval(d, 'Tone', 45) / 100, tine = pval(d, 'Tine', 55) / 100, trem = pval(d, 'Tremolo', 18) / 100, rate = pval(d, 'Rate', 4.2), rel = pval(d, 'Release', 420);
      for (let k = 1; k < 4; k++) { const y = Math.round((k / 4) * hh) + 0.5; ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke(); }
      /* harmonic spectrum bars on left half, tremolo-modulated decay envelope across full width */
      const bars = 12, bw = Math.max(3, (w - 20) / bars - 3);
      for (let i = 0; i < bars; i++) {
        const falloff = Math.pow(0.68 + 0.26 * tone, i) * (i >= 4 ? (0.45 + 0.75 * tine) : 1);
        const bh = HX.clamp(falloff, 0.08, 0.95) * (hh * 0.56);
        ctx.fillStyle = acc; ctx.globalAlpha = 0.2;
        ctx.fillRect(10 + i * (bw + 3), hh - 14 - bh, bw, bh);
      }
      ctx.globalAlpha = 1;
      const tau = HX.clamp(rel / 750, 0.25, 2.8);
      ctx.beginPath();
      for (let x = 0; x <= w; x++) {
        const u = x / w;
        const env = (u < 0.05 ? u / 0.05 : Math.exp(-(u - 0.05) * (2.6 / tau)));
        const mod = 1 - trem * 0.45 * (0.5 - 0.5 * Math.cos(u * rate * Math.PI * 2.2));
        const y = (hh - 14) - env * mod * (hh * 0.64);
        x ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
      }
      ctx.strokeStyle = acc; ctx.lineWidth = 1.6; ctx.stroke();
      ctx.fillStyle = tx3; ctx.font = '9px ' + HX.css('--mono');
      ctx.fillText('Tone ' + Math.round(tone * 100) + '% · ' + Math.round(rel) + ' ms', 4, 11);
    }
  }

  /* ── Ableton Live-style Clip View ── */
  let clipSideTab = 'sample';
  function renderClip(t) {
    chain._redrawClip = null;
    const f = S.ui.clipId && HX.findClip(S.ui.clipId);
    if (!f) {
      const emu = (HX.emulator && typeof HX.emulator.get === 'function') ? HX.emulator.get() : 'default';
      const msg = (emu === 'logic' || emu === 'gb')
        ? 'Select a region in the Tracks area'
        : emu === 'pt'
          ? 'Select a clip in the Edit window'
          : emu === 'fl'
            ? 'Select a pattern or audio clip in the Playlist'
            : emu === 'reaper'
              ? 'Select a media item in the Arrange view'
              : 'Select a clip in the Arrangement or Session view';
      HX.$('#devSub').textContent = (emu === 'logic' || emu === 'gb') ? 'no region selected' : 'no clip selected';
      chain.append(h('div.dev-add', { style: { width: '100%' } }, msg));
      return;
    }
    const c = f.clip;
    HX.$('#devSub').textContent = c.name + ' · ' + (c.kind === 'midi' ? 'MIDI' : 'audio') + (c.real ? ' · region ' + c.id : ' · mock');
    if (c.kind === 'midi' && HX.pianoRoll && HX.pianoRoll.mount) {
      const isSliced = !!(c.sourceTrackId || /slice to midi|audio\s*→/i.test(String(c.name || '') + ' ' + String(t.name || '')));
      if (isSliced) {
        const wrap = h('div.slice-pr-wrap', {
          style: { display: 'flex', flexDirection: 'column', flex: '1 1 0', minWidth: '0', minHeight: '0', height: '100%' },
        });
        const backBar = h('div.slice-back-bar', null,
          h('button.btn.sm.primary', {
            type: 'button',
            onclick: () => {
              if (c.sourceTrackId && HX.select) {
                HX.select(c.sourceTrackId, c.sourceClipId || null);
              } else if (S.session && S.session.tracks) {
                const orig = S.session.tracks.find((tr) => tr.id !== t.id && tr.kind !== 'midi');
                if (orig && HX.select) HX.select(orig.id, orig.clips && orig.clips[0] ? orig.clips[0].id : null);
              }
            },
          }, '← Back to ' + (c.sourceClipName || 'Audio Clip')),
          h('button.btn.sm', {
            type: 'button',
            onclick: () => { if (HX.undo) HX.undo(); },
          }, 'Undo Slice (⌘Z)'),
          h('button.btn.sm.ghost', {
            type: 'button',
            onclick: () => { S.ui.bottom = 'devices'; render(); },
          }, 'Show Devices'),
          h('span.slice-back-hint', null, 'Viewing sliced MIDI track · click any audio track in Arrange or use Back above'));
        wrap.append(backBar);
        chain.append(wrap);
        HX.pianoRoll.mount(wrap, t, c);
      } else {
        HX.pianoRoll.mount(chain, t, c);
      }
      HX._clipGainEl = null;
      return;
    }
    const gain = h('span.val.clip-gain-val', { 'data-info': 'Clip gain · drag up/down, double-click = 0 dB' }, HX.fmtDb(c.gainDb, true) + ' dB');
    HX.bindDrag(gain, () => ({ trackId: t.id, param: 'clipGain', key: c.id }), { min: -48, max: 12, sens: 0.1, step: 0.1, reset: 0, label: (o, v) => c.name + ' clip gain ' + HX.fmtDb(v, true) + ' dB' });
    let gainBefore = null;
    const gainSlider = h('input.clip-gain-slider', {
      type: 'range', min: '-48', max: '12', step: '0.1', value: String(c.gainDb || 0),
      'aria-label': 'Clip gain (dB)',
      'data-info': 'Adjust clip gain (−48 to +12 dB) · double-click resets to 0.0 dB',
      onpointerdown: () => { if (gainBefore === null) gainBefore = Number(c.gainDb || 0); },
      oninput: (e) => {
        if (gainBefore === null) gainBefore = Number(c.gainDb || 0);
        const v = Math.round((parseFloat(e.target.value) || 0) * 10) / 10;
        HX.live({ trackId: t.id, param: 'clipGain', key: c.id }, v);
        gain.textContent = HX.fmtDb(v, true) + ' dB';
        drawClipDetail(cv, t, c);
      },
      onchange: (e) => {
        const v = Math.round((parseFloat(e.target.value) || 0) * 10) / 10;
        const before = gainBefore !== null ? gainBefore : Number(c.gainDb || 0);
        gainBefore = null;
        HX.commit(c.name + ' clip gain ' + HX.fmtDb(v, true) + ' dB', [
          { trackId: t.id, param: 'clipGain', key: c.id, before, after: v },
        ]);
      },
      ondblclick: () => {
        gainBefore = null;
        gainSlider.value = '0';
        HX.edit({ trackId: t.id, param: 'clipGain', key: c.id }, 0, c.name + ' clip gain 0.0 dB');
      },
    });
    const loopOn = !!c.loop;
    const loopReps = loopOn ? (c.loopRepeats || 2) : 2;
    const loopBase = c.loopBaseLen || c.len;
    const loopStartVal = typeof c.loopStart === 'number' ? c.loopStart : 0;
    const loopLenVal = typeof c.loopLen === 'number' && c.loopLen > 0 ? c.loopLen : loopBase;
    const loopBtn = h('button.btn.sm.clip-loop-btn#clipLoopBtn' + (loopOn ? '.on' : ''), {
      type: 'button',
      'aria-pressed': loopOn ? 'true' : 'false',
      'data-info': 'Toggle clip looping (repeats clip length as one undo step)',
      onclick: () => HX.toggleClipLoop && HX.toggleClipLoop(c.id),
    }, loopOn ? 'Loop On' : 'Loop');
    const scaleLoopLen = (factor) => {
      const base = Math.max(0.25, typeof c.loopLen === 'number' && c.loopLen > 0 ? c.loopLen : (c.loopBaseLen || c.len || 4));
      const nextLen = HX.clamp(Math.round(base * factor * 100) / 100, 0.25, 256);
      c.loopLen = nextLen;
      if (loopOn && HX.setClipLoop) {
        const nextReps = factor > 1
          ? Math.min(32, Math.max(2, Math.round((c.loopRepeats || 2) * 2)))
          : Math.max(2, Math.round((c.loopRepeats || 2) / 2));
        HX.setClipLoop(c.id, true, nextReps);
      } else {
        if (HX.arrange) HX.arrange.dirty = true;
        render();
      }
      if (HX.toast) HX.toast('Loop length ' + nextLen + ' beats', 1600);
    };
    const loopHalfBtn = h('button.btn.sm#clipLoopHalfBtn', {
      type: 'button',
      'aria-label': 'Halve clip loop length',
      'data-info': 'Halve loop length (÷2)',
      onclick: () => scaleLoopLen(0.5),
    }, '÷2');
    const loopDoubleBtn = h('button.btn.sm#clipLoopDoubleBtn', {
      type: 'button',
      'aria-label': 'Double clip loop length',
      'data-info': 'Double loop length (×2)',
      onclick: () => scaleLoopLen(2),
    }, '×2');
    const loopRepInp = h('input.clip-num#clipLoopRepeats', {
      type: 'number', min: '2', max: '32', step: '1', value: String(loopReps),
      disabled: !loopOn,
      'aria-label': 'Loop repeats',
      onchange: (e) => {
        const n = Math.max(2, Math.min(32, Math.round(Number(e.target.value) || 2)));
        if (HX.setClipLoop) HX.setClipLoop(c.id, true, n);
      },
    });
    const loopStartInp = h('input.clip-num#clipLoopStart', {
      type: 'number', min: '0', max: String(Math.max(0, Math.round((c.len - 0.25) * 100) / 100)), step: '0.25',
      value: String(Math.round(loopStartVal * 100) / 100),
      'aria-label': 'Loop start (beats)',
      'data-info': 'Clip loop start offset in beats',
      onchange: (e) => {
        const v = HX.clamp(Math.round((parseFloat(e.target.value) || 0) * 100) / 100, 0, Math.max(0, c.len - 0.25));
        c.loopStart = v;
        loopStartInp.value = String(v);
        if (HX.arrange) HX.arrange.dirty = true;
        drawClipDetail(cv, t, c);
      },
    });
    const loopLenInp = h('input.clip-num#clipLoopLen', {
      type: 'number', min: '0.25', max: '256', step: '0.25',
      value: String(Math.round(loopLenVal * 100) / 100),
      'aria-label': 'Loop length (beats)',
      'data-info': 'Clip loop length in beats',
      onchange: (e) => {
        const v = HX.clamp(Math.round((parseFloat(e.target.value) || 4) * 100) / 100, 0.25, 256);
        c.loopLen = v;
        loopLenInp.value = String(v);
        if (HX.arrange) HX.arrange.dirty = true;
        drawClipDetail(cv, t, c);
      },
    });
    const warpOn = !!(c.warped || c.followTempo || c.warpEngine === 'live');
    const warpToggleBtn = h('button.btn.sm.clip-warp-btn#clipWarpBtn' + (warpOn ? '.on' : ''), {
      type: 'button',
      'aria-pressed': String(warpOn),
      'data-info': 'Toggle Ableton-style audio warping / Follow Tempo',
      onclick: () => {
        if (HX.warpctl && HX.warpctl.available && HX.warpctl.available() && c.warpEngine !== 'render') {
          HX.warpctl.toggleFollow(t, c);
        } else {
          c.warped = !c.warped;
        }
        render();
      },
    }, warpOn ? 'Warp On' : 'Warp');
    /* the warp mode (Live's six names) is in the warp rows below, from js/warpctl.js: one select, synced with the engine */
    const fadeInMs = Math.round(HX.beatsToSec(c.fadeIn || 0) * 1000);
    const fadeOutMs = Math.round(HX.beatsToSec(c.fadeOut || 0) * 1000);
    const maxFadeInMs = Math.max(0, Math.round(HX.beatsToSec(Math.max(0, c.len - (c.fadeOut || 0))) * 1000));
    const maxFadeOutMs = Math.max(0, Math.round(HX.beatsToSec(Math.max(0, c.len - (c.fadeIn || 0))) * 1000));
    const fadeInCtl = c.kind === 'audio' ? (() => {
      const inp = h('input.clip-num#clipFadeIn', {
        type: 'number', min: '0', max: String(maxFadeInMs), step: '5', value: String(fadeInMs),
        'aria-label': 'Clip fade in (ms)',
        'data-info': 'Fade-in length in milliseconds · one undo step (⌥⌘F crossfades adjacent clips)',
      });
      inp.addEventListener('change', () => {
        const ms = HX.clamp(Math.max(0, Number(inp.value) || 0), 0, maxFadeInMs);
        const fin = HX.clamp(HX.secToBeats(ms / 1000), 0, Math.max(0, c.len - (c.fadeOut || 0)));
        if (Math.abs(fin - (c.fadeIn || 0)) < 1e-6) { inp.value = String(Math.round(HX.beatsToSec(c.fadeIn || 0) * 1000)); return; }
        HX.commit('Fade in ' + c.name, [{
          trackId: t.id, param: 'regionFades', key: c.id,
          before: { fin: c.fadeIn || 0, fout: c.fadeOut || 0, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape },
          after: { fin, fout: c.fadeOut || 0, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape },
        }]);
      });
      return h('span.clip-unit-in', null, inp, h('small', null, 'ms'));
    })() : h('span', null, fadeInMs + ' ms');
    const fadeOutCtl = c.kind === 'audio' ? (() => {
      const inp = h('input.clip-num#clipFadeOut', {
        type: 'number', min: '0', max: String(maxFadeOutMs), step: '5', value: String(fadeOutMs),
        'aria-label': 'Clip fade out (ms)',
        'data-info': 'Fade-out length in milliseconds · one undo step (⌥⌘F crossfades adjacent clips)',
      });
      inp.addEventListener('change', () => {
        const ms = HX.clamp(Math.max(0, Number(inp.value) || 0), 0, maxFadeOutMs);
        const fout = HX.clamp(HX.secToBeats(ms / 1000), 0, Math.max(0, c.len - (c.fadeIn || 0)));
        if (Math.abs(fout - (c.fadeOut || 0)) < 1e-6) { inp.value = String(Math.round(HX.beatsToSec(c.fadeOut || 0) * 1000)); return; }
        HX.commit('Fade out ' + c.name, [{
          trackId: t.id, param: 'regionFades', key: c.id,
          before: { fin: c.fadeIn || 0, fout: c.fadeOut || 0, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape },
          after: { fin: c.fadeIn || 0, fout, shapeIn: c.fadeInShape, shapeOut: c.fadeOutShape },
        }]);
      });
      return h('span.clip-unit-in', null, inp, h('small', null, 'ms'));
    })() : h('span', null, fadeOutMs + ' ms');

    let pitchInp = null, detuneInp = null;
    if (c.kind === 'audio') {
      const pVal = typeof c.pitch === 'number' ? c.pitch : 0;
      const dVal = typeof c.detune === 'number' ? c.detune : 0;
      const hasPitchTool = !HX.mcp || !HX.mcp.connected || (HX.mcp.has && (HX.mcp.has('region_set_pitch') || HX.mcp.has('region_set_warp')));
      pitchInp = h('input.clip-num#clipPitch', {
        type: 'number', min: '-48', max: '48', step: '1', value: String(pVal),
        disabled: !hasPitchTool,
        'aria-label': 'Clip transpose (semitones)',
        'data-info': hasPitchTool ? 'Transpose clip pitch (-48 to +48 semitones) via Engine region_set_pitch · one undo step' : 'Clip transpose requires Engine 0.6.0+',
      });
      pitchInp.addEventListener('change', () => {
        const prevP = typeof c.pitch === 'number' ? c.pitch : 0;
        const v = HX.clamp(Math.round(Number(pitchInp.value) || 0), -48, 48);
        pitchInp.value = String(v);
        if (v === prevP) return;
        HX.commit('Transpose ' + c.name + ' (' + (v >= 0 ? '+' : '') + v + ' st)', [{
          trackId: t.id, param: 'clipPitch', key: c.id, before: prevP, after: v,
        }]);
      });
      detuneInp = h('input.clip-num#clipDetune', {
        type: 'number', min: '-50', max: '50', step: '1', value: String(dVal),
        disabled: !hasPitchTool,
        'aria-label': 'Clip detune (cents)',
        'data-info': hasPitchTool ? 'Fine-tune clip pitch (-50 to +50 cents) via Engine region_set_pitch · one undo step' : 'Clip detune requires Engine 0.6.0+',
      });
      detuneInp.addEventListener('change', () => {
        const prevD = typeof c.detune === 'number' ? c.detune : 0;
        const v = HX.clamp(Math.round(Number(detuneInp.value) || 0), -50, 50);
        detuneInp.value = String(v);
        if (v === prevD) return;
        HX.commit('Detune ' + c.name + ' (' + (v >= 0 ? '+' : '') + v + ' ct)', [{
          trackId: t.id, param: 'clipDetune', key: c.id, before: prevD, after: v,
        }]);
      });
    }

    const cv = h('canvas');
    cv.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || !cv.getBoundingClientRect) return;
      const r = cv.getBoundingClientRect();
      if (e.clientY - r.top <= 22 && r.width > 0) {
        const frac = HX.clamp((e.clientX - r.left) / r.width, 0, 1);
        const beat = c.start + frac * c.len;
        if (HX.locate) HX.locate(beat);
        drawClipDetail(cv, t, c);
      }
    });

    /* Ableton Live 12 left-side tabbed inspector: Audio / Envelopes / Clip FX */
    const fxAllowed = !(HX.regionFx.hidden() || c.kind === 'midi');
    if (fxAllowed && HX.regionFx.isLive() && c.real && !c._fxAsked) {
      c._fxAsked = true; HX.regionFx.list(c).then(() => HX.emit('select')).catch(() => {});
    }
    const fxList = c.fx || [];
    if (!fxAllowed && clipSideTab === 'fx') clipSideTab = 'sample';

    const clipMuteBtn = h('button.clip-mute-btn#clipMuteBtn' + (c.muted ? '.on' : ''), {
      type: 'button',
      'aria-label': c.muted ? 'Unmute clip' : 'Mute clip',
      'aria-pressed': c.muted ? 'true' : 'false',
      title: (c.muted ? 'Unmute ' : 'Mute ') + c.name + ' (0)',
      'data-info': (c.muted ? 'Unmute ' : 'Mute ') + c.name + ' · shortcut 0',
      onclick: () => {
        HX.commit((c.muted ? 'Unmute ' : 'Mute ') + c.name, [
          { trackId: t.id, param: 'regionMute', key: c.id, before: !!c.muted, after: !c.muted },
        ]);
      },
    }, 'M');
    const clipBeats = (len) => (HX.noteLen ? HX.noteLen(c.start, len) : len);      /* bars are counted in the music, not on the view's axis */
    const clipHdr = h('div.clip-card-hdr', { style: { '--c': t.color || 'var(--acc)' } },
      h('i.clip-dot'),
      h('b.clip-card-name', { title: c.name }, c.name),
      h('span.clip-len-tag', null, (clipBeats(c.len) / 4).toFixed(1) + 'b'),
      clipMuteBtn,
      h('button.clip-play-btn', {
        type: 'button', 'aria-label': 'Audition clip from start',
        'data-info': 'Play from the start of ' + c.name,
        onclick: () => { if (HX.locate) HX.locate(c.start); if (HX.play) HX.play(); },
      }, '▶'));

    const samplePane = h('div.clip-pane.clip-pane-sample' + (clipSideTab === 'sample' ? '.on' : ''), null,
      h('div.clip-box', null,
        h('div.clip-box-row', null,
          h('span.clip-lbl', null, 'Gain'),
          gainSlider,
          gain),
        c.kind === 'audio' ? h('div.clip-box-row.clip-quick-row', null,
          h('button.btn.sm#clipRevBtn' + (c.reversed ? '.on' : ''), {
            type: 'button', 'aria-pressed': String(!!c.reversed),
            'data-info': 'Reverse audio clip (R in Clip Inspector) · one undo step',
            onclick: () => HX.reverseClip && HX.reverseClip(c.id),
          }, '↺ Rev'),
          h('button.btn.sm#clipNormBtn', {
            type: 'button',
            'data-info': 'Normalize clip peak (changes clip gain only)',
            onclick: () => HX.normalizeClip && HX.normalizeClip(c.id),
          }, 'Norm…'),
          HX.tuneAlign ? HX.tuneAlign.button(c) : null,
          loopBtn,
          loopHalfBtn,
          loopDoubleBtn,
          loopRepInp,
          h('small.clip-rep-lbl', null, loopOn ? ('×' + (clipBeats(loopBase * loopReps) / 4).toFixed(1) + 'b') : '×')) : null,
        c.kind === 'audio' ? h('div.clip-box-row.clip-warp-row', null,
          warpToggleBtn) : null),
      h('div.clip-box.clip-grid2', null,
        c.kind === 'audio' ? h('div.clip-field.clip-field-stack', null, h('span.clip-lbl', null, 'Transpose'), h('span.clip-unit-in', null, pitchInp, h('small', null, 'st'))) : null,
        c.kind === 'audio' ? h('div.clip-field.clip-field-stack', null, h('span.clip-lbl', null, 'Detune'), h('span.clip-unit-in', null, detuneInp, h('small', null, 'ct'))) : null,
        c.kind === 'audio' ? h('div.clip-field.clip-field-stack', null, h('span.clip-lbl', null, 'Loop Start'), h('span.clip-unit-in', null, loopStartInp, h('small', null, 'bt'))) : null,
        c.kind === 'audio' ? h('div.clip-field.clip-field-stack', null, h('span.clip-lbl', null, 'Loop Len'), h('span.clip-unit-in', null, loopLenInp, h('small', null, 'bt'))) : null,
        h('div.clip-field.clip-field-stack', null, h('span.clip-lbl', null, 'Fade In'), fadeInCtl),
        h('div.clip-field.clip-field-stack', null, h('span.clip-lbl', null, 'Fade Out'), fadeOutCtl),
        h('div.clip-field.clip-field-stack', null, h('span.clip-lbl', null, 'Start'), h('span.clip-ro', null, HX.bbtStr(c.start))),
        h('div.clip-field.clip-field-stack', null, h('span.clip-lbl', null, 'Length'), h('span.clip-ro', null, (clipBeats(c.len) / 4).toFixed(2) + ' bars')),
        h('div.clip-field.clip-field-wide', null, h('span.clip-lbl', null, 'Source'), h('span.clip-ro', { title: c.source || 'HypnoDAW region' }, c.source || 'HypnoDAW region'))),
      h('div.props.clip-extra-props', null,
        HX.warpctl ? HX.warpctl.rows(t, c) : [],
        HX.warp && HX.warp.inspectorRows ? HX.warp.inspectorRows(t, c) : [],
        HX.batchd ? HX.batchd.regionRows(t, c) : [],
        HX.launch && HX.launch.clipRows ? HX.launch.clipRows(t, c) : [],
        HX.sliceMidi ? HX.sliceMidi.inspectorRows(t, c) : []));

    const envPane = h('div.clip-pane.clip-pane-env' + (clipSideTab === 'env' ? '.on' : ''));
    if (HX.clipEnv && HX.clipEnv.mount) HX.clipEnv.mount(envPane, t, c);

    /* ── Transients & Alignment tab (Engine 0.6.0 region_detect_transients + beats->seconds warp mapping) ── */
    const detectTransientsLocal = (sens) => {
      const P = c.peaks || [];
      const totalB = Math.max(0.25, c.len || 4);
      if (!P.length) {
        /* fallback rhythmic onset markers when waveform peaks are not yet loaded */
        const step = sens >= 0.7 ? 0.5 : 1;
        const fallback = [];
        for (let b = 0; b < totalB - 0.05; b += step) fallback.push(Math.round(b * 1000) / 1000);
        return fallback;
      }
      const thr = 0.04 + (1 - HX.clamp(sens, 0.1, 1)) * 0.28;
      const minGap = Math.max(1, Math.floor(P.length / Math.max(8, totalB * 4)));
      const found = [];
      let lastI = -minGap;
      for (let i = 2; i < P.length - 1; i++) {
        const rise = P[i] - Math.min(P[i - 1], P[i - 2]);
        if (P[i] >= thr && rise >= thr * 0.45 && P[i] >= P[i + 1] && (i - lastI) >= minGap) {
          found.push(Math.round((i / P.length) * totalB * 1000) / 1000);
          lastI = i;
        }
      }
      return found;
    };
    const detectTransients = (sens) => detectTransientsLocal(sens);
    const clipBeatsToWarpAnchors = (beatPairs) => {
      if (HX.warp && typeof HX.warp.markersToAnchors === 'function') {
        return HX.warp.markersToAnchors(c, beatPairs.map((p) => ({
          sourceBeat: Number(p.sourceBeat != null ? p.sourceBeat : p),
          targetBeat: Number(p.targetBeat != null ? p.targetBeat : (p.sourceBeat != null ? p.sourceBeat : p)),
        })));
      }
      const b2s = typeof HX.beatsToSec === 'function' ? HX.beatsToSec : (b) => (b * 60) / ((S.session && S.session.tempo) || 120);
      const startB = Number(c.start) || 0;
      const startSec = b2s(startB);
      const rawOff = HX.warp && HX.warp.sourceOffset ? HX.warp.sourceOffset(c) : 0;
      const srcOff = typeof rawOff === 'number' && Number.isFinite(rawOff) ? rawOff : 0;
      return beatPairs.map((p) => {
        const sb = Number(p.sourceBeat != null ? p.sourceBeat : p) || 0;
        const tb = Number(p.targetBeat != null ? p.targetBeat : sb) || 0;
        return {
          source_time: Math.max(0, Math.round((srcOff + (b2s(startB + sb) - startSec)) * 1e6) / 1e6),
          timeline_time: Math.max(0, Math.round(b2s(startB + tb) * 1e6) / 1e6),
        };
      });
    };
    const detectTransientsAsync = async (sens) => {
      if (HX.mcp && HX.mcp.connected && c.real && HX.mcp.has && HX.mcp.has('region_detect_transients')) {
        try {
          const res = await HX.mcp.call('region_detect_transients', {
            region_id: String(c.id),
            sensitivity: HX.clamp(sens, 0.05, 1),
          }, { quiet: true });
          const raw = (res && (res.transients || res.onsets || res.times || res.beats)) || [];
          if (Array.isArray(raw) && raw.length) {
            const s2b = typeof HX.secToBeats === 'function' ? HX.secToBeats : (sec) => (sec * ((S.session && S.session.tempo) || 120)) / 60;
            const startB = Number(c.start) || 0;
            const startSec = typeof HX.beatsToSec === 'function' ? HX.beatsToSec(startB) : (startB * 60) / ((S.session && S.session.tempo) || 120);
            const totalB = Math.max(0.25, c.len || 4);
            const unitIsBeats = !!(res && (res.unit === 'beats' || Array.isArray(res.beats)));
            const isAbsoluteSec = !!(res && (res.timebase === 'session' || res.absolute === true));
            const out = raw.map((item) => {
              const v = typeof item === 'number' ? item : Number(item && (item.beat != null ? item.beat : (item.time != null ? item.time : item.sec)));
              if (!Number.isFinite(v)) return null;
              let relBeat = unitIsBeats ? v : (isAbsoluteSec ? (s2b(v) - startB) : (s2b(startSec + v) - startB));
              return Math.round(HX.clamp(relBeat, 0, totalB) * 1000) / 1000;
            }).filter((v) => v != null);
            if (out.length) return out;
          }
        } catch (err) {
          HX.log && HX.log('err', 'region_detect_transients · ' + ((err && err.message) || err));
        }
      }
      return detectTransientsLocal(sens);
    };
    HX._clipBeatsToWarpAnchors = (clipObj, beatPairs) => {
      const b2s = typeof HX.beatsToSec === 'function' ? HX.beatsToSec : (b) => (b * 60) / ((S.session && S.session.tempo) || 120);
      const startB = Number(clipObj && clipObj.start) || 0;
      const startSec = b2s(startB);
      const rawOff = HX.warp && HX.warp.sourceOffset ? HX.warp.sourceOffset(clipObj) : 0;
      const srcOff = typeof rawOff === 'number' && Number.isFinite(rawOff) ? rawOff : 0;
      return (beatPairs || []).map((p) => {
        const sb = Number(p.sourceBeat != null ? p.sourceBeat : p) || 0;
        const tb = Number(p.targetBeat != null ? p.targetBeat : sb) || 0;
        return {
          source_time: Math.max(0, Math.round((srcOff + (b2s(startB + sb) - startSec)) * 1e6) / 1e6),
          timeline_time: Math.max(0, Math.round(b2s(startB + tb) * 1e6) / 1e6),
        };
      });
    };
    const trState = (c._trCfg = c._trCfg || { sens: 65, grid: '1/16', strength: 75 });
    const trCountEl = h('span.clip-ro', null, (c.transients ? c.transients.length : 0) + ' detected');
    const trSensVal = h('span.clip-ro', null, trState.sens + '%');
    const trSensInp = h('input.clip-gain-slider', {
      type: 'range', min: '10', max: '100', step: '5', value: String(trState.sens),
      'aria-label': 'Transient detection sensitivity',
      oninput: (e) => {
        trState.sens = parseInt(e.target.value, 10) || 65;
        trSensVal.textContent = trState.sens + '%';
        c.transients = detectTransients(trState.sens / 100);
        trCountEl.textContent = c.transients.length + ' detected';
        drawClipDetail(cv, t, c);
      },
    });
    const trGridSel = h('select.clip-sel', {
      'aria-label': 'Transient alignment target',
      onchange: (e) => { trState.grid = e.target.value; },
    },
      ...[['1/16', 'Grid 1/16'], ['1/8', 'Grid 1/8'], ['1/8T', 'Grid 1/8T'], ['1/4', 'Grid 1/4'], ['stack', 'Vocal Stack Mean']].map(([v, l]) =>
        h('option', { value: v, selected: trState.grid === v ? 'selected' : null }, l)));
    const trStrVal = h('span.clip-ro', null, trState.strength + '%');
    const trStrInp = h('input.clip-gain-slider', {
      type: 'range', min: '0', max: '100', step: '5', value: String(trState.strength),
      'aria-label': 'Alignment strength',
      oninput: (e) => { trState.strength = parseInt(e.target.value, 10) || 75; trStrVal.textContent = trState.strength + '%'; },
    });
    const mapTransientsToWarp = async () => {
      if (!c.transients || !c.transients.length) c.transients = await detectTransientsAsync(trState.sens / 100);
      if (!c.transients.length) { HX.toast && HX.toast('No transients found — raise sensitivity'); return false; }
      if (c.real && HX.mcp && HX.mcp.connected && HX.warp && HX.warp.sourceOffset && HX.warp.sourceOffset(c) === null && HX.warp.readSourceOffset) {
        await HX.warp.readSourceOffset(c).catch(() => {});
      }
      const anchors = clipBeatsToWarpAnchors(c.transients.map((b) => ({ sourceBeat: b, targetBeat: b })));
      const before = HX.warp && HX.warp.getCached ? (HX.warp.getCached(c.id).anchors || []).map((m) => Object.assign({}, m)) : [];
      c.warped = true;
      c.warpAnchors = anchors;
      if (HX.commit && HX.opHandlers && HX.opHandlers.regionWarp) {
        HX.commit('Map ' + anchors.length + ' transients to warp markers', [{ trackId: t.id, param: 'regionWarp', key: c.id, before, after: anchors }]);
      }
      trCountEl.textContent = anchors.length + ' mapped';
      drawClipDetail(cv, t, c);
      HX.toast && HX.toast('Mapped ' + anchors.length + ' transients to yellow warp markers', 2200);
      return true;
    };
    const alignMappedTransients = async () => {
      if (!c.transients || !c.transients.length) c.transients = await detectTransientsAsync(trState.sens / 100);
      if (!c.transients.length) { HX.toast && HX.toast('No transients found — raise sensitivity'); return; }
      if (c.real && HX.mcp && HX.mcp.connected && HX.warp && HX.warp.sourceOffset && HX.warp.sourceOffset(c) === null && HX.warp.readSourceOffset) {
        await HX.warp.readSourceOffset(c).catch(() => {});
      }
      const divBeats = { '1/16': 0.25, '1/8': 0.5, '1/8T': 1 / 3, '1/4': 1, stack: 0.25 }[trState.grid] || 0.25;
      const amt = HX.clamp(trState.strength / 100, 0, 1);
      const before = HX.warp && HX.warp.getCached ? (HX.warp.getCached(c.id).anchors || []).map((m) => Object.assign({}, m)) : [];
      const alignedBeatPairs = c.transients.map((sb) => {
        const snapped = Math.round(sb / divBeats) * divBeats;
        const target = Math.max(0, Math.min(c.len || 4, sb + (snapped - sb) * amt));
        return { sourceBeat: sb, targetBeat: Math.round(target * 1000) / 1000 };
      });
      const aligned = clipBeatsToWarpAnchors(alignedBeatPairs);
      c.warped = true;
      c.warpAnchors = aligned;
      if (HX.commit && HX.opHandlers && HX.opHandlers.regionWarp) {
        HX.commit('Align ' + aligned.length + ' transients (' + trState.grid + ' · ' + trState.strength + '%)', [{ trackId: t.id, param: 'regionWarp', key: c.id, before, after: aligned }]);
      }
      drawClipDetail(cv, t, c);
      HX.toast && HX.toast('Aligned ' + aligned.length + ' transients (' + trState.grid + ' @ ' + trState.strength + '%)', 2400);
    };
    const transPane = h('div.clip-pane.clip-pane-trans' + (clipSideTab === 'trans' ? '.on' : ''), null,
      h('div.clip-box', null,
        h('div.clip-box-row', null, h('span.clip-lbl', null, 'Sens'), trSensInp, trSensVal),
        h('div.clip-box-row.clip-quick-row', null,
          h('button.btn.sm.primary', {
            type: 'button',
            'data-info': 'Detect audio transients via Engine 0.6.0 region_detect_transients (or peaks fallback)',
            onclick: () => {
              detectTransientsAsync(trState.sens / 100).then((pts) => {
                c.transients = pts;
                trCountEl.textContent = c.transients.length + ' detected';
                drawClipDetail(cv, t, c);
              });
            },
          }, 'Detect'),
          h('button.btn.sm', { type: 'button', 'data-info': 'Convert detected transients into editable Warp Markers (seconds)', onclick: () => { mapTransientsToWarp(); } }, 'Map → Warp'),
          h('button.btn.sm', { type: 'button', 'data-info': 'Clear transient markers on this clip', onclick: () => { c.transients = []; trCountEl.textContent = '0 detected'; drawClipDetail(cv, t, c); } }, 'Clear'),
          trCountEl)),
      h('div.clip-box', null,
        h('div.clip-box-row', null, h('span.clip-lbl', null, 'Align To'), trGridSel),
        h('div.clip-box-row', null, h('span.clip-lbl', null, 'Strength'), trStrInp, trStrVal),
        h('div.clip-box-row.clip-quick-row', null,
          h('button.btn.sm.ai', { type: 'button', 'data-info': 'Align mapped transient warp markers to the selected grid or vocal stack mean', onclick: () => { alignMappedTransients(); } }, 'Align Transients'),
          HX.sliceMidi ? h('button.btn.sm', { type: 'button', 'data-info': 'Slice detected transients into a new MIDI track with Simpler', onclick: () => HX.sliceMidi.sliceClip(t, c, 'transients') }, 'Slice → MIDI') : null)));

    /* ── Per-Clip Pitch & Vocal Tuning tab (wired to Engine 0.6.0 region_set_pitch / region_set_warp) ── */
    const tuneCfg = (c.tune = c.tune || { mode: 'natural', key: 'A', scale: 'Minor', strength: 35, speedMs: 45, keepScoop: true });
    const tuneModeSel = h('select.clip-sel', { 'aria-label': 'Per-clip tuning mode', onchange: (e) => { tuneCfg.mode = e.target.value; } },
      ...[['off', 'Off'], ['natural', 'Natural / Gentle'], ['chord', 'Chord-Aware'], ['hard', 'Tight / Modern']].map(([v, l]) =>
        h('option', { value: v, selected: tuneCfg.mode === v ? 'selected' : null }, l)));
    const tuneKeySel = h('select.clip-sel', { 'aria-label': 'Clip tuning root note', onchange: (e) => { tuneCfg.key = e.target.value; } },
      ...['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'].map((k) =>
        h('option', { value: k, selected: tuneCfg.key === k ? 'selected' : null }, k)));
    const tuneScaleSel = h('select.clip-sel', { 'aria-label': 'Clip tuning scale', onchange: (e) => { tuneCfg.scale = e.target.value; } },
      ...['Major', 'Minor', 'Chromatic', 'Session'].map((sc) =>
        h('option', { value: sc, selected: tuneCfg.scale === sc ? 'selected' : null }, sc)));
    const tuneStrVal = h('span.clip-ro', null, tuneCfg.strength + '%');
    const tuneStrInp = h('input.clip-gain-slider', {
      type: 'range', min: '0', max: '100', step: '5', value: String(tuneCfg.strength),
      'aria-label': 'Clip tuning strength',
      oninput: (e) => { tuneCfg.strength = parseInt(e.target.value, 10) || 0; tuneStrVal.textContent = tuneCfg.strength + '%'; },
    });
    const tuneSpdVal = h('span.clip-ro', null, tuneCfg.speedMs + 'ms');
    const tuneSpdInp = h('input.clip-gain-slider', {
      type: 'range', min: '5', max: '120', step: '5', value: String(tuneCfg.speedMs),
      'aria-label': 'Clip retune speed (ms)',
      oninput: (e) => { tuneCfg.speedMs = parseInt(e.target.value, 10) || 45; tuneSpdVal.textContent = tuneCfg.speedMs + 'ms'; },
    });
    const tuneScoopBtn = h('button.btn.sm' + (tuneCfg.keepScoop ? '.on' : ''), {
      type: 'button', 'aria-pressed': String(!!tuneCfg.keepScoop),
      'data-info': 'Preserve natural vocal pitch scoops & vibrato (only tune held note centers)',
      onclick: () => { tuneCfg.keepScoop = !tuneCfg.keepScoop; tuneScoopBtn.classList.toggle('on', tuneCfg.keepScoop); tuneScoopBtn.setAttribute('aria-pressed', String(tuneCfg.keepScoop)); },
    }, 'Keep Scoop');
    const applyClipTune = async () => {
      const curPitch = typeof c.pitch === 'number' ? c.pitch : 0;
      const curDetune = typeof c.detune === 'number' ? c.detune : 0;
      const targetPitch = tuneCfg.mode === 'off' ? 0 : curPitch;
      const targetDetune = tuneCfg.mode === 'off' ? 0 : curDetune;
      if (HX.mcp && HX.mcp.connected && c.real) {
        if (HX.mcp.has && HX.mcp.has('region_set_pitch')) {
          try {
            await HX.mcp.call('region_set_pitch', {
              track_id: String(t.id),
              region_id: String(c.id),
              semitones: targetPitch,
              cents: targetDetune,
            });
            c.pitch = targetPitch;
            c.detune = targetDetune;
            HX.toast && HX.toast('Applied ' + tuneCfg.mode + ' clip pitch/tune (' + tuneCfg.key + ' ' + tuneCfg.scale + ') to "' + c.name + '"', 2600);
            render();
            return;
          } catch (err) {
            HX.log && HX.log('err', 'region_set_pitch · ' + ((err && err.message) || err));
            HX.toast && HX.toast('Clip tune failed: ' + ((err && err.message) || err), 3400);
            return;
          }
        }
        if (HX.mcp.has && HX.mcp.has('region_set_warp')) {
          HX.commit('Clip tune ' + c.name + ' (' + tuneCfg.key + ' ' + tuneCfg.scale + ')', [
            { trackId: t.id, param: 'clipPitch', key: c.id, before: curPitch, after: targetPitch },
            { trackId: t.id, param: 'clipDetune', key: c.id, before: curDetune, after: targetDetune },
          ]);
          HX.toast && HX.toast('Applied pitch warp (' + targetPitch + ' st / ' + targetDetune + ' ct) to "' + c.name + '"', 2600);
          return;
        }
        HX.toast && HX.toast('Per-clip pitch tuning requires Engine 0.6.0+', 3400);
        return;
      }
      HX.commit('Clip tune ' + c.name + ' (' + tuneCfg.mode + ' · ' + tuneCfg.key + ' ' + tuneCfg.scale + ')', [
        { trackId: t.id, param: 'clipPitch', key: c.id, before: curPitch, after: targetPitch },
        { trackId: t.id, param: 'clipDetune', key: c.id, before: curDetune, after: targetDetune },
      ]);
      HX.toast && HX.toast('Applied ' + tuneCfg.mode + ' tune (' + tuneCfg.key + ' ' + tuneCfg.scale + ' · ' + tuneCfg.strength + '%) to clip "' + c.name + '"', 2600);
    };
    const tunePane = h('div.clip-pane.clip-pane-tune' + (clipSideTab === 'tune' ? '.on' : ''), null,
      h('div.clip-box', null,
        h('div.clip-box-row', null, h('span.clip-lbl', null, 'Mode'), tuneModeSel),
        h('div.clip-box-row', null, h('span.clip-lbl', null, 'Key'), tuneKeySel, tuneScaleSel),
        h('div.clip-box-row', null, h('span.clip-lbl', null, 'Pull'), tuneStrInp, tuneStrVal),
        h('div.clip-box-row', null, h('span.clip-lbl', null, 'Speed'), tuneSpdInp, tuneSpdVal),
        h('div.clip-box-row.clip-quick-row', null,
          tuneScoopBtn,
          h('button.btn.sm.ai#clipTuneApplyBtn', {
            type: 'button',
            'data-info': 'Apply clip pitch/tuning to this clip via Engine 0.6.0 region_set_pitch (rest of track stays untouched)',
            onclick: () => { applyClipTune(); },
          }, 'Apply to Clip'))));

    const fxPane = h('div.clip-pane.clip-pane-fx' + (clipSideTab === 'fx' ? '.on' : ''));
    let fxSec = null;
    if (fxAllowed) {
      fxSec = h('div.clip-fx', { 'aria-label': 'Clip effects' },
        h('div.clip-fx-head', null,
          h('b', null, 'Effects on this clip only'),
          h('small', null, 'Use for one phrase or one take; the rest of the track is untouched.')),
        h('div.clip-fx-list', null,
          ...fxList.map((fx) => {
            const card = h('div.dev' + (fx.on ? '' : '.off'), { 'data-rfx-id': fx.id, 'data-cat': deviceCategory(fx) },
              h('div.dev-h', null,
                h('button.dev-on' + (fx.on ? '.on' : ''), {
                  'aria-label': (fx.on ? 'Bypass ' : 'Enable ') + fx.name,
                  onclick: () => HX.regionFx.setEnabled(t, c, fx, !fx.on),
                }),
                h('span.dev-n', null, fx.name),
                h('button.dev-x', {
                  'aria-label': 'Remove ' + fx.name,
                  onclick: () => HX.regionFx.remove(t, c, fx),
                }, '×')),
              h('div.dev-b', null,
                ...(fx.params || []).map((p, pi) => {
                  const pv = h('span.pv', null, p.v.toFixed(1) + (p.unit ? ' ' + p.unit : ''));
                  const inp = h('input', {
                    type: 'range', min: p.min, max: p.max, step: (p.max - p.min) / 100 || 0.1, value: p.v,
                    'aria-label': fx.name + ' ' + p.n,
                    oninput: (e) => { pv.textContent = parseFloat(e.target.value).toFixed(1) + (p.unit ? ' ' + p.unit : ''); },
                    onchange: (e) => HX.regionFx.setParam(t, c, fx, pi, parseFloat(e.target.value)),
                  });
                  return h('div.param', null, h('span.pn', null, p.n), inp, pv);
                })));
            return card;
          })),
        (() => {
          const btn = h('button.dev-add.live.clip-fx-add', {
            onclick: () => picker(t, btn, (p) => {
              HX._focusClipFxAfterAdd = true;
              clipSideTab = 'fx';
              HX.regionFx.add(t, c, p);
            }),
            'data-info': 'Add an effect to this clip only',
          }, '+ Add effect');
          return btn;
        })());
      fxPane.append(fxSec);
    }

    const tabBtns = [];
    const switchSideTab = (id) => {
      clipSideTab = id;
      samplePane.classList.toggle('on', id === 'sample');
      transPane.classList.toggle('on', id === 'trans');
      tunePane.classList.toggle('on', id === 'tune');
      envPane.classList.toggle('on', id === 'env');
      fxPane.classList.toggle('on', id === 'fx');
      tabBtns.forEach((b) => {
        const on = b.dataset.ctab === id;
        b.classList.toggle('on', on);
        if (b.setAttribute) b.setAttribute('aria-selected', String(on));
      });
    };
    const mkSideTab = (id, label, info) => {
      const ico = makeClipTabIcon(id);
      const b = h('button.clip-stab' + (clipSideTab === id ? '.on' : ''), {
        type: 'button', role: 'tab', 'data-ctab': id, 'aria-selected': String(clipSideTab === id),
        'data-info': info, onclick: () => switchSideTab(id),
      }, ico, label);
      tabBtns.push(b);
      return b;
    };
    const sideTabs = h('div.clip-side-tabs', { role: 'tablist', 'aria-label': 'Clip inspector tabs' },
      mkSideTab('sample', 'Audio', 'Clip gain, transpose, loop, fades & warp settings'),
      c.kind === 'audio' ? mkSideTab('trans', 'Trans', 'Detect transients, map to warp markers & align to grid or vocal stack') : null,
      c.kind === 'audio' ? mkSideTab('tune', 'Tune', 'Per-clip pitch & vocal tuning (applies to this clip only)') : null,
      mkSideTab('env', 'Env', 'The volume of this clip over time, drawn as a line'),
      fxAllowed ? mkSideTab('fx', 'FX' + (fxList.length ? ' (' + fxList.length + ')' : ''), 'Audio effects applied to this clip only') : null);

    const sideCol = h('div.clip-side', null, clipHdr, sideTabs, h('div.clip-panes', null, samplePane, transPane, tunePane, envPane, fxAllowed ? fxPane : null));

    const wrap = h('div.clipd', null,
      sideCol,
      cv,
      HX.batchd && c.kind === 'midi' ? HX.batchd.midiRoll(t, c) : null);
    chain.append(wrap);
    /* the envelope first (it puts the canvas in its own column), then the warp strip on top of the canvas */
    if (HX.envelope && c.kind !== 'midi') HX.envelope.mount(wrap, cv, t, c, () => drawClipDetail(cv, t, c));
    if (HX.warp) HX.warp.mountClip(wrap, cv, t, c);
    const redraw = () => drawClipDetail(cv, t, c);
    chain._redrawClip = redraw;
    requestAnimationFrame(redraw);
    HX._clipGainEl = gain;
    if (HX._focusClipFxAfterAdd && fxSec) {
      HX._focusClipFxAfterAdd = false;
      switchSideTab('fx');
      const cards = fxSec.querySelectorAll('.clip-fx-list .dev .dev-on');
      const target = (cards && cards.length ? cards[cards.length - 1] : fxSec.querySelector('.clip-fx-add'));
      if (target && target.focus) target.focus();
    }
  }
  function drawClipDetail(cv, t, c) {
    if (!cv || !cv.isConnected) return;
    cv.style.width = '';
    cv.style.height = '';
    const w = Math.max(160, Math.round(cv.clientWidth || 400)), hh = Math.max(84, Math.round(cv.clientHeight || 150));
    const ctx = HX.fitCanvas(cv, w, hh);
    cv.style.width = '';
    cv.style.height = '';
    const rulerH = 20;
    const waveTop = rulerH;
    const waveH = Math.max(40, hh - rulerH);
    const mid = waveTop + waveH / 2;

    /* Background */
    ctx.fillStyle = HX.css('--bg0'); ctx.fillRect(0, 0, w, hh);
    /* Ableton-style top beat ruler */
    ctx.fillStyle = HX.css('--bg2'); ctx.fillRect(0, 0, w, rulerH);
    ctx.fillStyle = HX.css('--line2'); ctx.fillRect(0, rulerH - 1, w, 1);

    /* Loop brace highlight on the ruler when Loop is enabled */
    const totalBeats = Math.max(0.25, c.len || 4);
    if (c.loop) {
      const ls = HX.clamp(typeof c.loopStart === 'number' ? c.loopStart : 0, 0, totalBeats);
      const ll = HX.clamp(typeof c.loopLen === 'number' && c.loopLen > 0 ? c.loopLen : totalBeats - ls, 0.25, totalBeats - ls);
      const lx0 = Math.round((ls / totalBeats) * w);
      const lw = Math.max(6, Math.round((ll / totalBeats) * w));
      ctx.fillStyle = HX.css('--acc');
      ctx.globalAlpha = 0.25;
      ctx.fillRect(lx0, 2, lw, 6);
      ctx.globalAlpha = 0.9;
      ctx.fillRect(lx0, 2, lw, 2);
      ctx.fillRect(lx0, 2, 3, 7);
      ctx.fillRect(lx0 + lw - 3, 2, 3, 7);
      ctx.globalAlpha = 1;
    }

    /* Bar & beat grid lines + bar numbers */
    const beatPx = w / totalBeats;
    const barStep = beatPx * 4 < 34 ? 2 : 1;
    ctx.font = '600 10px ' + HX.css('--mono');
    for (let b = 0; b <= totalBeats; b++) {
      const x = Math.round((b / totalBeats) * w) + 0.5;
      const isBar = (b % 4) === 0;
      if (!isBar && beatPx < 14) continue;
      ctx.fillStyle = isBar ? HX.css('--line2') : HX.css('--grid2');
      ctx.fillRect(x, isBar ? 0 : rulerH, 1, isBar ? hh : waveH);
      if (isBar && ((b / 4) % barStep === 0)) {
        ctx.fillStyle = HX.css('--tx2');
        ctx.fillText(String(Math.floor(b / 4) + 1) + '.1', x + 3, rulerH - 5);
      }
    }

    /* Center 0 dB & ±6 dB guide rails */
    ctx.fillStyle = HX.css('--line');
    ctx.fillRect(0, Math.round(mid), w, 1);
    ctx.fillStyle = HX.css('--grid1');
    ctx.fillRect(0, Math.round(waveTop + waveH * 0.25), w, 1);
    ctx.fillRect(0, Math.round(waveTop + waveH * 0.75), w, 1);

    /* MIDI or Audio Waveform */
    ctx.fillStyle = t.color;
    if (c.kind === 'midi') {
      let lo = 127, hi = 0; c.notes.forEach((n) => { lo = Math.min(lo, n.pitch); hi = Math.max(hi, n.pitch); });
      const span = hi - lo + 3;
      c.notes.forEach((n) => { ctx.globalAlpha = 0.55 + n.vel / 254; ctx.fillRect((n.t / totalBeats) * w, waveTop + ((hi + 1 - n.pitch) / span) * waveH + 2, Math.max(2, (n.len / totalBeats) * w - 1), Math.max(2, waveH / span - 1)); });
      ctx.globalAlpha = 1; return;
    }
    const P = c.peaks || [];
    const g = HX.dbToGain(c.gainDb || 0);
    const maxAmp = Math.max(8, waveH / 2 - 4);
    if (P.length) {
      for (let x = 0; x < w; x++) {
        const u = c.reversed ? (1 - x / w) : (x / w);
        const u2 = c.reversed ? (1 - (x + 1) / w) : ((x + 1) / w);
        const loU = Math.min(u, u2), hiU = Math.max(u, u2);
        const i0 = Math.max(0, Math.floor(loU * P.length));
        const i1 = Math.min(P.length, Math.max(i0 + 1, Math.floor(hiU * P.length)));
        let m = 0, s = 0, n = 0;
        for (let i = i0; i < i1; i++) { m = Math.max(m, P[i]); s += P[i] * P[i]; n++; }
        const pk = Math.min(1, m * g) * maxAmp;
        const rms = Math.min(1, Math.sqrt(s / Math.max(1, n)) * 0.72 * g) * maxAmp;
        ctx.globalAlpha = c.muted ? 0.2 : 0.42;
        ctx.fillRect(x, mid - pk, 1, pk * 2);
        ctx.globalAlpha = c.muted ? 0.35 : 0.94;
        ctx.fillRect(x, mid - rms, 1, rms * 2);
      }
      ctx.globalAlpha = 1;
    }

    /* Ableton-style Fade-In & Fade-Out shaded curves on the waveform */
    const fin = Math.max(0, c.fadeIn || 0);
    const fout = Math.max(0, c.fadeOut || 0);
    if (fin > 0.001) {
      const fx = Math.min(w, (fin / totalBeats) * w);
      ctx.fillStyle = 'rgba(0,0,0,0.42)';
      ctx.beginPath(); ctx.moveTo(0, waveTop); ctx.lineTo(fx, waveTop); ctx.quadraticCurveTo(fx * 0.35, waveTop, 0, waveTop + waveH); ctx.closePath(); ctx.fill();
      ctx.strokeStyle = HX.css('--acc'); ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(0, waveTop + waveH); ctx.quadraticCurveTo(fx * 0.35, waveTop, fx, waveTop); ctx.stroke();
    }
    if (fout > 0.001) {
      const fw = Math.min(w, (fout / totalBeats) * w), fx0 = w - fw;
      ctx.fillStyle = 'rgba(0,0,0,0.42)';
      ctx.beginPath(); ctx.moveTo(w, waveTop); ctx.lineTo(fx0, waveTop); ctx.quadraticCurveTo(fx0 + fw * 0.65, waveTop, w, waveTop + waveH); ctx.closePath(); ctx.fill();
      ctx.strokeStyle = HX.css('--acc'); ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(fx0, waveTop); ctx.quadraticCurveTo(fx0 + fw * 0.65, waveTop, w, waveTop + waveH); ctx.stroke();
    }

    /* Ableton-style detected transient markers (triangles under ruler + faint onset guides) */
    if (Array.isArray(c.transients) && c.transients.length) {
      c.transients.forEach((tb) => {
        const tx = Math.round((tb / totalBeats) * w) + 0.5;
        if (tx < 0 || tx > w) return;
        ctx.fillStyle = 'rgba(242, 201, 76, 0.22)';
        ctx.fillRect(tx, waveTop, 1, waveH);
        ctx.fillStyle = '#f2c94c';
        ctx.beginPath();
        ctx.moveTo(tx - 3.5, waveTop);
        ctx.lineTo(tx + 3.5, waveTop);
        ctx.lineTo(tx, waveTop + 6);
        ctx.closePath();
        ctx.fill();
      });
    }

    /* Clip Gain Envelope overlay */
    if (HX.envelope) HX.envelope.draw(ctx, w, hh, t, c);

    /* Playhead inside clip when transport is over this clip */
    const pos = HX.pos ? HX.pos() : -1;
    if (pos >= c.start && pos <= c.start + totalBeats) {
      const px = Math.round(((pos - c.start) / totalBeats) * w) + 0.5;
      ctx.fillStyle = HX.css('--acc');
      ctx.fillRect(px, 0, 1.5, hh);
    }
  }

  let pendingRenderWhileDrag = false;
  let paramVizRaf = 0;
  const dirtyVizDevices = new Set();
  function scheduleParamVizFlush() {
    if (paramVizRaf || typeof requestAnimationFrame !== 'function') return;
    paramVizRaf = requestAnimationFrame(() => {
      paramVizRaf = 0;
      const list = Array.from(dirtyVizDevices);
      dirtyVizDevices.clear();
      for (const el of list) {
        if (!el || !el.isConnected) continue;
        if (el._stockVis && el._stockVis.sync) el._stockVis.sync();
        if (el._viz) {
          drawViz(el._viz.cv, el._viz.d, el._viz.t);
          scheduleResponseFetch(el._viz.t, el._viz.d, el._viz.cv);
        }
      }
    });
  }
  function findDeviceCard(di) {
    if (!chain) return null;
    if (chain.querySelector) {
      try {
        const hit = chain.querySelector('.dev[data-di="' + di + '"]');
        if (hit) return hit;
      } catch (_) {}
    }
    if (chain.querySelectorAll) {
      try {
        const cards = chain.querySelectorAll('.dev');
        for (let i = 0; i < cards.length; i++) {
          const c = cards[i];
          const attr = c.getAttribute ? c.getAttribute('data-di') : (c.dataset && c.dataset.di);
          if (String(attr) === String(di)) return c;
        }
      } catch (_) {}
    }
    return (chain.children && chain.children[di]) || null;
  }
  if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('pointerup', () => {
      if (pendingRenderWhileDrag && !HX.dragging) {
        pendingRenderWhileDrag = false;
        render();
      }
    });
  }

  HX.on('select', render);
  /* the clip inspector follows its clip: waveform when its peaks arrive, start / length / fades after a move, trim or fade, and after a re-read */
  HX.on('peaks', (id) => { if (S.ui.bottom === 'clip' && id === S.ui.clipId) render(); });
  HX.on('regions', () => { if (S.ui.bottom === 'clip' && !HX.dragging) render(); });
  HX.on('bottom', render);
  HX.on('view', () => { if (devicesDirty && isDevicesVisible()) render(); });
  HX.flushDevicesIfVisible = () => { if (devicesDirty && isDevicesVisible()) render(); };
  HX.on('devices', () => { if (HX.dragging) { pendingRenderWhileDrag = true; return; } render(); });
  HX.on('browser', render); // the engine's plug-in list arrived: the + tile can add
  HX.on('session', () => {
    const list = HX.allTracks ? HX.allTracks() : ((S && S.session && S.session.tracks) || []);
    list.forEach((tr) => (tr && tr.devices ? tr.devices : []).forEach((dv) => {
      if (dv) { dv._scLoaded = false; dv._scLoading = false; }
    }));
    render();
  });
  HX.on('theme', render);
  HX.on('preview', render);
  HX.on('param', (op) => {
    if (S.ui.bottom === 'clip' && /^(regionMove|regionTrim|regionFades|regionMute|regionLoop|regionReverse|clipPitch|clipDetune|clipStart)$/.test(op.param) && op.key === S.ui.clipId && !HX.dragging) return render();
    if (op.trackId !== S.ui.trackId) return;
    if (op.param === 'devParam') {
      syncKnobRef(op.key[0], op.key[1]);
      const el = findDeviceCard(op.key[0]);
      if (el) {
        if (typeof requestAnimationFrame === 'function') {
          dirtyVizDevices.add(el);
          scheduleParamVizFlush();
        } else {
          if (el._stockVis && el._stockVis.sync) el._stockVis.sync();
          if (el._viz) { drawViz(el._viz.cv, el._viz.d, el._viz.t); scheduleResponseFetch(el._viz.t, el._viz.d, el._viz.cv); }
        }
      }
    } else if (op.param === 'devOn') {
      const el = findDeviceCard(op.key);
      const t = HX.track(op.trackId);
      const d = t && t.devices && t.devices[op.key];
      if (el && d) {
        el.classList.toggle('off', !d.on);
        const led = el.querySelector && el.querySelector('.led');
        if (led && led.setAttribute) led.setAttribute('aria-pressed', String(!!d.on));
        const act = el.querySelector && el.querySelector('.dev-act');
        if (act) act.textContent = d.on ? 'Active' : 'Bypassed';
        dirtyVizDevices.add(el);
        scheduleParamVizFlush();
      } else if (!HX.dragging) {
        render();
      }
    } else if (op.param === 'devSidechain') {
      const t = HX.track && HX.track(op.trackId);
      const d = t && t.devices && t.devices[op.key];
      syncDeviceSidechainRow(op.key, d);
    }
    else if (op.param === 'clipGain' && S.ui.bottom === 'clip' && HX._clipGainEl) {
      const f = HX.findClip(op.key); if (f) { HX._clipGainEl.textContent = HX.fmtDb(f.clip.gainDb, true) + ' dB'; drawClipDetail(chain.querySelector('canvas'), f.track, f.clip); }
    } else if ((op.param === 'regionWarp' || op.param === 'regionClearWarp') && S.ui.bottom === 'clip' && op.key === S.ui.clipId) {
      render();   /* an undo or redo of a warp edit (with no engine nothing else redraws the handles) */
    } else if (op.param === 'regionEnvelope' && S.ui.bottom === 'clip' && op.key === S.ui.clipId) {
      const f = HX.findClip(op.key); if (f) drawClipDetail(chain.querySelector('canvas'), f.track, f.clip);   /* an undo or redo of the gain envelope */
    } else if (op.param === 'clipEnvelope' && S.ui.bottom === 'clip' && op.key === S.ui.clipId) {
      render();
    }
  });
  if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('resize', () => { clearTimeout(render._t); render._t = setTimeout(() => { if (!HX.dragging) render(); }, 120); });
  }
})();
