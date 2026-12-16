/* HypnoMix Studio · Guitar Pedalboard-Style 960x160 Push 3 LCD Renderer (window.HX.pushPedalboard)
 *
 * Renders pixel-crisp 960x160 stompbox & context-aware Push 3 LCD screens on HTML5 Canvas
 * with 1:1 parity against Python push_pedalboard.py:
 *   - 9 Anodized Stompbox Colorways + category-aware mini visualizers
 *   - Per-Device Close-Up Full-Editor / Full-Knob View (EQ parametric curve, Dynamics knee +
 *     scrolling GR trace, Drive tanh waveshaper + H1..H8 harmonics, Reverb/Delay impulse decay
 *     + stereo tap grid, Entrancer/Modular/Synth dual-trace P31 CRT + filter resonance plot)
 *   - Translucent anodized-black Push 3 Hardware Options Menu Overlay (8 live encoder tiles)
 *   - Full-Spectrum 960x160 Rainbow Audio Visualizer (spectrum, spiral, plasma, vu, ripple)
 *   - Upgraded Hardware Looper (Input 1/2/Stereo/Synth badge, REC->PLAY/OVDB badge, radial
 *     waveforms, and crimson Hold-to-Delete countdown ring + HOLD CLR warning)
 *   - Vivid audio-reactive mini visualizers filling open pockets across every mode
 *   - Built-in BGR565 pixel packer for streaming exact 960x160 frames to Push 3 USB
 * Strict CSP safe: pure Canvas 2D primitives only, zero DOM HTML injection, zero dynamic code.
 */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});
  const W = 960;
  const H = 160;
  const COL_W = 120;

  const P31_BG = '#050d08';
  const P31_GRID = '#1a5c32';
  const P31_CORE = '#4dff88';
  const P31_HOT = '#a8ffc4';

  const VISUALIZER_STYLES = ['spectrum', 'spiral', 'plasma', 'vu', 'ripple'];
  const OPTION_KEYS = ['view', 'bypass', 'preset', 'parallel', 'dry_wet', 'strip', 'loop_in', 'ext_knobs'];

  const STOMPBOX_THEMES = {
    sat: {
      key: 'sat',
      label: 'DRIVE / SATURATOR',
      top: '#7e1a24',
      mid: '#5a121a',
      bottom: '#32090e',
      accent: '#ff5c5c',
      led: '#ff444c',
      knobRing: '#ff7660',
      knobCap: '#221416',
      visualizer: 'sat',
    },
    eq: {
      key: 'eq',
      label: 'EQUALIZER / FILTER',
      top: '#163a72',
      mid: '#0f2852',
      bottom: '#081632',
      accent: '#58b6ff',
      led: '#4ac6ff',
      knobRing: '#60c0ff',
      knobCap: '#121b28',
      visualizer: 'eq',
    },
    dynamics: {
      key: 'dynamics',
      label: 'COMPRESSOR / DYNAMICS',
      top: '#322b24',
      mid: '#231e19',
      bottom: '#151210',
      accent: '#f4a82e',
      led: '#ffb030',
      knobRing: '#f8b038',
      knobCap: '#1e1a16',
      visualizer: 'gr',
    },
    mod: {
      key: 'mod',
      label: 'DELAY / MODULATION',
      top: '#105258',
      mid: '#0b3a3e',
      bottom: '#062226',
      accent: '#40e8e0',
      led: '#38f0e4',
      knobRing: '#48e4dc',
      knobCap: '#112224',
      visualizer: 'space',
    },
    reverb: {
      key: 'reverb',
      label: 'REVERB / SPACE',
      top: '#12563a',
      mid: '#0c3d29',
      bottom: '#062317',
      accent: '#48ec98',
      led: '#44f494',
      knobRing: '#54ec9c',
      knobCap: '#10221a',
      visualizer: 'space',
    },
    entrancer: {
      key: 'entrancer',
      label: 'THE ENTRANCER',
      top: '#624816',
      mid: '#44320f',
      bottom: '#261b08',
      accent: '#fcce58',
      led: '#ffd452',
      knobRing: '#fccc56',
      knobCap: '#211a0e',
      visualizer: 'crt',
    },
    modular: {
      key: 'modular',
      label: 'MODULAR RACK',
      top: '#2c3440',
      mid: '#1f252f',
      bottom: '#13171e',
      accent: '#4dff88',
      led: '#4dff88',
      knobRing: '#6af69e',
      knobCap: '#181c22',
      visualizer: 'crt',
    },
    inst: {
      key: 'inst',
      label: 'INSTRUMENT / SYNTH',
      top: '#402266',
      mid: '#2c1748',
      bottom: '#190d2a',
      accent: '#bc84ff',
      led: '#b880ff',
      knobRing: '#c08aff',
      knobCap: '#1c1428',
      visualizer: 'crt',
    },
    midifx: {
      key: 'midifx',
      label: 'MIDI FX',
      top: '#282e62',
      mid: '#1c2046',
      bottom: '#10132b',
      accent: '#8498ff',
      led: '#8094ff',
      knobRing: '#8ea0ff',
      knobCap: '#15182c',
      visualizer: 'crt',
    },
  };

  function clamp(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return n < lo ? lo : n > hi ? hi : n;
  }

  function hsvToRgb(h, s, v) {
    const hh = ((((Number(h) || 0) % 1) + 1) % 1) * 6;
    const ss = clamp(s, 0, 1);
    const vv = clamp(v, 0, 1);
    const c = vv * ss;
    const x = c * (1 - Math.abs((hh % 2) - 1));
    const m = vv - c;
    const sec = Math.floor(hh) % 6;
    let r = 0; let g = 0; let b = 0;
    if (sec === 0) { r = c; g = x; }
    else if (sec === 1) { r = x; g = c; }
    else if (sec === 2) { g = c; b = x; }
    else if (sec === 3) { g = x; b = c; }
    else if (sec === 4) { r = x; b = c; }
    else { r = c; b = x; }
    return [
      Math.max(0, Math.min(255, Math.round((r + m) * 255))),
      Math.max(0, Math.min(255, Math.round((g + m) * 255))),
      Math.max(0, Math.min(255, Math.round((b + m) * 255))),
    ];
  }

  function rgba(rgb, a) {
    if (a == null || a >= 1) return 'rgb(' + rgb[0] + ',' + rgb[1] + ',' + rgb[2] + ')';
    return 'rgba(' + rgb[0] + ',' + rgb[1] + ',' + rgb[2] + ',' + clamp(a, 0, 1).toFixed(3) + ')';
  }

  function hexAlpha(hex, a) {
    const h = String(hex || '#58b6ff').replace('#', '');
    if (h.length !== 6) return 'rgba(88,182,255,' + clamp(a, 0, 1).toFixed(3) + ')';
    const r = parseInt(h.slice(0, 2), 16);
    const g = parseInt(h.slice(2, 4), 16);
    const b = parseInt(h.slice(4, 6), 16);
    return 'rgba(' + r + ',' + g + ',' + b + ',' + clamp(a, 0, 1).toFixed(3) + ')';
  }

  const withAlpha = hexAlpha;

  function classifyCategory(device) {
    if (!device) return 'eq';
    const k = String(device.kind || device.category || '').toLowerCase().trim();
    const n = String(device.name || '').toLowerCase();
    if (STOMPBOX_THEMES[k]) return k;
    if (k === 'dj' || k === 'entrancer') return 'entrancer';
    if (k === 'modular' || k === 'eurorack') return 'modular';
    if (k === 'sat' || k === 'saturator' || k === 'drive' || k === 'distortion') return 'sat';
    if (k === 'reverb' || k === 'space') return 'reverb';
    if (k === 'delay' || k === 'mod' || k === 'chorus' || k === 'flanger' || k === 'phaser') return 'mod';
    if (k === 'comp' || k === 'limiter' || k === 'deess' || k === 'dynamics' || k === 'gate') return 'dynamics';
    if (k === 'eq' || k === 'filter') return 'eq';
    if (k === 'midifx' || k === 'midi_fx') return 'midifx';
    if (k === 'inst' || k === 'instrument' || k === 'synth' || k === 'sampler' || k === 'drum_rack' || device.isInstrument) return 'inst';
    if (n.includes('entrancer')) return 'entrancer';
    if (/\b(seq-?16|vco|vcf|adsr|lfo|crt-?31|modular)\b/.test(n)) return 'modular';
    if (/\b(reverb\w*|hall|plate|shimmer|spring|room|chamber|ambient)\b/.test(n)) return 'reverb';
    if (/\b(delay|echo|chorus|flang\w*|phas\w*|trem\w*|vibr\w*|rotary|turnaround)\b/.test(n)) return 'mod';
    if (/\b(sat\w*|drive|dist\w*|fuzz|overdrive|amp|tape|tube|warm\w*|clipper|crunch)\b/.test(n)) return 'sat';
    if (/\b(comp\w*|limit\w*|gate|expand\w*|de-?ess\w*|dyn\w*|maxim\w*|transient)\b/.test(n)) return 'dynamics';
    if (/\b(eq|equaliz\w*|filter|hpf|lpf|shelf|tilt)\b/.test(n)) return 'eq';
    if (/\b(arp\w*|chord|scale|midi[\s_-]*fx)\b/.test(n)) return 'midifx';
    return 'eq';
  }

  function formatParamValue(p) {
    if (!p) return '—';
    const val = p.v !== undefined ? p.v : p.value;
    const unit = String(p.unit || '').trim();
    if (typeof val === 'boolean') return val ? 'ON' : 'OFF';
    if (typeof val === 'number' && Number.isFinite(val)) {
      let s;
      if (Math.abs(val) >= 100) s = Math.round(val).toString();
      else if (Math.abs(val) >= 10) s = val.toFixed(1);
      else s = val.toFixed(2).replace(/\.?0+$/, '');
      if (s === '-0') s = '0';
      return unit ? s + unit : s;
    }
    return String(val != null ? val : '—').slice(0, 10);
  }

  function paramNorm(p) {
    if (!p) return 0;
    const val = Number(p.v !== undefined ? p.v : p.value);
    const lo = Number(p.min != null ? p.min : 0);
    const hi = Number(p.max != null ? p.max : 1);
    if (!Number.isFinite(val) || !Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) return 0.5;
    return clamp((val - lo) / (hi - lo), 0, 1);
  }

  function findParam(params, keywords, defVal, fallbackIdx, asNorm) {
    const arr = Array.isArray(params) ? params : [];
    for (let i = 0; i < arr.length; i++) {
      const p = arr[i];
      if (!p) continue;
      const nm = (String(p.n || '') + ' ' + String(p.label || '') + ' ' + String(p.name || '') + ' ' + String(p.id || '')).toLowerCase();
      for (let k = 0; k < keywords.length; k++) {
        if (nm.indexOf(keywords[k]) !== -1) {
          if (asNorm) return paramNorm(p);
          const v = Number(p.v !== undefined ? p.v : p.value);
          if (Number.isFinite(v)) return v;
        }
      }
    }
    if (fallbackIdx != null && fallbackIdx >= 0 && fallbackIdx < arr.length && arr[fallbackIdx]) {
      const p = arr[fallbackIdx];
      if (asNorm) return paramNorm(p);
      const v = Number(p.v !== undefined ? p.v : p.value);
      if (Number.isFinite(v)) return v;
    }
    return Number(defVal);
  }

  function extractBands(state, count, gain, speed) {
    const nOut = count || 48;
    const g = gain != null ? Number(gain) : 1.0;
    const sp = speed != null ? Number(speed) : 1.0;
    const vis = (state && state.visualizer) || {};
    const raw = (Array.isArray(vis.bands) && vis.bands.length) ? vis.bands : (state && Array.isArray(state.bands) && state.bands.length ? state.bands : null);
    if (raw) {
      const n = raw.length;
      const out = new Array(nOut);
      for (let i = 0; i < nOut; i++) {
        const pos = nOut > 1 ? (i / (nOut - 1)) * (n - 1) : 0;
        const i0 = Math.floor(pos);
        const i1 = Math.min(n - 1, i0 + 1);
        const frac = pos - i0;
        const v0 = Number.isFinite(Number(raw[i0])) ? Math.max(0, Number(raw[i0])) : 0;
        const v1 = Number.isFinite(Number(raw[i1])) ? Math.max(0, Number(raw[i1])) : 0;
        out[i] = clamp((v0 * (1 - frac) + v1 * frac) * g, 0.02, 1.0);
      }
      return out;
    }

    const phase = Number(vis.phase != null ? vis.phase : ((state && state.phase) || 0)) * Math.max(0.1, sp);
    const scope = state && Array.isArray(state.scope) && state.scope.length >= 4 ? state.scope : null;
    let scopeBoost = 0;
    if (scope) {
      const lim = Math.min(32, scope.length);
      for (let i = 0; i < lim; i++) scopeBoost += Math.abs(Number(scope[i]) || 0);
      scopeBoost /= lim;
    }
    const out = new Array(nOut);
    for (let i = 0; i < nOut; i++) {
      const u = i / Math.max(1, nOut - 1);
      const bass = Math.exp(-u * 4.5) * (0.55 + 0.35 * Math.abs(Math.sin(phase * 2.1 + 0.4)));
      const mid = Math.exp(-Math.pow(u - 0.38, 2) / 0.05) * (0.42 + 0.34 * Math.abs(Math.sin(phase * 1.6 + i * 0.28)));
      const air = Math.exp(-Math.pow(u - 0.78, 2) / 0.06) * (0.28 + 0.32 * Math.abs(Math.cos(phase * 2.7 - i * 0.35)));
      const ripple = 0.14 * (0.5 + 0.5 * Math.sin(phase * 3.1 + i * 0.62));
      out[i] = clamp((bass + mid + air + ripple + scopeBoost * 0.35) * g, 0.05, 0.98);
    }
    return out;
  }

  function resolveActiveDevice(state) {
    const devices = (state && Array.isArray(state.devices)) ? state.devices : [];
    const selIdx = clamp(Number((state && state.selected_device_idx) || 0), 0, Math.max(0, devices.length - 1));
    return (state && state.device) || devices[selIdx] || { name: 'ACE EQ', kind: 'eq', on: true, params: [] };
  }

  function normalizeLooperInput(state, shortMode) {
    const looper = (state && state.looper) || {};
    const pb = (state && state.pedalboard) || {};
    const opts = (state && state.options) || {};
    const raw = String(
      looper.input_source || looper.input || opts.looper_input || pb.loop_input || 'input_1'
    ).toLowerCase().trim();
    if (raw === 'in2' || raw === 'in 2' || raw === 'input2' || raw === 'input_2' || raw === '2' || raw === 'mic2' || raw === 'line2') {
      return { label: 'IN 2', color: '#48ec98' };
    }
    if (raw.includes('1+2') || raw.includes('1-2') || raw.includes('1_2') || raw.includes('12') || raw.includes('stereo') || raw.includes('st ') || raw.includes('st_')) {
      return { label: shortMode ? 'ST 1+2' : 'STEREO 1+2', color: '#fcce58' };
    }
    if (raw.includes('synth') || raw.includes('internal') || raw.includes('daw') || raw.includes('resamp') || raw.includes('bus')) {
      return { label: 'SYNTH', color: '#bc84ff' };
    }
    return { label: 'IN 1', color: '#48d4ff' };
  }

  function normalizeLooperCycle(looper) {
    const lp = looper || {};
    const raw = String(
      lp.cycle_order || lp.cycle_mode || lp.record_mode || lp.after_record || 'rec_play_overdub'
    ).toLowerCase().trim();
    if (raw === 'rec_overdub_play' || raw === 'rec_ovdb' || raw === 'rec->ovdb' || raw === 'rec→ovdb' || raw === 'overdub' || raw.startsWith('rec_ov')) {
      return { label: 'REC→OVDB', color: '#f8a22a' };
    }
    return { label: 'REC→PLAY', color: '#3ae47a' };
  }

  function resolveVisualizerCfg(state) {
    const vis = (state && state.visualizer) || {};
    let style = String(vis.style || 'spectrum').toLowerCase().trim();
    if (VISUALIZER_STYLES.indexOf(style) === -1) style = 'spectrum';
    const rawGain = Number(vis.gain != null ? vis.gain : 1.0);
    const gain = clamp(rawGain > 10 ? rawGain / 100 : rawGain, 0.1, 4.0);
    const rawDecay = Number(vis.decay != null ? vis.decay : 0.72);
    const decay = clamp(rawDecay > 1 ? rawDecay / 100 : rawDecay, 0, 1);
    const rawHue = Number(vis.hue_shift != null ? vis.hue_shift : (vis.hue != null ? vis.hue : 0));
    const hueShift = Math.abs(rawHue) > 1 ? ((((rawHue / 360) % 1) + 1) % 1) : ((((rawHue) % 1) + 1) % 1);
    const rawSat = Number(vis.sat != null ? vis.sat : (vis.saturation != null ? vis.saturation : 0.95));
    const sat = clamp(rawSat > 1 ? rawSat / 100 : rawSat, 0, 1);
    const speed = clamp(Number(vis.speed != null ? vis.speed : 1.0), 0, 5.0);
    const rawBright = Number(vis.bright != null ? vis.bright : (vis.brightness != null ? vis.brightness : (vis.pad_bright != null ? vis.pad_bright : 0.95)));
    const bright = clamp(rawBright > 1 ? rawBright / 100 : rawBright, 0.15, 1);
    const mirror = !!vis.mirror;
    const phase = Number(vis.phase != null ? vis.phase : ((state && state.phase) || 0));
    return { style, gain, decay, hueShift, sat, speed, bright, mirror, phase };
  }

  function resolveOptionsItems(state) {
    const pb = (state && state.pedalboard) || {};
    const opts = (state && state.options) || {};
    const dev = resolveActiveDevice(state);

    const rawView = String(pb.view || opts.view || 'single').toLowerCase().trim();
    let viewVal = 'SINGLE';
    if (rawView === 'closeup' || rawView === 'close-up' || rawView === 'close_up') viewVal = 'CLOSE-UP';
    else if (rawView === 'board') viewVal = 'BOARD';

    const bypassed = pb.bypassed === true || pb.device_enabled === false || opts.device_enabled === false || dev.on === false;
    const bypassVal = bypassed ? 'BYPASSED' : 'ACTIVE';
    const bypassCol = bypassed ? '#ff5c5c' : '#48ec98';

    const presets = Array.isArray(pb.presets) ? pb.presets : null;
    const presetTotal = Math.max(1, Number(pb.preset_count || (presets ? presets.length : 8)));
    const rawPidx = pb.preset_idx != null ? pb.preset_idx : (pb.preset_index != null ? pb.preset_index : (opts.preset_index != null ? opts.preset_index : (pb.preset != null ? pb.preset : 0)));
    let pNum = 1;
    let pName = 'PRESET 1';
    if (typeof rawPidx === 'number' && Number.isFinite(rawPidx)) {
      const idx = Math.floor(rawPidx);
      const isZeroBased = pb.preset_idx != null || pb.preset_index != null || opts.preset_index != null || idx === 0;
      pNum = clamp(isZeroBased ? idx + 1 : idx, 1, presetTotal);
      pName = String(pb.preset_name || (presets && presets[pNum - 1]) || ('PRESET ' + pNum));
    } else {
      pNum = Math.max(1, Number(pb.preset_num || 1));
      pName = String(rawPidx || ('PRESET ' + pNum));
    }

    const parallel = !!(pb.parallel_split != null ? pb.parallel_split : opts.parallel_split);
    const parVal = parallel ? 'A/B SPLIT' : 'SERIES';
    const parShort = parallel ? 'A/B SPL' : 'SERIES';

    let dwPct;
    if (pb.dry_wet_pct != null) dwPct = Math.round(clamp(pb.dry_wet_pct, 0, 100));
    else if (pb.dry_wet != null) {
      const rdw = Number(pb.dry_wet);
      dwPct = Math.round(clamp(rdw <= 1 ? rdw * 100 : rdw, 0, 100));
    } else if (opts.dry_wet != null) {
      const rdw = Number(opts.dry_wet);
      dwPct = Math.round(clamp(rdw <= 1 ? rdw * 100 : rdw, 0, 100));
    } else {
      dwPct = Math.round(clamp(Number(pb.parallel_mix != null ? pb.parallel_mix : 0.5) * 100, 0, 100));
    }

    const ts = (state && state.touch_strip) || {};
    const rawStrip = String(pb.strip_mode || pb.touch_strip_mode || opts.touch_strip_override || ts.override || ts.mode || 'auto').toLowerCase().trim();
    let stripVal = 'AUTO';
    if (rawStrip.includes('filt')) stripVal = 'FILTER';
    else if (rawStrip.includes('xfade') || rawStrip.includes('cross')) stripVal = 'XFADE';
    else if (rawStrip.includes('speed') || rawStrip.includes('tape')) stripVal = 'SPEED';

    const loopIn = normalizeLooperInput(state, true);

    const extObj = (state && state.external && typeof state.external === 'object') ? state.external : {};
    let rawExt = pb.ext_knobs != null
      ? pb.ext_knobs
      : (pb.ext_knobs_mode != null
        ? pb.ext_knobs_mode
        : (opts.external_mode != null
          ? opts.external_mode
          : (extObj.mode != null ? extObj.mode : (state && state.ext_knobs != null ? state.ext_knobs : 'auto'))));
    if (rawExt && typeof rawExt === 'object') rawExt = rawExt.mode || 'auto';
    let extVal = 'AUTO';
    if (rawExt === false) extVal = 'OFF';
    else {
      const se = String(rawExt || 'auto').toLowerCase().trim();
      if (se.includes('learn')) extVal = 'LEARN';
      else if (se === 'off' || se === 'false' || se === '0' || se === 'disabled') extVal = 'OFF';
    }

    return [
      { key: 'view', name: 'VIEW', value: viewVal, short: viewVal, choices: ['SINGLE', 'BOARD', 'CLOSE-UP'], accent: '#58b6ff' },
      { key: 'bypass', name: 'BYPASS', value: bypassVal, short: bypassVal, choices: ['ACTIVE', 'BYPASSED'], accent: bypassCol },
      { key: 'preset', name: 'PRESET', value: '#' + pNum, short: '#' + pNum + '/' + presetTotal, sub: pName.toUpperCase().slice(0, 12), norm: (pNum - 1) / Math.max(1, presetTotal - 1), accent: '#fcce58' },
      { key: 'parallel', name: 'PARALLEL', value: parVal, short: parShort, choices: ['SERIES', 'A/B SPLIT'], accent: '#4dff88' },
      { key: 'dry_wet', name: 'DRY/WET', value: dwPct + '%', short: dwPct + '%', sub: 'DRY ' + (100 - dwPct) + '%', norm: dwPct / 100, accent: '#40e8e0' },
      { key: 'strip', name: 'STRIP', value: stripVal, short: stripVal, choices: ['AUTO', 'FILTER', 'XFADE', 'SPEED'], accent: '#bc84ff' },
      { key: 'loop_in', name: 'LOOP IN', value: loopIn.label, short: loopIn.label, choices: ['IN 1', 'IN 2', 'ST 1+2', 'SYNTH'], accent: loopIn.color },
      { key: 'ext_knobs', name: 'EXT KNOBS', value: extVal, short: extVal, choices: ['AUTO', 'LEARN', 'OFF'], accent: '#ff76b2' },
    ];
  }

  /* ── Drum Pad Sound Editor, Looper Live Source & MPE Synth Resolvers ── */
  const DRUM_EDITOR_PAGE_TITLES = ['1: TONE', '2: DRUM BUSS', '3: MPE & FX'];

  const SYNTH_CATEGORY_THEMES = {
    bass:  { top: '#56163a', mid: '#3b0e28', bottom: '#1e0818', accent: '#ff5c8a', hue: 0.93 },
    lead:  { top: '#124262', mid: '#0c2c44', bottom: '#081a2c', accent: '#48e4ff', hue: 0.54 },
    pad:   { top: '#402266', mid: '#2b1647', bottom: '#180c2c', accent: '#bc84ff', hue: 0.76 },
    keys:  { top: '#563e14', mid: '#3a2a0e', bottom: '#221809', accent: '#fcce58', hue: 0.12 },
    pluck: { top: '#124e38', mid: '#0c3626', bottom: '#082018', accent: '#48ec98', hue: 0.41 },
    arp:   { top: '#144a40', mid: '#0d332c', bottom: '#081e1c', accent: '#48ecb2', hue: 0.45 },
    fx:    { top: '#104852', mid: '#0b323a', bottom: '#081e24', accent: '#40e8e0', hue: 0.49 },
  };

  function deGet(params, de, keys, defVal) {
    for (let i = 0; i < keys.length; i++) {
      if (params && params[keys[i]] != null) return params[keys[i]];
    }
    for (let i = 0; i < keys.length; i++) {
      if (de && de[keys[i]] != null) return de[keys[i]];
    }
    return defVal;
  }

  function pctAndNorm(raw, defPct) {
    const n = Number(raw);
    const v = Number.isFinite(n) ? n : defPct;
    if (v >= 0 && v <= 1) return [clamp(v * 100, 0, 100), clamp(v, 0, 1)];
    return [clamp(v, 0, 100), clamp(v / 100, 0, 1)];
  }

  function hzAndNorm(raw, defHz, loHz, hiHz) {
    const lo = loHz || 80;
    const hi = hiHz || 18000;
    const n = Number(raw);
    const v = Number.isFinite(n) ? n : defHz;
    if (v >= 0 && v <= 1) return [lo * Math.pow(hi / lo, v), clamp(v, 0, 1)];
    const hz = clamp(v, lo, hi);
    return [hz, clamp(Math.log(hz / lo) / Math.log(hi / lo), 0, 1)];
  }

  function fmtHz(hz) {
    return hz >= 1000 ? (hz / 1000).toFixed(1) + 'kHz' : Math.round(hz) + 'Hz';
  }

  function fmtMs(ms) {
    return ms >= 1000 ? (ms / 1000).toFixed(2) + 's' : Math.round(ms) + 'ms';
  }

  function resolveDrumEditorTheme(de) {
    const row = de && de.row;
    const pid = String((de && (de.pad_id || de.pad_label)) || '').toLowerCase();
    if (row === 2 || /(hat|click|shaker|tamb|wood|cowbell|crash|ride)/.test(pid)) {
      return { top: '#104c5e', mid: '#0b3442', bottom: '#071c26', accent: '#40e4ff', hot: '#a8f6ff', cat: 'PERC / HATS' };
    }
    if (row === 1 || /(snare|clap|rim|side|snap)/.test(pid)) {
      return { top: '#5c3612', mid: '#3e240c', bottom: '#221408', accent: '#f8a834', hot: '#ffe094', cat: 'SNARE / CLAP' };
    }
    return { top: '#761622', mid: '#4e0f17', bottom: '#2c090e', accent: '#ff545c', hot: '#ffbab2', cat: 'KICK / SUB' };
  }

  function resolveDrumEditorParams(state) {
    const de = (state && state.drum_editor) || {};
    const params = (de.params && typeof de.params === 'object') ? de.params : {};
    const page = clamp(Math.floor(Number(de.page || 0)), 0, 2);

    const tune = clamp(Number(deGet(params, de, ['tune', 'pitch', 'semitones'], 0)), -24, 24);
    const tuneNorm = (tune + 24) / 48;
    const tuneTxt = Math.abs(tune - Math.round(tune)) > 0.05
      ? ((tune > 0 ? '+' : '') + tune.toFixed(1) + 'st')
      : (Math.round(tune) === 0 ? '0st' : ((tune > 0 ? '+' : '') + Math.round(tune) + 'st'));

    const rawDec = Number(deGet(params, de, ['decay', 'decay_ms', 'length'], 420));
    const decF = Number.isFinite(rawDec) ? rawDec : 420;
    let decayMs;
    if (decF >= 0 && decF <= 1 && params.decay_ms == null) decayMs = 20 + decF * 1480;
    else if (decF <= 4 && params.decay_ms == null) decayMs = decF * 1000;
    else decayMs = clamp(decF, 20, 2500);
    const decayNorm = clamp((decayMs - 20) / 1980, 0, 1);

    const [punchPct, punchN] = pctAndNorm(deGet(params, de, ['punch', 'attack', 'transient'], 68), 68);
    const [filtHz, filtN] = hzAndNorm(deGet(params, de, ['filter_freq', 'filter', 'cutoff', 'freq'], 4200), 4200, 80, 18000);
    const [resPct, resN] = pctAndNorm(deGet(params, de, ['filter_res', 'res', 'reso', 'q'], 28), 28);
    const [drivePct, driveN] = pctAndNorm(deGet(params, de, ['drive', 'sat', 'saturation'], 35), 35);
    const [tonePct, toneN] = pctAndNorm(deGet(params, de, ['tone', 'bright', 'brightness', 'tilt'], 55), 55);
    const [lvlPct, lvlN] = pctAndNorm(deGet(params, de, ['level', 'gain', 'vol', 'volume'], 85), 85);

    const [boomPct, boomN] = pctAndNorm(deGet(params, de, ['boom', 'sub', 'sub_boom'], 38), 38);
    const [dampPct, dampN] = pctAndNorm(deGet(params, de, ['damp', 'damping', 'hf_damp'], 24), 24);
    const [snapPct, snapN] = pctAndNorm(deGet(params, de, ['snap', 'crisp', 'crunch', 'transients'], 52), 52);
    const [penvPct, penvN] = pctAndNorm(deGet(params, de, ['pitch_env', 'p_env', 'penv', 'pitch_drop'], 45), 45);
    const [crushPct, crushN] = pctAndNorm(deGet(params, de, ['crush', 'bitcrush', 'lofi'], 12), 12);
    const [revPct, revN] = pctAndNorm(deGet(params, de, ['reverb', 'rev', 'reverb_send', 'space'], 18), 18);
    const [dlyPct, dlyN] = pctAndNorm(deGet(params, de, ['delay', 'dly', 'delay_send'], 10), 10);
    const rawPan = Number(deGet(params, de, ['pan'], 0));
    const panRaw = Number.isFinite(rawPan) ? rawPan : 0;
    const panF = Math.abs(panRaw) > 1 ? clamp(panRaw / 50, -1, 1) : clamp(panRaw, -1, 1);
    const panN = (panF + 1) * 0.5;
    const panTxt = Math.abs(panF) < 0.03 ? 'C' : (panF > 0 ? ('R' + Math.round(panF * 50)) : ('L' + Math.round(Math.abs(panF) * 50)));

    const rawMx = Number(deGet(params, de, ['mpe_x', 'bend_range', 'pitch_bend'], 12));
    const mxF = Number.isFinite(rawMx) ? rawMx : 12;
    const mxSt = (mxF >= 0 && mxF <= 1) ? Math.round(mxF * 24) : Math.round(clamp(mxF, 0, 24));
    const mxN = (mxF >= 0 && mxF <= 1) ? clamp(mxF, 0, 1) : clamp(mxSt / 24, 0, 1);
    const [myPct, myN] = pctAndNorm(deGet(params, de, ['mpe_y', 'slide_depth', 'slide'], 72), 72);
    const [mzPct, mzN] = pctAndNorm(deGet(params, de, ['mpe_z', 'press_depth', 'pressure', 'buzz'], 65), 65);
    const [velPct, velN] = pctAndNorm(deGet(params, de, ['vel_sens', 'vel', 'velocity'], 80), 80);

    const rawChoke = deGet(params, de, ['choke', 'choke_group'], 'OFF');
    let chokeTxt = 'OFF';
    let chokeN = 0;
    if (typeof rawChoke === 'boolean') {
      chokeTxt = rawChoke ? 'GRP 1' : 'OFF';
      chokeN = rawChoke ? 0.5 : 0;
    } else if (typeof rawChoke === 'number' && Number.isFinite(rawChoke)) {
      const ci = Math.floor(rawChoke);
      chokeTxt = ci <= 0 ? 'OFF' : ('GRP ' + ci);
      chokeN = clamp(ci / 4, 0, 1);
    } else {
      const sc = String(rawChoke || 'OFF').trim().toUpperCase();
      chokeTxt = (!sc || sc === 'NONE' || sc === 'OFF' || sc === '0') ? 'OFF' : sc.slice(0, 6);
      chokeN = chokeTxt === 'OFF' ? 0 : 0.65;
    }
    const [widPct, widN] = pctAndNorm(deGet(params, de, ['width', 'stereo_width', 'stereo'], 50), 50);
    const [mrpPct, mrpN] = pctAndNorm(deGet(params, de, ['morph', 'kit_morph', 'entrancer'], 35), 35);

    const pages = [
      [
        { n: 'TUNE',   val: tuneTxt,                   norm: tuneNorm },
        { n: 'DECAY',  val: fmtMs(decayMs),            norm: decayNorm },
        { n: 'PUNCH',  val: Math.round(punchPct) + '%', norm: punchN },
        { n: 'FILTER', val: fmtHz(filtHz),             norm: filtN },
        { n: 'RES',    val: Math.round(resPct) + '%',  norm: resN },
        { n: 'DRIVE',  val: Math.round(drivePct) + '%', norm: driveN },
        { n: 'TONE',   val: Math.round(tonePct) + '%', norm: toneN },
        { n: 'LEVEL',  val: Math.round(lvlPct) + '%',  norm: lvlN },
      ],
      [
        { n: 'BOOM',   val: Math.round(boomPct) + '%', norm: boomN },
        { n: 'DAMP',   val: Math.round(dampPct) + '%', norm: dampN },
        { n: 'SNAP',   val: Math.round(snapPct) + '%', norm: snapN },
        { n: 'P-ENV',  val: Math.round(penvPct) + '%', norm: penvN },
        { n: 'CRUSH',  val: Math.round(crushPct) + '%', norm: crushN },
        { n: 'REVERB', val: Math.round(revPct) + '%',  norm: revN },
        { n: 'DELAY',  val: Math.round(dlyPct) + '%',  norm: dlyN },
        { n: 'PAN',    val: panTxt,                    norm: panN },
      ],
      [
        { n: 'MPE X',  val: '±' + mxSt + 'st',         norm: mxN },
        { n: 'MPE Y',  val: Math.round(myPct) + '%',   norm: myN },
        { n: 'MPE Z',  val: Math.round(mzPct) + '%',   norm: mzN },
        { n: 'VEL',    val: Math.round(velPct) + '%',  norm: velN },
        { n: 'CHOKE',  val: chokeTxt,                  norm: chokeN },
        { n: 'WIDTH',  val: Math.round(widPct) + '%',  norm: widN },
        { n: 'MORPH',  val: Math.round(mrpPct) + '%',  norm: mrpN },
        { n: 'RESET',  val: 'TAP/HLD',                 norm: 0 },
      ],
    ];
    return {
      page,
      items: pages[page],
      dsp: {
        tune, decayMs, decayN: decayNorm, punchN, filtHz, filtN, resN, driveN, toneN, lvlN,
        boomN, dampN, snapN, penvN, crushN, revN, dlyN, pan: panF, mxN, mxSt, myN, mzN, morphN: mrpN, widthN: widN,
      },
    };
  }

  function resolveLooperLiveSource(state) {
    const looper = (state && state.looper) || {};
    const synth = (state && state.synth) || {};
    const mpe = (state && state.mpe) || {};
    const dr = (state && state.drummer) || {};
    const de = (state && state.drum_editor) || {};
    const opts = (state && state.options) || {};
    const raw = String(
      looper.live_source || looper.active_source || looper.input_source || looper.input || opts.looper_input || 'synth'
    ).toLowerCase().trim();

    if (raw.includes('drum') || raw.includes('kit') || raw.includes('perc')) {
      const kit = String(looper.drum_kit || de.kit || dr.kit || (state && state.drum_kit) || 'Modern Club');
      return { label: 'DRUMS · ' + kit.slice(0, 18), color: '#ff545c' };
    }
    if (raw === 'in1' || raw === 'in 1' || raw === 'input1' || raw === 'input_1' || raw === '1' || raw === 'mic1' || raw === 'line1') {
      return { label: 'IN 1 · LIVE AUDIO', color: '#3ae47a' };
    }
    if (raw === 'in2' || raw === 'in 2' || raw === 'input2' || raw === 'input_2' || raw === '2' || raw === 'mic2' || raw === 'line2') {
      return { label: 'IN 2 · LIVE AUDIO', color: '#f8a834' };
    }
    if (raw.includes('1+2') || raw.includes('1-2') || raw.includes('1_2') || raw.includes('12') || raw.includes('stereo') || raw.includes('st ') || raw.includes('st_')) {
      return { label: 'ST 1+2 · STEREO IN', color: '#40e8e0' };
    }
    if (raw === 'all' || raw === 'daw_bus' || raw === 'master') {
      return { label: 'ALL · DAW MIX BUS', color: '#58b6ff' };
    }
    const patch = String(synth.patch_name || synth.patch || synth.preset || looper.synth_patch || 'Sub 808 Glide');
    const root = String(synth.scale_root || mpe.scale_root || 'A');
    const scale = String(synth.scale_name || mpe.scale_name || 'Minor').slice(0, 3);
    return { label: 'SYNTH · ' + patch.slice(0, 15) + ' [' + root + ' ' + scale + ']', color: '#bc84ff' };
  }

  function resolveLooperSlotBadge(slot, looper) {
    const raw = String((slot && (slot.source || slot.input_source)) || (looper && looper.input_source) || 'synth').toLowerCase().trim();
    if (raw.includes('drum') || raw.includes('kit') || raw.includes('drm')) return { label: 'DRM', color: '#ff545c' };
    if (raw === 'in1' || raw === 'in 1' || raw === 'input1' || raw === 'input_1' || raw === '1') return { label: 'IN1', color: '#3ae47a' };
    if (raw === 'in2' || raw === 'in 2' || raw === 'input2' || raw === 'input_2' || raw === '2') return { label: 'IN2', color: '#f8a834' };
    if (raw.includes('1+2') || raw.includes('1-2') || raw.includes('1_2') || raw.includes('12') || raw.includes('stereo') || raw.includes('st')) return { label: 'ST', color: '#40e8e0' };
    if (raw === 'all' || raw === 'daw_bus' || raw === 'master' || raw === 'bus') return { label: 'ALL', color: '#58b6ff' };
    return { label: 'SYN', color: '#bc84ff' };
  }

  function resolveSynthCategoryStyle(synth) {
    const raw = String((synth && (synth.category || synth.cat)) || 'bass').trim();
    const low = raw.toLowerCase();
    const keys = Object.keys(SYNTH_CATEGORY_THEMES);
    for (let i = 0; i < keys.length; i++) {
      if (low.includes(keys[i])) return { label: raw.toUpperCase().slice(0, 10), theme: SYNTH_CATEGORY_THEMES[keys[i]] };
    }
    return { label: (raw.toUpperCase().slice(0, 10) || 'SYNTH'), theme: SYNTH_CATEGORY_THEMES.pad };
  }

  function resolveMpeSynthParams(state) {
    const synth = (state && state.synth) || {};
    const mp = (state && state.mpe) || {};
    const editorOpen = !!synth.editor_open;
    const rawPage = synth.page != null ? synth.page : ((state && state.bank) || 0);
    const page = editorOpen ? clamp(Math.floor(Number(rawPage || 0)), 0, 2) : 0;

    if (Array.isArray(synth.params) && synth.params.length) {
      const off = page * 8;
      const out = Array.from({ length: 8 }, (_, i) => {
        const p = synth.params[off + i];
        if (!p) return { n: '---', val: '', norm: 0 };
        return { n: String(p.n || p.label || ('P' + (i + 1))).toUpperCase().slice(0, 8), val: formatParamValue(p).slice(0, 8), norm: paramNorm(p) };
      });
      return { page, items: out, dsp: { cutoffHz: 2400, cutoffN: 0.62, resN: 0.34, driveN: 0.3, subN: 0.65, fmN: 0.24 } };
    }

    const sp = (synth.params && typeof synth.params === 'object') ? synth.params : {};
    const [cutHz, cutN] = hzAndNorm(deGet(sp, synth, ['cutoff', 'filter_freq', 'filter'], 2400), 2400, 40, 18000);
    const [resPct, resN] = pctAndNorm(deGet(sp, synth, ['res', 'filter_res', 'reso', 'q'], 32), 32);
    const [detPct, detN] = pctAndNorm(deGet(sp, synth, ['detune', 'unison_detune'], 18), 18);
    const [subPct, subN] = pctAndNorm(deGet(sp, synth, ['sub', 'sub_level', 'sub_osc'], 65), 65);
    const [fmPct, fmN] = pctAndNorm(deGet(sp, synth, ['fm', 'fm_amt', 'fm_depth'], 24), 24);

    const rawAtk = Number(deGet(sp, synth, ['attack', 'amp_attack', 'env_attack'], 12));
    const atkF = Number.isFinite(rawAtk) ? rawAtk : 12;
    const atkMs = (atkF >= 0 && atkF <= 1 && sp.attack_ms == null) ? (2 + atkF * 998) : clamp(atkF, 1, 3000);
    const atkN = clamp(atkMs / 1000, 0, 1);

    const rawRel = Number(deGet(sp, synth, ['release', 'amp_release', 'env_release'], 320));
    const relF = Number.isFinite(rawRel) ? rawRel : 320;
    const relMs = (relF >= 0 && relF <= 1 && sp.release_ms == null) ? (15 + relF * 2485) : clamp(relF, 10, 5000);
    const relN = clamp(relMs / 2500, 0, 1);
    const [lvlPct, lvlN] = pctAndNorm(deGet(sp, synth, ['level', 'gain', 'volume'], 85), 85);

    const [fenvPct, fenvN] = pctAndNorm(deGet(sp, synth, ['filter_env', 'f_env'], 48), 48);
    const [fdecPct, fdecN] = pctAndNorm(deGet(sp, synth, ['filter_decay', 'f_decay'], 42), 42);
    const [drvPct, drvN] = pctAndNorm(deGet(sp, synth, ['drive', 'sat'], 28), 28);
    const [choPct, choN] = pctAndNorm(deGet(sp, synth, ['chorus', 'unison'], 34), 34);
    const [dlyPct, dlyN] = pctAndNorm(deGet(sp, synth, ['delay', 'delay_mix'], 22), 22);
    const [revPct, revN] = pctAndNorm(deGet(sp, synth, ['reverb', 'reverb_mix'], 30), 30);
    const lfoRt = clamp(Number(deGet(sp, synth, ['lfo_rate', 'lfo_hz'], 2.4)), 0.1, 20);
    const [lfoDpPct, lfoDpN] = pctAndNorm(deGet(sp, synth, ['lfo_depth', 'lfo_amt'], 25), 25);

    const glideMs = clamp(Number(deGet(sp, synth, ['glide', 'portamento'], 35)), 0, 500);
    const pbRng = Math.round(Number(deGet(sp, mp, ['pitch_bend_range'], 48)) || 48);
    const slideT = String(deGet(sp, synth, ['slide_target', 'mpe_y_dest'], 'FILTER')).slice(0, 6).toUpperCase();
    const pressT = String(deGet(sp, synth, ['press_target', 'mpe_z_dest'], 'DRIVE')).slice(0, 6).toUpperCase();
    const voices = Math.round(Number(deGet(sp, synth, ['voices', 'polyphony'], 8)) || 8);
    const [widPct, widN] = pctAndNorm(deGet(sp, synth, ['width', 'stereo'], 60), 60);
    const root = String(synth.scale_root || mp.scale_root || 'A');
    const scale = String(synth.scale_name || mp.scale_name || 'Minor').slice(0, 5);

    const pages = [
      [
        { n: 'CUTOFF',  val: fmtHz(cutHz),               norm: cutN },
        { n: 'RES',     val: Math.round(resPct) + '%',   norm: resN },
        { n: 'DETUNE',  val: Math.round(detPct) + '%',   norm: detN },
        { n: 'SUB',     val: Math.round(subPct) + '%',   norm: subN },
        { n: 'FM',      val: Math.round(fmPct) + '%',    norm: fmN },
        { n: 'ATTACK',  val: fmtMs(atkMs),               norm: atkN },
        { n: 'RELEASE', val: fmtMs(relMs),               norm: relN },
        { n: 'LEVEL',   val: Math.round(lvlPct) + '%',   norm: lvlN },
      ],
      [
        { n: 'F-ENV',   val: Math.round(fenvPct) + '%',  norm: fenvN },
        { n: 'F-DEC',   val: Math.round(fdecPct) + '%',  norm: fdecN },
        { n: 'DRIVE',   val: Math.round(drvPct) + '%',   norm: drvN },
        { n: 'CHORUS',  val: Math.round(choPct) + '%',   norm: choN },
        { n: 'DELAY',   val: Math.round(dlyPct) + '%',   norm: dlyN },
        { n: 'REVERB',  val: Math.round(revPct) + '%',   norm: revN },
        { n: 'LFO RT',  val: lfoRt.toFixed(1) + 'Hz',    norm: clamp(lfoRt / 20, 0, 1) },
        { n: 'LFO DP',  val: Math.round(lfoDpPct) + '%', norm: lfoDpN },
      ],
      [
        { n: 'GLIDE',   val: fmtMs(glideMs),             norm: clamp(glideMs / 500, 0, 1) },
        { n: 'PB RNG',  val: '±' + pbRng,                norm: clamp(pbRng / 48, 0, 1) },
        { n: 'SLIDE→',  val: slideT,                     norm: 0.65 },
        { n: 'PRESS→',  val: pressT,                     norm: 0.65 },
        { n: 'POLY',    val: voices + 'v',               norm: clamp(voices / 16, 0, 1) },
        { n: 'WIDTH',   val: Math.round(widPct) + '%',   norm: widN },
        { n: 'ROOT',    val: root,                       norm: 0.5 },
        { n: 'SCALE',   val: scale,                      norm: 0.5 },
      ],
    ];
    return { page, items: pages[page], dsp: { cutoffHz: cutHz, cutoffN: cutN, resN, driveN: drvN, subN, fmN } };
  }

  function roundRect(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w * 0.5, h * 0.5);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h - rad);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
    ctx.lineTo(x + rad, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
  }

  function drawEllipsePath(ctx, cx, cy, rx, ry) {
    const safeRx = Math.max(0.5, rx);
    const safeRy = Math.max(0.5, ry);
    ctx.save();
    ctx.translate(cx, cy);
    ctx.scale(1, safeRy / safeRx);
    ctx.beginPath();
    ctx.arc(0, 0, safeRx, 0, Math.PI * 2);
    ctx.restore();
  }

  function drawAnodizedChassis(ctx, theme, bypassed) {
    const g = ctx.createLinearGradient(0, 0, 0, H);
    if (bypassed) {
      g.addColorStop(0, '#23272e');
      g.addColorStop(0.5, '#191c22');
      g.addColorStop(1, '#101216');
    } else {
      g.addColorStop(0, theme.top);
      g.addColorStop(0.55, theme.mid || theme.top);
      g.addColorStop(1, theme.bottom);
    }
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, H);

    ctx.save();
    ctx.globalAlpha = bypassed ? 0.04 : 0.075;
    ctx.fillStyle = '#ffffff';
    for (let y = 2; y < H; y += 3) {
      if ((y * 7) % 5 < 2) ctx.fillRect(0, y, W, 1);
    }
    const spot = ctx.createRadialGradient(W * 0.5, 0, 30, W * 0.5, 16, W * 0.62);
    spot.addColorStop(0, 'rgba(255,255,255,0.16)');
    spot.addColorStop(0.6, 'rgba(255,255,255,0.03)');
    spot.addColorStop(1, 'rgba(0,0,0,0.34)');
    ctx.globalAlpha = 1;
    ctx.fillStyle = spot;
    ctx.fillRect(0, 0, W, H);
    ctx.restore();

    ctx.strokeStyle = bypassed ? 'rgba(130,138,150,0.45)' : 'rgba(255,255,255,0.22)';
    ctx.lineWidth = 1;
    ctx.strokeRect(1.5, 1.5, W - 3, H - 3);
    ctx.strokeStyle = bypassed ? 'rgba(92,98,108,0.5)' : theme.accent;
    ctx.globalAlpha = bypassed ? 0.45 : 0.72;
    ctx.strokeRect(3.5, 3.5, W - 7, H - 7);
    ctx.globalAlpha = 1;

    const screws = [[11, 11], [W - 11, 11], [11, H - 11], [W - 11, H - 11]];
    for (let i = 0; i < screws.length; i++) {
      const sx = screws[i][0];
      const sy = screws[i][1];
      ctx.beginPath();
      ctx.arc(sx, sy, 4, 0, Math.PI * 2);
      ctx.fillStyle = '#242830';
      ctx.fill();
      ctx.strokeStyle = 'rgba(210,218,230,0.45)';
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(sx - 2.3, sy - 2.3);
      ctx.lineTo(sx + 2.3, sy + 2.3);
      ctx.strokeStyle = '#0d0f13';
      ctx.stroke();
    }
  }

  function drawFootswitchLed(ctx, x, y, color, active) {
    ctx.beginPath();
    ctx.arc(x, y, 11, 0, Math.PI * 2);
    ctx.fillStyle = '#14171d';
    ctx.fill();
    ctx.strokeStyle = active ? 'rgba(230,236,245,0.75)' : 'rgba(120,126,136,0.45)';
    ctx.lineWidth = 1.6;
    ctx.stroke();

    if (active) {
      const bloom = ctx.createRadialGradient(x, y, 2, x, y, 20);
      bloom.addColorStop(0, color);
      bloom.addColorStop(0.45, color + '88');
      bloom.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = bloom;
      ctx.beginPath();
      ctx.arc(x, y, 20, 0, Math.PI * 2);
      ctx.fill();
    }

    ctx.beginPath();
    ctx.arc(x, y, 6.2, 0, Math.PI * 2);
    ctx.fillStyle = active ? color : '#2c3038';
    ctx.fill();
    if (active) {
      ctx.beginPath();
      ctx.arc(x - 2, y - 2.2, 2.1, 0, Math.PI * 2);
      ctx.fillStyle = '#ffffff';
      ctx.fill();
    }
  }

  /* ── Reusable Vivid Audio-Reactive Pocket Mini Visualizers ── */
  function drawMiniRainbowFft(ctx, x, y, w, h, state, opts) {
    if (w < 20 || h < 8) return;
    const o = opts || {};
    const bars = o.bars || 18;
    const hueOffset = o.hueOffset || 0;
    const muted = !!o.muted;
    roundRect(ctx, x, y, w, h, 3);
    ctx.fillStyle = '#07090f';
    ctx.fill();
    ctx.strokeStyle = '#2a3444';
    ctx.lineWidth = 1;
    ctx.stroke();

    const bands = extractBands(state, bars, 1.05, 1.0);
    const lblPad = o.label ? (String(o.label).length * 6 + 6) : 0;
    const ix = x + 3 + lblPad;
    const iw = Math.max(8, w - 6 - lblPad);
    const iy = y + 2;
    const ih = Math.max(4, h - 4);
    const step = iw / Math.max(1, bars);
    const bw = Math.max(2, Math.floor(step) - 1);

    if (o.label) {
      ctx.fillStyle = '#c4d6ee';
      ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(o.label, x + 5, y + h * 0.5 + 3);
    }

    for (let i = 0; i < bars; i++) {
      const bx = Math.round(ix + i * step);
      const v = bands[i] * (muted ? 0.42 : 1.0);
      const bh = Math.max(2, Math.round(v * ih));
      const rgb = muted ? [94, 108, 128] : hsvToRgb((i / Math.max(1, bars) + hueOffset) % 1, 0.92, 0.96);
      const by = iy + ih - bh;
      ctx.fillStyle = rgba(rgb, 0.45);
      ctx.fillRect(bx, by, bw, bh);
      ctx.fillStyle = rgba(rgb, 1.0);
      ctx.fillRect(bx, by, bw, Math.max(2, Math.floor(bh * 0.52)));
      const pky = Math.max(iy, by - 2);
      ctx.fillStyle = muted ? '#96a2b2' : '#f6faff';
      ctx.fillRect(bx, pky, bw, 1.5);
    }
  }

  function drawMiniWaveform(ctx, x, y, w, h, color, phase, playing, seed) {
    if (w < 16 || h < 8) return;
    roundRect(ctx, x, y, w, h, 3);
    ctx.fillStyle = '#080a10';
    ctx.fill();
    ctx.strokeStyle = hexAlpha(color, 0.48);
    ctx.lineWidth = 1;
    ctx.stroke();

    const midY = y + h * 0.5;
    const amp = (h - 4) * 0.46;
    const iw = Math.max(6, w - 6);
    const p = Number(phase || 0) * (playing ? 2.4 : 0.15) + Number(seed || 0);
    for (let i = 0; i < iw; i += 3) {
      const u = i / Math.max(1, iw);
      const env = 0.35 + 0.65 * Math.abs(Math.sin(u * 14 + p)) * (0.65 + 0.35 * Math.cos(u * 31 - p * 1.4));
      const hh = Math.max(1.5, env * amp);
      ctx.fillStyle = env > 0.55 ? color : hexAlpha(color, 0.48);
      ctx.fillRect(x + 3 + i, midY - hh, 2, hh * 2);
    }
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(Math.round(x + w * 0.5), y + 2, 1.2, h - 4);
  }

  function drawMiniEq(ctx, x, y, w, h, device, accent) {
    roundRect(ctx, x, y, w, h, 4);
    ctx.fillStyle = '#070d18';
    ctx.fill();
    ctx.strokeStyle = '#2a4a76';
    ctx.lineWidth = 1;
    ctx.stroke();

    const midY = y + h * 0.5;
    ctx.strokeStyle = 'rgba(72,126,196,0.32)';
    ctx.beginPath();
    ctx.moveTo(x + 3, midY);
    ctx.lineTo(x + w - 3, midY);
    ctx.stroke();
    for (let gx = 1; gx <= 3; gx++) {
      const px = x + (w * gx) / 4;
      ctx.beginPath();
      ctx.moveTo(px, y + 3);
      ctx.lineTo(px, y + h - 3);
      ctx.stroke();
    }

    const params = (device && device.params) || [];
    const low = findParam(params, ['low', 'bass'], 0, 0, false);
    const mid = findParam(params, ['mid', 'bell'], 0, 1, false);
    const high = findParam(params, ['high', 'air'], 0, 2, false);

    const pts = [];
    const amp = (h - 8) * 0.48;
    for (let i = 0; i <= w - 6; i += 3) {
      const u = i / Math.max(1, w - 6);
      const db =
        low * (1 / (1 + Math.exp((u - 0.22) * 14))) +
        mid * Math.exp(-Math.pow(u - 0.52, 2) / 0.03) +
        high * (1 / (1 + Math.exp(-(u - 0.78) * 14)));
      const clamped = clamp(db, -15, 15);
      pts.push([x + 3 + i, midY - (clamped / 15) * amp]);
    }
    if (pts.length >= 2) {
      ctx.beginPath();
      ctx.moveTo(pts[0][0], midY);
      for (let i = 0; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
      ctx.lineTo(pts[pts.length - 1][0], midY);
      ctx.closePath();
      ctx.fillStyle = hexAlpha(accent, 0.24);
      ctx.fill();

      ctx.beginPath();
      for (let i = 0; i < pts.length; i++) {
        if (i === 0) ctx.moveTo(pts[i][0], pts[i][1]);
        else ctx.lineTo(pts[i][0], pts[i][1]);
      }
      ctx.strokeStyle = accent;
      ctx.lineWidth = 2;
      ctx.stroke();

      const dots = [[0.18, '#58b6ff'], [0.52, '#fcce58'], [0.82, '#c088ff']];
      for (let d = 0; d < dots.length; d++) {
        const di = Math.min(pts.length - 1, Math.round(dots[d][0] * (pts.length - 1)));
        ctx.beginPath();
        ctx.arc(pts[di][0], pts[di][1], 2.5, 0, Math.PI * 2);
        ctx.fillStyle = dots[d][1];
        ctx.fill();
      }
    }

    ctx.fillStyle = '#8cc4f4';
    ctx.font = 'bold 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('EQ RESPONSE', x + 6, y + 10);
  }

  function drawMiniGr(ctx, x, y, w, h, state, accent) {
    roundRect(ctx, x, y, w, h, 4);
    ctx.fillStyle = '#110e0b';
    ctx.fill();
    ctx.strokeStyle = '#5c4420';
    ctx.lineWidth = 1;
    ctx.stroke();

    const grDb = Math.abs(Number(state && state.gr_db != null ? state.gr_db : 3.5));
    const norm = clamp(grDb / 18, 0, 1);

    ctx.fillStyle = accent;
    ctx.font = 'bold 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('GR  -' + grDb.toFixed(1) + ' dB', x + 7, y + 10);

    const bx = x + 7;
    const by = y + 13;
    const bw = w - 14;
    const bh = 12;
    ctx.fillStyle = '#201b16';
    ctx.fillRect(bx, by, bw, bh);

    const segs = 22;
    const activeSegs = Math.round(norm * segs);
    const segW = (bw - (segs - 1) * 2) / segs;
    for (let i = 0; i < segs; i++) {
      const sx = bx + bw - (i + 1) * segW - i * 2;
      const lit = i < activeSegs;
      ctx.fillStyle = lit ? (i > 15 ? '#ff5448' : accent) : '#2e261f';
      ctx.fillRect(sx, by + 1.5, Math.max(2, segW), bh - 3);
    }

    // Mini scrolling GR trace pocket
    const ty = y + 28;
    const th = Math.max(5, h - 31);
    const phase = Number((state && state.phase) || 0);
    ctx.beginPath();
    for (let i = 0; i < 28; i++) {
      const u = i / 27;
      const gv = norm * (0.45 + 0.55 * Math.abs(Math.sin(phase * 2.0 + u * 7.5)));
      const px = bx + u * bw;
      const py = ty + gv * th;
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.strokeStyle = '#ffa838';
    ctx.lineWidth = 1.4;
    ctx.stroke();
  }

  function drawMiniSat(ctx, x, y, w, h, device, state, accent) {
    roundRect(ctx, x, y, w, h, 4);
    ctx.fillStyle = '#10070a';
    ctx.fill();
    ctx.strokeStyle = '#6c222e';
    ctx.lineWidth = 1;
    ctx.stroke();

    const params = (device && device.params) || [];
    const drv = findParam(params, ['drive', 'sat', 'gain', 'fuzz', 'dist'], 0.6, 0, true);
    const warm = findParam(params, ['warm', 'bias', 'tube', 'tone', 'even'], 0.45, 1, true);
    const midX = x + Math.floor(w * 0.52);

    const cx0 = x + 4; const cy0 = y + 4; const cw = midX - cx0 - 4; const ch = h - 8;
    const midCy = cy0 + ch * 0.5;
    ctx.strokeStyle = '#3c1820';
    ctx.beginPath();
    ctx.moveTo(cx0, midCy); ctx.lineTo(cx0 + cw, midCy);
    ctx.moveTo(cx0, cy0 + ch); ctx.lineTo(cx0 + cw, cy0);
    ctx.stroke();

    const k = 1 + drv * 6.5;
    const bias = warm * 0.25;
    const normDiv = Math.max(0.25, Math.tanh(k));
    ctx.beginPath();
    for (let i = 0; i <= cw; i += 3) {
      const ux = (i / Math.max(1, cw)) * 2 - 1;
      const yv = (Math.tanh(k * (ux + bias)) - Math.tanh(k * bias)) / normDiv;
      const py = midCy - clamp(yv, -1, 1) * (ch * 0.46);
      if (i === 0) ctx.moveTo(cx0 + i, py);
      else ctx.lineTo(cx0 + i, py);
    }
    ctx.strokeStyle = accent;
    ctx.lineWidth = 1.8;
    ctx.stroke();

    // Right 6 mini harmonic bars H1..H6
    const hx0 = midX + 4;
    const hw = x + w - 4 - hx0;
    const bw = Math.max(3, Math.floor((hw - 10) / 6));
    const phase = Number((state && state.phase) || 0);
    for (let hi = 0; hi < 6; hi++) {
      const isEven = hi % 2 === 1;
      let mag = hi === 0 ? 0.92 : (isEven ? clamp(0.12 + warm * 0.72 / (hi * 0.72), 0.08, 0.9) : clamp(0.16 + drv * 0.82 / (hi * 0.65), 0.1, 0.95));
      mag = clamp(mag + 0.06 * Math.sin(phase * 3 + hi), 0.06, 1);
      const bx = hx0 + hi * (bw + 2);
      const bh = Math.round((h - 10) * mag);
      ctx.fillStyle = isEven ? '#fcba42' : '#ff5656';
      ctx.fillRect(bx, y + h - 4 - bh, bw, bh);
      ctx.fillStyle = '#fff0ec';
      ctx.fillRect(bx, y + h - 5 - bh, bw, 1.5);
    }
    ctx.fillStyle = '#ffa898';
    ctx.font = 'bold 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('TUBE DRIVE', x + 5, y + 10);
  }

  function drawMiniSpace(ctx, x, y, w, h, device, state, accent) {
    roundRect(ctx, x, y, w, h, 4);
    ctx.fillStyle = '#061210';
    ctx.fill();
    ctx.strokeStyle = '#1c6052';
    ctx.lineWidth = 1;
    ctx.stroke();

    const params = (device && device.params) || [];
    const decay = findParam(params, ['decay', 'time', 'size', 'room'], 0.55, 0, true);
    const fb = findParam(params, ['feed', 'fb', 'damp', 'wet', 'mix'], 0.5, 1, true);
    const midY = y + h * 0.5;
    ctx.strokeStyle = '#16443a';
    ctx.beginPath();
    ctx.moveTo(x + 3, midY); ctx.lineTo(x + w - 3, midY);
    ctx.stroke();

    const iw = Math.max(12, w - 8);
    const amp = (h - 8) * 0.44;
    const tau = 0.22 + decay * 0.68;

    ctx.beginPath();
    for (let i = 0; i <= iw; i += 4) {
      const u = i / iw;
      const env = Math.exp(-u / tau);
      const px = x + 4 + i;
      const py = midY - env * amp;
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    for (let i = iw; i >= 0; i -= 4) {
      const u = i / iw;
      const env = Math.exp(-u / tau);
      ctx.lineTo(x + 4 + i, midY + env * amp);
    }
    ctx.closePath();
    ctx.fillStyle = hexAlpha(accent, 0.24);
    ctx.fill();
    ctx.strokeStyle = accent;
    ctx.lineWidth = 1.4;
    ctx.stroke();

    for (let ti = 0; ti < 7; ti++) {
      const tu = (ti + 0.4) / 7.2;
      const tx = x + 6 + tu * (iw - 8);
      const th = Math.max(2, Math.pow(0.55 + fb * 0.38, ti) * amp);
      ctx.strokeStyle = ti % 2 === 0 ? '#a8ffe0' : '#5ce8ff';
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.moveTo(tx, midY);
      ctx.lineTo(tx, ti % 2 === 0 ? midY - th : midY + th);
      ctx.stroke();
    }
    ctx.fillStyle = '#98f8d6';
    ctx.font = 'bold 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('SPACE / TAPS', x + 5, y + 10);
  }

  function drawMiniCrtScope(ctx, x, y, w, h, state, accent) {
    roundRect(ctx, x, y, w, h, 4);
    ctx.fillStyle = P31_BG;
    ctx.fill();
    ctx.strokeStyle = P31_GRID;
    ctx.lineWidth = 1;
    ctx.stroke();

    const midY = y + h * 0.5;
    ctx.strokeStyle = 'rgba(26,92,50,0.65)';
    ctx.beginPath();
    ctx.moveTo(x + 3, midY);
    ctx.lineTo(x + w - 3, midY);
    ctx.stroke();

    const samples = state && Array.isArray(state.scope) && state.scope.length >= 8 ? state.scope : null;
    const phase = Number((state && state.phase) || 0);
    const amp = (h - 8) * 0.42;

    // Secondary harmonic trace
    ctx.beginPath();
    for (let i = 0; i <= w - 6; i += 3) {
      let s2;
      if (samples) {
        const idx = Math.min(samples.length - 1, Math.floor((i / Math.max(1, w - 6)) * samples.length));
        s2 = clamp(samples[(idx + Math.floor(samples.length / 4)) % samples.length] * 0.65, -1, 1);
      } else {
        const u = (i / Math.max(1, w - 6)) * Math.PI * 5 + phase;
        s2 = 0.45 * Math.cos(u * 0.7 - phase * 0.5);
      }
      const py = midY - s2 * amp;
      if (i === 0) ctx.moveTo(x + 3 + i, py);
      else ctx.lineTo(x + 3 + i, py);
    }
    ctx.strokeStyle = (accent && accent !== P31_CORE) ? hexAlpha(accent, 0.72) : 'rgba(64,212,240,0.72)';
    ctx.lineWidth = 1.2;
    ctx.stroke();

    ctx.save();
    ctx.beginPath();
    for (let i = 0; i <= w - 6; i += 2) {
      let s;
      if (samples) {
        const idx = Math.min(samples.length - 1, Math.floor((i / Math.max(1, w - 6)) * samples.length));
        s = clamp(samples[idx], -1, 1);
      } else {
        const u = (i / Math.max(1, w - 6)) * Math.PI * 5 + phase;
        s = 0.62 * Math.sin(u) + 0.28 * Math.sin(u * 2.03 + 0.5);
      }
      const py = midY - s * amp;
      if (i === 0) ctx.moveTo(x + 3 + i, py);
      else ctx.lineTo(x + 3 + i, py);
    }
    ctx.strokeStyle = P31_CORE;
    ctx.lineWidth = 1.9;
    ctx.stroke();
    ctx.restore();

    ctx.fillStyle = P31_HOT;
    ctx.font = 'bold 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('P31 CRT', x + 6, y + 10);
  }

  function drawStompboxKnob(ctx, colIdx, param, accent, capColor, touched, bypassed) {
    const x0 = colIdx * COL_W;
    const cx = x0 + COL_W * 0.5;

    if (colIdx > 0) {
      ctx.strokeStyle = touched ? 'rgba(255,255,255,0.45)' : 'rgba(255,255,255,0.09)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x0 + 0.5, 58);
      ctx.lineTo(x0 + 0.5, H - 8);
      ctx.stroke();
    }

    if (touched) {
      roundRect(ctx, x0 + 4, 58, COL_W - 8, H - 64, 6);
      ctx.fillStyle = 'rgba(8, 12, 18, 0.72)';
      ctx.fill();
      ctx.strokeStyle = accent;
      ctx.lineWidth = 1.8;
      ctx.stroke();
    }

    if (!param) {
      ctx.fillStyle = 'rgba(180,188,200,0.32)';
      ctx.font = '600 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.fillText('—', cx, 108);
      ctx.textAlign = 'left';
      return;
    }

    const name = String(param.n || param.label || param.name || ('P' + (colIdx + 1))).toUpperCase().slice(0, 12);
    const valTxt = formatParamValue(param);
    const norm = paramNorm(param);

    ctx.textAlign = 'center';
    ctx.fillStyle = touched ? '#ffffff' : 'rgba(235,240,248,0.88)';
    ctx.font = (touched ? '700 ' : '600 ') + '10px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText(name, cx, 71);

    const cy = 104;
    const rArc = touched ? 23.5 : 21;
    const rCap = touched ? 16 : 14.5;
    const startRad = (135 * Math.PI) / 180;
    const endRad = (405 * Math.PI) / 180;
    const valRad = startRad + norm * ((270 * Math.PI) / 180);

    ctx.beginPath();
    ctx.arc(cx, cy, rArc, startRad, endRad, false);
    ctx.strokeStyle = 'rgba(0,0,0,0.52)';
    ctx.lineWidth = 4.2;
    ctx.lineCap = 'round';
    ctx.stroke();

    if (norm > 0.004) {
      ctx.beginPath();
      ctx.arc(cx, cy, rArc, startRad, valRad, false);
      ctx.strokeStyle = bypassed ? '#7b828e' : accent;
      ctx.lineWidth = 4.2;
      ctx.lineCap = 'round';
      ctx.stroke();
    }

    const capGrad = ctx.createRadialGradient(cx - 4, cy - 4, 2, cx, cy, rCap);
    capGrad.addColorStop(0, '#4a505d');
    capGrad.addColorStop(0.55, capColor || '#20242c');
    capGrad.addColorStop(1, '#0c0e12');
    ctx.beginPath();
    ctx.arc(cx, cy, rCap, 0, Math.PI * 2);
    ctx.fillStyle = capGrad;
    ctx.fill();
    ctx.strokeStyle = touched ? '#ffffff' : 'rgba(220,228,240,0.45)';
    ctx.lineWidth = touched ? 1.6 : 1.1;
    ctx.stroke();

    const px = cx + Math.cos(valRad) * (rCap - 2.5);
    const py = cy + Math.sin(valRad) * (rCap - 2.5);
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(valRad) * 3, cy + Math.sin(valRad) * 3);
    ctx.lineTo(px, py);
    ctx.strokeStyle = bypassed ? '#b4bac6' : '#ffffff';
    ctx.lineWidth = 2.2;
    ctx.lineCap = 'round';
    ctx.stroke();

    ctx.fillStyle = touched ? accent : '#f2f5fa';
    ctx.font = '700 11px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(valTxt, cx, 146);
    ctx.textAlign = 'left';
  }

  function drawTouchOverlay(ctx, colIdx, param, accent, topY) {
    const boxW = 228;
    const bx = clamp(colIdx * COL_W + 60 - boxW * 0.5, 10, W - boxW - 10);
    const by = topY != null ? topY : 7;
    const bh = 48;

    ctx.save();
    roundRect(ctx, bx, by, boxW, bh, 6);
    ctx.fillStyle = 'rgba(7, 10, 15, 0.96)';
    ctx.fill();
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2;
    ctx.stroke();

    const name = String(param.n || param.label || ('PARAM ' + (colIdx + 1))).toUpperCase().slice(0, 18);
    const valTxt = formatParamValue(param);
    const norm = param._norm != null ? clamp(param._norm, 0, 1) : paramNorm(param);

    ctx.fillStyle = accent;
    ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('ENC ' + (colIdx + 1) + '  •  ' + name, bx + 10, by + 15);

    ctx.fillStyle = '#ffffff';
    ctx.font = '700 18px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(valTxt, bx + 10, by + 35);

    const barX = bx + 10;
    const barW = boxW - 20;
    ctx.fillStyle = '#1f2530';
    ctx.fillRect(barX, by + bh - 8, barW, 4);
    ctx.fillStyle = accent;
    ctx.fillRect(barX, by + bh - 8, Math.round(barW * norm), 4);
    ctx.restore();
  }

  /* ── Mode 1: Guitar Pedalboard Stompbox Card (+ Modular Rack variant) ── */
  function renderPedalboard(ctx, state, forceCategory) {
    const devices = Array.isArray(state.devices) ? state.devices : [];
    const selIdx = clamp(Number(state.selected_device_idx || 0), 0, Math.max(0, devices.length - 1));
    const device = state.device || devices[selIdx] || { name: 'ACE EQ', kind: 'eq', on: true, params: [] };
    const cat = forceCategory || classifyCategory(device);
    const theme = STOMPBOX_THEMES[cat] || STOMPBOX_THEMES.eq;
    const bypassed = device.on === false;

    drawAnodizedChassis(ctx, theme, bypassed);

    roundRect(ctx, 18, 7, W - 36, 47, 5);
    ctx.fillStyle = 'rgba(8, 10, 14, 0.84)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,0.14)';
    ctx.lineWidth = 1;
    ctx.stroke();

    drawFootswitchLed(ctx, 42, 30.5, theme.led, !bypassed);

    const devName = String(device.name || 'HYPNOMIX FX').toUpperCase().slice(0, 26);
    const trackName = String(state.track_name || 'Master').toUpperCase().slice(0, 16);
    const bank = Number(state.bank || 0);
    ctx.fillStyle = bypassed ? '#9298a4' : '#f7f9fc';
    ctx.font = '800 15px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText(devName, 66, 26);

    ctx.fillStyle = bypassed ? '#7b828e' : theme.accent;
    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(trackName + '  •  ' + (bypassed ? 'BYPASSED' : theme.label) + '  •  BANK ' + (bank + 1), 66, 44);

    if (devices.length) {
      let tabX = 368;
      for (let i = 0; i < Math.min(5, devices.length); i++) {
        const cd = devices[i];
        const ct = STOMPBOX_THEMES[classifyCategory(cd)] || STOMPBOX_THEMES.eq;
        const isSel = i === selIdx;
        roundRect(ctx, tabX, 13, 52, 34, 4);
        ctx.fillStyle = isSel ? ct.top : '#161920';
        ctx.fill();
        ctx.strokeStyle = isSel ? ct.accent : 'rgba(255,255,255,0.16)';
        ctx.lineWidth = isSel ? 1.5 : 1;
        ctx.stroke();

        ctx.beginPath();
        ctx.arc(tabX + 8, 21, 3, 0, Math.PI * 2);
        ctx.fillStyle = cd.on === false ? '#3a3f48' : ct.led;
        ctx.fill();

        ctx.fillStyle = isSel ? '#ffffff' : '#9ca4b4';
        ctx.font = '700 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillText(String(cd.name || ('FX' + (i + 1))).toUpperCase().slice(0, 7), tabX + 5, 41);
        tabX += 56;
      }
    } else {
      drawMiniRainbowFft(ctx, 370, 14, 280, 34, state, { bars: 20, muted: bypassed, label: 'SIGNAL' });
    }

    if (theme.visualizer === 'eq') drawMiniEq(ctx, 664, 11, 272, 39, device, theme.accent);
    else if (theme.visualizer === 'gr') drawMiniGr(ctx, 664, 11, 272, 39, state, theme.accent);
    else if (theme.visualizer === 'sat') drawMiniSat(ctx, 664, 11, 272, 39, device, state, theme.accent);
    else if (theme.visualizer === 'space') drawMiniSpace(ctx, 664, 11, 272, 39, device, state, theme.accent);
    else drawMiniCrtScope(ctx, 664, 11, 272, 39, state, theme.accent);

    const params = Array.isArray(device.params) ? device.params : [];
    const offset = bank * 8;
    const touched = Array.isArray(state.touched_encoders) ? state.touched_encoders : [];

    let activeTouchIdx = -1;
    for (let col = 0; col < 8; col++) {
      const isTouched = !!touched[col];
      if (isTouched) activeTouchIdx = col;
      drawStompboxKnob(ctx, col, params[offset + col] || null, theme.knobRing, theme.knobCap, isTouched, bypassed);
    }

    if (activeTouchIdx >= 0 && params[offset + activeTouchIdx]) {
      drawTouchOverlay(ctx, activeTouchIdx, params[offset + activeTouchIdx], theme.accent);
    }
  }

  /* ── Mode 1b: Per-Device Close-Up Full-Editor / Full-Knob View ── */
  function renderPedalboardCloseup(ctx, state, forceCategory) {
    const device = resolveActiveDevice(state);
    const cat = forceCategory || classifyCategory(device);
    const theme = STOMPBOX_THEMES[cat] || STOMPBOX_THEMES.eq;
    const bypassed = device.on === false;
    const accent = bypassed ? '#707680' : theme.accent;
    const ledCol = bypassed ? '#2c3036' : theme.led;

    drawAnodizedChassis(ctx, theme, bypassed);

    const params = Array.isArray(device.params) ? device.params : [];
    const bank = Math.max(0, Math.floor(Number(state.bank || 0)));
    const totalPages = Math.max(1, Math.ceil(params.length / 8), bank + 1);
    const devName = String(device.name || (forceCategory === 'modular' ? 'MODULAR RACK' : 'ACE EQ')).toUpperCase().slice(0, 26);
    const trackName = String(state.track_name || 'Master').toUpperCase().slice(0, 16);
    const pageBadge = 'PAGE ' + (bank + 1) + '/' + totalPages + ' · FULL EDITOR';

    // Compact Precision Header Bar (y=4..23)
    roundRect(ctx, 8, 4, W - 16, 19, 3);
    ctx.fillStyle = 'rgba(8, 10, 15, 0.92)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,0.16)';
    ctx.lineWidth = 1;
    ctx.stroke();

    // Mini bypass LED
    if (!bypassed) {
      ctx.beginPath();
      ctx.arc(22, 13.5, 7, 0, Math.PI * 2);
      ctx.fillStyle = hexAlpha(ledCol, 0.34);
      ctx.fill();
    }
    ctx.beginPath();
    ctx.arc(22, 13.5, 4, 0, Math.PI * 2);
    ctx.fillStyle = ledCol;
    ctx.fill();
    ctx.strokeStyle = '#ebf0f8';
    ctx.lineWidth = 0.8;
    ctx.stroke();

    ctx.fillStyle = bypassed ? '#969ca4' : '#f8faff';
    ctx.font = '800 11.5px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText(devName, 34, 17);

    ctx.fillStyle = accent;
    ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(trackName + ' · ' + (bypassed ? 'BYPASSED' : theme.label), 254, 16.5);

    // Header pocket live mini rainbow FFT ribbon
    drawMiniRainbowFft(ctx, 548, 6, 170, 15, state, { bars: 16, muted: bypassed });

    // Top-right page badge
    roundRect(ctx, 728, 6, W - 741, 15, 3);
    ctx.fillStyle = '#101620';
    ctx.fill();
    ctx.strokeStyle = accent;
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.textAlign = 'center';
    ctx.fillStyle = '#f6faff';
    ctx.font = '700 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(pageBadge, 840, 16);
    ctx.textAlign = 'left';

    // Full-Width Precision Editor Viewport (x=8..952, y=26..115)
    const vp = { x: 8, y: 26, w: W - 16, h: 89 };
    if (cat === 'eq') drawCloseupEq(ctx, vp, device, state, accent, bypassed);
    else if (cat === 'dynamics') drawCloseupDynamics(ctx, vp, device, state, accent, bypassed);
    else if (cat === 'sat') drawCloseupSat(ctx, vp, device, state, accent, bypassed);
    else if (cat === 'reverb' || cat === 'mod') drawCloseupSpace(ctx, vp, device, state, accent, cat, bypassed);
    else drawCloseupCrtFilter(ctx, vp, device, state, accent, bypassed);

    // Bottom Compact Strip (y=118..156): Page Indicator + 8 Crisp Micro-Knob Arcs
    roundRect(ctx, 6, 118, W - 12, 38, 4);
    ctx.fillStyle = 'rgba(9, 12, 18, 0.96)';
    ctx.fill();
    ctx.strokeStyle = '#343c4a';
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.fillStyle = '#0e121a';
    ctx.fillRect(7, 119, W - 14, 9);
    ctx.fillStyle = '#2a303c';
    ctx.fillRect(7, 128, W - 14, 1);

    ctx.font = '700 7.8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillStyle = accent;
    ctx.fillText(pageBadge, 14, 126);
    ctx.textAlign = 'center';
    ctx.fillStyle = '#aebace';
    ctx.fillText('8 ACTIVE ENCODERS · PRECISION CLOSE-UP', W * 0.5, 126);
    ctx.textAlign = 'right';
    ctx.fillStyle = '#f8cc58';
    ctx.fillText('LAYOUT: SINGLE | BOARD | CLOSE-UP', W - 14, 126);
    ctx.textAlign = 'left';

    const offset = bank * 8;
    const touched = Array.isArray(state.touched_encoders) ? state.touched_encoders : [];
    let activeTouchIdx = -1;

    for (let col = 0; col < 8; col++) {
      const x0 = col * COL_W;
      const p = params[offset + col] || null;
      const isT = !!touched[col];
      if (isT) activeTouchIdx = col;
      if (col > 0) {
        ctx.fillStyle = '#282e3a';
        ctx.fillRect(x0, 129, 1, 26);
      }
      if (isT) {
        roundRect(ctx, x0 + 2, 129, COL_W - 4, 26, 3);
        ctx.fillStyle = '#161c28';
        ctx.fill();
        ctx.strokeStyle = accent;
        ctx.lineWidth = 1.2;
        ctx.stroke();
      }
      if (!p) {
        ctx.textAlign = 'center';
        ctx.fillStyle = '#525a68';
        ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillText('---', x0 + 60, 145);
        ctx.textAlign = 'left';
        continue;
      }

      // Crisp micro-knob arc
      const kx = x0 + 20;
      const ky = 142;
      const kr = 10;
      const norm = paramNorm(p);
      const startRad = (135 * Math.PI) / 180;
      const endRad = (405 * Math.PI) / 180;
      const valRad = startRad + norm * ((270 * Math.PI) / 180);

      ctx.beginPath();
      ctx.arc(kx, ky, kr, startRad, endRad, false);
      ctx.strokeStyle = '#2c3440';
      ctx.lineWidth = 2.8;
      ctx.lineCap = 'round';
      ctx.stroke();

      if (norm > 0.004) {
        ctx.beginPath();
        ctx.arc(kx, ky, kr, startRad, valRad, false);
        ctx.strokeStyle = accent;
        ctx.lineWidth = 2.8;
        ctx.lineCap = 'round';
        ctx.stroke();
      }

      ctx.beginPath();
      ctx.arc(kx, ky, 6, 0, Math.PI * 2);
      ctx.fillStyle = '#161a22';
      ctx.fill();
      ctx.strokeStyle = '#788292';
      ctx.lineWidth = 1;
      ctx.stroke();

      ctx.beginPath();
      ctx.moveTo(kx, ky);
      ctx.lineTo(kx + Math.cos(valRad) * 5.2, ky + Math.sin(valRad) * 5.2);
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.5;
      ctx.stroke();

      const pname = String(p.n || p.label || p.name || ('P' + (col + 1))).toUpperCase().slice(0, 10);
      const pval = formatParamValue(p).slice(0, 10);
      ctx.fillStyle = isT ? '#ffffff' : '#ced6e2';
      ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(pname, x0 + 35, 138);
      ctx.fillStyle = isT ? accent : '#f4f8ff';
      ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(pval, x0 + 35, 150);
    }

    if (activeTouchIdx >= 0 && params[offset + activeTouchIdx]) {
      drawTouchOverlay(ctx, activeTouchIdx, params[offset + activeTouchIdx], accent);
    }
  }

  function drawCloseupEq(ctx, vp, device, state, accent, bypassed) {
    const x0 = vp.x; const y0 = vp.y; const w = vp.w; const h = vp.h;
    roundRect(ctx, x0, y0, w, h, 4);
    ctx.fillStyle = '#060c18';
    ctx.fill();
    ctx.strokeStyle = '#284a7a';
    ctx.lineWidth = 1;
    ctx.stroke();

    const pl = x0 + 34; const pr = x0 + w - 12; const pt = y0 + 10; const pb = y0 + h - 14;
    const pw = Math.max(40, pr - pl);
    const ph = Math.max(20, pb - pt);
    const midY = pt + ph * 0.5;

    // dB grid lines
    const dbs = [12, 6, 0, -6, -12];
    ctx.font = '700 7.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    for (let i = 0; i < dbs.length; i++) {
      const dbv = dbs[i];
      const gy = midY - (dbv / 15) * (ph * 0.48);
      ctx.strokeStyle = dbv === 0 ? '#366098' : '#182e4e';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(pl, gy); ctx.lineTo(pr, gy);
      ctx.stroke();
      ctx.textAlign = 'right';
      ctx.fillStyle = '#6692c6';
      ctx.fillText(dbv === 0 ? '0dB' : ((dbv > 0 ? '+' : '') + dbv), pl - 4, gy + 3);
    }

    // Logarithmic frequency grid
    const fTicks = [[20, '20'], [50, '50'], [100, '100'], [250, '250'], [500, '500'], [1000, '1k'], [2000, '2k'], [5000, '5k'], [10000, '10k'], [20000, '20k']];
    ctx.textAlign = 'center';
    for (let i = 0; i < fTicks.length; i++) {
      const u = Math.log10(fTicks[i][0] / 20) / 3;
      const gx = pl + u * pw;
      ctx.strokeStyle = '#142846';
      ctx.beginPath();
      ctx.moveTo(gx, pt); ctx.lineTo(gx, pb);
      ctx.stroke();
      ctx.fillStyle = '#6c96ca';
      ctx.fillText(fTicks[i][1], gx, pb + 9);
    }
    ctx.textAlign = 'left';

    const params = (device && device.params) || [];
    const lowDb = clamp(findParam(params, ['low', 'bass', 'sub'], 2.0, 0, false), -15, 15);
    const midDb = clamp(findParam(params, ['mid', 'bell', 'body', 'pres'], -1.0, 1, false), -15, 15);
    const highDb = clamp(findParam(params, ['high', 'treb', 'air', 'shelf'], 2.4, 2, false), -15, 15);
    const hpfHz = clamp(findParam(params, ['hpf', 'lo cut', 'low cut', 'highpass'], 42, null, false), 20, 600);
    const lpfHz = clamp(findParam(params, ['lpf', 'hi cut', 'high cut', 'lowpass'], 18000, null, false), 1200, 20000);
    const midF = clamp(findParam(params, ['mid f', 'freq', 'center'], 1100, null, false), 180, 6500);
    const midQ = clamp(findParam(params, ['q', 'width', 'res'], 1.3, null, false), 0.3, 6.0);

    // Subtle live background FFT analyzer behind EQ curve
    const bgBands = extractBands(state, 36, 0.85, 1.0);
    const bw = pw / 36;
    ctx.fillStyle = 'rgba(42, 128, 224, 0.14)';
    for (let bi = 0; bi < 36; bi++) {
      const bh = bgBands[bi] * ph * 0.55;
      ctx.fillRect(pl + bi * bw + 1, pb - bh, Math.max(2, bw - 2), bh);
    }

    function evalEqDb(freq) {
      const f = Math.max(10, freq);
      const hpf = hpfHz > 22 ? -6 * Math.log2(1 + Math.pow(hpfHz / f, 4)) : 0;
      const lpf = lpfHz < 19500 ? -6 * Math.log2(1 + Math.pow(f / Math.max(500, lpfHz), 4)) : 0;
      const low = lowDb / (1 + Math.pow(f / 120, 2));
      const mid = midDb * Math.exp(-Math.pow(Math.log2(f / midF) * midQ, 2));
      const high = highDb / (1 + Math.pow(5500 / f, 2));
      return clamp(hpf + lpf + low + mid + high, -15, 15);
    }

    const pts = [];
    const steps = 110;
    for (let i = 0; i <= steps; i++) {
      const u = i / steps;
      const f = 20 * Math.pow(1000, u);
      const db = evalEqDb(f);
      pts.push([pl + u * pw, midY - (db / 15) * (ph * 0.48)]);
    }

    // Glowing gradient fill beneath curve
    const fg = ctx.createLinearGradient(0, pt, 0, pb);
    fg.addColorStop(0, bypassed ? 'rgba(130,138,150,0.28)' : hexAlpha(accent, 0.42));
    fg.addColorStop(0.5, bypassed ? 'rgba(130,138,150,0.08)' : hexAlpha(accent, 0.14));
    fg.addColorStop(1, bypassed ? 'rgba(130,138,150,0.26)' : hexAlpha(accent, 0.34));
    ctx.beginPath();
    ctx.moveTo(pl, midY);
    for (let i = 0; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
    ctx.lineTo(pr, midY);
    ctx.closePath();
    ctx.fillStyle = fg;
    ctx.fill();

    // Glowing curve stroke
    ctx.save();
    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      if (i === 0) ctx.moveTo(pts[i][0], pts[i][1]);
      else ctx.lineTo(pts[i][0], pts[i][1]);
    }
    ctx.strokeStyle = bypassed ? '#9ea6b2' : accent;
    ctx.lineWidth = 2.4;
    ctx.stroke();
    ctx.restore();

    // 5 Bright Interactive Band Dots (HPF / LOW / MID / HIGH / LPF)
    const bandDots = [
      { lbl: 'HPF', f: hpfHz, col: '#48e8ff' },
      { lbl: 'LOW', f: 105, col: '#58b6ff' },
      { lbl: 'MID', f: midF, col: '#fcce58' },
      { lbl: 'HIGH', f: 7500, col: '#c088ff' },
      { lbl: 'LPF', f: lpfHz, col: '#ff7660' },
    ];
    ctx.textAlign = 'center';
    ctx.font = '700 7.8px ui-monospace, SFMono-Regular, Menlo, monospace';
    for (let d = 0; d < bandDots.length; d++) {
      const bd = bandDots[d];
      const u = clamp(Math.log10(Math.max(20, bd.f) / 20) / 3, 0, 1);
      const bx = pl + u * pw;
      const by = midY - (evalEqDb(bd.f) / 15) * (ph * 0.48);
      ctx.beginPath();
      ctx.arc(bx, by, 7.5, 0, Math.PI * 2);
      ctx.fillStyle = hexAlpha(bd.col, 0.32);
      ctx.fill();
      ctx.beginPath();
      ctx.arc(bx, by, 4, 0, Math.PI * 2);
      ctx.fillStyle = bd.col;
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.2;
      ctx.stroke();
      const ly = by > pt + 16 ? by - 8 : by + 13;
      ctx.fillStyle = bd.col;
      ctx.fillText(bd.lbl, bx, ly);
    }
    ctx.textAlign = 'left';

    ctx.fillStyle = '#a6d6ff';
    ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(
      'PARAMETRIC EQ CURVE  ·  L ' + (lowDb >= 0 ? '+' : '') + lowDb.toFixed(1) + '  M ' + (midDb >= 0 ? '+' : '') + midDb.toFixed(1) + '  H ' + (highDb >= 0 ? '+' : '') + highDb.toFixed(1) + ' dB',
      pl + 6,
      y0 + 10
    );
  }

  function drawCloseupDynamics(ctx, vp, device, state, accent) {
    const x0 = vp.x; const y0 = vp.y; const w = vp.w; const h = vp.h;
    const splitW = Math.floor(w * 0.5) - 4;
    const params = (device && device.params) || [];
    const thresh = clamp(findParam(params, ['thresh', 'thr'], -18, 0, false), -48, 0);
    const ratio = clamp(findParam(params, ['ratio', 'rat'], 4.0, 1, false), 1, 20);
    const knee = clamp(findParam(params, ['knee', 'soft'], 6.0, null, false), 0, 18);
    const grDb = Math.abs(Number(state && state.gr_db != null ? state.gr_db : 4.2));
    const phase = Number((state && state.phase) || 0);

    // LEFT HALF: Transfer Curve (Input dB vs Output dB Knee Plot)
    roundRect(ctx, x0, y0, splitW, h, 4);
    ctx.fillStyle = '#0e0b08';
    ctx.fill();
    ctx.strokeStyle = '#5c4420';
    ctx.lineWidth = 1;
    ctx.stroke();

    const pl = x0 + 28; const pr = x0 + splitW - 12; const pt = y0 + 14; const pb = y0 + h - 12;
    const pw = Math.max(30, pr - pl);
    const ph = Math.max(20, pb - pt);
    ctx.font = '700 7.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    const dbs = [-48, -36, -24, -12, 0];
    for (let i = 0; i < dbs.length; i++) {
      const db = dbs[i];
      const u = (db + 48) / 48;
      const gx = pl + u * pw;
      const gy = pb - u * ph;
      ctx.strokeStyle = '#261e16';
      ctx.beginPath();
      ctx.moveTo(gx, pt); ctx.lineTo(gx, pb);
      ctx.moveTo(pl, gy); ctx.lineTo(pr, gy);
      ctx.stroke();
      if (db === -48 || db === -24 || db === 0) {
        ctx.fillStyle = '#8e7656';
        ctx.textAlign = 'right';
        ctx.fillText(String(db), pl - 4, gy + 3);
        ctx.textAlign = 'center';
        ctx.fillText(String(db), gx, pb + 9);
      }
    }
    ctx.textAlign = 'left';

    // Unity 1:1 diagonal
    ctx.strokeStyle = '#483e30';
    ctx.beginPath();
    ctx.moveTo(pl, pb); ctx.lineTo(pr, pt);
    ctx.stroke();

    function compOut(inDb) {
      if (knee > 0.2 && inDb >= thresh - knee * 0.5 && inDb <= thresh + knee * 0.5) {
        const d = inDb - thresh + knee * 0.5;
        return inDb + (1 / ratio - 1) * (d * d) / (2 * knee);
      }
      if (inDb > thresh) return thresh + (inDb - thresh) / ratio;
      return inDb;
    }

    const cPts = [];
    const uPts = [];
    for (let i = 0; i <= 64; i++) {
      const u = i / 64;
      const inDb = -48 + u * 48;
      const outDb = clamp(compOut(inDb), -48, 0);
      cPts.push([pl + u * pw, pb - ((outDb + 48) / 48) * ph]);
      uPts.push([pl + u * pw, pb - u * ph]);
    }

    ctx.beginPath();
    for (let i = 0; i < uPts.length; i++) {
      if (i === 0) ctx.moveTo(uPts[i][0], uPts[i][1]);
      else ctx.lineTo(uPts[i][0], uPts[i][1]);
    }
    for (let i = cPts.length - 1; i >= 0; i--) ctx.lineTo(cPts[i][0], cPts[i][1]);
    ctx.closePath();
    ctx.fillStyle = hexAlpha(accent, 0.25);
    ctx.fill();

    ctx.save();
    ctx.beginPath();
    for (let i = 0; i < cPts.length; i++) {
      if (i === 0) ctx.moveTo(cPts[i][0], cPts[i][1]);
      else ctx.lineTo(cPts[i][0], cPts[i][1]);
    }
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2.4;
    ctx.stroke();
    ctx.restore();

    // Threshold knee crosshair + dot
    const tu = (thresh + 48) / 48;
    const tx = pl + tu * pw;
    const ty = pb - ((compOut(thresh) + 48) / 48) * ph;
    ctx.strokeStyle = '#a87a2e';
    ctx.beginPath();
    ctx.moveTo(tx, pt); ctx.lineTo(tx, pb);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(tx, ty, 7, 0, Math.PI * 2);
    ctx.fillStyle = hexAlpha(accent, 0.35);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(tx, ty, 4, 0, Math.PI * 2);
    ctx.fillStyle = '#ffe284';
    ctx.fill();
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 1;
    ctx.stroke();

    // Live operating point
    const liveIn = clamp(thresh + grDb * 1.4 + 4 * Math.sin(phase * 2.4), -44, -2);
    const lu = (liveIn + 48) / 48;
    const lx = pl + lu * pw;
    const ly = pb - ((compOut(liveIn) + 48) / 48) * ph;
    ctx.beginPath();
    ctx.arc(lx, ly, 3.2, 0, Math.PI * 2);
    ctx.fillStyle = '#ff5c4c';
    ctx.fill();

    ctx.fillStyle = accent;
    ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('TRANSFER KNEE  ·  THR ' + thresh.toFixed(1) + 'dB  ·  ' + ratio.toFixed(1) + ':1', x0 + 8, y0 + 10);

    // RIGHT HALF: Live GR Bar + Scrolling Dynamics Trace
    const rx = x0 + splitW + 8;
    const rw = w - splitW - 8;
    roundRect(ctx, rx, y0, rw, h, 4);
    ctx.fillStyle = '#0e0b08';
    ctx.fill();
    ctx.strokeStyle = '#5c4420';
    ctx.stroke();

    ctx.fillStyle = accent;
    ctx.fillText('GAIN REDUCTION  -' + grDb.toFixed(1) + ' dB', rx + 8, y0 + 10);
    ctx.textAlign = 'right';
    ctx.fillStyle = '#b8a07e';
    ctx.fillText('SCROLLING DYNAMICS TRACE', rx + rw - 8, y0 + 10);
    ctx.textAlign = 'left';

    // Segmented GR Bar
    const bx = rx + 8; const by = y0 + 14; const bw = rw - 16; const bh = 13;
    ctx.fillStyle = '#1a1510';
    ctx.fillRect(bx, by, bw, bh);
    ctx.strokeStyle = '#4a3820';
    ctx.strokeRect(bx, by, bw, bh);
    const segs = 32;
    const grNorm = clamp(grDb / 18, 0, 1);
    const litN = Math.round(grNorm * segs);
    const segW = (bw - 4) / segs;
    for (let si = 0; si < segs; si++) {
      const sx = bx + bw - 2 - (si + 1) * segW;
      ctx.fillStyle = si < litN ? (si > 22 ? '#ff4c44' : (si < 12 ? '#fcc642' : accent)) : '#2a221a';
      ctx.fillRect(sx + 1, by + 2, Math.max(2, segW - 2), bh - 4);
    }

    // Scrolling Dynamics Trace
    const tx0 = rx + 8; const ty0 = y0 + 32; const tw = rw - 34; const th = h - 38;
    ctx.fillStyle = '#0a0806';
    ctx.fillRect(tx0, ty0, tw, th);
    ctx.strokeStyle = '#3a2c1c';
    ctx.strokeRect(tx0, ty0, tw, th);

    const gTicks = [[0, '0'], [6, '-6'], [12, '-12'], [18, '-18']];
    ctx.font = '700 7.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.textAlign = 'right';
    for (let i = 0; i < gTicks.length; i++) {
      const gy = ty0 + (gTicks[i][0] / 18) * th;
      ctx.strokeStyle = '#221a12';
      ctx.beginPath();
      ctx.moveTo(tx0 + 1, gy); ctx.lineTo(tx0 + tw - 1, gy);
      ctx.stroke();
      ctx.fillStyle = '#947c5c';
      ctx.fillText(gTicks[i][1], rx + rw - 4, gy + 3);
    }
    ctx.textAlign = 'left';

    const grHist = state && Array.isArray(state.gr_history) && state.gr_history.length >= 4 ? state.gr_history : null;
    const bands = extractBands(state, 48, 1.0, 1.0);
    const inPts = [];
    const grPts = [];
    for (let i = 0; i < 56; i++) {
      const u = i / 55;
      const px = tx0 + u * tw;
      const envV = bands[Math.min(47, Math.floor(u * 47))] * 0.72 + 0.16 * Math.abs(Math.sin(phase * 2.2 + u * 11));
      inPts.push([px, ty0 + th - clamp(envV, 0.05, 0.92) * th]);
      const gv = grHist
        ? Math.abs(Number(grHist[Math.min(grHist.length - 1, Math.floor(u * grHist.length))]) || 0)
        : grDb * (0.45 + 0.55 * Math.pow(Math.abs(Math.sin(phase * 1.9 + u * 8.5)), 1.6));
      grPts.push([px, ty0 + clamp(gv / 18, 0, 1) * th]);
    }

    ctx.beginPath();
    ctx.moveTo(tx0, ty0 + th);
    for (let i = 0; i < inPts.length; i++) ctx.lineTo(inPts[i][0], inPts[i][1]);
    ctx.lineTo(tx0 + tw, ty0 + th);
    ctx.closePath();
    ctx.fillStyle = 'rgba(255, 224, 152, 0.16)';
    ctx.fill();

    ctx.beginPath();
    ctx.moveTo(tx0, ty0);
    for (let i = 0; i < grPts.length; i++) ctx.lineTo(grPts[i][0], grPts[i][1]);
    ctx.lineTo(tx0 + tw, ty0);
    ctx.closePath();
    ctx.fillStyle = 'rgba(255, 118, 48, 0.34)';
    ctx.fill();

    ctx.beginPath();
    for (let i = 0; i < grPts.length; i++) {
      if (i === 0) ctx.moveTo(grPts[i][0], grPts[i][1]);
      else ctx.lineTo(grPts[i][0], grPts[i][1]);
    }
    ctx.strokeStyle = '#ff9c34';
    ctx.lineWidth = 2;
    ctx.stroke();
  }

  function drawCloseupSat(ctx, vp, device, state, accent) {
    const x0 = vp.x; const y0 = vp.y; const w = vp.w; const h = vp.h;
    const splitW = Math.floor(w * 0.5) - 4;
    const params = (device && device.params) || [];
    const drv = findParam(params, ['drive', 'sat', 'gain', 'fuzz', 'dist', 'crunch'], 0.62, 0, true);
    const warm = findParam(params, ['warm', 'bias', 'tube', 'tone', 'even'], 0.48, 1, true);
    const mix = findParam(params, ['mix', 'wet', 'blend'], 1.0, null, true);
    const phase = Number((state && state.phase) || 0);

    // LEFT HALF: Waveshaper Transfer Curve (tanh tube saturation)
    roundRect(ctx, x0, y0, splitW, h, 4);
    ctx.fillStyle = '#12070a';
    ctx.fill();
    ctx.strokeStyle = '#762430';
    ctx.lineWidth = 1;
    ctx.stroke();

    const pl = x0 + 18; const pr = x0 + splitW - 14; const pt = y0 + 15; const pb = y0 + h - 10;
    const pw = Math.max(30, pr - pl); const ph = Math.max(20, pb - pt);
    const midX = pl + pw * 0.5; const midY = pt + ph * 0.5;

    ctx.strokeStyle = '#401820';
    ctx.beginPath();
    ctx.moveTo(pl, midY); ctx.lineTo(pr, midY);
    ctx.moveTo(midX, pt); ctx.lineTo(midX, pb);
    ctx.stroke();
    ctx.strokeStyle = '#52262e';
    ctx.beginPath();
    ctx.moveTo(pl, pb); ctx.lineTo(pr, pt);
    ctx.stroke();

    const k = 1 + drv * 7.5;
    const bias = warm * 0.28;
    const normDiv = Math.max(0.25, Math.tanh(k));
    function shape(x) {
      const yw = (Math.tanh(k * (x + bias)) - Math.tanh(k * bias)) / normDiv;
      return clamp(x * (1 - mix) + yw * mix, -1, 1);
    }

    const pts = [];
    const dryPts = [];
    for (let i = 0; i <= 64; i++) {
      const ux = (i / 64) * 2 - 1;
      const px = pl + (i / 64) * pw;
      pts.push([px, midY - shape(ux) * (ph * 0.46)]);
      dryPts.push([px, midY - ux * (ph * 0.46)]);
    }

    ctx.beginPath();
    for (let i = 0; i < dryPts.length; i++) {
      if (i === 0) ctx.moveTo(dryPts[i][0], dryPts[i][1]);
      else ctx.lineTo(dryPts[i][0], dryPts[i][1]);
    }
    for (let i = pts.length - 1; i >= 0; i--) ctx.lineTo(pts[i][0], pts[i][1]);
    ctx.closePath();
    ctx.fillStyle = 'rgba(255, 84, 88, 0.24)';
    ctx.fill();

    ctx.save();
    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      if (i === 0) ctx.moveTo(pts[i][0], pts[i][1]);
      else ctx.lineTo(pts[i][0], pts[i][1]);
    }
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2.4;
    ctx.stroke();
    ctx.restore();

    const sigX = 0.72 * Math.sin(phase * 3.1);
    const sx = midX + sigX * (pw * 0.5);
    const sy = midY - shape(sigX) * (ph * 0.46);
    ctx.beginPath();
    ctx.arc(sx, sy, 7, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(255, 168, 92, 0.36)';
    ctx.fill();
    ctx.beginPath();
    ctx.arc(sx, sy, 3.8, 0, Math.PI * 2);
    ctx.fillStyle = '#ffe8ba';
    ctx.fill();

    ctx.fillStyle = '#ff948a';
    ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('WAVESHAPER · TANH TUBE  ·  DRV ' + Math.round(drv * 100) + '%  WARM ' + Math.round(warm * 100) + '%', x0 + 8, y0 + 10);

    // RIGHT HALF: Harmonic Overtones Spectrum Bars (H1..H8)
    const rx = x0 + splitW + 8;
    const rw = w - splitW - 8;
    roundRect(ctx, rx, y0, rw, h, 4);
    ctx.fillStyle = '#12070a';
    ctx.fill();
    ctx.strokeStyle = '#762430';
    ctx.stroke();

    ctx.fillStyle = '#ff948a';
    ctx.fillText('HARMONIC OVERTONES (H1–H8)', rx + 8, y0 + 10);
    ctx.textAlign = 'right';
    ctx.fillStyle = '#fcc662';
    ctx.fillText('ODD: DRIVE · EVEN: WARMTH', rx + rw - 8, y0 + 10);
    ctx.textAlign = 'left';

    const hl = rx + 14; const hr = rx + rw - 14; const ht = y0 + 17; const hb = y0 + h - 14;
    const hw = Math.max(40, hr - hl); const hh = Math.max(20, hb - ht);
    for (let g = 1; g <= 4; g++) {
      const gy = hb - (g / 4) * hh;
      ctx.strokeStyle = '#30141a';
      ctx.beginPath();
      ctx.moveTo(hl, gy); ctx.lineTo(hr, gy);
      ctx.stroke();
    }

    const slotW = hw / 8;
    ctx.textAlign = 'center';
    ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    for (let hi = 0; hi < 8; hi++) {
      const hNum = hi + 1;
      const isEven = hNum % 2 === 0;
      let mag;
      if (hNum === 1) mag = 0.92;
      else if (isEven) mag = clamp(0.10 + warm * 0.85 / Math.pow(hNum * 0.55, 1.15), 0.06, 0.92);
      else mag = clamp(0.14 + drv * 0.92 / Math.pow(hNum * 0.52, 1.1), 0.08, 0.96);
      mag = clamp(mag + 0.05 * Math.sin(phase * 3.4 + hi * 0.9), 0.05, 0.98);

      const bx = hl + hi * slotW + 5;
      const bw = Math.max(8, slotW - 10);
      const bh = Math.max(3, Math.round(mag * hh));
      const by = hb - bh;
      const col = isEven ? '#fcba3e' : '#ff5256';
      const dim = isEven ? '#845218' : '#8e1c24';

      ctx.fillStyle = hexAlpha(col, 0.22);
      ctx.fillRect(bx - 2, by - 1, bw + 4, bh + 1);
      ctx.fillStyle = dim;
      ctx.fillRect(bx, by, bw, bh);
      ctx.fillStyle = col;
      ctx.fillRect(bx, by, bw, Math.max(4, Math.floor(bh * 0.52)));
      ctx.fillStyle = '#fff4f0';
      ctx.fillRect(bx, Math.max(ht, by - 2), bw, 2);
      ctx.fillStyle = col;
      ctx.fillText('H' + hNum, bx + bw * 0.5, hb + 9);
    }
    ctx.textAlign = 'left';
  }

  function drawCloseupSpace(ctx, vp, device, state, accent, category) {
    const x0 = vp.x; const y0 = vp.y; const w = vp.w; const h = vp.h;
    const isRev = category === 'reverb';
    roundRect(ctx, x0, y0, w, h, 4);
    ctx.fillStyle = isRev ? '#05120d' : '#051014';
    ctx.fill();
    ctx.strokeStyle = isRev ? '#206c4a' : '#1e6672';
    ctx.lineWidth = 1;
    ctx.stroke();

    const params = (device && device.params) || [];
    const decayN = findParam(params, ['decay', 'time', 'tail', 'length'], 0.55, 0, true);
    const roomN = findParam(params, ['room', 'size', 'space', 'spread'], 0.62, 1, true);
    const fbN = findParam(params, ['feed', 'fb', 'regen', 'damp'], 0.52, 2, true);
    const wetN = findParam(params, ['wet', 'mix', 'dry'], 0.42, 3, true);
    const phase = Number((state && state.phase) || 0);

    const pl = x0 + 26; const pr = x0 + w - 14; const pt = y0 + 15; const pb = y0 + h - 13;
    const pw = Math.max(40, pr - pl); const ph = Math.max(20, pb - pt);
    const midY = pt + ph * 0.5;
    const amp = ph * 0.46;

    ctx.strokeStyle = '#266256';
    ctx.beginPath();
    ctx.moveTo(pl, midY); ctx.lineTo(pr, midY);
    ctx.stroke();

    ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.textAlign = 'center';
    ctx.fillStyle = '#66f4c6';
    ctx.fillText('L', x0 + 14, pt + 12);
    ctx.fillStyle = '#52e0ff';
    ctx.fillText('R', x0 + 14, pb - 4);

    const tMarks = [[0.0, '0ms'], [0.16, '1/8'], [0.33, '1/4'], [0.50, '1/2'], [0.68, '1 BAR'], [0.85, '2B'], [1.0, 'TAIL']];
    for (let i = 0; i < tMarks.length; i++) {
      const gx = pl + tMarks[i][0] * pw;
      ctx.strokeStyle = '#123830';
      ctx.beginPath();
      ctx.moveTo(gx, pt); ctx.lineTo(gx, pb);
      ctx.stroke();
      ctx.fillStyle = '#70baa8';
      ctx.fillText(tMarks[i][1], gx, pb + 9);
    }
    ctx.textAlign = 'left';

    const tau = 0.16 + 0.45 * decayN + 0.35 * roomN;
    const scale = 0.35 + 0.65 * Math.max(0.25, wetN);
    const topPts = [];
    const botPts = [];
    for (let i = 0; i <= 100; i++) {
      const u = i / 100;
      const env = Math.exp(-u / tau) * scale;
      const shimmer = 1 + 0.08 * Math.sin(u * 26 - phase * 2.2);
      const px = pl + u * pw;
      topPts.push([px, midY - clamp(env * shimmer, 0, 1) * amp]);
      botPts.push([px, midY + clamp(env * (2 - shimmer), 0, 1) * amp]);
    }

    ctx.beginPath();
    for (let i = 0; i < topPts.length; i++) {
      if (i === 0) ctx.moveTo(topPts[i][0], topPts[i][1]);
      else ctx.lineTo(topPts[i][0], topPts[i][1]);
    }
    for (let i = botPts.length - 1; i >= 0; i--) ctx.lineTo(botPts[i][0], botPts[i][1]);
    ctx.closePath();
    ctx.fillStyle = hexAlpha(accent, 0.24);
    ctx.fill();

    // Diffuse reflection density micro-spikes
    ctx.strokeStyle = hexAlpha(accent, 0.36);
    ctx.lineWidth = 1;
    for (let ri = 0; ri < 52; ri++) {
      const u = ri / 52;
      const rx = pl + u * pw;
      const env = Math.exp(-u / tau) * scale;
      const hl = env * (0.28 + 0.68 * Math.abs(Math.sin(ri * 3.7 + phase * 1.1))) * amp;
      const hr = env * (0.28 + 0.68 * Math.abs(Math.cos(ri * 4.3 - phase * 1.2))) * amp;
      ctx.beginPath();
      ctx.moveTo(rx, midY - hl); ctx.lineTo(rx, midY + hr);
      ctx.stroke();
    }

    ctx.beginPath();
    for (let i = 0; i < topPts.length; i++) {
      if (i === 0) ctx.moveTo(topPts[i][0], topPts[i][1]);
      else ctx.lineTo(topPts[i][0], topPts[i][1]);
    }
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.beginPath();
    for (let i = 0; i < botPts.length; i++) {
      if (i === 0) ctx.moveTo(botPts[i][0], botPts[i][1]);
      else ctx.lineTo(botPts[i][0], botPts[i][1]);
    }
    ctx.strokeStyle = '#4ce0f8';
    ctx.lineWidth = 1.8;
    ctx.stroke();

    // Stereo Tap-Delay Echo Grid
    const tapSpacing = 0.055 + (1 - roomN * 0.55) * 0.065;
    const fbGain = 0.52 + fbN * 0.38;
    for (let ti = 0; ti < 12; ti++) {
      const tu = 0.03 + ti * tapSpacing;
      if (tu > 0.98) break;
      const tx = pl + tu * pw;
      const th = Math.max(4, Math.pow(fbGain, ti) * amp * (0.55 + 0.45 * wetN));
      const isLeft = ti % 2 === 0;
      const tcol = isLeft ? '#9effce' : '#60e8ff';
      const ty = isLeft ? midY - th : midY + th;
      ctx.strokeStyle = tcol;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(tx, midY); ctx.lineTo(tx, ty);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(tx, ty, 5, 0, Math.PI * 2);
      ctx.fillStyle = hexAlpha(tcol, 0.36);
      ctx.fill();
      ctx.beginPath();
      ctx.arc(tx, ty, 2.5, 0, Math.PI * 2);
      ctx.fillStyle = '#ffffff';
      ctx.fill();
    }

    const decayS = 0.3 + decayN * 7.7;
    ctx.fillStyle = '#a8fada';
    ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(
      'IMPULSE DECAY & STEREO TAP ECHO GRID  ·  DECAY ' + decayS.toFixed(1) + 's  ·  ROOM ' + Math.round(roomN * 100) + '%  ·  FB ' + Math.round(fbN * 100) + '%  ·  WET ' + Math.round(wetN * 100) + '%',
      pl + 4,
      y0 + 10
    );
  }

  function drawCloseupCrtFilter(ctx, vp, device, state, accent) {
    const x0 = vp.x; const y0 = vp.y; const w = vp.w; const h = vp.h;
    const leftW = Math.floor(w * 0.59);
    const params = (device && device.params) || [];
    const phase = Number((state && state.phase) || 0);

    // LEFT 60%: P31 Phosphor Dual-Trace CRT Oscilloscope
    roundRect(ctx, x0, y0, leftW, h, 4);
    ctx.fillStyle = P31_BG;
    ctx.fill();
    ctx.strokeStyle = P31_GRID;
    ctx.lineWidth = 1;
    ctx.stroke();

    const cx0 = x0 + 4; const cy0 = y0 + 13; const sw = Math.max(40, leftW - 8); const sh = Math.max(20, h - 16);
    const midY = cy0 + sh * 0.5;
    for (let gx = 1; gx < 8; gx++) {
      const px = cx0 + (sw * gx) / 8;
      ctx.strokeStyle = '#10361e';
      ctx.beginPath();
      ctx.moveTo(px, cy0); ctx.lineTo(px, cy0 + sh);
      ctx.stroke();
    }
    for (let gy = 1; gy < 4; gy++) {
      const py = cy0 + (sh * gy) / 4;
      ctx.strokeStyle = gy === 2 ? '#18522c' : '#0e301a';
      ctx.beginPath();
      ctx.moveTo(cx0, py); ctx.lineTo(cx0 + sw, py);
      ctx.stroke();
    }

    const samples = state && Array.isArray(state.scope) && state.scope.length >= 8 ? state.scope : null;
    const amp = sh * 0.43;
    const tr1 = [];
    const tr2 = [];
    for (let i = 0; i <= 100; i++) {
      const u = i / 100;
      const px = cx0 + u * sw;
      let s1; let s2;
      if (samples) {
        const idx = Math.min(samples.length - 1, Math.floor(u * samples.length));
        s1 = clamp(samples[idx], -1, 1);
        s2 = clamp(Number(samples[(idx + Math.floor(samples.length / 4)) % samples.length]) * 0.72, -1, 1);
      } else {
        const ang = u * Math.PI * 6 + phase * 1.4;
        s1 = 0.64 * Math.sin(ang) + 0.24 * Math.sin(ang * 2.02 + 0.6) + 0.12 * Math.sin(ang * 3);
        s2 = 0.52 * Math.cos(ang * 0.5 - phase * 0.7) + 0.28 * Math.sin(ang * 1.5 + 1.1);
      }
      tr1.push([px, midY - s1 * amp]);
      tr2.push([px, midY - s2 * amp]);
    }

    const ch2Col = accent === P31_CORE ? '#48e0ff' : accent;
    ctx.beginPath();
    for (let i = 0; i < tr2.length; i++) {
      if (i === 0) ctx.moveTo(tr2[i][0], tr2[i][1]);
      else ctx.lineTo(tr2[i][0], tr2[i][1]);
    }
    ctx.strokeStyle = hexAlpha(ch2Col, 0.82);
    ctx.lineWidth = 1.6;
    ctx.stroke();

    ctx.save();
    ctx.beginPath();
    for (let i = 0; i < tr1.length; i++) {
      if (i === 0) ctx.moveTo(tr1[i][0], tr1[i][1]);
      else ctx.lineTo(tr1[i][0], tr1[i][1]);
    }
    ctx.strokeStyle = P31_CORE;
    ctx.lineWidth = 2.2;
    ctx.stroke();
    ctx.restore();

    ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillStyle = P31_HOT;
    ctx.fillText('CH1 P31 PHOSPHOR CRT', x0 + 8, y0 + 10);
    ctx.textAlign = 'right';
    ctx.fillStyle = ch2Col;
    ctx.fillText('CH2 MOD/PHASE', x0 + leftW - 8, y0 + 10);
    ctx.textAlign = 'left';

    // RIGHT 40%: Live Filter Resonance Plot
    const fx = x0 + leftW + 8;
    const fwBox = w - leftW - 8;
    roundRect(ctx, fx, y0, fwBox, h, 4);
    ctx.fillStyle = '#070d0c';
    ctx.fill();
    ctx.strokeStyle = '#245644';
    ctx.stroke();

    const fl = fx + 10; const fr = fx + fwBox - 10; const ft = y0 + 16; const fb = y0 + h - 12;
    const fw = Math.max(30, fr - fl); const fh = Math.max(20, fb - ft);
    const baseY = ft + fh * 0.52;

    const cutoffRaw = findParam(params, ['cut', 'freq', 'filt', 'tone', 'lp'], -1, 0, false);
    const cutoffN = findParam(params, ['cut', 'freq', 'filt', 'tone', 'lp'], 0.58, 0, true);
    const resoN = findParam(params, ['res', 'q', 'peak', 'emph', 'drive'], 0.46, 1, true);
    const fc = cutoffRaw >= 25 ? clamp(cutoffRaw, 40, 18000) : (60 * Math.pow(16000 / 60, cutoffN));
    const qVal = 0.65 + resoN * 5.8;

    for (let gx = 1; gx < 5; gx++) {
      const px = fl + (fw * gx) / 5;
      ctx.strokeStyle = '#123026';
      ctx.beginPath();
      ctx.moveTo(px, ft); ctx.lineTo(px, fb);
      ctx.stroke();
    }
    ctx.strokeStyle = '#1c4838';
    ctx.beginPath();
    ctx.moveTo(fl, baseY); ctx.lineTo(fr, baseY);
    ctx.stroke();

    const fPts = [];
    for (let i = 0; i <= 64; i++) {
      const u = i / 64;
      const f = 20 * Math.pow(1000, u);
      const r = f / Math.max(20, fc);
      const mag = 1 / Math.sqrt(Math.pow(1 - r * r, 2) + Math.pow(r / qVal, 2));
      const db = clamp(20 * Math.log10(Math.max(1e-4, mag)), -24, 18);
      const py = clamp(baseY - (db / 22) * (fh * 0.5), ft + 2, fb - 1);
      fPts.push([fl + u * fw, py]);
    }

    ctx.beginPath();
    ctx.moveTo(fl, fb);
    for (let i = 0; i < fPts.length; i++) ctx.lineTo(fPts[i][0], fPts[i][1]);
    ctx.lineTo(fr, fb);
    ctx.closePath();
    ctx.fillStyle = hexAlpha(accent, 0.26);
    ctx.fill();

    ctx.save();
    ctx.beginPath();
    for (let i = 0; i < fPts.length; i++) {
      if (i === 0) ctx.moveTo(fPts[i][0], fPts[i][1]);
      else ctx.lineTo(fPts[i][0], fPts[i][1]);
    }
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2.2;
    ctx.stroke();
    ctx.restore();

    const cu = clamp(Math.log10(fc / 20) / 3, 0, 1);
    const cx = fl + cu * fw;
    const peakDb = clamp(20 * Math.log10(Math.max(0.7, qVal)), -12, 18);
    const cy = clamp(baseY - (peakDb / 22) * (fh * 0.5), ft + 4, fb - 4);
    ctx.strokeStyle = hexAlpha(accent, 0.5);
    ctx.beginPath();
    ctx.moveTo(cx, ft); ctx.lineTo(cx, fb);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(cx, cy, 6.5, 0, Math.PI * 2);
    ctx.fillStyle = hexAlpha(accent, 0.4);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(cx, cy, 3.2, 0, Math.PI * 2);
    ctx.fillStyle = '#ffffff';
    ctx.fill();

    const fcTxt = fc >= 1000 ? (fc / 1000).toFixed(1) + 'kHz' : Math.round(fc) + 'Hz';
    ctx.fillStyle = accent;
    ctx.fillText('FILTER RESO  ·  ' + fcTxt + '  Q ' + Math.round(resoN * 100) + '%', fx + 8, y0 + 10);
  }

  /* ── Mode 2: Push 3 On-Screen Hardware Options Menu Overlay ── */
  function drawOptionsOverlay(ctx, state) {
    ctx.save();
    // Translucent dark hardware glass scrim below 19px top strip
    ctx.fillStyle = 'rgba(5, 7, 12, 0.84)';
    ctx.fillRect(0, 19, W, H - 19);

    roundRect(ctx, 6, 22, W - 12, H - 26, 6);
    ctx.fillStyle = 'rgba(11, 14, 21, 0.94)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(88, 182, 255, 0.82)';
    ctx.lineWidth = 1.2;
    ctx.stroke();

    ctx.fillStyle = 'rgba(168, 214, 255, 0.5)';
    ctx.fillRect(12, 23, W - 24, 1);

    const dev = resolveActiveDevice(state);
    const track = String((state && state.track_name) || 'Master').toUpperCase().slice(0, 14);
    const dname = String(dev.name || 'DEVICE').toUpperCase().slice(0, 18);

    ctx.beginPath();
    ctx.arc(19, 33, 4, 0, Math.PI * 2);
    ctx.fillStyle = '#58b6ff';
    ctx.fill();
    ctx.fillStyle = '#f2f8ff';
    ctx.font = '800 10px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText('PUSH 3 OPTIONS MENU  ·  ' + track + ' / ' + dname, 28, 36);

    // Vivid mini rainbow FFT pocket in header
    drawMiniRainbowFft(ctx, 486, 25, 168, 15, state, { bars: 16 });

    ctx.textAlign = 'right';
    ctx.fillStyle = '#fcce58';
    ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('TURN KNOBS 1–8 · [OPTIONS] CLOSE', W - 16, 36);
    ctx.textAlign = 'left';

    ctx.fillStyle = '#2c3648';
    ctx.fillRect(10, 42, W - 20, 1);

    const items = resolveOptionsItems(state);
    const touched = (state && Array.isArray(state.touched_encoders)) ? state.touched_encoders : [];

    for (let i = 0; i < 8; i++) {
      const it = items[i];
      const x0 = i * COL_W + 6;
      const tw = COL_W - 12;
      const y0 = 46;
      const th = 105;
      const cx = x0 + tw * 0.5;
      const isT = !!touched[i];

      roundRect(ctx, x0, y0, tw, th, 5);
      ctx.fillStyle = isT ? 'rgba(22, 28, 40, 0.98)' : 'rgba(15, 19, 28, 0.95)';
      ctx.fill();
      ctx.strokeStyle = isT ? it.accent : '#303a4c';
      ctx.lineWidth = isT ? 2 : 1;
      ctx.stroke();

      // Top accent bar
      ctx.fillStyle = it.accent;
      ctx.fillRect(x0 + 3, y0 + 2, tw - 6, 3);

      // Encoder tag & option name
      ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillStyle = hexAlpha(it.accent, 0.85);
      ctx.fillText('E' + (i + 1), x0 + 6, y0 + 16);
      ctx.textAlign = 'center';
      ctx.fillStyle = '#d0daea';
      ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(it.name, cx + 4, y0 + 16);

      // Bold current value readout
      ctx.fillStyle = isT ? '#ffffff' : it.accent;
      ctx.font = '800 14.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(String(it.value).slice(0, 10), cx, y0 + 50);

      if (Array.isArray(it.choices)) {
        const nCh = it.choices.length;
        const shortMap = {
          SINGLE: 'SGL', BOARD: 'BRD', 'CLOSE-UP': 'CLS',
          ACTIVE: 'ACTIVE', BYPASSED: 'BYPASS',
          SERIES: 'SERIES', 'A/B SPLIT': 'A/B SPL',
          AUTO: 'AUTO', FILTER: 'FLT', XFADE: 'XFD', SPEED: 'SPD',
          'IN 1': 'IN1', 'IN 2': 'IN2', 'ST 1+2': 'ST', SYNTH: 'SYN',
          LEARN: 'LRN', OFF: 'OFF',
        };
        if (nCh <= 2) {
          const pw = Math.floor((tw - 14) / 2);
          for (let ci = 0; ci < nCh; ci++) {
            const px = x0 + 5 + ci * (pw + 4);
            const active = it.choices[ci] === it.value;
            roundRect(ctx, px, y0 + th - 30, pw, 22, 3);
            ctx.fillStyle = active ? hexAlpha(it.accent, 0.88) : '#181c26';
            ctx.fill();
            ctx.strokeStyle = active ? it.accent : '#384050';
            ctx.lineWidth = 1;
            ctx.stroke();
            ctx.fillStyle = active ? '#080a0e' : '#8e98aa';
            ctx.font = '700 7.5px ui-monospace, SFMono-Regular, Menlo, monospace';
            ctx.fillText(shortMap[it.choices[ci]] || it.choices[ci].slice(0, 6), px + pw * 0.5, y0 + th - 16);
          }
        } else {
          const rowTxt = it.choices.map((c) => shortMap[c] || c.slice(0, 4)).join('·');
          ctx.fillStyle = '#9ca8bc';
          ctx.font = '700 7.5px ui-monospace, SFMono-Regular, Menlo, monospace';
          ctx.fillText(rowTxt, cx, y0 + th - 26);
          const segW = (tw - 16) / Math.max(1, nCh);
          for (let ci = 0; ci < nCh; ci++) {
            const dx = x0 + 8 + ci * segW;
            const active = it.choices[ci] === it.value;
            roundRect(ctx, dx, y0 + th - 17, Math.max(6, segW - 4), 9, 2);
            ctx.fillStyle = active ? it.accent : '#222834';
            ctx.fill();
          }
        }
      } else {
        if (it.sub) {
          ctx.fillStyle = '#a4b0c4';
          ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
          ctx.fillText(String(it.sub).slice(0, 14), cx, y0 + th - 26);
        }
        const bx = x0 + 8;
        const bw = tw - 16;
        roundRect(ctx, bx, y0 + th - 18, bw, 10, 3);
        ctx.fillStyle = '#1a202c';
        ctx.fill();
        ctx.strokeStyle = '#364052';
        ctx.lineWidth = 1;
        ctx.stroke();
        const fw = Math.round((bw - 2) * clamp(it.norm != null ? it.norm : 0.5, 0, 1));
        if (fw > 0) {
          roundRect(ctx, bx + 1, y0 + th - 17, fw, 8, 2);
          ctx.fillStyle = it.accent;
          ctx.fill();
        }
      }
      ctx.textAlign = 'left';
    }
    ctx.restore();
  }

  /* ── Mode 3: Full-Spectrum 960x160 Rainbow Audio Visualizer ── */
  function drawVisHudTag(ctx, title, cfg) {
    const txt = title + (cfg.mirror ? '  ·  MIRROR' : '');
    roundRect(ctx, 8, 4, 268, 15, 3);
    ctx.fillStyle = 'rgba(6, 8, 14, 0.78)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(72, 86, 112, 0.78)';
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = '#f0f6ff';
    ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(txt.slice(0, 34), 14, 14.5);
  }

  function renderVisualizer(ctx, state) {
    const cfg = resolveVisualizerCfg(state);
    if (cfg.style === 'spiral') renderVisSpiral(ctx, state, cfg);
    else if (cfg.style === 'plasma') renderVisPlasma(ctx, state, cfg);
    else if (cfg.style === 'vu') renderVisVu(ctx, state, cfg);
    else if (cfg.style === 'ripple') renderVisRipple(ctx, state, cfg);
    else renderVisSpectrum(ctx, state, cfg);
  }

  function renderVisSpectrum(ctx, state, cfg) {
    ctx.fillStyle = '#05060b';
    ctx.fillRect(0, 0, W, H);

    const vis = (state && state.visualizer) || {};
    let bands = extractBands(state, 48, cfg.gain, cfg.speed);
    if (cfg.mirror) {
      const half = bands.slice(0, 24);
      bands = half.slice().reverse().concat(half);
    }
    const rawPeaks = Array.isArray(vis.peaks) ? vis.peaks : null;

    const floorY = 124;
    const topY = 14;
    const maxH = floorY - topY;
    const reflH = 30;

    for (let g = 1; g <= 4; g++) {
      const gy = floorY - (g / 4) * maxH;
      ctx.strokeStyle = '#121622';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(8, gy); ctx.lineTo(W - 8, gy);
      ctx.stroke();
    }
    ctx.fillStyle = '#38445c';
    ctx.fillRect(8, floorY + 1, W - 16, 1);

    const marginX = 12;
    const step = (W - marginX * 2) / 48;
    const bw = Math.max(8, Math.floor(step) - 4);

    for (let i = 0; i < 48; i++) {
      const bx = Math.round(marginX + i * step + 2);
      const hue = (i / 48 + cfg.hueShift) % 1;
      const rgb = hsvToRgb(hue, cfg.sat, cfg.bright);
      const v = bands[i];
      const pk = rawPeaks && rawPeaks[i] != null
        ? clamp(Number(rawPeaks[i]) * cfg.gain, v, 1)
        : clamp(v + 0.04 + cfg.decay * 0.07, 0.06, 1);
      const bh = Math.max(3, Math.round(v * maxH));
      const by = floorY - bh;

      // Soft rainbow outer glow
      ctx.fillStyle = rgba(rgb, 0.22);
      ctx.fillRect(bx - 2, by - 2, bw + 4, bh + 2);

      // Vertical bar gradient
      const bg = ctx.createLinearGradient(0, by, 0, floorY);
      bg.addColorStop(0, rgba([Math.min(255, rgb[0] + 70), Math.min(255, rgb[1] + 70), Math.min(255, rgb[2] + 70)], 1));
      bg.addColorStop(0.28, rgba(rgb, 1));
      bg.addColorStop(1, rgba(rgb, 0.45));
      ctx.fillStyle = bg;
      ctx.fillRect(bx, by, bw, bh);

      // Crisp white peak-hold cap
      const pky = Math.max(topY, floorY - Math.round(pk * maxH));
      ctx.fillStyle = rgba(rgb, 0.45);
      ctx.fillRect(bx - 1, pky - 1, bw + 2, 4);
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(bx, pky, bw, 2);

      // Reflection glow below floor line
      const rh = Math.max(2, Math.round(v * reflH));
      const rg = ctx.createLinearGradient(0, floorY + 3, 0, floorY + 3 + rh);
      rg.addColorStop(0, rgba(rgb, 0.46));
      rg.addColorStop(1, rgba(rgb, 0.02));
      ctx.fillStyle = rg;
      ctx.fillRect(bx, floorY + 3, bw, rh);
    }

    drawVisHudTag(ctx, 'RAINBOW SPECTRUM · 48-BAND FFT', cfg);
  }

  function renderVisSpiral(ctx, state, cfg) {
    ctx.fillStyle = '#05050c';
    ctx.fillRect(0, 0, W, H);

    const bands = extractBands(state, 48, cfg.gain, cfg.speed);
    let bass = 0;
    for (let i = 0; i < 8; i++) bass += bands[i];
    bass /= 8;
    const t = cfg.phase * Math.max(0.15, cfg.speed);

    const centers = cfg.mirror ? [[W * 0.28, H * 0.5], [W * 0.72, H * 0.5]] : [[W * 0.5, H * 0.5]];
    const scaleX = cfg.mirror ? 0.54 : 1.0;

    for (let ci = 0; ci < centers.length; ci++) {
      const cx = centers[ci][0];
      const cy = centers[ci][1];

      for (let ri = 0; ri < 5; ri++) {
        const rrx = (28 + ri * 84 + bass * 32) * scaleX;
        const rry = 14 + ri * 17 + bass * 10;
        const rcol = hsvToRgb((cfg.hueShift + ri * 0.16 + t * 0.08) % 1, cfg.sat, cfg.bright * 0.72);
        drawEllipsePath(ctx, cx, cy, rrx, rry);
        ctx.strokeStyle = rgba(rcol, 0.24);
        ctx.lineWidth = 2;
        ctx.stroke();
      }

      const arms = 6;
      const segs = 44;
      for (let a = 0; a < arms; a++) {
        const armAng = (a / arms) * Math.PI * 2 + t * 1.3;
        let px0 = 0; let py0 = 0;
        for (let s = 0; s < segs; s++) {
          const u = s / (segs - 1);
          const bv = bands[Math.min(47, s)];
          const theta = armAng + u * 5.2 + bv * 0.45;
          const rx = (10 + u * (450 + bass * 75)) * scaleX;
          const ry = 5 + u * (74 + bass * 22);
          const px = cx + Math.cos(theta) * rx;
          const py = cy + Math.sin(theta) * ry;
          if (s > 0) {
            const hue = ((((u * 0.85 + a / arms + cfg.hueShift - t * 0.12) % 1) + 1) % 1);
            const col = hsvToRgb(hue, cfg.sat, cfg.bright);
            const lw = Math.max(1.8, 1.5 + bv * 4.0);
            ctx.beginPath();
            ctx.moveTo(px0, py0); ctx.lineTo(px, py);
            ctx.strokeStyle = rgba(col, 0.36);
            ctx.lineWidth = lw + 4;
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(px0, py0); ctx.lineTo(px, py);
            ctx.strokeStyle = rgba(col, 1);
            ctx.lineWidth = lw;
            ctx.stroke();
          }
          px0 = px; py0 = py;
        }
      }

      const coreR = 12 + bass * 18;
      const coreRgb = hsvToRgb((cfg.hueShift + t * 0.18) % 1, cfg.sat, cfg.bright);
      drawEllipsePath(ctx, cx, cy, coreR * 2.2, coreR * 1.4);
      ctx.fillStyle = rgba(coreRgb, 0.34);
      ctx.fill();
      drawEllipsePath(ctx, cx, cy, coreR, coreR * 0.72);
      ctx.fillStyle = rgba(coreRgb, 1);
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.6;
      ctx.stroke();
    }

    drawVisHudTag(ctx, 'HYPNOMIX RAINBOW SPIRAL', cfg);
  }

  function renderVisPlasma(ctx, state, cfg) {
    const bands = extractBands(state, 48, cfg.gain, cfg.speed);
    let lowE = 0; let midE = 0; let hiE = 0;
    for (let i = 0; i < 12; i++) lowE += bands[i];
    for (let i = 12; i < 30; i++) midE += bands[i];
    for (let i = 30; i < 48; i++) hiE += bands[i];
    lowE /= 12; midE /= 18; hiE /= 18;
    const t = cfg.phase * Math.max(0.15, cfg.speed);

    // Pure Canvas 2D plasma interference grid (80 x 20 cells -> silky, fast, VM-safe)
    const cols = 80;
    const rows = 20;
    const cw = W / cols;
    const ch = H / rows;
    for (let r = 0; r < rows; r++) {
      const y = (r + 0.5) / rows;
      const w2 = Math.sin(y * (4.8 + midE * 2.5) - t * 1.1);
      for (let c = 0; c < cols; c++) {
        let x = (c + 0.5) / cols;
        if (cfg.mirror) x = Math.abs(x - 0.5) * 2;
        const w1 = Math.sin(x * (7.5 + lowE * 3.0) + t * 1.4);
        const w3 = Math.sin((x * 5.2 + y * 3.6) + t * 0.9);
        const dist = Math.sqrt(Math.pow((x - 0.5) * 2.8, 2) + Math.pow((y - 0.5) * 1.6, 2));
        const w4 = Math.sin(dist * (6.2 + hiE * 3.5) - t * 1.9);
        const field = (w1 + w2 + w3 + w4) * 0.25;
        const hue = ((((field * 0.55 + x * 0.35 + cfg.hueShift + t * 0.05) % 1) + 1) % 1);
        const val = clamp((0.38 + 0.52 * (0.5 + 0.5 * Math.sin(field * Math.PI)) + lowE * 0.18) * cfg.bright, 0.12, 1.0);
        const rgb = hsvToRgb(hue, cfg.sat, val);
        ctx.fillStyle = rgba(rgb, 1);
        ctx.fillRect(Math.floor(c * cw), Math.floor(r * ch), Math.ceil(cw) + 1, Math.ceil(ch) + 1);
      }
    }

    // Luminous audio-reactive harmonic interference wave ribbons
    for (let wi = 0; wi < 4; wi++) {
      const wAmp = 18 + (wi % 2 === 0 ? lowE : midE) * 44;
      const yBase = 34 + wi * 30;
      const rcol = hsvToRgb((cfg.hueShift + wi * 0.22 + 0.5) % 1, 0.75, 1.0);
      ctx.beginPath();
      for (let xi = 0; xi <= W; xi += 12) {
        const u = xi / W;
        const bu = bands[Math.min(47, Math.floor(u * 47))];
        const yy = clamp(yBase + Math.sin(u * (8 + wi * 2.2) + t * (1.2 + wi * 0.35)) * wAmp * (0.55 + bu * 0.65), 6, H - 6);
        if (xi === 0) ctx.moveTo(xi, yy);
        else ctx.lineTo(xi, yy);
      }
      ctx.strokeStyle = rgba(rcol, 0.52);
      ctx.lineWidth = 4;
      ctx.stroke();
      ctx.strokeStyle = 'rgba(255,255,255,0.68)';
      ctx.lineWidth = 1.2;
      ctx.stroke();
    }

    drawVisHudTag(ctx, 'RAINBOW PLASMA', cfg);
  }

  function renderVisVu(ctx, state, cfg) {
    ctx.fillStyle = '#07090e';
    ctx.fillRect(0, 0, W, H);

    const vis = (state && state.visualizer) || {};
    const bands = extractBands(state, 48, cfg.gain, cfg.speed);
    let lSum = 0; let rSum = 0;
    for (let i = 0; i < 48; i++) {
      if (i % 2 === 0) lSum += bands[i];
      else rSum += bands[i];
    }
    const vuL = clamp(vis.vu_l != null ? vis.vu_l : (vis.left != null ? vis.left : (lSum / 24) * 1.15), 0, 1);
    const vuR = clamp(vis.vu_r != null ? vis.vu_r : (vis.right != null ? vis.right : (rSum / 24) * 1.15), 0, 1);
    const pkL = clamp(vis.peak_l != null ? vis.peak_l : Math.min(1, vuL + 0.04 + cfg.decay * 0.08), vuL, 1);
    const pkR = clamp(vis.peak_r != null ? vis.peak_r : Math.min(1, vuR + 0.04 + cfg.decay * 0.08), vuR, 1);

    roundRect(ctx, 6, 4, W - 12, H - 9, 6);
    ctx.fillStyle = '#0a0c13';
    ctx.fill();
    ctx.strokeStyle = '#343e52';
    ctx.lineWidth = 1;
    ctx.stroke();

    drawVisHudTag(ctx, 'RAINBOW MASTERING VU BRIDGE', cfg);

    const dbL = -48 + vuL * 48;
    const dbR = -48 + vuR * 48;
    ctx.textAlign = 'right';
    ctx.fillStyle = '#ecf4ff';
    ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('L ' + (dbL >= 0 ? '+' : '') + dbL.toFixed(1) + ' dB   ·   R ' + (dbR >= 0 ? '+' : '') + dbR.toFixed(1) + ' dB', W - 16, 15);
    ctx.textAlign = 'left';

    const bx0 = 44; const bx1 = W - 22; const bw = bx1 - bx0;
    const segs = 48;

    function drawChannel(lbl, y0, y1, val, peak, hueBump) {
      ctx.textAlign = 'center';
      ctx.fillStyle = '#f2f6fc';
      ctx.font = '800 12px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(lbl, 24, (y0 + y1) * 0.5 + 4);
      ctx.textAlign = 'left';

      roundRect(ctx, bx0 - 2, y0 - 2, bw + 4, (y1 - y0) + 4, 4);
      ctx.fillStyle = '#0e1119';
      ctx.fill();
      ctx.strokeStyle = '#2c3444';
      ctx.stroke();

      const segW = bw / segs;
      if (cfg.mirror) {
        const half = segs / 2;
        const litH = Math.round(val * half);
        const mid = bx0 + bw * 0.5;
        for (let si = 0; si < half; si++) {
          const hue = ((si / half) * 0.85 + cfg.hueShift + hueBump) % 1;
          const col = hsvToRgb(hue, cfg.sat, cfg.bright);
          const lit = si < litH;
          const sw = Math.max(3, segW - 3);
          const rx = mid + si * segW;
          const lx = mid - (si + 1) * segW;
          ctx.fillStyle = lit ? rgba(col, 1) : '#181c26';
          ctx.fillRect(rx, y0 + 1, sw, (y1 - y0) - 2);
          ctx.fillRect(lx, y0 + 1, sw, (y1 - y0) - 2);
        }
        const pkOff = peak * (bw * 0.5);
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(mid + pkOff - 1.5, y0, 3, y1 - y0);
        ctx.fillRect(mid - pkOff - 1.5, y0, 3, y1 - y0);
      } else {
        const litN = Math.round(val * segs);
        for (let si = 0; si < segs; si++) {
          const sx = bx0 + si * segW + 1;
          const sw = Math.max(3, segW - 3);
          const hue = (((1 - si / segs) * 0.72 + cfg.hueShift + hueBump) % 1 + 1) % 1;
          const col = hsvToRgb(hue, cfg.sat, cfg.bright);
          if (si < litN) {
            ctx.fillStyle = rgba(col, 0.28);
            ctx.fillRect(sx - 1, y0 - 1, sw + 2, (y1 - y0) + 2);
            ctx.fillStyle = rgba(col, 1);
            ctx.fillRect(sx, y0 + 1, sw, (y1 - y0) - 2);
          } else {
            ctx.fillStyle = '#181c26';
            ctx.fillRect(sx, y0 + 2, sw, (y1 - y0) - 4);
          }
        }
        const pkX = bx0 + peak * bw;
        ctx.fillStyle = 'rgba(255,255,255,0.45)';
        ctx.fillRect(pkX - 3, y0 - 2, 6, (y1 - y0) + 4);
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(pkX - 1, y0, 3, y1 - y0);
      }
    }

    drawChannel('L', 28, 62, vuL, pkL, 0.0);
    drawChannel('R', 88, 122, vuR, pkR, 0.08);

    const ticks = [[-48, '-48'], [-36, '-36'], [-24, '-24'], [-18, '-18'], [-12, '-12'], [-6, '-6'], [-3, '-3'], [0, '0dB']];
    ctx.textAlign = 'center';
    ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    for (let i = 0; i < ticks.length; i++) {
      const tx = bx0 + ((ticks[i][0] + 48) / 48) * bw;
      ctx.fillStyle = '#404c62';
      ctx.fillRect(tx, 65, 1, 20);
      ctx.fillStyle = '#9eaec6';
      ctx.fillText(ticks[i][1], tx, 78);
    }

    // Bottom Stereo Phase Correlation Strip
    const corrX = 220; const corrW = W - 440; const corrMid = corrX + corrW * 0.5;
    const corr = clamp(1 - Math.abs(vuL - vuR) * 2.2, -1, 1);
    roundRect(ctx, corrX, 134, corrW, 13, 3);
    ctx.fillStyle = '#0e121a';
    ctx.fill();
    ctx.strokeStyle = '#2e384a';
    ctx.stroke();
    ctx.textAlign = 'right'; ctx.fillStyle = '#ff5c5c'; ctx.fillText('-1', corrX - 10, 144);
    ctx.textAlign = 'left'; ctx.fillStyle = '#4dff88'; ctx.fillText('+1', corrX + corrW + 10, 144);
    ctx.fillStyle = '#525e72';
    ctx.fillRect(corrMid, 134, 1, 13);
    const cx = corrMid + corr * (corrW * 0.48);
    ctx.fillStyle = corr >= 0 ? '#4dff88' : '#ff5c5c';
    ctx.fillRect(Math.min(corrMid, cx), 136, Math.max(2, Math.abs(cx - corrMid)), 9);
  }

  function renderVisRipple(ctx, state, cfg) {
    ctx.fillStyle = '#05070d';
    ctx.fillRect(0, 0, W, H);

    // Subtle 8x8 Push 3 pad-matrix constellation backdrop
    ctx.fillStyle = '#20283a';
    for (let r = 0; r < 8; r++) {
      for (let c = 0; c < 8; c++) {
        ctx.fillRect(109 + c * 105, 17 + r * 18, 2, 2);
      }
    }

    const vis = (state && state.visualizer) || {};
    const rawRipples = Array.isArray(vis.ripples) && vis.ripples.length ? vis.ripples : null;
    const ripples = [];
    const t = cfg.phase * Math.max(0.15, cfg.speed);

    const colorHues = {
      crimson: 0.0, red: 0.0, orange: 0.08, amber: 0.11, yellow: 0.16,
      lime: 0.28, emerald: 0.38, green: 0.36, teal: 0.48, cyan: 0.54,
      cobalt: 0.62, blue: 0.64, indigo: 0.70, violet: 0.77, magenta: 0.87,
    };
    if (rawRipples) {
      const nowMs = (typeof Date !== 'undefined' && typeof Date.now === 'function') ? Date.now() : 0;
      for (let i = 0; i < Math.min(16, rawRipples.length); i++) {
        const rp = rawRipples[i];
        if (!rp || typeof rp !== 'object') continue;
        let rx; let ry;
        if (rp.col != null && rp.x == null) rx = 0.12 + (clamp(rp.col, 0, 7) / 7) * 0.76;
        else {
          const xv = Number(rp.x != null ? rp.x : 0.5);
          rx = xv > 1.5 ? clamp(xv / W, 0, 1) : clamp(xv, 0, 1);
        }
        if (rp.row != null && rp.y == null) ry = 0.88 - (clamp(rp.row, 0, 7) / 7) * 0.76;
        else {
          const yv = Number(rp.y != null ? rp.y : 0.5);
          ry = yv > 1.5 ? clamp(yv / H, 0, 1) : clamp(yv, 0, 1);
        }
        let age;
        if (rp.age != null || rp.progress != null || rp.r != null) {
          age = clamp(rp.age != null ? rp.age : (rp.progress != null ? rp.progress : rp.r), 0.02, 1);
        } else if (rp.ts != null && Number.isFinite(Number(rp.ts)) && nowMs > 0) {
          const tsV = Number(rp.ts);
          if (tsV > 1e11) age = clamp((nowMs - tsV) / 2200, 0.04, 0.96);
          else if (tsV > 1e8) age = clamp((nowMs / 1000 - tsV) / 2.2, 0.04, 0.96);
          else age = clamp(0.18 + ((i * 0.17 + t * 0.2) % 0.72), 0.04, 0.96);
        } else {
          age = 0.32;
        }
        let rhue;
        if (rp.hue != null) {
          rhue = Number(rp.hue);
          if (Math.abs(rhue) > 1) rhue = (((rhue / 360) % 1) + 1) % 1;
        } else if (typeof rp.color === 'string' && colorHues[rp.color.toLowerCase()] != null) {
          rhue = colorHues[rp.color.toLowerCase()];
        } else {
          rhue = (i * 0.19) % 1;
        }
        const rawEn = Number(rp.energy != null ? rp.energy : (rp.velocity != null ? rp.velocity : (rp.vel != null ? rp.vel : 0.9)));
        const energy = clamp(rawEn > 1.5 ? rawEn / 127 : rawEn, 0.25, 1.4);
        ripples.push({ x: rx, y: ry, age, hue: rhue, energy });
      }
    } else {
      const bands = extractBands(state, 16, cfg.gain, cfg.speed);
      for (let i = 0; i < 5; i++) {
        const age = (((t * 0.32 + i * 0.21) % 1) + 1) % 1;
        const rx = 0.14 + ((((i * 0.19 + 0.05 * Math.sin(t + i)) % 0.74) + 0.74) % 0.74);
        const ry = 0.25 + 0.5 * Math.abs(Math.sin(i * 1.7 + 0.4));
        ripples.push({ x: rx, y: ry, age: Math.max(0.04, age), hue: (i * 0.2) % 1, energy: 0.65 + bands[(i * 3) % 16] * 0.5 });
      }
    }

    function drawOneRipple(px, py, age, baseHue, energy) {
      const fade = Math.max(0.26, Math.pow(1 - age * 0.72, 0.75 + (1 - cfg.decay) * 0.7));
      const maxRad = (165 + energy * 115) * Math.max(0.55, cfg.gain * 0.88);
      for (let ri = 0; ri < 3; ri++) {
        const rAge = age - ri * 0.13;
        if (rAge <= 0.01) continue;
        const radX = rAge * maxRad;
        const radY = radX * 0.44;
        const hue = (baseHue + cfg.hueShift + ri * 0.11 + age * 0.15) % 1;
        const col = hsvToRgb(hue, cfg.sat, cfg.bright);
        drawEllipsePath(ctx, px, py, radX, radY);
        ctx.strokeStyle = rgba(col, 0.52 * fade * (1 - ri * 0.18));
        ctx.lineWidth = 7;
        ctx.stroke();
        drawEllipsePath(ctx, px, py, radX, radY);
        ctx.strokeStyle = rgba(col, 1.0 * fade * (1 - ri * 0.15));
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      if (age < 0.5) {
        const flash = 1 - age / 0.5;
        const c0 = hsvToRgb((baseHue + cfg.hueShift) % 1, cfg.sat * 0.45, 1);
        ctx.beginPath();
        ctx.arc(px, py, 5 + flash * 10, 0, Math.PI * 2);
        ctx.fillStyle = rgba(c0, 0.84 * flash);
        ctx.fill();
        ctx.beginPath();
        ctx.arc(px, py, 3, 0, Math.PI * 2);
        ctx.fillStyle = '#ffffff';
        ctx.fill();
      }
    }

    for (let i = 0; i < ripples.length; i++) {
      const rp = ripples[i];
      const px = rp.x * W;
      const py = rp.y * H;
      drawOneRipple(px, py, rp.age, rp.hue, rp.energy);
      if (cfg.mirror) drawOneRipple(W - px, py, rp.age, (rp.hue + 0.5) % 1, rp.energy);
    }

    drawVisHudTag(ctx, 'PAD SHOCKWAVE RIPPLES', cfg);
  }

  /* ── Mode 4: DJ Performance Mode — 8 Pre-loaded Guitar Stompbox FX Pedals + Per-Pedal Detail Editor ── */
  const DJ_PEDALS = [
    {
      id: 'filter', name: 'FILTER', sub: 'LP/HP SWEEP', accent: '#38d9f5', body: '#0d2633', key: 'filter_pos', min: -1, max: 1, def: 0, bipolar: true,
      params: [
        { k: 'filter_pos', n: 'SWEEP', min: -1, max: 1, def: 0, bipolar: true },
        { k: 'filter_res', n: 'RESO', min: 0, max: 1, def: 0 },
        { k: 'filter_mix', n: 'MIX', min: 0, max: 1, def: 0.85 },
        { k: 'filter_drift', n: 'DRIFT', min: 0, max: 1, def: 0 },
        { k: 'drift_bars', n: 'BARS', opts: [0.125, 0.25, 0.5, 1, 2, 4, 8, 16, 32], def: 16 },
        { k: 'filter_mode', n: 'MODE', opts: ['lp_hp', 'wah', 'vowel'], labels: ['LP/HP', 'WAH', 'VOWEL'], def: 'lp_hp' },
        { k: 'keep_lows', n: 'KEEP LO', bool: true, def: true },
        { k: 'mix', n: 'WET', min: 0, max: 1, def: 1 },
      ],
    },
    {
      id: 'washout', name: 'WASHOUT', sub: 'FADE-TO-GREY', accent: '#f5a623', body: '#33220b', key: 'washout', min: 0, max: 1, def: 0,
      params: [
        { k: 'washout', n: 'WASHOUT', min: 0, max: 1, def: 0 },
        { k: 'reverb_mix', n: 'REVERB', min: 0, max: 1, def: 0 },
        { k: 'reverb_size', n: 'SIZE', min: 0, max: 1, def: 0.7 },
        { k: 'delay_mix', n: 'DELAY', min: 0, max: 1, def: 0 },
        { k: 'delay_fb', n: 'FEEDBK', min: 0, max: 1, def: 0.45 },
        { k: 'filter_pos', n: 'FILTER', min: -1, max: 1, def: 0, bipolar: true },
        { k: 'trance', n: 'TRANCE', min: 0, max: 1, def: 0 },
        { k: 'dropArmed', n: 'DROP', bool: true, action: 'drop', def: false },
      ],
    },
    {
      id: 'reverb', name: 'REVERB', sub: 'SPACE VERB', accent: '#8b85ff', body: '#1a173b', key: 'reverb_mix', min: 0, max: 1, def: 0,
      params: [
        { k: 'reverb_mix', n: 'MIX', min: 0, max: 1, def: 0 },
        { k: 'reverb_size', n: 'SIZE', min: 0, max: 1, def: 0.7 },
        { k: 'reverb_mode', n: 'MODE', opts: ['hall', 'plate', 'shimmer'], labels: ['HALL', 'PLATE', 'SHIM'], def: 'hall' },
        { k: 'width_mod', n: 'WIDTH', min: 0, max: 1, def: 0 },
        { k: 'washout', n: 'WASHOUT', min: 0, max: 1, def: 0 },
        { k: 'warmth', n: 'WARMTH', min: 0, max: 1, def: 0 },
        { k: 'keep_lows', n: 'KEEP LO', bool: true, def: true },
        { k: 'mix', n: 'WET', min: 0, max: 1, def: 1 },
      ],
    },
    {
      id: 'delay', name: 'DELAY', sub: 'SYNC ECHO', accent: '#2ee6b8', body: '#0b2d26', key: 'delay_mix', min: 0, max: 1, def: 0,
      params: [
        { k: 'delay_mix', n: 'MIX', min: 0, max: 1, def: 0 },
        { k: 'delay_fb', n: 'FEEDBK', min: 0, max: 1, def: 0.45 },
        { k: 'delay_div', n: 'TIME', opts: ['1/8', '3/16', '1/4', '1/8T', '1/2', '1 bar', '2 bar'], def: '3/16' },
        { k: 'delay_mode', n: 'MODE', opts: ['pingpong', 'tape', 'dub', 'shimmer'], labels: ['P-PONG', 'TAPE', 'DUB', 'SHIM'], def: 'pingpong' },
        { k: 'delayDrumsOnly', n: 'DRUMS', bool: true, def: false },
        { k: 'filter_pos', n: 'FILTER', min: -1, max: 1, def: 0, bipolar: true },
        { k: 'washout', n: 'WASHOUT', min: 0, max: 1, def: 0 },
        { k: 'mix', n: 'WET', min: 0, max: 1, def: 1 },
      ],
    },
    {
      id: 'pump', name: 'PUMP', sub: 'SIDECHAIN', accent: '#f255b8', body: '#330f26', key: 'pump_depth', min: 0, max: 1, def: 0,
      params: [
        { k: 'pump_depth', n: 'DEPTH', min: 0, max: 1, def: 0 },
        { k: 'pump_mix', n: 'MIX', min: 0, max: 1, def: 1.0 },
        { k: 'pump_rate', n: 'RATE', opts: ['1/4', '1/8', '1/2'], def: '1/4' },
        { k: 'pump_drums_dry', n: 'DRM DRY', bool: true, def: false },
        { k: 'pump_auto_beat', n: 'AUTO BT', bool: true, def: false },
        { k: 'pump_shift_beat', n: 'SHIFT', bool: true, def: false },
        { k: 'keep_lows', n: 'KEEP LO', bool: true, def: true },
        { k: 'mix', n: 'WET', min: 0, max: 1, def: 1 },
      ],
    },
    {
      id: 'drive', name: 'DRIVE', sub: 'TAPE / TUBE', accent: '#ff6633', body: '#36160b', key: 'saturation', min: 0, max: 1, def: 0,
      params: [
        { k: 'saturation', n: 'DRIVE', min: 0, max: 1, def: 0 },
        { k: 'sat_mode', n: 'SAT TYP', opts: ['tape', 'tube', 'warm'], labels: ['TAPE', 'TUBE', 'WARM'], def: 'tape' },
        { k: 'distortion', n: 'DISTORT', min: 0, max: 1, def: 0 },
        { k: 'dist_mode', n: 'DST TYP', opts: ['soft', 'hard', 'fold', 'tape_crunch'], labels: ['SOFT', 'HARD', 'FOLD', 'CRUNCH'], def: 'soft' },
        { k: 'warmth', n: 'WARMTH', min: 0, max: 1, def: 0 },
        { k: 'filter_pos', n: 'FILTER', min: -1, max: 1, def: 0, bipolar: true },
        { k: 'keep_lows', n: 'KEEP LO', bool: true, def: true },
        { k: 'mix', n: 'WET', min: 0, max: 1, def: 1 },
      ],
    },
    {
      id: 'gate', name: 'GATE', sub: 'TRANCE GATE', accent: '#5ce65c', body: '#0f2d13', key: 'gate_depth', min: 0, max: 1, def: 0,
      params: [
        { k: 'gate_depth', n: 'DEPTH', min: 0, max: 1, def: 0 },
        { k: 'gate_rate', n: 'RATE', opts: ['1/4', '1/8', '1/8T', '1/16'], def: '1/16' },
        { k: 'gate_pattern', n: 'PATTERN', opts: ['pulse', 'trance', 'chop'], labels: ['PULSE', 'TRANCE', 'CHOP'], def: 'trance' },
        { k: 'phaser_mix', n: 'PHASER', min: 0, max: 1, def: 0 },
        { k: 'phaser_stages', n: 'STAGES', opts: [2, 4, 6, 8], def: 4 },
        { k: 'width_mod', n: 'WIDTH', min: 0, max: 1, def: 0 },
        { k: 'pump_depth', n: 'PUMP', min: 0, max: 1, def: 0 },
        { k: 'mix', n: 'WET', min: 0, max: 1, def: 1 },
      ],
    },
    {
      id: 'trance', name: 'TRANCE', sub: 'ENTRANCER', accent: '#c074ff', body: '#231238', key: 'trance', min: 0, max: 1, def: 0,
      params: [
        { k: 'trance', n: 'TRANCE', min: 0, max: 1, def: 0 },
        { k: 'warmth', n: 'WARMTH', min: 0, max: 1, def: 0 },
        { k: 'phaser_mix', n: 'PHASER', min: 0, max: 1, def: 0 },
        { k: 'width_mod', n: 'WIDTH', min: 0, max: 1, def: 0 },
        { k: 'iso_low', n: 'ISO LO', min: 0, max: 1.5, def: 1 },
        { k: 'iso_mid', n: 'ISO MID', min: 0, max: 1.5, def: 1 },
        { k: 'iso_high', n: 'ISO HI', min: 0, max: 1.5, def: 1 },
        { k: 'mix', n: 'WET', min: 0, max: 1, def: 1 },
      ],
    },
  ];

  function djParamRaw(ent, spec) {
    if (!ent || !spec) return spec ? spec.def : 0;
    const raw = ent[spec.k];
    return raw !== undefined && raw !== null ? raw : spec.def;
  }

  function djParamNorm(ent, spec) {
    const raw = djParamRaw(ent, spec);
    if (spec.bool) return raw ? 1 : 0;
    if (Array.isArray(spec.opts)) {
      const idx = spec.opts.findIndex((o) => String(o) === String(raw));
      return spec.opts.length > 1 ? Math.max(0, idx) / (spec.opts.length - 1) : 0;
    }
    const lo = Number(spec.min != null ? spec.min : 0);
    const hi = Number(spec.max != null ? spec.max : 1);
    return hi > lo ? clamp((Number(raw) - lo) / (hi - lo), 0, 1) : 0;
  }

  function formatDjParamVal(ent, spec) {
    const raw = djParamRaw(ent, spec);
    if (spec.bool) return raw ? 'ON' : 'OFF';
    if (Array.isArray(spec.opts)) {
      const idx = spec.opts.findIndex((o) => String(o) === String(raw));
      if (idx >= 0 && Array.isArray(spec.labels) && spec.labels[idx]) return spec.labels[idx];
      return String(raw).toUpperCase().slice(0, 7);
    }
    const n = Number(raw);
    if (spec.bipolar) {
      if (Math.abs(n) < 0.02) return 'FLAT';
      return (n < 0 ? 'LP ' : 'HP ') + Math.round(Math.abs(n) * 100) + '%';
    }
    return Math.round(n * 100) + '%';
  }

  function isDjPedalActive(ent, pedal) {
    if (!ent || !pedal) return false;
    if (ent.knobEnabled && ent.knobEnabled[pedal.key] === false) return false;
    const v = Number(ent[pedal.key] != null ? ent[pedal.key] : pedal.def);
    return pedal.bipolar ? Math.abs(v) >= 0.02 : v >= 0.015;
  }

  function renderDj(ctx, state) {
    const ent = (state && state.djState) || {};
    const detailIdx = (state && state.dj_detail_idx != null && Number(state.dj_detail_idx) >= 0)
      ? clamp(Math.round(Number(state.dj_detail_idx)), 0, DJ_PEDALS.length - 1)
      : -1;
    const touched = Array.isArray(state.touched_encoders) ? state.touched_encoders : [];

    // ── Detail View: full-width stompbox editor for the selected DJ effect pedal ──
    if (detailIdx >= 0) {
      const pedal = DJ_PEDALS[detailIdx];
      const bypassed = ent.knobEnabled && ent.knobEnabled[pedal.key] === false;
      const active = isDjPedalActive(ent, pedal);
      const customTheme = Object.assign({}, STOMPBOX_THEMES.entrancer, {
        bodyTop: pedal.body,
        bodyBot: '#090b10',
        accent: pedal.accent,
        knobRing: pedal.accent,
      });
      drawAnodizedChassis(ctx, customTheme, bypassed);

      // Top detail bar (y = 5..44): [◀ ALL FX]  ● PEDAL NAME — SUB  [ACTIVE/BYPASS]  [RESET]
      roundRect(ctx, 12, 6, W - 24, 38, 6);
      ctx.fillStyle = 'rgba(7, 9, 14, 0.92)';
      ctx.fill();
      ctx.strokeStyle = pedal.accent;
      ctx.lineWidth = 1.4;
      ctx.stroke();

      // Back pill
      roundRect(ctx, 18, 12, 92, 26, 4);
      ctx.fillStyle = hexAlpha(pedal.accent, 0.22);
      ctx.fill();
      ctx.strokeStyle = pedal.accent;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.fillStyle = '#ffffff';
      ctx.font = '800 10.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.fillText('◀ ALL FX', 64, 29);

      // Glowing status LED + pedal title
      ctx.beginPath();
      ctx.arc(130, 25, 6, 0, Math.PI * 2);
      ctx.fillStyle = bypassed ? '#3a414f' : (active ? pedal.accent : '#6a7486');
      ctx.fill();
      if (active && !bypassed) {
        ctx.beginPath();
        ctx.arc(130, 25, 10, 0, Math.PI * 2);
        ctx.fillStyle = hexAlpha(pedal.accent, 0.32);
        ctx.fill();
        ctx.beginPath();
        ctx.arc(130, 25, 4, 0, Math.PI * 2);
        ctx.fillStyle = '#ffffff';
        ctx.fill();
      }

      ctx.textAlign = 'left';
      ctx.fillStyle = '#f6f8fc';
      ctx.font = '900 14px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(pedal.name + ' PEDAL', 146, 25);
      ctx.fillStyle = pedal.accent;
      ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(pedal.sub + '  •  PRESS KNOB BTN TO RETURN', 146, 39);

      // Mini FFT / activity visualizer pocket
      drawMiniRainbowFft(ctx, 560, 14, 150, 22, state, { bars: 14 });

      // ON / BYPASS pill
      roundRect(ctx, 724, 12, 108, 26, 4);
      ctx.fillStyle = bypassed ? 'rgba(235, 82, 82, 0.26)' : hexAlpha(pedal.accent, 0.24);
      ctx.fill();
      ctx.strokeStyle = bypassed ? '#ff6464' : pedal.accent;
      ctx.stroke();
      ctx.fillStyle = bypassed ? '#ff9696' : '#ffffff';
      ctx.font = '800 10.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.fillText(bypassed ? '○ BYPASSED' : '● ACTIVE', 778, 29);

      // RESET pill
      roundRect(ctx, 842, 12, 98, 26, 4);
      ctx.fillStyle = 'rgba(255, 255, 255, 0.08)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.28)';
      ctx.stroke();
      ctx.fillStyle = '#dce4f0';
      ctx.fillText('↺ RESET', 891, 29);
      ctx.textAlign = 'left';

      // 8 Deep Parameter Knobs mapped 1:1 to Push 3 top encoders
      for (let col = 0; col < 8; col++) {
        const spec = pedal.params[col];
        if (!spec) continue;
        const norm = djParamNorm(ent, spec);
        const valText = formatDjParamVal(ent, spec);
        const pseudo = { n: spec.n, v: norm, min: 0, max: 1, unit: '', _labelOverride: valText };
        const cx = col * COL_W + COL_W / 2;
        const isTouched = !!touched[col];
        const cardX = col * COL_W + 6;
        const cardY = 52;
        const cardW = COL_W - 12;
        const cardH = 102;
        roundRect(ctx, cardX, cardY, cardW, cardH, 6);
        ctx.fillStyle = isTouched ? hexAlpha(pedal.accent, 0.16) : 'rgba(8, 10, 15, 0.72)';
        ctx.fill();
        ctx.strokeStyle = isTouched ? pedal.accent : 'rgba(255, 255, 255, 0.14)';
        ctx.lineWidth = isTouched ? 1.8 : 1;
        ctx.stroke();

        // Knob title
        ctx.textAlign = 'center';
        ctx.fillStyle = isTouched ? '#ffffff' : '#b7c2d6';
        ctx.font = '800 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillText(spec.n, cx, cardY + 15);

        if (spec.bool) {
          const on = !!djParamRaw(ent, spec);
          roundRect(ctx, cx - 32, cardY + 30, 64, 32, 16);
          ctx.fillStyle = on ? hexAlpha(pedal.accent, 0.34) : '#181c26';
          ctx.fill();
          ctx.strokeStyle = on ? pedal.accent : '#434d60';
          ctx.lineWidth = 1.6;
          ctx.stroke();
          ctx.beginPath();
          ctx.arc(on ? cx + 14 : cx - 14, cardY + 46, 10, 0, Math.PI * 2);
          ctx.fillStyle = on ? pedal.accent : '#6a7488';
          ctx.fill();
        } else {
          // Rotary knob dial
          const r = 20;
          const ky = cardY + 48;
          const a0 = Math.PI * 0.75;
          const a1 = Math.PI * 2.25;
          const ang = a0 + norm * (a1 - a0);
          ctx.beginPath();
          ctx.arc(cx, ky, r + 4, a0, a1);
          ctx.strokeStyle = 'rgba(255, 255, 255, 0.14)';
          ctx.lineWidth = 3.5;
          ctx.lineCap = 'round';
          ctx.stroke();

          ctx.beginPath();
          if (spec.bipolar) {
            const aMid = Math.PI * 1.5;
            ctx.arc(cx, ky, r + 4, Math.min(aMid, ang), Math.max(aMid, ang));
          } else {
            ctx.arc(cx, ky, r + 4, a0, ang);
          }
          ctx.strokeStyle = pedal.accent;
          ctx.lineWidth = 3.5;
          ctx.stroke();

          ctx.beginPath();
          ctx.arc(cx, ky, r - 2, 0, Math.PI * 2);
          ctx.fillStyle = '#1b202b';
          ctx.fill();
          ctx.strokeStyle = isTouched ? '#ffffff' : 'rgba(255,255,255,0.26)';
          ctx.lineWidth = 1.2;
          ctx.stroke();

          ctx.beginPath();
          ctx.moveTo(cx + Math.cos(ang) * 5, ky + Math.sin(ang) * 5);
          ctx.lineTo(cx + Math.cos(ang) * (r - 4), ky + Math.sin(ang) * (r - 4));
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 2.4;
          ctx.stroke();
        }

        // Value readout
        ctx.fillStyle = '#ffffff';
        ctx.font = '800 11.5px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillText(valText, cx, cardY + 91);
        ctx.textAlign = 'left';
      }
      return;
    }

    // ── Overview: 8 Mini Guitar Stompbox Pedals aligned 1:1 with the 8 Push 3 Top Knobs ──
    const bgGrad = ctx.createLinearGradient(0, 0, 0, H);
    bgGrad.addColorStop(0, '#0f1218');
    bgGrad.addColorStop(1, '#07090d');
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, W, H);

    // Subtle pedalboard rail lines
    ctx.fillStyle = 'rgba(255, 255, 255, 0.035)';
    ctx.fillRect(0, 28, W, 6);
    ctx.fillRect(0, 122, W, 6);

    for (let col = 0; col < 8; col++) {
      const pedal = DJ_PEDALS[col];
      const spec = pedal.params[0];
      const norm = djParamNorm(ent, spec);
      const valText = formatDjParamVal(ent, spec);
      const active = isDjPedalActive(ent, pedal);
      const bypassed = ent.knobEnabled && ent.knobEnabled[pedal.key] === false;
      const isTouched = !!touched[col];

      const px = col * COL_W + 6;
      const py = 5;
      const pw = COL_W - 12;
      const ph = H - 10;
      const cx = px + pw / 2;

      // Painted anodized stompbox enclosure
      const pGrad = ctx.createLinearGradient(px, py, px, py + ph);
      pGrad.addColorStop(0, bypassed ? '#1c2028' : pedal.body);
      pGrad.addColorStop(1, '#0b0e14');
      roundRect(ctx, px, py, pw, ph, 8);
      ctx.fillStyle = pGrad;
      ctx.fill();
      ctx.strokeStyle = isTouched ? '#ffffff' : (active ? pedal.accent : hexAlpha(pedal.accent, 0.42));
      ctx.lineWidth = isTouched ? 2.2 : (active ? 1.8 : 1.1);
      ctx.stroke();

      // Top colored stompbox stripe + corner screws
      roundRect(ctx, px + 3, py + 3, pw - 6, 20, 5);
      ctx.fillStyle = bypassed ? 'rgba(120,130,148,0.16)' : hexAlpha(pedal.accent, active ? 0.30 : 0.16);
      ctx.fill();

      // Status LED dot (top-left of pedal)
      ctx.beginPath();
      ctx.arc(px + 13, py + 13, 4.2, 0, Math.PI * 2);
      ctx.fillStyle = bypassed ? '#363d4a' : (active ? pedal.accent : '#3e4756');
      ctx.fill();
      if (active && !bypassed) {
        ctx.beginPath();
        ctx.arc(px + 13, py + 13, 7.5, 0, Math.PI * 2);
        ctx.fillStyle = hexAlpha(pedal.accent, 0.34);
        ctx.fill();
        ctx.beginPath();
        ctx.arc(px + 13, py + 13, 2.4, 0, Math.PI * 2);
        ctx.fillStyle = '#ffffff';
        ctx.fill();
      }

      // Pedal name inside top stripe
      ctx.textAlign = 'center';
      ctx.fillStyle = bypassed ? '#8b95a8' : '#ffffff';
      ctx.font = '900 10.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(pedal.name, cx + 5, py + 17);

      // Subtitle tag
      ctx.fillStyle = bypassed ? '#626b7c' : hexAlpha(pedal.accent, 0.92);
      ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(pedal.sub, cx, py + 34);

      // Stompbox rotary knob in middle of pedal
      const ky = py + 64;
      const r = 19;
      const a0 = Math.PI * 0.75;
      const a1 = Math.PI * 2.25;
      const ang = a0 + norm * (a1 - a0);

      ctx.beginPath();
      ctx.arc(cx, ky, r + 4, a0, a1);
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.14)';
      ctx.lineWidth = 3.2;
      ctx.lineCap = 'round';
      ctx.stroke();

      ctx.beginPath();
      if (pedal.bipolar) {
        const aMid = Math.PI * 1.5;
        ctx.arc(cx, ky, r + 4, Math.min(aMid, ang), Math.max(aMid, ang));
      } else {
        ctx.arc(cx, ky, r + 4, a0, ang);
      }
      ctx.strokeStyle = bypassed ? '#606978' : pedal.accent;
      ctx.lineWidth = 3.4;
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(cx, ky, r - 2, 0, Math.PI * 2);
      ctx.fillStyle = '#171b24';
      ctx.fill();
      ctx.strokeStyle = isTouched ? '#ffffff' : 'rgba(255, 255, 255, 0.28)';
      ctx.lineWidth = 1.2;
      ctx.stroke();

      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(ang) * 4, ky + Math.sin(ang) * 4);
      ctx.lineTo(cx + Math.cos(ang) * (r - 4), ky + Math.sin(ang) * (r - 4));
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 2.4;
      ctx.stroke();

      // Live value readout
      ctx.fillStyle = active && !bypassed ? '#ffffff' : '#c6d0e0';
      ctx.font = '800 11px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(valText, cx, py + 102);

      // Chrome stompbox footswitch / "EDIT" button at bottom of pedal
      roundRect(ctx, px + 14, py + 114, pw - 28, 26, 5);
      ctx.fillStyle = isTouched ? hexAlpha(pedal.accent, 0.28) : 'rgba(255, 255, 255, 0.07)';
      ctx.fill();
      ctx.strokeStyle = isTouched ? pedal.accent : 'rgba(255, 255, 255, 0.22)';
      ctx.lineWidth = 1;
      ctx.stroke();

      // Little metallic stomp ring + EDIT label
      ctx.beginPath();
      ctx.arc(px + 27, py + 127, 5, 0, Math.PI * 2);
      ctx.fillStyle = '#9aa5b8';
      ctx.fill();
      ctx.beginPath();
      ctx.arc(px + 27, py + 127, 2.5, 0, Math.PI * 2);
      ctx.fillStyle = '#e6edf8';
      ctx.fill();

      ctx.fillStyle = '#e8eef8';
      ctx.font = '800 9px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText('EDIT', cx + 8, py + 130);
      ctx.textAlign = 'left';
    }
  }

  /* ── Mode 4b: Click-and-Hold Drum Pad Sound Editor (native 960x160 below 19px top strip) ── */
  function drawDrumFilterCurve(ctx, x, y, w, h, dsp, accent, showTicks) {
    const fl = x; const ft = y; const fr = x + w; const fb = y + h;
    const fw = Math.max(24, w); const fh = Math.max(16, h);
    const baseY = ft + fh * 0.54;
    const fc = dsp.filtHz;
    const qVal = 0.72 + dsp.resN * 5.2;
    const boom = dsp.boomN;
    const tone = dsp.toneN - 0.5;
    const damp = dsp.dampN;
    const drive = dsp.driveN;

    const fTicks = [[0, '40'], [0.25, '180'], [0.5, '800'], [0.75, '3.5k'], [1.0, '16k']];
    ctx.font = '700 7.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    for (let i = 0; i < fTicks.length; i++) {
      const u = fTicks[i][0];
      const gx = fl + u * fw;
      ctx.strokeStyle = '#161c26';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(gx, ft); ctx.lineTo(gx, fb);
      ctx.stroke();
      if (showTicks) {
        ctx.textAlign = u <= 0.01 ? 'left' : (u >= 0.99 ? 'right' : 'center');
        ctx.fillStyle = '#748298';
        ctx.fillText(fTicks[i][1], gx, fb + 8);
      }
    }
    ctx.textAlign = 'left';
    ctx.strokeStyle = '#262e3e';
    ctx.beginPath();
    ctx.moveTo(fl, baseY); ctx.lineTo(fr, baseY);
    ctx.stroke();

    const pts = [];
    for (let i = 0; i <= 64; i++) {
      const u = i / 64;
      const f = 40 * Math.pow(18000 / 40, u);
      const r = f / Math.max(40, fc);
      const lpMag = 1 / Math.sqrt(Math.pow(1 - r * r, 2) + Math.pow(r / qVal, 2));
      let db = 20 * Math.log10(Math.max(1e-4, lpMag));
      db += boom * 11 * Math.exp(-Math.pow(Math.log2(f / 58) * 1.4, 2));
      db += tone * 9 * (u * 2 - 1) - damp * 12 * Math.pow(u, 2.2);
      db = clamp(db, -22, 18);
      const py = clamp(baseY - (db / 22) * (fh * 0.52), ft + 2, fb - 1);
      pts.push([fl + u * fw, py]);
    }

    ctx.beginPath();
    ctx.moveTo(fl, fb);
    for (let i = 0; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
    ctx.lineTo(fr, fb);
    ctx.closePath();
    ctx.fillStyle = drive > 0.25 ? ('rgba(255,112,68,' + (0.20 + drive * 0.28).toFixed(3) + ')') : hexAlpha(accent, 0.26);
    ctx.fill();

    ctx.save();
    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      if (i === 0) ctx.moveTo(pts[i][0], pts[i][1]);
      else ctx.lineTo(pts[i][0], pts[i][1]);
    }
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2.2;
    ctx.stroke();
    ctx.restore();

    const cu = clamp(Math.log(fc / 40) / Math.log(18000 / 40), 0, 1);
    const cx = fl + cu * fw;
    const ci = Math.min(pts.length - 1, Math.round(cu * (pts.length - 1)));
    const cy = pts[ci][1];
    ctx.strokeStyle = hexAlpha(accent, 0.52);
    ctx.beginPath();
    ctx.moveTo(cx, ft); ctx.lineTo(cx, fb);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(cx, cy, 6, 0, Math.PI * 2);
    ctx.fillStyle = hexAlpha(accent, 0.4);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(cx, cy, 3, 0, Math.PI * 2);
    ctx.fillStyle = '#ffffff';
    ctx.fill();
  }

  function renderDrumEditor(ctx, state) {
    const de = (state && state.drum_editor) || {};
    const th = resolveDrumEditorTheme(de);
    const acc = th.accent;
    const hot = th.hot;
    const resolved = resolveDrumEditorParams(state);
    const page = resolved.page;
    const items = resolved.items;
    const dsp = resolved.dsp;

    drawAnodizedChassis(ctx, th, false);

    const padLabel = String(de.pad_label || de.pad_id || '808 SUB').toUpperCase().slice(0, 14);
    const kitName = String(de.kit || (state && state.drum_kit) || 'Modern Club').toUpperCase().slice(0, 15);

    // Header (y=20..39)
    ctx.fillStyle = 'rgba(9, 11, 17, 0.96)';
    ctx.fillRect(0, 19, W, 20);
    ctx.fillStyle = hexAlpha(acc, 0.62);
    ctx.fillRect(0, 39, W, 1);

    roundRect(ctx, 6, 21, 252, 16, 4);
    ctx.fillStyle = th.top;
    ctx.fill();
    ctx.strokeStyle = acc;
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(17, 29, 4, 0, Math.PI * 2);
    ctx.fillStyle = acc;
    ctx.fill();
    ctx.fillStyle = '#fcfeff';
    ctx.font = '800 10px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText('DRUM EDIT · ' + padLabel, 26, 32.5);

    // 3 Clickable Page Pills (1: TONE | 2: DRUM BUSS | 3: MPE & FX)
    const pageBoxes = [[268, 108], [382, 132], [520, 126]];
    ctx.textAlign = 'center';
    ctx.font = '800 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    for (let pi = 0; pi < 3; pi++) {
      const px = pageBoxes[pi][0];
      const pw = pageBoxes[pi][1];
      const active = pi === page;
      roundRect(ctx, px, 21, pw, 16, 4);
      ctx.fillStyle = active ? acc : '#121620';
      ctx.fill();
      ctx.strokeStyle = active ? acc : '#3a4252';
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.fillStyle = active ? '#090b10' : '#bac4d6';
      ctx.fillText(DRUM_EDITOR_PAGE_TITLES[pi], px + pw * 0.5, 32);
    }

    // Kit Badge (x=654..848)
    roundRect(ctx, 654, 21, 194, 16, 4);
    ctx.fillStyle = '#0e121a';
    ctx.fill();
    ctx.strokeStyle = '#404a5c';
    ctx.stroke();
    ctx.fillStyle = '#d8e2f2';
    ctx.fillText('KIT: ' + kitName, 751, 32);

    // [× BACK] button (x=856..954)
    roundRect(ctx, 856, 21, 98, 16, 4);
    ctx.fillStyle = '#58141c';
    ctx.fill();
    ctx.strokeStyle = '#ff5c66';
    ctx.stroke();
    ctx.fillStyle = '#fff0f2';
    ctx.fillText('× BACK', 905, 32);
    ctx.textAlign = 'left';

    // ── Main Visual Stage (y=42..114) ──
    // Left Half: Live Synthesized Drum Transient + Decay Envelope Waveform
    const lx = 8; const ly = 42; const lw = 466; const lh = 72;
    roundRect(ctx, lx, ly, lw, lh, 4);
    ctx.fillStyle = '#080a0f';
    ctx.fill();
    ctx.strokeStyle = hexAlpha(acc, 0.52);
    ctx.stroke();

    const pl = lx + 8; const pr = lx + lw - 8; const pt = ly + 13; const pb = ly + lh - 11;
    const pw = Math.max(40, pr - pl); const ph = Math.max(20, pb - pt);
    const midY = pt + ph * 0.5;
    const amp = ph * 0.46;

    const tTicks = [[0, '0ms'], [0.2, '60ms'], [0.45, '250ms'], [0.72, '600ms'], [1.0, '1.5s']];
    ctx.font = '700 7.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    for (let i = 0; i < tTicks.length; i++) {
      const u = tTicks[i][0];
      const gx = pl + u * pw;
      ctx.strokeStyle = '#181e2a';
      ctx.beginPath();
      ctx.moveTo(gx, pt); ctx.lineTo(gx, pb);
      ctx.stroke();
      ctx.textAlign = u <= 0.01 ? 'left' : (u >= 0.99 ? 'right' : 'center');
      ctx.fillStyle = '#748298';
      ctx.fillText(tTicks[i][1], gx, pb + 8);
    }
    ctx.textAlign = 'left';
    ctx.strokeStyle = '#262e3e';
    ctx.beginPath();
    ctx.moveTo(pl, midY); ctx.lineTo(pr, midY);
    ctx.stroke();

    const tuneRatio = Math.pow(2, dsp.tune / 12);
    const tau = 0.08 + dsp.decayN * 0.58 + dsp.boomN * 0.22;
    const baseCycles = 5.5 * tuneRatio;
    const envTop = [];
    const envBot = [];
    const wavePts = [];
    const nPts = 128;
    for (let i = 0; i <= nPts; i++) {
      const u = i / nPts;
      const px = pl + u * pw;
      const atkEnv = Math.min(1, u / 0.015);
      const bodyEnv = Math.exp(-u / tau);
      const boomEnv = dsp.boomN * 0.42 * Math.exp(-u / (tau * 1.45)) * Math.min(1, u / 0.08);
      const punchEnv = dsp.punchN * 0.55 * Math.exp(-u / 0.045);
      const totEnv = clamp(atkEnv * (bodyEnv * 0.72 + boomEnv + punchEnv), 0, 1);
      const pSweep = 1 + dsp.penvN * 4.2 * Math.exp(-u / 0.075);
      const phaseW = u * Math.PI * 2 * baseCycles * (0.55 + 0.45 * pSweep);
      const sig = Math.sin(phaseW);
      const snapN = dsp.snapN * 0.48 * Math.exp(-u / 0.11) * Math.sin(i * 19.7 + dsp.tune);
      let val = (sig + snapN) * totEnv;
      if (dsp.driveN > 0.05) {
        const k = 1 + dsp.driveN * 3.8;
        val = Math.tanh(val * k) / Math.max(0.3, Math.tanh(k));
      }
      if (dsp.crushN > 0.12) {
        const qs = Math.max(3, 14 - dsp.crushN * 10.5);
        val = Math.round(val * qs) / qs;
      }
      envTop.push([px, midY - totEnv * amp]);
      envBot.push([px, midY + totEnv * amp]);
      wavePts.push([px, midY - clamp(val, -1, 1) * amp]);
    }

    ctx.beginPath();
    for (let i = 0; i < envTop.length; i++) {
      if (i === 0) ctx.moveTo(envTop[i][0], envTop[i][1]);
      else ctx.lineTo(envTop[i][0], envTop[i][1]);
    }
    for (let i = envBot.length - 1; i >= 0; i--) ctx.lineTo(envBot[i][0], envBot[i][1]);
    ctx.closePath();
    ctx.fillStyle = hexAlpha(acc, 0.18);
    ctx.fill();

    ctx.save();
    ctx.beginPath();
    for (let i = 0; i < wavePts.length; i++) {
      if (i === 0) ctx.moveTo(wavePts[i][0], wavePts[i][1]);
      else ctx.lineTo(wavePts[i][0], wavePts[i][1]);
    }
    ctx.strokeStyle = hot;
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.restore();

    const trX = pl + (0.025 + dsp.punchN * 0.03) * pw;
    ctx.strokeStyle = 'rgba(255, 240, 138, 0.85)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(trX, pt); ctx.lineTo(trX, pb);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(trX, pt + 4, 3, 0, Math.PI * 2);
    ctx.fillStyle = '#fff08a';
    ctx.fill();

    ctx.fillStyle = hot;
    ctx.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('TRANSIENT + DECAY WAVE  ·  ' + fmtMs(dsp.decayMs) + '  ·  PUNCH ' + Math.round(dsp.punchN * 100) + '%', lx + 8, ly + 10);

    // Right Half: Filter + Drive + Drum Buss Curve (or MPE X/Y/Z Gauges + Morph Curve on Page 2)
    const rx = 482; const ry = 42; const rw = W - 490; const rh = 72;
    roundRect(ctx, rx, ry, rw, rh, 4);
    ctx.fillStyle = '#080a0f';
    ctx.fill();
    ctx.strokeStyle = hexAlpha(acc, 0.52);
    ctx.stroke();

    if (page === 2) {
      const gx = rx + 8; const gw = 278;
      ctx.fillStyle = hot;
      ctx.fillText('MPE 3D PAD EXPRESSION DEPTH', gx, ry + 10);
      const gauges = [
        { lbl: 'X · GLIDE BEND', val: dsp.mxN, txt: '±' + dsp.mxSt + 'st', col: '#fcce58' },
        { lbl: 'Y · TIMBRE SLIDE', val: dsp.myN, txt: Math.round(dsp.myN * 100) + '%', col: '#48e4ff' },
        { lbl: 'Z · PRESS / BUZZ', val: dsp.mzN, txt: Math.round(dsp.mzN * 100) + '%', col: P31_CORE },
      ];
      for (let gi = 0; gi < gauges.length; gi++) {
        const gy = ry + 16 + gi * 19;
        ctx.fillStyle = '#d6e0ee';
        ctx.font = '700 7.8px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillText(gauges[gi].lbl, gx, gy + 6);
        ctx.textAlign = 'right';
        ctx.fillStyle = gauges[gi].col;
        ctx.fillText(gauges[gi].txt, gx + gw, gy + 6);
        ctx.textAlign = 'left';
        roundRect(ctx, gx, gy + 9, gw, 6, 2);
        ctx.fillStyle = '#161c26';
        ctx.fill();
        roundRect(ctx, gx, gy + 9, Math.max(3, Math.round(gw * gauges[gi].val)), 6, 2);
        ctx.fillStyle = gauges[gi].col;
        ctx.fill();
      }
      ctx.fillStyle = '#bc84ff';
      ctx.fillText('MORPH ' + Math.round(dsp.morphN * 100) + '%', rx + 294, ry + 10);
      drawDrumFilterCurve(ctx, rx + 294, ry + 14, rw - 302, rh - 22, dsp, '#bc84ff', false);
    } else {
      ctx.fillStyle = hot;
      ctx.fillText(
        'DRUM BUSS + FILTER  ·  ' + fmtHz(dsp.filtHz) + '  Q ' + Math.round(dsp.resN * 100) + '%  DRV ' + Math.round(dsp.driveN * 100) + '%  BOOM ' + Math.round(dsp.boomN * 100) + '%',
        rx + 8,
        ry + 10
      );
      drawDrumFilterCurve(ctx, rx + 8, ry + 13, rw - 16, rh - 24, dsp, acc, true);
    }

    // ── Bottom 8-Knob Strip (y=117..156) ──
    roundRect(ctx, 6, 117, W - 12, 39, 4);
    ctx.fillStyle = 'rgba(9, 12, 18, 0.97)';
    ctx.fill();
    ctx.strokeStyle = '#384050';
    ctx.lineWidth = 1;
    ctx.stroke();

    const touched = Array.isArray(state.touched_encoders) ? state.touched_encoders : [];
    let activeTouch = -1;
    for (let col = 0; col < 8; col++) {
      const x0 = col * COL_W;
      const it = items[col];
      const isT = !!touched[col];
      if (isT) activeTouch = col;
      if (col > 0) {
        ctx.fillStyle = '#282e3a';
        ctx.fillRect(x0, 119, 1, 35);
      }
      if (isT) {
        roundRect(ctx, x0 + 2, 118, COL_W - 4, 37, 3);
        ctx.fillStyle = '#181e2a';
        ctx.fill();
        ctx.strokeStyle = acc;
        ctx.lineWidth = 1.2;
        ctx.stroke();
      }
      const kx = x0 + 21;
      const ky = 137;
      const kr = 12;
      const norm = clamp(it.norm, 0, 1);
      const startRad = (135 * Math.PI) / 180;
      const valRad = startRad + norm * ((270 * Math.PI) / 180);
      ctx.beginPath();
      ctx.arc(kx, ky, kr, startRad, (405 * Math.PI) / 180, false);
      ctx.strokeStyle = '#2c3440';
      ctx.lineWidth = 3;
      ctx.lineCap = 'round';
      ctx.stroke();
      if (norm > 0.004) {
        ctx.beginPath();
        ctx.arc(kx, ky, kr, startRad, valRad, false);
        ctx.strokeStyle = acc;
        ctx.lineWidth = 3;
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.arc(kx, ky, 7, 0, Math.PI * 2);
      ctx.fillStyle = '#141820';
      ctx.fill();
      ctx.strokeStyle = '#7e8898';
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(kx, ky);
      ctx.lineTo(kx + Math.cos(valRad) * 6, ky + Math.sin(valRad) * 6);
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.6;
      ctx.stroke();

      ctx.fillStyle = isT ? '#ffffff' : '#c4cede';
      ctx.font = '700 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(it.n, x0 + 39, 131);
      ctx.fillStyle = isT ? acc : '#f6faff';
      ctx.font = '800 11px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(String(it.val).slice(0, 9), x0 + 39, 146);
    }

    if (activeTouch >= 0) {
      const it = items[activeTouch];
      drawTouchOverlay(ctx, activeTouch, { n: it.n, v: it.val, min: 0, max: 1, unit: '', _norm: it.norm }, acc, 45);
    }
  }

  /* ── Mode 5: Multi-Slot Hardware Looper (Grid/Freeform + Live Instrument/Source + Per-Slot Badges + Hold-to-Delete) ── */
  const LOOPER_TRACK_FX_SPECS = [
    { id: 'smart_eq',     n: 'SMART EQ',  min: -1, max: 1, def: 0, bipolar: true,  accent: '#58b6ff', sub: 'WARM ↔ AIR' },
    { id: 'smart_comp',   n: 'SMART CMP', min: 0,  max: 1, def: 0, bipolar: false, accent: '#ff9e40', sub: 'PUNCH/GLUE' },
    { id: 'drive',        n: 'DRIVE',     min: 0,  max: 1, def: 0, bipolar: false, accent: '#ff5268', sub: 'TUBE WARM' },
    { id: 'filter',       n: 'FILTER',    min: -1, max: 1, def: 0, bipolar: true,  accent: '#3ad8ff', sub: 'LPF ↔ HPF' },
    { id: 'width',        n: 'WIDTH',     min: 0,  max: 1, def: 0, bipolar: false, accent: '#4dff88', sub: 'STEREO WID' },
    { id: 'smart_delay',  n: 'SMART DLY', min: 0,  max: 1, def: 0, bipolar: false, accent: '#c078ff', sub: 'SYNC DUB' },
    { id: 'smart_reverb', n: 'SMART REV', min: 0,  max: 1, def: 0, bipolar: false, accent: '#6ce8d4', sub: 'HALL SPACE' },
    { id: 'pump',         n: 'PUMP',      min: 0,  max: 1, def: 0, bipolar: false, accent: '#fcce58', sub: 'SIDECHAIN' },
  ];

  const LOOPER_MASTER_FX_SPECS = [
    { id: 'filter', n: 'FILTER', min: -1, max: 1, def: 0, bipolar: true,  accent: '#3ad8ff', sub: 'DJ SWEEP' },
    { id: 'reverb', n: 'REVERB', min: 0,  max: 1, def: 0, bipolar: false, accent: '#6ce8d4', sub: 'WASHOUT' },
    { id: 'delay',  n: 'DELAY',  min: 0,  max: 1, def: 0, bipolar: false, accent: '#c078ff', sub: 'DUB ECHO' },
    { id: 'pump',   n: 'PUMP',   min: 0,  max: 1, def: 0, bipolar: false, accent: '#fcce58', sub: 'CLUB PUMP' },
    { id: 'trance', n: 'TRANCE', min: 0,  max: 1, def: 0, bipolar: false, accent: '#ff64d8', sub: '1/16 GATE' },
    { id: 'drive',  n: 'DRIVE',  min: 0,  max: 1, def: 0, bipolar: false, accent: '#ff5268', sub: 'ANALOG' },
    { id: 'crush',  n: 'LO-FI',  min: 0,  max: 1, def: 0, bipolar: false, accent: '#ff9e40', sub: 'BITCRUSH' },
    { id: 'width',  n: 'WIDTH',  min: -1, max: 1, def: 0, bipolar: true,  accent: '#4dff88', sub: 'MONO↔WIDE' },
  ];

  function formatLooperFxVal(spec, rawVal) {
    const v = clamp(Number(rawVal != null ? rawVal : spec.def), spec.min, spec.max);
    if (spec.bipolar) {
      if (Math.abs(v) < 0.025) return 'FLAT';
      if (spec.id === 'filter') return (v < 0 ? 'LP ' : 'HP ') + Math.round(Math.abs(v) * 100) + '%';
      return (v > 0 ? '+' : '') + Math.round(v * 100) + '%';
    }
    return Math.round(v * 100) + '%';
  }

  function renderLooperFx(ctx, state) {
    const looper = state.looper || {};
    const isMaster = looper.fx_mode === 'master';
    const allSlots = Array.isArray(looper.slots) ? looper.slots : [];
    const selIdx = clamp(Number(looper.selected_slot || 0), 0, Math.max(0, allSlots.length - 1));
    const selSlot = allSlots[selIdx] || { slot: selIdx, fx: {}, fx_bypass: false };
    const specs = isMaster ? LOOPER_MASTER_FX_SPECS : LOOPER_TRACK_FX_SPECS;
    const fxVals = isMaster ? (looper.master_fx || {}) : (selSlot.fx || {});
    const isBypass = isMaster ? !!looper.master_fx_bypass : !!selSlot.fx_bypass;
    const hdrAccent = isMaster ? '#ff64d8' : '#3ad8ff';

    drawAnodizedChassis(ctx, { top: '#1c2432', mid: '#141a24', bottom: '#0b0e15', accent: hdrAccent }, false);

    // Header bar (y=5..32)
    roundRect(ctx, 6, 5, W - 12, 27, 4);
    ctx.fillStyle = '#090c12';
    ctx.fill();
    ctx.strokeStyle = withAlpha(hdrAccent, 0.55);
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.font = 'bold 12px "SF Pro Display", -apple-system, sans-serif';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = hdrAccent;
    ctx.fillText(isMaster ? '◆ MASTER SESSION · DJ FX' : ('◆ TRACK L' + (selIdx + 1) + ' · SMART FX'), 14, 19);

    // Header action pills (Bypass / Reset / Switch / Drop / Done)
    const pills = [
      { x: 458, w: 94,  label: isBypass ? 'BYPASSED' : 'ACTIVE', color: isBypass ? '#ff5268' : '#3ae47a' },
      { x: 558, w: 84,  label: 'RESET',  color: '#fcce58' },
      { x: 648, w: 122, label: isMaster ? '→ TRACK FX' : '→ MASTER DJ', color: isMaster ? '#3ad8ff' : '#ff64d8' },
      isMaster ? { x: 776, w: 78, label: 'DROP!', color: '#ff9e40' } : { x: 776, w: 78, label: 'UPPER: TRK', color: '#7a8ca8' },
      { x: 860, w: 88,  label: '✕ DONE', color: '#ff546c' },
    ];
    for (let pi = 0; pi < pills.length; pi++) {
      const p = pills[pi];
      roundRect(ctx, p.x, 8, p.w, 21, 3);
      ctx.fillStyle = withAlpha(p.color, 0.16);
      ctx.fill();
      ctx.strokeStyle = withAlpha(p.color, 0.72);
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.font = 'bold 10px "SF Mono", Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.fillStyle = '#eef5ff';
      ctx.fillText(p.label, p.x + p.w * 0.5, 19);
    }

    // 8 Glowing Smart FX Pedal Cards (aligned 1:1 with Encoders 1..8)
    const cardY = 38;
    const cardH = 116;
    for (let i = 0; i < 8; i++) {
      const sp = specs[i];
      const rawV = fxVals[sp.id] != null ? Number(fxVals[sp.id]) : sp.def;
      const norm = clamp((rawV - sp.min) / Math.max(0.0001, sp.max - sp.min), 0, 1);
      const engaged = !isBypass && (sp.bipolar ? Math.abs(rawV) > 0.025 : rawV > 0.02);
      const col = isBypass ? '#5e6b80' : sp.accent;
      const x0 = i * COL_W + 4;
      const cw = COL_W - 8;

      roundRect(ctx, x0, cardY, cw, cardH, 6);
      ctx.fillStyle = engaged ? withAlpha(col, 0.16) : '#0d111a';
      ctx.fill();
      ctx.strokeStyle = engaged ? withAlpha(col, 0.88) : 'rgba(255,255,255,0.14)';
      ctx.lineWidth = engaged ? 1.6 : 1;
      ctx.stroke();

      // Pedal header + active LED
      ctx.beginPath();
      ctx.arc(x0 + 11, cardY + 13, 3.3, 0, Math.PI * 2);
      ctx.fillStyle = engaged ? col : '#343c4c';
      ctx.fill();
      ctx.font = 'bold 10px "SF Mono", Menlo, monospace';
      ctx.textAlign = 'left';
      ctx.fillStyle = engaged ? '#ffffff' : '#9fb0c8';
      ctx.fillText(sp.n, x0 + 19, cardY + 14);

      // Rotary dial arc
      const cx = x0 + cw * 0.5;
      const cy = cardY + 56;
      const rad = 24;
      const aStart = Math.PI * 0.75;
      const aSpan = Math.PI * 1.5;
      ctx.beginPath();
      ctx.arc(cx, cy, rad, aStart, aStart + aSpan);
      ctx.strokeStyle = 'rgba(255,255,255,0.14)';
      ctx.lineWidth = 4.5;
      ctx.stroke();

      ctx.beginPath();
      if (sp.bipolar) {
        const aMid = aStart + aSpan * 0.5;
        const aVal = aStart + aSpan * norm;
        ctx.arc(cx, cy, rad, Math.min(aMid, aVal), Math.max(aMid, aVal));
      } else {
        ctx.arc(cx, cy, rad, aStart, aStart + aSpan * Math.max(0.02, norm));
      }
      ctx.strokeStyle = col;
      ctx.lineWidth = 4.5;
      ctx.stroke();

      // Value inside dial + subtitle below
      ctx.font = 'bold 11px "SF Mono", Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.fillStyle = '#ffffff';
      ctx.fillText(formatLooperFxVal(sp, rawV), cx, cy + 1);

      ctx.font = '600 9px "SF Mono", Menlo, monospace';
      ctx.fillStyle = withAlpha(col, 0.9);
      ctx.fillText(sp.sub, cx, cardY + 98);
    }
  }

  function renderLooper(ctx, state) {
    if (state && state.looper && (state.looper.fx_mode === 'track' || state.looper.fx_mode === 'master')) {
      renderLooperFx(ctx, state);
      return;
    }
    drawAnodizedChassis(ctx, { top: '#1c2432', mid: '#141a24', bottom: '#0b0e15', accent: '#48d4ff' }, false);

    const looper = state.looper || {};
    const allSlots = Array.isArray(looper.slots) && looper.slots.length >= 8
      ? looper.slots
      : Array.from({ length: 8 }, (_, i) => ({ slot: i, name: 'LOOP ' + (i + 1), state: 'empty', bars: 4, phase: 0, level: 0.85 }));
    const slotCount = Math.max(8, Number(looper.slot_count || allSlots.length));
    const slotOffset = clamp(Number(looper.slot_offset || 0), 0, Math.max(0, allSlots.length - 8));
    const slots = allSlots.slice(slotOffset, slotOffset + 8);
    const tempo = Number(looper.tempo || state.tempo || 120);
    const timingMode = String(looper.timing_mode || 'grid').toLowerCase().trim();
    const isFreeform = timingMode === 'freeform';
    const masterDur = Number(looper.master_duration_s);
    const ffBpm = Number(looper.freeform_bpm);
    const sel = Number(looper.selected_slot || 0);
    const srcInfo = resolveLooperLiveSource(state);
    const cycInfo = normalizeLooperCycle(looper);
    const bands = extractBands(state, 32, 1.0, 1.0);

    roundRect(ctx, 6, 5, W - 12, 29, 4);
    ctx.fillStyle = 'rgba(10, 13, 20, 0.92)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(72,212,255,0.45)';
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(16, 19.5, 4, 0, Math.PI * 2);
    ctx.fillStyle = isFreeform ? '#3ae47a' : '#58d4f6';
    ctx.fill();
    ctx.fillStyle = '#f4f7fc';
    ctx.font = '800 13px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText(slotCount > 8 ? ('L' + (slotOffset + 1) + '–' + (slotOffset + 8) + '/' + slotCount) : 'LOOPER', 25, 24);

    // Active Timing Mode Pill (GRID 120 BPM vs FREEFORM · M:3.84s)
    let tmTxt;
    const tmCol = isFreeform ? '#3ae47a' : '#58b6ff';
    if (isFreeform) {
      if (Number.isFinite(masterDur) && masterDur > 0) tmTxt = 'FREEFORM · M:' + masterDur.toFixed(2) + 's';
      else if (Number.isFinite(ffBpm) && ffBpm > 0) tmTxt = 'FREEFORM · ~' + Math.round(ffBpm) + 'BPM';
      else tmTxt = 'FREEFORM · READY';
    } else {
      const bpmS = Math.abs(tempo - Math.round(tempo)) < 0.05 ? String(Math.round(tempo)) : tempo.toFixed(1);
      tmTxt = 'GRID ' + bpmS + ' BPM';
    }
    roundRect(ctx, 108, 8, 178, 22, 4);
    ctx.fillStyle = '#101620';
    ctx.fill();
    ctx.strokeStyle = tmCol;
    ctx.lineWidth = 1.1;
    ctx.stroke();
    ctx.textAlign = 'center';
    ctx.fillStyle = tmCol;
    ctx.font = '800 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(tmTxt.slice(0, 22), 197, 22.5);

    // Active Live Instrument / Source Badge (x=292..614)
    roundRect(ctx, 292, 8, 322, 22, 4);
    ctx.fillStyle = '#12141e';
    ctx.fill();
    ctx.strokeStyle = srcInfo.color;
    ctx.lineWidth = 1.2;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(304, 19, 4, 0, Math.PI * 2);
    ctx.fillStyle = srcInfo.color;
    ctx.fill();
    ctx.textAlign = 'left';
    ctx.fillStyle = srcInfo.color;
    ctx.font = '800 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(srcInfo.label.slice(0, 34), 314, 22.5);

    // Live audio-reactive input rainbow FFT pocket (x=620..802)
    drawMiniRainbowFft(ctx, 620, 8, 182, 22, state, { bars: 16, label: 'IN' });

    // Active Cycle Mode Badge (REC→PLAY vs REC→OVDB, x=808..948)
    roundRect(ctx, 808, 8, W - 820, 22, 4);
    ctx.fillStyle = '#12161e';
    ctx.fill();
    ctx.strokeStyle = cycInfo.color;
    ctx.lineWidth = 1.2;
    ctx.stroke();
    ctx.textAlign = 'center';
    ctx.fillStyle = cycInfo.color;
    ctx.fillText(cycInfo.label, 808 + (W - 820) * 0.5, 22.5);
    ctx.textAlign = 'left';

    const STATE_COLORS = {
      recording: '#f43a44',
      armed: '#ffad33',
      overdubbing: '#f8a22a',
      playing: '#3ae47a',
      muted: '#4888f6',
      stopped: '#6092d4',
      empty: '#4c5464',
    };
    const STATE_LABELS = { recording: 'REC', armed: 'HIT PAD', overdubbing: 'OVDB', playing: 'PLAY', muted: 'MUTE', stopped: 'STOP', empty: 'EMPTY' };

    for (let i = 0; i < 8; i++) {
      const s = slots[i] || { slot: slotOffset + i, state: 'empty', bars: 4, phase: 0, level: 0.85 };
      const realIdx = s.slot != null ? Number(s.slot) : (slotOffset + i);
      const isSel = realIdx === sel;
      const x0 = i * COL_W;
      const cx = x0 + 60;
      const cy = 94;
      const st = String(s.state || 'empty');
      const col = STATE_COLORS[st] || '#647082';
      const holdP = clamp(Number(s.hold_progress || 0), 0, 1);
      const holding = holdP > 0;

      roundRect(ctx, x0 + 4, 38, COL_W - 8, 116, 6);
      ctx.fillStyle = holding ? 'rgba(46, 12, 18, 0.96)' : (isSel ? 'rgba(18, 24, 36, 0.92)' : 'rgba(12, 16, 24, 0.82)');
      ctx.fill();
      ctx.strokeStyle = holding ? '#ff3444' : (isSel ? col : 'rgba(255,255,255,0.12)');
      ctx.lineWidth = (holding || isSel) ? 2.2 : 1;
      ctx.stroke();

      // Top slot row: Left = L1 · 4B (grid) or L1 · 2× (freeform), Right = per-slot source micro-badge
      const mult = Math.max(1, Math.floor(Number(s.multiplier || 1)));
      const slotHdr = isFreeform ? ('L' + (realIdx + 1) + ' · ' + mult + '×') : ('L' + (realIdx + 1) + ' · ' + (s.bars || 4) + 'B');
      ctx.textAlign = 'left';
      ctx.fillStyle = holding ? '#ffdce0' : (isFreeform ? '#78f6a8' : '#dce2ee');
      ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(slotHdr, x0 + 9, 51);

      const sb = resolveLooperSlotBadge(s, looper);
      roundRect(ctx, x0 + 79, 41, 32, 13, 3);
      ctx.fillStyle = '#141822';
      ctx.fill();
      ctx.strokeStyle = sb.color;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = sb.color;
      ctx.font = '800 7.8px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(sb.label, x0 + 95, 50.5);

      if (holding) {
        const rh = 31;
        ctx.beginPath();
        ctx.arc(cx, cy, rh, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(120, 24, 34, 0.65)';
        ctx.lineWidth = 4.5;
        ctx.stroke();

        ctx.save();
        const hStart = -Math.PI / 2;
        const hEnd = hStart + Math.max(0.06, holdP) * Math.PI * 2;
        ctx.beginPath();
        ctx.arc(cx, cy, rh, hStart, hEnd, false);
        ctx.strokeStyle = '#ff2a3e';
        ctx.lineWidth = 5;
        ctx.lineCap = 'round';
        ctx.stroke();
        ctx.restore();
      }

      const r = 24;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.strokeStyle = '#252c38';
      ctx.lineWidth = 5;
      ctx.stroke();

      const ph = clamp(Number(s.phase || 0), 0, 1);
      if (st !== 'empty') {
        ctx.strokeStyle = hexAlpha(col, 0.72);
        ctx.lineWidth = 2;
        for (let wi = 0; wi < 12; wi++) {
          const ang = -Math.PI / 2 + (wi / 12) * Math.PI * 2;
          const bval = bands[(i * 4 + wi) % 32];
          const rIn = 14.5;
          const rOut = 15.5 + bval * 6.0;
          ctx.beginPath();
          ctx.moveTo(cx + Math.cos(ang) * rIn, cy + Math.sin(ang) * rIn);
          ctx.lineTo(cx + Math.cos(ang) * rOut, cy + Math.sin(ang) * rOut);
          ctx.stroke();
        }
        ctx.beginPath();
        ctx.arc(cx, cy, 14, 0, Math.PI * 2);
        ctx.fillStyle = holding ? '#2e0c12' : (i === sel ? '#121824' : '#0c1018');
        ctx.fill();

        const start = -Math.PI / 2;
        const end = start + Math.max(0.06, ph) * Math.PI * 2;
        ctx.save();
        ctx.beginPath();
        ctx.arc(cx, cy, r, start, end, false);
        ctx.strokeStyle = col;
        ctx.lineWidth = 5;
        ctx.lineCap = 'round';
        ctx.stroke();
        ctx.restore();
      }

      ctx.fillStyle = holding ? '#ff606c' : col;
      ctx.font = '800 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(holding ? (Math.round(holdP * 100) + '%') : (STATE_LABELS[st] || st.slice(0, 4).toUpperCase()), cx, cy + 4);

      if (holding) {
        roundRect(ctx, x0 + 10, 132, COL_W - 20, 17, 3);
        ctx.fillStyle = '#e21c2c';
        ctx.fill();
        ctx.strokeStyle = '#ffa8ae';
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.fillStyle = '#ffffff';
        ctx.font = '800 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillText('HOLD CLR', cx, 144);
      } else {
        ctx.fillStyle = '#9aa6ba';
        ctx.font = '600 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillText('LVL ' + Math.round(clamp(Number(s.level != null ? s.level : 0.85), 0, 1) * 100) + '%', cx, 144);
      }
      ctx.textAlign = 'left';
    }
  }

  /* ── Mode 6: 8-Channel Mixer Mode (Live Stereo VU Bridge + Master FFT) ── */
  function renderMixer(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#202632', mid: '#161a24', bottom: '#0c0f15', accent: '#58b6ff' }, false);

    roundRect(ctx, 14, 6, W - 28, 24, 4);
    ctx.fillStyle = 'rgba(10, 12, 18, 0.9)';
    ctx.fill();
    ctx.fillStyle = '#f2f6fc';
    ctx.font = '800 12px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText('HYPNOMIX 8-CHANNEL MIXER  •  LIVE VU BRIDGE', 24, 22);
    // Vivid Master Bus Rainbow FFT pocket
    drawMiniRainbowFft(ctx, 520, 8, W - 538, 20, state, { bars: 28, label: 'MST' });

    const tracks = Array.isArray(state.tracks) ? state.tracks : [];
    for (let i = 0; i < 8; i++) {
      const tr = tracks[i] || { name: 'Track ' + (i + 1), vol_db: -6, meter: 0.38, mute: false, solo: false, pan: 0 };
      const x0 = i * COL_W;
      roundRect(ctx, x0 + 4, 34, COL_W - 8, 120, 5);
      ctx.fillStyle = 'rgba(15, 18, 26, 0.88)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,0.14)';
      ctx.stroke();

      ctx.fillStyle = tr.color || '#58b6ff';
      ctx.fillRect(x0 + 6, 36, COL_W - 12, 3);

      ctx.fillStyle = '#eef2f8';
      ctx.font = '700 10px -apple-system, BlinkMacSystemFont, sans-serif';
      ctx.fillText(String(tr.name || ('TR ' + (i + 1))).toUpperCase().slice(0, 12), x0 + 10, 52);

      // Left pocket mini Pan Arc
      const pan = clamp(Number(tr.pan || 0), -1, 1);
      const px = x0 + 23; const py = 78;
      ctx.beginPath();
      ctx.arc(px, py, 10, (135 * Math.PI) / 180, (405 * Math.PI) / 180, false);
      ctx.strokeStyle = '#343c4a';
      ctx.lineWidth = 2.2;
      ctx.stroke();
      const pang = ((-90 + pan * 135) * Math.PI) / 180;
      ctx.beginPath();
      ctx.moveTo(px, py); ctx.lineTo(px + Math.cos(pang) * 8, py + Math.sin(pang) * 8);
      ctx.strokeStyle = '#58b6ff';
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = '#768296';
      ctx.font = '700 7.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText('PAN', px, 98);
      ctx.textAlign = 'left';

      // Stereo VU bars
      const meter = clamp(Number(tr.meter != null ? tr.meter : 0.35), 0, 1);
      const my = 58;
      const mh = 72;
      ctx.fillStyle = '#1b202c';
      ctx.fillRect(x0 + 44, my, 12, mh);
      ctx.fillRect(x0 + 62, my, 12, mh);
      const fillH = Math.round(mh * meter);
      if (fillH > 0) {
        const mg = ctx.createLinearGradient(0, my + mh, 0, my);
        mg.addColorStop(0, '#3ae47a');
        mg.addColorStop(0.7, '#f8c434');
        mg.addColorStop(1, '#f24848');
        ctx.fillStyle = mg;
        ctx.fillRect(x0 + 45, my + mh - fillH, 10, fillH);
        ctx.fillRect(x0 + 63, my + mh - fillH, 10, fillH);
      }

      // Right pocket M / S badges
      roundRect(ctx, x0 + 84, 62, 24, 16, 3);
      ctx.fillStyle = tr.mute ? '#d68820' : '#1c202a';
      ctx.fill();
      ctx.strokeStyle = tr.mute ? '#f8a834' : '#343a48';
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = tr.mute ? '#0a0c10' : '#788090';
      ctx.font = '800 9px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText('M', x0 + 96, 73);

      roundRect(ctx, x0 + 84, 84, 24, 16, 3);
      ctx.fillStyle = tr.solo ? '#38c4ec' : '#1c202a';
      ctx.fill();
      ctx.strokeStyle = tr.solo ? '#58d4f6' : '#343a48';
      ctx.stroke();
      ctx.fillStyle = tr.solo ? '#0a0c10' : '#788090';
      ctx.fillText('S', x0 + 96, 95);
      ctx.textAlign = 'left';

      const db = Number(tr.vol_db != null ? tr.vol_db : 0);
      ctx.fillStyle = '#b4c0d4';
      ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText((db >= 0 ? '+' : '') + db.toFixed(1) + ' dB', x0 + 10, 146);
    }
  }

  /* ── Mode 7: MPE Expressive Synth Mode (Patch/Category + Scale/Key + 8 Synth Knobs) ── */
  function renderMpe(ctx, state) {
    const synth = (state && state.synth) || {};
    const mpe = (state && state.mpe) || {};
    const catInfo = resolveSynthCategoryStyle(synth);
    const catTh = catInfo.theme;
    const acc = catTh.accent;
    drawAnodizedChassis(ctx, catTh, false);

    const patchName = String(synth.patch_name || synth.patch || synth.preset || 'Sub 808 Glide').slice(0, 24);
    const root = String(synth.scale_root || mpe.scale_root || 'A').toUpperCase();
    const scale = String(synth.scale_name || mpe.scale_name || 'Minor').toUpperCase();
    const oct = Number(synth.octave != null ? synth.octave : (mpe.octave != null ? mpe.octave : 3));
    const inKeyRaw = synth.in_key != null ? synth.in_key : mpe.in_key;
    const layoutMode = String(synth.layout_mode || mpe.layout_mode || (inKeyRaw !== false ? 'IN KEY' : 'CHROMATIC')).toUpperCase();
    const pbRng = mpe.pitch_bend_range || 48;
    const pb = clamp(Number(mpe.pitch_bend || 0), -1, 1);
    const slide = clamp(Number(mpe.slide || 0), 0, 1);
    const pres = clamp(Number(mpe.pressure || 0), 0, 1);
    const spRes = resolveMpeSynthParams(state);
    const page = spRes.page;
    const items = spRes.items;
    const spDsp = spRes.dsp;

    roundRect(ctx, 8, 6, W - 16, 48, 5);
    ctx.fillStyle = 'rgba(10, 10, 18, 0.92)';
    ctx.fill();
    ctx.strokeStyle = acc;
    ctx.lineWidth = 1.1;
    ctx.stroke();

    // MPE badge pill + Category · Patch Name
    roundRect(ctx, 16, 11, 44, 17, 4);
    ctx.fillStyle = acc;
    ctx.fill();
    ctx.textAlign = 'center';
    ctx.fillStyle = '#0a0a10';
    ctx.font = '800 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('MPE', 38, 22.5);
    ctx.textAlign = 'left';

    ctx.fillStyle = '#faf8ff';
    ctx.font = '800 14.5px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText(catInfo.label + ' · ' + patchName, 68, 24.5);

    if (synth.editor_open) {
      roundRect(ctx, 476, 12, 98, 15, 3);
      ctx.fillStyle = '#181428';
      ctx.fill();
      ctx.strokeStyle = acc;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = acc;
      ctx.font = '800 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText('SYNTH P' + (page + 1) + '/3', 525, 22.5);
      ctx.textAlign = 'left';
    }

    // Scale + Root + Mode + Octave pill
    const scaleBadge = root + ' ' + scale + ' · ' + layoutMode + ' · OCT ' + oct;
    roundRect(ctx, 16, 33, 340, 16, 3);
    ctx.fillStyle = '#121020';
    ctx.fill();
    ctx.strokeStyle = hexAlpha(acc, 0.62);
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = acc;
    ctx.font = '800 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(scaleBadge.slice(0, 34), 24, 44);
    ctx.fillStyle = '#bac2d6';
    ctx.font = '700 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('MPE PB ±' + pbRng + ' ST · CC74', 366, 44);

    // Vivid Category-Colored Harmonic + Filter Visualizer Pocket (x=586..944, y=10..50)
    const vx = 586; const vy = 10; const vw = W - 602; const vh = 40;
    roundRect(ctx, vx, vy, vw, vh, 4);
    ctx.fillStyle = '#070910';
    ctx.fill();
    ctx.strokeStyle = hexAlpha(acc, 0.62);
    ctx.stroke();

    const bands = extractBands(state, 22, 1.08, 1.0);
    const bw = (vw - 10) / 22;
    const baseH = Number(catTh.hue != null ? catTh.hue : 0.76);
    for (let bi = 0; bi < 22; bi++) {
      const bx = Math.round(vx + 5 + bi * bw);
      const bh = Math.max(3, Math.round(bands[bi] * (vh - 8)));
      const bRgb = hsvToRgb((((baseH + (bi / 22) * 0.28 - 0.1) % 1) + 1) % 1, 0.92, 0.98);
      const by = vy + vh - 3 - bh;
      const barW = Math.max(2, Math.floor(bw) - 2);
      ctx.fillStyle = rgba(bRgb, 0.44);
      ctx.fillRect(bx, by, barW, bh);
      ctx.fillStyle = rgba(bRgb, 1);
      ctx.fillRect(bx, by, barW, Math.max(3, Math.floor(bh * 0.52)));
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(bx, Math.max(vy + 2, by - 2), barW, 1.5);
    }
    const fc = spDsp.cutoffHz;
    const qv = 0.75 + spDsp.resN * 4.5;
    ctx.beginPath();
    for (let fi = 0; fi <= 35; fi++) {
      const u = fi / 35;
      const freq = 40 * Math.pow(18000 / 40, u);
      const rr = freq / Math.max(40, fc);
      const mag = 1 / Math.sqrt(Math.pow(1 - rr * rr, 2) + Math.pow(rr / qv, 2));
      const db = clamp(20 * Math.log10(Math.max(1e-4, mag)), -20, 14);
      const py = clamp(vy + vh * 0.52 - (db / 20) * (vh * 0.4), vy + 3, vy + vh - 3);
      const px = vx + 4 + u * (vw - 8);
      if (fi === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.strokeStyle = 'rgba(255,255,255,0.82)';
    ctx.lineWidth = 1.6;
    ctx.stroke();

    // 3 Live MPE Expression Bars (y=60..110)
    const bars = [
      { label: 'PRESSURE (Z)', val: pres, col: P31_CORE },
      { label: 'SLIDE (Y · CC74)', val: slide, col: '#54d4f8' },
      { label: 'GLIDE BEND (X)', val: (pb + 1) * 0.5, col: '#f8b644' },
    ];
    for (let i = 0; i < bars.length; i++) {
      const bx = 12 + i * 314;
      roundRect(ctx, bx, 60, 304, 50, 5);
      ctx.fillStyle = 'rgba(10, 12, 20, 0.9)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(188,132,255,0.38)';
      ctx.stroke();
      ctx.fillStyle = '#ececf8';
      ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(bars[i].label, bx + 10, 76);
      ctx.textAlign = 'right';
      ctx.fillStyle = bars[i].col;
      ctx.fillText(Math.round(bars[i].val * 100) + '%', bx + 294, 76);
      ctx.textAlign = 'left';
      roundRect(ctx, bx + 10, 86, 284, 15, 3);
      ctx.fillStyle = '#181c26';
      ctx.fill();
      const fw = Math.round(284 * clamp(bars[i].val, 0, 1));
      if (fw > 0) {
        roundRect(ctx, bx + 10, 86, fw, 15, 3);
        ctx.fillStyle = bars[i].col;
        ctx.fill();
      }
    }

    // Bottom Compact 8-Knob Live Synth Parameter Strip (y=116..155)
    roundRect(ctx, 6, 116, W - 12, 39, 4);
    ctx.fillStyle = 'rgba(9, 11, 18, 0.96)';
    ctx.fill();
    ctx.strokeStyle = '#383e52';
    ctx.stroke();

    const touched = Array.isArray(state.touched_encoders) ? state.touched_encoders : [];
    for (let col = 0; col < 8; col++) {
      const x0 = col * COL_W;
      const it = items[col];
      const isT = !!touched[col];
      if (col > 0) {
        ctx.fillStyle = '#282e3c';
        ctx.fillRect(x0, 118, 1, 35);
      }
      if (isT) {
        roundRect(ctx, x0 + 2, 117, COL_W - 4, 37, 3);
        ctx.fillStyle = '#181628';
        ctx.fill();
        ctx.strokeStyle = acc;
        ctx.lineWidth = 1.2;
        ctx.stroke();
      }
      const kx = x0 + 20;
      const ky = 136;
      const kr = 11;
      const norm = clamp(it.norm, 0, 1);
      const startRad = (135 * Math.PI) / 180;
      const valRad = startRad + norm * ((270 * Math.PI) / 180);
      ctx.beginPath();
      ctx.arc(kx, ky, kr, startRad, (405 * Math.PI) / 180, false);
      ctx.strokeStyle = '#2c3240';
      ctx.lineWidth = 2.8;
      ctx.lineCap = 'round';
      ctx.stroke();
      if (norm > 0.004) {
        ctx.beginPath();
        ctx.arc(kx, ky, kr, startRad, valRad, false);
        ctx.strokeStyle = acc;
        ctx.lineWidth = 2.8;
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.arc(kx, ky, 6, 0, Math.PI * 2);
      ctx.fillStyle = '#141620';
      ctx.fill();
      ctx.strokeStyle = '#7e8698';
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(kx, ky);
      ctx.lineTo(kx + Math.cos(valRad) * 5.2, ky + Math.sin(valRad) * 5.2);
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.5;
      ctx.stroke();

      ctx.fillStyle = isT ? '#ffffff' : '#c4cee0';
      ctx.font = '700 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(it.n, x0 + 36, 130);
      ctx.fillStyle = isT ? acc : '#f6f8ff';
      ctx.font = '800 10.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(String(it.val).slice(0, 9), x0 + 36, 145);
    }
  }

  /* ── Mode 8: Session / Clip Launcher Mode ── */
  function renderSession(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#182434', mid: '#101824', bottom: '#090d14', accent: '#48ec98' }, false);
    const phase = Number(state.phase || 0);

    roundRect(ctx, 14, 6, W - 28, 24, 4);
    ctx.fillStyle = 'rgba(10, 14, 20, 0.9)';
    ctx.fill();
    ctx.fillStyle = '#f0f6fc';
    ctx.font = '800 12px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('HYPNOMIX SESSION CLIP LAUNCHER  •  8×8 MATRIX', 24, 22);
    // Master live rainbow FFT pocket in header
    drawMiniRainbowFft(ctx, 526, 8, W - 544, 20, state, { bars: 28, hueOffset: 0.25, label: 'LIVE' });

    const tracks = Array.isArray(state.tracks) ? state.tracks : [];
    for (let i = 0; i < 8; i++) {
      const tr = tracks[i] || { name: 'Track ' + (i + 1), clip: 'Clip ' + (i + 1), playing: false };
      const x0 = i * COL_W;
      const playing = !!tr.playing;
      roundRect(ctx, x0 + 4, 34, COL_W - 8, 120, 5);
      ctx.fillStyle = 'rgba(15, 21, 30, 0.9)';
      ctx.fill();
      ctx.strokeStyle = playing ? '#48ec98' : 'rgba(255,255,255,0.14)';
      ctx.lineWidth = playing ? 2 : 1;
      ctx.stroke();

      ctx.fillStyle = tr.color || '#58b6ff';
      ctx.fillRect(x0 + 6, 36, COL_W - 12, 3);
      ctx.fillStyle = '#eef4fa';
      ctx.font = '700 10px -apple-system, BlinkMacSystemFont, sans-serif';
      ctx.fillText(String(tr.name || ('TR ' + (i + 1))).toUpperCase().slice(0, 12), x0 + 10, 54);

      roundRect(ctx, x0 + 10, 64, COL_W - 20, 48, 4);
      ctx.fillStyle = playing ? 'rgba(32, 110, 68, 0.85)' : '#1a202c';
      ctx.fill();
      ctx.strokeStyle = playing ? '#48ec98' : 'rgba(255,255,255,0.14)';
      ctx.stroke();
      ctx.fillStyle = '#f8fbfa';
      ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText((playing ? '▶ ' : '■ ') + String(tr.clip || 'Empty').slice(0, 10), x0 + 16, 92);

      // Clip waveform pocket
      drawMiniWaveform(ctx, x0 + 10, 118, COL_W - 20, 28, playing ? '#48ec98' : '#56667e', phase, playing, i * 0.9);
    }
  }

  /* ── Mode 9: Multi-Pedal Board & Parallel Split View ── */
  function renderPedalboardBoard(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#1a1d24', mid: '#12151b', bottom: '#0a0c10', accent: '#f4a82e' }, false);
    const pb = state.pedalboard || {};
    const parallel = !!pb.parallel_split;
    const pmix = clamp(Number(pb.parallel_mix != null ? pb.parallel_mix : 0.5), 0, 1);
    const devices = Array.isArray(state.devices) && state.devices.length ? state.devices : [
      { name: 'ACE EQ', kind: 'eq', on: true, params: [{ n: 'Low', v: 2, min: -15, max: 15 }, { n: 'Mid', v: -1, min: -15, max: 15 }, { n: 'High', v: 2.5, min: -15, max: 15 }] },
      { name: 'ACE Compressor', kind: 'comp', on: true, params: [{ n: 'Thresh', v: -18, min: -48, max: 0 }, { n: 'Ratio', v: 4, min: 1, max: 20 }] },
      { name: 'HypnoDrive', kind: 'sat', on: true, params: [{ n: 'Drive', v: 60, min: 0, max: 100 }, { n: 'Warmth', v: 70, min: 0, max: 100 }] },
      { name: 'Shimmer Reverb', kind: 'reverb', on: true, params: [{ n: 'Decay', v: 3.2, min: 0.2, max: 8 }, { n: 'Wet', v: 32, min: 0, max: 100 }] },
    ];
    const selIdx = clamp(Number(state.selected_device_idx || 0), 0, Math.max(0, devices.length - 1));
    const trackName = String(state.track_name || 'Master').toUpperCase().slice(0, 14);

    roundRect(ctx, 14, 5, W - 28, 24, 4);
    ctx.fillStyle = 'rgba(10, 12, 18, 0.9)';
    ctx.fill();
    ctx.strokeStyle = parallel ? '#4dff88' : 'rgba(244,168,46,0.45)';
    ctx.stroke();

    ctx.fillStyle = '#f4f7fc';
    ctx.font = '800 11px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('PEDALBOARD · ' + trackName + ' · ' + (parallel ? ('PARALLEL A/B (' + Math.round(pmix * 100) + '% WET)') : 'SERIES CHAIN'), 24, 21);
    drawMiniRainbowFft(ctx, 486, 8, 198, 18, state, { bars: 18 });
    ctx.textAlign = 'right';
    ctx.fillStyle = '#fcce58';
    ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('SHIFT+◀/▶ REORDER · CLICK TO ZOOM', W - 24, 20);
    ctx.textAlign = 'left';

    const count = Math.min(4, devices.length);
    const cardW = 204;
    const gap = 34;
    const startX = 18;
    for (let i = 0; i < 4; i++) {
      const x0 = startX + i * (cardW + gap);
      const y0 = 35;
      const ch = 115;
      if (i >= count) {
        roundRect(ctx, x0, y0, cardW, ch, 8);
        ctx.fillStyle = '#0e1118';
        ctx.fill();
        ctx.strokeStyle = '#343e4e';
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.textAlign = 'center';
        ctx.fillStyle = '#8694aa';
        ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillText('SLOT ' + (i + 1) + ' · CHAIN METER', x0 + cardW * 0.5, y0 + 18);
        ctx.textAlign = 'left';
        drawMiniRainbowFft(ctx, x0 + 12, y0 + 28, cardW - 24, ch - 40, state, { bars: 16, hueOffset: i * 0.15 });
        continue;
      }

      const d = devices[i];
      const theme = STOMPBOX_THEMES[classifyCategory(d)] || STOMPBOX_THEMES.eq;
      const bypassed = d.on === false;
      const isSel = i === selIdx;

      if (i < count - 1) {
        const cy = 92;
        ctx.save();
        ctx.strokeStyle = parallel ? '#4dff88' : '#f4a82e';
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.moveTo(x0 + cardW, cy);
        ctx.bezierCurveTo(x0 + cardW + 12, cy + 8, x0 + cardW + gap - 12, cy - 8, x0 + cardW + gap, cy);
        ctx.stroke();
        ctx.restore();
        if (parallel) {
          ctx.strokeStyle = '#54d4f8';
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(x0 + 20, 154);
          ctx.lineTo(x0 + cardW + gap + 20, 154);
          ctx.stroke();
        }
      }

      const grad = ctx.createLinearGradient(0, y0, 0, y0 + ch);
      if (bypassed) { grad.addColorStop(0, '#242830'); grad.addColorStop(1, '#13161b'); }
      else { grad.addColorStop(0, theme.top); grad.addColorStop(1, theme.bottom); }
      roundRect(ctx, x0, y0, cardW, ch, 8);
      ctx.fillStyle = grad;
      ctx.fill();
      ctx.strokeStyle = isSel ? '#ffffff' : (bypassed ? '#565c68' : theme.accent);
      ctx.lineWidth = isSel ? 2.2 : 1.2;
      ctx.stroke();

      ctx.fillStyle = bypassed ? '#969ca8' : '#ffffff';
      ctx.font = '800 11px -apple-system, BlinkMacSystemFont, sans-serif';
      ctx.fillText(String(d.name || ('FX ' + (i + 1))).toUpperCase().slice(0, 16), x0 + 10, y0 + 19);
      drawFootswitchLed(ctx, x0 + cardW - 18, y0 + 16, theme.led, !bypassed);

      const params = Array.isArray(d.params) ? d.params.slice(0, 3) : [];
      for (let ki = 0; ki < params.length; ki++) {
        const kp = params[ki];
        const kx = x0 + 36 + ki * 64;
        const ky = y0 + 54;
        const nrm = paramNorm(kp);
        const startRad = (135 * Math.PI) / 180;
        const valRad = startRad + nrm * ((270 * Math.PI) / 180);
        ctx.beginPath();
        ctx.arc(kx, ky, 15, startRad, (405 * Math.PI) / 180);
        ctx.strokeStyle = 'rgba(0,0,0,0.5)';
        ctx.lineWidth = 3;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(kx, ky, 15, startRad, valRad);
        ctx.strokeStyle = bypassed ? '#7b828e' : theme.accent;
        ctx.lineWidth = 3;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(kx, ky, 11, 0, Math.PI * 2);
        ctx.fillStyle = '#181c24';
        ctx.fill();
        ctx.beginPath();
        ctx.moveTo(kx, ky);
        ctx.lineTo(kx + Math.cos(valRad) * 9, ky + Math.sin(valRad) * 9);
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1.8;
        ctx.stroke();
        ctx.textAlign = 'center';
        ctx.fillStyle = '#dce4f0';
        ctx.font = '700 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillText(String(kp.n || '').toUpperCase().slice(0, 6), kx, ky + 24);
        ctx.textAlign = 'left';
      }

      const fx = x0 + cardW * 0.5;
      const fy = y0 + ch - 14;
      ctx.beginPath();
      ctx.arc(fx, fy, 9, 0, Math.PI * 2);
      ctx.fillStyle = '#bcc4d0';
      ctx.fill();
      ctx.strokeStyle = '#323842';
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(fx, fy, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = '#eef2f8';
      ctx.fill();
    }
  }

  /* ── Mode 10: MPE X/Y/Pressure Touch-FX Morph Radar ── */
  function renderMorph(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#2b1648', mid: '#1c0e32', bottom: '#0e071a', accent: '#bc84ff' }, false);
    const morph = state.morph || {};
    const mx = clamp(Number(morph.x != null ? morph.x : 0.5), 0, 1);
    const my = clamp(Number(morph.y != null ? morph.y : 0.25), 0, 1);
    const mz = clamp(Number(morph.z != null ? morph.z : 0), 0, 1);
    const active = !!morph.active;

    roundRect(ctx, 14, 6, W - 28, 25, 4);
    ctx.fillStyle = 'rgba(10, 8, 18, 0.9)';
    ctx.fill();
    ctx.strokeStyle = '#bc84ff';
    ctx.stroke();
    ctx.fillStyle = '#f8f4ff';
    ctx.font = '800 11.5px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('PUSH 3 MPE X/Y/Z TOUCH-FX MORPH PAD', 24, 22);
    drawMiniRainbowFft(ctx, 430, 9, 252, 19, state, { bars: 22, hueOffset: 0.72 });
    ctx.textAlign = 'right';
    ctx.fillStyle = active ? P31_CORE : '#b2a8cc';
    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(active ? '● MORPHING LIVE' : 'DRAG RADAR OR TOUCH PAD', W - 24, 22);
    ctx.textAlign = 'left';

    const rx = 16; const ry = 38; const rw = 404; const rh = 114;
    roundRect(ctx, rx, ry, rw, rh, 5);
    ctx.fillStyle = P31_BG;
    ctx.fill();
    ctx.strokeStyle = P31_GRID;
    ctx.lineWidth = 1.6;
    ctx.stroke();

    ctx.strokeStyle = 'rgba(26,92,50,0.65)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(rx + 4, ry + rh * 0.5); ctx.lineTo(rx + rw - 4, ry + rh * 0.5);
    ctx.moveTo(rx + rw * 0.5, ry + 4); ctx.lineTo(rx + rw * 0.5, ry + rh - 4);
    ctx.stroke();

    const px = rx + 12 + mx * (rw - 24);
    const py = ry + rh - 12 - my * (rh - 24);
    ctx.strokeStyle = 'rgba(77,255,136,0.45)';
    ctx.beginPath();
    ctx.moveTo(rx + 4, py); ctx.lineTo(rx + rw - 4, py);
    ctx.moveTo(px, ry + 4); ctx.lineTo(px, ry + rh - 4);
    ctx.stroke();

    ctx.save();
    const rad = 8 + mz * 18;
    ctx.beginPath();
    ctx.arc(px, py, rad + 6, 0, Math.PI * 2);
    ctx.strokeStyle = 'rgba(84, 212, 248, 0.55)';
    ctx.lineWidth = 1.2;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(px, py, rad, 0, Math.PI * 2);
    ctx.strokeStyle = P31_HOT;
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(px, py, 5, 0, Math.PI * 2);
    ctx.fillStyle = P31_CORE;
    ctx.fill();
    ctx.restore();

    ctx.fillStyle = '#68e2f8';
    ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('LP + WET', rx + 8, ry + 13);
    ctx.textAlign = 'right';
    ctx.fillStyle = '#ec78e0';
    ctx.fillText('HP + WET', rx + rw - 8, ry + 13);
    ctx.textAlign = 'left';

    const filtPct = Math.round((mx * 2 - 1) * 100);
    const bars = [
      { lbl: 'X · FILTER SWEEP', val: mx, txt: (filtPct >= 0 ? '+' : '') + filtPct + '%', col: '#54d4f8' },
      { lbl: 'Y · REVERB / WASHOUT', val: my, txt: Math.round(my * 100) + '%', col: '#bc84ff' },
      { lbl: 'Z · PRESSURE / STUTTER', val: mz, txt: Math.round(mz * 100) + '%', col: P31_CORE },
    ];
    for (let i = 0; i < bars.length; i++) {
      const by = 40 + i * 38;
      roundRect(ctx, 440, by, 504, 32, 5);
      ctx.fillStyle = 'rgba(14, 12, 24, 0.9)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(188,132,255,0.35)';
      ctx.stroke();
      ctx.fillStyle = '#e8e4f6';
      ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(bars[i].lbl, 452, by + 13);
      ctx.textAlign = 'right';
      ctx.fillStyle = bars[i].col;
      ctx.fillText(bars[i].txt, 932, by + 13);
      ctx.textAlign = 'left';
      ctx.fillStyle = '#1c182c';
      ctx.fillRect(452, by + 19, 480, 7);
      ctx.fillStyle = bars[i].col;
      ctx.fillRect(452, by + 19, Math.round(480 * bars[i].val), 7);
    }
  }

  /* ── Mode 11: Hands-Free AI Mix Review Approval LCD ── */
  function renderReview(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#18283a', mid: '#101b28', bottom: '#080e16', accent: '#58b6ff' }, false);
    const rev = state.review || {};
    const findings = Array.isArray(rev.findings) && rev.findings.length ? rev.findings : [
      { id: 'f1', title: 'Vocal 3.2 kHz Presence Lift', track: 'Lead Vocal', category: 'EQ', detail: '+2.1 dB wide bell for clarity over synths', amount: 75, decision: 'pending' },
    ];
    const idx = clamp(Number(rev.index || 0), 0, findings.length - 1);
    const cur = findings[idx];
    const amt = clamp(Number(rev.amount != null ? rev.amount : (cur.amount != null ? cur.amount : 75)), 0, 100);
    const ab = !!rev.ab_bypass;
    const dec = String(cur.decision || 'pending').toUpperCase();
    const decCol = dec === 'APPROVED' ? '#3ae47a' : (dec === 'DECLINED' ? '#f24848' : '#f6c63e');

    roundRect(ctx, 14, 6, W - 28, 25, 4);
    ctx.fillStyle = 'rgba(10, 14, 22, 0.9)';
    ctx.fill();
    ctx.strokeStyle = '#58b6ff';
    ctx.stroke();
    ctx.fillStyle = '#f6faff';
    ctx.font = '800 11.5px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('AI MIX REVIEW  •  FINDING ' + (idx + 1) + ' / ' + findings.length, 24, 22);
    // Live A/B rainbow FFT pocket in header
    drawMiniRainbowFft(ctx, 414, 9, 232, 19, state, { bars: 20, muted: ab, label: ab ? 'BYP' : 'FX' });
    ctx.textAlign = 'right';
    ctx.fillStyle = decCol;
    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(dec + '  ' + (ab ? '[A/B BYPASS]' : '[PROCESSED]'), W - 24, 22);
    ctx.textAlign = 'left';

    roundRect(ctx, 16, 38, 604, 112, 6);
    ctx.fillStyle = 'rgba(12, 16, 26, 0.92)';
    ctx.fill();
    ctx.strokeStyle = decCol;
    ctx.lineWidth = 1.8;
    ctx.stroke();

    ctx.fillStyle = '#ffffff';
    ctx.font = '800 15px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText(String(cur.title || 'Mix Finding').slice(0, 44), 28, 60);
    ctx.fillStyle = '#58b6ff';
    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('TRACK: ' + String(cur.track || 'Master').toUpperCase() + '  •  ' + String(cur.category || 'MIX').toUpperCase(), 28, 80);
    ctx.fillStyle = '#c4cee0';
    ctx.font = '500 11px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText(String(cur.detail || '').slice(0, 68), 28, 100);

    const pills = [
      { x: 28, w: 144, bg: ab ? '#704e16' : '#244456', txt: 'PAD 1-2: A/B' },
      { x: 184, w: 196, bg: '#165c36', txt: 'PAD 3-5: APPROVE' },
      { x: 392, w: 196, bg: '#6c1a22', txt: 'PAD 6-8: DECLINE' },
    ];
    for (let i = 0; i < pills.length; i++) {
      roundRect(ctx, pills[i].x, 114, pills[i].w, 26, 4);
      ctx.fillStyle = pills[i].bg;
      ctx.fill();
      ctx.fillStyle = '#f6fafc';
      ctx.font = '800 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.fillText(pills[i].txt, pills[i].x + pills[i].w * 0.5, 131);
    }
    ctx.textAlign = 'left';

    drawStompboxKnob(ctx, 5, { n: 'AMOUNT', v: amt, min: 0, max: 100, unit: '%' }, '#58b6ff', '#121b28', false, ab);

    const appN = findings.filter((f) => f.decision === 'approved').length;
    const decN = findings.filter((f) => f.decision === 'declined').length;
    const penN = Math.max(0, findings.length - appN - decN);
    roundRect(ctx, 742, 40, 202, 110, 6);
    ctx.fillStyle = 'rgba(12, 16, 24, 0.9)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(88,182,255,0.35)';
    ctx.stroke();
    ctx.fillStyle = '#9fb2cc';
    ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('MIX REVIEW PROGRESS', 756, 56);
    ctx.fillStyle = '#3ae47a'; ctx.font = '700 11px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('APPROVED : ' + appN, 756, 76);
    ctx.fillStyle = '#f24848';
    ctx.fillText('DECLINED : ' + decN, 756, 94);
    ctx.fillStyle = '#f6c63e';
    ctx.fillText('PENDING  : ' + penN, 756, 112);

    // Stacked progress bar
    const pbW = 172;
    const tot = Math.max(1, findings.length);
    ctx.fillStyle = '#1c222e';
    ctx.fillRect(756, 126, pbW, 10);
    const wApp = Math.round((pbW * appN) / tot);
    const wDec = Math.round((pbW * decN) / tot);
    if (wApp > 0) { ctx.fillStyle = '#3ae47a'; ctx.fillRect(756, 126, wApp, 10); }
    if (wDec > 0) { ctx.fillStyle = '#f24848'; ctx.fillRect(756 + wApp, 126, wDec, 10); }
  }

  /* ── Mode 12: Groove Drummer & Smart Chord-Pack Mode ── */
  function renderDrummer(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#302016', mid: '#211610', bottom: '#110c09', accent: '#f69830' }, false);
    const dr = state.drummer || {};
    const steps = Array.isArray(dr.steps) && dr.steps.length === 16 ? dr.steps : [1, 0, 0, 0, 1, 0, 1, 0, 1, 0, 0, 1, 1, 0, 1, 0];
    const activeStep = Math.floor(Number(dr.active_step || 0)) % 16;

    roundRect(ctx, 14, 6, W - 28, 46, 5);
    ctx.fillStyle = 'rgba(12, 10, 10, 0.9)';
    ctx.fill();
    ctx.strokeStyle = '#f69830';
    ctx.stroke();

    ctx.fillStyle = '#fcf8f2';
    ctx.font = '800 11.5px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('GROOVE DRUMMER + CHORD PACK  •  HIT: ' + String(dr.last_hit || 'KICK') + '  •  CHORD: ' + String(dr.last_chord || 'i'), 24, 21);

    for (let si = 0; si < 16; si++) {
      const sx = 24 + si * 38;
      const sv = Number(steps[si] || 0);
      roundRect(ctx, sx, 30, 32, 15, 3);
      ctx.fillStyle = sv === 2 ? '#f24444' : (sv === 1 ? '#f6a82e' : '#24201c');
      ctx.fill();
      ctx.strokeStyle = si === activeStep ? '#ffffff' : 'rgba(255,255,255,0.16)';
      ctx.lineWidth = si === activeStep ? 1.8 : 1;
      ctx.stroke();
    }

    drawMiniCrtScope(ctx, 646, 10, 170, 38, state, '#f8a834');
    drawMiniRainbowFft(ctx, 822, 10, 118, 38, state, { bars: 12, hueOffset: 0.05 });

    const knobs = [
      { n: 'SWING', v: dr.swing != null ? dr.swing : 18, min: 0, max: 75, unit: '%' },
      { n: 'HUMANIZE', v: dr.humanize != null ? dr.humanize : 24, min: 0, max: 100, unit: '%' },
      { n: 'GRV LOCK', v: dr.groove_lock != null ? dr.groove_lock : 65, min: 0, max: 100, unit: '%' },
      { n: 'VELOCITY', v: dr.velocity != null ? dr.velocity : 108, min: 1, max: 127, unit: '' },
      { n: 'KICK PCH', v: dr.kick_punch != null ? dr.kick_punch : 72, min: 0, max: 100, unit: '%' },
      { n: 'HAT GRV', v: dr.hat_groove != null ? dr.hat_groove : 58, min: 0, max: 100, unit: '%' },
      { n: 'KIT DRV', v: dr.kit_drive != null ? dr.kit_drive : 32, min: 0, max: 100, unit: '%' },
      { n: 'REPEAT', v: dr.repeat_div || '1/16', min: 0, max: 1, unit: '' },
    ];
    const touched = Array.isArray(state.touched_encoders) ? state.touched_encoders : [];
    for (let col = 0; col < 8; col++) {
      drawStompboxKnob(ctx, col, knobs[col], '#f8a834', '#221812', !!touched[col], false);
    }
  }

  /* ── Universal 19px Top Encoder Strip (directly below Push 3's 8 physical knobs!) ── */
  function resolveTopEncoderLabels(state) {
    const pb = (state && state.pedalboard) || {};
    const opts = (state && state.options) || {};
    if (pb.options_open || opts.options_open) {
      return resolveOptionsItems(state).map((it) => ({ n: it.name, v: it.short, c: it.accent }));
    }

    const de = (state && state.drum_editor) || {};
    if (de.active) {
      const th = resolveDrumEditorTheme(de);
      const res = resolveDrumEditorParams(state);
      return res.items.map((it) => ({ n: it.n, v: String(it.val).slice(0, 8), c: th.accent }));
    }

    const syn = (state && state.synth) || {};
    if (syn.scale_menu_open) {
      const root = String(syn.root || 'A');
      const scName = String(syn.scale || 'minor').replace(/_/g, ' ').toUpperCase().slice(0, 8);
      const oct = syn.octave != null ? Number(syn.octave) : 3;
      const inKey = syn.in_key !== false;
      return [
        { n: 'ROOT', v: root, c: '#48e0ff' },
        { n: 'SCALE', v: scName, c: '#b078ff' },
        { n: 'LAYOUT', v: inKey ? 'IN KEY' : 'CHROM', c: inKey ? '#3ae47a' : '#ff9e40' },
        { n: 'OCTAVE', v: 'OCT ' + oct, c: '#58b6ff' },
        { n: 'UPPER', v: 'C–B ROOT', c: '#8aa0c2' },
        { n: 'WHEEL', v: 'SCALES', c: '#8aa0c2' },
        { n: 'LOWER', v: 'FAVORITE', c: '#8aa0c2' },
        { n: 'CLOSE', v: 'BTN 8', c: '#ff546c' },
      ];
    }

    const mode = String((state && state.mode) || 'pedalboard').toLowerCase();
    const bank = Number((state && state.bank) || 0);
    if (mode === 'visualizer') {
      const cfg = resolveVisualizerCfg(state);
      const hueDeg = Math.round(cfg.hueShift * 360) % 360;
      return [
        { n: 'STYLE', v: cfg.style.toUpperCase().slice(0, 8), c: '#ff546c' },
        { n: 'GAIN', v: Math.round(cfg.gain * 100) + '%', c: '#ff9e40' },
        { n: 'DECAY', v: Math.round(cfg.decay * 100) + '%', c: '#fce048' },
        { n: 'HUE', v: hueDeg + '°', c: '#4dff88' },
        { n: 'SAT', v: Math.round(cfg.sat * 100) + '%', c: '#40e4ff' },
        { n: 'SPEED', v: cfg.speed.toFixed(1) + 'x', c: '#5c9cff' },
        { n: 'BRIGHT', v: Math.round(cfg.bright * 100) + '%', c: '#b270ff' },
        { n: 'MIRROR', v: cfg.mirror ? 'ON' : 'OFF', c: '#ff5cd4' },
      ];
    }
    if (mode === 'dj') {
      const ent = (state && state.djState) || {};
      const detailIdx = (state && state.dj_detail_idx != null && Number(state.dj_detail_idx) >= 0)
        ? clamp(Math.round(Number(state.dj_detail_idx)), 0, DJ_PEDALS.length - 1)
        : -1;
      if (detailIdx >= 0) {
        const pedal = DJ_PEDALS[detailIdx];
        return pedal.params.map((spec) => ({
          n: spec.n,
          v: formatDjParamVal(ent, spec),
          c: pedal.accent,
        }));
      }
      return DJ_PEDALS.map((pedal) => ({
        n: pedal.name,
        v: formatDjParamVal(ent, pedal.params[0]),
        c: pedal.accent,
      }));
    }

    if (mode === 'looper') {
      const lp = (state && state.looper) || {};
      const allSlots = lp.slots || [];
      if (lp.fx_mode === 'track' || lp.fx_mode === 'master') {
        const isMaster = lp.fx_mode === 'master';
        const specs = isMaster ? LOOPER_MASTER_FX_SPECS : LOOPER_TRACK_FX_SPECS;
        const selIdx = clamp(Number(lp.selected_slot || 0), 0, Math.max(0, allSlots.length - 1));
        const fxVals = isMaster ? (lp.master_fx || {}) : ((allSlots[selIdx] && allSlots[selIdx].fx) || {});
        const byp = isMaster ? !!lp.master_fx_bypass : !!(allSlots[selIdx] && allSlots[selIdx].fx_bypass);
        return specs.map((sp) => ({
          n: sp.n,
          v: byp ? 'BYP' : formatLooperFxVal(sp, fxVals[sp.id]),
          c: byp ? '#6c778b' : sp.accent,
        }));
      }
      const off = clamp(Number(lp.slot_offset || 0), 0, Math.max(0, allSlots.length - 8));
      return Array.from({ length: 8 }, (_, i) => {
        const s = allSlots[off + i] || { level: 0.85, state: 'empty' };
        return { n: 'L' + (off + i + 1) + ' LVL', v: Math.round((s.level != null ? s.level : 0.85) * 100) + '%', c: '#58d4ff' };
      });
    }
    if (mode === 'morph') {
      const m = (state && state.morph) || {};
      return [
        { n: 'FILTER X', v: Math.round(((m.x != null ? m.x : 0.5) * 2 - 1) * 100) + '%', c: '#54d4f8' },
        { n: 'WASH Y', v: Math.round((m.y != null ? m.y : 0.25) * 100) + '%', c: '#bc84ff' },
        { n: 'PRESS Z', v: Math.round((m.z || 0) * 100) + '%', c: '#4dff88' },
        { n: 'LATCH', v: m.latch ? 'ON' : 'OFF', c: '#fcce58' },
        { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' },
      ];
    }
    if (mode === 'review') {
      const rv = (state && state.review) || {};
      const tot = Array.isArray(rv.findings) ? rv.findings.length : 1;
      return [
        { n: 'AMOUNT', v: (rv.amount != null ? rv.amount : 75) + '%', c: '#58b6ff' },
        { n: 'FINDING', v: ((rv.index || 0) + 1) + '/' + tot, c: '#58b6ff' },
        { n: 'A/B', v: rv.ab_bypass ? 'BYP' : 'ON', c: '#fcce58' },
        { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' },
      ];
    }
    if (mode === 'drummer') {
      const dr = (state && state.drummer) || {};
      return [
        { n: 'SWING', v: Math.round(dr.swing != null ? dr.swing : 18) + '%', c: '#f8a834' },
        { n: 'HUMANIZE', v: Math.round(dr.humanize != null ? dr.humanize : 24) + '%', c: '#f8a834' },
        { n: 'GRV LOCK', v: Math.round(dr.groove_lock != null ? dr.groove_lock : 65) + '%', c: '#f8a834' },
        { n: 'VELOCITY', v: String(dr.velocity != null ? dr.velocity : 108), c: '#f8a834' },
        { n: 'KICK PCH', v: Math.round(dr.kick_punch != null ? dr.kick_punch : 72) + '%', c: '#f8a834' },
        { n: 'HAT GRV', v: Math.round(dr.hat_groove != null ? dr.hat_groove : 58) + '%', c: '#f8a834' },
        { n: 'KIT DRV', v: Math.round(dr.kit_drive != null ? dr.kit_drive : 32) + '%', c: '#f8a834' },
        { n: 'REPEAT', v: String(dr.repeat_div || '1/16'), c: '#f8a834' },
      ];
    }
    if (mode === 'mixer' || mode === 'session') {
      const trs = (state && Array.isArray(state.tracks)) ? state.tracks : [];
      return Array.from({ length: 8 }, (_, i) => {
        const t = trs[i] || { name: 'TR ' + (i + 1), vol_db: -6 };
        return { n: String(t.name || ('TR ' + (i + 1))).toUpperCase().slice(0, 8), v: (Number(t.vol_db || 0).toFixed(0)) + 'dB', c: t.color || '#58b6ff' };
      });
    }
    if (mode === 'mpe') {
      const catInfo = resolveSynthCategoryStyle(state && state.synth);
      const spRes = resolveMpeSynthParams(state);
      return spRes.items.map((it) => ({ n: it.n, v: String(it.val).slice(0, 8), c: catInfo.theme.accent }));
    }
    const dev = resolveActiveDevice(state);
    const cat = mode === 'modular' ? 'modular' : classifyCategory(dev);
    const acc = (STOMPBOX_THEMES[cat] || STOMPBOX_THEMES.eq).accent;
    const params = Array.isArray(dev.params) ? dev.params : [];
    const off = bank * 8;
    return Array.from({ length: 8 }, (_, i) => {
      const p = params[off + i];
      if (!p) return { n: '—', v: '', c: '#4c5464' };
      return { n: String(p.n || p.label || p.name || ('P' + (i + 1))).toUpperCase().slice(0, 9), v: formatParamValue(p), c: acc };
    });
  }

  function drawTopEncoderStrip(ctx, state) {
    const items = resolveTopEncoderLabels(state);
    const touched = (state && Array.isArray(state.touched_encoders)) ? state.touched_encoders : [];

    ctx.fillStyle = '#07090e';
    ctx.fillRect(0, 0, W, 19);
    ctx.fillStyle = 'rgba(255,255,255,0.16)';
    ctx.fillRect(0, 18, W, 1);

    for (let i = 0; i < 8; i++) {
      const x0 = i * COL_W;
      const it = items[i] || { n: '—', v: '', c: '#4c5464' };
      const isT = !!touched[i];

      if (isT) {
        ctx.fillStyle = it.c || '#58b6ff';
        ctx.fillRect(x0 + 1, 0, COL_W - 2, 18);
      } else {
        ctx.fillStyle = it.c || '#4c5464';
        ctx.fillRect(x0 + 2, 0, COL_W - 4, 2);
      }

      if (i > 0) {
        ctx.fillStyle = 'rgba(255,255,255,0.14)';
        ctx.fillRect(x0, 2, 1, 16);
      }

      ctx.font = '800 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillStyle = isT ? '#07090e' : '#f2f6fc';
      ctx.textAlign = 'left';
      ctx.fillText(it.n, x0 + 6, 13.5);

      if (it.v) {
        ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillStyle = isT ? '#07090e' : (it.c || '#9cb0cc');
        ctx.textAlign = 'right';
        ctx.fillText(String(it.v).slice(0, 8), x0 + COL_W - 6, 13.5);
      }
    }
    ctx.textAlign = 'left';
  }

  const SCALE_MENU_ROOTS = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const SCALE_MENU_LIST = [
    { id: 'minor',            label: 'Minor' },
    { id: 'major',            label: 'Major' },
    { id: 'dorian',           label: 'Dorian' },
    { id: 'phrygian',         label: 'Phrygian' },
    { id: 'lydian',           label: 'Lydian' },
    { id: 'mixolydian',       label: 'Mixolydian' },
    { id: 'harmonic_minor',   label: 'Harm Minor' },
    { id: 'pentatonic_minor', label: 'Pent Minor' },
    { id: 'pentatonic_major', label: 'Pent Major' },
    { id: 'blues',            label: 'Blues' },
    { id: 'hirajoshi',        label: 'Hirajoshi' },
    { id: 'chromatic',        label: 'Chromatic' },
  ];
  const SCALE_MENU_INTERVALS = {
    minor: [0, 2, 3, 5, 7, 8, 10],
    major: [0, 2, 4, 5, 7, 9, 11],
    dorian: [0, 2, 3, 5, 7, 9, 10],
    phrygian: [0, 1, 3, 5, 7, 8, 10],
    lydian: [0, 2, 4, 6, 7, 9, 11],
    mixolydian: [0, 2, 4, 5, 7, 9, 10],
    harmonic_minor: [0, 2, 3, 5, 7, 8, 11],
    pentatonic_minor: [0, 3, 5, 7, 10],
    pentatonic_major: [0, 2, 4, 7, 9],
    blues: [0, 3, 5, 6, 7, 10],
    hirajoshi: [0, 2, 3, 7, 8],
    chromatic: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
  };

  function renderScaleSelector(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#171d2c', mid: '#101522', bottom: '#090c14', accent: '#48e0ff' }, false);
    const syn = (state && state.synth) || {};
    const root = String(syn.root || 'A');
    const scId = String(syn.scale || 'minor').toLowerCase();
    const inKey = syn.in_key !== false;
    const oct = syn.octave != null ? Number(syn.octave) : 3;
    const rootIdx = Math.max(0, SCALE_MENU_ROOTS.indexOf(root));
    const intervals = SCALE_MENU_INTERVALS[scId] || SCALE_MENU_INTERVALS.minor;
    const inScaleSet = new Set(intervals.map((iv) => (rootIdx + iv) % 12));

    // Top banner (y=22..44)
    roundRect(ctx, 8, 22, W - 16, 22, 4);
    ctx.fillStyle = 'rgba(12, 18, 30, 0.94)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(72, 224, 255, 0.55)';
    ctx.lineWidth = 1.2;
    ctx.stroke();

    ctx.textAlign = 'left';
    ctx.fillStyle = '#48e0ff';
    ctx.font = '800 11px ui-monospace, SFMono-Regular, Menlo, monospace';
    const scObj = SCALE_MENU_LIST.find((x) => x.id === scId) || SCALE_MENU_LIST[0];
    ctx.fillText('SCALE SELECTOR  ·  ' + root + ' ' + scObj.label.toUpperCase() + '  ·  ' + (inKey ? 'IN KEY' : 'CHROMATIC') + '  ·  OCT ' + oct, 18, 36.5);

    // Close pill on top right (x=864..948)
    roundRect(ctx, 864, 25, 84, 16, 3);
    ctx.fillStyle = 'rgba(255, 72, 96, 0.22)';
    ctx.fill();
    ctx.strokeStyle = '#ff546c';
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.textAlign = 'center';
    ctx.fillStyle = '#ffdce0';
    ctx.font = '800 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('DONE [✕]', 906, 36);

    // 12 Root Note illuminated pills (y=49..83)
    const pillGap = 6;
    const pillW = Math.floor((W - 16 - pillGap * 11) / 12);
    for (let i = 0; i < 12; i++) {
      const rx = 8 + i * (pillW + pillGap);
      const isRoot = i === rootIdx;
      const inSc = inScaleSet.has(i);
      const isSharp = SCALE_MENU_ROOTS[i].includes('#');
      roundRect(ctx, rx, 49, pillW, 32, 5);
      ctx.fillStyle = isRoot ? '#7c3aed' : (inSc ? 'rgba(56, 189, 248, 0.18)' : (isSharp ? 'rgba(10, 13, 20, 0.9)' : 'rgba(18, 22, 34, 0.72)'));
      ctx.fill();
      ctx.strokeStyle = isRoot ? '#c4b5fd' : (inSc ? 'rgba(72, 224, 255, 0.65)' : 'rgba(255,255,255,0.12)');
      ctx.lineWidth = isRoot ? 2 : 1;
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = isRoot ? '#ffffff' : (inSc ? '#e6f6ff' : '#64748b');
      ctx.font = (isRoot ? '800 ' : '700 ') + '12px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(SCALE_MENU_ROOTS[i], rx + pillW * 0.5, 69);
    }

    // 12 Scale selector pills in 2 rows of 6 (y=87..134)
    const scW = Math.floor((W - 16 - 5 * 6) / 6);
    for (let i = 0; i < SCALE_MENU_LIST.length; i++) {
      const row = Math.floor(i / 6);
      const col = i % 6;
      const sx = 8 + col * (scW + 6);
      const sy = 87 + row * 24;
      const item = SCALE_MENU_LIST[i];
      const active = item.id === scId;
      roundRect(ctx, sx, sy, scW, 20, 4);
      ctx.fillStyle = active ? 'rgba(72, 224, 255, 0.24)' : 'rgba(14, 18, 28, 0.85)';
      ctx.fill();
      ctx.strokeStyle = active ? '#48e0ff' : 'rgba(255,255,255,0.14)';
      ctx.lineWidth = active ? 1.8 : 1;
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = active ? '#ffffff' : '#94a3b8';
      ctx.font = (active ? '800 ' : '600 ') + '9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(item.label.toUpperCase(), sx + scW * 0.5, sy + 13.5);
    }

    // Bottom 8-column hardware button bar legend (y=138..158)
    const bottomBtns = [
      { l: 'MINOR', act: scId === 'minor', c: '#48e0ff' },
      { l: 'MAJOR', act: scId === 'major', c: '#48e0ff' },
      { l: 'DORIAN', act: scId === 'dorian', c: '#48e0ff' },
      { l: 'PENT MIN', act: scId === 'pentatonic_minor', c: '#48e0ff' },
      { l: 'HARM MIN', act: scId === 'harmonic_minor', c: '#48e0ff' },
      { l: 'NEXT SCALE ›', act: false, c: '#f8a834' },
      { l: inKey ? 'IN KEY' : 'CHROMATIC', act: true, c: inKey ? '#3ae47a' : '#c084fc' },
      { l: 'OCT ' + oct + ' · CLOSE', act: false, c: '#ff546c' },
    ];
    for (let i = 0; i < 8; i++) {
      const bx = i * COL_W + 4;
      const b = bottomBtns[i];
      roundRect(ctx, bx, 138, COL_W - 8, 18, 3);
      ctx.fillStyle = b.act ? 'rgba(30, 41, 59, 0.95)' : 'rgba(12, 16, 24, 0.85)';
      ctx.fill();
      ctx.strokeStyle = b.act ? b.c : 'rgba(255,255,255,0.14)';
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = b.act ? b.c : '#94a3b8';
      ctx.font = '800 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(b.l, bx + (COL_W - 8) * 0.5, 150.5);
    }
    ctx.textAlign = 'left';
  }

  function render(canvas, state) {
    if (!canvas) return false;
    if (canvas.width !== W) canvas.width = W;
    if (canvas.height !== H) canvas.height = H;
    const ctx = canvas.getContext('2d', { willReadFrequently: true, alpha: false });
    if (!ctx) return false;
    const st = state || {};
    const mode = String(st.mode || 'pedalboard').toLowerCase();
    const pbView = String((st.pedalboard && st.pedalboard.view) || 'single').toLowerCase().trim();

    /* A screen that fails part-way leaves its shift-and-squash (and any clipping) switched on. The same canvas
       is drawn again many times a second, so every later frame would be shifted and squashed once more and
       the saved states would pile up. On a failure, put the canvas back to a clean state and report it. */
    try {
      renderFrame(ctx, st, mode, pbView);
    } catch (err) {
      try { canvas.width = W; } catch (_) {}   // setting the size clears every drawing setting
      if (!renderFailureLogged) {
        renderFailureLogged = true;
        if (HX && typeof HX.log === 'function') {
          try { HX.log('warn', 'push display · ' + mode + ' screen failed to draw: ' + ((err && err.message) || err)); } catch (_) {}
        }
      }
      return false;
    }
    return true;
  }

  let renderFailureLogged = false;
  function renderFrame(ctx, st, mode, pbView) {
    if (st.synth && st.synth.scale_menu_open) {
      renderScaleSelector(ctx, st);
    } else if (st.drum_editor && st.drum_editor.active) {
      renderDrumEditor(ctx, st);
    } else {
      ctx.save();
      ctx.translate(0, 19);
      ctx.scale(1, (H - 19) / H);
      if (mode === 'visualizer') renderVisualizer(ctx, st);
      else if (mode === 'looper') renderLooper(ctx, st);
      else if (mode === 'dj') renderDj(ctx, st);
      else if (mode === 'morph') renderMorph(ctx, st);
      else if (mode === 'review') renderReview(ctx, st);
      else if (mode === 'drummer') renderDrummer(ctx, st);
      else if (mode === 'mixer') renderMixer(ctx, st);
      else if (mode === 'session') renderSession(ctx, st);
      else if (mode === 'mpe') renderMpe(ctx, st);
      else if (mode === 'modular') {
        if (pbView === 'closeup' || pbView === 'close-up' || pbView === 'close_up') renderPedalboardCloseup(ctx, st, 'modular');
        else renderPedalboard(ctx, st, 'modular');
      } else if (pbView === 'board') renderPedalboardBoard(ctx, st);
      else if (pbView === 'closeup' || pbView === 'close-up' || pbView === 'close_up') renderPedalboardCloseup(ctx, st, null);
      else renderPedalboard(ctx, st, null);
      ctx.restore();
    }

    // Hardware Options Menu Overlay sits directly over y=19..160 below the 19px top strip
    if ((st.pedalboard && st.pedalboard.options_open) || (st.options && st.options.options_open)) {
      drawOptionsOverlay(ctx, st);
    }

    // Always draw permanent 19px top knob-name strip across y=0..19
    drawTopEncoderStrip(ctx, st);
  }

  /* Pre-allocated double-buffered BGR565 output (avoids 307 KB GC churn per frame) */
  const _bgr565Pair = [new Uint16Array(W * H), new Uint16Array(W * H)];
  const _bgr565Bytes = [new Uint8Array(_bgr565Pair[0].buffer), new Uint8Array(_bgr565Pair[1].buffer)];
  let _bgr565Flip = 0;

  /* Pack Canvas RGBA pixels -> Push 3 16-bit LE BGR565 Uint8Array (307,200 bytes) */
  function packCanvasToBgr565(canvas) {
    const ctx = canvas && canvas.getContext && canvas.getContext('2d', { willReadFrequently: true, alpha: false });
    if (!ctx) return null;
    let img = null;
    /* reading the pixels can be refused (a blocked or zero-size canvas): skip this frame, keep the loop alive */
    try { img = ctx.getImageData(0, 0, W, H); } catch (_) { return null; }
    if (!img || !img.data || img.data.length < W * H * 4) return null;
    const rgbaData = img.data;
    _bgr565Flip ^= 1;
    const out = _bgr565Pair[_bgr565Flip];
    for (let i = 0, p = 0; i < out.length; i++, p += 4) {
      const r = rgbaData[p];
      const g = rgbaData[p + 1];
      const b = rgbaData[p + 2];
      out[i] = ((b & 0xf8) << 8) | ((g & 0xfc) << 3) | (r >> 3);
    }
    return _bgr565Bytes[_bgr565Flip];
  }

  /* Hit-test helper for interactive clicks on the 960x160 LCD mirror */
  function hitTest(x, y, state) {
    const st = state || {};
    const mode = String(st.mode || 'pedalboard').toLowerCase();
    const pb = st.pedalboard || {};
    const pbView = String(pb.view || 'single').toLowerCase().trim();

    // Permanent 19px top encoder strip
    if (y >= 0 && y < 19) {
      return { kind: 'encoder', index: clamp(Math.floor(x / COL_W), 0, 7) };
    }

    // Hardware Options Menu Overlay intercepts clicks over y=19..160 when open
    if (pb.options_open || (st.options && st.options.options_open)) {
      if (y >= 22 && y < 44 && x >= 810) {
        return { kind: 'options_close' };
      }
      if (y >= 44 && y <= H) {
        const idx = clamp(Math.floor(x / COL_W), 0, 7);
        return { kind: 'option_tile', index: idx, option: OPTION_KEYS[idx] };
      }
      return { kind: 'options_backdrop' };
    }

    // Push 3 Scale Selector LCD overlay intercepts native y=19..160 when open
    if (st.synth && st.synth.scale_menu_open) {
      if (y >= 20 && y <= 46 && x >= 855) return { kind: 'scale_close' };
      if (y >= 47 && y <= 84) {
        const pillGap = 6;
        const pillW = Math.floor((W - 16 - pillGap * 11) / 12);
        const rIdx = clamp(Math.floor((x - 8) / (pillW + pillGap)), 0, 11);
        return { kind: 'scale_root', root: SCALE_MENU_ROOTS[rIdx] };
      }
      if (y >= 85 && y <= 136) {
        const row = y < 111 ? 0 : 1;
        const scW = Math.floor((W - 16 - 5 * 6) / 6);
        const col = clamp(Math.floor((x - 8) / (scW + 6)), 0, 5);
        const item = SCALE_MENU_LIST[row * 6 + col];
        if (item) return { kind: 'scale_select', scale: item.id };
      }
      if (y >= 137 && y <= H) {
        const bi = clamp(Math.floor(x / COL_W), 0, 7);
        if (bi === 7) return { kind: 'scale_close' };
        if (bi === 6) return { kind: 'scale_in_key_toggle' };
        if (bi === 5) return { kind: 'scale_next' };
        const favs = ['minor', 'major', 'dorian', 'pentatonic_minor', 'harmonic_minor'];
        return { kind: 'scale_select', scale: favs[bi] || 'minor' };
      }
      return null;
    }

    // Click-and-Hold Drum Pad Sound Editor intercepts native y=19..160 when active
    if (st.drum_editor && st.drum_editor.active) {
      if (y >= 20 && y <= 39) {
        if (x >= 268 && x <= 376) return { kind: 'drum_editor_page', page: 0 };
        if (x >= 382 && x <= 514) return { kind: 'drum_editor_page', page: 1 };
        if (x >= 520 && x <= 646) return { kind: 'drum_editor_page', page: 2 };
        if (x >= 856 && x <= W - 4) return { kind: 'drum_editor_close' };
      }
      if (y >= 117 && y <= H) {
        return { kind: 'encoder', index: clamp(Math.floor(x / COL_W), 0, 7) };
      }
      if (y > 39 && y < 117) {
        return { kind: 'drum_editor_audition', x: clamp((x - 8) / (W - 16), 0, 1), y: clamp((114 - y) / 72, 0, 1) };
      }
      return null;
    }

    const by = ((y - 19) * H) / (H - 19);

    if (mode === 'visualizer') {
      if (x >= 8 && x <= 276 && by >= 4 && by <= 22) {
        return { kind: 'visualizer_style' };
      }
      return { kind: 'visualizer_ripple', x: clamp(x / W, 0, 1), y: clamp(by / H, 0, 1) };
    }

    if (mode === 'pedalboard' && pbView === 'board' && by >= 35) {
      const idx = Math.floor((x - 18) / 238);
      if (idx >= 0 && idx < 4) {
        if (by >= 122) return { kind: 'board_bypass', index: idx };
        return { kind: 'board_select', index: idx };
      }
    }

    if ((mode === 'pedalboard' || mode === 'modular') && (pbView === 'closeup' || pbView === 'close-up' || pbView === 'close_up')) {
      if (by >= 4 && by <= 24) {
        if (x >= 10 && x <= 38) return { kind: 'bypass' };
        if (x >= 724 && x <= W - 8) return { kind: 'closeup_page' };
      }
      if (by > 24 && by < 118) {
        return {
          kind: 'closeup_editor',
          x: clamp((x - 8) / (W - 16), 0, 1),
          y: clamp((115 - by) / 89, 0, 1),
        };
      }
      if (by >= 118) {
        return { kind: 'encoder', index: clamp(Math.floor(x / COL_W), 0, 7) };
      }
    }

    if (mode === 'pedalboard' || mode === 'modular') {
      if (x >= 20 && x <= 64 && by >= 10 && by <= 54) {
        return { kind: 'bypass' };
      }
      if (x >= 364 && x <= 650 && by >= 12 && by <= 50) {
        const idx = Math.floor((x - 368) / 56);
        if (idx >= 0 && idx < 5) return { kind: 'device_tab', index: idx };
      }
      if (by >= 56) {
        const col = clamp(Math.floor(x / COL_W), 0, 7);
        return { kind: 'encoder', index: col };
      }
    }

    if (mode === 'morph' && x >= 16 && x <= 420 && by >= 38 && by <= 152) {
      return {
        kind: 'morph_xy',
        x: clamp((x - 28) / 380, 0, 1),
        y: clamp((140 - by) / 90, 0, 1),
      };
    }

    if (mode === 'review' && by >= 112 && by <= 142) {
      if (x >= 28 && x <= 172) return { kind: 'review_ab' };
      if (x >= 184 && x <= 380) return { kind: 'review_approve' };
      if (x >= 392 && x <= 588) return { kind: 'review_decline' };
    }

    if (mode === 'dj') {
      const detailIdx = (st.dj_detail_idx != null && Number(st.dj_detail_idx) >= 0)
        ? clamp(Math.round(Number(st.dj_detail_idx)), 0, DJ_PEDALS.length - 1)
        : -1;
      if (detailIdx >= 0) {
        if (by >= 6 && by <= 44) {
          if (x >= 12 && x <= 116) return { kind: 'dj_pedal_back' };
          if (x >= 720 && x <= 836) return { kind: 'dj_pedal_toggle', index: detailIdx };
          if (x >= 840 && x <= W - 12) return { kind: 'dj_pedal_reset', index: detailIdx };
        }
        if (by >= 50) {
          return { kind: 'encoder', index: clamp(Math.floor(x / COL_W), 0, 7) };
        }
        return null;
      }
      const col = clamp(Math.floor(x / COL_W), 0, 7);
      return { kind: 'dj_pedal_open', index: col };
    }

    if (mode === 'looper') {
      const lpFxMode = st.looper && st.looper.fx_mode;
      if (lpFxMode === 'track' || lpFxMode === 'master') {
        if (by >= 5 && by <= 34) {
          if (x >= 458 && x <= 552) return { kind: 'looper_fx_bypass' };
          if (x >= 558 && x <= 642) return { kind: 'looper_fx_reset' };
          if (x >= 648 && x <= 770) return { kind: 'looper_fx_switch', fx_mode: lpFxMode === 'master' ? 'track' : 'master' };
          if (lpFxMode === 'master' && x >= 776 && x <= 854) return { kind: 'looper_fx_drop' };
          if (x >= 860 && x <= W - 6) return { kind: 'looper_fx_close' };
        }
        if (by >= 38) {
          return { kind: 'encoder', index: clamp(Math.floor(x / COL_W), 0, 7) };
        }
        return null;
      }
      if (by >= 5 && by <= 34) {
        if (x >= 108 && x <= 286) return { kind: 'looper_timing' };
        if (x >= 292 && x <= 614) return { kind: 'looper_input' };
        if (x >= 808 && x <= W - 10) return { kind: 'looper_cycle' };
      }
      if (by >= 36) {
        return { kind: 'looper_slot', slot: clamp(Math.floor(x / COL_W), 0, 7) };
      }
    }
    if (mode === 'mpe' && by >= 116) {
      return { kind: 'encoder', index: clamp(Math.floor(x / COL_W), 0, 7) };
    }
    return null;
  }

  HX.pushPedalboard = {
    WIDTH: W,
    HEIGHT: H,
    STOMPBOX_THEMES,
    VISUALIZER_STYLES,
    OPTION_KEYS,
    DJ_PEDALS,
    LOOPER_TRACK_FX_SPECS,
    LOOPER_MASTER_FX_SPECS,
    classifyCategory,
    formatParamValue,
    paramNorm,
    resolveTopEncoderLabels,
    render,
    packCanvasToBgr565,
    hitTest,
  };
})();
