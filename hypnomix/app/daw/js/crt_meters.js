/* HypnoMix · P31 Phosphor CRT Metering & Scope Widget (window.HX.crtMeters)
   Clean-room hardware craft decorator & reusable P31 green phosphor CRT scope/FFT/VU meter
   for synth and FX device cards. Strict CSP-safe DOM construction (createElement + addEventListener only)
   and single shared requestAnimationFrame loop across all mounted widgets. */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});
  const LS_KEY = 'hx.hwCraft';
  const MODES = ['scope', 'fft', 'vu'];
  const MODE_LABELS = { scope: 'SCOPE', fft: 'FFT', vu: 'VU' };

  /* Dark themes get the green P31 phosphor; light themes (Light, Paper, Session Classic) get a flat
     studio-silver well with cobalt bars so the Light screen never shows harsh black boxes. */
  const _backdropCache = new Map();
  const _scanlineCache = new Map();
  const LIGHT_THEMES = { light: 1, paper: 1, 'session-classic': 1 };
  let P31_BG = '#050d08';
  let P31_BG_EDGE = '#020704';
  let P31_BG_CORE = '#091a0f';
  let P31_GRID = '#1a5c32';
  let P31_CORE = '#4dff88';
  let P31_HOT = '#a8ffc4';
  let P31_CLIP = '#ff4444';
  let P31_TRACK = 'rgba(26, 92, 50, 0.28)';
  let P31_TICK = 'rgba(26, 92, 50, 0.65)';
  let P31_SCAN = 'rgba(0, 0, 0, 0.22)';
  let paletteKey = '';
  function syncCrtPalette() {
    const ds = (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset) || {};
    const t = ds.theme || 'dark';
    /* DAW layouts (GB-style, Logic, ...) keep their own dark palette in every theme */
    const light = !!LIGHT_THEMES[t] && (!ds.emulator || ds.emulator === 'default');
    const key = light ? 'light' : 'dark';
    if (key === paletteKey) return false;
    paletteKey = key;
    if (light) {
      P31_BG = '#eef2f7'; P31_BG_EDGE = '#e3e8f0'; P31_BG_CORE = '#f6f8fb';
      P31_GRID = '#8a9ab0'; P31_CORE = '#0284c7'; P31_HOT = '#0369a1'; P31_CLIP = '#dc2626';
      P31_TRACK = 'rgba(30, 45, 75, 0.08)'; P31_TICK = 'rgba(30, 45, 75, 0.20)'; P31_SCAN = 'rgba(0, 0, 0, 0)';
    } else {
      P31_BG = '#050d08'; P31_BG_EDGE = '#020704'; P31_BG_CORE = '#091a0f';
      P31_GRID = '#1a5c32'; P31_CORE = '#4dff88'; P31_HOT = '#a8ffc4'; P31_CLIP = '#ff4444';
      P31_TRACK = 'rgba(26, 92, 50, 0.28)'; P31_TICK = 'rgba(26, 92, 50, 0.65)'; P31_SCAN = 'rgba(0, 0, 0, 0.22)';
    }
    _backdropCache.clear();
    _scanlineCache.clear();
    return true;
  }

  const clamp = (v, a, b) => (!Number.isFinite(v) ? a : v < a ? a : v > b ? b : v);
  const lerp = (a, b, t) => a + (b - a) * t;

  /* ── Enable / Disable Persistence ── */
  function readStoredEnabled() {
    try {
      if (typeof localStorage !== 'undefined') {
        const v = localStorage.getItem(LS_KEY);
        if (v === '0' || v === 'false') return false;
        if (v === '1' || v === 'true') return true;
      }
    } catch (_) {}
    return true;
  }

  let hwCraftEnabled = readStoredEnabled();

  function syncHtmlFlag(on) {
    try {
      const root = typeof document !== 'undefined' && document.documentElement;
      if (!root) return;
      const val = on ? '1' : '0';
      if (root.dataset) root.dataset.hwCraft = val;
      if (typeof root.setAttribute === 'function') root.setAttribute('data-hw-craft', val);
    } catch (_) {}
  }

  function isEnabled() {
    try {
      if (typeof localStorage !== 'undefined') {
        const v = localStorage.getItem(LS_KEY);
        if (v === '0' || v === 'false') return false;
        if (v === '1' || v === 'true') return true;
      }
    } catch (_) {}
    return hwCraftEnabled;
  }

  function setEnabled(bool) {
    hwCraftEnabled = !!bool;
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(LS_KEY, hwCraftEnabled ? '1' : '0');
      }
    } catch (_) {}
    syncHtmlFlag(hwCraftEnabled);
    if (hwCraftEnabled) {
      for (const inst of mounted) {
        if (inst.sync) inst.sync();
      }
      ensureRaf();
    }
    if (typeof HX.emit === 'function') HX.emit('hwCraft', hwCraftEnabled);
    return hwCraftEnabled;
  }

  syncHtmlFlag(hwCraftEnabled);

  /* ── Safe CSP-compliant DOM Element Builder ── */
  function el(sel, attrs, ...kids) {
    if (typeof HX.h === 'function') {
      const safeAttrs = attrs ? Object.assign({}, attrs) : null;
      if (safeAttrs && 'html' in safeAttrs) delete safeAttrs.html;
      return HX.h(sel, safeAttrs, ...kids);
    }
    const m = String(sel || 'div').match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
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
            if (sk.startsWith('--') && node.style.setProperty) node.style.setProperty(sk, String(v[sk]));
            else node.style[sk] = String(v[sk]);
          }
        } else if (k.startsWith('on') && typeof v === 'function') {
          node.addEventListener(k.slice(2), v);
        } else if (k === 'text') {
          node.textContent = String(v);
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

  /* ── Safe Canvas & Finite Coordinate Guards ── */
  function guardCtxPaths(ctx) {
    if (!ctx || ctx._hxCrtSafePath) return ctx;
    try {
      const origMoveTo = typeof ctx.moveTo === 'function' ? ctx.moveTo.bind(ctx) : null;
      const origLineTo = typeof ctx.lineTo === 'function' ? ctx.lineTo.bind(ctx) : null;
      const origArc = typeof ctx.arc === 'function' ? ctx.arc.bind(ctx) : null;
      const origFillRect = typeof ctx.fillRect === 'function' ? ctx.fillRect.bind(ctx) : null;
      const origStrokeRect = typeof ctx.strokeRect === 'function' ? ctx.strokeRect.bind(ctx) : null;
      const origFillText = typeof ctx.fillText === 'function' ? ctx.fillText.bind(ctx) : null;
      if (origMoveTo) ctx.moveTo = (x, y) => { if (Number.isFinite(x) && Number.isFinite(y)) origMoveTo(x, y); };
      if (origLineTo) ctx.lineTo = (x, y) => { if (Number.isFinite(x) && Number.isFinite(y)) origLineTo(x, y); };
      if (origArc) {
        ctx.arc = (x, y, r, s, e, ccw) => {
          if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(r) && r >= 0 && Number.isFinite(s) && Number.isFinite(e)) {
            origArc(x, y, r, s, e, ccw);
          }
        };
      }
      if (origFillRect) {
        ctx.fillRect = (x, y, w, h) => {
          if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(w) && Number.isFinite(h)) {
            origFillRect(x, y, w, h);
          }
        };
      }
      if (origStrokeRect) {
        ctx.strokeRect = (x, y, w, h) => {
          if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(w) && Number.isFinite(h)) {
            origStrokeRect(x, y, w, h);
          }
        };
      }
      if (origFillText) {
        ctx.fillText = (text, x, y, maxW) => {
          if (Number.isFinite(x) && Number.isFinite(y)) {
            if (maxW !== undefined && Number.isFinite(maxW)) origFillText(text, x, y, maxW);
            else origFillText(text, x, y);
          }
        };
      }
      ctx._hxCrtSafePath = true;
    } catch (_) {}
    return ctx;
  }

  function fitCanvas(cv, w, h) {
    const safeW = Math.max(1, Math.round(Number.isFinite(w) ? w : 112));
    const safeH = Math.max(1, Math.round(Number.isFinite(h) ? h : 64));
    const dpr = clamp((typeof window !== 'undefined' && Number(window.devicePixelRatio)) || 1, 1, 2);
    const targetW = Math.round(safeW * dpr);
    const targetH = Math.round(safeH * dpr);
    if (cv.width !== targetW || cv.height !== targetH) {
      cv.width = targetW;
      cv.height = targetH;
    }
    const ctx = cv.getContext && cv.getContext('2d');
    if (!ctx) return null;
    if (typeof ctx.setTransform === 'function') ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return guardCtxPaths(ctx);
  }

  /* ── Signal & Ballistics Reader ── */
  function dbToNorm(db) {
    if (!Number.isFinite(db) || db <= -72) return 0;
    if (db >= 6) return 1;
    if (db >= 0) return clamp(0.86 + (db / 6) * 0.14, 0, 1);
    return clamp(((db + 72) / 72) * 0.86, 0, 0.86);
  }

  function hashStr(s) {
    const str = String(s || 'crt');
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return (h >>> 0) % 997;
  }

  function lookupTrackMeter(track) {
    if (track && track.meter && typeof track.meter === 'object') return track.meter;
    const tid = track && track.id;
    if (tid != null) {
      if (HX.meters) {
        if (typeof HX.meters.get === 'function') {
          const m = HX.meters.get(tid);
          if (m) return m;
        } else if (HX.meters[tid]) {
          return HX.meters[tid];
        }
      }
      if (HX.liveMeters && HX.liveMeters[tid]) return HX.liveMeters[tid];
      const tracks = HX.S && HX.S.session && HX.S.session.tracks;
      if (Array.isArray(tracks)) {
        const found = tracks.find((t) => t && t.id === tid && t.meter);
        if (found) return found.meter;
      }
    }
    return null;
  }

  function readDeviceOutsLevel(device) {
    const outs = device && Array.isArray(device.outs) ? device.outs : null;
    if (!outs || !outs.length) return null;
    let bestNorm = 0;
    let found = false;
    let peakDb = -96;
    for (let i = 0; i < outs.length; i++) {
      const o = outs[i];
      if (!o) continue;
      const val = Number(o.v);
      if (!Number.isFinite(val)) continue;
      const name = String(o.n || '').toLowerCase();
      const unit = String(o.unit || '').toLowerCase();
      if (/latency/.test(name)) continue;
      if (unit === 'db' || /db/.test(name) || val < 0) {
        const n = dbToNorm(val);
        if (n > bestNorm) bestNorm = n;
        if (val > peakDb) peakDb = val;
        found = true;
      } else if (/level|peak|rms|vu|out|meter|amp|env/.test(name) && val >= 0 && val <= 2) {
        const n = clamp(val, 0, 1);
        if (n > bestNorm) bestNorm = n;
        found = true;
      }
    }
    return found ? { norm: bestNorm, peakDb } : null;
  }

  function readLiveSpectrum(track, device) {
    if (HX.liveDevices && HX.liveDevices.tapState && track && device) {
      const key = track.id + '/' + (device.real ? device.index : device.id);
      const st = typeof HX.liveDevices.tapState.get === 'function' ? HX.liveDevices.tapState.get(key) : null;
      if (st && st.kind === 'spectrum') {
        const arr = Array.isArray(st.post) && st.post.length ? st.post : (Array.isArray(st.pre) ? st.pre : null);
        if (arr && arr.length >= 4) return arr;
      }
    }
    if (device && Array.isArray(device._spectrum) && device._spectrum.length >= 4) return device._spectrum;
    if (HX.liveMeters && track && HX.liveMeters[track.id] && Array.isArray(HX.liveMeters[track.id].spectrum)) {
      return HX.liveMeters[track.id].spectrum;
    }
    return null;
  }

  function isTransportPlaying() {
    return !!(
      (HX.T && HX.T.playing) ||
      (HX.S && HX.S.transport && HX.S.transport.playing) ||
      (HX.liveDevices && typeof HX.liveDevices.isRolling === 'function' && HX.liveDevices.isRolling()) ||
      (HX.audio && HX.audio.playing)
    );
  }

  function readSignal(track, device, seed, nowSec) {
    const playing = isTransportPlaying();
    const muted = !!(track && track.mute);
    const m = lookupTrackMeter(track);
    const outSig = readDeviceOutsLevel(device);

    let lNorm = 0;
    let rNorm = 0;
    let pkNorm = 0;
    let pkDb = -96;
    let clipNow = false;
    let hasLiveMeter = false;

    if (m && !muted) {
      const lDb = Number.isFinite(Number(m.l)) ? Number(m.l) : -96;
      const rDb = Number.isFinite(Number(m.r)) ? Number(m.r) : lDb;
      const mPkDb = Number.isFinite(Number(m.pk)) ? Number(m.pk) : Math.max(lDb, rDb);
      lNorm = dbToNorm(lDb);
      rNorm = dbToNorm(rDb);
      pkNorm = dbToNorm(mPkDb);
      pkDb = mPkDb;
      clipNow = !!(m.clip || mPkDb >= -0.05 || lDb >= -0.05 || rDb >= -0.05);
      if (Math.max(lDb, rDb, mPkDb) > -68) hasLiveMeter = true;
    }

    if (outSig && !muted && outSig.norm > 0.02) {
      lNorm = Math.max(lNorm, outSig.norm * 0.96);
      rNorm = Math.max(rNorm, outSig.norm * 0.94);
      pkNorm = Math.max(pkNorm, outSig.norm);
      pkDb = Math.max(pkDb, outSig.peakDb);
      if (outSig.peakDb >= -0.05 || outSig.norm >= 0.985) clipNow = true;
      hasLiveMeter = true;
    }

    /* Authentic signal animation during demo / WebAudio playback when meter object isn't populated yet */
    if (!hasLiveMeter && playing && !muted && !m) {
      const ph = nowSec * 3.1 + seed * 0.13;
      const env = 0.42 + 0.24 * Math.sin(ph * 1.4) + 0.14 * Math.sin(ph * 3.7);
      lNorm = clamp(env * 0.88, 0.12, 0.82);
      rNorm = clamp(env * (0.84 + 0.08 * Math.cos(ph * 1.9)), 0.12, 0.82);
      pkNorm = Math.max(lNorm, rNorm) * 1.06;
      pkDb = -18 + pkNorm * 14;
    }

    const active = !muted && (hasLiveMeter || (playing && !m));
    return {
      playing,
      active,
      lNorm: clamp(lNorm, 0, 1),
      rNorm: clamp(rNorm, 0, 1),
      pkNorm: clamp(pkNorm, 0, 1),
      pkDb: Number.isFinite(pkDb) ? pkDb : -96,
      clipNow,
    };
  }

  function updateBallistics(st, sig, dt, now) {
    const atk = 1 - Math.exp(-dt / 0.016);
    const rel = 1 - Math.exp(-dt / 0.24);
    const tL = sig.lNorm;
    const tR = sig.rNorm;

    st.vuL = tL > st.vuL ? lerp(st.vuL, tL, atk) : Math.max(tL, lerp(st.vuL, tL, rel));
    st.vuR = tR > st.vuR ? lerp(st.vuR, tR, atk) : Math.max(tR, lerp(st.vuR, tR, rel));
    st.vuL = clamp(st.vuL, 0, 1);
    st.vuR = clamp(st.vuR, 0, 1);
    st.vuRms = (st.vuL + st.vuR) * 0.5;

    const pkTarget = Math.max(sig.pkNorm, st.vuL, st.vuR);
    if (pkTarget >= st.peakHold) {
      st.peakHold = clamp(pkTarget, 0, 1);
      st.peakHoldAt = now;
    } else if (now - st.peakHoldAt > 1400) {
      st.peakHold = clamp(Math.max(pkTarget, st.peakHold - 0.36 * dt), 0, 1);
    }

    if (sig.clipNow) {
      st.clip = true;
      st.clipAt = now;
    } else if (now - st.clipAt > 1500) {
      st.clip = false;
    }
  }

  /* ── P31 CRT Drawing Primitives (cached backdrop + scanlines per size) ── */

  function getCachedBackdrop(w, h) {
    if (typeof document === 'undefined' || !document.createElement) return null;
    const iw = Math.max(1, Math.round(w));
    const ih = Math.max(1, Math.round(h));
    const key = iw + 'x' + ih;
    let c = _backdropCache.get(key);
    if (c) return c;
    if (_backdropCache.size > 24) _backdropCache.clear();
    c = document.createElement('canvas');
    c.width = iw;
    c.height = ih;
    const g = c.getContext && c.getContext('2d');
    if (!g) return null;
    if (typeof g.createRadialGradient === 'function') {
      const grad = g.createRadialGradient(iw * 0.5, ih * 0.5, 2, iw * 0.5, ih * 0.5, Math.max(iw, ih) * 0.72);
      grad.addColorStop(0, P31_BG_CORE);
      grad.addColorStop(0.68, P31_BG);
      grad.addColorStop(1, P31_BG_EDGE);
      g.fillStyle = grad;
    } else {
      g.fillStyle = P31_BG;
    }
    g.fillRect(0, 0, iw, ih);
    _backdropCache.set(key, c);
    return c;
  }

  function getCachedScanlines(w, h) {
    if (typeof document === 'undefined' || !document.createElement) return null;
    const iw = Math.max(1, Math.round(w));
    const ih = Math.max(1, Math.round(h));
    const key = iw + 'x' + ih;
    let c = _scanlineCache.get(key);
    if (c) return c;
    if (_scanlineCache.size > 24) _scanlineCache.clear();
    c = document.createElement('canvas');
    c.width = iw;
    c.height = ih;
    const g = c.getContext && c.getContext('2d');
    if (!g) return null;
    g.fillStyle = P31_SCAN;
    for (let y = 1; y < ih; y += 2) {
      g.fillRect(0, y, iw, 1);
    }
    _scanlineCache.set(key, c);
    return c;
  }

  function drawCrtBackdrop(ctx, w, h) {
    const cached = getCachedBackdrop(w, h);
    if (cached && typeof ctx.drawImage === 'function') {
      ctx.drawImage(cached, 0, 0, w, h);
      return;
    }
    if (typeof ctx.createRadialGradient === 'function') {
      const grad = ctx.createRadialGradient(w * 0.5, h * 0.5, 2, w * 0.5, h * 0.5, Math.max(w, h) * 0.72);
      grad.addColorStop(0, P31_BG_CORE);
      grad.addColorStop(0.68, P31_BG);
      grad.addColorStop(1, P31_BG_EDGE);
      ctx.fillStyle = grad;
    } else {
      ctx.fillStyle = P31_BG;
    }
    ctx.fillRect(0, 0, w, h);
  }

  function drawScanlines(ctx, w, h) {
    const cached = getCachedScanlines(w, h);
    if (cached && typeof ctx.drawImage === 'function') {
      ctx.drawImage(cached, 0, 0, w, h);
      return;
    }
    ctx.save();
    ctx.fillStyle = P31_SCAN;
    for (let y = 1; y < h; y += 2) {
      ctx.fillRect(0, y, w, 1);
    }
    ctx.restore();
  }

  function drawClipLed(ctx, w, h, st) {
    if (!st.clip || w < 24 || h < 14) return;
    ctx.save();
    ctx.fillStyle = P31_CLIP;
    const r = h <= 24 ? 2.5 : 3;
    const cx = 6;
    const cy = h <= 24 ? h * 0.5 : 7;
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  function deviceDriveFactor(device) {
    const ps = device && Array.isArray(device.params) ? device.params : [];
    if (!ps.length) return 0.35;
    let sum = 0;
    let count = 0;
    for (let i = 0; i < Math.min(ps.length, 6); i++) {
      const p = ps[i];
      if (!p) continue;
      const mn = Number.isFinite(Number(p.min)) ? Number(p.min) : 0;
      const mx = Number.isFinite(Number(p.max)) ? Number(p.max) : 1;
      const v = Number.isFinite(Number(p.v)) ? Number(p.v) : mn;
      const span = mx - mn;
      if (span > 0) {
        sum += clamp((v - mn) / span, 0, 1);
        count++;
      }
    }
    return count ? sum / count : 0.35;
  }

  function drawScope(ctx, w, h, st, sig, device, nowSec) {
    drawCrtBackdrop(ctx, w, h);

    /* P31 Graticule */
    ctx.save();
    ctx.strokeStyle = P31_GRID;
    ctx.lineWidth = 1;
    ctx.globalAlpha = 0.42;
    const midY = h * 0.5;
    ctx.beginPath();
    ctx.moveTo(0, midY);
    ctx.lineTo(w, midY);
    ctx.stroke();

    ctx.globalAlpha = 0.24;
    [0.25, 0.75].forEach((u) => {
      const gy = h * u;
      ctx.beginPath();
      ctx.moveTo(0, gy);
      ctx.lineTo(w, gy);
      ctx.stroke();
    });
    for (let i = 1; i < 6; i++) {
      const gx = (w * i) / 6;
      ctx.beginPath();
      ctx.moveTo(gx, 0);
      ctx.lineTo(gx, h);
      ctx.stroke();
    }
    ctx.restore();

    const bypassed = device && device.on === false;
    const drive = deviceDriveFactor(device);
    const level = Math.max(st.vuRms, sig.active ? 0.14 : 0);
    const amp = level > 0.02 ? clamp(level * 0.44 * h, 2, h * 0.44) : clamp(h * 0.025, 0.8, 1.8);
    const freqBase = 2.4 + (st.seed % 5) * 0.35 + drive * 1.4;
    const t = nowSec * (level > 0.02 ? 7.2 : 1.9) + st.seed * 0.21;
    const step = w > 180 ? 2 : 1.5;

    const plotTrace = (phaseOffset, gainScale, stroke, lineW, alpha) => {
      ctx.save();
      ctx.strokeStyle = stroke;
      ctx.lineWidth = lineW;
      ctx.globalAlpha = alpha;
      ctx.beginPath();
      let started = false;
      for (let x = 0; x <= w; x += step) {
        const u = x / Math.max(1, w);
        const env = 0.65 + 0.35 * Math.sin(u * Math.PI);
        let s;
        if (level > 0.02) {
          s = (
            Math.sin(u * Math.PI * freqBase + t + phaseOffset) * 0.62 +
            Math.sin(u * Math.PI * (freqBase * 2.13) - t * 1.3 + phaseOffset) * (0.24 + drive * 0.16) +
            Math.sin(u * Math.PI * 11.5 + t * 2.1) * 0.12
          ) * env;
          if (drive > 0.65) s = Math.tanh(s * (1 + (drive - 0.6) * 2.2));
        } else {
          /* Subtle realistic idle CRT phosphor hum trace */
          s = Math.sin(u * Math.PI * 3 + t + phaseOffset) * 0.55 + Math.sin(u * 17 + t * 2.3) * 0.35;
        }
        const y = clamp(midY - s * amp * gainScale, 2, h - 2);
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else {
          ctx.lineTo(x, y);
        }
      }
      ctx.stroke();
      ctx.restore();
    };

    const dim = bypassed ? 0.55 : 1;
    /* Phosphor persistence ghost trace */
    plotTrace(-0.35, 0.92, P31_GRID, 3.2, 0.55 * dim);
    /* Primary P31 green phosphor beam */
    plotTrace(0, 1.0, P31_CORE, 1.6, 0.95 * dim);
    /* Hot center bloom */
    if (level > 0.04) {
      plotTrace(0, 1.0, P31_HOT, 0.75, 0.72 * dim);
    }

    drawClipLed(ctx, w, h, st);
    drawScanlines(ctx, w, h);
  }

  function drawFft(ctx, w, h, st, sig, track, device, nowSec) {
    drawCrtBackdrop(ctx, w, h);

    /* Graticule */
    ctx.save();
    ctx.strokeStyle = P31_GRID;
    ctx.lineWidth = 1;
    ctx.globalAlpha = 0.28;
    [0.25, 0.5, 0.75].forEach((u) => {
      const y = h * u;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    });
    for (let i = 1; i < 5; i++) {
      const x = (w * i) / 5;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
      ctx.stroke();
    }
    ctx.restore();

    const bins = st.fftBins.length;
    const liveSpec = readLiveSpectrum(track, device);
    const bypassed = device && device.on === false;
    const drive = deviceDriveFactor(device);
    const level = st.vuRms;
    const padX = 4;
    const padB = 3;
    const usableW = Math.max(12, w - padX * 2);
    const usableH = Math.max(8, h - padB - 4);
    const slotW = usableW / bins;
    const barW = Math.max(1.5, slotW - 1.2);

    for (let i = 0; i < bins; i++) {
      const u = i / Math.max(1, bins - 1);
      let target;
      if (liveSpec && sig.active) {
        const idx = clamp(Math.floor(u * (liveSpec.length - 1)), 0, liveSpec.length - 1);
        target = dbToNorm(Number(liveSpec[idx]));
      } else if (level > 0.02) {
        const tilt = Math.exp(-u * (1.25 - drive * 0.45));
        const mod = 0.62 + 0.38 * Math.sin(nowSec * 5.2 + i * 0.85 + st.seed * 0.1);
        target = clamp(level * (0.28 + tilt * 0.78) * mod, 0.03, 0.98);
      } else {
        target = 0.03 + 0.025 * (0.5 + 0.5 * Math.sin(nowSec * 1.7 + i * 1.1 + st.seed));
      }

      st.fftBins[i] = target > st.fftBins[i]
        ? lerp(st.fftBins[i], target, 0.45)
        : lerp(st.fftBins[i], target, 0.14);
      const val = clamp(st.fftBins[i], 0, 1);

      if (val >= st.fftPeaks[i]) {
        st.fftPeaks[i] = val;
      } else {
        st.fftPeaks[i] = Math.max(val, st.fftPeaks[i] - 0.008);
      }

      const x = padX + i * slotW;
      const barH = Math.max(1.5, val * usableH);
      const y = h - padB - barH;

      /* Persistence glow column */
      ctx.fillStyle = P31_GRID;
      ctx.globalAlpha = bypassed ? 0.25 : 0.48;
      ctx.fillRect(x, Math.max(2, y - 2), barW, barH + 2);

      /* Main P31 phosphor bar */
      ctx.fillStyle = val > 0.92 && st.clip ? P31_CLIP : P31_CORE;
      ctx.globalAlpha = bypassed ? 0.55 : 0.92;
      ctx.fillRect(x, y, barW, barH);

      /* Hot peak cap */
      const pkY = clamp(h - padB - st.fftPeaks[i] * usableH - 1.5, 2, h - padB - 1.5);
      ctx.fillStyle = st.fftPeaks[i] > 0.93 ? P31_CLIP : P31_HOT;
      ctx.globalAlpha = bypassed ? 0.55 : 0.96;
      ctx.fillRect(x, pkY, barW, 1.5);
    }
    ctx.globalAlpha = 1;

    drawClipLed(ctx, w, h, st);
    drawScanlines(ctx, w, h);
  }

  function drawVu(ctx, w, h, st, sig, device, isStrip) {
    drawCrtBackdrop(ctx, w, h);

    const bypassed = device && device.on === false;
    const padX = 5;
    const rightClipW = isStrip ? 6 : 8;
    const barMaxW = Math.max(12, w - padX * 2 - rightClipW - 4);
    const labelOffset = (!isStrip && h >= 42) ? 12 : 0;
    const meterTop = isStrip ? 3 : (labelOffset ? 13 : 5);
    const meterBot = isStrip ? h - 3 : h - 5;
    const availH = Math.max(6, meterBot - meterTop);
    const gap = isStrip ? 2 : 4;
    const barH = clamp((availH - gap) * 0.5, 3, 14);
    const yL = meterTop + Math.max(0, (availH - (barH * 2 + gap)) * 0.5);
    const yR = yL + barH + gap;

    /* Scale ticks (top strip when enough height) */
    if (labelOffset && w >= 72) {
      ctx.save();
      ctx.fillStyle = P31_GRID;
      ctx.font = '8px monospace';
      ctx.fillText('L/R VU', padX, 9);
      const dbTxt = sig.active ? ((st.vuRms > 0.01 ? (-60 + st.vuRms * 62).toFixed(0) : '-60') + 'dB') : 'IDLE';
      const tw = dbTxt.length * 5;
      ctx.fillStyle = st.clip ? P31_CLIP : P31_CORE;
      ctx.fillText(dbTxt, Math.max(padX + 34, w - padX - tw - 18), 9);
      ctx.restore();
    }

    const drawChannelBar = (y, normVal) => {
      /* Unlit phosphor segment track */
      ctx.fillStyle = P31_TRACK;
      ctx.fillRect(padX, y, barMaxW, barH);

      /* Tick marks */
      ctx.fillStyle = P31_TICK;
      [0.25, 0.5, 0.72, 0.86].forEach((u) => {
        ctx.fillRect(padX + barMaxW * u, y, 1, barH);
      });

      const fillW = clamp(normVal, 0, 1) * barMaxW;
      if (fillW > 0.5) {
        ctx.fillStyle = P31_CORE;
        ctx.globalAlpha = bypassed ? 0.5 : 0.92;
        ctx.fillRect(padX, y, fillW, barH);

        /* Hot phosphor tip */
        const tipW = Math.min(2.5, fillW);
        ctx.fillStyle = P31_HOT;
        ctx.fillRect(padX + fillW - tipW, y, tipW, barH);
      }

      /* Peak-hold marker */
      if (st.peakHold > 0.02) {
        const px = clamp(padX + st.peakHold * barMaxW - 1.5, padX, padX + barMaxW - 2);
        ctx.fillStyle = st.peakHold >= 0.97 || st.clip ? P31_CLIP : P31_HOT;
        ctx.globalAlpha = bypassed ? 0.5 : 1;
        ctx.fillRect(px, y, 2, barH);
      }
      ctx.globalAlpha = 1;
    };

    drawChannelBar(yL, st.vuL);
    drawChannelBar(yR, st.vuR);

    /* Clip indicator bar on right edge */
    const clipX = padX + barMaxW + 3;
    ctx.fillStyle = st.clip ? P31_CLIP : 'rgba(255, 68, 68, 0.16)';
    ctx.fillRect(clipX, yL, rightClipW - 2, barH * 2 + gap);

    drawScanlines(ctx, w, h);
  }

  /* ── Shared Single requestAnimationFrame Loop (auto-pruning & idle-pausing) ──
     The loop only runs while a meter can be seen AND something is moving. It stops at once when the window is
     hidden, the Start screen covers the app, or every meter is folded away / in another view; and it stops a few
     frames after playback ends and the needles have fallen back to rest. Play, a parameter edit, a resize, the
     panel opening or audio arriving on a track starts it again. */
  const mounted = new Set();
  let rafHandle = null;
  let lastFrameMs = 0;
  let idleFrames = 0;
  let halfRate = false;          /* a slow machine draws every other frame (30 a second) */
  let skipDraw = false;          /* ... and this is the frame to leave out */
  let avgDrawMs = 0;
  let appWatch = null;
  const IDLE_TAIL_FRAMES = 8;    /* frames drawn after the last movement, so the resting picture is the final one */
  const SLOW_DRAW_MS = 5;        /* average cost of one pass over the meters above which the rate is halved */
  const FAST_DRAW_MS = 2.5;      /* ... and below which it goes back to every frame */

  function nowMs() {
    return typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
  }

  /* nobody can see any meter: the window is hidden, or the Start screen is up */
  function loopSuspended() {
    if (typeof document !== 'undefined' && document.hidden) return true;
    return HX.mode === 'noengine';
  }

  function instVisible(inst) {
    const elx = inst && inst.el;
    if (!elx) return false;
    const connected = elx.isConnected !== undefined ? !!elx.isConnected : !!elx.parentNode;
    return connected && elx.clientWidth !== 0;     /* 0 wide: its panel is folded, or another view is showing */
  }

  /* a track one of the visible meters shows has sound on it right now */
  function anyLiveSignal() {
    for (const inst of mounted) {
      const tr = inst && inst.track;
      if (!tr || tr.mute) continue;
      const m = lookupTrackMeter(tr);
      if (!m) continue;
      const l = Number(m.l), r = Number(m.r);
      if ((Number.isFinite(l) && l > -66) || (Number.isFinite(r) && r > -66)) {
        if (instVisible(inst)) return true;
      }
    }
    return false;
  }

  function wakeCrtLoop() {
    idleFrames = 0;
    ensureRaf();
  }

  /* the panel folding or opening, a view change and the Start screen closing all change #app: look again then */
  function watchApp() {
    if (appWatch || typeof MutationObserver === 'undefined' || typeof document === 'undefined' || !document.getElementById) return;
    const app = document.getElementById('app');
    if (!app) return;
    appWatch = new MutationObserver(wakeCrtLoop);
    appWatch.observe(app, { attributes: true, attributeFilter: ['class', 'data-mode', 'data-view'] });
  }

  if (typeof HX.on === 'function') {
    ['transport', 'play', 'param', 'devices', 'select', 'theme', 'emulator', 'session', 'bottom', 'view', 'mode'].forEach((ev) => {
      HX.on(ev, wakeCrtLoop);
    });
    HX.on('theme', syncCrtPalette);
    /* sound arriving while stopped (a live input, a played note): the engine's meter stream says so */
    HX.on('meter-frame', () => {
      if (rafHandle == null && mounted.size > 0 && !loopSuspended() && anyLiveSignal()) wakeCrtLoop();
    });
  }
  if (typeof MutationObserver !== 'undefined' && typeof document !== 'undefined' && document.documentElement) {
    new MutationObserver(() => { if (syncCrtPalette()) wakeCrtLoop(); })
      .observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-emulator'] });
  }
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        if (rafHandle != null && typeof cancelAnimationFrame === 'function') {
          try { cancelAnimationFrame(rafHandle); } catch (_) {}
          rafHandle = null;
          lastFrameMs = 0;
        }
      } else if (mounted.size > 0) {
        wakeCrtLoop();
      }
    });
  }
  if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('resize', () => { if (mounted.size > 0) wakeCrtLoop(); }, { passive: true });
  }

  function rafTick(now) {
    rafHandle = null;
    syncCrtPalette();
    const tNow = Number.isFinite(now) ? now : nowMs();
    if (loopSuspended()) {
      lastFrameMs = 0;
      return;
    }
    /* a slow machine: this frame only keeps the loop going, the next one draws (with the time of both) */
    if (skipDraw && lastFrameMs) {
      skipDraw = false;
      if (typeof requestAnimationFrame === 'function') rafHandle = requestAnimationFrame(rafTick);
      return;
    }
    const dt = lastFrameMs ? clamp((tNow - lastFrameMs) / 1000, 0.001, 0.1) : 1 / 60;
    lastFrameMs = tNow;

    const playing = isTransportPlaying();
    let anyVisible = false;
    let anyMoving = false;
    const t0 = nowMs();

    for (const inst of Array.from(mounted)) {
      if (!inst || !inst.el) {
        if (inst && typeof inst.destroy === 'function') inst.destroy();
        else mounted.delete(inst);
        continue;
      }
      const connected = inst.el.isConnected !== undefined ? !!inst.el.isConnected : !!inst.el.parentNode;
      if (!connected) {
        inst._detachedAt = inst._detachedAt || tNow;
        if (tNow - inst._detachedAt > 5000) {
          if (typeof inst.destroy === 'function') inst.destroy();
          else mounted.delete(inst);
        }
        continue;
      }
      inst._detachedAt = 0;
      if (inst.el.clientWidth === 0) continue;
      anyVisible = true;
      try {
        inst.draw(tNow, dt);
      } catch (_) {
        /* keep shared loop alive for remaining widgets */
      }
      if (typeof inst.moving === 'function' && inst.moving()) anyMoving = true;
    }

    /* nothing on screen (panel folded, another view): stop here; opening it again wakes the loop */
    if (!anyVisible) {
      lastFrameMs = 0;
      return;
    }
    if (playing || anyMoving) {
      idleFrames = 0;
    } else {
      idleFrames++;
    }
    if (mounted.size > 0 && idleFrames < IDLE_TAIL_FRAMES && typeof requestAnimationFrame === 'function') {
      avgDrawMs += (Math.max(0, nowMs() - t0) - avgDrawMs) * 0.1;
      if (avgDrawMs > SLOW_DRAW_MS) halfRate = true;
      else if (avgDrawMs < FAST_DRAW_MS) halfRate = false;
      skipDraw = halfRate;
      rafHandle = requestAnimationFrame(rafTick);
    } else {
      lastFrameMs = 0;
      skipDraw = false;
    }
  }

  function ensureRaf() {
    idleFrames = 0;
    if (rafHandle != null || mounted.size === 0) return;
    if (loopSuspended()) return;          /* showing the window or leaving the Start screen calls again */
    watchApp();
    if (typeof requestAnimationFrame === 'function') {
      rafHandle = requestAnimationFrame(rafTick);
    }
  }

  function stopRafIfEmpty() {
    if (mounted.size === 0 && rafHandle != null) {
      if (typeof cancelAnimationFrame === 'function') {
        try { cancelAnimationFrame(rafHandle); } catch (_) {}
      }
      rafHandle = null;
      lastFrameMs = 0;
    }
  }

  function normalizeMode(m) {
    const k = String(m || '').toLowerCase().trim();
    return MODES.includes(k) ? k : 'scope';
  }

  /* ── Public Mount API ── */
  function mount(containerEl, track, device, opts) {
    if (!containerEl) return null;
    const o = opts || {};
    const isStrip = o.variant === 'strip' || !!o.strip;
    const isCompact = !isStrip && (o.variant === 'compact' || !!o.compact);
    const isWide = !isStrip && (o.variant === 'wide' || !!o.wide);

    const state = {
      mode: normalizeMode(o.mode || (isStrip ? 'vu' : 'scope')),
      seed: hashStr((track && track.id) + '|' + (device && (device.id || device.name))),
      vuL: 0,
      vuR: 0,
      vuRms: 0,
      peakHold: 0,
      peakHoldAt: 0,
      clip: false,
      clipAt: 0,
      fftBins: new Array(20).fill(0.03),
      fftPeaks: new Array(20).fill(0.03),
    };

    const cls = 'div.hx-crt-widget'
      + (isCompact ? '.hx-crt-compact' : '')
      + (isWide ? '.hx-crt-wide' : '')
      + (isStrip ? '.hx-crt-strip' : '');

    const cv = el('canvas.hx-crt-canvas', {
      width: isStrip ? 160 : 120,
      height: isStrip ? 20 : 68,
    });
    const glass = el('div.hx-crt-glass', { 'aria-hidden': 'true' });

    const modeBtn = el('button.hx-crt-mode', {
      type: 'button',
      text: MODE_LABELS[state.mode],
      'aria-label': 'Cycle CRT meter mode (' + MODE_LABELS[state.mode] + ')',
      title: 'Click to cycle SCOPE / FFT / VU',
    });

    const bezel = el('div.hx-crt-bezel', null, cv, glass, modeBtn);
    const root = el(cls, { 'data-crt-mode': state.mode }, bezel);

    function draw(now, dt) {
      const tNow = Number.isFinite(now) ? now : (typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now());
      const stepDt = Number.isFinite(dt) ? clamp(dt, 0.001, 0.1) : 1 / 60;
      const w = Math.max(isStrip ? 60 : 64, Math.round(bezel.clientWidth || root.clientWidth || (isStrip ? 160 : 112)));
      const h = Math.max(isStrip ? 16 : 36, Math.round(bezel.clientHeight || root.clientHeight || (isStrip ? 20 : 68)));
      const ctx = fitCanvas(cv, w, h);
      if (!ctx) return;

      const sig = readSignal(track, device, state.seed, tNow * 0.001);
      state.sigActive = !!sig.active;
      updateBallistics(state, sig, stepDt, tNow);

      if (isStrip || state.mode === 'vu') {
        if (state.mode === 'scope' && isStrip) {
          drawScope(ctx, w, h, state, sig, device, tNow * 0.001);
        } else if (state.mode === 'fft' && isStrip) {
          drawFft(ctx, w, h, state, sig, track, device, tNow * 0.001);
        } else {
          drawVu(ctx, w, h, state, sig, device, isStrip);
        }
      } else if (state.mode === 'fft') {
        drawFft(ctx, w, h, state, sig, track, device, tNow * 0.001);
      } else {
        drawScope(ctx, w, h, state, sig, device, tNow * 0.001);
      }
    }

    function sync() {
      if (destroyed) return;
      draw(typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now(), 1 / 60);
      if (rafHandle == null && mounted.has(inst)) ensureRaf();     /* a resize or redraw while asleep: look again */
    }

    /* still showing something that changes: sound on the track, or needles and peak marks falling back to rest */
    function moving() {
      return !!(state.sigActive || state.clip || state.vuL > 0.01 || state.vuR > 0.01 || state.peakHold > 0.02);
    }

    function setMode(nextMode) {
      const m = normalizeMode(nextMode);
      state.mode = m;
      root.setAttribute('data-crt-mode', m);
      if (root.dataset) root.dataset.crtMode = m;
      modeBtn.textContent = MODE_LABELS[m];
      modeBtn.setAttribute('aria-label', 'Cycle CRT meter mode (' + MODE_LABELS[m] + ')');
      sync();
      return m;
    }

    modeBtn.addEventListener('pointerdown', (e) => {
      if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
    });
    modeBtn.addEventListener('click', (e) => {
      if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
      const idx = MODES.indexOf(state.mode);
      setMode(MODES[(idx + 1) % MODES.length]);
    });

    if (o.prepend && containerEl.firstChild && typeof containerEl.insertBefore === 'function') {
      containerEl.insertBefore(root, containerEl.firstChild);
    } else if (o.prepend && typeof containerEl.prepend === 'function') {
      containerEl.prepend(root);
    } else {
      containerEl.append(root);
    }

    let destroyed = false;
    const inst = {
      el: root,
      canvas: cv,
      track,
      device,
      draw,
      sync,
      moving,
      destroy: () => {
        if (destroyed) return;
        destroyed = true;
        mounted.delete(inst);
        if (root.parentNode && typeof root.parentNode.removeChild === 'function') {
          root.parentNode.removeChild(root);
        }
        stopRafIfEmpty();
      },
    };

    mounted.add(inst);
    try { sync(); } catch (_) {}
    ensureRaf();

    return {
      el: root,
      canvas: cv,
      get mode() { return state.mode; },
      setMode,
      sync,
      destroy: inst.destroy,
    };
  }

  /* ── Category & Card Decorator ── */
  function resolveCategory(cardEl, device) {
    if (cardEl && typeof cardEl.getAttribute === 'function') {
      const attr = cardEl.getAttribute('data-cat');
      if (attr) return String(attr).toLowerCase();
    }
    if (typeof HX.deviceCategory === 'function' && device) {
      return String(HX.deviceCategory(device) || '').toLowerCase();
    }
    const k = String((device && device.kind) || '').toLowerCase();
    const n = String((device && device.name) || '').toLowerCase();
    if (k === 'instrument' || k === 'inst' || k === 'synth' || k === 'sampler' || (device && device.isInstrument)) return 'inst';
    if (k === 'sat' || k === 'saturator' || k === 'drive' || k === 'distortion' || /\b(sat|drive|tape|tube|clipper)\b/.test(n)) return 'sat';
    if (k === 'mod' || k === 'lfo' || k === 'chorus' || k === 'flanger' || k === 'phaser' || /\b(chorus|flang|phas|lfo|mod)\b/.test(n)) return 'mod';
    if (k === 'eq' || k === 'filter' || /\b(eq|equaliz|filter|utility|trim|gain|stereo)\b/.test(n)) return 'eq';
    if (k === 'comp' || k === 'limiter' || k === 'dynamics' || k === 'gate') return 'dynamics';
    if (k === 'reverb' || k === 'delay' || k === 'space') return 'space';
    return 'eq';
  }

  function isSilverDevice(cat, device) {
    if (cat === 'inst' || cat === 'sat' || cat === 'mod') return false;
    const n = String((device && device.name) || '').toLowerCase();
    const k = String((device && device.kind) || '').toLowerCase();
    return cat === 'eq' || k === 'utility' || /\b(eq|equaliz|utility|trim|gain|clean|meter|stereo|mono|filter)\b/.test(n);
  }

  function decorateCard(cardEl, track, device, opts) {
    if (!cardEl || cardEl.nodeType !== 1) return null;
    const existingFlag = typeof cardEl.getAttribute === 'function' && cardEl.getAttribute('data-hw-craft') === '1';
    if (existingFlag || (cardEl.dataset && cardEl.dataset.hwCraft === '1')) {
      return cardEl._hxCrtWidget || null;
    }

    cardEl.setAttribute('data-hw-craft', '1');
    if (cardEl.dataset) cardEl.dataset.hwCraft = '1';
    cardEl.classList.add('hx-hw-card');

    const cat = resolveCategory(cardEl, device);
    if (cat === 'inst' || cat === 'sat' || cat === 'mod') {
      cardEl.classList.add('hx-hw-wood');
    } else if (isSilverDevice(cat, device)) {
      cardEl.classList.add('hx-hw-silver');
    }

    const svRoot = cardEl.querySelector ? cardEl.querySelector('.sv-root') : null;
    const isExt = cardEl.classList.contains('dev-ext') || !!(cardEl.querySelector && cardEl.querySelector('.dev-ext-card'));
    const hasDrumRack = cardEl.classList.contains('drum-rack-dev') || !!(cardEl.querySelector && cardEl.querySelector('.drum-rack'));

    let widget = null;
    if (svRoot) {
      svRoot.classList.add('hx-crt-styled');
      const existingStrip = svRoot.querySelector ? svRoot.querySelector('.hx-crt-strip') : null;
      if (!existingStrip) {
        widget = mount(svRoot, track, device, Object.assign({}, opts, { variant: 'strip', mode: 'vu' }));
      }
    } else if (!isExt && !hasDrumRack) {
      const bodyEl = (cardEl.querySelector && cardEl.querySelector('.dev-b')) || cardEl;
      const existingWidget = bodyEl.querySelector ? bodyEl.querySelector('.hx-crt-widget') : null;
      if (!existingWidget) {
        widget = mount(bodyEl, track, device, Object.assign({ variant: 'compact', prepend: true }, opts));
      }
    }

    cardEl._hxCrtWidget = widget;
    return widget;
  }

  HX.crtMeters = {
    mount,
    decorateCard,
    isEnabled,
    setEnabled,
    activeCount: () => mounted.size,
    loopRunning: () => rafHandle != null,      /* the shared animation loop is scheduled right now */
    halfRate: () => halfRate,
    wake: () => wakeCrtLoop(),
    MODES,
  };
})();
