/* Hypnomix · Interactive Stock Device Visualizers (window.HX.stockVis)
   Tactile studio-grade DSP visualizers and direct-manipulation editors for stock audio devices:
   8-Band Parametric EQ (+ full-window expanded editor), Dynamics Compressor/Limiter/Expander (Curve / Activity / GR),
   Auto Filter, Stereo Reverb, Sync Delay, Saturator, Modulation, Utility (Vectorscope + Correlation),
   and The Entrancer. Uses a single shared requestAnimationFrame loop that draws only mounted visible canvases. */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});
  const clamp = (v, a, b) => (!Number.isFinite(v) ? a : v < a ? a : v > b ? b : v);
  const lerp = (a, b, t) => a + (b - a) * t;
  const LOG_FMIN = Math.log10(20);
  const LOG_FMAX = Math.log10(20000);
  const LOG_FSPAN = LOG_FMAX - LOG_FMIN;
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];

  const BAND_COLORS = [
    '#e0895d', '#5cc8d8', '#7cbf8e', '#aa9ee0',
    '#e6b455', '#e2705f', '#6fa3f5', '#e888b4',
  ];

  const EQ_TYPES = [
    'lowcut48', 'lowcut', 'lowshelf', 'bell',
    'notch', 'highshelf', 'highcut', 'highcut48',
  ];
  const EQ_TYPE_LABELS = {
    lowcut48: 'LoCut 48',
    lowcut: 'LoCut 12',
    lowshelf: 'LoShelf',
    bell: 'Bell',
    notch: 'Notch',
    highshelf: 'HiShelf',
    highcut: 'HiCut 12',
    highcut48: 'HiCut 48',
    bandpass: 'BP',
  };
  const EQ_TYPE_FULL_LABELS = {
    lowcut48: 'Low Cut 48 dB/oct',
    lowcut: 'Low Cut 12 dB/oct',
    lowshelf: 'Low Shelf',
    bell: 'Bell',
    notch: 'Notch',
    highshelf: 'High Shelf',
    highcut: 'High Cut 12 dB/oct',
    highcut48: 'High Cut 48 dB/oct',
  };
  const EQ_MODES = ['Stereo', 'L/R', 'M/S'];
  const EQ_SCALES = [100, 50, 150, 200];

  function isCutType(type) {
    return type === 'lowcut48' || type === 'lowcut' || type === 'highcut' || type === 'highcut48' || type === 'notch';
  }

  function freqToNote(freq) {
    const f = Number(freq);
    if (!Number.isFinite(f) || f <= 0) return '';
    const midi = Math.round(69 + 12 * Math.log2(f / 440));
    const note = NOTE_NAMES[((midi % 12) + 12) % 12];
    const octave = Math.floor(midi / 12) - 1;
    return note + octave;
  }

  function effectiveBandQ(band, scalePct, adaptiveQ) {
    const baseQ = clamp(Number(band && band.q) || 0.71, 0.1, 24);
    if (!adaptiveQ || !band || isCutType(band.type)) return baseQ;
    const scale = (scalePct != null ? scalePct : 100) / 100;
    const absG = Math.abs((Number(band.gain) || 0) * scale);
    return clamp(baseQ * (1 + absG / 12), 0.1, 24);
  }

  const FILTER_TYPES = ['highcut', 'lowcut', 'bandpass', 'notch'];
  const FILTER_LABELS = { highcut: 'LP', lowcut: 'HP', bandpass: 'BP', notch: 'Notch' };

  const SAT_MODES = [
    { id: 'analog', label: 'Analog Clip' },
    { id: 'soft', label: 'Soft Sine' },
    { id: 'medium', label: 'Medium' },
    { id: 'hard', label: 'Hard' },
    { id: 'sinoid', label: 'Sinoid Fold' },
  ];

  /* ── element builder fallback (uses HX.h when present, never uses innerHTML) ── */
  function el(sel, attrs, ...kids) {
    if (typeof HX.h === 'function') {
      const safeAttrs = attrs ? Object.assign({}, attrs) : null;
      if (safeAttrs && 'html' in safeAttrs) delete safeAttrs.html;
      return HX.h(sel, safeAttrs, ...kids);
    }
    const m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    const node = document.createElement((m && m[1]) || 'div');
    if (m && m[2]) {
      m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => {
        if (t === '.') node.classList.add(n);
        else node.id = n;
      });
    }
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false || k === 'html') continue;
        if (k === 'style' && typeof v === 'object') {
          for (const sk in v) {
            if (v[sk] == null) continue;
            if (sk.startsWith('--')) node.style.setProperty(sk, v[sk]);
            else node.style[sk] = v[sk];
          }
        } else if (k.startsWith('on') && typeof v === 'function') {
          node.addEventListener(k.slice(2), v);
        } else if (k === 'text') {
          node.textContent = v;
        } else {
          node.setAttribute(k, v === true ? '' : String(v));
        }
      }
    }
    for (const k of kids.flat()) {
      if (k != null && k !== false) {
        node.append(k.nodeType ? k : document.createTextNode(String(k)));
      }
    }
    return node;
  }

  /* Memoized CSS theme token cache (invalidated on theme/emulator switch — zero per-frame getComputedStyle) */
  const _cssVarCache = new Map();
  let _cachedLightTheme = null;
  function invalidateThemeCache() {
    _cssVarCache.clear();
    _cachedLightTheme = null;
  }
  if (typeof HX.on === 'function') {
    HX.on('theme', invalidateThemeCache);
    HX.on('emulator', invalidateThemeCache);
  }

  function cssVar(name, fallback) {
    if (_cssVarCache.has(name)) {
      const hit = _cssVarCache.get(name);
      return hit || fallback;
    }
    let val = '';
    if (typeof HX.css === 'function') {
      const v = HX.css(name);
      if (v) val = v;
    }
    if (!val) {
      try {
        if (typeof getComputedStyle === 'function' && document && document.documentElement) {
          val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
        }
      } catch (e) {}
    }
    _cssVarCache.set(name, val);
    return val || fallback;
  }

  function isLightTheme() {
    if (_cachedLightTheme !== null) return _cachedLightTheme;
    try {
      const t = document && document.documentElement && document.documentElement.getAttribute('data-theme');
      _cachedLightTheme = (t === 'light' || t === 'paper');
      return _cachedLightTheme;
    } catch (e) {
      return false;
    }
  }

  function safeMoveTo(ctx, x, y) {
    if (ctx && Number.isFinite(x) && Number.isFinite(y)) ctx.moveTo(x, y);
  }
  function safeLineTo(ctx, x, y) {
    if (ctx && Number.isFinite(x) && Number.isFinite(y)) ctx.lineTo(x, y);
  }
  function safeArc(ctx, x, y, r, s, e, ccw) {
    if (ctx && Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(r) && r > 0 && Number.isFinite(s) && Number.isFinite(e)) {
      ctx.arc(x, y, r, s, e, ccw);
    }
  }
  function guardCtxPaths(ctx) {
    if (!ctx || ctx._hxSafePath) return ctx;
    try {
      const origMoveTo = typeof ctx.moveTo === 'function' ? ctx.moveTo.bind(ctx) : null;
      const origLineTo = typeof ctx.lineTo === 'function' ? ctx.lineTo.bind(ctx) : null;
      const origArc = typeof ctx.arc === 'function' ? ctx.arc.bind(ctx) : null;
      if (origMoveTo) ctx.moveTo = (x, y) => { if (Number.isFinite(x) && Number.isFinite(y)) origMoveTo(x, y); };
      if (origLineTo) ctx.lineTo = (x, y) => { if (Number.isFinite(x) && Number.isFinite(y)) origLineTo(x, y); };
      if (origArc) ctx.arc = (x, y, r, s, e, ccw) => {
        if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(r) && r >= 0 && Number.isFinite(s) && Number.isFinite(e)) origArc(x, y, r, s, e, ccw);
      };
      ctx._hxSafePath = true;
    } catch (_) {}
    return ctx;
  }

  function fitCanvas(cv, w, h) {
    w = Math.max(1, Math.round(Number.isFinite(w) ? w : 180));
    h = Math.max(1, Math.round(Number.isFinite(h) ? h : 60));
    if (typeof HX.fitCanvas === 'function') {
      const ctx = HX.fitCanvas(cv, w, h);
      cv.style.width = '';
      cv.style.height = '';
      return guardCtxPaths(ctx);
    }
    const dpr = Math.min((typeof window !== 'undefined' && window.devicePixelRatio) || 1, 2);
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv.width = Math.round(w * dpr);
      cv.height = Math.round(h * dpr);
    }
    const ctx = cv.getContext('2d');
    if (ctx && ctx.setTransform) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return guardCtxPaths(ctx);
  }

  function stageSize(cv, fallbackW, fallbackH) {
    const host = cv && cv.parentElement;
    const w = Math.max(88, Math.round((host && host.clientWidth) || (cv && cv.clientWidth) || fallbackW || 240));
    const h = Math.max(38, Math.round((host && host.clientHeight) || (cv && cv.clientHeight) || fallbackH || 110));
    return { w, h };
  }

  /* ── parameter access helpers (supports {n} and {k, l}) ── */
  function paramName(p) {
    if (!p) return '';
    return String(p.n || p.l || p.k || '');
  }

  function findParamIdx(d, rx) {
    const ps = (d && d.params) || [];
    const isRx = rx && typeof rx.test === 'function';
    for (let i = 0; i < ps.length; i++) {
      const name = paramName(ps[i]);
      if (isRx ? rx.test(name) : name.toLowerCase() === String(rx).toLowerCase()) {
        return i;
      }
    }
    return -1;
  }

  function paramVal(d, rx, dflt) {
    const idx = findParamIdx(d, rx);
    if (idx < 0) return dflt;
    const v = Number(d.params[idx].v);
    return Number.isFinite(v) ? v : dflt;
  }

  function deviceIndexOf(track, device, opts) {
    if (opts && typeof opts.deviceIndex === 'number' && opts.deviceIndex >= 0) return opts.deviceIndex;
    if (track && Array.isArray(track.devices)) {
      const idx = track.devices.indexOf(device);
      if (idx >= 0) return idx;
      if (device && device.id) {
        const byId = track.devices.findIndex((x) => x && x.id === device.id);
        if (byId >= 0) return byId;
      }
    }
    return typeof (device && device.index) === 'number' ? device.index : 0;
  }

  function buildParamOp(track, device, pi, opts) {
    const p = device && device.params && device.params[pi];
    if (!p) return null;
    const di = deviceIndexOf(track, device, opts);
    const op = {
      trackId: track ? track.id : '',
      param: 'devParam',
      key: [di, pi],
      realIndex: p.realIndex !== undefined ? p.realIndex : p.index,
    };
    if (device.real) op.pluginIndex = device.index;
    return op;
  }

  function clampParamVal(p, v) {
    const lo = Number.isFinite(p.min) ? p.min : -Infinity;
    const hi = Number.isFinite(p.max) ? p.max : Infinity;
    let out = clamp(v, lo, hi);
    if (p.toggle) out = out > (lo + hi) / 2 ? hi : lo;
    else if (p.step) out = Math.round(out / p.step) * p.step;
    else out = Math.round(out * 1000) / 1000;
    return clamp(out, lo, hi);
  }

  function applyParamLive(track, device, pi, rawVal, opts) {
    const p = device && device.params && device.params[pi];
    if (!p) return null;
    const v = clampParamVal(p, rawVal);
    const op = buildParamOp(track, device, pi, opts);
    p.v = v;
    if (op && typeof HX.live === 'function') {
      HX.live(op, v);
    } else if (op && typeof HX.emit === 'function') {
      HX.emit('param', op);
    }
    return v;
  }

  function commitParamEdit(track, device, pi, beforeVal, rawAfter, label, opts) {
    const p = device && device.params && device.params[pi];
    if (!p) return null;
    const afterVal = clampParamVal(p, rawAfter);
    const op = buildParamOp(track, device, pi, opts);
    p.v = afterVal;
    const desc = label || ((track ? track.name + ' · ' : '') + device.name + ' ' + paramName(p));
    if (op && beforeVal !== afterVal) {
      if (typeof HX.commit === 'function') {
        HX.commit(desc, [Object.assign({}, op, { before: beforeVal, after: afterVal })]);
      } else if (typeof HX.edit === 'function') {
        HX.edit(Object.assign({}, op, { before: beforeVal }), afterVal, desc);
      } else if (typeof HX.emit === 'function') {
        HX.emit('param', op);
      }
    }
    return afterVal;
  }

  function editParamDiscrete(track, device, pi, rawVal, label, opts) {
    const p = device && device.params && device.params[pi];
    if (!p) return null;
    const beforeVal = p.v;
    const afterVal = clampParamVal(p, rawVal);
    if (beforeVal === afterVal) return afterVal;
    const op = buildParamOp(track, device, pi, opts);
    const desc = label || ((track ? track.name + ' · ' : '') + device.name + ' ' + paramName(p));
    p.v = afterVal;
    if (op && typeof HX.edit === 'function') {
      HX.edit(Object.assign({}, op, { before: beforeVal }), afterVal, desc);
    } else if (op && typeof HX.commit === 'function') {
      HX.commit(desc, [Object.assign({}, op, { before: beforeVal, after: afterVal })]);
    } else if (op && typeof HX.emit === 'function') {
      HX.emit('param', op);
    }
    return afterVal;
  }

  /* ── 1. Device classification ── */
  function classify(device) {
    if (!device || typeof device !== 'object') return null;
    const kind = String(device.kind || '').toLowerCase().trim();
    const uid = String(device.uid || device.pluginId || '').toLowerCase();
    const name = String(device.name || '').trim();

    /* Turnaround has its own fill / loop timeline; the Entrancer keeps the washout panel */
    if (/\bturnaround\b/i.test(name) || /turnaround/.test(uid)) return 'turnaround';
    /* Entrancer first */
    if (kind === 'entrancer' || /\b(entrancer|turnaround)\b/i.test(name) || /entrancer|turnaround/.test(uid)) {
      return 'entrancer';
    }

    /* Engine 0.6.0 stock C LV2 devices (by URI or name) */
    if (uid.includes('hypnomix:eq8') || uid.includes('hx-eq8') || /\b(eq\s*eight|hx[-_ ]?eq8)\b/i.test(name)) return 'eq';
    if (uid.includes('hypnomix:tuner') || uid.includes('hx-tuner') || /\bhypnomix\s+tuner\b|\bhx[-_ ]?tuner\b/i.test(name)) return 'tuner';
    if (uid.includes('hypnomix:conv') || uid.includes('hx-conv') || /\bconvolution\s*reverb\b|\bhx[-_ ]?conv\b/i.test(name)) return 'conv';
    if (uid.includes('hypnomix:shifter') || uid.includes('hx-shifter') || /\bhypnomix\s+shifter\b|\bhx[-_ ]?shifter\b/i.test(name)) return 'shifter';
    if (uid.includes('hypnomix:autopan') || uid.includes('hx-autopan') || /\bauto\s*pan\b|\bhx[-_ ]?autopan\b/i.test(name)) return 'autopan';
    if (uid.includes('hypnomix:drumbuss') || uid.includes('hx-drumbuss') || /\bdrum\s*buss\b|\bhx[-_ ]?drumbuss\b/i.test(name)) return 'drumbuss';
    if (uid.includes('hypnomix:looper') || uid.includes('hx-looper') || /\bhypnomix\s+looper\b|\bhx[-_ ]?looper\b/i.test(name)) return 'looper';
    if (uid.includes('hypnomix:synth') || uid.includes('hx-synth') || /\bhypnomix\s+synth\b|\bhx[-_ ]?synth\b/i.test(name)) return 'synth';
    if (uid.includes('hypnomix:vocoder') || uid.includes('hx-vocoder') || /\bhypnomix\s+vocoder\b|\bhx[-_ ]?vocoder\b/i.test(name)) return 'vocoder';
    if (uid.includes('hypnomix:delay') || uid.includes('hx-delay')) return 'delay';

    /* Non-stock specialized / instrument kinds stay null unless explicitly named */
    if (kind === 'deess' || /\bde-?ess/i.test(name)) return null;
    if (kind === 'instrument') return null;

    /* Explicit kind checks */
    if (kind === 'eq' || uid.includes('a-eq')) return 'eq';
    if (kind === 'comp' || kind === 'limiter' || kind === 'dynamics' || kind === 'gate' || uid.includes('a-comp') || uid.includes('a-exp')) return 'comp';
    if (kind === 'filter') return 'filter';
    if (kind === 'reverb' || uid.includes('a-reverb') || uid.includes('hx-reverb') || uid.includes('hypnomix:reverb')) return 'reverb';
    if (kind === 'delay' || uid.includes('a-delay')) return 'delay';
    if (kind === 'sat' || kind === 'saturator' || kind === 'drive') return 'saturator';
    if (kind === 'mod' || kind === 'modulation') return 'mod';
    if (kind === 'utility') return 'utility';

    /* Name-based classification */
    if (/\b(ace\s+eq|parametric\s*eq|studio\s*eq|equaliz\w*|high\s*\/\s*low\s*pass|low\s*\/\s*high\s*pass|eq(?:\s*\d+)?)\b/i.test(name)) {
      return 'eq';
    }
    if (/\b(ace\s+comp\w*|ace\s+exp\w*|compressor|expander|limiter|glue|dynamics|bus\s*comp\w*|noise\s*gate|gate)\b/i.test(name)) {
      return 'comp';
    }
    if (/\b(auto\s*filter|dj\s*filter|filter)\b/i.test(name)) {
      return 'filter';
    }
    if (/\b(ace\s+reverb|reverb|hall|plate|room|chamber)\b/i.test(name)) {
      return 'reverb';
    }
    if (/\b(ace\s+delay|delay|echo|ping[- ]?pong|slapback)\b/i.test(name)) {
      return 'delay';
    }
    if (/\b(saturat\w*|drive|distortion|tape|overdrive|clipper|fuzz)\b/i.test(name)) {
      return 'saturator';
    }
    if (/\b(chorus|phaser|flanger|tremolo|vibrato|modulation)\b/i.test(name)) {
      return 'mod';
    }
    if (/\b(utility|gain|trim|stereo|scope|vectorscope|goniometer)\b/i.test(name)) {
      return 'utility';
    }

    /* Parameter-shape heuristic for unnamed generic stock plugins */
    if (kind !== 'hx' && Array.isArray(device.params) && device.params.length >= 2) {
      const names = device.params.map((p) => paramName(p).toLowerCase());
      const has = (rx) => names.some((n) => rx.test(n));
      if (has(/threshold|thresh/) && has(/ratio|ceiling|knee/)) return 'comp';
      if (has(/cutoff/) && has(/resonance|res\b|q\b/)) return 'filter';
      if (has(/gain\s*1|lo-mid|hi-mid/) && has(/freq|low|high/)) return 'eq';
      if (has(/pre-?delay|decay|rt60/) && has(/size|room|damp|mix|wet/)) return 'reverb';
      if (has(/feedback/) && has(/time|sync|tap/)) return 'delay';
      if (has(/^drive$/)) return 'saturator';
      if (has(/width|mono|phase|balance/) && has(/gain|trim|stereo/)) return 'utility';
    }

    return null;
  }

  /* ── 2. Pure DSP Math (biquad EQ, dynamics transfer, waveshaper, coordinate transforms) ── */
  function freqToX(freq, width, fMin, fMax) {
    const lo = fMin || 20;
    const hi = fMax || 20000;
    const f = clamp(freq, lo, hi);
    const lmin = Math.log10(lo);
    const lspan = Math.log10(hi) - lmin;
    return ((Math.log10(f) - lmin) / lspan) * width;
  }

  function xToFreq(x, width, fMin, fMax) {
    const lo = fMin || 20;
    const hi = fMax || 20000;
    const norm = clamp(width > 0 ? x / width : 0, 0, 1);
    return lo * Math.pow(hi / lo, norm);
  }

  function dbToY(db, height, rangeDb) {
    const R = rangeDb || 18;
    return height / 2 - (db / R) * (height / 2);
  }

  function yToDb(y, height, rangeDb) {
    const R = rangeDb || 18;
    return ((height / 2 - y) / Math.max(1, height / 2)) * R;
  }

  /**
   * True digital biquad magnitude response in dB at frequency `freq` (Hz).
   * Supports: 'bell', 'lowshelf', 'highshelf', 'lowcut', 'lowcut48', 'highcut', 'highcut48', 'notch', 'bandpass'.
   */
  function biquadDb(freq, type, f0, gainDb, q, sampleRate) {
    const fs = sampleRate || 48000;
    const fc = clamp(Number(f0) || 1000, 10, fs * 0.48);
    const f = clamp(Number(freq) || 1000, 1, fs * 0.495);
    const Q = clamp(Number(q) || 0.70710678, 0.1, 24);
    const gDb = Number.isFinite(gainDb) ? gainDb : 0;

    /* Steep 48 dB/oct 8th-order Butterworth cascade (4 cascaded 2nd-order biquad sections) */
    if (type === 'lowcut48' || type === 'highcut48') {
      const baseType = type === 'lowcut48' ? 'lowcut' : 'highcut';
      const qRes = clamp(Q * (2.56291545 / 0.70710678), 0.3, 24);
      const stageQs = [0.50979558, 0.60134489, 0.89997622, qRes];
      let sum = 0;
      for (let i = 0; i < stageQs.length; i++) {
        sum += biquadDb(f, baseType, fc, 0, stageQs[i], fs);
      }
      return clamp(sum, -120, 48);
    }

    const w0 = (2 * Math.PI * fc) / fs;
    const cosW0 = Math.cos(w0);
    const sinW0 = Math.sin(w0);
    const alpha = sinW0 / (2 * Q);
    const A = Math.pow(10, gDb / 40);

    let b0 = 1, b1 = 0, b2 = 0, a0 = 1, a1 = 0, a2 = 0;

    switch (type) {
      case 'bell': {
        if (Math.abs(gDb) < 1e-6) return 0;
        b0 = 1 + alpha * A;
        b1 = -2 * cosW0;
        b2 = 1 - alpha * A;
        a0 = 1 + alpha / A;
        a1 = -2 * cosW0;
        a2 = 1 - alpha / A;
        break;
      }
      case 'lowshelf': {
        if (Math.abs(gDb) < 1e-6) return 0;
        const twoSqrtAAlpha = 2 * Math.sqrt(A) * (sinW0 / (2 * Math.max(0.25, Q)));
        b0 = A * ((A + 1) - (A - 1) * cosW0 + twoSqrtAAlpha);
        b1 = 2 * A * ((A - 1) - (A + 1) * cosW0);
        b2 = A * ((A + 1) - (A - 1) * cosW0 - twoSqrtAAlpha);
        a0 = (A + 1) + (A - 1) * cosW0 + twoSqrtAAlpha;
        a1 = -2 * ((A - 1) + (A + 1) * cosW0);
        a2 = (A + 1) + (A - 1) * cosW0 - twoSqrtAAlpha;
        break;
      }
      case 'highshelf': {
        if (Math.abs(gDb) < 1e-6) return 0;
        const twoSqrtAAlpha = 2 * Math.sqrt(A) * (sinW0 / (2 * Math.max(0.25, Q)));
        b0 = A * ((A + 1) + (A - 1) * cosW0 + twoSqrtAAlpha);
        b1 = -2 * A * ((A - 1) + (A + 1) * cosW0);
        b2 = A * ((A + 1) + (A - 1) * cosW0 - twoSqrtAAlpha);
        a0 = (A + 1) - (A - 1) * cosW0 + twoSqrtAAlpha;
        a1 = 2 * ((A - 1) - (A + 1) * cosW0);
        a2 = (A + 1) - (A - 1) * cosW0 - twoSqrtAAlpha;
        break;
      }
      case 'lowcut': {
        b0 = (1 + cosW0) / 2;
        b1 = -(1 + cosW0);
        b2 = (1 + cosW0) / 2;
        a0 = 1 + alpha;
        a1 = -2 * cosW0;
        a2 = 1 - alpha;
        break;
      }
      case 'highcut': {
        b0 = (1 - cosW0) / 2;
        b1 = 1 - cosW0;
        b2 = (1 - cosW0) / 2;
        a0 = 1 + alpha;
        a1 = -2 * cosW0;
        a2 = 1 - alpha;
        break;
      }
      case 'notch': {
        b0 = 1;
        b1 = -2 * cosW0;
        b2 = 1;
        a0 = 1 + alpha;
        a1 = -2 * cosW0;
        a2 = 1 - alpha;
        break;
      }
      case 'bandpass': {
        b0 = alpha * Q;
        b1 = 0;
        b2 = -alpha * Q;
        a0 = 1 + alpha;
        a1 = -2 * cosW0;
        a2 = 1 - alpha;
        break;
      }
      default:
        return 0;
    }

    const w = (2 * Math.PI * f) / fs;
    const c1 = Math.cos(w), s1 = Math.sin(w);
    const c2 = Math.cos(2 * w), s2 = Math.sin(2 * w);
    const numRe = b0 + b1 * c1 + b2 * c2;
    const numIm = -b1 * s1 - b2 * s2;
    const denRe = a0 + a1 * c1 + a2 * c2;
    const denIm = -a1 * s1 - a2 * s2;
    const numMag2 = numRe * numRe + numIm * numIm;
    const denMag2 = Math.max(1e-24, denRe * denRe + denIm * denIm);
    const ratio = numMag2 / denMag2;
    if (!Number.isFinite(ratio) || ratio <= 1e-12) return -120;
    const db = 10 * Math.log10(ratio);
    return Number.isFinite(db) ? clamp(db, -120, 48) : 0;
  }

  function sumEqDb(freq, bands, outputDb, scalePct, eqOpts) {
    const scale = (scalePct != null ? scalePct : 100) / 100;
    const adaptiveQ = !!(eqOpts && eqOpts.adaptiveQ);
    const sampleRate = (eqOpts && eqOpts.sampleRate) || 48000;
    let total = Number.isFinite(outputDb) ? outputDb : 0;
    for (let i = 0; i < bands.length; i++) {
      const b = bands[i];
      if (!b || b.enabled === false) continue;
      const g = isCutType(b.type) ? 0 : (b.gain * scale);
      const q = effectiveBandQ(b, scalePct, adaptiveQ);
      total += biquadDb(freq, b.type, b.freq, g, q, sampleRate);
    }
    return total;
  }

  /**
   * Compressor / Limiter / Expander transfer function (input dB -> output dB).
   */
  function compTransferDb(inDb, opts) {
    const o = opts || {};
    const thr = Number.isFinite(o.threshold) ? o.threshold : -18;
    const isLimiter = !!o.isLimiter;
    const isExpander = !!o.isExpander;
    const ratio = isLimiter ? Math.max(40, Number(o.ratio) || 40) : Math.max(1, Number(o.ratio) || 3);
    const knee = Math.max(0, Number.isFinite(o.knee) ? o.knee : (isLimiter ? 0.5 : 4));
    const makeup = Number.isFinite(o.makeup) ? o.makeup : 0;
    const autoMakeup = o.autoMakeup ? (isExpander ? 0 : Math.max(0, -thr * (1 - 1 / ratio) * 0.45)) : 0;
    const x = inDb - thr;

    let rawOut;
    if (isExpander) {
      if (x >= knee / 2) {
        rawOut = inDb;
      } else if (knee > 0 && x > -knee / 2) {
        rawOut = inDb - ((ratio - 1) * Math.pow(x - knee / 2, 2)) / (2 * knee);
      } else {
        rawOut = thr + x * ratio;
      }
    } else {
      if (x <= -knee / 2) {
        rawOut = inDb;
      } else if (knee > 0 && x < knee / 2) {
        rawOut = inDb + ((1 / ratio - 1) * Math.pow(x + knee / 2, 2)) / (2 * knee);
      } else {
        rawOut = thr + x / ratio;
      }
    }

    let outDb = rawOut + makeup + autoMakeup;
    if (isLimiter && Number.isFinite(o.ceiling)) {
      outDb = Math.min(outDb, o.ceiling);
    }
    return Number.isFinite(outDb) ? outDb : 0;
  }

  /**
   * Positive gain reduction magnitude in dB (>= 0) at input level `inDb`.
   */
  function compGainReductionDb(inDb, opts) {
    const o = opts || {};
    const rawOut = compTransferDb(inDb, Object.assign({}, o, { makeup: 0, autoMakeup: false }));
    return Math.max(0, inDb - rawOut);
  }

  /**
   * Waveshaper transfer curve for Saturator modes.
   */
  function waveshape(x, mode, driveDb, bias, mix) {
    const u = clamp(Number(x) || 0, -1, 1);
    const drv = Number.isFinite(driveDb) ? driveDb : 0;
    const gain = Math.pow(10, clamp(drv, -12, 36) / 20);
    const bOff = clamp(Number(bias) || 0, -1, 1) * 0.4;
    const wet = clamp(mix != null ? mix : 1, 0, 1);
    const driven = u * gain + bOff;

    let shaped;
    switch (mode || 'analog') {
      case 'soft': {
        const s0 = Math.sin(clamp(bOff * 0.9, -1, 1) * Math.PI * 0.5);
        shaped = Math.sin(clamp(driven * 0.9, -1, 1) * Math.PI * 0.5) - s0 * 0.5;
        break;
      }
      case 'medium': {
        const s0 = (2 / Math.PI) * Math.atan(bOff * 1.4);
        shaped = (2 / Math.PI) * Math.atan(driven * 1.4) - s0 * 0.5;
        break;
      }
      case 'hard': {
        const lim = 0.96;
        if (Math.abs(driven) <= lim) shaped = driven;
        else shaped = Math.sign(driven) * (lim + (1 - lim) * Math.tanh((Math.abs(driven) - lim) * 8));
        break;
      }
      case 'sinoid': {
        shaped = Math.sin(driven * Math.PI * 0.5);
        break;
      }
      case 'analog':
      default: {
        const norm = Math.tanh(Math.max(1, gain) + Math.abs(bOff)) || 1;
        shaped = (Math.tanh(driven) - Math.tanh(bOff)) / Math.max(0.7, norm);
        break;
      }
    }
    const safeShaped = Number.isFinite(shaped) ? clamp(shaped, -1.5, 1.5) : 0;
    const out = u * (1 - wet) + clamp(safeShaped, -1, 1) * wet;
    return Number.isFinite(out) ? clamp(out, -1.5, 1.5) : 0;
  }

  /* ── 3. Audio Activity / Live Meter Readers ── */
  function readTrackLevel(track) {
    const playing = !!(
      (HX.T && HX.T.playing) ||
      (HX.S && HX.S.transport && HX.S.transport.playing) ||
      (HX.liveDevices && HX.liveDevices.isRolling && HX.liveDevices.isRolling())
    );
    if (!track || !track.meter) {
      const active = !(track && track.real) && playing;
      return { rmsDb: -96, pkDb: -96, lDb: -96, rDb: -96, active, playing, hasSignal: active };
    }
    const m = track.meter;
    const lDb = Number.isFinite(m.l) ? m.l : -96;
    const rDb = Number.isFinite(m.r) ? m.r : lDb;
    const pkDb = Number.isFinite(m.pk) ? m.pk : Math.max(lDb, rDb);
    const rmsFromLR = (Number.isFinite(m.rmsL) || Number.isFinite(m.rmsR))
      ? ((Number.isFinite(m.rmsL) ? m.rmsL : lDb) + (Number.isFinite(m.rmsR) ? m.rmsR : rDb)) * 0.5
      : null;
    const rmsDb = Number.isFinite(m.rms) ? m.rms : (rmsFromLR !== null ? rmsFromLR : (lDb + rDb) * 0.5);
    /* Use instantaneous level (rms/L/R), never the 1.4s peak-hold m.pk, so silence between hits
       does not keep visualizers falsely active and trigger synthetic fallback curves. */
    const instDb = Math.max(rmsDb, lDb, rDb);
    const hasSignal = instDb > -66;
    const monitoring = !!(track.rec || track.monitor === 'in' || track.monitor === 'input');
    const active = track.real ? (hasSignal && (playing || monitoring)) : (playing && hasSignal);
    return { rmsDb, pkDb, lDb, rDb, instDb, active, playing, hasSignal };
  }

  function hasSpectrumSignal(arr) {
    if (!arr || arr.length < 3) return false;
    for (let i = 0; i < arr.length; i++) {
      if (Number.isFinite(arr[i]) && arr[i] > -88) return true;
    }
    return false;
  }

  function readLiveSpectrumPair(track, device) {
    const lvl = readTrackLevel(track);
    if (!lvl.playing && !lvl.active) return null;
    if (HX.liveDevices && HX.liveDevices.tapState && track && device) {
      const key = track.id + '/' + (device.real ? device.index : device.id);
      const st = HX.liveDevices.tapState.get(key);
      if (st && st.kind === 'spectrum') {
        const now = typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
        const fresh = !st.lastAt || (now - st.lastAt) < 1200;
        const hasPre = Array.isArray(st.pre) && st.pre.length > 2;
        const hasPost = Array.isArray(st.post) && st.post.length > 2;
        if (fresh && (hasPre || hasPost)) {
          return {
            pre: hasPre ? st.pre : st.post,
            post: hasPost ? st.post : st.pre,
            peak: Array.isArray(st.peak) && st.peak.length > 2 ? st.peak : null,
            live: true,
          };
        }
      }
    }
    if (device && Array.isArray(device._spectrum) && hasSpectrumSignal(device._spectrum)) {
      return { pre: device._spectrum, post: null, peak: null, live: true };
    }
    if (HX.liveMeters && track && HX.liveMeters[track.id] && hasSpectrumSignal(HX.liveMeters[track.id].spectrum)) {
      return { pre: HX.liveMeters[track.id].spectrum, post: null, peak: null, live: true };
    }
    return null;
  }

  function readLiveSpectrum(track, device) {
    const pair = readLiveSpectrumPair(track, device);
    return pair ? (pair.post || pair.pre) : null;
  }

  function readLiveDynamics(track, device) {
    if (HX.liveDevices && HX.liveDevices.tapState && track && device) {
      const key = track.id + '/' + (device.real ? device.index : device.id);
      const st = HX.liveDevices.tapState.get(key);
      if (st && st.kind === 'dynamics' && Array.isArray(st.blocks) && st.blocks.length) {
        return st.blocks;
      }
    }
    return null;
  }

  function fmtFreq(f) {
    if (f >= 1000) return (f / 1000).toFixed(f >= 10000 ? 1 : 2) + ' kHz';
    return Math.round(f) + ' Hz';
  }

  function fmtFreqWithNote(f) {
    const note = freqToNote(f);
    return note ? fmtFreq(f) + ' · ' + note : fmtFreq(f);
  }

  function fmtDbSigned(v) {
    return (v > 0.04 ? '+' : '') + v.toFixed(1) + ' dB';
  }

  /* ── 4. EQ Band Extraction & Synchronization (Full 8-Band Pro State) ── */
  const EQ_EXTRA_POOL = [
    { type: 'bell', freq: 1200, gain: 0, q: 1.4 },
    { type: 'bell', freq: 5500, gain: 0, q: 1.6 },
    { type: 'highcut', freq: 16000, gain: 0, q: 0.71 },
    { type: 'lowcut', freq: 45, gain: 0, q: 0.71 },
    { type: 'bell', freq: 240, gain: 0, q: 1.2 },
    { type: 'bell', freq: 2000, gain: 0, q: 1.4 },
    { type: 'highshelf', freq: 12000, gain: 0, q: 0.71 },
    { type: 'notch', freq: 60, gain: 0, q: 6.0 },
  ];

  function padToEightBands(bands) {
    let poolIdx = 0;
    while (bands.length < 8) {
      let chosen = null;
      for (let tries = 0; tries < EQ_EXTRA_POOL.length; tries++) {
        const cand = EQ_EXTRA_POOL[(poolIdx + tries) % EQ_EXTRA_POOL.length];
        const tooClose = bands.some((b) => Math.abs(Math.log2(Math.max(20, b.freq) / cand.freq)) < 0.35);
        if (!tooClose) {
          chosen = cand;
          poolIdx = (poolIdx + tries + 1) % EQ_EXTRA_POOL.length;
          break;
        }
      }
      if (!chosen) {
        chosen = EQ_EXTRA_POOL[poolIdx % EQ_EXTRA_POOL.length];
        poolIdx++;
      }
      const num = bands.length + 1;
      bands.push({
        num,
        type: chosen.type,
        freq: chosen.freq,
        gain: chosen.gain,
        q: chosen.q,
        enabled: false,
        color: BAND_COLORS[(num - 1) % BAND_COLORS.length],
        freqPi: -1,
        gainPi: -1,
        qPi: -1,
        onPi: -1,
      });
    }
    return bands;
  }

  function cloneBandsForChannel(bands) {
    return bands.map((b, i) => ({
      num: i + 1,
      type: b.type,
      freq: b.freq,
      gain: 0,
      q: b.q,
      enabled: b.enabled,
      color: BAND_COLORS[i % BAND_COLORS.length],
      freqPi: -1,
      gainPi: -1,
      qPi: -1,
      onPi: -1,
      isBwParam: false,
    }));
  }

  function activeEqBands(eqState) {
    if (!eqState) return [];
    if (eqState.mode !== 'Stereo' && eqState.editChannel === 'B') {
      if (!Array.isArray(eqState.channelB) || eqState.channelB.length < 8) {
        eqState.channelB = cloneBandsForChannel(eqState.bands || []);
      }
      return eqState.channelB;
    }
    return eqState.bands || [];
  }

  function inactiveEqBands(eqState) {
    if (!eqState || eqState.mode === 'Stereo') return null;
    if (!Array.isArray(eqState.channelB) || eqState.channelB.length < 8) {
      eqState.channelB = cloneBandsForChannel(eqState.bands || []);
    }
    return eqState.editChannel === 'B' ? eqState.bands : eqState.channelB;
  }

  function eqChannelLabel(eqState, ch) {
    const target = ch || (eqState && eqState.editChannel) || 'A';
    if (!eqState || eqState.mode === 'Stereo') return 'Stereo';
    if (eqState.mode === 'L/R') return target === 'B' ? 'R' : 'L';
    return target === 'B' ? 'Side' : 'Mid';
  }

  const LEGACY_EQ_TIP = 'Upgrade to HypnoMix EQ Eight (hx-eq8) for M/S, L/R & Band Solo';

  function isHxEq8(device) {
    if (!device) return false;
    const uid = String(device.uid || device.pluginId || '').toLowerCase();
    const name = String(device.name || '');
    if (uid.includes('hypnomix:eq8') || uid.includes('hx-eq8') || /\b(eq\s*eight|hx[-_ ]?eq8)\b/i.test(name)) return true;
    return findParamIdx(device, /^(Channel\s*Mode|channel_mode|Solo\s*Band|solo_band|Adaptive\s*Q|adaptive_q)$/i) >= 0;
  }

  function isLegacyMonoAceEq(device) {
    if (!device || isHxEq8(device)) return false;
    const uid = String(device.uid || device.pluginId || '').toLowerCase();
    const name = String(device.name || '');
    if (uid.includes('a-eq')) return true;
    return !!(device.real && (/\bace\s+eq\b/i.test(name) || findParamIdx(device, /^Frequency 1$/i) >= 0));
  }

  function eq8GlobalPorts(device) {
    return {
      modePi: findParamIdx(device, /^(Channel\s*Mode|channel_mode|Mode)$/i),
      scalePi: findParamIdx(device, /^(Scale|Gain\s*Scale|scale)$/i),
      adaptQPi: findParamIdx(device, /^(Adaptive\s*Q|Adapt\s*Q|adaptive_q)$/i),
      oversamplePi: findParamIdx(device, /^(2x\s*OS|Oversample|Oversampling|oversample)$/i),
      soloPi: findParamIdx(device, /^(Solo\s*Band|Band\s*Solo|Audition|solo_band)$/i),
    };
  }

  function extractEqBands(device) {
    const ps = (device && device.params) || [];
    const uid = String((device && (device.uid || device.pluginId)) || '').toLowerCase();

    /* Persist user-edited pro EQ state (8 bands, L/R & M/S channels, scale, adaptive Q, OS, freeze, audition) */
    const state = (device._svEq = device._svEq || {
      mode: 'Stereo',
      editChannel: 'A',
      scale: 100,
      adaptiveQ: false,
      audition: false,
      oversample: false,
      spectrumOn: true,
      spectrumFreeze: false,
      frozenBins: null,
      frozenPeaks: null,
      outputDb: 0,
      selectedIdx: 1,
      bands: null,
      channelB: null,
    });
    if (state.editChannel == null) state.editChannel = 'A';
    if (state.adaptiveQ == null) state.adaptiveQ = false;
    if (state.audition == null) state.audition = false;
    if (state.oversample == null) state.oversample = false;
    if (state.spectrumOn == null) state.spectrumOn = true;
    if (state.spectrumFreeze == null) state.spectrumFreeze = false;
    if (state.outputDb == null) state.outputDb = 0;

    /* Native Engine 0.6.0 HypnoMix EQ Eight (urn:hypnomix:eq8) with real 8-band + global DSP ports */
    if (isHxEq8(device)) {
      const gp = eq8GlobalPorts(device);
      state._eq8Ports = gp;
      if (gp.modePi >= 0 && ps[gp.modePi]) {
        const mv = clamp(Math.round(Number(ps[gp.modePi].v) || 0), 0, 2);
        state.mode = EQ_MODES[mv] || 'Stereo';
      }
      if (gp.scalePi >= 0 && ps[gp.scalePi]) {
        const sv = Number(ps[gp.scalePi].v);
        if (Number.isFinite(sv)) state.scale = ps[gp.scalePi].max <= 2.5 ? Math.round(sv * 100) : Math.round(sv);
      }
      if (gp.adaptQPi >= 0 && ps[gp.adaptQPi]) state.adaptiveQ = Number(ps[gp.adaptQPi].v) > 0.5;
      if (gp.oversamplePi >= 0 && ps[gp.oversamplePi]) state.oversample = Number(ps[gp.oversamplePi].v) > 0.5;
      if (gp.soloPi >= 0 && ps[gp.soloPi]) state.audition = Math.round(Number(ps[gp.soloPi].v) || 0) > 0;

      if (!state.bands) {
        const defs = [
          { type: 'lowcut', freq: 45, gain: 0, q: 0.71, on: false },
          { type: 'lowshelf', freq: 110, gain: 0, q: 0.71, on: true },
          { type: 'bell', freq: 280, gain: 0, q: 1.2, on: true },
          { type: 'bell', freq: 800, gain: 0, q: 1.4, on: true },
          { type: 'bell', freq: 2400, gain: 0, q: 1.4, on: true },
          { type: 'bell', freq: 5500, gain: 0, q: 1.4, on: false },
          { type: 'highshelf', freq: 9500, gain: 0, q: 0.71, on: true },
          { type: 'highcut', freq: 18000, gain: 0, q: 0.71, on: false },
        ];
        const bands = [];
        for (let b = 1; b <= 8; b++) {
          const df = defs[b - 1];
          const freqPi = findParamIdx(device, new RegExp('^(?:Band\\s*' + b + '\\s*Freq(?:uency)?|b' + b + '_freq|Frequency\\s*' + b + ')$', 'i'));
          const gainPi = findParamIdx(device, new RegExp('^(?:Band\\s*' + b + '\\s*Gain|b' + b + '_gain|Gain\\s*' + b + ')$', 'i'));
          const qPi = findParamIdx(device, new RegExp('^(?:Band\\s*' + b + '\\s*Q|b' + b + '_q|Q\\s*' + b + ')$', 'i'));
          const onPi = findParamIdx(device, new RegExp('^(?:Band\\s*' + b + '\\s*(?:On|Enable|Enabled)|b' + b + '_on|Filter\\s*' + b + ')$', 'i'));
          const typePi = findParamIdx(device, new RegExp('^(?:Band\\s*' + b + '\\s*Type|b' + b + '_type|Type\\s*' + b + ')$', 'i'));
          const tIdx = typePi >= 0 ? clamp(Math.round(Number(ps[typePi].v) || 0), 0, EQ_TYPES.length - 1) : -1;
          bands.push({
            num: b,
            type: tIdx >= 0 ? EQ_TYPES[tIdx] : df.type,
            freq: freqPi >= 0 ? Number(ps[freqPi].v) : df.freq,
            gain: gainPi >= 0 ? Number(ps[gainPi].v) : df.gain,
            q: qPi >= 0 ? clamp(Number(ps[qPi].v) || df.q, 0.3, 12) : df.q,
            enabled: onPi >= 0 ? Number(ps[onPi].v) > 0.5 : df.on,
            color: BAND_COLORS[(b - 1) % BAND_COLORS.length],
            freqPi, gainPi, qPi, onPi, typePi,
            isBwParam: false,
          });
        }
        state.bands = bands;
      } else {
        state.bands.forEach((b) => {
          if (b.freqPi >= 0 && ps[b.freqPi]) b.freq = Number(ps[b.freqPi].v);
          if (b.gainPi >= 0 && ps[b.gainPi]) b.gain = Number(ps[b.gainPi].v);
          if (b.onPi >= 0 && ps[b.onPi]) b.enabled = Number(ps[b.onPi].v) > 0.5;
          if (b.qPi >= 0 && ps[b.qPi]) b.q = clamp(Number(ps[b.qPi].v) || b.q, 0.3, 12);
          if (b.typePi >= 0 && ps[b.typePi]) {
            const ti = clamp(Math.round(Number(ps[b.typePi].v) || 0), 0, EQ_TYPES.length - 1);
            b.type = EQ_TYPES[ti] || b.type;
          }
        });
      }
      return state;
    }

    /* Real 4-band + shelves + cuts (e.g. ACE EQ LV2) */
    const hasRealAce = uid.includes('a-eq') || findParamIdx(device, /^Frequency 1$/i) >= 0;
    if (hasRealAce && !state.bands) {
      const bands = [];
      const addBand = (num, type, fRx, gRx, qRx, onRx, defF, defG, defQ) => {
        const freqPi = findParamIdx(device, fRx);
        const gainPi = gRx ? findParamIdx(device, gRx) : -1;
        const qPi = qRx ? findParamIdx(device, qRx) : -1;
        const onPi = onRx ? findParamIdx(device, onRx) : -1;
        const bw = qPi >= 0 ? paramVal(device, qRx, 1) : 1;
        const q = qPi >= 0 && /bandwidth/i.test(paramName(ps[qPi]))
          ? clamp(Math.sqrt(Math.pow(2, bw)) / Math.max(0.05, Math.pow(2, bw) - 1), 0.3, 12)
          : (qPi >= 0 ? clamp(paramVal(device, qRx, defQ), 0.3, 12) : defQ);
        bands.push({
          num,
          type,
          freq: freqPi >= 0 ? ps[freqPi].v : defF,
          gain: gainPi >= 0 ? ps[gainPi].v : defG,
          q,
          enabled: onPi >= 0 ? ps[onPi].v > 0.5 : true,
          color: BAND_COLORS[(num - 1) % BAND_COLORS.length],
          freqPi, gainPi, qPi, onPi,
          isBwParam: qPi >= 0 && /bandwidth/i.test(paramName(ps[qPi])),
        });
      };
      addBand(1, 'lowcut', /^High Pass Frequency$/i, null, null, /^High Pass$/i, 60, 0, 0.71);
      addBand(2, 'lowshelf', /^Frequency L$/i, /^Gain L$/i, null, /^Filter L$/i, 160, 0, 0.71);
      for (let b = 1; b <= 4; b++) {
        addBand(b + 2, 'bell', new RegExp('^Frequency ' + b + '$', 'i'), new RegExp('^Gain ' + b + '$', 'i'), new RegExp('^(Bandwidth|Q) ' + b + '$', 'i'), new RegExp('^Filter ' + b + '$', 'i'), [260, 800, 2400, 5600][b - 1], 0, 1.4);
      }
      addBand(7, 'highshelf', /^Frequency H$/i, /^Gain H$/i, null, /^Filter H$/i, 9000, 0, 0.71);
      addBand(8, 'highcut', /^Low Pass Frequency$/i, null, null, /^Low Pass$/i, 18000, 0, 0.71);
      state.bands = padToEightBands(bands);
      return state;
    }

    if (!state.bands) {
      const hpfPi = findParamIdx(device, /^(HPF|High\s*Pass|Low\s*Cut)$/i);
      const lowPi = findParamIdx(device, /^(Low|Bass|Band\s*1\s*Gain)$/i);
      const lmPi = findParamIdx(device, /^(Lo-?Mid|Low\s*Mid|Mid|Band\s*2\s*Gain)$/i);
      const hmPi = findParamIdx(device, /^(Hi-?Mid|High\s*Mid|Presence|Band\s*3\s*Gain)$/i);
      const hiPi = findParamIdx(device, /^(High|Treble|Air|Band\s*4\s*Gain)$/i);
      const lpfPi = findParamIdx(device, /^(LPF|Low\s*Pass|High\s*Cut)$/i);

      const bands = [];
      let num = 1;
      if (hpfPi >= 0) {
        bands.push({ num: num++, type: 'lowcut', freq: ps[hpfPi].v, gain: 0, q: 0.71, enabled: true, color: BAND_COLORS[0], freqPi: hpfPi, gainPi: -1, qPi: -1, onPi: -1 });
      }
      if (lowPi >= 0) {
        bands.push({ num: num++, type: 'lowshelf', freq: 120, gain: ps[lowPi].v, q: 0.71, enabled: true, color: BAND_COLORS[(num - 2) % 8], freqPi: findParamIdx(device, /^Low\s*Freq$/i), gainPi: lowPi, qPi: -1, onPi: -1 });
      }
      if (lmPi >= 0) {
        bands.push({ num: num++, type: 'bell', freq: 420, gain: ps[lmPi].v, q: 1.2, enabled: true, color: BAND_COLORS[(num - 2) % 8], freqPi: findParamIdx(device, /^(Lo-?Mid|Mid)\s*Freq$/i), gainPi: lmPi, qPi: -1, onPi: -1 });
      }
      if (hmPi >= 0) {
        bands.push({ num: num++, type: 'bell', freq: 3100, gain: ps[hmPi].v, q: 1.4, enabled: true, color: BAND_COLORS[(num - 2) % 8], freqPi: findParamIdx(device, /^Hi-?Mid\s*Freq$/i), gainPi: hmPi, qPi: -1, onPi: -1 });
      }
      if (hiPi >= 0) {
        bands.push({ num: num++, type: 'highshelf', freq: 9000, gain: ps[hiPi].v, q: 0.71, enabled: true, color: BAND_COLORS[(num - 2) % 8], freqPi: findParamIdx(device, /^High\s*Freq$/i), gainPi: hiPi, qPi: -1, onPi: -1 });
      }
      if (lpfPi >= 0) {
        bands.push({ num: num++, type: 'highcut', freq: ps[lpfPi].v, gain: 0, q: 0.71, enabled: true, color: BAND_COLORS[(num - 2) % 8], freqPi: lpfPi, gainPi: -1, qPi: -1, onPi: -1 });
      }

      /* Generic fallback: create 4 active parametric bands + 4 toggleable inactive bands */
      if (!bands.length) {
        const defs = [
          { type: 'lowshelf', freq: 110, gain: 0, q: 0.71 },
          { type: 'bell', freq: 500, gain: 0, q: 1.2 },
          { type: 'bell', freq: 2800, gain: 0, q: 1.4 },
          { type: 'highshelf', freq: 8500, gain: 0, q: 0.71 },
        ];
        defs.forEach((df, i) => {
          bands.push(Object.assign({ num: i + 1, enabled: true, color: BAND_COLORS[i], freqPi: -1, gainPi: -1, qPi: -1, onPi: -1 }, df));
        });
      }
      state.bands = padToEightBands(bands);
      state.selectedIdx = Math.min(state.selectedIdx, state.bands.length - 1);
    } else {
      if (state.bands.length < 8) padToEightBands(state.bands);
      /* Sync live param values back into primary band objects */
      state.bands.forEach((b) => {
        if (b.freqPi >= 0 && ps[b.freqPi]) b.freq = ps[b.freqPi].v;
        if (b.gainPi >= 0 && ps[b.gainPi]) b.gain = ps[b.gainPi].v;
        if (b.onPi >= 0 && ps[b.onPi]) b.enabled = ps[b.onPi].v > 0.5;
        if (b.qPi >= 0 && ps[b.qPi]) {
          if (b.isBwParam) {
            const bw = ps[b.qPi].v;
            b.q = clamp(Math.sqrt(Math.pow(2, bw)) / Math.max(0.05, Math.pow(2, bw) - 1), 0.3, 12);
          } else {
            b.q = clamp(ps[b.qPi].v, 0.3, 12);
          }
        }
      });
    }
    return state;
  }

  function eqOutputParamIdx(device) {
    return findParamIdx(device, /^(Output|Out|Master\s*Gain)$/i);
  }

  function eqOutputDb(device) {
    const pi = eqOutputParamIdx(device);
    if (pi >= 0) return Number(device.params[pi].v) || 0;
    return (device && device._svEq && Number.isFinite(device._svEq.outputDb)) ? device._svEq.outputDb : 0;
  }

  /* ── 5. Shared requestAnimationFrame Scheduler (idle-pausing when stopped & settled) ──
     One loop for every mounted visualizer, and it only runs while one can be seen AND something is moving. It stops
     at once when the window is hidden, the Start screen covers the app, or every visualizer is folded away / in
     another view; and it stops shortly after playback ends, once the curves have fallen back to rest. Play, a
     parameter edit, the pointer over a visualizer, a resize, the panel opening or sound arriving on a track starts
     it again. */
  const mounted = new Set();
  let rafHandle = null;
  let lastFrameMs = 0;
  let svIdleFrames = 0;
  let svHalfRate = false;        /* a slow machine draws every other frame (30 a second) */
  let svSkipDraw = false;        /* ... and this is the frame to leave out */
  let svAvgDrawMs = 0;
  let svAppWatch = null;
  const SV_IDLE_TAIL_FRAMES = 48;   /* about 0.8 s: long enough for spectra and gain-reduction traces to fall to rest */
  const SV_SLOW_DRAW_MS = 6;        /* average cost of one pass over the visualizers above which the rate is halved */
  const SV_FAST_DRAW_MS = 3;        /* ... and below which it goes back to every frame */

  function svNowMs() {
    return typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
  }

  /* nobody can see any visualizer: the window is hidden, or the Start screen is up */
  function svLoopSuspended() {
    if (typeof document !== 'undefined' && document.hidden) return true;
    return HX.mode === 'noengine';
  }

  /* its panel is open and showing (0 wide: the panel is folded, or another view is up). One scrolled out of sight
     inside an open panel still counts, so scrolling it back needs no wake-up: it is only not drawn. */
  function svInstVisible(inst) {
    if (!inst || !inst.el || !inst.el.isConnected) return false;
    return inst.el.clientWidth !== 0;
  }

  /* a track one of the visible visualizers shows has sound on it right now (a live input while stopped counts) */
  function svAnyLiveSignal() {
    for (const inst of mounted) {
      if (!inst.track || !inst.track.meter) continue;
      if (readTrackLevel(inst.track).active && svInstVisible(inst)) return true;
    }
    return false;
  }

  function wakeVisLoop() {
    svIdleFrames = 0;
    ensureRaf();
  }

  /* the panel folding or opening, a view change and the Start screen closing all change #app: look again then */
  function svWatchApp() {
    if (svAppWatch || typeof MutationObserver === 'undefined' || typeof document === 'undefined' || !document.getElementById) return;
    const app = document.getElementById('app');
    if (!app) return;
    svAppWatch = new MutationObserver(wakeVisLoop);
    svAppWatch.observe(app, { attributes: true, attributeFilter: ['class', 'data-mode', 'data-view'] });
  }

  if (typeof HX.on === 'function') {
    ['transport', 'play', 'param', 'devices', 'select', 'theme', 'emulator', 'session', 'bottom', 'view', 'mode'].forEach((ev) => {
      HX.on(ev, wakeVisLoop);
    });
    /* sound arriving while stopped (a live input, a played note): the engine's meter stream says so */
    HX.on('meter-frame', () => {
      if (rafHandle == null && mounted.size > 0 && !svLoopSuspended() && svAnyLiveSignal()) wakeVisLoop();
    });
  }
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        if (rafHandle != null && typeof cancelAnimationFrame === 'function') {
          cancelAnimationFrame(rafHandle);
          rafHandle = null;
          lastFrameMs = 0;
        }
      } else if (mounted.size > 0) {
        wakeVisLoop();
      }
    });
    const wakeOnVisPointer = (e) => {
      if (mounted.size === 0 || rafHandle != null) return;
      const t = e && e.target;
      if (t && t.closest && t.closest('.sv-stage, .viz, .dev-b')) wakeVisLoop();
    };
    document.addEventListener('pointerdown', wakeOnVisPointer, true);
    document.addEventListener('pointermove', wakeOnVisPointer, { passive: true });
  }
  if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('resize', () => { if (mounted.size > 0) wakeVisLoop(); }, { passive: true });
  }

  function syncDeviceVisualizers(device, exceptRoot) {
    wakeVisLoop();
    for (const inst of mounted) {
      if (inst.device === device && inst.el !== exceptRoot && inst.sync) {
        inst.sync();
      }
    }
  }

  function rafTick(now) {
    rafHandle = null;
    if (svLoopSuspended()) {
      lastFrameMs = 0;
      return;
    }
    /* a slow machine: this frame only keeps the loop going, the next one draws (with the time of both) */
    if (svSkipDraw && lastFrameMs) {
      svSkipDraw = false;
      if (typeof requestAnimationFrame === 'function') rafHandle = requestAnimationFrame(rafTick);
      return;
    }
    const dt = lastFrameMs ? clamp((now - lastFrameMs) / 1000, 0.001, 0.1) : 1 / 60;
    lastFrameMs = now;

    const playing = !!(HX.T && HX.T.playing) || !!HX.dragging;
    let anyVisible = false;
    let anyLive = false;
    const t0 = svNowMs();

    for (const inst of Array.from(mounted)) {
      if (!inst.el || !inst.el.isConnected) {
        inst.destroy();
        continue;
      }
      if (!svInstVisible(inst)) continue;
      anyVisible = true;
      if (inst._stale) {                 /* its parameters changed while nobody could see it */
        inst._stale = false;
        if (inst.sync) inst.sync();
      }
      if (typeof HX.isVisible === 'function' && inst.canvas && !HX.isVisible(inst.canvas)) continue;
      try {
        inst.draw(now, dt);
      } catch (e) {
        /* keep loop alive for other visualizers */
      }
      if (!playing && !anyLive && inst.track && inst.track.meter && readTrackLevel(inst.track).active) anyLive = true;
    }

    /* nothing on screen (panel folded, another view): stop here; opening it again wakes the loop */
    if (!anyVisible) {
      lastFrameMs = 0;
      return;
    }
    if (playing || anyLive) svIdleFrames = 0;
    else svIdleFrames++;

    if (mounted.size > 0 && svIdleFrames < SV_IDLE_TAIL_FRAMES && typeof requestAnimationFrame === 'function') {
      svAvgDrawMs += (Math.max(0, svNowMs() - t0) - svAvgDrawMs) * 0.1;
      if (svAvgDrawMs > SV_SLOW_DRAW_MS) svHalfRate = true;
      else if (svAvgDrawMs < SV_FAST_DRAW_MS) svHalfRate = false;
      svSkipDraw = svHalfRate;
      rafHandle = requestAnimationFrame(rafTick);
    } else {
      lastFrameMs = 0;
      svSkipDraw = false;
    }
  }

  function ensureRaf() {
    svIdleFrames = 0;
    if (rafHandle != null || mounted.size === 0) return;
    if (svLoopSuspended()) return;        /* showing the window or leaving the Start screen calls again */
    svWatchApp();
    if (typeof requestAnimationFrame === 'function') {
      rafHandle = requestAnimationFrame(rafTick);
    }
  }

  function stopRafIfEmpty() {
    if (mounted.size === 0 && rafHandle != null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(rafHandle);
      rafHandle = null;
      lastFrameMs = 0;
    }
  }

  /* Coalesce external parameter-change redraws to once per animation frame for the matching track. A visualizer
     nobody can see (panel folded, Start screen up, window hidden) is not redrawn: it is marked stale, and the loop
     brings it up to date the first time it is seen again. Automation playing under a folded panel sent a parameter
     change every frame, and every one of them redrew every hidden visualizer. */
  let paramSyncRaf = 0;
  const dirtyParamInsts = new Set();
  if (typeof HX.on === 'function') {
    HX.on('param', (op) => {
      const suspended = svLoopSuspended();
      for (const inst of mounted) {
        if (op && op.trackId && inst.track && inst.track.id && inst.track.id !== op.trackId) continue;
        if (!inst.sync) continue;
        if (suspended || !svInstVisible(inst)) inst._stale = true;
        else dirtyParamInsts.add(inst);
      }
      if (!dirtyParamInsts.size) return;
      if (typeof requestAnimationFrame === 'function') {
        if (!paramSyncRaf) {
          paramSyncRaf = requestAnimationFrame(() => {
            paramSyncRaf = 0;
            const list = Array.from(dirtyParamInsts);
            dirtyParamInsts.clear();
            const hiddenNow = svLoopSuspended();
            for (const inst of list) {
              if (!inst.sync) continue;
              if (hiddenNow || !svInstVisible(inst)) inst._stale = true;
              else inst.sync();
            }
          });
        }
      } else {
        const list = Array.from(dirtyParamInsts);
        dirtyParamInsts.clear();
        for (const inst of list) {
          if (inst.sync) inst.sync();
        }
      }
    });
  }

  /* ── 6. Reactive Pre & Post Spectrum Synthesizer (when live FFT tap is absent) ── */
  function updateReactiveSpectrum(preBins, postBins, peaks, track, bands, outputDb, scalePct, nowSec, dt, eqOpts, bypassed) {
    const lvl = readTrackLevel(track);
    const n = postBins.length;
    if (!lvl.active) {
      for (let i = 0; i < n; i++) {
        preBins[i] = -100;
        postBins[i] = -100;
        if (peaks) peaks[i] = -100;
      }
      return;
    }
    const baseDb = clamp(Math.max(lvl.rmsDb, lvl.pkDb - 6), -62, -3);
    const energy = clamp((baseDb + 68) / 62, 0.06, 1);
    for (let i = 0; i < n; i++) {
      const norm = i / (n - 1);
      const f = 20 * Math.pow(1000, norm);
      /* Natural musical spectral tilt (-3 dB/oct) + animated multi-harmonic motion */
      const tilt = -norm * 14;
      const wave =
        Math.sin(nowSec * 3.7 + i * 0.42) * 3.8 +
        Math.cos(nowSec * 6.3 - i * 0.27) * 2.5 +
        Math.sin(nowSec * 11.1 + i * 0.85) * 1.4;
      const body = Math.exp(-Math.pow((norm - 0.38) * 2.2, 2)) * 6;
      const preTarget = clamp(-68 + energy * 52 + tilt + body + wave * energy, -90, -2);
      const eqDb = (!bypassed && bands) ? clamp(sumEqDb(f, bands, outputDb, scalePct, eqOpts), -42, 24) : 0;
      const postTarget = clamp(preTarget + eqDb, -92, 0);
      const smoothPre = preTarget > preBins[i] ? Math.min(1, dt * 18) : Math.min(1, dt * 6);
      const smoothPost = postTarget > postBins[i] ? Math.min(1, dt * 22) : Math.min(1, dt * 10);
      preBins[i] = lerp(preBins[i], preTarget, smoothPre);
      postBins[i] = lerp(postBins[i], postTarget, smoothPost);
      if (peaks) {
        peaks[i] = postBins[i] >= peaks[i] ? postBins[i] : Math.max(postBins[i], peaks[i] - 14 * dt);
      }
    }
  }

  /* ── 7. Parametric EQ Renderer & Interactive Controller (Full 8-Band Pro) ── */
  function freqToSlider(f) {
    return Math.round(((Math.log10(clamp(f, 20, 20000)) - LOG_FMIN) / LOG_FSPAN) * 1000);
  }

  function sliderToFreq(s) {
    const f = clamp(20 * Math.pow(1000, clamp(Number(s) || 0, 0, 1000) / 1000), 20, 20000);
    return f >= 100 ? Math.round(f) : Math.round(f * 10) / 10;
  }

  function qToSlider(q) {
    return Math.round((Math.log(clamp(q, 0.3, 12) / 0.3) / Math.log(12 / 0.3)) * 1000);
  }

  function sliderToQ(s) {
    return Math.round(clamp(0.3 * Math.pow(12 / 0.3, clamp(Number(s) || 0, 0, 1000) / 1000), 0.3, 12) * 100) / 100;
  }

  function setupEqVisualizer(root, track, device, opts) {
    const expanded = !!(opts && opts.expanded);
    const eqState = extractEqBands(device);
    const preBins = new Float32Array(64).fill(-96);
    const bins = new Float32Array(64).fill(-96);
    const peaks = new Float32Array(64).fill(-96);
    const liveSmooth = new Float32Array(64).fill(-96);
    const livePeaks = new Float32Array(64).fill(-96);
    let lastSpec = bins;

    let hoverIdx = -1;
    let dragIdx = -1;
    let dragBeforeFreq = 0;
    let dragBeforeGain = 0;
    let pointerPos = { x: 0, y: 0 };

    function currentBands() {
      extractEqBands(device);
      return activeEqBands(eqState);
    }

    function selectedBand() {
      const bands = currentBands();
      const idx = clamp(eqState.selectedIdx, 0, Math.max(0, bands.length - 1));
      eqState.selectedIdx = idx;
      return bands[idx] || null;
    }

    function emitAudition() {
      const band = eqState.audition ? selectedBand() : null;
      const gp = eqState._eq8Ports || {};
      if (gp.soloPi >= 0) {
        const target = eqState.audition && band ? band.num : 0;
        editParamDiscrete(track, device, gp.soloPi, target, device.name + ' Band Solo', opts);
      }
      if (typeof HX.emit === 'function') {
        HX.emit('eq-audition', {
          trackId: track ? track.id : '',
          deviceId: device.id,
          active: !!eqState.audition,
          band,
        });
      }
      if (typeof HX.auditionEqBand === 'function') {
        HX.auditionEqBand(track, device, band);
      }
    }

    function captureSpectrumFreeze() {
      const src = (lastSpec && lastSpec.length > 2) ? lastSpec : bins;
      const pk = (src === bins) ? peaks : src;
      eqState.frozenBins = Float32Array.from(src);
      eqState.frozenPeaks = Float32Array.from(pk);
    }

    function notifyChange() {
      syncControls();
      if (opts && opts.onBandChange) opts.onBandChange();
      syncDeviceVisualizers(device, root);
      draw(typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now(), 1 / 60);
    }

    /* Compact controls (bottom rack card) vs Full Pro Toolbar (expanded pop-up window) */
    let typeBtn = null;
    let modeBtn = null;
    let scaleBtn = null;
    let modeSegBtns = null;
    let chSeg = null;
    let chSegBtns = null;
    let scaleSlider = null;
    let scaleValEl = null;
    let adaptQBtn = null;
    let auditionBtn = null;
    let osBtn = null;
    let specBtn = null;
    let freezeBtn = null;

    const legacyAce = isLegacyMonoAceEq(device);
    const gp = eqState._eq8Ports || eq8GlobalPorts(device);
    if (legacyAce) {
      eqState.mode = 'Stereo';
      eqState.editChannel = 'A';
      eqState.oversample = false;
      eqState.audition = false;
    }

    let header;
    if (!expanded) {
      typeBtn = el('button.sv-pill.sv-eq-type', {
        type: 'button',
        'data-info': 'Cycle filter shape for selected EQ band',
      }, 'Bell');
      modeBtn = el('button.sv-pill.sv-eq-mode', {
        type: 'button',
        disabled: legacyAce,
        'data-engine-backed': legacyAce ? 'false' : 'true',
        title: legacyAce ? LEGACY_EQ_TIP : 'Switch EQ channel mode (Stereo / L/R / M/S)',
        'data-info': legacyAce ? LEGACY_EQ_TIP : 'Switch EQ channel mode (Stereo / L/R / M/S)',
      }, eqState.mode);
      scaleBtn = el('button.sv-pill.sv-eq-scale', {
        type: 'button',
        'data-info': 'Scale EQ band gains (50% / 100% / 150% / 200%)',
      }, Math.round(eqState.scale) + '%');
      const expandBtn = el('button.sv-pill.sv-expand-btn', {
        type: 'button',
        'aria-label': 'Expand Parametric EQ',
        'data-info': 'Open full-window 8-band Parametric EQ editor',
        onclick: (e) => {
          e.stopPropagation();
          openExpandedEq(track, device, opts);
        },
      }, '↗');

      typeBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        const b = selectedBand();
        if (!b) return;
        const cur = EQ_TYPES.indexOf(b.type);
        const nextIdx = (cur + 1) % EQ_TYPES.length;
        b.type = EQ_TYPES[nextIdx];
        if (b.typePi >= 0) editParamDiscrete(track, device, b.typePi, nextIdx, device.name + ' Band ' + b.num + ' Type', opts);
        notifyChange();
      });
      modeBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        if (legacyAce) return;
        const cur = EQ_MODES.indexOf(eqState.mode);
        const nextIdx = (cur + 1) % EQ_MODES.length;
        eqState.mode = EQ_MODES[nextIdx];
        if (eqState.mode === 'Stereo') eqState.editChannel = 'A';
        if (gp.modePi >= 0) editParamDiscrete(track, device, gp.modePi, nextIdx, device.name + ' Channel Mode', opts);
        notifyChange();
      });
      scaleBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        const cur = EQ_SCALES.indexOf(Math.round(eqState.scale));
        eqState.scale = EQ_SCALES[(cur + 1) % EQ_SCALES.length];
        if (gp.scalePi >= 0) {
          const sp = device.params[gp.scalePi];
          const val = sp && sp.max <= 2.5 ? eqState.scale / 100 : eqState.scale;
          editParamDiscrete(track, device, gp.scalePi, val, device.name + ' Scale', opts);
        }
        notifyChange();
      });

      header = el('div.sv-bar', null,
        typeBtn,
        modeBtn,
        scaleBtn,
        el('span.sv-spacer'),
        expandBtn
      );
    } else {
      modeSegBtns = EQ_MODES.map((m, mi) => {
        const dis = legacyAce && m !== 'Stereo';
        return el('button.sv-seg-btn.sv-eq-mode-btn' + (eqState.mode === m ? '.on' : ''), {
          type: 'button',
          'data-mode': m,
          disabled: dis,
          'data-engine-backed': dis ? 'false' : 'true',
          title: dis ? LEGACY_EQ_TIP : ('Channel mode: ' + m),
          'aria-pressed': String(eqState.mode === m),
          onclick: (e) => {
            e.stopPropagation();
            if (dis) return;
            eqState.mode = m;
            if (m === 'Stereo') eqState.editChannel = 'A';
            else activeEqBands(eqState);
            if (gp.modePi >= 0) editParamDiscrete(track, device, gp.modePi, mi, device.name + ' Channel Mode', opts);
            notifyChange();
          },
        }, m);
      });
      const modeSeg = el('div.sv-seg.sv-eq-mode-seg', { 'aria-label': 'Channel processing mode' }, ...modeSegBtns);

      chSegBtns = ['A', 'B'].map((ch) => el('button.sv-seg-btn.sv-eq-ch-btn' + (eqState.editChannel === ch ? '.on' : ''), {
        type: 'button',
        'data-channel': ch,
        'aria-pressed': String(eqState.editChannel === ch),
        onclick: (e) => {
          e.stopPropagation();
          eqState.editChannel = ch;
          notifyChange();
        },
      }, ch === 'A' ? 'Edit L' : 'Edit R'));
      chSeg = el('div.sv-seg.sv-eq-ch-seg', { hidden: eqState.mode === 'Stereo' }, ...chSegBtns);

      scaleSlider = el('input.sv-slider.sv-eq-scale-slider', {
        type: 'range',
        min: '0',
        max: '200',
        step: '1',
        value: String(Math.round(eqState.scale)),
        'aria-label': 'EQ gain scale percent',
      });
      scaleSlider.value = String(Math.round(eqState.scale));
      scaleValEl = el('span.sv-tag.mono.sv-eq-scale-val', null, Math.round(eqState.scale) + '%');
      scaleSlider.addEventListener('input', () => {
        eqState.scale = clamp(Math.round(Number(scaleSlider.value) || 0), 0, 200);
        if (gp.scalePi >= 0) {
          const sp = device.params[gp.scalePi];
          const val = sp && sp.max <= 2.5 ? eqState.scale / 100 : eqState.scale;
          applyParamLive(track, device, gp.scalePi, val, opts);
        }
        notifyChange();
      });
      const scaleWrap = el('label.sv-eq-scale-wrap', { 'data-info': 'Scale all EQ band gains proportionally (0%–200%)' },
        el('span.sv-tag', null, 'Scale'),
        scaleSlider,
        scaleValEl
      );

      adaptQBtn = el('button.sv-pill.sv-eq-adaptq' + (eqState.adaptiveQ ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(!!eqState.adaptiveQ),
        'data-info': 'Adaptive Q: proportionally tighten Q as boost/cut magnitude increases',
        onclick: (e) => {
          e.stopPropagation();
          eqState.adaptiveQ = !eqState.adaptiveQ;
          if (gp.adaptQPi >= 0) editParamDiscrete(track, device, gp.adaptQPi, eqState.adaptiveQ ? 1 : 0, device.name + ' Adaptive Q', opts);
          notifyChange();
        },
      }, 'Adapt Q');

      auditionBtn = el('button.sv-pill.sv-eq-audition' + (eqState.audition ? '.on' : ''), {
        type: 'button',
        disabled: legacyAce,
        'data-engine-backed': legacyAce ? 'false' : 'true',
        title: legacyAce ? LEGACY_EQ_TIP : 'Solo / audition the selected EQ band passband',
        'aria-pressed': String(!!eqState.audition),
        'aria-label': 'Audition Solo Band',
        'data-info': legacyAce ? LEGACY_EQ_TIP : 'Solo / audition the selected EQ band passband',
        onclick: (e) => {
          e.stopPropagation();
          if (legacyAce) return;
          eqState.audition = !eqState.audition;
          emitAudition();
          notifyChange();
        },
      }, '🎧 Solo');

      osBtn = el('button.sv-pill.sv-eq-os' + (eqState.oversample ? '.on' : ''), {
        type: 'button',
        disabled: legacyAce,
        'data-engine-backed': legacyAce ? 'false' : 'true',
        title: legacyAce ? LEGACY_EQ_TIP : '2× Oversampling (96 kHz response eliminates high-frequency cramping)',
        'aria-pressed': String(!!eqState.oversample),
        'data-info': legacyAce ? LEGACY_EQ_TIP : '2× Oversampling (96 kHz response eliminates high-frequency cramping)',
        onclick: (e) => {
          e.stopPropagation();
          if (legacyAce) return;
          eqState.oversample = !eqState.oversample;
          if (gp.oversamplePi >= 0) editParamDiscrete(track, device, gp.oversamplePi, eqState.oversample ? 1 : 0, device.name + ' 2x OS', opts);
          notifyChange();
        },
      }, '2× OS');

      specBtn = el('button.sv-pill.sv-eq-spec' + (eqState.spectrumOn !== false ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(eqState.spectrumOn !== false),
        'data-info': 'Toggle real-time spectrum analyzer',
        onclick: (e) => {
          e.stopPropagation();
          eqState.spectrumOn = eqState.spectrumOn === false;
          notifyChange();
        },
      }, 'Spec');

      freezeBtn = el('button.sv-pill.sv-eq-freeze' + (eqState.spectrumFreeze ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(!!eqState.spectrumFreeze),
        'aria-label': 'Freeze Spectrum Peak Hold',
        'data-info': 'Freeze current spectrum peak-hold curve for visual comparison',
        onclick: (e) => {
          e.stopPropagation();
          eqState.spectrumFreeze = !eqState.spectrumFreeze;
          if (eqState.spectrumFreeze) {
            captureSpectrumFreeze();
          } else {
            eqState.frozenBins = null;
            eqState.frozenPeaks = null;
          }
          notifyChange();
        },
      }, '❄');

      header = el('div.sv-bar.sv-eq-pro-bar', null,
        modeSeg,
        chSeg,
        scaleWrap,
        adaptQBtn,
        auditionBtn,
        osBtn,
        el('span.sv-spacer'),
        specBtn,
        freezeBtn
      );
    }

    const hudEl = el('div.sv-hud', { hidden: true });
    const cv = el('canvas.sv-canvas.sv-eq-canvas', {
      'aria-label': device.name + ' Parametric EQ graph',
    });
    const stage = el('div.sv-stage', null, cv, hudEl);

    root.append(header, stage);

    function syncControls() {
      const b = selectedBand();
      if (!expanded) {
        if (b && typeBtn) {
          typeBtn.textContent = (b.num ? b.num + ':' : '') + (EQ_TYPE_LABELS[b.type] || 'Bell');
          typeBtn.style.setProperty('--sv-dot', b.color);
        }
        if (modeBtn) {
          modeBtn.textContent = eqState.mode === 'Stereo'
            ? 'Stereo'
            : (eqState.mode + '·' + eqChannelLabel(eqState));
        }
        if (scaleBtn) scaleBtn.textContent = Math.round(eqState.scale) + '%';
      } else {
        if (modeSegBtns) {
          modeSegBtns.forEach((btn) => {
            const on = btn.getAttribute('data-mode') === eqState.mode;
            btn.classList.toggle('on', on);
            btn.setAttribute('aria-pressed', String(on));
          });
        }
        if (chSeg && chSegBtns) {
          chSeg.hidden = eqState.mode === 'Stereo';
          chSegBtns[0].textContent = eqState.mode === 'M/S' ? 'Edit Mid' : 'Edit L';
          chSegBtns[1].textContent = eqState.mode === 'M/S' ? 'Edit Side' : 'Edit R';
          chSegBtns.forEach((btn) => {
            const on = btn.getAttribute('data-channel') === eqState.editChannel;
            btn.classList.toggle('on', on);
            btn.setAttribute('aria-pressed', String(on));
          });
        }
        if (scaleSlider) scaleSlider.value = String(Math.round(eqState.scale));
        if (scaleValEl) scaleValEl.textContent = Math.round(eqState.scale) + '%';
        if (adaptQBtn) {
          adaptQBtn.classList.toggle('on', !!eqState.adaptiveQ);
          adaptQBtn.setAttribute('aria-pressed', String(!!eqState.adaptiveQ));
        }
        if (auditionBtn) {
          auditionBtn.classList.toggle('on', !!eqState.audition);
          auditionBtn.setAttribute('aria-pressed', String(!!eqState.audition));
        }
        if (osBtn) {
          osBtn.classList.toggle('on', !!eqState.oversample);
          osBtn.setAttribute('aria-pressed', String(!!eqState.oversample));
        }
        if (specBtn) {
          const spOn = eqState.spectrumOn !== false;
          specBtn.classList.toggle('on', spOn);
          specBtn.setAttribute('aria-pressed', String(spOn));
        }
        if (freezeBtn) {
          freezeBtn.classList.toggle('on', !!eqState.spectrumFreeze);
          freezeBtn.setAttribute('aria-pressed', String(!!eqState.spectrumFreeze));
        }
      }
    }

    function canvasRect() {
      const r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : null;
      const w = (r && r.width) || stage.clientWidth || cv.clientWidth || (expanded ? 920 : 240);
      const h = (r && r.height) || stage.clientHeight || cv.clientHeight || (expanded ? 360 : 110);
      return { left: r ? r.left : 0, top: r ? r.top : 0, width: w, height: h };
    }

    function bandNodePos(b, w, h) {
      const x = freqToX(b.freq, w);
      const y = isCutType(b.type)
        ? dbToY(clamp((b.q - 0.71) * 2.2, -6, 12), h, 18)
        : dbToY(b.gain * (eqState.scale / 100), h, 18);
      return { x, y: clamp(y, 10, h - 10) };
    }

    function hitBand(px, py, w, h) {
      const bands = currentBands();
      const maxDist = expanded ? 18 : 14;
      let best = -1;
      let bestDist = maxDist;
      /* Prioritize enabled bands first so active nodes are never shadowed by inactive bands */
      for (let pass = 0; pass < 2; pass++) {
        for (let i = 0; i < bands.length; i++) {
          const b = bands[i];
          const isEnabled = b.enabled !== false;
          if ((pass === 0 && !isEnabled) || (pass === 1 && isEnabled)) continue;
          const pt = bandNodePos(b, w, h);
          const dist = Math.hypot(px - pt.x, py - pt.y);
          if (dist <= bestDist) {
            bestDist = dist;
            best = i;
          }
        }
        if (best >= 0) return best;
      }
      return best;
    }

    function updateHud(bandIdx) {
      const bands = currentBands();
      if (bandIdx < 0 || !bands[bandIdx]) {
        hudEl.hidden = true;
        return;
      }
      const b = bands[bandIdx];
      const gainStr = isCutType(b.type) ? (EQ_TYPE_LABELS[b.type] || b.type) : fmtDbSigned(b.gain);
      const effQ = effectiveBandQ(b, eqState.scale, eqState.adaptiveQ);
      const chPrefix = eqState.mode !== 'Stereo' ? (eqChannelLabel(eqState) + ' · ') : '';
      hudEl.textContent = chPrefix + 'Band ' + b.num + ' · ' + fmtFreqWithNote(b.freq) + ' · ' + gainStr + ' · Q ' + effQ.toFixed(2);
      hudEl.hidden = false;
    }

    function applyBandCoords(b, px, py, w, h, fine) {
      const nextFreq = clamp(xToFreq(px, w), 20, 20000);
      if (fine) {
        b.freq = clamp(lerp(b.freq, nextFreq, 0.25), 20, 20000);
      } else {
        b.freq = Math.round(nextFreq * 10) / 10;
      }
      if (b.freqPi >= 0) {
        b.freq = applyParamLive(track, device, b.freqPi, b.freq, opts) ?? b.freq;
      }
      if (!isCutType(b.type)) {
        const scale = Math.max(0.1, eqState.scale / 100);
        const rawGain = clamp(yToDb(py, h, 18) / scale, -18, 18);
        b.gain = fine ? clamp(lerp(b.gain, rawGain, 0.25), -18, 18) : Math.round(rawGain * 10) / 10;
        if (b.gainPi >= 0) {
          b.gain = applyParamLive(track, device, b.gainPi, b.gain, opts) ?? b.gain;
        }
      }
    }

    function onPointerDown(e) {
      if (e.button !== 0) return;
      const bands = currentBands();
      const r = canvasRect();
      const px = e.clientX - r.left;
      const py = e.clientY - r.top;
      pointerPos = { x: px, y: py };
      let idx = hitBand(px, py, r.width, r.height);
      if (idx < 0 && bands.length) {
        /* Select nearest enabled band in X for responsive click-drag */
        let nearest = -1, bestDx = Infinity;
        bands.forEach((b, i) => {
          if (b.enabled === false) return;
          const dx = Math.abs(freqToX(b.freq, r.width) - px);
          if (dx < bestDx) { bestDx = dx; nearest = i; }
        });
        if (nearest >= 0 && bestDx < (expanded ? 36 : 22)) idx = nearest;
      }
      if (idx < 0) return;

      e.preventDefault();
      e.stopPropagation();
      dragIdx = idx;
      HX.dragging = true;
      eqState.selectedIdx = idx;
      const b = bands[idx];
      if (b.enabled === false) {
        b.enabled = true;
        if (b.onPi >= 0) editParamDiscrete(track, device, b.onPi, 1, device.name + ' Band ' + b.num, opts);
      }
      dragBeforeFreq = b.freqPi >= 0 ? device.params[b.freqPi].v : b.freq;
      dragBeforeGain = b.gainPi >= 0 ? device.params[b.gainPi].v : b.gain;
      if (cv.setPointerCapture && e.pointerId != null) {
        try { cv.setPointerCapture(e.pointerId); } catch (err) {}
      }
      applyBandCoords(b, px, py, r.width, r.height, e.shiftKey);
      if (eqState.audition) emitAudition();
      updateHud(idx);
      notifyChange();
    }

    function onPointerMove(e) {
      const bands = currentBands();
      const r = canvasRect();
      const px = e.clientX - r.left;
      const py = e.clientY - r.top;
      pointerPos = { x: px, y: py };

      if (dragIdx >= 0) {
        const b = bands[dragIdx];
        if (!b) return;
        applyBandCoords(b, px, py, r.width, r.height, e.shiftKey);
        if (eqState.audition) emitAudition();
        updateHud(dragIdx);
        notifyChange();
        return;
      }

      const hit = hitBand(px, py, r.width, r.height);
      if (hit !== hoverIdx) {
        hoverIdx = hit;
        cv.style.cursor = hit >= 0 ? 'grab' : 'crosshair';
        updateHud(hit);
      }
    }

    function onPointerUp() {
      if (dragIdx < 0) return;
      const bands = currentBands();
      const b = bands[dragIdx];
      dragIdx = -1;
      HX.dragging = false;
      cv.style.cursor = hoverIdx >= 0 ? 'grab' : 'crosshair';
      if (b) {
        if (b.freqPi >= 0) {
          commitParamEdit(track, device, b.freqPi, dragBeforeFreq, b.freq,
            device.name + ' Band ' + b.num + ' Freq ' + fmtFreq(b.freq), opts);
        }
        if (b.gainPi >= 0) {
          commitParamEdit(track, device, b.gainPi, dragBeforeGain, b.gain,
            device.name + ' Band ' + b.num + ' Gain ' + fmtDbSigned(b.gain), opts);
        }
        notifyChange();
      }
    }

    function onWheel(e) {
      const bands = currentBands();
      const r = canvasRect();
      const px = e.clientX - r.left;
      const py = e.clientY - r.top;
      let idx = hitBand(px, py, r.width, r.height);
      if (idx < 0) idx = eqState.selectedIdx;
      const b = bands[idx];
      if (!b) return;
      e.preventDefault();
      e.stopPropagation();
      const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
      b.q = Math.round(clamp(b.q * factor, 0.3, 12.0) * 100) / 100;
      if (b.qPi >= 0) {
        const val = b.isBwParam
          ? clamp((2 / Math.LN2) * Math.asinh(1 / (2 * b.q)), 0.1, 4)
          : b.q;
        editParamDiscrete(track, device, b.qPi, val, device.name + ' Band ' + b.num + ' Q ' + b.q.toFixed(2), opts);
      }
      eqState.selectedIdx = idx;
      if (eqState.audition) emitAudition();
      updateHud(idx);
      notifyChange();
    }

    function onDblClick(e) {
      const bands = currentBands();
      const r = canvasRect();
      const px = e.clientX - r.left;
      const py = e.clientY - r.top;
      const idx = hitBand(px, py, r.width, r.height);
      if (idx >= 0) {
        const b = bands[idx];
        if (b.enabled === false) {
          b.enabled = true;
          if (b.onPi >= 0) editParamDiscrete(track, device, b.onPi, 1, device.name + ' Band ' + b.num, opts);
        } else if (isCutType(b.type)) {
          b.q = 0.71;
          if (b.freqPi >= 0 && device.params[b.freqPi].def !== undefined) {
            b.freq = editParamDiscrete(track, device, b.freqPi, device.params[b.freqPi].def,
              device.name + ' Band ' + b.num + ' reset', opts) ?? b.freq;
          }
        } else {
          b.gain = 0;
          if (b.gainPi >= 0) {
            editParamDiscrete(track, device, b.gainPi, 0,
              device.name + ' Band ' + b.num + ' reset 0 dB', opts);
          }
        }
        eqState.selectedIdx = idx;
        updateHud(idx);
        notifyChange();
      } else {
        /* Double-click empty area activates the first disabled band at clicked Freq/Gain */
        const offIdx = bands.findIndex((b) => b.enabled === false);
        if (offIdx >= 0) {
          const b = bands[offIdx];
          b.enabled = true;
          b.type = 'bell';
          b.freq = Math.round(clamp(xToFreq(px, r.width), 30, 18000));
          b.gain = Math.round(clamp(yToDb(py, r.height, 18), -15, 15) * 10) / 10;
          b.q = 1.4;
          if (b.onPi >= 0) editParamDiscrete(track, device, b.onPi, 1, device.name + ' Band ' + b.num, opts);
          if (b.freqPi >= 0) applyParamLive(track, device, b.freqPi, b.freq, opts);
          if (b.gainPi >= 0) applyParamLive(track, device, b.gainPi, b.gain, opts);
          eqState.selectedIdx = offIdx;
          updateHud(offIdx);
          notifyChange();
        }
      }
    }

    function onPointerLeave() {
      if (dragIdx < 0) {
        hoverIdx = -1;
        hudEl.hidden = true;
      }
    }

    cv.addEventListener('pointerdown', onPointerDown);
    cv.addEventListener('pointermove', onPointerMove);
    cv.addEventListener('pointerup', onPointerUp);
    cv.addEventListener('pointercancel', onPointerUp);
    cv.addEventListener('pointerleave', onPointerLeave);
    cv.addEventListener('wheel', onWheel, { passive: false });
    cv.addEventListener('dblclick', onDblClick);

    /* Crisp full-DPR redraw whenever the flex canvas container resizes */
    let resizeObs = null;
    if (typeof ResizeObserver === 'function') {
      try {
        let eqRoRaf = 0;
        resizeObs = new ResizeObserver(() => {
          if (eqRoRaf) return;
          if (typeof requestAnimationFrame === 'function') {
            eqRoRaf = requestAnimationFrame(() => {
              eqRoRaf = 0;
              if (cv.isConnected) {
                draw(typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now(), 1 / 60);
              }
            });
          } else if (cv.isConnected) {
            draw(typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now(), 1 / 60);
          }
        });
        resizeObs.observe(stage);
      } catch (e) {
        resizeObs = null;
      }
    }

    function draw(now, dt) {
      if (!cv.isConnected) return;
      const bands = currentBands();
      const altBands = inactiveEqBands(eqState);
      const w = Math.max(88, Math.round(stage.clientWidth || cv.clientWidth || (expanded ? 920 : 240)));
      const h = Math.max(38, Math.round(stage.clientHeight || cv.clientHeight || (expanded ? 360 : 110)));
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;

      const light = isLightTheme();
      const grid1 = cssVar('--grid1', light ? 'rgba(60,50,40,.07)' : 'rgba(255,245,230,.04)');
      const grid2 = cssVar('--grid2', light ? 'rgba(60,50,40,.14)' : 'rgba(255,245,230,.09)');
      const tx3 = cssVar('--tx3', light ? '#554d45' : '#928d7d');
      const isChB = eqState.mode !== 'Stereo' && eqState.editChannel === 'B';
      const baseAcc = device.on !== false ? cssVar('--acc', '#e0895d') : tx3;
      const acc = (device.on !== false && isChB) ? '#5cc8d8' : baseAcc;
      const altColor = isChB ? baseAcc : '#5cc8d8';
      const mono = cssVar('--mono', 'monospace');
      const outDb = eqOutputDb(device);
      const eqOpts = {
        adaptiveQ: !!eqState.adaptiveQ,
        sampleRate: eqState.oversample ? 96000 : 48000,
      };

      ctx.clearRect(0, 0, w, h);

      /* 1. Frequency & dB Grid */
      const freqs = expanded
        ? [30, 50, 100, 200, 300, 500, 1000, 2000, 3000, 5000, 10000, 16000]
        : [50, 100, 200, 500, 1000, 2000, 5000, 10000];
      ctx.lineWidth = 1;
      freqs.forEach((f) => {
        const x = Math.round(freqToX(f, w)) + 0.5;
        ctx.strokeStyle = (f === 100 || f === 1000 || f === 10000) ? grid2 : grid1;
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
      });
      const dbLines = expanded ? [-15, -12, -9, -6, -3, 0, 3, 6, 9, 12, 15] : [-12, -6, 0, 6, 12];
      dbLines.forEach((g) => {
        const y = Math.round(dbToY(g, h, 18)) + 0.5;
        ctx.strokeStyle = g === 0 ? grid2 : grid1;
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
      });

      /* 2. Real-time Post-EQ Spectrum Analyzer & Peak-Hold Reference (only while audio is actually playing) */
      const eqLvl = readTrackLevel(track);
      const isRealTrack = !!(track && track.real);
      const livePair = (eqLvl.playing || eqLvl.active) ? readLiveSpectrumPair(track, device) : null;
      const bypassed = device.on === false;
      const frameDt = clamp(dt || (1 / 60), 1 / 240, 0.1);
      let preData = null;
      let specData = null;
      let peakData = null;
      if (livePair && livePair.pre && livePair.pre.length > 2) {
        preData = livePair.pre;
        let rawSpec = null;
        if (bypassed) {
          rawSpec = livePair.pre;
        } else {
          /* Prefer engine's real post-EQ FFT tap when it differs from pre; otherwise shape real pre FFT with EQ curve */
          const rawPost = livePair.post;
          let postDiffers = false;
          if (rawPost && rawPost.length === livePair.pre.length) {
            for (let i = 0; i < rawPost.length; i++) {
              if (Math.abs((rawPost[i] || -96) - (livePair.pre[i] || -96)) > 0.35) { postDiffers = true; break; }
            }
          }
          if (postDiffers) {
            rawSpec = rawPost;
          } else {
            const ln = livePair.pre.length;
            rawSpec = new Float32Array(ln);
            for (let i = 0; i < ln; i++) {
              const f = 20 * Math.pow(1000, i / (ln - 1));
              const raw = Number.isFinite(livePair.pre[i]) ? livePair.pre[i] : -96;
              const eqDb = clamp(sumEqDb(f, bands, outDb, eqState.scale, eqOpts), -42, 24);
              rawSpec[i] = clamp(raw + eqDb, -96, 0);
            }
          }
        }
        /* Smooth real FFT bins (fast attack, musical release) so transients and quiet tails stay fluid */
        const ln = liveSmooth.length;
        const srcLen = rawSpec.length;
        const atk = Math.min(1, frameDt * 28);
        const rel = 38 * frameDt;
        const pkFall = 18 * frameDt;
        for (let i = 0; i < ln; i++) {
          const si = srcLen === ln ? i : Math.min(srcLen - 1, Math.round((i / (ln - 1)) * (srcLen - 1)));
          const target = Number.isFinite(rawSpec[si]) ? clamp(rawSpec[si], -96, 0) : -96;
          if (target >= liveSmooth[i]) liveSmooth[i] = lerp(liveSmooth[i], target, atk);
          else liveSmooth[i] = Math.max(target, liveSmooth[i] - rel);
          if (liveSmooth[i] >= livePeaks[i]) livePeaks[i] = liveSmooth[i];
          else livePeaks[i] = Math.max(liveSmooth[i], livePeaks[i] - pkFall);
        }
        specData = liveSmooth;
        peakData = livePeaks;
      } else if (isRealTrack) {
        /* Never synthesize fake full-range sine curves on a real engine track: cleanly decay the real FFT bins */
        const decay = (eqLvl.playing ? 42 : 96) * frameDt;
        const pkFall = (eqLvl.playing ? 22 : 96) * frameDt;
        for (let i = 0; i < liveSmooth.length; i++) {
          liveSmooth[i] = Math.max(-96, liveSmooth[i] - decay);
          livePeaks[i] = Math.max(-96, livePeaks[i] - pkFall);
        }
        preData = liveSmooth;
        specData = liveSmooth;
        peakData = livePeaks;
      } else {
        updateReactiveSpectrum(preBins, bins, peaks, track, bands, outDb, eqState.scale, (now || 0) * 0.001, frameDt, eqOpts, bypassed);
        preData = preBins;
        specData = bins;
        peakData = peaks;
      }
      lastSpec = specData;

      const hasVisibleSpec = !!(
        (isRealTrack ? (eqLvl.playing || eqLvl.active) : eqLvl.active)
        && specData && specData.length > 2
        && (hasSpectrumSignal(specData) || (peakData && hasSpectrumSignal(peakData)))
      );
      if (eqState.spectrumOn !== false && hasVisibleSpec) {
        const n = specData.length;
        /* Post-EQ effected spectrum fill & trace (only drawn when actual audio is playing) */
        const postCol = bypassed ? tx3 : (light ? '#1a84b8' : '#5cc8d8');
        ctx.beginPath();
        for (let i = 0; i < n; i++) {
          const sx = (i / (n - 1)) * w;
          const db = Number.isFinite(specData[i]) ? specData[i] : -96;
          const sy = h - clamp((db + 90) / 86, 0, 1) * (h * 0.92);
          i === 0 ? ctx.moveTo(sx, sy) : ctx.lineTo(sx, sy);
        }
        ctx.strokeStyle = postCol;
        ctx.globalAlpha = bypassed ? 0.35 : (light ? 0.62 : 0.58);
        ctx.lineWidth = 1.3;
        ctx.stroke();
        ctx.lineTo(w, h); ctx.lineTo(0, h); ctx.closePath();
        ctx.fillStyle = postCol;
        ctx.globalAlpha = bypassed ? 0.08 : (light ? 0.16 : 0.17);
        ctx.fill();
        ctx.globalAlpha = 1;

        if (peakData && peakData.length === n && hasSpectrumSignal(peakData)) {
          ctx.beginPath();
          for (let i = 0; i < n; i++) {
            const sx = (i / (n - 1)) * w;
            const pDb = Number.isFinite(peakData[i]) ? peakData[i] : -96;
            const sy = h - clamp((pDb + 90) / 86, 0, 1) * (h * 0.92);
            i === 0 ? ctx.moveTo(sx, sy) : ctx.lineTo(sx, sy);
          }
          ctx.strokeStyle = acc;
          ctx.globalAlpha = 0.28;
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.globalAlpha = 1;
        }
      }

      if (eqState.spectrumFreeze && eqState.frozenPeaks && eqState.frozenPeaks.length > 2) {
        const fz = eqState.frozenPeaks;
        const fn = fz.length;
        const ice = light ? '#1a84b8' : '#64d2ff';
        ctx.save();
        ctx.beginPath();
        for (let i = 0; i < fn; i++) {
          const sx = (i / (fn - 1)) * w;
          const db = Number.isFinite(fz[i]) ? fz[i] : -96;
          const sy = h - clamp((db + 90) / 86, 0, 1) * (h * 0.92);
          i === 0 ? ctx.moveTo(sx, sy) : ctx.lineTo(sx, sy);
        }
        ctx.strokeStyle = ice;
        ctx.globalAlpha = 0.85;
        ctx.lineWidth = 1.4;
        ctx.stroke();
        ctx.lineTo(w, h); ctx.lineTo(0, h); ctx.closePath();
        ctx.fillStyle = ice;
        ctx.globalAlpha = light ? 0.08 : 0.09;
        ctx.fill();
        ctx.restore();
      }

      /* 3. Audition (Solo Band) Luminous Vertical Passband Beam */
      const activeIdx = dragIdx >= 0 ? dragIdx : (hoverIdx >= 0 ? hoverIdx : eqState.selectedIdx);
      const activeBand = bands[activeIdx];
      if (eqState.audition) {
        const soloBand = bands[clamp(eqState.selectedIdx, 0, Math.max(0, bands.length - 1))];
        if (soloBand) {
          const effQ = effectiveBandQ(soloBand, eqState.scale, eqState.adaptiveQ);
          let fLo = soloBand.freq;
          let fHi = soloBand.freq;
          if (soloBand.type === 'lowcut' || soloBand.type === 'lowcut48') {
            fLo = soloBand.freq; fHi = 20000;
          } else if (soloBand.type === 'highcut' || soloBand.type === 'highcut48') {
            fLo = 20; fHi = soloBand.freq;
          } else if (soloBand.type === 'lowshelf') {
            fLo = 20; fHi = Math.min(20000, soloBand.freq * 1.4);
          } else if (soloBand.type === 'highshelf') {
            fLo = Math.max(20, soloBand.freq / 1.4); fHi = 20000;
          } else {
            const bwOct = (2 / Math.LN2) * Math.asinh(1 / (2 * Math.max(0.3, effQ)));
            fLo = Math.max(20, soloBand.freq * Math.pow(2, -bwOct * 0.5));
            fHi = Math.min(20000, soloBand.freq * Math.pow(2, bwOct * 0.5));
          }
          const xLo = freqToX(fLo, w);
          const xHi = freqToX(fHi, w);
          const xCtr = freqToX(soloBand.freq, w);
          ctx.save();
          ctx.fillStyle = soloBand.color;
          ctx.globalAlpha = light ? 0.16 : 0.18;
          ctx.fillRect(Math.min(xLo, xHi), 0, Math.max(6, Math.abs(xHi - xLo)), h);
          ctx.strokeStyle = soloBand.color;
          ctx.globalAlpha = 0.85;
          ctx.lineWidth = 1.6;
          ctx.beginPath();
          ctx.moveTo(xCtr, 0); ctx.lineTo(xCtr, h);
          ctx.stroke();
          ctx.restore();
        }
      }

      /* 4. Shaded Individual Active Band Response Fill */
      const zeroY = dbToY(0, h, 18);
      if (activeBand && activeBand.enabled !== false) {
        const steps = Math.min(w, expanded ? 280 : 120);
        const scale = eqState.scale / 100;
        const g = isCutType(activeBand.type) ? 0 : activeBand.gain * scale;
        const effQ = effectiveBandQ(activeBand, eqState.scale, eqState.adaptiveQ);
        ctx.beginPath();
        for (let i = 0; i <= steps; i++) {
          const x = (i / steps) * w;
          const f = xToFreq(x, w);
          const db = biquadDb(f, activeBand.type, activeBand.freq, g, effQ, eqOpts.sampleRate);
          const y = clamp(dbToY(db, h, 18), -4, h + 4);
          i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.lineTo(w, zeroY); ctx.lineTo(0, zeroY); ctx.closePath();
        ctx.fillStyle = activeBand.color;
        ctx.globalAlpha = light ? 0.18 : 0.16;
        ctx.fill();
        ctx.globalAlpha = 1;
      }

      /* 5. Inactive Channel Reference Curve (when in L/R or M/S mode) */
      if (altBands) {
        const altSteps = Math.min(w, expanded ? 240 : 120);
        ctx.save();
        ctx.beginPath();
        for (let i = 0; i <= altSteps; i++) {
          const x = (i / altSteps) * w;
          const f = xToFreq(x, w);
          const db = sumEqDb(f, altBands, outDb, eqState.scale, eqOpts);
          const y = clamp(dbToY(db, h, 18), -3, h + 3);
          i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.strokeStyle = altColor;
        ctx.globalAlpha = 0.4;
        ctx.setLineDash([4, 3]);
        ctx.lineWidth = expanded ? 1.5 : 1.1;
        ctx.stroke();
        ctx.restore();
      }

      /* 6. Combined Master EQ Curve with subtle glow */
      const steps = Math.min(w, expanded ? 320 : 140);
      ctx.beginPath();
      for (let i = 0; i <= steps; i++) {
        const x = (i / steps) * w;
        const f = xToFreq(x, w);
        const db = sumEqDb(f, bands, outDb, eqState.scale, eqOpts);
        const y = clamp(dbToY(db, h, 18), -3, h + 3);
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.save();
      ctx.strokeStyle = acc;
      ctx.lineWidth = expanded ? 2.3 : 1.75;
      ctx.shadowColor = acc;
      ctx.shadowBlur = device.on !== false ? (expanded ? 8 : 5) : 0;
      ctx.stroke();
      ctx.restore();

      ctx.lineTo(w, zeroY); ctx.lineTo(0, zeroY); ctx.closePath();
      ctx.fillStyle = acc;
      ctx.globalAlpha = light ? 0.13 : 0.14;
      ctx.fill();
      ctx.globalAlpha = 1;

      /* 7. Drag Crosshair */
      if (dragIdx >= 0 && bands[dragIdx]) {
        const pt = bandNodePos(bands[dragIdx], w, h);
        ctx.save();
        ctx.strokeStyle = bands[dragIdx].color;
        ctx.globalAlpha = 0.45;
        ctx.setLineDash([3, 3]);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(pt.x, 0); ctx.lineTo(pt.x, h);
        ctx.moveTo(0, pt.y); ctx.lineTo(w, pt.y);
        ctx.stroke();
        ctx.restore();
      }

      /* 7b. Live Output Stereo Level Meter Strip on Right Edge */
      const lvl = readTrackLevel(track);
      if (w >= 140) {
        const mw = expanded ? 12 : 8;
        const mx0 = w - mw - 3;
        const mh = h - 8;
        const my0 = 4;
        /* Real engine track.meter is already post-EQ; only simulate EQ gain offset on non-real demo tracks */
        const avgEqDb = (bypassed || isRealTrack) ? 0 : clamp((sumEqDb(120, bands, outDb, eqState.scale, eqOpts) + sumEqDb(1000, bands, outDb, eqState.scale, eqOpts) + sumEqDb(6000, bands, outDb, eqState.scale, eqOpts)) / 3, -18, 12);
        const lEff = lvl.active ? clamp(lvl.lDb + avgEqDb * 0.45, -70, 6) : -70;
        const rEff = lvl.active ? clamp(lvl.rDb + avgEqDb * 0.45, -70, 6) : -70;
        const barW = Math.max(2, Math.floor((mw - 2) / 2));
        ctx.save();
        ctx.fillStyle = light ? 'rgba(0,0,0,0.08)' : 'rgba(0,0,0,0.42)';
        ctx.fillRect(mx0 - 1, my0 - 1, mw + 2, mh + 2);
        [lEff, rEff].forEach((db, ch) => {
          const norm = typeof HX.meterPos === 'function' ? clamp(HX.meterPos(db), 0, 1) : clamp((db + 60) / 66, 0, 1);
          const bh = Math.round(norm * mh);
          if (bh > 0) {
            const bx = mx0 + ch * (barW + 2);
            const col = db > -0.5 ? '#e85d5d' : db > -9 ? '#e0a030' : '#4ec978';
            ctx.fillStyle = col;
            ctx.fillRect(bx, my0 + mh - bh, barW, bh);
          }
        });
        ctx.restore();
      }

      /* 8. Interactive Numbered Band Nodes (1–8) */
      const rBase = expanded ? 10 : 7.2;
      for (let i = 0; i < bands.length; i++) {
        const b = bands[i];
        const isOff = b.enabled === false;
        const pt = bandNodePos(b, w, h);
        const isSel = i === eqState.selectedIdx;
        const isHot = i === dragIdx || i === hoverIdx;
        const rad = isHot ? rBase + 1.5 : (isOff ? rBase - 1.2 : rBase);

        ctx.save();
        if (isOff && !isSel && !isHot) ctx.globalAlpha = expanded ? 0.45 : 0.34;
        else if (eqState.audition && !isSel) ctx.globalAlpha = 0.42;

        if (isHot || isSel) {
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, rad + 3.2, 0, Math.PI * 2);
          ctx.strokeStyle = b.color;
          ctx.globalAlpha = isHot ? 0.6 : 0.35;
          ctx.lineWidth = 1.6;
          ctx.stroke();
          ctx.globalAlpha = (isOff && !isSel && !isHot) ? 0.45 : 1;
        }

        ctx.beginPath();
        ctx.arc(pt.x, pt.y, rad, 0, Math.PI * 2);
        ctx.fillStyle = isOff ? cssVar('--bg3', '#2a2622') : (isSel || isHot ? b.color : cssVar('--bg1', '#1a1816'));
        ctx.fill();
        ctx.strokeStyle = b.color;
        ctx.lineWidth = isOff ? 1.2 : 1.7;
        ctx.stroke();

        ctx.fillStyle = (isSel || isHot) && !isOff ? '#12100e' : cssVar('--tx0', '#ede6da');
        ctx.font = '700 ' + (expanded ? 10 : 8.5) + 'px ' + mono;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(String(b.num), pt.x, pt.y + 0.5);
        ctx.restore();
      }

      /* 9. Axis Labels & Active DSP Status Tags */
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.fillStyle = tx3;
      ctx.font = '500 ' + (expanded ? 10 : 8.5) + 'px ' + mono;
      const lblFreqs = expanded
        ? [[30, '30'], [50, '50'], [100, '100'], [200, '200'], [500, '500'], [1000, '1k'], [2000, '2k'], [5000, '5k'], [10000, '10k'], [16000, '16k']]
        : [[100, '100'], [1000, '1k'], [10000, '10k']];
      lblFreqs.forEach(([f, txt]) => {
        const fx = freqToX(f, w);
        if (!expanded && fx > w - 36) {
          ctx.textAlign = 'right';
          ctx.fillText(txt, Math.min(fx - 3, w - 18), h - 4);
          ctx.textAlign = 'left';
        } else {
          ctx.fillText(txt, fx + 3, h - 4);
        }
      });
      ctx.fillText('+12', 3, dbToY(12, h, 18) - 2);
      ctx.fillText('-12', 3, dbToY(-12, h, 18) + 9);
      if (expanded) {
        ctx.fillText('+6', 3, dbToY(6, h, 18) - 2);
        ctx.fillText('0', 3, dbToY(0, h, 18) - 2);
        ctx.fillText('-6', 3, dbToY(-6, h, 18) + 9);
      }

      const tags = [];
      if (eqState.mode !== 'Stereo') tags.push(eqState.mode + ' · Edit ' + eqChannelLabel(eqState));
      if (eqState.adaptiveQ) tags.push('Adapt Q');
      if (eqState.oversample) tags.push('2× OS');
      if (eqState.spectrumFreeze) tags.push('❄ Frozen');
      if (eqState.audition) {
        const sb = selectedBand();
        tags.push('🎧 Solo B' + (sb ? sb.num : ''));
      }
      if (tags.length) {
        ctx.fillStyle = acc;
        ctx.globalAlpha = 0.9;
        ctx.font = '600 ' + (expanded ? 10.5 : 8.5) + 'px ' + mono;
        ctx.fillText(tags.join('  ·  '), expanded ? 28 : 24, expanded ? 14 : 11);
        ctx.globalAlpha = 1;
      }
    }

    syncControls();
    return {
      canvas: cv,
      draw,
      sync: () => {
        extractEqBands(device);
        syncControls();
        if (opts && opts.onBandChange) opts.onBandChange();
        draw(typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now(), 1 / 60);
      },
      cleanup: () => {
        if (dragIdx >= 0) {
          dragIdx = -1;
          HX.dragging = false;
        }
        if (resizeObs) {
          try { resizeObs.disconnect(); } catch (e) {}
          resizeObs = null;
        }
        cv.removeEventListener('pointerdown', onPointerDown);
        cv.removeEventListener('pointermove', onPointerMove);
        cv.removeEventListener('pointerup', onPointerUp);
        cv.removeEventListener('pointercancel', onPointerUp);
        cv.removeEventListener('pointerleave', onPointerLeave);
        cv.removeEventListener('wheel', onWheel);
        cv.removeEventListener('dblclick', onDblClick);
      },
    };
  }

  /* ── 8. Full-Window Expanded 8-Band Pro EQ Modal ── */
  let activeEqModal = null;

  function closeExpandedEq() {
    if (!activeEqModal) return;
    if (activeEqModal.destroy) activeEqModal.destroy();
    if (activeEqModal.onKey) document.removeEventListener('keydown', activeEqModal.onKey);
    if (activeEqModal.backdrop && activeEqModal.backdrop.remove) activeEqModal.backdrop.remove();
    activeEqModal = null;
  }

  function openExpandedEq(track, device, opts) {
    closeExpandedEq();
    if (typeof document === 'undefined' || !document.body) return null;

    const eqState = extractEqBands(device);
    const backdrop = el('div.sv-modal-backdrop', {
      role: 'dialog',
      'aria-modal': 'true',
      'aria-label': (device.name || 'Parametric EQ') + ' Expanded Editor',
    });
    const modal = el('div.sv-eq-modal');
    const titleEl = el('div.sv-modal-head', null,
      el('strong', null, (track ? track.name + ' · ' : '') + (device.name || 'Parametric EQ')),
      el('span.sv-modal-hint', null, 'Drag nodes: Freq/Gain · Wheel: Q · Shift: Fine · Dbl-click: Reset / Enable'),
      el('button.sv-modal-close', {
        type: 'button',
        'aria-label': 'Close expanded EQ',
        onclick: closeExpandedEq,
      }, '×')
    );

    const mountHost = el('div.sv-eq-modal-body');
    const bandStrip = el('div.sv-eq-band-strip');

    /* Precision Selected Band Inspector Controls */
    const badgeDot = el('span.sv-insp-dot');
    const badgeTxt = el('span.sv-insp-band-lbl', null, 'Band 1');
    const badge = el('div.sv-insp-badge', null, badgeDot, badgeTxt);

    const typeSel = el('select.sv-select.sv-eq-type-select', { 'aria-label': 'Band filter type' });
    EQ_TYPES.forEach((t) => {
      const opt = el('option', { value: t }, EQ_TYPE_FULL_LABELS[t] || EQ_TYPE_LABELS[t] || t);
      opt.value = t;
      typeSel.append(opt);
    });

    const freqSlider = el('input.sv-slider.sv-eq-freq-slider', {
      type: 'range', min: '0', max: '1000', step: '1', 'aria-label': 'Band frequency',
    });
    const freqReadout = el('span.sv-insp-val.mono.sv-eq-freq-val', null, '1.00 kHz · B5');

    const gainSlider = el('input.sv-slider.sv-eq-gain-slider', {
      type: 'range', min: '-18', max: '18', step: '0.1', 'aria-label': 'Band gain dB',
    });
    const gainReadout = el('span.sv-insp-val.mono.sv-eq-gain-val', null, '0.0 dB');

    const qSlider = el('input.sv-slider.sv-eq-q-slider', {
      type: 'range', min: '0', max: '1000', step: '1', 'aria-label': 'Band Q resonance',
    });
    const qReadout = el('span.sv-insp-val.mono.sv-eq-q-val', null, '0.71');

    const outSlider = el('input.sv-slider.sv-eq-out-slider', {
      type: 'range', min: '-18', max: '18', step: '0.1', 'aria-label': 'Output gain dB',
    });
    const outReadout = el('span.sv-insp-val.mono.sv-eq-out-val', null, '0.0 dB');

    const flatBtn = el('button.sv-pill.sv-modal-reset', {
      type: 'button',
      'data-info': 'Reset all band gains and output gain to 0.0 dB',
    }, 'Flat');

    const inspector = el('div.sv-eq-inspector', null,
      badge,
      el('label.sv-insp-ctrl.sv-insp-type', null,
        el('span.sv-insp-lbl', null, 'Type'),
        typeSel
      ),
      el('label.sv-insp-ctrl.sv-insp-freq', null,
        el('div.sv-insp-row', null, el('span.sv-insp-lbl', null, 'Freq'), freqReadout),
        freqSlider
      ),
      el('label.sv-insp-ctrl.sv-insp-gain', null,
        el('div.sv-insp-row', null, el('span.sv-insp-lbl', null, 'Gain'), gainReadout),
        gainSlider
      ),
      el('label.sv-insp-ctrl.sv-insp-q', null,
        el('div.sv-insp-row', null, el('span.sv-insp-lbl', null, 'Q'), qReadout),
        qSlider
      ),
      el('label.sv-insp-ctrl.sv-insp-out', null,
        el('div.sv-insp-row', null, el('span.sv-insp-lbl', null, 'Output'), outReadout),
        outSlider
      ),
      flatBtn
    );

    const bottomDock = el('div.sv-eq-bottom', null, bandStrip, inspector);

    function currentBand() {
      extractEqBands(device);
      const bands = activeEqBands(eqState);
      const idx = clamp(eqState.selectedIdx, 0, Math.max(0, bands.length - 1));
      eqState.selectedIdx = idx;
      return bands[idx] || null;
    }

    function syncAll() {
      if (mountedEq && mountedEq.sync) {
        mountedEq.sync();
      } else {
        renderBandStrip();
        syncInspector();
      }
      syncDeviceVisualizers(device, mountedEq ? mountedEq.el : null);
    }

    function syncInspector() {
      const b = currentBand();
      if (!b) return;
      const cut = isCutType(b.type);
      const effQ = effectiveBandQ(b, eqState.scale, eqState.adaptiveQ);
      const outDb = eqOutputDb(device);

      badgeDot.style.background = b.color;
      const chTag = eqState.mode !== 'Stereo' ? (' · ' + eqChannelLabel(eqState)) : '';
      badgeTxt.textContent = 'Band ' + b.num + chTag;

      typeSel.value = b.type;
      freqSlider.value = String(freqToSlider(b.freq));
      freqReadout.textContent = fmtFreqWithNote(b.freq);

      gainSlider.disabled = cut;
      gainSlider.value = String(cut ? 0 : b.gain);
      gainReadout.textContent = cut ? '—' : fmtDbSigned(b.gain);

      qSlider.value = String(qToSlider(b.q));
      qReadout.textContent = (eqState.adaptiveQ && !cut && Math.abs(effQ - b.q) > 0.02)
        ? (b.q.toFixed(2) + '→' + effQ.toFixed(2))
        : b.q.toFixed(2);

      outSlider.value = String(outDb);
      outReadout.textContent = fmtDbSigned(outDb);
    }

    function renderBandStrip() {
      extractEqBands(device);
      const bands = activeEqBands(eqState);
      while (bandStrip.firstChild) bandStrip.removeChild(bandStrip.firstChild);
      bands.forEach((b, i) => {
        const isSel = i === eqState.selectedIdx;
        const isOff = b.enabled === false;
        const card = el('div.sv-band-chip' + (isSel ? '.sel' : '') + (isOff ? '.off' : ''), {
          style: { '--sv-dot': b.color },
          'data-band-num': String(b.num),
          onclick: () => {
            eqState.selectedIdx = i;
            if (eqState.audition && typeof HX.emit === 'function') {
              HX.emit('eq-audition', { trackId: track ? track.id : '', deviceId: device.id, active: true, band: b });
            }
            syncAll();
          },
        },
          el('div.sv-band-chip-h', null,
            el('button.sv-band-dot' + (isOff ? '.off' : ''), {
              type: 'button',
              'aria-label': 'Toggle band ' + b.num,
              'aria-pressed': String(!isOff),
              onclick: (ev) => {
                ev.stopPropagation();
                b.enabled = !b.enabled;
                if (b.onPi >= 0) editParamDiscrete(track, device, b.onPi, b.enabled ? 1 : 0, device.name + ' Band ' + b.num, opts);
                syncAll();
              },
            }, String(b.num)),
            el('span.sv-band-type', null, EQ_TYPE_LABELS[b.type] || 'Bell')
          ),
          el('div.sv-band-vals.mono', null,
            el('span', null, fmtFreq(b.freq)),
            el('span', null, isCutType(b.type) ? ('Q ' + b.q.toFixed(1)) : fmtDbSigned(b.gain))
          )
        );
        bandStrip.append(card);
      });
    }

    /* Inspector Event Wiring (live updates via HX.live + undoable commits on release) */
    typeSel.addEventListener('change', () => {
      const b = currentBand();
      if (!b) return;
      const ti = EQ_TYPES.indexOf(typeSel.value);
      if (ti >= 0) {
        b.type = typeSel.value;
        if (b.typePi >= 0) editParamDiscrete(track, device, b.typePi, ti, device.name + ' Band ' + b.num + ' Type', opts);
        syncAll();
      }
    });

    let beforeFreq = null;
    freqSlider.addEventListener('pointerdown', () => {
      const b = currentBand();
      beforeFreq = b ? (b.freqPi >= 0 ? device.params[b.freqPi].v : b.freq) : null;
    });
    freqSlider.addEventListener('input', () => {
      const b = currentBand();
      if (!b) return;
      b.freq = sliderToFreq(freqSlider.value);
      if (b.freqPi >= 0) b.freq = applyParamLive(track, device, b.freqPi, b.freq, opts) ?? b.freq;
      syncAll();
    });
    freqSlider.addEventListener('change', () => {
      const b = currentBand();
      if (b && b.freqPi >= 0 && beforeFreq != null) {
        commitParamEdit(track, device, b.freqPi, beforeFreq, b.freq, device.name + ' Band ' + b.num + ' Freq ' + fmtFreq(b.freq), opts);
      }
      beforeFreq = null;
      syncAll();
    });

    let beforeGain = null;
    gainSlider.addEventListener('pointerdown', () => {
      const b = currentBand();
      beforeGain = b ? (b.gainPi >= 0 ? device.params[b.gainPi].v : b.gain) : null;
    });
    gainSlider.addEventListener('input', () => {
      const b = currentBand();
      if (!b || isCutType(b.type)) return;
      b.gain = Math.round(clamp(Number(gainSlider.value) || 0, -18, 18) * 10) / 10;
      if (b.gainPi >= 0) b.gain = applyParamLive(track, device, b.gainPi, b.gain, opts) ?? b.gain;
      syncAll();
    });
    gainSlider.addEventListener('change', () => {
      const b = currentBand();
      if (b && b.gainPi >= 0 && beforeGain != null) {
        commitParamEdit(track, device, b.gainPi, beforeGain, b.gain, device.name + ' Band ' + b.num + ' Gain ' + fmtDbSigned(b.gain), opts);
      }
      beforeGain = null;
      syncAll();
    });

    let beforeQ = null;
    qSlider.addEventListener('pointerdown', () => {
      const b = currentBand();
      beforeQ = b ? (b.qPi >= 0 ? device.params[b.qPi].v : b.q) : null;
    });
    qSlider.addEventListener('input', () => {
      const b = currentBand();
      if (!b) return;
      b.q = sliderToQ(qSlider.value);
      if (b.qPi >= 0) {
        const val = b.isBwParam ? clamp((2 / Math.LN2) * Math.asinh(1 / (2 * b.q)), 0.1, 4) : b.q;
        applyParamLive(track, device, b.qPi, val, opts);
      }
      syncAll();
    });
    qSlider.addEventListener('change', () => {
      const b = currentBand();
      if (b && b.qPi >= 0 && beforeQ != null) {
        const val = b.isBwParam ? clamp((2 / Math.LN2) * Math.asinh(1 / (2 * b.q)), 0.1, 4) : b.q;
        commitParamEdit(track, device, b.qPi, beforeQ, val, device.name + ' Band ' + b.num + ' Q ' + b.q.toFixed(2), opts);
      }
      beforeQ = null;
      syncAll();
    });

    let beforeOut = null;
    outSlider.addEventListener('pointerdown', () => {
      beforeOut = eqOutputDb(device);
    });
    outSlider.addEventListener('input', () => {
      const raw = Math.round(clamp(Number(outSlider.value) || 0, -18, 18) * 10) / 10;
      const pi = eqOutputParamIdx(device);
      if (pi >= 0) {
        eqState.outputDb = applyParamLive(track, device, pi, raw, opts) ?? raw;
      } else {
        eqState.outputDb = raw;
      }
      syncAll();
    });
    outSlider.addEventListener('change', () => {
      const pi = eqOutputParamIdx(device);
      if (pi >= 0 && beforeOut != null) {
        commitParamEdit(track, device, pi, beforeOut, device.params[pi].v, device.name + ' Output', opts);
      }
      beforeOut = null;
      syncAll();
    });

    flatBtn.addEventListener('click', () => {
      const bands = activeEqBands(eqState);
      bands.forEach((b) => {
        b.gain = 0;
        if (b.gainPi >= 0) editParamDiscrete(track, device, b.gainPi, 0, device.name + ' flat', opts);
      });
      eqState.outputDb = 0;
      const outPi = eqOutputParamIdx(device);
      if (outPi >= 0) editParamDiscrete(track, device, outPi, 0, device.name + ' flat', opts);
      syncAll();
    });

    modal.append(titleEl, mountHost, bottomDock);
    backdrop.append(modal);
    document.body.append(backdrop);

    const mountedEq = mount(mountHost, track, device, Object.assign({}, opts, {
      expanded: true,
      onBandChange: () => {
        renderBandStrip();
        syncInspector();
      },
    }));
    renderBandStrip();
    syncInspector();

    backdrop.addEventListener('pointerdown', (e) => {
      if (e.target === backdrop) closeExpandedEq();
    });
    const onKey = (e) => {
      if (e.key === 'Escape') closeExpandedEq();
    };
    document.addEventListener('keydown', onKey);

    activeEqModal = {
      backdrop,
      modal,
      destroy: () => { if (mountedEq && mountedEq.destroy) mountedEq.destroy(); },
      onKey,
    };
    return activeEqModal;
  }

  /* ── 9. Interactive Compressor / Dynamics Visualizer ── */
  function setupCompVisualizer(root, track, device, opts) {
    const isLimiter = String(device.kind || '').toLowerCase() === 'limiter' || /limiter/i.test(device.name || '');
    const isExpDefault = /exp|gate/i.test(device.name || '') || String(device.kind || '').toLowerCase() === 'gate' || /a-exp/i.test(device.uid || '');
    const compState = (device._svComp = device._svComp || {
      view: 'curve', /* 'curve' | 'activity' | 'gr' */
      detect: isExpDefault ? 'Exp' : 'Peak', /* 'Peak' | 'RMS' | 'Exp' */
      autoMakeup: false,
      sidechainOn: false,
    });

    const HIST_LEN = 72;
    const inHist = new Float32Array(HIST_LEN).fill(-60);
    const outHist = new Float32Array(HIST_LEN).fill(-60);
    const grHist = new Float32Array(HIST_LEN).fill(0);
    let histTimer = 0;
    let envInDb = -54;
    let envGrDb = 0;
    let peakGrDb = 0;
    let peakInDb = -60;
    let peakOutDb = -60;
    let dragThr = false;
    let dragBeforeThr = -18;

    const thrPi = findParamIdx(device, /^(Threshold|Thresh|Ceiling)$/i);
    const ratioPi = findParamIdx(device, /^Ratio$/i);
    const kneePi = findParamIdx(device, /^Knee$/i);
    const mkPi = findParamIdx(device, /^(Makeup|Make-?up|Gain)$/i);
    const ceilPi = findParamIdx(device, /^Ceiling$/i);

    /* a value the engine has not sent yet (missing, null or text) reads as the default, never NaN in the curve */
    const numAt = (pi, dflt) => {
      const p = pi >= 0 && device.params ? device.params[pi] : null;
      const v = p ? Number(p.v) : NaN;
      return Number.isFinite(v) ? v : dflt;
    };
    function readCompParams() {
      const thr = numAt(thrPi, isLimiter ? -1 : -18);
      const ratio = Math.max(1, numAt(ratioPi, isLimiter ? 40 : 3));
      const knee = Math.max(0, numAt(kneePi, isLimiter ? 0.5 : 4));
      const makeup = numAt(mkPi, 0);
      const ceiling = ceilPi >= 0 ? numAt(ceilPi, -1) : undefined;
      const isExpander = compState.detect === 'Exp';
      return {
        threshold: isLimiter && ceilPi >= 0 && mkPi >= 0 ? clamp(ceiling - makeup, -48, 0) : thr,
        ratio,
        knee,
        makeup: isLimiter ? 0 : makeup,
        ceiling,
        isLimiter,
        isExpander,
        autoMakeup: compState.autoMakeup,
      };
    }

    /* Mode selector header */
    const modeBtns = ['curve', 'activity', 'gr'].map((m) => {
      const lbl = m === 'curve' ? 'Curve' : m === 'activity' ? 'Activity' : 'GR';
      const b = el('button.sv-seg-btn' + (compState.view === m ? '.on' : ''), {
        type: 'button',
        'data-mode': m,
        'aria-pressed': String(compState.view === m),
        onclick: (e) => {
          e.stopPropagation();
          compState.view = m;
          syncControls();
          draw(performance.now ? performance.now() : Date.now(), 1 / 60);
        },
      }, lbl);
      return b;
    });
    const seg = el('div.sv-seg', null, ...modeBtns);

    const detBtn = el('button.sv-pill', {
      type: 'button',
      'data-info': 'Cycle detection mode: Peak / RMS / Expander',
      onclick: (e) => {
        e.stopPropagation();
        const modes = ['Peak', 'RMS', 'Exp'];
        compState.detect = modes[(modes.indexOf(compState.detect) + 1) % modes.length];
        syncControls();
      },
    }, compState.detect);

    const autoBtn = el('button.sv-pill' + (compState.autoMakeup ? '.on' : ''), {
      type: 'button',
      'aria-pressed': String(!!compState.autoMakeup),
      'data-info': 'Toggle automatic makeup gain compensation',
      onclick: (e) => {
        e.stopPropagation();
        compState.autoMakeup = !compState.autoMakeup;
        syncControls();
      },
    }, 'Auto');

    const scBtn = el('button.sv-pill' + (compState.sidechainOn ? '.on' : ''), {
      type: 'button',
      'aria-pressed': String(!!compState.sidechainOn),
      'data-info': 'Toggle external sidechain key monitoring / focus sidechain source',
      onclick: (e) => {
        e.stopPropagation();
        compState.sidechainOn = !compState.sidechainOn;
        if (root.closest) {
          const card = root.closest('.dev');
          const sel = card && card.querySelector && card.querySelector('.dev-sc-sel, .sc-src');
          if (sel && sel.focus) sel.focus();
        }
        syncControls();
      },
    }, 'SC');

    const hudEl = el('div.sv-hud', { hidden: true });
    const cv = el('canvas.sv-canvas.sv-comp-canvas', {
      'aria-label': device.name + ' Dynamics visualizer',
    });
    const stage = el('div.sv-stage', null, cv, hudEl);
    const bar = el('div.sv-bar', null, seg, el('span.sv-spacer'), detBtn, autoBtn, scBtn);
    root.append(bar, stage);

    function syncControls() {
      modeBtns.forEach((b) => {
        const on = b.getAttribute('data-mode') === compState.view;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', String(on));
      });
      detBtn.textContent = compState.detect;
      autoBtn.classList.toggle('on', !!compState.autoMakeup);
      autoBtn.setAttribute('aria-pressed', String(!!compState.autoMakeup));
      scBtn.classList.toggle('on', !!compState.sidechainOn);
      scBtn.setAttribute('aria-pressed', String(!!compState.sidechainOn));
    }

    function canvasRect() {
      const r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : null;
      const host = cv && cv.parentElement;
      return {
        left: r ? r.left : 0,
        top: r ? r.top : 0,
        width: (r && r.width) || (host && host.clientWidth) || cv.clientWidth || 240,
        height: (r && r.height) || (host && host.clientHeight) || cv.clientHeight || 110,
      };
    }

    function setThresholdFromPointer(px, py, w, h) {
      if (thrPi < 0) return;
      const p = device.params[thrPi];
      const nextThr = compState.view === 'curve'
        ? clamp(-60 + (px / Math.max(1, w)) * 60, p.min, p.max)
        : clamp(-(py / Math.max(1, h)) * 60, p.min, p.max);
      const applied = applyParamLive(track, device, thrPi, Math.round(nextThr * 10) / 10, opts);
      const cp = readCompParams();
      hudEl.textContent = (isLimiter ? 'Ceil ' : 'Thr ') + (applied ?? nextThr).toFixed(1) + ' dB · ' + cp.ratio.toFixed(1) + ':1';
      hudEl.hidden = false;
    }

    function onPointerDown(e) {
      if (e.button !== 0 || compState.view === 'gr' || thrPi < 0) return;
      const r = canvasRect();
      e.preventDefault();
      e.stopPropagation();
      dragThr = true;
      HX.dragging = true;
      dragBeforeThr = device.params[thrPi].v;
      if (cv.setPointerCapture && e.pointerId != null) {
        try { cv.setPointerCapture(e.pointerId); } catch (err) {}
      }
      setThresholdFromPointer(e.clientX - r.left, e.clientY - r.top, r.width, r.height);
      draw(performance.now ? performance.now() : Date.now(), 1 / 60);
    }

    function onPointerMove(e) {
      if (!dragThr) return;
      const r = canvasRect();
      setThresholdFromPointer(e.clientX - r.left, e.clientY - r.top, r.width, r.height);
      draw(performance.now ? performance.now() : Date.now(), 1 / 60);
    }

    function onPointerUp() {
      if (!dragThr) return;
      dragThr = false;
      HX.dragging = false;
      hudEl.hidden = true;
      if (thrPi >= 0) {
        commitParamEdit(track, device, thrPi, dragBeforeThr, device.params[thrPi].v,
          device.name + ' Threshold ' + numAt(thrPi, -18).toFixed(1) + ' dB', opts);
      }
    }

    cv.addEventListener('pointerdown', onPointerDown);
    cv.addEventListener('pointermove', onPointerMove);
    cv.addEventListener('pointerup', onPointerUp);
    cv.addEventListener('pointercancel', onPointerUp);

    function stepEnvelope(nowSec, dt, cp) {
      const blocks = readLiveDynamics(track, device);
      if (blocks && blocks.length) {
        const last = blocks[blocks.length - 1];
        envInDb = Number.isFinite(last.in_rms) ? last.in_rms : -60;
        envGrDb = Math.max(0, Math.abs(Number(last.gr) || 0));
      } else {
        const lvl = readTrackLevel(track);
        const rawTarget = lvl.active
          ? clamp((compState.detect === 'RMS' ? lvl.rmsDb : lvl.pkDb) + Math.sin(nowSec * 5.2) * 3.5 + Math.cos(nowSec * 11.4) * 2.0, -56, -1)
          : -60;
        const attRate = compState.detect === 'RMS' ? 7 : 18;
        const relRate = 5;
        envInDb = lerp(envInDb, rawTarget, Math.min(1, dt * (rawTarget > envInDb ? attRate : relRate)));
        const grOut = (device.outs || []).find((o) => /gain reduction/i.test(o.n || ''));
        const targetGr = grOut ? Math.max(0, Math.abs(grOut.v)) : compGainReductionDb(envInDb, cp);
        envGrDb = lerp(envGrDb, device.on !== false ? targetGr : 0, Math.min(1, dt * 14));
      }
      const outNow = compTransferDb(envInDb, cp);
      peakGrDb = envGrDb >= peakGrDb ? envGrDb : Math.max(envGrDb, peakGrDb - 8 * dt);
      peakInDb = envInDb >= peakInDb ? envInDb : Math.max(envInDb, peakInDb - 14 * dt);
      peakOutDb = outNow >= peakOutDb ? outNow : Math.max(outNow, peakOutDb - 14 * dt);

      histTimer += dt;
      if (histTimer >= 0.035) {
        histTimer = 0;
        inHist.copyWithin(0, 1);
        outHist.copyWithin(0, 1);
        grHist.copyWithin(0, 1);
        inHist[HIST_LEN - 1] = envInDb;
        outHist[HIST_LEN - 1] = outNow;
        grHist[HIST_LEN - 1] = envGrDb;
      }
      return { inDb: envInDb, outDb: outNow, grDb: envGrDb };
    }

    function draw(now, dt) {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;

      const cp = readCompParams();
      const env = stepEnvelope((now || 0) * 0.001, dt || 1 / 60, cp);
      const light = isLightTheme();
      const grid1 = cssVar('--grid1', light ? 'rgba(60,50,40,.08)' : 'rgba(255,245,230,.04)');
      const grid2 = cssVar('--grid2', light ? 'rgba(60,50,40,.14)' : 'rgba(255,245,230,.09)');
      const tx3 = cssVar('--tx3', light ? '#554d45' : '#928d7d');
      const tx0 = cssVar('--tx0', light ? '#1a1816' : '#ede6da');
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : tx3;
      const warn = cssVar('--warn', '#e0a030');
      const ok = cssVar('--ok', '#7cbf8e');
      const mono = cssVar('--mono', 'monospace');

      ctx.clearRect(0, 0, w, h);

      if (compState.view === 'curve') {
        const LO = -60;
        const barW = 10;
        const pw = w - barW - 6;
        const X = (db) => clamp((db - LO) / -LO, 0, 1) * pw;
        const Y = (db) => h - clamp((db - LO) / -LO, 0, 1) * h;

        /* Grid */
        ctx.strokeStyle = grid1;
        ctx.lineWidth = 1;
        for (let k = 1; k < 4; k++) {
          const gx = Math.round((k / 4) * pw) + 0.5;
          const gy = Math.round((k / 4) * h) + 0.5;
          ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, h); ctx.moveTo(0, gy); ctx.lineTo(pw, gy); ctx.stroke();
        }
        /* 1:1 diagonal reference */
        ctx.save();
        ctx.strokeStyle = tx3;
        ctx.globalAlpha = 0.45;
        ctx.setLineDash([3, 3]);
        ctx.beginPath(); ctx.moveTo(0, h); ctx.lineTo(pw, 0); ctx.stroke();
        ctx.restore();

        /* Transfer curve */
        ctx.beginPath();
        for (let x = 0; x <= pw; x += 2) {
          const inDb = LO + (x / pw) * -LO;
          const outDb = compTransferDb(inDb, cp);
          const y = clamp(Y(outDb), 1, h - 1);
          x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.strokeStyle = acc;
        ctx.lineWidth = 2;
        ctx.stroke();

        /* Threshold vertical guide & draggable handle */
        const tx = X(cp.threshold);
        const ty = Y(compTransferDb(cp.threshold, cp));
        ctx.save();
        ctx.strokeStyle = acc;
        ctx.globalAlpha = 0.35;
        ctx.setLineDash([2, 2]);
        ctx.beginPath(); ctx.moveTo(tx, 0); ctx.lineTo(tx, h); ctx.stroke();
        ctx.restore();

        ctx.beginPath();
        ctx.arc(tx, ty, dragThr ? 6.5 : 5, 0, Math.PI * 2);
        ctx.fillStyle = dragThr ? acc : cssVar('--bg1', '#1a1816');
        ctx.fill();
        ctx.strokeStyle = acc;
        ctx.lineWidth = 1.8;
        ctx.stroke();

        /* Live input operating point bouncing along curve */
        if (env.inDb > -58) {
          const ox = X(env.inDb);
          const oy = Y(env.outDb);
          const refY = Y(env.inDb);
          if (env.grDb > 0.2) {
            ctx.strokeStyle = warn;
            ctx.lineWidth = 1.5;
            ctx.beginPath(); ctx.moveTo(ox, refY); ctx.lineTo(ox, oy); ctx.stroke();
          }
          ctx.beginPath();
          ctx.arc(ox, oy, 3.8, 0, Math.PI * 2);
          ctx.fillStyle = env.grDb > 0.3 ? warn : ok;
          ctx.fill();
        }

        /* Side mini top-down GR bar */
        const bx = pw + 4;
        ctx.fillStyle = cssVar('--bg0', '#121110');
        ctx.fillRect(bx, 2, barW, h - 4);
        ctx.strokeStyle = grid2;
        ctx.strokeRect(bx + 0.5, 2.5, barW - 1, h - 5);
        const grFrac = clamp(env.grDb / 24, 0, 1);
        if (grFrac > 0.005) {
          ctx.fillStyle = warn;
          ctx.fillRect(bx + 1, 3, barW - 2, grFrac * (h - 6));
        }

        ctx.fillStyle = tx3;
        ctx.font = '600 9px ' + mono;
        ctx.fillText((isLimiter ? 'CEIL ' : 'THR ') + cp.threshold.toFixed(1) + ' dB · ' + cp.ratio.toFixed(1) + ':1', 5, 11);
        if (env.grDb > 0.05) {
          ctx.fillStyle = warn;
          ctx.fillText('GR -' + env.grDb.toFixed(1) + ' dB', 5, 22);
        }
      } else if (compState.view === 'activity') {
        const dbToYAct = (db) => h - clamp((db + 60) / 60, 0, 1) * (h - 6) - 3;

        /* Grid */
        ctx.strokeStyle = grid1;
        ctx.lineWidth = 1;
        [-12, -24, -36, -48].forEach((db) => {
          const y = Math.round(dbToYAct(db)) + 0.5;
          ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
        });

        /* Scrolling audio input envelope (filled grey/slate waveform) */
        ctx.beginPath();
        ctx.moveTo(0, h);
        for (let i = 0; i < HIST_LEN; i++) {
          const x = (i / (HIST_LEN - 1)) * w;
          ctx.lineTo(x, dbToYAct(inHist[i]));
        }
        ctx.lineTo(w, h);
        ctx.closePath();
        ctx.fillStyle = tx3;
        ctx.globalAlpha = light ? 0.24 : 0.22;
        ctx.fill();
        ctx.globalAlpha = 0.7;
        ctx.strokeStyle = tx3;
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.globalAlpha = 1;

        /* Threshold horizontal dashed line */
        const thrY = dbToYAct(cp.threshold);
        ctx.save();
        ctx.strokeStyle = acc;
        ctx.globalAlpha = 0.7;
        ctx.setLineDash([4, 3]);
        ctx.beginPath(); ctx.moveTo(0, thrY); ctx.lineTo(w, thrY); ctx.stroke();
        ctx.restore();

        /* Glowing amber/orange Gain Reduction trace dipping from top */
        ctx.beginPath();
        ctx.moveTo(0, 0);
        for (let i = 0; i < HIST_LEN; i++) {
          const x = (i / (HIST_LEN - 1)) * w;
          const gy = clamp(grHist[i] / 24, 0, 1) * (h * 0.72);
          ctx.lineTo(x, gy);
        }
        ctx.lineTo(w, 0);
        ctx.closePath();
        ctx.fillStyle = warn;
        ctx.globalAlpha = 0.24;
        ctx.fill();
        ctx.globalAlpha = 1;

        ctx.beginPath();
        for (let i = 0; i < HIST_LEN; i++) {
          const x = (i / (HIST_LEN - 1)) * w;
          const gy = clamp(grHist[i] / 24, 0, 1) * (h * 0.72);
          i === 0 ? ctx.moveTo(x, gy) : ctx.lineTo(x, gy);
        }
        ctx.strokeStyle = warn;
        ctx.lineWidth = 1.8;
        ctx.stroke();

        ctx.fillStyle = tx3;
        ctx.font = '600 9px ' + mono;
        ctx.fillText('ACTIVITY · THR ' + cp.threshold.toFixed(1) + ' dB', 5, h - 5);
        ctx.fillStyle = warn;
        ctx.textAlign = 'right';
        ctx.fillText('-' + env.grDb.toFixed(1) + ' dB GR', w - 5, 11);
        ctx.textAlign = 'left';
      } else {
        /* GR Meters View: IN, OUT, and top-down GR (0 to -24 dB) */
        const topPad = h < 64 ? 11 : 16;
        const botPad = h < 64 ? 11 : 16;
        const meterTop = topPad;
        const meterH = Math.max(12, h - topPad - botPad);
        const gapX = w < 110 ? 6 : 12;
        const colW = Math.max(14, Math.min(44, (w - gapX * 4) / 3));
        const startX = (w - (colW * 3 + gapX * 2)) / 2;
        const labelFont = (h < 64 ? '700 7.5px ' : '700 8.5px ') + mono;
        const valFont = (h < 64 ? '600 7.5px ' : '600 8.5px ') + mono;

        const drawMeter = (idx, title, frac, pkFrac, color, topDown, valText) => {
          const mx = startX + idx * (colW + gapX);
          ctx.fillStyle = tx3;
          ctx.font = labelFont;
          ctx.textAlign = 'center';
          ctx.fillText(title, mx + colW / 2, topPad - 3);

          ctx.fillStyle = cssVar('--m-bg', '#0b0a09');
          ctx.fillRect(mx, meterTop, colW, meterH);
          ctx.strokeStyle = grid2;
          ctx.strokeRect(mx + 0.5, meterTop + 0.5, colW - 1, meterH - 1);

          const fillH = clamp(frac, 0, 1) * (meterH - 2);
          ctx.fillStyle = color;
          if (topDown) {
            ctx.fillRect(mx + 1, meterTop + 1, colW - 2, fillH);
            const pkY = meterTop + 1 + clamp(pkFrac, 0, 1) * (meterH - 3);
            ctx.fillStyle = tx0;
            ctx.fillRect(mx + 1, pkY, colW - 2, 1.5);
          } else {
            ctx.fillRect(mx + 1, meterTop + meterH - 1 - fillH, colW - 2, fillH);
            const pkY = meterTop + meterH - 2 - clamp(pkFrac, 0, 1) * (meterH - 3);
            ctx.fillStyle = tx0;
            ctx.fillRect(mx + 1, pkY, colW - 2, 1.5);
          }

          ctx.fillStyle = topDown ? warn : tx0;
          ctx.font = valFont;
          ctx.fillText(valText, mx + colW / 2, h - 2);
        };

        drawMeter(0, 'IN', (env.inDb + 60) / 60, (peakInDb + 60) / 60, ok, false, env.inDb <= -59 ? '-∞' : env.inDb.toFixed(1));
        drawMeter(1, 'GR', env.grDb / 24, peakGrDb / 24, warn, true, '-' + env.grDb.toFixed(1));
        drawMeter(2, 'OUT', (env.outDb + 60) / 60, (peakOutDb + 60) / 60, acc, false, env.outDb <= -59 ? '-∞' : env.outDb.toFixed(1));
        ctx.textAlign = 'left';
      }
    }

    syncControls();
    return {
      canvas: cv,
      draw,
      sync: () => {
        syncControls();
        draw(performance.now ? performance.now() : Date.now(), 1 / 60);
      },
      cleanup: () => {
        if (dragThr) {
          dragThr = false;
          HX.dragging = false;
        }
        cv.removeEventListener('pointerdown', onPointerDown);
        cv.removeEventListener('pointermove', onPointerMove);
        cv.removeEventListener('pointerup', onPointerUp);
        cv.removeEventListener('pointercancel', onPointerUp);
      },
    };
  }

  /* ── 10. Auto Filter Visualizer ── */
  function setupFilterVisualizer(root, track, device, opts) {
    const fState = (device._svFilter = device._svFilter || {
      type: 'highcut',
      slope24: true,
      cutoff: paramVal(device, /^(Cutoff|Freq|Frequency)$/i, 1800),
      res: paramVal(device, /^(Resonance|Res|Q)$/i, 2.2),
    });

    const cutPi = findParamIdx(device, /^(Cutoff|Freq|Frequency)$/i);
    const resPi = findParamIdx(device, /^(Resonance|Res|Q)$/i);
    const lfoRatePi = findParamIdx(device, /^(LFO\s*Rate|Rate)$/i);
    const lfoAmtPi = findParamIdx(device, /^(LFO\s*Amount|LFO\s*Depth|Depth|Amount)$/i);
    let dragging = false;
    let beforeCut = 0, beforeRes = 0;

    const typeBtn = el('button.sv-pill', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        fState.type = FILTER_TYPES[(FILTER_TYPES.indexOf(fState.type) + 1) % FILTER_TYPES.length];
        syncControls();
      },
    }, FILTER_LABELS[fState.type] || 'LP');

    const slopeBtn = el('button.sv-pill', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        fState.slope24 = !fState.slope24;
        syncControls();
      },
    }, fState.slope24 ? '24 dB' : '12 dB');

    const hudEl = el('div.sv-hud', { hidden: true });
    const cv = el('canvas.sv-canvas.sv-filter-canvas', { 'aria-label': device.name + ' Filter curve' });
    root.append(el('div.sv-bar', null, typeBtn, slopeBtn, el('span.sv-spacer')), el('div.sv-stage', null, cv, hudEl));

    function syncControls() {
      typeBtn.textContent = FILTER_LABELS[fState.type] || 'LP';
      slopeBtn.textContent = fState.slope24 ? '24 dB' : '12 dB';
      if (cutPi >= 0) fState.cutoff = device.params[cutPi].v;
      if (resPi >= 0) fState.res = device.params[resPi].v;
    }

    function updateFromPointer(e) {
      const r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : { left: 0, top: 0, width: 240, height: 110 };
      const w = r.width || 240, h = r.height || 110;
      const px = clamp(e.clientX - r.left, 0, w);
      const py = clamp(e.clientY - r.top, 0, h);
      const freq = Math.round(clamp(xToFreq(px, w), 25, 19500));
      const resNorm = 1 - py / h;
      const q = Math.round((0.5 + resNorm * 11.5) * 100) / 100;
      fState.cutoff = freq;
      fState.res = q;
      if (cutPi >= 0) applyParamLive(track, device, cutPi, freq, opts);
      if (resPi >= 0) {
        const rp = device.params[resPi];
        const mapped = rp.max > 20 ? resNorm * (rp.max - rp.min) + rp.min : q;
        applyParamLive(track, device, resPi, mapped, opts);
      }
      hudEl.textContent = fmtFreq(freq) + ' · Q ' + q.toFixed(2);
      hudEl.hidden = false;
    }

    const onDown = (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      dragging = true;
      HX.dragging = true;
      beforeCut = cutPi >= 0 ? device.params[cutPi].v : fState.cutoff;
      beforeRes = resPi >= 0 ? device.params[resPi].v : fState.res;
      if (cv.setPointerCapture && e.pointerId != null) try { cv.setPointerCapture(e.pointerId); } catch (err) {}
      updateFromPointer(e);
    };
    const onMove = (e) => { if (dragging) updateFromPointer(e); };
    const onUp = () => {
      if (!dragging) return;
      dragging = false; HX.dragging = false; hudEl.hidden = true;
      if (cutPi >= 0) commitParamEdit(track, device, cutPi, beforeCut, device.params[cutPi].v, device.name + ' Cutoff', opts);
      if (resPi >= 0) commitParamEdit(track, device, resPi, beforeRes, device.params[resPi].v, device.name + ' Resonance', opts);
    };
    cv.addEventListener('pointerdown', onDown);
    cv.addEventListener('pointermove', onMove);
    cv.addEventListener('pointerup', onUp);
    cv.addEventListener('pointercancel', onUp);

    function draw(now) {
      if (!cv.isConnected) return;
      syncControls();
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;

      const grid1 = cssVar('--grid1', 'rgba(255,245,230,.04)');
      const grid2 = cssVar('--grid2', 'rgba(255,245,230,.09)');
      const tx3 = cssVar('--tx3', '#928d7d');
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : tx3;
      const ai = cssVar('--ai', '#aa9ee0');
      const mono = cssVar('--mono', 'monospace');

      ctx.clearRect(0, 0, w, h);
      [100, 1000, 10000].forEach((f) => {
        const x = Math.round(freqToX(f, w)) + 0.5;
        ctx.strokeStyle = grid1; ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
      });
      const zeroY = dbToY(0, h, 24);
      ctx.strokeStyle = grid2; ctx.beginPath(); ctx.moveTo(0, zeroY); ctx.lineTo(w, zeroY); ctx.stroke();

      /* LFO modulation halo */
      const lfoRate = lfoRatePi >= 0 ? Math.max(0.1, device.params[lfoRatePi].v) : 1.2;
      const lfoAmtRaw = lfoAmtPi >= 0 ? device.params[lfoAmtPi].v : 28;
      const lfoAmt = lfoAmtRaw > 1 ? lfoAmtRaw / 100 : lfoAmtRaw;
      const lfoPhase = Math.sin(((now || 0) * 0.001) * lfoRate * Math.PI * 2);
      const modFreq = clamp(fState.cutoff * Math.pow(2, lfoPhase * lfoAmt * 1.6), 25, 19500);
      const q = resPi >= 0 && device.params[resPi].max > 20
        ? 0.5 + ((fState.res - device.params[resPi].min) / Math.max(1, device.params[resPi].max - device.params[resPi].min)) * 11.5
        : clamp(fState.res, 0.5, 12);

      const passes = fState.slope24 ? 2 : 1;
      /* Live Post-Filter reactive spectrum (only when audio is playing) */
      const fLvl = readTrackLevel(track);
      const fEnergy = fLvl.active ? clamp((fLvl.rmsDb + 62) / 56, 0.08, 1) : 0;
      const ft = (now || 0) * 0.003;
      const fBypass = device.on === false;
      if (fEnergy > 0.01) {
        ctx.beginPath();
        for (let x = 0; x <= w; x += 4) {
          const u = x / w;
          const f = xToFreq(x, w);
          const preDb = -66 + (0.56 - u * 0.24 + 0.08 * Math.sin(ft * 2 + u * 11)) * fEnergy * 54;
          const fDb = fBypass ? 0 : clamp(biquadDb(f, fState.type, modFreq, 0, q) * passes, -42, 18);
          const postNorm = clamp((preDb + fDb + 84) / 80, 0.02, 0.94);
          const y = h - postNorm * h;
          x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.strokeStyle = '#5cc8d8'; ctx.globalAlpha = 0.55; ctx.lineWidth = 1.2; ctx.stroke();
        ctx.lineTo(w, h); ctx.lineTo(0, h); ctx.closePath();
        ctx.fillStyle = '#5cc8d8'; ctx.globalAlpha = 0.14; ctx.fill(); ctx.globalAlpha = 1;
      }

      ctx.beginPath();
      for (let x = 0; x <= w; x += 2) {
        const f = xToFreq(x, w);
        const db = biquadDb(f, fState.type, modFreq, 0, q) * passes;
        const y = clamp(dbToY(db, h, 24), 2, h - 2);
        x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.strokeStyle = acc; ctx.lineWidth = 2; ctx.stroke();
      ctx.lineTo(w, h); ctx.lineTo(0, h); ctx.closePath();
      ctx.fillStyle = acc; ctx.globalAlpha = 0.12; ctx.fill(); ctx.globalAlpha = 1;

      /* LFO Halo + XY Puck */
      const baseX = freqToX(fState.cutoff, w);
      const modX = freqToX(modFreq, w);
      const puckY = clamp(h * (1 - (q - 0.5) / 11.5), 10, h - 10);

      if (lfoAmt > 0.02) {
        ctx.beginPath();
        ctx.arc(modX, puckY, 10, 0, Math.PI * 2);
        ctx.strokeStyle = ai; ctx.globalAlpha = 0.55; ctx.lineWidth = 1.5; ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(baseX, puckY); ctx.lineTo(modX, puckY);
        ctx.strokeStyle = ai; ctx.globalAlpha = 0.7; ctx.lineWidth = 1.2; ctx.stroke();
        ctx.globalAlpha = 1;
      }

      ctx.beginPath();
      ctx.arc(baseX, puckY, dragging ? 7 : 5.5, 0, Math.PI * 2);
      ctx.fillStyle = dragging ? acc : cssVar('--bg1', '#1a1816');
      ctx.fill();
      ctx.strokeStyle = acc; ctx.lineWidth = 2; ctx.stroke();

      ctx.fillStyle = tx3; ctx.font = '600 9px ' + mono;
      ctx.fillText(fmtFreq(fState.cutoff) + ' · Q ' + q.toFixed(1), 5, 11);
    }

    syncControls();
    return {
      canvas: cv,
      draw,
      sync: () => {
        syncControls();
        draw(performance.now ? performance.now() : Date.now());
      },
      cleanup: () => {
        if (dragging) { dragging = false; HX.dragging = false; }
        cv.removeEventListener('pointerdown', onDown);
        cv.removeEventListener('pointermove', onMove);
        cv.removeEventListener('pointerup', onUp);
        cv.removeEventListener('pointercancel', onUp);
      },
    };
  }

  /* ── 11. Stereo Reverb Visualizer ── */
  function setupReverbVisualizer(root, track, device, opts) {
    const sizePi = findParamIdx(device, /^(Size|Room\s*Size|Room|Space)$/i);
    const decPi = findParamIdx(device, /^(Decay(\s*Time)?|Time|RT60)$/i);
    const prePi = findParamIdx(device, /^(Pre-?delay|Pre)$/i);
    const dampRatioPi = findParamIdx(device, /^(Damp\w*|HF\s*Damp|High\s*Damping\s*Ratio|Tone)$/i);
    const dampFreqPi = findParamIdx(device, /^High\s*Damping\s*Freq$/i);
    const mixPi = findParamIdx(device, /^(Mix|Wet|Dry\/?Wet|Blend)$/i);
    let dragging = false, beforeDec = 0, beforeSize = 0;

    const infoPill = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-reverb-canvas', { 'aria-label': device.name + ' Reverb decay' });
    root.append(el('div.sv-bar', null, el('span.sv-tag', null, 'TAIL'), el('span.sv-spacer'), infoPill), el('div.sv-stage', null, cv));

    function updateFromPointer(e) {
      const r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : { left: 0, top: 0, width: 240, height: 110 };
      const nx = clamp((e.clientX - r.left) / Math.max(1, r.width), 0.04, 1);
      const ny = clamp(1 - (e.clientY - r.top) / Math.max(1, r.height), 0, 1);
      if (decPi >= 0) {
        const p = device.params[decPi];
        const v = (p.log && p.min > 0 && p.max > p.min) ? p.min * Math.pow(p.max / p.min, nx) : (p.min + nx * (p.max - p.min));
        applyParamLive(track, device, decPi, v, opts);
      }
      if (sizePi >= 0) {
        const p = device.params[sizePi];
        applyParamLive(track, device, sizePi, p.min + ny * (p.max - p.min), opts);
      }
    }
    const onDown = (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      dragging = true;
      HX.dragging = true;
      beforeDec = decPi >= 0 ? device.params[decPi].v : 2;
      beforeSize = sizePi >= 0 ? device.params[sizePi].v : 60;
      if (cv.setPointerCapture && e.pointerId != null) try { cv.setPointerCapture(e.pointerId); } catch (err) {}
      updateFromPointer(e);
    };
    const onMove = (e) => { if (dragging) updateFromPointer(e); };
    const onUp = () => {
      if (!dragging) return;
      dragging = false;
      HX.dragging = false;
      if (decPi >= 0) commitParamEdit(track, device, decPi, beforeDec, device.params[decPi].v, device.name + ' Decay', opts);
      if (sizePi >= 0) commitParamEdit(track, device, sizePi, beforeSize, device.params[sizePi].v, device.name + ' Size', opts);
    };
    cv.addEventListener('pointerdown', onDown);
    cv.addEventListener('pointermove', onMove);
    cv.addEventListener('pointerup', onUp);
    cv.addEventListener('pointercancel', onUp);

    function normRevParam(pi, dflt) {
      if (pi < 0 || !device.params[pi]) return dflt;
      const p = device.params[pi];
      const lo = Number.isFinite(p.min) ? p.min : 0;
      const hi = Number.isFinite(p.max) ? p.max : 100;
      return hi > lo ? clamp((p.v - lo) / (hi - lo), 0, 1) : dflt;
    }

    function draw(now) {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;

      const size = clamp(normRevParam(sizePi, 0.64), 0.05, 1);
      const decay = Math.max(0.15, decPi >= 0 ? device.params[decPi].v : 2.4);
      const preMs = Math.max(0, prePi >= 0 ? device.params[prePi].v : 20);
      const damp = dampRatioPi >= 0
        ? normRevParam(dampRatioPi, 0.55)
        : (dampFreqPi >= 0 ? 1 - normRevParam(dampFreqPi, 0.45) : 0.55);
      const mix = clamp(normRevParam(mixPi, 0.5), 0.05, 1);
      infoPill.textContent = decay.toFixed(1) + 's · ' + Math.round(preMs) + 'ms · ' + Math.round(mix * 100) + '%';

      const grid1 = cssVar('--grid1', 'rgba(255,245,230,.04)');
      const tx3 = cssVar('--tx3', '#928d7d');
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : tx3;
      const ai = cssVar('--ai', '#aa9ee0');
      const lvl = readTrackLevel(track);
      const pulse = lvl.active ? 0.85 + 0.15 * Math.sin((now || 0) * 0.008) : 0.85;

      ctx.clearRect(0, 0, w, h);
      const baseY = h - 8;
      ctx.strokeStyle = grid1;
      for (let i = 1; i < 4; i++) {
        const gx = Math.round((i / 4) * w) + 0.5;
        ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, h); ctx.stroke();
      }

      /* Pre-delay gap */
      const preX = clamp((preMs / 200) * (w * 0.24), 4, w * 0.26);
      ctx.fillStyle = acc;
      ctx.globalAlpha = 0.08;
      ctx.fillRect(0, 0, preX, baseY);
      ctx.globalAlpha = 1;

      /* Early reflections spikes */
      const erSpan = w * (0.14 + size * 0.14);
      const erOffsets = [0.08, 0.21, 0.34, 0.51, 0.67, 0.82, 0.96];
      erOffsets.forEach((f, i) => {
        const ex = preX + f * erSpan;
        const amp = (0.85 - i * 0.08) * (0.45 + 0.55 * mix) * (h - 22) * pulse;
        ctx.strokeStyle = acc;
        ctx.lineWidth = 1.6;
        ctx.globalAlpha = 0.85;
        ctx.beginPath(); ctx.moveTo(ex, baseY); ctx.lineTo(ex, baseY - amp); ctx.stroke();
      });
      ctx.globalAlpha = 1;

      /* Exponential Decay Tail (Low/Mid energy) */
      const tailStart = preX + erSpan * 0.35;
      const spanSec = Math.max(4, decay * 1.35);
      ctx.beginPath();
      ctx.moveTo(tailStart, baseY);
      for (let x = tailStart; x <= w; x += 2) {
        const tSec = ((x - tailStart) / Math.max(1, w - tailStart)) * spanSec;
        const env = Math.exp((-tSec * 4.6) / decay) * (0.45 + 0.55 * size) * (0.4 + 0.6 * mix) * pulse;
        const shimmer = 0.9 + 0.1 * Math.sin(x * 0.35 + (now || 0) * 0.005);
        ctx.lineTo(x, baseY - env * shimmer * (h - 20));
      }
      ctx.lineTo(w, baseY);
      ctx.closePath();
      ctx.fillStyle = acc; ctx.globalAlpha = 0.22; ctx.fill();
      ctx.globalAlpha = 0.9; ctx.strokeStyle = acc; ctx.lineWidth = 1.6; ctx.stroke();
      ctx.globalAlpha = 1;

      /* High-frequency damping slope (faster decay when Damping is high) */
      const hfDecay = decay * (1 - damp * 0.72);
      ctx.beginPath();
      for (let x = tailStart; x <= w; x += 2) {
        const tSec = ((x - tailStart) / Math.max(1, w - tailStart)) * spanSec;
        const env = Math.exp((-tSec * 4.6) / Math.max(0.08, hfDecay)) * (0.38 + 0.5 * size) * (0.4 + 0.6 * mix);
        const y = baseY - env * (h - 24);
        x === tailStart ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.strokeStyle = ai;
      ctx.lineWidth = 1.3;
      ctx.setLineDash([3, 2]);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    return {
      canvas: cv,
      draw,
      sync: () => draw(performance.now ? performance.now() : Date.now()),
      cleanup: () => {
        if (dragging) { dragging = false; HX.dragging = false; }
        cv.removeEventListener('pointerdown', onDown);
        cv.removeEventListener('pointermove', onMove);
        cv.removeEventListener('pointerup', onUp);
        cv.removeEventListener('pointercancel', onUp);
      },
    };
  }

  /* ── 12. Sync / HypnoMix Delay Visualizer (Stereo L/R, Ping-Pong, Repitch/Fade/Jump, Freeze, Filter) ── */
  const DELAY_TIMING_MODES = ['Repitch', 'Fade', 'Jump'];
  function setupDelayVisualizer(root, track, device, opts) {
    const timePi = findParamIdx(device, /^(Time|Time\s*L|time_l_ms|Delay(\s*Time)?|Sync)$/i);
    const timeRPi = findParamIdx(device, /^(Time\s*R|time_r_ms|Right\s*Time)$/i);
    const fbPi = findParamIdx(device, /^(Feedback|FB|Regen)$/i);
    const spreadPi = findParamIdx(device, /^(Spread|Width)$/i);
    const pingPi = findParamIdx(device, /^(Ping[- ]?Pong|ping_pong)$/i);
    const modePi = findParamIdx(device, /^(Mode|Timing\s*Mode|Delay\s*Mode|mode)$/i);
    const freezePi = findParamIdx(device, /^(Freeze|freeze)$/i);
    const filtFreqPi = findParamIdx(device, /^(Filter\s*Freq|filter_freq)$/i);
    const lcPi = findParamIdx(device, /^(Low\s*Cut|HPF)$/i);
    const hcPi = findParamIdx(device, /^(High\s*Cut|LPF)$/i);
    const dState = (device._svDelay = device._svDelay || {
      pingPong: pingPi >= 0 ? Number(device.params[pingPi].v) > 0.5 : true,
      timingMode: modePi >= 0 ? clamp(Math.round(Number(device.params[modePi].v) || 0), 0, 2) : 0,
      freeze: freezePi >= 0 ? Number(device.params[freezePi].v) > 0.5 : false,
    });
    let dragging = false, beforeT = 0, beforeFb = 0;

    const modeBtn = el('button.sv-pill' + (dState.pingPong ? '.on' : ''), {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        dState.pingPong = !dState.pingPong;
        modeBtn.textContent = dState.pingPong ? 'Ping-Pong' : 'Stereo';
        modeBtn.classList.toggle('on', dState.pingPong);
        if (pingPi >= 0) editParamDiscrete(track, device, pingPi, dState.pingPong ? 1 : 0, device.name + ' Ping-Pong', opts);
      },
    }, dState.pingPong ? 'Ping-Pong' : 'Stereo');

    const timingBtn = modePi >= 0 ? el('button.sv-pill', {
      type: 'button',
      'data-info': 'Delay time modulation behavior: Repitch, Fade, or Jump',
      onclick: (e) => {
        e.stopPropagation();
        dState.timingMode = (dState.timingMode + 1) % DELAY_TIMING_MODES.length;
        timingBtn.textContent = DELAY_TIMING_MODES[dState.timingMode];
        editParamDiscrete(track, device, modePi, dState.timingMode, device.name + ' Mode', opts);
      },
    }, DELAY_TIMING_MODES[dState.timingMode]) : null;

    const freezeBtn = freezePi >= 0 ? el('button.sv-pill' + (dState.freeze ? '.on' : ''), {
      type: 'button',
      'aria-pressed': String(!!dState.freeze),
      'data-info': 'Freeze delay buffer infinitely',
      onclick: (e) => {
        e.stopPropagation();
        dState.freeze = !dState.freeze;
        freezeBtn.classList.toggle('on', dState.freeze);
        freezeBtn.setAttribute('aria-pressed', String(dState.freeze));
        editParamDiscrete(track, device, freezePi, dState.freeze ? 1 : 0, device.name + ' Freeze', opts);
      },
    }, 'Freeze') : null;

    const infoPill = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-delay-canvas', { 'aria-label': device.name + ' Delay taps' });
    root.append(el('div.sv-bar', null, modeBtn, timingBtn, freezeBtn, el('span.sv-spacer'), infoPill), el('div.sv-stage', null, cv));

    function updateFromPointer(e) {
      const r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : { left: 0, top: 0, width: 240, height: 110 };
      const nx = clamp((e.clientX - r.left) / Math.max(1, r.width), 0.05, 1);
      const ny = clamp(1 - (e.clientY - r.top) / Math.max(1, r.height), 0, 1);
      if (timePi >= 0) {
        const p = device.params[timePi];
        const useLog = (p.log || (p.max > 1000 && !/beat/i.test(p.unit || ''))) && p.min > 0 && p.max > p.min;
        const v = useLog ? p.min * Math.pow(p.max / p.min, nx) : (p.min + nx * (p.max - p.min));
        applyParamLive(track, device, timePi, v, opts);
      }
      if (fbPi >= 0) {
        const p = device.params[fbPi];
        applyParamLive(track, device, fbPi, p.min + ny * (p.max - p.min), opts);
      }
    }
    const onDown = (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      dragging = true;
      HX.dragging = true;
      beforeT = timePi >= 0 ? device.params[timePi].v : 0.5;
      beforeFb = fbPi >= 0 ? device.params[fbPi].v : 30;
      if (cv.setPointerCapture && e.pointerId != null) try { cv.setPointerCapture(e.pointerId); } catch (err) {}
      updateFromPointer(e);
    };
    const onMove = (e) => { if (dragging) updateFromPointer(e); };
    const onUp = () => {
      if (!dragging) return;
      dragging = false;
      HX.dragging = false;
      if (timePi >= 0) commitParamEdit(track, device, timePi, beforeT, device.params[timePi].v, device.name + ' Time', opts);
      if (fbPi >= 0) commitParamEdit(track, device, fbPi, beforeFb, device.params[fbPi].v, device.name + ' Feedback', opts);
    };
    cv.addEventListener('pointerdown', onDown);
    cv.addEventListener('pointermove', onMove);
    cv.addEventListener('pointerup', onUp);
    cv.addEventListener('pointercancel', onUp);

    function draw(now) {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;

      if (pingPi >= 0) {
        dState.pingPong = Number(device.params[pingPi].v) > 0.5;
        modeBtn.textContent = dState.pingPong ? 'Ping-Pong' : 'Stereo';
        modeBtn.classList.toggle('on', dState.pingPong);
      }
      if (modePi >= 0 && timingBtn) {
        dState.timingMode = clamp(Math.round(Number(device.params[modePi].v) || 0), 0, 2);
        timingBtn.textContent = DELAY_TIMING_MODES[dState.timingMode];
      }
      if (freezePi >= 0 && freezeBtn) {
        dState.freeze = Number(device.params[freezePi].v) > 0.5;
        freezeBtn.classList.toggle('on', dState.freeze);
        freezeBtn.setAttribute('aria-pressed', String(dState.freeze));
      }

      const tParam = timePi >= 0 ? device.params[timePi] : null;
      const tRParam = timeRPi >= 0 ? device.params[timeRPi] : null;
      const rawTime = tParam ? tParam.v : 0.5;
      const rawTimeR = tRParam ? tRParam.v : rawTime;
      const isMs = tParam && (/ms/i.test(tParam.unit || '') || (Number.isFinite(tParam.max) && tParam.max > 20));
      const timeNorm = isMs ? clamp(rawTime / 1000, 0.06, 1) : clamp(rawTime / 2, 0.06, 1);
      const timeNormR = isMs ? clamp(rawTimeR / 1000, 0.06, 1) : clamp(rawTimeR / 2, 0.06, 1);
      const fbParam = fbPi >= 0 ? device.params[fbPi] : null;
      const fb = dState.freeze ? 0.96 : clamp(fbParam ? (Number.isFinite(fbParam.max) && fbParam.max <= 1.05 ? fbParam.v : fbParam.v / (fbParam.max || 100)) : 0.32, 0, 0.95);
      const spread = clamp((spreadPi >= 0 ? device.params[spreadPi].v : 50) / 100, 0, 1);
      const filtCenter = filtFreqPi >= 0 ? clamp(device.params[filtFreqPi].v, 40, 18000) : 0;
      const lc = lcPi >= 0 ? device.params[lcPi].v : (filtCenter > 0 ? clamp(filtCenter * 0.35, 30, 6000) : 180);
      const hc = hcPi >= 0 ? device.params[hcPi].v : (filtCenter > 0 ? clamp(filtCenter * 2.4, 240, 19500) : 6800);

      const tLabel = isMs
        ? (tRParam && Math.abs(rawTimeR - rawTime) >= 1 ? Math.round(rawTime) + '/' + Math.round(rawTimeR) + 'ms' : Math.round(rawTime) + 'ms')
        : rawTime.toFixed(2) + 'b';
      infoPill.textContent = tLabel + ' · ' + (dState.freeze ? 'FREEZE' : ('FB ' + Math.round(fb * 100) + '%'));

      const grid1 = cssVar('--grid1', 'rgba(255,245,230,.04)');
      const grid2 = cssVar('--grid2', 'rgba(255,245,230,.09)');
      const tx3 = cssVar('--tx3', '#928d7d');
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : tx3;
      const rCol = '#5cc8d8';
      const mono = cssVar('--mono', 'monospace');

      ctx.clearRect(0, 0, w, h);

      /* Filter passband window & curve indicator along top */
      const fBarH = 12;
      const lcX = freqToX(lc, w);
      const hcX = freqToX(hc, w);
      ctx.fillStyle = acc;
      ctx.globalAlpha = 0.14;
      ctx.fillRect(lcX, 2, Math.max(6, hcX - lcX), fBarH);
      ctx.globalAlpha = 0.7;
      ctx.strokeStyle = acc;
      ctx.lineWidth = 1;
      ctx.strokeRect(lcX + 0.5, 2.5, Math.max(6, hcX - lcX), fBarH - 1);
      if (filtCenter > 0) {
        const fcX = freqToX(filtCenter, w);
        ctx.beginPath();
        ctx.moveTo(Math.max(2, lcX - 10), fBarH + 2);
        ctx.quadraticCurveTo(fcX, 2, Math.min(w - 2, hcX + 10), fBarH + 2);
        ctx.strokeStyle = rCol;
        ctx.lineWidth = 1.2;
        ctx.stroke();
      }
      ctx.globalAlpha = 1;

      const midY = Math.round((h + fBarH) * 0.5) + 0.5;
      ctx.strokeStyle = grid2;
      ctx.beginPath(); ctx.moveTo(0, midY); ctx.lineTo(w, midY); ctx.stroke();

      /* Beat grid */
      ctx.strokeStyle = grid1;
      for (let b = 1; b <= 4; b++) {
        const bx = Math.round((b / 4) * w) + 0.5;
        ctx.beginPath(); ctx.moveTo(bx, fBarH + 4); ctx.lineTo(bx, h); ctx.stroke();
      }

      /* Dry impulse at x = 12 */
      const dryX = 12;
      const maxAmp = (h - fBarH - 18) * 0.48;
      ctx.fillStyle = tx3;
      ctx.fillRect(dryX - 2, midY - maxAmp * 0.9, 4, maxAmp * 1.8);

      /* Decaying L/R rhythmic taps (with independent L/R spacing when Time R differs) */
      const stepPxL = clamp(timeNorm * (w * 0.34), 14, w * 0.42);
      const stepPxR = clamp(timeNormR * (w * 0.34), 14, w * 0.42);
      const lvl = readTrackLevel(track);
      const pulse = lvl.active ? 0.92 + 0.08 * Math.sin((now || 0) * 0.01) : 1;
      let amp = 0.92 * pulse;
      for (let k = 1; k <= 12; k++) {
        const txL = dryX + k * stepPxL;
        const txR = dryX + k * stepPxR;
        if (Math.min(txL, txR) > w - 6 || amp < 0.04) break;
        const barH = amp * maxAmp;
        const isLeft = !dState.pingPong || k % 2 === 1;
        const isRight = !dState.pingPong || k % 2 === 0;
        if (isLeft && txL <= w - 4) {
          ctx.fillStyle = dState.freeze ? '#5cc8d8' : acc;
          ctx.globalAlpha = 0.45 + 0.55 * amp;
          ctx.fillRect(txL - 2.5, midY - barH, 5, barH);
        }
        if (isRight) {
          const rx = dState.pingPong ? txL : (tRParam ? txR : txL + spread * 5);
          if (rx <= w - 4) {
            ctx.fillStyle = rCol;
            ctx.globalAlpha = 0.45 + 0.55 * amp;
            ctx.fillRect(rx - 2.5, midY + 1, 5, barH);
          }
        }
        amp *= dState.freeze ? 0.97 : Math.max(0.18, fb);
      }
      ctx.globalAlpha = 1;
      ctx.fillStyle = tx3; ctx.font = '600 8.5px ' + mono;
      ctx.fillText('L', 3, midY - 4);
      ctx.fillText('R', 3, midY + 11);
      if (dState.freeze) {
        ctx.fillStyle = rCol;
        ctx.fillText('FROZEN · ' + DELAY_TIMING_MODES[dState.timingMode], w - 98, h - 4);
      }
    }

    return {
      canvas: cv,
      draw,
      sync: () => draw(performance.now ? performance.now() : Date.now()),
      cleanup: () => {
        if (dragging) { dragging = false; HX.dragging = false; }
        cv.removeEventListener('pointerdown', onDown);
        cv.removeEventListener('pointermove', onMove);
        cv.removeEventListener('pointerup', onUp);
        cv.removeEventListener('pointercancel', onUp);
      },
    };
  }

  /* ── 13. Saturator / Waveshaper Visualizer ── */
  const HX_CURVE_MODE_MAP = ['soft', 'analog', 'hard'];
  function setupSaturatorVisualizer(root, track, device, opts) {
    const drivePi = findParamIdx(device, /^(Drive|Amount|Gain)$/i);
    const biasPi = findParamIdx(device, /^(Bias|Color|Warmth|Crunch)$/i);
    const mixPi = findParamIdx(device, /^(Mix|Wet)$/i);
    const outPi = findParamIdx(device, /^(Output|Out|Level)$/i);
    const curvePi = findParamIdx(device, /^(Curve|Mode|Type|Shape)$/i);
    const horizPi = mixPi >= 0 ? mixPi : outPi;
    const sState = (device._svSat = device._svSat || { mode: 'analog' });
    let dragging = false, beforeDrive = 0, beforeHoriz = 0;

    function syncCurveMode() {
      if (curvePi >= 0 && device.params && device.params[curvePi]) {
        const cp = device.params[curvePi];
        const v = Number(cp.v);
        if (Number.isFinite(v)) {
          const idx = clamp(Math.round(v), 0, HX_CURVE_MODE_MAP.length - 1);
          sState.mode = HX_CURVE_MODE_MAP[idx] || 'analog';
        }
      }
      const mObj = SAT_MODES.find((m) => m.id === sState.mode) || SAT_MODES[0];
      modeBtn.textContent = mObj.label;
    }

    const modeBtn = el('button.sv-pill.on', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        if (curvePi >= 0 && device.params && device.params[curvePi]) {
          const cp = device.params[curvePi];
          const lo = Number.isFinite(cp.min) ? Math.round(cp.min) : 0;
          const hi = Number.isFinite(cp.max) ? Math.round(cp.max) : 2;
          const span = Math.max(1, hi - lo + 1);
          const curIdx = clamp(Math.round(Number.isFinite(cp.v) ? cp.v : lo) - lo, 0, span - 1);
          const nextVal = lo + ((curIdx + 1) % span);
          const modeIdx = clamp(nextVal - lo, 0, HX_CURVE_MODE_MAP.length - 1);
          sState.mode = HX_CURVE_MODE_MAP[modeIdx] || 'analog';
          modeBtn.textContent = (SAT_MODES.find((m) => m.id === sState.mode) || SAT_MODES[0]).label;
          editParamDiscrete(track, device, curvePi, nextVal, device.name + ' Curve', opts);
        } else {
          const cur = SAT_MODES.findIndex((m) => m.id === sState.mode);
          const next = SAT_MODES[(cur + 1) % SAT_MODES.length];
          sState.mode = next.id;
          modeBtn.textContent = next.label;
        }
      },
    }, (SAT_MODES.find((m) => m.id === sState.mode) || SAT_MODES[0]).label);

    const driveTag = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-sat-canvas', { 'aria-label': device.name + ' Waveshaper transfer curve' });
    root.append(el('div.sv-bar', null, modeBtn, el('span.sv-spacer'), driveTag), el('div.sv-stage', null, cv));

    function updateFromPointer(e) {
      const r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : { left: 0, top: 0, width: 240, height: 110 };
      const nx = clamp((e.clientX - r.left) / Math.max(1, r.width), 0, 1);
      const ny = clamp(1 - (e.clientY - r.top) / Math.max(1, r.height), 0, 1);
      if (drivePi >= 0 && device.params[drivePi]) {
        const p = device.params[drivePi];
        if (Number.isFinite(p.min) && Number.isFinite(p.max) && p.max > p.min) {
          applyParamLive(track, device, drivePi, p.min + ny * (p.max - p.min), opts);
        }
      }
      if (horizPi >= 0 && device.params[horizPi]) {
        const hp = device.params[horizPi];
        if (Number.isFinite(hp.min) && Number.isFinite(hp.max) && hp.max > hp.min) {
          applyParamLive(track, device, horizPi, hp.min + nx * (hp.max - hp.min), opts);
        }
      }
    }
    const onDown = (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      dragging = true;
      HX.dragging = true;
      beforeDrive = drivePi >= 0 && device.params[drivePi] ? device.params[drivePi].v : 3;
      beforeHoriz = horizPi >= 0 && device.params[horizPi] ? device.params[horizPi].v : 100;
      if (cv.setPointerCapture && e.pointerId != null) try { cv.setPointerCapture(e.pointerId); } catch (err) {}
      updateFromPointer(e);
    };
    const onMove = (e) => { if (dragging) updateFromPointer(e); };
    const onUp = () => {
      if (!dragging) return;
      dragging = false;
      HX.dragging = false;
      if (drivePi >= 0 && device.params[drivePi]) {
        commitParamEdit(track, device, drivePi, beforeDrive, device.params[drivePi].v, device.name + ' Drive', opts);
      }
      if (horizPi >= 0 && device.params[horizPi]) {
        commitParamEdit(track, device, horizPi, beforeHoriz, device.params[horizPi].v, device.name + ' ' + paramName(device.params[horizPi]), opts);
      }
    };
    cv.addEventListener('pointerdown', onDown);
    cv.addEventListener('pointermove', onMove);
    cv.addEventListener('pointerup', onUp);
    cv.addEventListener('pointercancel', onUp);

    function draw(now) {
      if (!cv.isConnected) return;
      syncCurveMode();
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;

      const dp = drivePi >= 0 ? device.params[drivePi] : null;
      const drive = (dp && Number.isFinite(dp.v)) ? dp.v : 4;
      const bp = biasPi >= 0 ? device.params[biasPi] : null;
      const bMin = bp && Number.isFinite(bp.min) ? bp.min : 0;
      const bMax = bp && Number.isFinite(bp.max) ? bp.max : 100;
      const bias = (bp && Number.isFinite(bp.v) && bMax > bMin) ? clamp((bp.v - bMin) / (bMax - bMin), -1, 1) : 0.15;
      const mp = mixPi >= 0 ? device.params[mixPi] : null;
      const mix = (mp && Number.isFinite(mp.v))
        ? ((Number.isFinite(mp.max) && mp.max <= 1.05 && (!Number.isFinite(mp.min) || mp.min >= 0))
          ? clamp(mp.v, 0, 1)
          : clamp(mp.v / Math.max(1, Number.isFinite(mp.max) ? mp.max : 100), 0, 1))
        : 1;
      driveTag.textContent = (drive >= 0 ? '+' : '') + drive.toFixed(1) + ' dB';

      const grid2 = cssVar('--grid2', 'rgba(255,245,230,.09)');
      const tx3 = cssVar('--tx3', '#928d7d');
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : tx3;
      const warn = cssVar('--warn', '#e0a030');

      ctx.clearRect(0, 0, w, h);
      const pad = h < 56 ? 5 : 10;
      const cx = Math.round(w / 2) + 0.5;
      const cy = Math.round(h / 2) + 0.5;
      ctx.strokeStyle = grid2;
      ctx.beginPath(); safeMoveTo(ctx, cx, 0); safeLineTo(ctx, cx, h); safeMoveTo(ctx, 0, cy); safeLineTo(ctx, w, cy); ctx.stroke();

      /* Linear 1:1 reference */
      ctx.save();
      ctx.strokeStyle = tx3; ctx.globalAlpha = 0.45; ctx.setLineDash([3, 3]);
      ctx.beginPath(); safeMoveTo(ctx, pad, h - pad); safeLineTo(ctx, w - pad, pad); ctx.stroke();
      ctx.restore();

      /* Live Post-Saturator reactive waveform scope (only when audio is playing) */
      const lvl = readTrackLevel(track);
      const amp = lvl.active ? clamp((lvl.rmsDb + 48) / 48, 0.12, 0.95) : 0;
      const stPh = (now || 0) * 0.008;
      const sBypass = device.on === false;
      if (amp > 0.01) {
        ctx.beginPath();
        for (let x = pad; x <= w - pad; x += 3) {
          const ph = ((x - pad) / Math.max(1, w - pad * 2)) * Math.PI * 4 + stPh;
          const raw = Math.sin(ph) * amp;
          const shaped = sBypass ? raw : waveshape(raw, sState.mode, drive, bias, mix);
          const y = h / 2 - shaped * (h / 2 - pad) * 0.82;
          x === pad ? safeMoveTo(ctx, x, y) : safeLineTo(ctx, x, y);
        }
        ctx.strokeStyle = '#5cc8d8'; ctx.globalAlpha = 0.55; ctx.lineWidth = 1.4; ctx.stroke(); ctx.globalAlpha = 1;
      }

      /* Waveshaper transfer curve */
      ctx.beginPath();
      for (let x = pad; x <= w - pad; x += 2) {
        const u = ((x - pad) / Math.max(1, w - pad * 2)) * 2 - 1;
        const yVal = waveshape(u, sState.mode, drive, bias, mix);
        const y = h / 2 - yVal * (h / 2 - pad);
        x === pad ? safeMoveTo(ctx, x, y) : safeLineTo(ctx, x, y);
      }
      ctx.strokeStyle = acc; ctx.lineWidth = 2; ctx.stroke();

      /* Live glowing operating point (only while audio is playing) */
      if (amp > 0.01) {
        const uOp = Math.sin((now || 0) * 0.009) * amp;
        const yOp = sBypass ? uOp : waveshape(uOp, sState.mode, drive, bias, mix);
        const px = pad + ((uOp + 1) / 2) * (w - pad * 2);
        const py = h / 2 - yOp * (h / 2 - pad);
        ctx.beginPath();
        safeArc(ctx, px, py, 4, 0, Math.PI * 2);
        ctx.fillStyle = warn;
        ctx.fill();
      }
    }

    syncCurveMode();
    return {
      canvas: cv,
      draw,
      sync: () => draw(performance.now ? performance.now() : Date.now()),
      cleanup: () => {
        if (dragging) { dragging = false; HX.dragging = false; }
        cv.removeEventListener('pointerdown', onDown);
        cv.removeEventListener('pointermove', onMove);
        cv.removeEventListener('pointerup', onUp);
        cv.removeEventListener('pointercancel', onUp);
      },
    };
  }

  /* ── 14. Modulation (Chorus / Phaser / Flanger / Tremolo / Vibrato) Visualizer ── */
  function setupModVisualizer(root, track, device, opts) {
    const ratePi = findParamIdx(device, /^(Rate|Freq|Speed|LFO)$/i);
    const depthPi = findParamIdx(device, /^(Depth|Amount|Width|Mod)$/i);
    const fbPi = findParamIdx(device, /^(Feedback|FB|Resonance)$/i);
    let dragging = false, beforeRate = 0, beforeDepth = 0;

    const infoPill = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-mod-canvas', { 'aria-label': device.name + ' Modulation LFO' });
    root.append(el('div.sv-bar', null, el('span.sv-tag', null, 'MOD'), el('span.sv-spacer'), infoPill), el('div.sv-stage', null, cv));

    function updateFromPointer(e) {
      const r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : { left: 0, top: 0, width: 240, height: 110 };
      const nx = clamp((e.clientX - r.left) / Math.max(1, r.width), 0, 1);
      const ny = clamp(1 - (e.clientY - r.top) / Math.max(1, r.height), 0, 1);
      if (ratePi >= 0) { const p = device.params[ratePi]; applyParamLive(track, device, ratePi, p.min + nx * (p.max - p.min), opts); }
      if (depthPi >= 0) { const p = device.params[depthPi]; applyParamLive(track, device, depthPi, p.min + ny * (p.max - p.min), opts); }
    }
    const onDown = (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation(); dragging = true; HX.dragging = true;
      beforeRate = ratePi >= 0 ? device.params[ratePi].v : 1;
      beforeDepth = depthPi >= 0 ? device.params[depthPi].v : 40;
      if (cv.setPointerCapture && e.pointerId != null) try { cv.setPointerCapture(e.pointerId); } catch (err) {}
      updateFromPointer(e);
    };
    const onMove = (e) => { if (dragging) updateFromPointer(e); };
    const onUp = () => {
      if (!dragging) return; dragging = false; HX.dragging = false;
      if (ratePi >= 0) commitParamEdit(track, device, ratePi, beforeRate, device.params[ratePi].v, device.name + ' Rate', opts);
      if (depthPi >= 0) commitParamEdit(track, device, depthPi, beforeDepth, device.params[depthPi].v, device.name + ' Depth', opts);
    };
    cv.addEventListener('pointerdown', onDown);
    cv.addEventListener('pointermove', onMove);
    cv.addEventListener('pointerup', onUp);
    cv.addEventListener('pointercancel', onUp);

    function draw(now) {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;

      const rate = Math.max(0.08, ratePi >= 0 ? device.params[ratePi].v : 0.9);
      const depth = clamp((depthPi >= 0 ? device.params[depthPi].v : 45) / 100, 0.05, 1);
      const fb = clamp((fbPi >= 0 ? device.params[fbPi].v : 30) / 100, 0, 0.95);
      infoPill.textContent = rate.toFixed(2) + ' Hz · ' + Math.round(depth * 100) + '%';

      const grid2 = cssVar('--grid2', 'rgba(255,245,230,.09)');
      const tx3 = cssVar('--tx3', '#928d7d');
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : tx3;
      const ai = cssVar('--ai', '#aa9ee0');
      const t = ((now || 0) * 0.001) * rate * Math.PI * 2;

      ctx.clearRect(0, 0, w, h);
      const midY = h * 0.5;
      ctx.strokeStyle = grid2;
      ctx.beginPath(); ctx.moveTo(0, midY); ctx.lineTo(w, midY); ctx.stroke();

      /* Sweeping comb/notch spectrum backdrop */
      ctx.beginPath();
      const notchShift = Math.sin(t) * depth * 1.8;
      for (let x = 0; x <= w; x += 2) {
        const u = (x / w) * 4.5 + notchShift;
        const comb = Math.abs(Math.cos(u * Math.PI)) * (0.45 + fb * 0.55);
        const y = h - 8 - comb * (h * 0.34);
        x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.strokeStyle = ai; ctx.globalAlpha = 0.55; ctx.lineWidth = 1.2; ctx.stroke();
      ctx.globalAlpha = 1;

      /* Dual-LFO L & R phase waves */
      const drawWave = (phaseOff, color, alpha) => {
        ctx.beginPath();
        for (let x = 0; x <= w; x += 2) {
          const ph = (x / w) * Math.PI * 3.5 - t + phaseOff;
          const y = midY - Math.sin(ph) * depth * (h * 0.36);
          x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.strokeStyle = color; ctx.globalAlpha = alpha; ctx.lineWidth = 1.8; ctx.stroke();
      };
      drawWave(0, acc, 0.95);
      drawWave(Math.PI * 0.55, '#5cc8d8', 0.72);
      ctx.globalAlpha = 1;
    }

    return {
      canvas: cv,
      draw,
      sync: () => draw(performance.now ? performance.now() : Date.now()),
      cleanup: () => {
        if (dragging) { dragging = false; HX.dragging = false; }
        cv.removeEventListener('pointerdown', onDown);
        cv.removeEventListener('pointermove', onMove);
        cv.removeEventListener('pointerup', onUp);
        cv.removeEventListener('pointercancel', onUp);
      },
    };
  }

  /* ── 15. Utility (Stereo Vectorscope / Goniometer + Correlation Bar + Toggles) ── */
  function setupUtilityVisualizer(root, track, device, opts) {
    const uState = (device._svUtil = device._svUtil || {
      mono: paramVal(device, /^Mono$/i, 0) > 0.5,
      bassMono: paramVal(device, /Bass\s*Mono/i, 0) > 0.5,
      invL: paramVal(device, /(Phase\s*L|Invert\s*L|Ø\s*L)/i, 0) > 0.5,
      invR: paramVal(device, /(Phase\s*R|Invert\s*R|Ø\s*R)/i, 0) > 0.5,
    });
    const monoPi = findParamIdx(device, /^Mono$/i);
    const bassPi = findParamIdx(device, /Bass\s*Mono/i);
    const invLPi = findParamIdx(device, /(Phase\s*L|Invert\s*L|Ø\s*L)/i);
    const invRPi = findParamIdx(device, /(Phase\s*R|Invert\s*R|Ø\s*R)/i);
    const widthPi = findParamIdx(device, /^(Width|Stereo)$/i);

    const makeTog = (label, key, pi) => {
      const b = el('button.sv-pill' + (uState[key] ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(!!uState[key]),
        onclick: (e) => {
          e.stopPropagation();
          uState[key] = !uState[key];
          b.classList.toggle('on', uState[key]);
          b.setAttribute('aria-pressed', String(!!uState[key]));
          if (pi >= 0) editParamDiscrete(track, device, pi, uState[key] ? 1 : 0, device.name + ' ' + label, opts);
        },
      }, label);
      return b;
    };

    const bMono = makeTog('Mono', 'mono', monoPi);
    const bBass = makeTog('Bass Mono', 'bassMono', bassPi);
    const bInvL = makeTog('Ø L', 'invL', invLPi);
    const bInvR = makeTog('Ø R', 'invR', invRPi);
    const cv = el('canvas.sv-canvas.sv-util-canvas', { 'aria-label': device.name + ' Stereo Vectorscope' });
    root.append(el('div.sv-bar', null, bMono, bBass, bInvL, bInvR), el('div.sv-stage', null, cv));

    function draw(now) {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;

      const grid2 = cssVar('--grid2', 'rgba(255,245,230,.09)');
      const tx3 = cssVar('--tx3', '#928d7d');
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : tx3;
      const ok = cssVar('--ok', '#7cbf8e');
      const warn = cssVar('--warn', '#e0a030');
      const bad = cssVar('--bad', '#e2705f');
      const mono = cssVar('--mono', 'monospace');

      ctx.clearRect(0, 0, w, h);

      const sideBySide = h < 56;
      const corrH = 14;
      const scopeH = sideBySide ? h : (h - corrH - 4);
      const rad = sideBySide
        ? Math.max(14, Math.min((h - 8) / 2, (w * 0.42) / 2))
        : Math.max(14, Math.min(w / 2 - 12, scopeH / 2 - 6));
      const cx = sideBySide ? Math.max(rad + 6, Math.round(w * 0.24)) : (w / 2);
      const cy = scopeH / 2;

      /* Goniometer circle & L/R 45° axes */
      ctx.strokeStyle = grid2;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(cx, cy, rad, 0, Math.PI * 2); ctx.stroke();
      const d = rad * 0.7071;
      ctx.beginPath();
      ctx.moveTo(cx - d, cy - d); ctx.lineTo(cx + d, cy + d);
      ctx.moveTo(cx + d, cy - d); ctx.lineTo(cx - d, cy + d);
      ctx.stroke();

      /* Stereo Vectorscope & Phase Correlation derived from real track meter L/R peaks & correlation */
      const lvl = readTrackLevel(track);
      const width = uState.mono ? 0 : clamp(widthPi >= 0 ? device.params[widthPi].v / 100 : 1, 0, 2);
      const sL = uState.invL ? -1 : 1;
      const sR = uState.invR ? -1 : 1;
      const t = (now || 0) * 0.004;
      const lm = (track && HX.liveMeters && HX.liveMeters[track.id]) || (track && track.meter) || null;
      const rawMeterCorr = lm && (typeof lm.corr === 'number' ? lm.corr : (typeof lm.correlation === 'number' ? lm.correlation : null));
      const ampL = lvl.active ? clamp((lvl.lDb + 60) / 60, 0.05, 1) : 0;
      const ampR = lvl.active ? clamp((lvl.rDb + 60) / 60, 0.05, 1) : 0;
      const energy = lvl.active ? Math.max(ampL, ampR) : 0;

      let corr = 0;
      if (energy > 0.01) {
        const baseCorr = rawMeterCorr != null && Number.isFinite(rawMeterCorr)
          ? clamp(rawMeterCorr, -1, 1)
          : clamp(1 - Math.abs(ampL - ampR) * 0.65 - Math.max(0, width - 1) * 0.25, -1, 1);
        const effCorr = uState.mono
          ? 1
          : clamp((sL * sR) * (baseCorr * (1 - clamp((width - 1) * 0.35, 0, 0.8))), -1, 1);
        corr = effCorr;
        const phaseDelta = Math.acos(clamp(effCorr, -1, 1));
        const sideRatio = Math.sin(phaseDelta * 0.5) * (uState.bassMono ? 0.72 : 1);
        const midRatio = Math.cos(phaseDelta * 0.5);
        ctx.beginPath();
        const N = 72;
        for (let i = 0; i < N; i++) {
          const a = t + (i / N) * Math.PI * 4;
          const sig = Math.sin(a) * 0.72 + Math.sin(a * 2.0 + 0.4) * 0.28;
          const quad = Math.cos(a) * 0.72 + Math.cos(a * 2.0 + 0.4) * 0.28;
          const l = (sig * midRatio + quad * sideRatio) * ampL * sL;
          const r = (sig * midRatio - quad * sideRatio) * ampR * sR;
          const gx = cx + ((l - r) * 0.7071) * rad * 0.88;
          const gy = cy - ((l + r) * 0.7071) * rad * 0.88;
          i === 0 ? ctx.moveTo(gx, gy) : ctx.lineTo(gx, gy);
        }
        ctx.strokeStyle = acc;
        ctx.globalAlpha = 0.85;
        ctx.lineWidth = 1.4;
        ctx.stroke();
        ctx.globalAlpha = 1;
      }

      /* Correlation meter bar (-1 .. 0 .. +1) */
      const barX = sideBySide ? Math.round(cx + rad + 8) : 22;
      const barW = sideBySide ? Math.max(24, w - barX - 6) : Math.max(24, w - 44);
      const barY = sideBySide ? Math.round(h / 2 - 6) : (scopeH + 4);
      ctx.fillStyle = cssVar('--m-bg', '#0b0a09');
      ctx.fillRect(barX, barY, barW, 8);
      ctx.strokeStyle = grid2;
      ctx.strokeRect(barX + 0.5, barY + 0.5, barW - 1, 7);
      if (energy > 0.01) {
        const midX = barX + barW / 2;
        const indX = barX + ((corr + 1) / 2) * barW;
        ctx.fillStyle = corr >= 0.15 ? ok : corr >= -0.15 ? warn : bad;
        ctx.fillRect(Math.min(midX, indX), barY + 1, Math.max(2, Math.abs(indX - midX)), 6);
      }

      ctx.fillStyle = tx3; ctx.font = '600 8px ' + mono;
      if (sideBySide) {
        const lblY = Math.min(h - 2, barY + 17);
        ctx.fillText('-1', barX, lblY);
        ctx.textAlign = 'right';
        ctx.fillText('+1', barX + barW, lblY);
        ctx.textAlign = 'left';
      } else {
        ctx.fillText('-1', 5, barY + 7);
        ctx.textAlign = 'right';
        ctx.fillText('+1', w - 5, barY + 7);
        ctx.textAlign = 'left';
      }
    }

    return {
      canvas: cv,
      draw,
      sync: () => draw(performance.now ? performance.now() : Date.now()),
      cleanup: () => {},
    };
  }

  /* ── 16. The Entrancer / Turnaround Visualizer ── */
  function setupEntrancerVisualizer(root, track, device, opts) {
    const amtPi = findParamIdx(device, /^(Amount|Washout|Intensity|Depth|Mix|Macro)$/i);
    const sweepPi = findParamIdx(device, /^(Sweep|Freq|Cutoff|Focus|Position)$/i);
    let dragging = false, beforeAmt = 0, beforeSweep = 0;

    /* the panel is shared: name it after the device it shows (Turnaround is not the Entrancer) */
    const isTurn = /turnaround/i.test(String(device.name || '') + ' ' + String(device.uid || device.pluginId || ''));
    const amtWord = isTurn ? 'AMOUNT' : 'WASH';
    const tag = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-entrancer-canvas', { 'aria-label': device.name + (isTurn ? ' Turnaround fill sweep' : ' Hypnotic washout sweep') });
    root.append(el('div.sv-bar', null, el('span.sv-tag', null, isTurn ? 'TURNAROUND' : 'ENTRANCER'), el('span.sv-spacer'), tag), el('div.sv-stage', null, cv));

    function updateFromPointer(e) {
      const r = cv.getBoundingClientRect ? cv.getBoundingClientRect() : { left: 0, top: 0, width: 240, height: 110 };
      const nx = clamp((e.clientX - r.left) / Math.max(1, r.width), 0, 1);
      const ny = clamp(1 - (e.clientY - r.top) / Math.max(1, r.height), 0, 1);
      if (sweepPi >= 0) { const p = device.params[sweepPi]; applyParamLive(track, device, sweepPi, p.min + nx * (p.max - p.min), opts); }
      if (amtPi >= 0) { const p = device.params[amtPi]; applyParamLive(track, device, amtPi, p.min + ny * (p.max - p.min), opts); }
    }
    const onDown = (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); e.stopPropagation(); dragging = true; HX.dragging = true;
      beforeAmt = amtPi >= 0 ? device.params[amtPi].v : 50;
      beforeSweep = sweepPi >= 0 ? device.params[sweepPi].v : 50;
      if (cv.setPointerCapture && e.pointerId != null) try { cv.setPointerCapture(e.pointerId); } catch (err) {}
      updateFromPointer(e);
    };
    const onMove = (e) => { if (dragging) updateFromPointer(e); };
    const onUp = () => {
      if (!dragging) return; dragging = false; HX.dragging = false;
      if (amtPi >= 0) commitParamEdit(track, device, amtPi, beforeAmt, device.params[amtPi].v, device.name + ' Washout', opts);
      if (sweepPi >= 0) commitParamEdit(track, device, sweepPi, beforeSweep, device.params[sweepPi].v, device.name + ' Sweep', opts);
    };
    cv.addEventListener('pointerdown', onDown);
    cv.addEventListener('pointermove', onMove);
    cv.addEventListener('pointerup', onUp);
    cv.addEventListener('pointercancel', onUp);

    function draw(now) {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;

      const amtP = amtPi >= 0 ? device.params[amtPi] : null;
      const amt = amtP ? clamp((amtP.v - amtP.min) / Math.max(1e-6, amtP.max - amtP.min), 0, 1) : 0.55;
      const swP = sweepPi >= 0 ? device.params[sweepPi] : null;
      const sweep = swP ? clamp((swP.v - swP.min) / Math.max(1e-6, swP.max - swP.min), 0, 1) : 0.5;
      tag.textContent = amtWord + ' ' + Math.round(amt * 100) + '%';

      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : cssVar('--tx3', '#928d7d');
      const ai = cssVar('--ai', '#aa9ee0');
      const t = (now || 0) * 0.0022;

      ctx.clearRect(0, 0, w, h);

      /* Pulsing hypnotic washout rings */
      const cx = lerp(w * 0.2, w * 0.8, sweep);
      const cy = h * 0.5;
      for (let r = 1; r <= 4; r++) {
        const rr = ((r * 16 + t * 24) % 64) * (0.4 + amt * 0.8);
        ctx.beginPath();
        ctx.arc(cx, cy, rr, 0, Math.PI * 2);
        ctx.strokeStyle = ai;
        ctx.globalAlpha = clamp((1 - rr / 64) * 0.45 * (0.3 + amt), 0, 0.5);
        ctx.lineWidth = 1.2;
        ctx.stroke();
      }
      ctx.globalAlpha = 1;

      /* Dual-band resonant sweep curves */
      const drawArc = (centerNorm, color, phase) => {
        ctx.beginPath();
        for (let x = 0; x <= w; x += 2) {
          const u = x / w;
          const dist = (u - centerNorm) * 5.2;
          const peak = Math.exp(-dist * dist) * (0.25 + amt * 0.7);
          const ripple = Math.sin(u * 14 + t * 2 + phase) * 0.06 * amt;
          const y = h * 0.78 - (peak + ripple) * (h * 0.62);
          x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.stroke();
        ctx.lineTo(w, h); ctx.lineTo(0, h); ctx.closePath();
        ctx.fillStyle = color; ctx.globalAlpha = 0.14; ctx.fill(); ctx.globalAlpha = 1;
      };
      drawArc(clamp(sweep * 0.8 + 0.1, 0.1, 0.9), ai, 0);
      drawArc(clamp(1 - sweep * 0.75 - 0.1, 0.1, 0.9), acc, Math.PI);
    }

    return {
      canvas: cv,
      draw,
      sync: () => draw(performance.now ? performance.now() : Date.now()),
      cleanup: () => {
        if (dragging) { dragging = false; HX.dragging = false; }
        cv.removeEventListener('pointerdown', onDown);
        cv.removeEventListener('pointermove', onMove);
        cv.removeEventListener('pointerup', onUp);
        cv.removeEventListener('pointercancel', onUp);
      },
    };
  }

  /* ── 16a. The Turnaround timeline: a 16-bar strip with the loop region, where its fills land and a playhead ──
     The fill windows follow the plug-in (hypnomix_turnaround.lua): a fill is the last Where steps (16 steps and 4 beats
     to a bar there) of every Phrase, starting after Offset bars; with Grow on, every 2nd phrase's window is doubled and
     every 4th quadrupled (never past 32 steps or the phrase). A preset other than Custom replaces Phrase, Where and
     Grow with its own (HX.turnaround.PRESET_SETTINGS), so the strip follows the preset too. */
  const TA_BARS = 16;
  function turnaroundWindows(device, fromBar, bars) {
    const pv = (n, dflt) => {
      const p = (device.params || []).find((q) => q && q.n === n);
      const v = p ? Number(p.v) : NaN;
      return Number.isFinite(v) ? v : dflt;
    };
    const pre = HX.turnaround && HX.turnaround.PRESET_SETTINGS && HX.turnaround.PRESET_SETTINGS[Math.round(pv('Preset', 0))];
    const phrase = Math.max(1, Math.round(pre ? pre.phrase : pv('Phrase', 4)));
    const where = Math.max(1, Math.round(pre ? pre.where : pv('Where', 8)));
    const grow = pre ? pre.grow : pv('Grow (2x / 4x)', 1) >= 0.5;
    const off = Math.max(0, Math.round(pv('Offset', 0)));
    const windows = [];
    for (let k = 0; k < 4096; k++) {
      const endBar = off + (k + 1) * phrase;
      if (endBar - phrase > fromBar + bars) break;
      let steps = where, grown = 0;
      if (grow && (k + 1) % 4 === 0) { steps *= 4; grown = 2; } else if (grow && (k + 1) % 2 === 0) { steps *= 2; grown = 1; }
      steps = Math.min(steps, 32, phrase * 16);
      const startBar = endBar - steps / 16;
      if (endBar > fromBar && startBar < fromBar + bars) windows.push({ startBar, endBar, grown });
    }
    return { phrase, where, grow, windows };
  }
  function setupTurnaroundVisualizer(root, track, device) {
    const tag = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-turnaround-canvas', { 'aria-label': device.name + ' fill timeline: ' + TA_BARS + ' bars, the loop region, where fills land and the playhead' });
    root.append(el('div.sv-bar', null, el('span.sv-tag', null, 'TURNAROUND'), el('span.sv-spacer'), tag), el('div.sv-stage', null, cv));
    let lastKey = '';
    function draw() {
      if (!cv.isConnected) return;
      const sess = HX.S && HX.S.session;
      const loop = sess && sess.loop && sess.loop.on && sess.loop.end > sess.loop.start ? sess.loop : null;
      const playing = !!(HX.T && HX.T.playing);
      const pos = typeof HX.pos === 'function' ? HX.pos() : 0, posBar = Math.max(0, pos) / 4;
      const loopBar = loop ? Math.floor(loop.start / 4) : 0;
      const inLoop = loop && pos >= loop.start && pos < loop.end;
      const from = loop ? loopBar + (inLoop ? Math.floor((posBar - loopBar) / TA_BARS) * TA_BARS : 0) : Math.floor(posBar / TA_BARS) * TA_BARS;
      const { w, h } = stageSize(cv, 240, 110);
      const key = [w, h, from, device.on, loop && loop.start, loop && loop.end, JSON.stringify(device.params), cssVar('--acc', ''), Math.round(pos * 20)].join('|');
      if (key === lastKey) return;      // nothing moved: no repaint (the playhead repaints only while it moves)
      lastKey = key;
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const on = device.on !== false;
      const acc = on ? cssVar('--acc', '#e0895d') : cssVar('--tx3', '#928d7d');
      const ai = on ? cssVar('--ai', '#aa9ee0') : cssVar('--tx3', '#928d7d');
      const grid = cssVar('--grid2', cssVar('--line', '#3a3a44')), tx3 = cssVar('--tx3', '#928d7d');
      const X = (bar) => ((bar - from) / TA_BARS) * w;
      const top = 16, bot = h - 13;
      ctx.clearRect(0, 0, w, h);
      if (loop) {
        const x0 = Math.max(0, X(loop.start / 4)), x1 = Math.min(w, X(loop.end / 4));
        if (x1 > x0) { ctx.fillStyle = acc; ctx.globalAlpha = 0.14; ctx.fillRect(x0, top, x1 - x0, bot - top); ctx.globalAlpha = 0.9; ctx.fillRect(x0, top, x1 - x0, 2); ctx.globalAlpha = 1; }
      }
      ctx.lineWidth = 1; ctx.strokeStyle = grid;
      for (let b = 0; b <= TA_BARS; b++) {
        const x = Math.round(X(from + b)) + 0.5, major = b % 4 === 0;
        ctx.globalAlpha = major ? 1 : 0.5;
        ctx.beginPath(); ctx.moveTo(x, major ? top - 3 : top); ctx.lineTo(x, bot); ctx.stroke();
      }
      ctx.globalAlpha = 1;
      const fw = turnaroundWindows(device, from, TA_BARS);
      ctx.fillStyle = ai;
      fw.windows.forEach((win) => {
        const x0 = Math.max(0, X(win.startBar)), x1 = Math.min(w, X(win.endBar));
        if (x1 <= x0) return;
        const hgt = (bot - top) * (0.5 + 0.25 * win.grown);
        ctx.globalAlpha = 0.85; ctx.fillRect(x0, bot - hgt, Math.max(1.5, x1 - x0), hgt);
      });
      ctx.globalAlpha = 1;
      ctx.fillStyle = tx3; ctx.font = '9px ' + cssVar('--mono', 'monospace');
      ctx.fillText('every ' + fw.phrase + ' bars · ' + fw.where + ' steps' + (fw.grow ? ' · grow' : ''), 4, 10);
      [0, 4, 8, 12].forEach((b) => ctx.fillText(String(from + b + 1), X(from + b) + 2, h - 2));
      if (pos >= from * 4 && pos <= (from + TA_BARS) * 4) {
        const px = Math.round(X(posBar)) + 0.5;
        ctx.fillStyle = acc; ctx.fillRect(px - 0.5, top - 3, 1.5, bot - top + 3);
      }
      tag.textContent = TA_BARS + ' BARS · ' + (from + 1) + '-' + (from + TA_BARS);
    }
    return { canvas: cv, draw, sync: () => { lastKey = ''; draw(); }, cleanup: () => {} };
  }

  /* ── 16b. Popup-Only Universal Visualizers (De-esser, Instruments/Synths, Generic/AI Tools) ── */
  function classifyForPopup(device) {
    const base = classify(device);
    if (base) return base;
    if (!device || typeof device !== 'object') return 'generic';
    const kind = String(device.kind || '').toLowerCase().trim();
    const name = String(device.name || '').trim();
    if (kind === 'deess' || /\bde-?ess/i.test(name)) return 'deess';
    if (kind === 'instrument' || kind === 'synth' || kind === 'sampler' ||
        /\b(piano|grand|upright|rhodes|wurly|wurlitzer|clav|organ|synth|bass|drum|kit|sampler|pad|lead|keys|strings|brass|vital|surge|dexed|helm|odin|sfizz|fluidsynth|ob-?xd|tyrell|monique|303|808|909)\b/i.test(name)) {
      return 'instrument';
    }
    return 'generic';
  }

  function setupDeesserVisualizer(root, track, device, opts) {
    const freqIdx = findParamIdx(device, /freq|hz|band/i);
    const amtIdx = findParamIdx(device, /amount|depth|reduct|range/i);
    const thrIdx = findParamIdx(device, /thresh|thr/i);
    const qIdx = findParamIdx(device, /^q$|width|bw/i);
    const listenIdx = findParamIdx(device, /listen|solo|audition/i);
    const st = { mode: 'split', dragging: false, startFreq: 0, startThr: 0 };

    const btnSplit = el('button.sv-pill.on', { type: 'button', onclick: () => { st.mode = 'split'; btnSplit.classList.add('on'); btnWide.classList.remove('on'); draw(performance.now ? performance.now() : Date.now()); } }, 'Split Band');
    const btnWide = el('button.sv-pill', { type: 'button', onclick: () => { st.mode = 'wide'; btnWide.classList.add('on'); btnSplit.classList.remove('on'); draw(performance.now ? performance.now() : Date.now()); } }, 'Wideband');
    const btnListen = el('button.sv-pill', {
      type: 'button',
      onclick: () => {
        if (listenIdx >= 0) {
          const cur = Number(device.params[listenIdx].v) > 0.5;
          editParamDiscrete(track, device, listenIdx, cur ? 0 : 1, device.name + ' Listen', opts);
        } else {
          st.listen = !st.listen;
        }
        btnListen.classList.toggle('on', listenIdx >= 0 ? Number(device.params[listenIdx].v) > 0.5 : !!st.listen);
        draw(performance.now ? performance.now() : Date.now());
      },
    }, '🎧 Listen');
    const readout = el('span.sv-readout', null, '6.8 kHz · −22 dB');
    const bar = el('div.sv-bar', null, el('div.sv-pills', null, btnSplit, btnWide, btnListen), readout);

    const cv = el('canvas.sv-canvas', { width: 520, height: 196 });
    const stage = el('div.sv-stage', null, cv);
    root.append(bar, stage);

    const FMIN = 1000, FMAX = 20000;
    const onDown = (e) => {
      if (e.button !== 0) return;
      st.dragging = true;
      HX.dragging = true;
      st.startFreq = freqIdx >= 0 ? Number(device.params[freqIdx].v) : 6800;
      st.startThr = thrIdx >= 0 ? Number(device.params[thrIdx].v) : (amtIdx >= 0 ? Number(device.params[amtIdx].v) : -22);
      if (cv.setPointerCapture) try { cv.setPointerCapture(e.pointerId); } catch (_) {}
      onMove(e);
    };
    const onMove = (e) => {
      if (!st.dragging) return;
      const r = cv.getBoundingClientRect();
      const x = clamp(e.clientX - r.left, 0, r.width - 28);
      const y = clamp(e.clientY - r.top, 0, r.height);
      const f = xToFreq(x, Math.max(40, r.width - 28), FMIN, FMAX);
      if (freqIdx >= 0) applyParamLive(track, device, freqIdx, f, opts);
      const normY = 1 - clamp(y / Math.max(1, r.height), 0, 1);
      if (thrIdx >= 0) {
        const p = device.params[thrIdx];
        applyParamLive(track, device, thrIdx, lerp(p.min != null ? p.min : -48, p.max != null ? p.max : 0, normY), opts);
      } else if (amtIdx >= 0) {
        const p = device.params[amtIdx];
        applyParamLive(track, device, amtIdx, lerp(p.min != null ? p.min : 0, p.max != null ? p.max : 12, 1 - normY), opts);
      }
      draw(performance.now ? performance.now() : Date.now());
    };
    const onUp = () => {
      if (!st.dragging) return;
      st.dragging = false;
      HX.dragging = false;
      if (freqIdx >= 0) commitParamEdit(track, device, freqIdx, st.startFreq, device.params[freqIdx].v, device.name + ' Freq', opts);
      if (thrIdx >= 0) commitParamEdit(track, device, thrIdx, st.startThr, device.params[thrIdx].v, device.name + ' Threshold', opts);
      else if (amtIdx >= 0) commitParamEdit(track, device, amtIdx, st.startThr, device.params[amtIdx].v, device.name + ' Amount', opts);
    };
    cv.addEventListener('pointerdown', onDown);
    cv.addEventListener('pointermove', onMove);
    cv.addEventListener('pointerup', onUp);
    cv.addEventListener('pointercancel', onUp);

    function draw(now) {
      const w = Math.max(140, Math.round(stage.clientWidth || cv.clientWidth || 520));
      const h = Math.max(48, Math.round(stage.clientHeight || cv.clientHeight || 140));
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const plotW = w - 28;
      const bg = cssVar('--bg0', '#121212');
      const grid = cssVar('--line', '#2a2a2a');
      const tx = cssVar('--tx2', '#999');
      const acc = cssVar('--acc', '#e0895d');
      const warn = cssVar('--warn', '#e6b455');
      const ai = cssVar('--ai', '#aa9ee0');
      const bad = cssVar('--bad', '#e2705f');

      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, w, h);

      /* Frequency grid 1k–20k */
      ctx.strokeStyle = grid;
      ctx.lineWidth = 1;
      ctx.font = '10px monospace';
      ctx.fillStyle = tx;
      [1500, 2000, 3000, 5000, 7000, 10000, 15000].forEach((f) => {
        const x = freqToX(f, plotW, FMIN, FMAX);
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
        ctx.fillText(fmtFreq(f), x + 3, h - 5);
      });
      [0.25, 0.5, 0.75].forEach((u) => {
        const y = u * h;
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(plotW, y); ctx.stroke();
      });

      const freq = freqIdx >= 0 ? Number(device.params[freqIdx].v) : 6800;
      const amt = amtIdx >= 0 ? Math.abs(Number(device.params[amtIdx].v)) : 4.5;
      const thr = thrIdx >= 0 ? Number(device.params[thrIdx].v) : -22;
      const q = qIdx >= 0 ? clamp(Number(device.params[qIdx].v), 0.4, 10) : 2.4;
      const listening = listenIdx >= 0 ? Number(device.params[listenIdx].v) > 0.5 : !!st.listen;
      btnListen.classList.toggle('on', listening);
      readout.textContent = fmtFreq(freq) + ' · Thr ' + thr.toFixed(1) + ' dB · Max −' + amt.toFixed(1) + ' dB';

      const cx = freqToX(freq, plotW, FMIN, FMAX);
      const halfW = clamp((plotW * 0.24) / Math.sqrt(q), 18, plotW * 0.36);

      /* Highlighted sibilance detector band */
      ctx.fillStyle = listening ? 'rgba(170,158,224,0.22)' : 'rgba(224,137,93,0.14)';
      ctx.fillRect(Math.max(0, cx - halfW), 0, Math.min(plotW, cx + halfW) - Math.max(0, cx - halfW), h);

      /* Live Post-De-Esser sibilance spectrum (only when audio is playing) */
      const t = (now || 0) * 0.0028;
      const lvlObj = readTrackLevel(track);
      const hasAud = !!(lvlObj && lvlObj.active && Number.isFinite(lvlObj.rmsDb));
      const active = hasAud ? clamp((lvlObj.rmsDb + 54) / 54, 0.06, 1) : 0;
      const sibBurst = active * (0.45 + 0.55 * Math.pow(0.5 + 0.5 * Math.sin(t * 2.1), 2));
      const grDb = (!hasAud || device.on === false) ? 0 : clamp(sibBurst * amt * (st.mode === 'wide' ? 0.78 : 1.0), 0, 14);

      if (hasAud) {
        /* Post-De-Esser effected trace (visibly tamed inside sibilance band by live GR) */
        ctx.beginPath();
        for (let x = 0; x <= plotW; x += 3) {
          const f = xToFreq(x, plotW, FMIN, FMAX);
          const dist = Math.abs(Math.log2(f / Math.max(1000, freq)));
          const sibPeak = Math.exp(-dist * dist * 5.2) * sibBurst * 0.58;
          const body = 0.22 * active * (1 - x / plotW * 0.45) + 0.05 * Math.sin(x * 0.11 + t * 3);
          const dip = st.mode === 'wide'
            ? grDb * (0.45 + 0.55 * Math.exp(-dist * dist * q * 1.1))
            : grDb * Math.exp(-dist * dist * q * 2.2);
          const norm = clamp(body + sibPeak - (dip / 18) * 0.55, 0.04, 0.92);
          const y = h - norm * h;
          if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = listening ? ai : '#5cc8d8';
        ctx.lineWidth = 1.4;
        ctx.stroke();
        ctx.lineTo(plotW, h); ctx.lineTo(0, h); ctx.closePath();
        ctx.fillStyle = listening ? 'rgba(170,158,224,0.26)' : 'rgba(92,200,216,0.22)';
        ctx.fill();
      }

      /* Threshold horizontal line */
      const thrY = clamp((1 - (thr + 48) / 48) * h, 14, h - 16);
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = warn;
      ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.moveTo(0, thrY); ctx.lineTo(plotW, thrY); ctx.stroke();
      ctx.restore();

      /* Dynamic ducking response curve */
      const zeroY = h * 0.24;
      ctx.beginPath();
      for (let x = 0; x <= plotW; x += 3) {
        const f = xToFreq(x, plotW, FMIN, FMAX);
        const dist = Math.log2(f / Math.max(1000, freq));
        const dip = st.mode === 'wide'
          ? grDb * (0.45 + 0.55 * Math.exp(-dist * dist * q * 1.1))
          : grDb * Math.exp(-dist * dist * q * 2.2);
        const y = zeroY + (dip / 16) * (h * 0.55);
        if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = listening ? ai : acc;
      ctx.lineWidth = 2.2;
      ctx.stroke();

      /* Draggable crosshair handle */
      ctx.beginPath();
      ctx.arc(cx, thrY, 6, 0, Math.PI * 2);
      ctx.fillStyle = listening ? ai : acc;
      ctx.fill();
      ctx.strokeStyle = '#fff';
      ctx.lineWidth = 1.5;
      ctx.stroke();

      /* Right-side Sibilance GR Meter */
      const gx = plotW + 6, gw = 16;
      ctx.fillStyle = 'rgba(255,255,255,0.06)';
      ctx.fillRect(gx, 10, gw, h - 24);
      const grH = clamp(grDb / 14, 0, 1) * (h - 24);
      ctx.fillStyle = grDb > 6 ? bad : warn;
      ctx.fillRect(gx, 10, gw, grH);
      ctx.fillStyle = tx;
      ctx.font = '9px monospace';
      ctx.fillText('GR', gx + 2, h - 3);
    }

    return {
      canvas: cv,
      draw,
      sync: () => draw(performance.now ? performance.now() : Date.now()),
      cleanup: () => {
        if (st.dragging) { st.dragging = false; HX.dragging = false; }
        cv.removeEventListener('pointerdown', onDown);
        cv.removeEventListener('pointermove', onMove);
        cv.removeEventListener('pointerup', onUp);
        cv.removeEventListener('pointercancel', onUp);
      },
    };
  }

  function playAuditionTone(midi, deviceName) {
    try {
      const AC = typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext);
      if (!AC) return;
      const ctx = (HX._audCtx = HX._audCtx || new AC());
      if (ctx.state === 'suspended') ctx.resume().catch(() => {});
      const now = ctx.currentTime;
      const freq = 440 * Math.pow(2, (midi - 69) / 12);
      const nm = String(deviceName || '').toLowerCase();
      const osc = ctx.createOscillator();
      const osc2 = ctx.createOscillator();
      const filt = ctx.createBiquadFilter();
      const gain = ctx.createGain();
      if (/bass|sub|303|808/.test(nm)) {
        osc.type = 'sawtooth'; osc2.type = 'triangle'; osc2.frequency.value = freq * 0.5;
        filt.type = 'lowpass'; filt.frequency.setValueAtTime(900, now); filt.frequency.exponentialRampToValueAtTime(220, now + 0.35);
      } else if (/piano|grand|upright|rhodes|wurly|ep|keys/.test(nm)) {
        osc.type = 'triangle'; osc2.type = 'sine'; osc2.frequency.value = freq * 2;
        filt.type = 'lowpass'; filt.frequency.setValueAtTime(2800, now); filt.frequency.exponentialRampToValueAtTime(900, now + 0.45);
      } else {
        osc.type = 'sawtooth'; osc2.type = 'square'; osc2.detune.value = 7; osc2.frequency.value = freq;
        filt.type = 'lowpass'; filt.frequency.setValueAtTime(2200, now); filt.frequency.exponentialRampToValueAtTime(750, now + 0.4);
      }
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.linearRampToValueAtTime(0.14, now + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.52);
      osc.connect(filt); osc2.connect(filt); filt.connect(gain); gain.connect(ctx.destination);
      osc.start(now); osc2.start(now);
      osc.stop(now + 0.55); osc2.stop(now + 0.55);
    } catch (e) {}
  }

  function setupInstrumentVisualizer(root, track, device, opts) {
    const st = { mode: 'osc', activeNote: null, noteUntil: 0 };
    const mkTab = (id, lbl) => el('button.sv-pill' + (st.mode === id ? '.on' : ''), {
      type: 'button',
      onclick: () => {
        st.mode = id;
        [bOsc, bAdsr, bSpec].forEach((b, i) => b.classList.toggle('on', ['osc', 'adsr', 'spec'][i] === id));
        draw(performance.now ? performance.now() : Date.now());
      },
    }, lbl);
    const bOsc = mkTab('osc', 'Oscilloscope');
    const bAdsr = mkTab('adsr', 'ADSR Envelope');
    const bSpec = mkTab('spec', 'Harmonics');
    const readout = el('span.sv-readout', null, 'Poly · Click keys below to audition');
    const bar = el('div.sv-bar', null, el('div.sv-pills', null, bOsc, bAdsr, bSpec), readout);

    const cv = el('canvas.sv-canvas', { width: 520, height: 158 });
    const stage = el('div.sv-stage', null, cv);

    /* Compact playable 15-key audition keyboard (C3–D4) */
    const kbd = el('div.sv-mini-kbd', { role: 'group', 'aria-label': 'Audition keyboard' });
    const isBlack = (m) => [1, 3, 6, 8, 10].includes(m % 12);
    for (let midi = 48; midi <= 71; midi++) {
      const nm = NOTE_NAMES[midi % 12] + (Math.floor(midi / 12) - 1);
      const keyBtn = el('button.sv-kbd-key' + (isBlack(midi) ? '.blk' : '.wht'), {
        type: 'button',
        'aria-label': 'Audition ' + nm,
        title: nm,
        onpointerdown: (e) => {
          e.preventDefault();
          st.activeNote = midi;
          st.noteUntil = (performance.now ? performance.now() : Date.now()) + 650;
          keyBtn.classList.add('on');
          readout.textContent = 'Auditioning ' + nm + ' · ' + Math.round(440 * Math.pow(2, (midi - 69) / 12)) + ' Hz';
          playAuditionTone(midi, device.name);
          setTimeout(() => keyBtn.classList.remove('on'), 260);
        },
      }, !isBlack(midi) && (midi % 12 === 0) ? nm : '');
      kbd.append(keyBtn);
    }

    root.append(bar, stage, kbd);

    function draw(now) {
      const w = Math.max(140, Math.round(stage.clientWidth || cv.clientWidth || 520));
      const h = Math.max(48, Math.round(stage.clientHeight || cv.clientHeight || 140));
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const bg = cssVar('--bg0', '#121212');
      const grid = cssVar('--line', '#2a2a2a');
      const acc = cssVar('--acc', '#e0895d');
      const ai = cssVar('--ai', '#aa9ee0');
      const tx = cssVar('--tx2', '#999');

      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, w, h);
      ctx.strokeStyle = grid; ctx.lineWidth = 1;
      for (let i = 1; i < 4; i++) {
        ctx.beginPath(); ctx.moveTo(0, (h * i) / 4); ctx.lineTo(w, (h * i) / 4); ctx.stroke();
      }

      const cutNorm = clamp((paramVal(device, /cut|bright|tone|filter/i, 4500) - 80) / 14000, 0.08, 1);
      const detune = clamp(paramVal(device, /detune|chorus|width|spread|voice/i, 0.25), 0, 1);
      const att = clamp(paramVal(device, /attack|att/i, 0.05), 0.01, 1);
      const dec = clamp(paramVal(device, /decay|dec/i, 0.35), 0.05, 1);
      const sus = clamp(paramVal(device, /sustain|sus/i, 0.65), 0, 1);
      const rel = clamp(paramVal(device, /release|rel/i, 0.4), 0.05, 1);
      const nowMs = now || Date.now();
      const noteEnv = nowMs < st.noteUntil ? clamp((st.noteUntil - nowMs) / 650, 0, 1) : 0;
      const lvlObj = readTrackLevel(track);
      const lvlDb = (lvlObj && lvlObj.active && Number.isFinite(lvlObj.rmsDb)) ? lvlObj.rmsDb : -96;
      const amp = Math.max(noteEnv, lvlObj && lvlObj.active ? clamp((lvlDb + 56) / 56, 0.08, 1) : 0);
      const t = nowMs * 0.005;

      if (st.mode === 'adsr') {
        const pad = 16;
        const uw = w - pad * 2, uh = h - pad * 2;
        const x0 = pad;
        const x1 = x0 + uw * clamp(att * 0.22, 0.04, 0.26);
        const x2 = x1 + uw * clamp(dec * 0.26, 0.08, 0.28);
        const x3 = x2 + uw * 0.24;
        const x4 = Math.min(w - pad, x3 + uw * clamp(rel * 0.28, 0.08, 0.32));
        const yBot = h - pad, yTop = pad, ySus = lerp(yBot, yTop, sus);

        ctx.beginPath();
        ctx.moveTo(x0, yBot);
        ctx.lineTo(x1, yTop);
        ctx.quadraticCurveTo((x1 + x2) / 2, lerp(yTop, ySus, 0.72), x2, ySus);
        ctx.lineTo(x3, ySus);
        ctx.quadraticCurveTo((x3 + x4) / 2, lerp(ySus, yBot, 0.72), x4, yBot);
        ctx.strokeStyle = acc; ctx.lineWidth = 2.4; ctx.stroke();
        ctx.lineTo(x0, yBot); ctx.closePath();
        ctx.fillStyle = 'rgba(224,137,93,0.16)'; ctx.fill();

        [[x1, yTop, 'A'], [x2, ySus, 'D'], [x3, ySus, 'S'], [x4, yBot, 'R']].forEach(([px, py, lbl]) => {
          ctx.beginPath(); ctx.arc(px, py, 4.5, 0, Math.PI * 2);
          ctx.fillStyle = ai; ctx.fill();
          ctx.fillStyle = tx; ctx.font = '10px monospace';
          ctx.fillText(lbl, px - 3, Math.max(12, py - 8));
        });
      } else if (st.mode === 'spec') {
        const bars = 24;
        const bw = (w - 24) / bars;
        for (let i = 0; i < bars; i++) {
          const harm = 1 / Math.pow(i + 1, 1.35 - cutNorm * 0.65);
          const wobble = 0.85 + 0.15 * Math.sin(t * 1.4 + i * 0.7);
          const bh = clamp(harm * amp * wobble, 0.04, 0.94) * (h - 24);
          ctx.fillStyle = i === 0 ? acc : (i % 2 === 0 ? 'rgba(92,200,216,0.75)' : 'rgba(170,158,224,0.72)');
          ctx.fillRect(12 + i * bw + 2, h - 14 - bh, Math.max(3, bw - 4), bh);
        }
      } else {
        /* Real-time dual-layer harmonic oscilloscope */
        const mid = h / 2;
        const cycles = st.activeNote ? clamp(2 + (st.activeNote - 48) / 8, 2, 6) : 3;
        ctx.beginPath();
        for (let x = 0; x <= w; x += 2) {
          const u = (x / w) * Math.PI * 2 * cycles;
          const v = Math.sin(u + t) * 0.65 + Math.sin(u * 2 + t * 1.03 + detune * 2) * (0.28 * cutNorm) + Math.sin(u * 3 - t * 0.8) * (0.14 * cutNorm);
          const y = mid - v * (h * 0.36) * amp;
          if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = acc; ctx.lineWidth = 2.2; ctx.stroke();

        ctx.beginPath();
        for (let x = 0; x <= w; x += 3) {
          const u = (x / w) * Math.PI * 2 * cycles;
          const v = Math.sin(u + t * 1.12 + 0.8) * 0.55 + Math.cos(u * 2 + t) * (0.22 * cutNorm);
          const y = mid - v * (h * 0.30) * amp;
          if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = 'rgba(170,158,224,0.55)'; ctx.lineWidth = 1.4; ctx.stroke();
      }
    }

    return {
      canvas: cv,
      draw,
      sync: () => draw(performance.now ? performance.now() : Date.now()),
      cleanup: () => {},
    };
  }

  function setupGenericPluginVisualizer(root, track, device, opts) {
    const st = { mode: 'spec' };
    const mkTab = (id, lbl) => el('button.sv-pill' + (st.mode === id ? '.on' : ''), {
      type: 'button',
      onclick: () => {
        st.mode = id;
        [bSpec, bXfer, bScope].forEach((b, i) => b.classList.toggle('on', ['spec', 'xfer', 'scope'][i] === id));
        draw(performance.now ? performance.now() : Date.now());
      },
    }, lbl);
    const bSpec = mkTab('spec', 'Pre/Post Spectrum');
    const bXfer = mkTab('xfer', 'Response');
    const bScope = mkTab('scope', 'Waveform');
    const readout = el('span.sv-readout', null, 'Stereo · 1×');
    const bar = el('div.sv-bar', null, el('div.sv-pills', null, bSpec, bXfer, bScope), readout);

    const cv = el('canvas.sv-canvas', { width: 520, height: 184 });
    const stage = el('div.sv-stage', null, cv);
    root.append(bar, stage);

    function paramIntensity() {
      const ps = device.params || [];
      if (!ps.length) return { avg: 0.45, spread: 0.25 };
      let sum = 0;
      ps.forEach((p) => {
        const lo = p && Number.isFinite(p.min) ? p.min : 0;
        const hi = p && Number.isFinite(p.max) ? p.max : 1;
        const u = p && hi > lo ? (Number(p.v) - lo) / (hi - lo) : NaN;
        sum += Number.isFinite(u) ? clamp(u, 0, 1) : 0.5;
      });
      const avg = sum / ps.length;
      const dsp = device._dsp || {};
      const mix = dsp.mix != null ? clamp(dsp.mix / 100, 0, 1) : 1;
      return { avg: avg * mix, spread: clamp(0.18 + avg * 0.5, 0.1, 0.9) };
    }

    function draw(now) {
      const w = Math.max(140, Math.round(stage.clientWidth || cv.clientWidth || 520));
      const h = Math.max(48, Math.round(stage.clientHeight || cv.clientHeight || 140));
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const bg = cssVar('--bg0', '#121212');
      const grid = cssVar('--line', '#2a2a2a');
      const tx = cssVar('--tx2', '#999');
      const acc = cssVar('--acc', '#e0895d');
      const ai = cssVar('--ai', '#aa9ee0');
      const ok = cssVar('--ok', '#7cbf8e');

      ctx.fillStyle = bg; ctx.fillRect(0, 0, w, h);
      const plotH = h - 22;
      ctx.strokeStyle = grid; ctx.lineWidth = 1;
      [0.25, 0.5, 0.75].forEach((u) => {
        ctx.beginPath(); ctx.moveTo(0, u * plotH); ctx.lineTo(w, u * plotH); ctx.stroke();
      });
      for (let i = 1; i < 6; i++) {
        ctx.beginPath(); ctx.moveTo((w * i) / 6, 0); ctx.lineTo((w * i) / 6, plotH); ctx.stroke();
      }

      const dsp = device._dsp || { mode: 'Stereo', os: '1x', mix: 100, inGain: 0, outGain: 0 };
      readout.textContent = (dsp.mode || 'Stereo') + ' · ' + (dsp.os || '1x') + ' · Mix ' + Math.round(dsp.mix != null ? dsp.mix : 100) + '%';

      const { avg, spread } = paramIntensity();
      const t = (now || 0) * 0.0024;
      const lvlObj = readTrackLevel(track);
      const hasAud = !!(lvlObj && lvlObj.active && Number.isFinite(lvlObj.rmsDb));
      const lvl = hasAud ? clamp((lvlObj.rmsDb + 56) / 56, 0.08, 1) : 0;
      const bypass = device.on === false;

      if (st.mode === 'xfer') {
        /* Transfer / Dynamics Curve */
        ctx.strokeStyle = 'rgba(255,255,255,0.18)'; ctx.setLineDash([4, 4]);
        ctx.beginPath(); ctx.moveTo(12, plotH - 12); ctx.lineTo(w - 12, 12); ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
        for (let i = 0; i <= 60; i++) {
          const u = i / 60;
          const x = lerp(12, w - 12, u);
          const shaped = bypass ? u : clamp(Math.pow(u, 1 - avg * 0.35) * (1 - 0.14 * avg * u * u), 0, 1);
          const y = lerp(plotH - 12, 12, shaped);
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = acc; ctx.lineWidth = 2.4; ctx.stroke();
      } else if (st.mode === 'scope') {
        /* Live Post Waveform Scope (only while audio is playing) */
        const mid = plotH / 2;
        if (hasAud) {
          ctx.beginPath();
          for (let x = 0; x <= w; x += 3) {
            const u = (x / w) * Math.PI * 6;
            const pre = Math.sin(u + t * 2) * 0.55 * lvl + Math.sin(u * 2.3 - t) * 0.22 * lvl;
            const post = bypass ? pre : Math.tanh(pre * (1 + avg * 1.4));
            const y = mid - post * (plotH * 0.38);
            if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
          }
          ctx.strokeStyle = acc; ctx.lineWidth = 2.2; ctx.stroke();
        }
      } else if (hasAud) {
        /* Live Post Spectral Analyzer (only while audio is playing) */
        ctx.beginPath();
        for (let x = 0; x <= w; x += 4) {
          const u = x / w;
          const base = (0.48 * Math.exp(-u * 1.4) + 0.18 * Math.sin(u * 12 + t) * 0.25 + 0.16) * lvl;
          const lift = bypass ? 0 : (avg * 0.26 * Math.sin(u * Math.PI) + (dsp.outGain || 0) * 0.012);
          const y = plotH - clamp(base + lift, 0.05, 0.95) * plotH;
          if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = ai; ctx.lineWidth = 2.2; ctx.stroke();
        ctx.lineTo(w, plotH); ctx.lineTo(0, plotH); ctx.closePath();
        ctx.fillStyle = 'rgba(170,158,224,0.16)'; ctx.fill();
      }

      /* Bottom Stereo Phase Correlation bar (-1 .. 0 .. +1) */
      const cy = plotH + 5;
      ctx.fillStyle = 'rgba(255,255,255,0.06)';
      ctx.fillRect(36, cy + 2, w - 72, 8);
      if (hasAud) {
        const corr = clamp(0.76 - spread * 0.25 + Math.sin(t * 1.3) * 0.08, -0.4, 0.98);
        const midX = 36 + (w - 72) / 2;
        const barW = corr * ((w - 72) / 2);
        ctx.fillStyle = corr >= 0 ? ok : acc;
        ctx.fillRect(Math.min(midX, midX + barW), cy + 2, Math.abs(barW), 8);
      }
      ctx.fillStyle = tx; ctx.font = '9px monospace';
      ctx.fillText('−1', 12, cy + 9);
      ctx.fillText('+1', w - 24, cy + 9);
    }

    return {
      canvas: cv,
      draw,
      sync: () => draw(performance.now ? performance.now() : Date.now()),
      cleanup: () => {},
    };
  }

  /* ── 16b. Engine 0.6.0 Stock C LV2 Custom Visualizers ── */
  function readOutPort(device, rx, fallback) {
    const outs = (device && Array.isArray(device.outs)) ? device.outs : [];
    for (let i = 0; i < outs.length; i++) {
      const o = outs[i];
      if (o && rx.test(String(o.n || o.name || o.symbol || ''))) {
        const v = Number(o.v);
        if (Number.isFinite(v)) return v;
      }
    }
    return fallback;
  }

  /* ── 16b-1. HypnoMix Tuner (chromatic note, strobe/needle cents -50..+50, Hz, A4 cal) ── */
  function setupTunerVisualizer(root, track, device, opts) {
    const refPi = findParamIdx(device, /^(Ref\s*Hz|A4|Reference|ref_hz|Calibration)$/i);
    const modePi = findParamIdx(device, /^(Display|Mode|Strobe|display_mode)$/i);
    const tState = (device._svTuner = device._svTuner || { strobe: modePi >= 0 ? Number(device.params[modePi].v) > 0.5 : false });
    const refTag = el('span.sv-tag.mono');
    const strobeBtn = el('button.sv-pill' + (tState.strobe ? '.on' : ''), {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        tState.strobe = !tState.strobe;
        strobeBtn.textContent = tState.strobe ? 'Strobe' : 'Needle';
        strobeBtn.classList.toggle('on', tState.strobe);
        if (modePi >= 0) editParamDiscrete(track, device, modePi, tState.strobe ? 1 : 0, device.name + ' Display', opts);
      },
    }, tState.strobe ? 'Strobe' : 'Needle');
    const calIn = el('input.sv-slider', {
      type: 'range', min: '415', max: '465', step: '0.5',
      value: String(refPi >= 0 ? device.params[refPi].v : 440),
      'aria-label': 'Tuner A4 reference Hz',
      style: { width: '58px' },
      oninput: () => {
        const v = clamp(parseFloat(calIn.value) || 440, 415, 465);
        refTag.textContent = 'A4 ' + v.toFixed(1) + 'Hz';
        if (refPi >= 0) applyParamLive(track, device, refPi, v, opts);
      },
    });
    const cv = el('canvas.sv-canvas.sv-tuner-canvas', { 'aria-label': device.name + ' Chromatic Tuner' });
    root.append(el('div.sv-bar', null, strobeBtn, el('span.sv-spacer'), calIn, refTag), el('div.sv-stage', null, cv));

    function draw(now) {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const refHz = refPi >= 0 ? clamp(Number(device.params[refPi].v) || 440, 415, 465) : 440;
      refTag.textContent = 'A4 ' + refHz.toFixed(1) + 'Hz';
      const hz = readOutPort(device, /^(freq|hz|pitch_hz|detected_hz)$/i, 0);
      const outCents = readOutPort(device, /^(cents|detune|ct)$/i, NaN);
      const hasPitch = hz > 15 && hz < 16000;
      let noteTxt = '—';
      let cents = 0;
      if (hasPitch) {
        const midiF = 69 + 12 * Math.log2(hz / refHz);
        const midi = Math.round(midiF);
        cents = Number.isFinite(outCents) ? clamp(outCents, -50, 50) : clamp((midiF - midi) * 100, -50, 50);
        const names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
        noteTxt = names[((midi % 12) + 12) % 12] + (Math.floor(midi / 12) - 1);
      }
      const inTune = hasPitch && Math.abs(cents) <= 5;
      const ok = cssVar('--ok', '#7cbf8e');
      const warn = cssVar('--warn', '#e0a030');
      const acc = cssVar('--acc', '#e0895d');
      const tx0 = cssVar('--tx0', '#ede6da');
      const tx3 = cssVar('--tx3', '#928d7d');
      const mono = cssVar('--mono', 'monospace');

      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = inTune ? ok : tx0;
      ctx.font = '700 ' + Math.max(18, Math.round(h * 0.28)) + 'px ' + mono;
      ctx.textAlign = 'center';
      ctx.fillText(noteTxt, w * 0.5, Math.round(h * 0.36));

      ctx.fillStyle = tx3;
      ctx.font = '600 9.5px ' + mono;
      ctx.fillText(hasPitch ? (hz.toFixed(1) + ' Hz · ' + (cents >= 0 ? '+' : '') + cents.toFixed(1) + ' ct') : 'Play a note…', w * 0.5, Math.round(h * 0.53));

      const barX = 16, barW = w - 32, barY = Math.round(h * 0.64), barH = 14;
      ctx.fillStyle = 'rgba(255,255,255,0.06)';
      ctx.fillRect(barX, barY, barW, barH);
      ctx.fillStyle = ok;
      ctx.fillRect(barX + barW * 0.5 - 1, barY - 3, 2, barH + 6);

      if (hasPitch) {
        if (tState.strobe) {
          const shift = ((now || 0) * 0.004 * cents) % 24;
          ctx.fillStyle = inTune ? ok : acc;
          for (let x = barX - 24; x < barX + barW + 24; x += 24) {
            const sx = clamp(x + shift, barX, barX + barW);
            const sw = clamp(x + shift + 10, barX, barX + barW) - sx;
            if (sw > 0) ctx.fillRect(sx, barY + 2, sw, barH - 4);
          }
        } else {
          const nx = barX + ((cents + 50) / 100) * barW;
          ctx.fillStyle = inTune ? ok : Math.abs(cents) < 15 ? warn : acc;
          ctx.fillRect(nx - 2, barY - 2, 4, barH + 4);
        }
      }
      ctx.fillStyle = tx3; ctx.font = '600 8px ' + mono;
      ctx.textAlign = 'left'; ctx.fillText('-50', barX, h - 3);
      ctx.textAlign = 'center'; ctx.fillText('0', barX + barW * 0.5, h - 3);
      ctx.textAlign = 'right'; ctx.fillText('+50', barX + barW, h - 3);
      ctx.textAlign = 'left';
    }
    return { canvas: cv, draw, sync: () => draw(performance.now ? performance.now() : Date.now()), cleanup: () => {} };
  }

  /* ── 16b-2. HypnoMix Convolution Reverb (IR preset selector, WAV IR loader via plugin_set_file, Hybrid blend) ── */
  const CONV_IR_PRESETS = ['Room', 'Hall', 'Plate', 'Spring'];
  const CONV_IR_URI = 'urn:hypnomix:conv:ir';
  function setupConvVisualizer(root, track, device, opts) {
    const irPi = findParamIdx(device, /^(IR|IR\s*Preset|Space|ir_preset|Preset)$/i);
    const decayPi = findParamIdx(device, /^(Decay|Time|Length|decay)$/i);
    const hybridPi = findParamIdx(device, /^(Hybrid|Hybrid\s*Blend|hybrid_blend|Algo)$/i);
    const mixPi = findParamIdx(device, /^(Mix|Wet|Dry\/Wet)$/i);
    const cState = (device._svConv = device._svConv || { presetIdx: irPi >= 0 ? clamp(Math.round(Number(device.params[irPi].v) || 0), 0, 3) : 1, irPath: device.irPath || '' });

    const irSel = el('select.sv-pill', {
      'aria-label': 'Convolution IR Preset',
      onchange: (e) => {
        const idx = clamp(parseInt(e.target.value, 10) || 0, 0, CONV_IR_PRESETS.length - 1);
        cState.presetIdx = idx;
        if (irPi >= 0) editParamDiscrete(track, device, irPi, idx, device.name + ' IR', opts);
      },
    }, ...CONV_IR_PRESETS.map((lbl, idx) => el('option', { value: String(idx), selected: idx === cState.presetIdx }, lbl)));

    const loadIrBtn = el('button.sv-pill', {
      type: 'button',
      'data-info': 'Load external WAV impulse response via plugin_set_file (' + CONV_IR_URI + ')',
      onclick: async (e) => {
        e.stopPropagation();
        const path = HX.pickPath ? await HX.pickPath('open') : '';
        if (!path) return;
        cState.irPath = path;
        device.irPath = path;
        if (HX.mcp && HX.mcp.connected && track && device.real) {
          HX.mcp.call('plugin_set_file', { id: track.id, pluginIndex: device.index, property: CONV_IR_URI, path }).catch((err) => {
            HX.toast && HX.toast('IR load failed: ' + ((err && err.message) || err), 3200);
          });
        }
      },
    }, 'Load IR…');

    const infoTag = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-conv-canvas', { 'aria-label': device.name + ' Convolution IR Envelope' });
    root.append(el('div.sv-bar', null, irSel, loadIrBtn, el('span.sv-spacer'), infoTag), el('div.sv-stage', null, cv));

    function draw() {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const decay = clamp(decayPi >= 0 ? Number(device.params[decayPi].v) || 1.2 : 1.2, 0.1, 8);
      const hybrid = clamp(hybridPi >= 0 ? Number(device.params[hybridPi].v) || 0 : 0, 0, 1);
      const mix = clamp(mixPi >= 0 ? (device.params[mixPi].max > 1.5 ? Number(device.params[mixPi].v) / 100 : Number(device.params[mixPi].v)) : 0.35, 0, 1);
      const irName = cState.irPath ? String(cState.irPath).split(/[\\/]/).pop() : CONV_IR_PRESETS[cState.presetIdx];
      infoTag.textContent = irName + ' · Hyb ' + Math.round(hybrid * 100) + '%';

      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : cssVar('--tx3', '#928d7d');
      const ai = cssVar('--ai', '#aa9ee0');
      const midY = h * 0.54;
      ctx.clearRect(0, 0, w, h);
      ctx.beginPath();
      for (let x = 0; x < w; x += 2) {
        const u = x / w;
        const env = Math.exp(-u * (4.2 / Math.max(0.25, decay))) * (0.45 + 0.55 * mix);
        const grain = Math.sin(x * (0.9 + cState.presetIdx * 0.35)) * Math.cos(x * 0.27);
        const amp = env * (h * 0.42) * (0.55 + 0.45 * Math.abs(grain));
        ctx.moveTo(x + 0.5, midY - amp);
        ctx.lineTo(x + 0.5, midY + amp);
      }
      ctx.strokeStyle = acc; ctx.lineWidth = 1.2; ctx.globalAlpha = 0.85; ctx.stroke(); ctx.globalAlpha = 1;

      if (hybrid > 0.01) {
        ctx.beginPath();
        for (let x = 0; x <= w; x += 3) {
          const u = x / w;
          const env = Math.exp(-u * (2.6 / Math.max(0.3, decay))) * hybrid * (h * 0.38);
          const y = midY - env;
          x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.strokeStyle = ai; ctx.lineWidth = 1.6; ctx.stroke();
      }
    }
    return { canvas: cv, draw, sync: () => draw(), cleanup: () => {} };
  }

  /* ── 16b-3. HypnoMix Synth (Dual Osc + Filter curve + Amp/Mod ADSR + 5D MPE badge) ── */
  function setupSynthVisualizer(root, track, device) {
    const cutPi = findParamIdx(device, /^(Filter\s*Cutoff|Cutoff|filter_cutoff)$/i);
    const resPi = findParamIdx(device, /^(Filter\s*Res|Resonance|filter_res)$/i);
    const mixPi = findParamIdx(device, /^(Osc\s*Mix|osc_mix|Mix)$/i);
    const aPi = findParamIdx(device, /^(Amp\s*A|Attack|amp_a)$/i);
    const dPi = findParamIdx(device, /^(Amp\s*D|Decay|amp_d)$/i);
    const sPi = findParamIdx(device, /^(Amp\s*S|Sustain|amp_s)$/i);
    const rPi = findParamIdx(device, /^(Amp\s*R|Release|amp_r)$/i);
    const mpeBadge = el('span.sv-pill.on', { title: '5D MPE: per-note pitch bend, pressure, slide, strike & lift' }, '5D MPE');
    const infoTag = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-synth-canvas', { 'aria-label': device.name + ' Dual Osc, Filter & ADSR' });
    root.append(el('div.sv-bar', null, el('span.sv-tag', null, 'DUAL OSC'), mpeBadge, el('span.sv-spacer'), infoTag), el('div.sv-stage', null, cv));

    function draw() {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const cutoff = clamp(cutPi >= 0 ? Number(device.params[cutPi].v) || 4200 : 4200, 20, 20000);
      const res = clamp(resPi >= 0 ? Number(device.params[resPi].v) || 0.2 : 0.2, 0, 0.98);
      const oscMix = clamp(mixPi >= 0 ? Number(device.params[mixPi].v) : 0.5, 0, 1);
      const a = clamp(aPi >= 0 ? Number(device.params[aPi].v) : 0.05, 0.005, 2);
      const d = clamp(dPi >= 0 ? Number(device.params[dPi].v) : 0.25, 0.01, 2);
      const s = clamp(sPi >= 0 ? Number(device.params[sPi].v) : 0.7, 0, 1);
      const r = clamp(rPi >= 0 ? Number(device.params[rPi].v) : 0.3, 0.01, 2);
      infoTag.textContent = fmtFreq(cutoff) + ' · Osc ' + Math.round((1 - oscMix) * 100) + '/' + Math.round(oscMix * 100);

      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : cssVar('--tx3', '#928d7d');
      const ai = cssVar('--ai', '#aa9ee0');
      const ok = cssVar('--ok', '#7cbf8e');
      ctx.clearRect(0, 0, w, h);

      /* Left third: Dual Osc composite wave */
      const w1 = w * 0.32;
      ctx.beginPath();
      for (let x = 2; x < w1; x += 2) {
        const ph = ((x - 2) / Math.max(1, w1 - 4)) * 2;
        const saw = 2 * (ph - Math.floor(ph + 0.5));
        const sq = Math.sin(ph * Math.PI * 2) >= 0 ? 0.85 : -0.85;
        const y = h * 0.5 - (saw * (1 - oscMix) + sq * oscMix) * (h * 0.32);
        x === 2 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.strokeStyle = ok; ctx.lineWidth = 1.5; ctx.stroke();

      /* Middle third: Filter curve */
      const f0 = w * 0.35, fw = w * 0.3;
      ctx.beginPath();
      for (let i = 0; i <= 32; i++) {
        const u = i / 32;
        const f = 20 * Math.pow(1000, u);
        const ratio = f / cutoff;
        const mag = 1 / Math.sqrt(Math.pow(1 - ratio * ratio, 2) + Math.pow(ratio / Math.max(0.5, 1 + res * 6), 2));
        const db = clamp(20 * Math.log10(Math.max(1e-4, mag)), -24, 15);
        const y = h * 0.52 - (db / 24) * (h * 0.38);
        const x = f0 + u * fw;
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.strokeStyle = acc; ctx.lineWidth = 1.8; ctx.stroke();

      /* Right third: Amp ADSR envelope */
      const e0 = w * 0.68, ew = w * 0.3, bot = h - 10, top = 12;
      const tot = a + d + 0.4 + r;
      const xa = e0 + (a / tot) * ew;
      const xd = xa + (d / tot) * ew;
      const xs = xd + (0.4 / tot) * ew;
      const xr = e0 + ew;
      const ys = bot - s * (bot - top);
      ctx.beginPath();
      ctx.moveTo(e0, bot); ctx.lineTo(xa, top); ctx.lineTo(xd, ys); ctx.lineTo(xs, ys); ctx.lineTo(xr, bot);
      ctx.strokeStyle = ai; ctx.lineWidth = 1.6; ctx.stroke();
    }
    return { canvas: cv, draw, sync: () => draw(), cleanup: () => {} };
  }

  /* ── 16b-4. HypnoMix Looper (Rec/Play/Overdub/Clear/Undo/Reverse/Speed + rotating phase wheel) ── */
  const LOOPER_STATES = ['Stop', 'Rec', 'Play', 'Overdub'];
  function setupLooperVisualizer(root, track, device, opts) {
    const statePi = findParamIdx(device, /^(State|Transport|Mode|state)$/i);
    const revPi = findParamIdx(device, /^(Reverse|Rev|reverse)$/i);
    const speedPi = findParamIdx(device, /^(Speed|Rate|speed)$/i);
    const clearPi = findParamIdx(device, /^(Clear|clear)$/i);
    const undoPi = findParamIdx(device, /^(Undo|undo)$/i);
    const lState = (device._svLooper = device._svLooper || {
      state: statePi >= 0 ? clamp(Math.round(Number(device.params[statePi].v) || 0), 0, 3) : 0,
      reverse: revPi >= 0 ? Number(device.params[revPi].v) > 0.5 : false,
      speed: speedPi >= 0 ? Number(device.params[speedPi].v) || 1 : 1,
    });
    const setLoopState = (stIdx) => {
      lState.state = stIdx;
      if (statePi >= 0) editParamDiscrete(track, device, statePi, stIdx, device.name + ' ' + LOOPER_STATES[stIdx], opts);
      syncBtns();
    };
    const mkStBtn = (lbl, idx) => el('button.sv-pill' + (lState.state === idx ? '.on' : ''), {
      type: 'button',
      onclick: (e) => { e.stopPropagation(); setLoopState(idx); },
    }, lbl);
    const bRec = mkStBtn('Rec', 1);
    const bPlay = mkStBtn('Play', 2);
    const bDub = mkStBtn('Overdub', 3);
    const bClr = el('button.sv-pill', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        lState.state = 0;
        if (clearPi >= 0) editParamDiscrete(track, device, clearPi, 1, device.name + ' Clear', opts);
        else if (statePi >= 0) editParamDiscrete(track, device, statePi, 0, device.name + ' Stop', opts);
        syncBtns();
      },
    }, 'Clear');
    const bUndo = el('button.sv-pill', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        if (undoPi >= 0) editParamDiscrete(track, device, undoPi, 1, device.name + ' Undo', opts);
      },
    }, 'Undo');
    const bRev = el('button.sv-pill' + (lState.reverse ? '.on' : ''), {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        lState.reverse = !lState.reverse;
        if (revPi >= 0) editParamDiscrete(track, device, revPi, lState.reverse ? 1 : 0, device.name + ' Reverse', opts);
        syncBtns();
      },
    }, 'Rev');
    function syncBtns() {
      bRec.classList.toggle('on', lState.state === 1);
      bPlay.classList.toggle('on', lState.state === 2);
      bDub.classList.toggle('on', lState.state === 3);
      bRev.classList.toggle('on', !!lState.reverse);
    }
    const cv = el('canvas.sv-canvas.sv-looper-canvas', { 'aria-label': device.name + ' Phase Wheel' });
    root.append(el('div.sv-bar', null, bRec, bPlay, bDub, bClr, bUndo, bRev), el('div.sv-stage', null, cv));

    function draw(now) {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const spd = speedPi >= 0 ? clamp(Number(device.params[speedPi].v) || 1, 0.25, 4) : lState.speed;
      const rad = Math.max(14, Math.min(w, h) * 0.36);
      const cx = w * 0.5, cy = h * 0.5;
      const col = lState.state === 1 ? cssVar('--bad', '#e2705f') : lState.state === 3 ? cssVar('--warn', '#e0a030') : lState.state === 2 ? cssVar('--ok', '#7cbf8e') : cssVar('--tx3', '#928d7d');
      const dir = lState.reverse ? -1 : 1;
      const phase = lState.state > 0 ? (((now || 0) * 0.0012 * spd * dir) % (Math.PI * 2)) : 0;

      ctx.clearRect(0, 0, w, h);
      ctx.strokeStyle = cssVar('--grid2', 'rgba(255,255,255,0.12)');
      ctx.lineWidth = 4;
      ctx.beginPath(); ctx.arc(cx, cy, rad, 0, Math.PI * 2); ctx.stroke();

      ctx.strokeStyle = col;
      ctx.lineWidth = 4;
      ctx.beginPath(); ctx.arc(cx, cy, rad, -Math.PI / 2, -Math.PI / 2 + ((phase % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2)); ctx.stroke();

      ctx.fillStyle = col;
      ctx.font = '700 10px ' + cssVar('--mono', 'monospace');
      ctx.textAlign = 'center';
      ctx.fillText(LOOPER_STATES[lState.state].toUpperCase() + (lState.reverse ? ' ↺' : '') + ' · ' + spd.toFixed(2) + '×', cx, cy + 4);
      ctx.textAlign = 'left';
    }
    return { canvas: cv, draw, sync: () => { syncBtns(); draw(performance.now ? performance.now() : Date.now()); }, cleanup: () => {} };
  }

  /* ── 16b-5. HypnoMix Shifter (Pitch / Frequency / Ring Mod visualizer) ── */
  const SHIFTER_MODES = ['Pitch', 'Freq', 'Ring'];
  function setupShifterVisualizer(root, track, device, opts) {
    const modePi = findParamIdx(device, /^(Mode|mode)$/i);
    const coarsePi = findParamIdx(device, /^(Coarse|Semi|Semitones|Pitch|coarse)$/i);
    const freqPi = findParamIdx(device, /^(Freq|Frequency|Shift\s*Hz|freq_hz)$/i);
    const sState = (device._svShifter = device._svShifter || { mode: modePi >= 0 ? clamp(Math.round(Number(device.params[modePi].v) || 0), 0, 2) : 0 });
    const modeBtn = el('button.sv-pill.on', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        sState.mode = (sState.mode + 1) % SHIFTER_MODES.length;
        modeBtn.textContent = SHIFTER_MODES[sState.mode];
        if (modePi >= 0) editParamDiscrete(track, device, modePi, sState.mode, device.name + ' Mode', opts);
      },
    }, SHIFTER_MODES[sState.mode]);
    const infoTag = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-shifter-canvas', { 'aria-label': device.name + ' Pitch & Frequency Shift' });
    root.append(el('div.sv-bar', null, modeBtn, el('span.sv-spacer'), infoTag), el('div.sv-stage', null, cv));
    function draw() {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const semi = coarsePi >= 0 ? Number(device.params[coarsePi].v) || 0 : 0;
      const hz = freqPi >= 0 ? Number(device.params[freqPi].v) || 0 : 0;
      infoTag.textContent = sState.mode === 0 ? ((semi >= 0 ? '+' : '') + semi.toFixed(1) + ' st') : ((hz >= 0 ? '+' : '') + Math.round(hz) + ' Hz');
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : cssVar('--tx3', '#928d7d');
      const ai = cssVar('--ai', '#aa9ee0');
      ctx.clearRect(0, 0, w, h);
      const shiftPx = sState.mode === 0 ? (semi / 24) * (w * 0.35) : (clamp(hz / 1000, -1, 1)) * (w * 0.35);
      for (let i = 1; i <= 7; i++) {
        const bx = (i / 8) * w;
        const bh = (h * 0.65) * Math.exp(-i * 0.16);
        ctx.fillStyle = 'rgba(255,255,255,0.16)';
        ctx.fillRect(bx - 2, h - 8 - bh, 4, bh);
        const sx = clamp(bx + shiftPx, 6, w - 6);
        ctx.fillStyle = sState.mode === 2 ? ai : acc;
        ctx.fillRect(sx - 2, h - 8 - bh * 0.85, 4, bh * 0.85);
      }
    }
    return { canvas: cv, draw, sync: () => draw(), cleanup: () => {} };
  }

  /* ── 16b-6. HypnoMix Auto Pan (L/R phase-offset LFO waves) ── */
  function setupAutoPanVisualizer(root, track, device) {
    const amtPi = findParamIdx(device, /^(Amount|Depth|amount)$/i);
    const phasePi = findParamIdx(device, /^(Phase|phase)$/i);
    const ratePi = findParamIdx(device, /^(Rate|Rate\s*Hz|rate_hz)$/i);
    const infoTag = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-autopan-canvas', { 'aria-label': device.name + ' Stereo L/R LFO' });
    root.append(el('div.sv-bar', null, el('span.sv-tag', null, 'AUTO PAN'), el('span.sv-spacer'), infoTag), el('div.sv-stage', null, cv));
    function draw(now) {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const amt = clamp(amtPi >= 0 ? (device.params[amtPi].max > 1.5 ? Number(device.params[amtPi].v) / 100 : Number(device.params[amtPi].v)) : 0.5, 0, 1);
      const phDeg = clamp(phasePi >= 0 ? Number(device.params[phasePi].v) : 180, 0, 360);
      const rate = clamp(ratePi >= 0 ? Number(device.params[ratePi].v) || 2 : 2, 0.05, 20);
      infoTag.textContent = Math.round(amt * 100) + '% · ' + Math.round(phDeg) + '°';
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : cssVar('--tx3', '#928d7d');
      const rCol = '#5cc8d8';
      const t = (now || 0) * 0.002 * Math.min(4, rate);
      ctx.clearRect(0, 0, w, h);
      const drawCh = (phaseRad, col) => {
        ctx.beginPath();
        for (let x = 0; x <= w; x += 2) {
          const u = (x / w) * Math.PI * 4 + t + phaseRad;
          const y = h * 0.5 - Math.sin(u) * amt * (h * 0.36);
          x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.strokeStyle = col; ctx.lineWidth = 1.7; ctx.stroke();
      };
      drawCh(0, acc);
      drawCh((phDeg * Math.PI) / 180, rCol);
    }
    return { canvas: cv, draw, sync: () => draw(performance.now ? performance.now() : Date.now()), cleanup: () => {} };
  }

  /* ── 16b-7. HypnoMix Drum Buss (Drive/Crunch/Transients/Boom sub resonator) ── */
  const DRUMBUSS_DRIVES = ['Soft', 'Med', 'Hard'];
  function setupDrumBussVisualizer(root, track, device, opts) {
    const dtPi = findParamIdx(device, /^(Drive\s*Type|drive_type)$/i);
    const drivePi = findParamIdx(device, /^(Drive|drive)$/i);
    const boomPi = findParamIdx(device, /^(Boom|boom)$/i);
    const boomFreqPi = findParamIdx(device, /^(Boom\s*Freq|Freq|boom_freq)$/i);
    const transPi = findParamIdx(device, /^(Transients|Transient|transients)$/i);
    const dbState = (device._svDrumBuss = device._svDrumBuss || { driveType: dtPi >= 0 ? clamp(Math.round(Number(device.params[dtPi].v) || 0), 0, 2) : 0 });
    const driveBtn = el('button.sv-pill.on', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        dbState.driveType = (dbState.driveType + 1) % DRUMBUSS_DRIVES.length;
        driveBtn.textContent = DRUMBUSS_DRIVES[dbState.driveType];
        if (dtPi >= 0) editParamDiscrete(track, device, dtPi, dbState.driveType, device.name + ' Drive Type', opts);
      },
    }, DRUMBUSS_DRIVES[dbState.driveType]);
    const infoTag = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-drumbuss-canvas', { 'aria-label': device.name + ' Drive & Boom Response' });
    root.append(el('div.sv-bar', null, driveBtn, el('span.sv-spacer'), infoTag), el('div.sv-stage', null, cv));
    function draw() {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const drive = clamp(drivePi >= 0 ? Number(device.params[drivePi].v) || 0.2 : 0.2, 0, 1);
      const boom = clamp(boomPi >= 0 ? Number(device.params[boomPi].v) || 0 : 0, 0, 1);
      const boomHz = clamp(boomFreqPi >= 0 ? Number(device.params[boomFreqPi].v) || 55 : 55, 30, 110);
      const trans = clamp(transPi >= 0 ? Number(device.params[transPi].v) || 0 : 0, -1, 1);
      infoTag.textContent = 'Boom ' + Math.round(boomHz) + 'Hz (' + Math.round(boom * 100) + '%) · Tr ' + (trans >= 0 ? '+' : '') + Math.round(trans * 100) + '%';
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : cssVar('--tx3', '#928d7d');
      const ok = cssVar('--ok', '#7cbf8e');
      ctx.clearRect(0, 0, w, h);
      /* Boom resonant peak on low frequency curve + Drive saturation arc */
      ctx.beginPath();
      const bx = freqToX(boomHz, w);
      for (let x = 0; x <= w; x += 2) {
        const d = (x - bx) / 16;
        const peak = boom * Math.exp(-d * d) * (h * 0.45);
        const y = h * 0.72 - peak;
        x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.strokeStyle = ok; ctx.lineWidth = 1.8; ctx.stroke();
      ctx.beginPath();
      const k = 1 + drive * (2.5 + dbState.driveType * 2.5);
      for (let i = 0; i <= 40; i++) {
        const u = (i / 40) * 2 - 1;
        const y = h * 0.5 - Math.tanh(u * k) / Math.tanh(k) * (h * 0.34);
        const x = w * 0.55 + (i / 40) * (w * 0.4);
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.strokeStyle = acc; ctx.lineWidth = 1.8; ctx.stroke();
    }
    return { canvas: cv, draw, sync: () => draw(), cleanup: () => {} };
  }

  /* ── 16b-8. HypnoMix Vocoder (4–40 band formant filterbank bars) ── */
  const VOCODER_CARRIERS = ['Noise', 'External', 'Pitch', 'Modulator'];
  function setupVocoderVisualizer(root, track, device, opts) {
    const carPi = findParamIdx(device, /^(Carrier|carrier)$/i);
    const bandsPi = findParamIdx(device, /^(Bands|bands)$/i);
    const formantPi = findParamIdx(device, /^(Formant|formant)$/i);
    const depthPi = findParamIdx(device, /^(Depth|depth)$/i);
    const vState = (device._svVocoder = device._svVocoder || { carrier: carPi >= 0 ? clamp(Math.round(Number(device.params[carPi].v) || 0), 0, 3) : 0 });
    const carBtn = el('button.sv-pill.on', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        vState.carrier = (vState.carrier + 1) % VOCODER_CARRIERS.length;
        carBtn.textContent = VOCODER_CARRIERS[vState.carrier];
        if (carPi >= 0) editParamDiscrete(track, device, carPi, vState.carrier, device.name + ' Carrier', opts);
      },
    }, VOCODER_CARRIERS[vState.carrier]);
    const infoTag = el('span.sv-tag.mono');
    const cv = el('canvas.sv-canvas.sv-vocoder-canvas', { 'aria-label': device.name + ' Vocoder Filterbank' });
    root.append(el('div.sv-bar', null, carBtn, el('span.sv-spacer'), infoTag), el('div.sv-stage', null, cv));
    function draw(now) {
      if (!cv.isConnected) return;
      const { w, h } = stageSize(cv, 240, 110);
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;
      const nBands = clamp(Math.round(bandsPi >= 0 ? Number(device.params[bandsPi].v) || 20 : 20), 4, 40);
      const formant = clamp(formantPi >= 0 ? Number(device.params[formantPi].v) || 0 : 0, -24, 24);
      const depth = clamp(depthPi >= 0 ? Number(device.params[depthPi].v) || 1 : 1, 0, 2);
      infoTag.textContent = nBands + ' bands · Fmt ' + (formant >= 0 ? '+' : '') + formant.toFixed(1) + 'st';
      const acc = device.on !== false ? cssVar('--acc', '#e0895d') : cssVar('--tx3', '#928d7d');
      const lvl = readTrackLevel(track);
      const activeScale = lvl.active ? clamp((lvl.rmsDb + 54) / 48, 0.25, 1) : 0.32;
      const t = (now || 0) * 0.004;
      ctx.clearRect(0, 0, w, h);
      const gap = 2;
      const bw = Math.max(2, (w - 12 - gap * (nBands - 1)) / nBands);
      for (let i = 0; i < nBands; i++) {
        const u = i / Math.max(1, nBands - 1);
        const shift = clamp(u - formant / 48, 0, 1);
        const env = (0.35 + 0.55 * Math.exp(-Math.pow((shift - 0.35) * 4.5, 2)) + 0.3 * Math.exp(-Math.pow((shift - 0.72) * 5.2, 2)))
          * (lvl.active ? (0.85 + 0.15 * Math.sin(t + i * 0.7)) : 1) * activeScale * clamp(depth, 0.2, 1.4);
        const bh = clamp(env * (h - 14), 3, h - 10);
        const bx = 6 + i * (bw + gap);
        ctx.fillStyle = acc;
        ctx.globalAlpha = 0.55 + 0.4 * (bh / Math.max(1, h - 10));
        ctx.fillRect(bx, h - 6 - bh, bw, bh);
      }
      ctx.globalAlpha = 1;
    }
    return { canvas: cv, draw, sync: () => draw(performance.now ? performance.now() : Date.now()), cleanup: () => {} };
  }

  /* ── 17. Public Mount API ── */
  function mount(containerEl, track, device, opts) {
    if (!containerEl || !device) return null;
    const kind = (opts && opts.allowFallback) ? classifyForPopup(device) : classify(device);
    if (!kind) return null;

    const expanded = !!(opts && opts.expanded);
    const root = el('div.sv-root.sv-' + kind + (expanded ? '.sv-expanded' : ''), {
      'data-sv-kind': kind,
    });

    let impl;
    switch (kind) {
      case 'eq': impl = setupEqVisualizer(root, track, device, opts); break;
      case 'comp': impl = setupCompVisualizer(root, track, device, opts); break;
      case 'filter': impl = setupFilterVisualizer(root, track, device, opts); break;
      case 'reverb': impl = setupReverbVisualizer(root, track, device, opts); break;
      case 'delay': impl = setupDelayVisualizer(root, track, device, opts); break;
      case 'saturator': impl = setupSaturatorVisualizer(root, track, device, opts); break;
      case 'mod': impl = setupModVisualizer(root, track, device, opts); break;
      case 'utility': impl = setupUtilityVisualizer(root, track, device, opts); break;
      case 'entrancer': impl = setupEntrancerVisualizer(root, track, device, opts); break;
      case 'turnaround': impl = setupTurnaroundVisualizer(root, track, device, opts); break;
      case 'deess': impl = setupDeesserVisualizer(root, track, device, opts); break;
      case 'instrument': impl = setupInstrumentVisualizer(root, track, device, opts); break;
      case 'tuner': impl = setupTunerVisualizer(root, track, device, opts); break;
      case 'conv': impl = setupConvVisualizer(root, track, device, opts); break;
      case 'synth': impl = setupSynthVisualizer(root, track, device, opts); break;
      case 'looper': impl = setupLooperVisualizer(root, track, device, opts); break;
      case 'shifter': impl = setupShifterVisualizer(root, track, device, opts); break;
      case 'autopan': impl = setupAutoPanVisualizer(root, track, device, opts); break;
      case 'drumbuss': impl = setupDrumBussVisualizer(root, track, device, opts); break;
      case 'vocoder': impl = setupVocoderVisualizer(root, track, device, opts); break;
      case 'generic': impl = setupGenericPluginVisualizer(root, track, device, opts); break;
      default: return null;
    }

    containerEl.append(root);
    if (typeof HX.watchVisible === 'function' && impl.canvas) HX.watchVisible(impl.canvas);

    let destroyed = false;
    const inst = {
      kind,
      el: root,
      canvas: impl.canvas,
      track,
      device,
      draw: impl.draw,
      /* one device with half-sent state must not stop the redraw of the rest of the chain */
      sync: () => { if (!destroyed && impl.sync) { try { impl.sync(); } catch (e) { if (HX.log) HX.log('warn', 'visualizer ' + kind + ': ' + (e && e.message)); } } },
      destroy: () => {
        if (destroyed) return;
        destroyed = true;
        mounted.delete(inst);
        if (typeof HX.unwatchVisible === 'function' && impl.canvas) HX.unwatchVisible(impl.canvas);
        if (impl.cleanup) impl.cleanup();
        if (root.parentNode) root.parentNode.removeChild(root);
        stopRafIfEmpty();
      },
    };

    mounted.add(inst);
    /* Immediate initial paint so first frame is never blank */
    try { impl.draw(typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now(), 1 / 60); } catch (e) {}
    ensureRaf();

    /* a redraw asked for from outside (the panel was resized or opened): draw now, and look again whether to animate */
    const syncAndWake = () => { inst._stale = false; inst.sync(); if (!destroyed && rafHandle == null) ensureRaf(); };
    return { el: root, kind, destroy: inst.destroy, sync: syncAndWake };
  }

  HX.stockVis = {
    activeCount: () => mounted.size,
    loopRunning: () => rafHandle != null,      /* the shared animation loop is scheduled right now */
    halfRate: () => svHalfRate,
    wake: () => wakeVisLoop(),
    classify,
    classifyForPopup,
    turnaroundWindows,
    mount,
    openExpandedEq,
    closeExpandedEq,
    /* Pure DSP math & helpers exported for verification and reuse */
    biquadDb,
    sumEqDb,
    effectiveBandQ,
    freqToNote,
    compTransferDb,
    compGainReductionDb,
    waveshape,
    freqToX,
    xToFreq,
    dbToY,
    yToDb,
    extractEqBands,
    isHxEq8,
    isLegacyMonoAceEq,
    LEGACY_EQ_TIP,
    CONV_IR_URI,
    EQ_TYPES,
    EQ_MODES,
    get mountedCount() { return mounted.size; },
    get rafActive() { return rafHandle != null; },
  };
})();
