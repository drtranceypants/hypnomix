/* HypnoDAW — Master Bus Analyzer, Stereo Vectorscope & Loudness History Studio (v1.8.0)
   Shortcut: ⌥⇧M · Menu: Options ▾ → Master Analyzer & Loudness Studio…
   Reads live engine telemetry (S.session.master._loud & ._mt: momentary/short-term LUFS,
   true peak, correlation, bandsDb, L/R peak & RMS) with honest Demo Preview fallback. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = HX.h;

  const TARGET_CURVES = {
    none:     { label: 'No Target Curve', pts: null },
    pop:      { label: 'Modern Pop (-9 LUFS)',    targetLufs: -9,  pts: [-18, -14, -13, -15, -17, -18, -20, -24] },
    edm:      { label: 'EDM / Club (-8 LUFS)',    targetLufs: -8,  pts: [-14, -12, -14, -16, -17, -17, -19, -22] },
    hiphop:   { label: 'Hip-Hop / Trap (-9 LUFS)',targetLufs: -9,  pts: [-12, -13, -16, -18, -19, -20, -23, -27] },
    rock:     { label: 'Modern Rock (-10 LUFS)',  targetLufs: -10, pts: [-20, -15, -13, -13, -15, -17, -21, -26] },
    acoustic: { label: 'Acoustic / Jazz (-14 LUFS)', targetLufs: -14, pts: [-24, -18, -16, -16, -18, -21, -25, -31] },
    pink:     { label: 'Pink Noise (-3 dB/oct)',  targetLufs: -14, pts: [-12, -15, -18, -21, -24, -27, -30, -33] },
  };
  const TARGET_FREQS = [40, 100, 250, 630, 1600, 4000, 10000, 18000];
  const LOG_MIN = Math.log10(25);
  const LOG_MAX = Math.log10(20000);

  const state = {
    open: false,
    curveKey: 'pop',
    lufsTarget: -9,
    peakHold: true,
    frozen: false,
    isLive: false,
    lufsM: -60.0,
    lufsS: -60.0,
    truePeakDb: -80.0,
    peakHoldDb: -80.0,
    corr: 1.0,
    widthPct: 0,
    peakL: -80,
    peakR: -80,
    phase: 0,
    idleFrames: 0,
  };

  const BANDS = 48;
  const specDb = new Float32Array(BANDS).fill(-60);
  const specPeak = new Float32Array(BANDS).fill(-60);
  const HIST_LEN = 180; // ~60s at 3 samples/sec
  const lufsHist = new Float32Array(HIST_LEN).fill(-60);
  let histIdx = 0;
  let lastHistMs = 0;

  let drawer = null;
  let specCanvas = null;
  let gonioCanvas = null;
  let histCanvas = null;
  let elM = null, elS = null, elTp = null, elCorr = null, elWidth = null, elCorrThumb = null, elModeTag = null;
  let freezeBtn = null;
  let rafId = 0;

  function freqToX(hz, w) {
    const f = Math.max(25, Math.min(20000, hz));
    return ((Math.log10(f) - LOG_MIN) / (LOG_MAX - LOG_MIN)) * w;
  }

  function resetMeters() {
    state.peakHoldDb = -80.0;
    specPeak.fill(-60);
    lufsHist.fill(-60);
    histIdx = 0;
  }

  function sampleMasterState() {
    const S = HX.S || {};
    const T = HX.T || {};
    const playing = !!T.playing;

    /* Read real engine master loudness & L/R peak telemetry from live.js (S.session.master._loud & ._mt) */
    let master = S.session && S.session.master;
    if (!master) {
      /* no session yet (or an engine answer without one): look for a master track, never fail on a missing list */
      let all = null;
      try { all = typeof HX.allTracks === 'function' ? HX.allTracks() : S.tracks; } catch (_) { all = null; }
      master = Array.isArray(all) ? (all.find((t) => t && t.isMaster) || null) : null;
    }
    const loud = (master && master._loud) || (HX.liveEngine && HX.liveEngine.master) || null;
    const mt = (master && master._mt) || null;
    const hasEngine = !!(HX.mcp && HX.mcp.connected && loud);
    state.isLive = hasEngine;

    const liveLufsS = (loud && Number.isFinite(loud.s)) ? loud.s : null;
    const liveLufsM = (loud && Number.isFinite(loud.m)) ? loud.m : liveLufsS;
    const liveTp = (loud && Number.isFinite(loud.tp)) ? loud.tp : ((mt && Number.isFinite(mt.max)) ? mt.max : null);
    const liveTpMax = (loud && Number.isFinite(loud.tpMax)) ? loud.tpMax : null;
    const liveCorr = (loud && Number.isFinite(loud.corr)) ? loud.corr : null;
    state.peakL = (mt && Number.isFinite(mt.l)) ? mt.l : (playing ? -6 : -80);
    state.peakR = (mt && Number.isFinite(mt.r)) ? mt.r : (playing ? -6 : -80);

    if (liveLufsS !== null) {
      state.lufsS = liveLufsS;
      state.lufsM = liveLufsM !== null ? liveLufsM : liveLufsS;
    } else if (!hasEngine && playing) {
      const beat = Math.pow(0.5 + 0.5 * Math.sin(state.phase * 2.1), 2);
      state.lufsM = -12.5 + beat * 3.2;
      state.lufsS = state.lufsS * 0.94 + state.lufsM * 0.06;
    } else {
      state.lufsM = state.lufsM * 0.90 + (-60) * 0.10;
      state.lufsS = state.lufsS * 0.94 + (-60) * 0.06;
    }

    if (liveTp !== null) {
      state.truePeakDb = liveTp;
      if (liveTpMax !== null && liveTpMax > state.peakHoldDb) state.peakHoldDb = liveTpMax;
    } else if (!hasEngine && playing) {
      state.truePeakDb = -3.8 + Math.sin(state.phase * 3.3) * 2.2;
    } else {
      state.truePeakDb = -80;
    }
    if (state.truePeakDb > state.peakHoldDb) state.peakHoldDb = state.truePeakDb;

    if (liveCorr !== null) {
      state.corr = Math.max(-1, Math.min(1, liveCorr));
    } else if (!hasEngine && playing) {
      state.corr = 0.72 + Math.sin(state.phase * 0.7) * 0.18;
    } else {
      state.corr = 1.0;
    }
    state.widthPct = Math.round(Math.max(0, Math.min(100, (1 - state.corr) * 75 + (playing ? 15 : 0))));

    /* Update 48-band log-spaced spectrum from real engine loud.bands when present */
    const engineSpec = (loud && Array.isArray(loud.bands) && loud.bands.length >= 8) ? loud.bands : null;
    for (let i = 0; i < BANDS; i++) {
      let db = -60;
      if (engineSpec) {
        const pos = (i / (BANDS - 1)) * (engineSpec.length - 1);
        const lo = Math.floor(pos), hi = Math.min(engineSpec.length - 1, lo + 1);
        const frac = pos - lo;
        const v0 = Number(engineSpec[lo]), v1 = Number(engineSpec[hi]);
        db = (Number.isFinite(v0) && Number.isFinite(v1)) ? (v0 + (v1 - v0) * frac) : -60;
      } else if (!hasEngine && playing) {
        const u = i / (BANDS - 1);
        const beat = Math.pow(0.5 + 0.5 * Math.sin(state.phase * 2.1), 3);
        const sub = i < 8 ? beat * 14 : 0;
        const body = Math.sin(state.phase * 1.3 + i * 0.35) * 4.5;
        db = -16 - u * 22 + sub + body;
      }
      specDb[i] = specDb[i] * 0.65 + Math.max(-60, Math.min(0, db)) * 0.35;
      if (specDb[i] > specPeak[i]) specPeak[i] = specDb[i];
      else if (!state.peakHold) specPeak[i] = specPeak[i] * 0.96 + specDb[i] * 0.04;
    }

    const now = performance.now();
    if (now - lastHistMs >= 333) {
      lastHistMs = now;
      lufsHist[histIdx] = state.lufsS;
      histIdx = (histIdx + 1) % HIST_LEN;
    }
  }

  let cachedTheme = '';
  let cachedAccent = '#3b82f6';
  let cachedWarn = '#d97706';
  let cachedInk2 = '#64748b';
  let cachedGood = '#16a34a';
  let cachedWidths = { spec: 0, gonio: 0, hist: 0 };

  function syncThemeColors() {
    const t = (document.documentElement && document.documentElement.dataset && document.documentElement.dataset.theme) || 'dark';
    if (t === cachedTheme) return;
    cachedTheme = t;
    const cs = getComputedStyle(document.documentElement);
    cachedAccent = cs.getPropertyValue('--ok').trim() || '#3b82f6';
    cachedWarn = cs.getPropertyValue('--warn').trim() || '#d97706';
    cachedInk2 = cs.getPropertyValue('--tx2').trim() || '#64748b';
  }

  function prepCanvas(cv, key, cssH) {
    if (!cv) return null;
    let w = cachedWidths[key];
    if (!w) {
      const rect = cv.getBoundingClientRect();
      w = Math.max(120, Math.round(rect.width || 300));
      cachedWidths[key] = w;
    }
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(cssH * dpr)) {
      cv.width = Math.round(w * dpr);
      cv.height = Math.round(cssH * dpr);
    }
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, cssH);
    return { ctx, w, h: cssH };
  }

  function drawSpectrum() {
    const p = prepCanvas(specCanvas, 'spec', 142);
    if (!p) return;
    const { ctx, w, h: ch } = p;
    const accent = cachedAccent, warn = cachedWarn, ink2 = cachedInk2;

    /* Grid */
    ctx.strokeStyle = 'rgba(148,163,184,0.14)';
    ctx.lineWidth = 1;
    [-12, -24, -36, -48].forEach((db) => {
      const y = ((-db) / 60) * (ch - 16) + 4;
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
    });
    ctx.fillStyle = ink2;
    ctx.font = '600 10px -apple-system, sans-serif';
    [60, 250, 1000, 4000, 12000].forEach((hz) => {
      const x = freqToX(hz, w);
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, ch - 14); ctx.stroke();
      ctx.fillText(hz >= 1000 ? (hz / 1000) + 'k' : String(hz), x + 3, ch - 3);
    });

    /* Genre tonal target overlay */
    const curve = TARGET_CURVES[state.curveKey];
    if (curve && curve.pts) {
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = warn;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      curve.pts.forEach((db, i) => {
        const x = freqToX(TARGET_FREQS[i], w);
        const y = ((-db) / 60) * (ch - 16) + 4;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.restore();
    }

    /* Spectrum fill + stroke */
    const dbToY = (db) => Math.max(2, Math.min(ch - 14, ((-db) / 60) * (ch - 16) + 4));
    ctx.beginPath();
    ctx.moveTo(0, ch - 14);
    for (let i = 0; i < BANDS; i++) {
      const x = (i / (BANDS - 1)) * w;
      ctx.lineTo(x, dbToY(specDb[i]));
    }
    ctx.lineTo(w, ch - 14);
    ctx.closePath();
    ctx.fillStyle = accent + '30';
    ctx.fill();

    ctx.beginPath();
    for (let i = 0; i < BANDS; i++) {
      const x = (i / (BANDS - 1)) * w;
      const y = dbToY(specDb[i]);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = accent;
    ctx.lineWidth = 1.8;
    ctx.stroke();

    /* Peak-hold trace */
    ctx.beginPath();
    for (let i = 0; i < BANDS; i++) {
      const x = (i / (BANDS - 1)) * w;
      const y = dbToY(specPeak[i]);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = accent + '88';
    ctx.lineWidth = 1;
    ctx.stroke();
  }

  function drawGoniometer() {
    const p = prepCanvas(gonioCanvas, 'gonio', 142);
    if (!p) return;
    const { ctx, w, h: ch } = p;
    const cx = w / 2, cy = ch / 2;
    const r = Math.min(w, ch) * 0.44;
    const accent = cachedAccent, good = cachedGood, ink2 = cachedInk2;

    /* Diamond & axes (M vertical, S horizontal, L/R 45 deg) */
    ctx.strokeStyle = 'rgba(148,163,184,0.18)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(cx, cy - r); ctx.lineTo(cx + r, cy);
    ctx.lineTo(cx, cy + r); ctx.lineTo(cx - r, cy);
    ctx.closePath();
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(cx - r, cy); ctx.lineTo(cx + r, cy);
    ctx.moveTo(cx, cy - r); ctx.lineTo(cx, cy + r);
    ctx.stroke();

    ctx.fillStyle = ink2;
    ctx.font = '600 10px -apple-system, sans-serif';
    ctx.fillText('M', cx - 4, cy - r - 2);
    ctx.fillText('L', cx - r * 0.72, cy - r * 0.56);
    ctx.fillText('R', cx + r * 0.62, cy - r * 0.56);

    /* Lissajous cloud driven by live level + correlation/width */
    const levelLin = Math.max(0.05, Math.min(1, (state.lufsM + 48) / 42));
    const sideGain = Math.max(0.04, (1 - state.corr) * 0.85);
    ctx.strokeStyle = state.corr < 0 ? '#ef4444' : (state.corr > 0.3 ? good : accent);
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    const pts = 72;
    for (let i = 0; i < pts; i++) {
      const a = state.phase * 2.7 + i * 0.28;
      const mSig = Math.sin(a) * Math.cos(a * 0.37) * levelLin;
      const sSig = Math.cos(a * 1.43) * sideGain * levelLin;
      const x = cx + sSig * r;
      const y = cy - mSig * r;
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.stroke();
  }

  function drawHistory() {
    const p = prepCanvas(histCanvas, 'hist', 74);
    if (!p) return;
    const { ctx, w, h: ch } = p;
    const accent = cachedAccent, good = cachedGood;

    const dbToY = (db) => Math.max(4, Math.min(ch - 4, ((-Math.max(-42, Math.min(0, db))) / 42) * (ch - 8) + 4));

    /* Target LUFS reference line */
    const ty = dbToY(state.lufsTarget);
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = good;
    ctx.lineWidth = 1.2;
    ctx.beginPath(); ctx.moveTo(0, ty); ctx.lineTo(w, ty); ctx.stroke();
    ctx.restore();

    /* Rolling LUFS curve */
    ctx.beginPath();
    for (let i = 0; i < HIST_LEN; i++) {
      const idx = (histIdx + i) % HIST_LEN;
      const x = (i / (HIST_LEN - 1)) * w;
      const y = dbToY(lufsHist[idx]);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = accent;
    ctx.lineWidth = 1.8;
    ctx.stroke();
  }

  function wakeRaf() {
    if (state.open && !rafId && !analyzerSuspended()) {
      state.idleFrames = 0;
      rafId = requestAnimationFrame(tick);
    }
  }

  /* nobody can see the drawer: the window is hidden or the Start screen (#noEngine) covers the app */
  function analyzerSuspended() {
    if (typeof document !== 'undefined' && document.hidden) return true;
    return HX.mode === 'noengine';
  }

  /* a meter frame worth drawing: the transport rolls, or the master carries sound (a live input while stopped) */
  function masterHasSignal(m) {
    if ((HX.T && HX.T.playing) || (m && m.rolling)) return true;
    const master = HX.S && HX.S.session && HX.S.session.master;
    const loud = (master && master._loud) || (HX.liveEngine && HX.liveEngine.master) || null;
    const mt = master && master._mt;
    if (loud && ((Number.isFinite(loud.m) && loud.m > -58.5) || (Number.isFinite(loud.s) && loud.s > -58.5))) return true;
    return !!(mt && ((Number.isFinite(mt.l) && mt.l > -80) || (Number.isFinite(mt.r) && mt.r > -80)));
  }

  function tick() {
    if (!state.open) { rafId = 0; return; }
    if (analyzerSuspended()) { rafId = 0; return; }
    syncThemeColors();
    const playing = !!(HX.T && HX.T.playing);
    if (!state.frozen) {
      if (playing || state.lufsM > -58.5 || state.idleFrames < 4) {
        state.phase += 0.05;
        sampleMasterState();
        state.idleFrames = playing ? 0 : (state.idleFrames + 1);
      } else {
        rafId = 0;
        return;
      }
    }
    if (elModeTag) elModeTag.textContent = state.isLive ? 'LIVE' : 'DEMO';
    if (elM) elM.textContent = state.lufsM <= -59 ? '-∞' : state.lufsM.toFixed(1);
    if (elS) elS.textContent = state.lufsS <= -59 ? '-∞' : state.lufsS.toFixed(1);
    if (elTp) {
      const tp = state.peakHoldDb > -79 ? state.peakHoldDb : state.truePeakDb;
      elTp.textContent = tp <= -79 ? '-∞' : tp.toFixed(1) + ' dB';
      elTp.className = 'hx-ma-kpi-v ' + (tp > -0.2 ? 'bad' : tp > -1.2 ? 'warn' : 'good');
    }
    if (elCorr) {
      elCorr.textContent = (state.corr >= 0 ? '+' : '') + state.corr.toFixed(2);
      elCorr.className = 'hx-ma-kpi-v ' + (state.corr < 0 ? 'bad' : state.corr < 0.25 ? 'warn' : 'good');
    }
    if (elWidth) elWidth.textContent = state.widthPct + '%';
    if (elCorrThumb) elCorrThumb.style.left = (((state.corr + 1) / 2) * 100).toFixed(1) + '%';

    drawSpectrum();
    drawGoniometer();
    drawHistory();
    if (state.frozen) { rafId = 0; return; }
    rafId = requestAnimationFrame(tick);
  }

  function buildDrawer() {
    if (drawer) return drawer;
    elM = h('span.hx-ma-kpi-v#hxMaLufsM', null, '-∞');
    elS = h('span.hx-ma-kpi-v#hxMaLufsS', null, '-∞');
    elTp = h('span.hx-ma-kpi-v#hxMaTp', null, '-∞');
    elCorr = h('span.hx-ma-kpi-v.good#hxMaCorr', null, '+1.00');
    elWidth = h('span.hx-ma-kpi-v#hxMaWidth', null, '0%');
    elCorrThumb = h('div.hx-ma-corr-thumb#hxMaCorrThumb');
    elModeTag = h('span.hx-ma-badge#hxMaModeTag', { title: 'Live Engine Metering when connected, Demo Preview otherwise' }, 'DEMO');

    specCanvas = h('canvas.hx-ma-canvas#hxMaSpecCanvas');
    gonioCanvas = h('canvas.hx-ma-canvas#hxMaGonioCanvas');
    histCanvas = h('canvas.hx-ma-hist-canvas#hxMaHistCanvas');

    const curveSel = h('select.hx-ma-select#hxMaCurveSel', {
      'aria-label': 'Genre Tonal Target Curve',
      onchange: (e) => {
        state.curveKey = e.target.value;
        const c = TARGET_CURVES[state.curveKey];
        if (c && c.targetLufs) state.lufsTarget = c.targetLufs;
        if (state.frozen) { drawSpectrum(); drawGoniometer(); drawHistory(); } else wakeRaf();
      },
    }, ...Object.keys(TARGET_CURVES).map((k) => h('option', { value: k, selected: k === state.curveKey }, TARGET_CURVES[k].label)));

    freezeBtn = h('button.hx-ma-btn#hxMaFreezeBtn', {
      type: 'button',
      onclick: () => {
        state.frozen = !state.frozen;
        freezeBtn.classList.toggle('active', state.frozen);
        freezeBtn.textContent = state.frozen ? 'Frozen' : 'Freeze';
        if (!state.frozen) wakeRaf();
      },
    }, 'Freeze');

    const resetBtn = h('button.hx-ma-btn#hxMaResetBtn', { type: 'button', onclick: () => { resetMeters(); wakeRaf(); } }, 'Reset');

    drawer = h('aside.hx-ma-drawer#hxMasterAnalyzerDrawer', { role: 'region', 'aria-label': 'Master Analyzer and Loudness Studio', hidden: true },
      h('div.hx-ma-head', null,
        h('div.hx-ma-title', null, 'Master Analyzer', h('span.hx-ma-badge', null, '⌥⇧M'), elModeTag),
        h('div.hx-ma-controls', null,
          curveSel,
          freezeBtn,
          resetBtn,
          h('button.hx-ma-close#hxMaClose', { type: 'button', 'aria-label': 'Close Master Analyzer', onclick: close }, '×'),
        ),
      ),
      h('div.hx-ma-body', null,
        h('div.hx-ma-kpis', null,
          h('div.hx-ma-kpi', null, h('span.hx-ma-kpi-k', null, 'Momentary'), elM),
          h('div.hx-ma-kpi', null, h('span.hx-ma-kpi-k', null, 'Short-Term'), elS),
          h('div.hx-ma-kpi', null, h('span.hx-ma-kpi-k', null, 'True Peak'), elTp),
          h('div.hx-ma-kpi', null, h('span.hx-ma-kpi-k', null, 'Correlation'), elCorr),
          h('div.hx-ma-kpi', null, h('span.hx-ma-kpi-k', null, 'Stereo Width'), elWidth),
        ),
        h('div.hx-ma-grid', null,
          h('div.hx-ma-card', null,
            h('div.hx-ma-card-h', null, h('span', null, '48-Band Log Spectrum + Tonal Target'), h('span', null, '25 Hz – 20 kHz')),
            specCanvas,
          ),
          h('div.hx-ma-card', null,
            h('div.hx-ma-card-h', null, h('span', null, 'Stereo Vectorscope'), h('span', null, 'M / S Field')),
            gonioCanvas,
          ),
        ),
        h('div.hx-ma-card', null,
          h('div.hx-ma-card-h', null, h('span', null, 'Phase Correlation'), h('span', null, 'Mono Compatibility')),
          h('div.hx-ma-corr-bar', null, elCorrThumb),
          h('div.hx-ma-corr-labels', null, h('span', null, '-1.0 Out of Phase'), h('span', null, '0.0 Wide'), h('span', null, '+1.0 Mono')),
        ),
        h('div.hx-ma-card', null,
          h('div.hx-ma-card-h', null, h('span', null, '60s Short-Term LUFS History'), h('span', null, 'Green Line = Target')),
          histCanvas,
        ),
      ),
    );
    document.body.appendChild(drawer);
    return drawer;
  }

  window.addEventListener('resize', () => { cachedWidths.spec = 0; cachedWidths.gonio = 0; cachedWidths.hist = 0; wakeRaf(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden && state.open) wakeRaf(); });
  if (typeof HX.on === 'function') {
    HX.on('transport', () => wakeRaf());
    /* the engine streams meter frames all the time, silent ones too: only sound (or a rolling transport) wakes it */
    HX.on('meter-frame', (m) => { if (state.open && !rafId && !state.frozen && masterHasSignal(m)) wakeRaf(); });
    HX.on('theme', () => { if (state.open) wakeRaf(); });
    HX.on('mode', () => { if (state.open) wakeRaf(); });
  }

  function open() {
    buildDrawer();
    state.open = true;
    state.idleFrames = 0;
    cachedWidths.spec = 0; cachedWidths.gonio = 0; cachedWidths.hist = 0;
    drawer.hidden = false;
    if (rafId) cancelAnimationFrame(rafId);
    rafId = 0;
    if (!analyzerSuspended()) rafId = requestAnimationFrame(tick);
  }

  function close() {
    state.open = false;
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
    if (drawer) drawer.hidden = true;
  }

  function toggle() {
    if (state.open) close(); else open();
  }

  document.addEventListener('keydown', (e) => {
    const t = e.target;
    const isTextEditable = t && (
      t.tagName === 'TEXTAREA' ||
      t.isContentEditable ||
      (t.tagName === 'INPUT' && !/^(range|checkbox|radio|button)$/i.test(t.type || ''))
    );
    if (e.key === 'Escape' && state.open && !isTextEditable) {
      if (HX.modalOpen && HX.modalOpen()) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      close();
      return;
    }
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (!e.metaKey && !e.ctrlKey && e.altKey && e.shiftKey && e.code === 'KeyM' && !isTextEditable) {
      e.preventDefault();
      toggle();
    }
  });

  function wireMenu() {
    const btn = document.getElementById('btnOptMasterAnalyzer');
    if (btn && !btn.dataset.hxWired) {
      btn.dataset.hxWired = '1';
      btn.addEventListener('click', () => {
        if (HX.closeTopMenus) HX.closeTopMenus();
        toggle();
      });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireMenu);
  else wireMenu();

  HX.masterAnalyzer = { open, close, toggle, resetMeters, isOpen: () => state.open };
})();
