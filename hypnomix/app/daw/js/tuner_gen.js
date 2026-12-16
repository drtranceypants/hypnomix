/* HypnoDAW — Studio Chromatic Tuner & Calibration Signal Generator (v1.8.0)
   Shortcut: ⌥⇧U · Menu: Options ▾ → Chromatic Tuner & Signal Generator…
   Uses autocorrelation pitch detection on mic input or self-test reference tone,
   plus a safety-limited Sine / Pink / White calibration generator. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = HX.h;

  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const TUNING_PRESETS = {
    guitar:  { label: 'Guitar (EADGBE)', notes: [['E2', 82.41], ['A2', 110.00], ['D3', 146.83], ['G3', 196.00], ['B3', 246.94], ['E4', 329.63]] },
    dropd:   { label: 'Guitar Drop D',   notes: [['D2', 73.42], ['A2', 110.00], ['D3', 146.83], ['G3', 196.00], ['B3', 246.94], ['E4', 329.63]] },
    bass4:   { label: 'Bass (EADG)',     notes: [['E1', 41.20], ['A1', 55.00],  ['D2', 73.42],  ['G2', 98.00]] },
    ukulele: { label: 'Ukulele (GCEA)',  notes: [['G4', 392.00], ['C4', 261.63], ['E4', 329.63], ['A4', 440.00]] },
  };

  const state = {
    open: false,
    a4Hz: 440,
    presetKey: 'guitar',
    micActive: false,
    selfTestActive: false,
    genActive: false,
    genWave: 'sine',   // 'sine' | 'pink' | 'white'
    genFreq: 440,
    genDb: -18,        // clamped -36..-6 dBFS for monitor safety
    detectedHz: 0,
    detectedNote: '--',
    detectedCents: 0,
    statusText: 'Click Listen (Mic) or Test A4 to tune',
  };

  let drawer = null;
  let canvas = null;
  let noteEl = null;
  let centsEl = null;
  let hzEl = null;
  let statusEl = null;
  let micBtn = null;
  let testBtn = null;
  let genBtn = null;
  let freqValEl = null;
  let dbValEl = null;
  let freqSlider = null;
  let stringsWrap = null;

  let rafId = 0;
  let micStream = null;
  let micSource = null;
  let micPending = false;
  let micToken = 0;
  let analyser = null;
  let analyserSink = null;
  let timeBuf = null;
  let lastDetectAt = 0;
  let genOsc = null;
  let genNoise = null;
  let genGain = null;
  let waveSel = null;

  function getAudioCtx() {
    const cur = HX._sharedAudioCtx;
    if (cur && cur.state !== 'closed') {
      /* 'suspended' after idle, and Safari's 'interrupted' after a phone call or another app took the audio */
      if (cur.state !== 'running') {
        try { const p = cur.resume(); if (p && typeof p.catch === 'function') p.catch(() => {}); } catch (_) {}
      }
      return cur;
    }
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    try { HX._sharedAudioCtx = new Ctx(); } catch (_) { return null; }
    return HX._sharedAudioCtx;
  }

  /* The analyser belongs to one audio context. When the shared context was closed and made again, the old
     analyser cannot be connected to the new one (it throws), so make a new analyser for the new context.
     A silent path to the output keeps the analyser running in Safari while only the microphone feeds it. */
  function ensureAnalyser(ctx) {
    if (analyser && analyser.context === ctx) return analyser;
    if (analyser) { try { analyser.disconnect(); } catch (_) {} }
    if (analyserSink) { try { analyserSink.disconnect(); } catch (_) {} analyserSink = null; }
    analyser = ctx.createAnalyser();
    analyser.fftSize = ctx.sampleRate > 64000 ? 8192 : 4096;
    timeBuf = new Float32Array(analyser.fftSize);
    try {
      analyserSink = ctx.createGain();
      analyserSink.gain.value = 0;
      analyser.connect(analyserSink);
      analyserSink.connect(ctx.destination);
    } catch (_) { analyserSink = null; }
    return analyser;
  }

  function freqToNoteInfo(hz, a4) {
    if (!Number.isFinite(hz) || hz < 28 || hz > 4200) return null;
    const ref = Number(a4);
    const midiFloat = 69 + 12 * Math.log2(hz / ((Number.isFinite(ref) && ref > 0) ? ref : 440));
    const midi = Math.round(midiFloat);
    const cents = Math.round((midiFloat - midi) * 100);
    const name = NOTE_NAMES[((midi % 12) + 12) % 12];
    const oct = Math.floor(midi / 12) - 1;
    return { note: name + oct, cents, hz, midi };
  }

  let cmndBuf = null;
  let cachedDialTheme = '';
  let cachedDialW = 0;
  let dialInk2 = '#64748b', dialAccent = '#3b82f6', dialWarn = '#d97706';

  /* YIN Cumulative Mean Normalized Difference (CMNDF) pitch detector:
     Takes the FIRST strong dip below threshold (zero sub-harmonic lock) and supports
     down to 36 Hz (Bass E1 = 41.2 Hz) across 44.1 / 48 / 96 kHz with a 4096/8192-sample buffer. */
  function detectPitch(buf, sampleRate) {
    const n = buf.length;
    let rms = 0;
    for (let i = 0; i < n; i++) rms += buf[i] * buf[i];
    rms = Math.sqrt(rms / n);
    if (rms < 0.008) return 0;

    const half = Math.floor(n / 2);
    const minLag = Math.max(8, Math.floor(sampleRate / 1400));
    const maxLag = Math.min(half - 2, Math.ceil(sampleRate / 36));
    if (maxLag <= minLag + 2) return 0;

    if (!cmndBuf || cmndBuf.length < maxLag + 2) cmndBuf = new Float32Array(maxLag + 2);
    const cmnd = cmndBuf;
    cmnd[0] = 1;
    let runningSum = 0;
    for (let tau = 1; tau <= maxLag + 1; tau++) {
      let diff = 0;
      for (let i = 0; i < half; i++) {
        const d = buf[i] - buf[i + tau];
        diff += d * d;
      }
      runningSum += diff;
      cmnd[tau] = runningSum > 1e-12 ? (diff * tau) / runningSum : 1;
    }

    const THRESH = 0.15;
    let bestLag = -1;
    for (let tau = minLag; tau <= maxLag; tau++) {
      if (cmnd[tau] < THRESH) {
        while (tau + 1 <= maxLag && cmnd[tau + 1] < cmnd[tau]) tau++;
        bestLag = tau;
        break;
      }
    }
    if (bestLag < 0) return 0;

    /* Parabolic interpolation around bestLag for sub-cent accuracy */
    const yL = cmnd[Math.max(1, bestLag - 1)];
    const y0 = cmnd[bestLag];
    const yR = cmnd[Math.min(maxLag + 1, bestLag + 1)];
    const denom = 2 * (yL - 2 * y0 + yR);
    const shift = Math.abs(denom) > 1e-12 ? (yL - yR) / denom : 0;
    const refinedLag = bestLag + Math.max(-0.5, Math.min(0.5, shift));
    if (refinedLag <= 0) return 0;
    const hz = sampleRate / refinedLag;
    return (hz >= 34 && hz <= 1500) ? hz : 0;
  }

  function stopMic() {
    micToken++;
    micPending = false;
    state.micActive = false;
    if (micSource) { try { micSource.disconnect(); } catch (_) {} micSource = null; }
    if (micStream) { try { micStream.getTracks().forEach((t) => t.stop()); } catch (_) {} micStream = null; }
    if (micBtn) micBtn.classList.remove('active');
    if (!state.genActive) {
      state.detectedHz = 0;
      state.detectedNote = '--';
      state.detectedCents = 0;
      ensureRaf();
    }
  }

  function stopGen() {
    state.genActive = false;
    state.selfTestActive = false;
    const oldOsc = genOsc;
    const oldNoise = genNoise;
    const oldGain = genGain;
    const ctx = (oldGain && oldGain.context) || HX._sharedAudioCtx;
    genOsc = null;
    genNoise = null;
    genGain = null;
    if (oldGain && ctx && ctx.state === 'running') {
      const now = ctx.currentTime;
      try {
        oldGain.gain.cancelScheduledValues(now);
        oldGain.gain.setValueAtTime(oldGain.gain.value, now);
        oldGain.gain.linearRampToValueAtTime(0.00001, now + 0.015);
      } catch (_) {}
      setTimeout(() => {
        if (oldOsc) { try { oldOsc.stop(); oldOsc.disconnect(); } catch (_) {} }
        if (oldNoise) { try { oldNoise.stop(); oldNoise.disconnect(); } catch (_) {} }
        try { oldGain.disconnect(); } catch (_) {}
      }, 25);
    } else {
      if (oldOsc) { try { oldOsc.stop(); oldOsc.disconnect(); } catch (_) {} }
      if (oldNoise) { try { oldNoise.stop(); oldNoise.disconnect(); } catch (_) {} }
      if (oldGain) { try { oldGain.disconnect(); } catch (_) {} }
    }
    if (genBtn) { genBtn.classList.remove('active'); genBtn.textContent = 'Start Tone'; }
    if (testBtn) testBtn.classList.remove('active');
    if (!state.micActive) {
      state.detectedHz = 0;
      state.detectedNote = '--';
      state.detectedCents = 0;
      ensureRaf();
    }
  }

  function createNoiseBuffer(ctx, isPink) {
    const len = ctx.sampleRate * 2;
    const buf = ctx.createBuffer(1, len, ctx.sampleRate);
    const d = buf.getChannelData(0);
    if (!isPink) {
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * 0.5;
      return buf;
    }
    /* Paul Kellet 7-stage pink noise filter */
    let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0;
    for (let i = 0; i < len; i++) {
      const w = Math.random() * 2 - 1;
      b0 = 0.99886 * b0 + w * 0.0555179;
      b1 = 0.99332 * b1 + w * 0.0750759;
      b2 = 0.96900 * b2 + w * 0.1538520;
      b3 = 0.86650 * b3 + w * 0.3104856;
      b4 = 0.55000 * b4 + w * 0.5329522;
      b5 = -0.7616 * b5 - w * 0.0168980;
      d[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + w * 0.5362) * 0.08;
      b6 = w * 0.115926;
    }
    return buf;
  }

  function startGen(opts) {
    stopGen();
    const ctx = getAudioCtx();
    if (!ctx) {
      setStatus('Web Audio unavailable in this browser');
      return;
    }
    ensureAnalyser(ctx);
    const db = Math.max(-36, Math.min(-6, Number.isFinite(state.genDb) ? state.genDb : -18));
    const lin = Math.pow(10, db / 20);
    genGain = ctx.createGain();
    genGain.gain.setValueAtTime(0.00001, ctx.currentTime);
    genGain.gain.linearRampToValueAtTime(lin, ctx.currentTime + 0.015);
    genGain.connect(ctx.destination);
    genGain.connect(analyser);

    const wave = (opts && opts.wave) || state.genWave;
    state.genWave = wave;
    if (waveSel && waveSel.value !== wave) waveSel.value = wave;
    const rawFreq = Number((opts && opts.freq) || state.genFreq);
    const freq = Number.isFinite(rawFreq) && rawFreq > 0 ? Math.min(rawFreq, ctx.sampleRate / 2 - 1) : 440;
    if (wave === 'sine') {
      genOsc = ctx.createOscillator();
      genOsc.type = 'sine';
      genOsc.frequency.setValueAtTime(freq, ctx.currentTime);
      genOsc.connect(genGain);
      genOsc.start();
    } else {
      genNoise = ctx.createBufferSource();
      genNoise.buffer = createNoiseBuffer(ctx, wave === 'pink');
      genNoise.loop = true;
      genNoise.connect(genGain);
      genNoise.start();
    }
    state.genActive = true;
    ensureRaf();
    if (opts && opts.selfTest) {
      state.selfTestActive = true;
      if (testBtn) testBtn.classList.add('active');
      setStatus('Self-test tone active (' + freq.toFixed(1) + ' Hz)');
    } else {
      if (genBtn) { genBtn.classList.add('active'); genBtn.textContent = 'Stop Tone'; }
      setStatus('Generator running (' + wave.toUpperCase() + (wave === 'sine' ? ' ' + Math.round(freq) + ' Hz' : '') + ' @ ' + db + ' dBFS)');
    }
  }

  async function toggleMic() {
    if (state.micActive || micPending) {
      stopMic();
      setStatus('Mic tuner paused');
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setStatus('Microphone input unavailable — use Test A4 or Reference Strings');
      return;
    }
    const myTok = ++micToken;
    micPending = true;
    try {
      const ctx = getAudioCtx();
      if (!ctx) { micPending = false; setStatus('Web Audio unavailable'); return; }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
      micPending = false;
      if (!state.open || myTok !== micToken) {
        try { stream.getTracks().forEach((t) => t.stop()); } catch (_) {}
        return;
      }
      micStream = stream;
      /* the shared context may have been closed and made again while the permission prompt was up */
      const liveCtx = getAudioCtx();
      if (!liveCtx) {
        try { stream.getTracks().forEach((t) => t.stop()); } catch (_) {}
        micStream = null;
        setStatus('Web Audio unavailable');
        return;
      }
      ensureAnalyser(liveCtx);
      micSource = liveCtx.createMediaStreamSource(micStream);
      micSource.connect(analyser);
      /* unplugging the microphone or taking the permission away ends the track: stop listening cleanly */
      try {
        stream.getTracks().forEach((t) => {
          t.addEventListener('ended', () => {
            if (micStream !== stream) return;
            stopMic();
            setStatus('Microphone disconnected — press Listen (Mic) to try again');
          });
        });
      } catch (_) {}
      state.micActive = true;
      ensureRaf();
      if (micBtn) micBtn.classList.add('active');
      setStatus('Listening to microphone input…');
    } catch (err) {
      if (myTok !== micToken) return;   // stopped or closed while waiting: nothing to report
      micPending = false;
      if (micSource) { try { micSource.disconnect(); } catch (_) {} micSource = null; }
      if (micStream) { try { micStream.getTracks().forEach((t) => t.stop()); } catch (_) {} micStream = null; }
      const name = err && err.name;
      if (name === 'NotFoundError' || name === 'DevicesNotFoundError' || name === 'OverconstrainedError') {
        setStatus('No microphone found — use Test A4 or Reference Strings');
      } else if (name === 'NotReadableError' || name === 'TrackStartError' || name === 'AbortError') {
        setStatus('Microphone is busy in another app — use Test A4 or Reference Strings');
      } else if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') {
        setStatus('Mic permission denied — use Test A4 or Reference Strings');
      } else {
        setStatus('Could not start the microphone — use Test A4 or Reference Strings');
      }
    }
  }

  function setStatus(msg) {
    state.statusText = msg;
    if (statusEl) statusEl.textContent = msg;
  }

  function drawDial() {
    if (!canvas) return;
    if (!cachedDialW) {
      const rect = canvas.getBoundingClientRect();
      cachedDialW = Math.max(200, Math.round(rect.width || 380));
    }
    const w = cachedDialW;
    const hPx = 112;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(hPx * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(hPx * dpr);
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, hPx);

    const cx = w / 2;
    const cy = hPx + 24;
    const rad = Math.min(w * 0.42, 118);

    const tName = (document.documentElement && document.documentElement.dataset && document.documentElement.dataset.theme) || 'dark';
    if (tName !== cachedDialTheme) {
      cachedDialTheme = tName;
      const cs = getComputedStyle(document.documentElement);
      dialInk2 = cs.getPropertyValue('--tx2').trim() || '#64748b';
      dialAccent = cs.getPropertyValue('--ok').trim() || '#3b82f6';
      dialWarn = cs.getPropertyValue('--warn').trim() || '#d97706';
    }
    const ink2 = dialInk2, good = '#16a34a', accent = dialAccent, warn = dialWarn;

    /* Background arc (-50c to +50c) */
    const startA = -Math.PI * 0.80;
    const endA = -Math.PI * 0.20;
    ctx.strokeStyle = 'rgba(148,163,184,0.22)';
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.arc(cx, cy, rad, startA, endA);
    ctx.stroke();

    /* In-tune green center arc (-5c..+5c) */
    const midA = -Math.PI * 0.5;
    const span = (endA - startA) * 0.06;
    ctx.strokeStyle = good;
    ctx.lineWidth = 5;
    ctx.beginPath();
    ctx.arc(cx, cy, rad, midA - span, midA + span);
    ctx.stroke();

    /* Tick marks (-50, -25, 0, +25, +50) */
    ctx.fillStyle = ink2;
    ctx.font = '600 10px -apple-system, sans-serif';
    ctx.textAlign = 'center';
    [-50, -25, 0, 25, 50].forEach((c) => {
      const t = (c + 50) / 100;
      const a = startA + t * (endA - startA);
      const x1 = cx + Math.cos(a) * (rad - 6);
      const y1 = cy + Math.sin(a) * (rad - 6);
      const x2 = cx + Math.cos(a) * (rad + 6);
      const y2 = cy + Math.sin(a) * (rad + 6);
      ctx.strokeStyle = c === 0 ? good : 'rgba(148,163,184,0.45)';
      ctx.lineWidth = c === 0 ? 2 : 1.2;
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
      const lx = cx + Math.cos(a) * (rad - 18);
      const ly = cy + Math.sin(a) * (rad - 18) + 3;
      ctx.fillText(c === 0 ? '0' : (c > 0 ? '+' + c : String(c)), lx, ly);
    });

    /* Needle */
    const active = state.detectedHz > 0;
    const clampedCents = Math.max(-50, Math.min(50, state.detectedCents));
    const na = startA + ((clampedCents + 50) / 100) * (endA - startA);
    const inTune = active && Math.abs(state.detectedCents) <= 3;
    ctx.strokeStyle = !active ? 'rgba(148,163,184,0.35)' : (inTune ? good : (Math.abs(state.detectedCents) <= 12 ? accent : warn));
    ctx.lineWidth = 2.6;
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(cx, cy - 16);
    ctx.lineTo(cx + Math.cos(na) * (rad - 4), cy + Math.sin(na) * (rad - 4));
    ctx.stroke();
  }

  function ensureRaf() {
    if (state.open && !rafId) rafId = requestAnimationFrame(tick);
  }

  function tick() {
    if (!state.open) { rafId = 0; return; }
    if (document.hidden) { rafId = 0; return; }
    const nowMs = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
    const listening = (state.micActive || state.genActive) && analyser && timeBuf;
    /* pitch detection is the heavy part: about 30 readings a second is as smooth to the eye as one per frame */
    if (listening && nowMs - lastDetectAt < 30) {
      rafId = requestAnimationFrame(tick);
      return;
    }
    if (listening) {
      lastDetectAt = nowMs;
      analyser.getFloatTimeDomainData(timeBuf);
      const hz = detectPitch(timeBuf, analyser.context.sampleRate);
      if (hz > 0) {
        const info = freqToNoteInfo(hz, state.a4Hz);
        if (info) {
          state.detectedHz = info.hz;
          state.detectedNote = info.note;
          state.detectedCents = info.cents;
        }
      } else {
        state.detectedHz = 0;
        state.detectedNote = '--';
        state.detectedCents = 0;
      }
    } else if (!state.micActive && !state.genActive) {
      state.detectedHz = 0;
      state.detectedNote = '--';
      state.detectedCents = 0;
    }

    const inTune = state.detectedHz > 0 && Math.abs(state.detectedCents) <= 3;
    if (noteEl) {
      noteEl.textContent = state.detectedNote;
      noteEl.classList.toggle('in-tune', inTune);
    }
    if (centsEl) {
      centsEl.textContent = state.detectedHz > 0
        ? (state.detectedCents > 0 ? '+' : '') + state.detectedCents + ' cents'
        : '0 cents';
      centsEl.classList.toggle('in-tune', inTune);
    }
    if (hzEl) {
      hzEl.textContent = state.detectedHz > 0 ? state.detectedHz.toFixed(2) + ' Hz' : '---.-- Hz';
    }
    drawDial();
    if (state.micActive || state.genActive) {
      rafId = requestAnimationFrame(tick);
    } else {
      rafId = 0;
    }
  }
  document.addEventListener('visibilitychange', () => {
    if (document.hidden || !state.open) return;
    /* coming back to the tab: wake the audio if the browser put it to sleep while a tone or the mic was on */
    if (state.micActive || state.genActive) getAudioCtx();
    ensureRaf();
  });

  function renderStrings() {
    if (!stringsWrap) return;
    stringsWrap.replaceChildren();
    const p = TUNING_PRESETS[state.presetKey] || TUNING_PRESETS.guitar;
    p.notes.forEach(([label, hz]) => {
      const btn = h('button.hx-tuner-str-btn', {
        type: 'button',
        title: 'Audition ' + label + ' (' + hz.toFixed(1) + ' Hz)',
        onclick: () => {
          state.genWave = 'sine';
          state.genFreq = hz;
          if (freqSlider) freqSlider.value = String(Math.round(hz));
          if (freqValEl) freqValEl.textContent = Math.round(hz) + ' Hz';
          startGen({ wave: 'sine', freq: hz, selfTest: true });
        },
      }, label);
      stringsWrap.appendChild(btn);
    });
  }

  function buildDrawer() {
    if (drawer) return drawer;
    canvas = h('canvas.hx-tuner-canvas', { width: 380, height: 112 });
    noteEl = h('div.hx-tuner-note#hxTunerNote', null, '--');
    centsEl = h('div.hx-tuner-cents#hxTunerCents', null, '0 cents');
    hzEl = h('div#hxTunerHz', null, '---.-- Hz');
    statusEl = h('div.hx-tuner-status#hxTunerStatus', null, state.statusText);

    micBtn = h('button.hx-tuner-btn#hxTunerMicBtn', { type: 'button', onclick: toggleMic }, 'Listen (Mic)');
    testBtn = h('button.hx-tuner-btn#hxTunerTestBtn', {
      type: 'button',
      onclick: () => {
        if (state.selfTestActive) { stopGen(); setStatus('Self-test stopped'); return; }
        state.genWave = 'sine';
        state.genFreq = state.a4Hz;
        startGen({ wave: 'sine', freq: state.a4Hz, selfTest: true });
      },
    }, 'Test A4');

    const a4Sel = h('select.hx-tuner-select#hxTunerA4', {
      'aria-label': 'A4 Reference Pitch',
      onchange: (e) => { state.a4Hz = Number(e.target.value) || 440; },
    }, ...[432, 440, 442, 444].map((hz) => h('option', { value: String(hz), selected: hz === 440 }, 'A4 = ' + hz + ' Hz')));

    const presetSel = h('select.hx-tuner-select#hxTunerPreset', {
      'aria-label': 'Instrument Tuning Reference',
      onchange: (e) => { state.presetKey = e.target.value; renderStrings(); },
    }, ...Object.keys(TUNING_PRESETS).map((k) => h('option', { value: k, selected: k === state.presetKey }, TUNING_PRESETS[k].label)));

    stringsWrap = h('div.hx-tuner-strings#hxTunerStrings');
    renderStrings();

    waveSel = h('select.hx-tuner-select#hxGenWave', {
      'aria-label': 'Signal Generator Waveform',
      onchange: (e) => {
        state.genWave = e.target.value;
        if (state.genActive && !state.selfTestActive) startGen();
      },
    },
      h('option', { value: 'sine', selected: true }, 'Sine Wave'),
      h('option', { value: 'pink' }, 'Pink Noise'),
      h('option', { value: 'white' }, 'White Noise'),
    );

    genBtn = h('button.hx-tuner-btn.danger#hxGenToggleBtn', {
      type: 'button',
      onclick: () => {
        if (state.genActive && !state.selfTestActive) { stopGen(); setStatus('Signal generator stopped'); }
        else startGen();
      },
    }, 'Start Tone');

    freqValEl = h('span.hx-tuner-val#hxGenFreqVal', null, state.genFreq + ' Hz');
    freqSlider = h('input#hxGenFreq', {
      type: 'range', min: 40, max: 4000, step: 1, value: state.genFreq,
      'aria-label': 'Generator Frequency',
      oninput: (e) => {
        state.genFreq = Number(e.target.value) || 440;
        freqValEl.textContent = state.genFreq + ' Hz';
        if (genOsc && HX._sharedAudioCtx) genOsc.frequency.setTargetAtTime(state.genFreq, HX._sharedAudioCtx.currentTime, 0.015);
      },
    });

    dbValEl = h('span.hx-tuner-val#hxGenDbVal', null, state.genDb + ' dB');
    const dbSlider = h('input#hxGenDb', {
      type: 'range', min: -36, max: -6, step: 1, value: state.genDb,
      'aria-label': 'Generator Level (dBFS)',
      oninput: (e) => {
        state.genDb = Math.max(-36, Math.min(-6, Number(e.target.value) || -18));
        dbValEl.textContent = state.genDb + ' dB';
        if (genGain && HX._sharedAudioCtx) genGain.gain.setTargetAtTime(Math.pow(10, state.genDb / 20), HX._sharedAudioCtx.currentTime, 0.015);
      },
    });

    const quickFreqs = h('div.hx-tuner-strings', null, ...[60, 100, 440, 1000, 4000].map((hz) =>
      h('button.hx-tuner-str-btn', {
        type: 'button',
        onclick: () => {
          state.genFreq = hz;
          freqSlider.value = String(hz);
          freqValEl.textContent = hz + ' Hz';
          if (genOsc && HX._sharedAudioCtx) genOsc.frequency.setTargetAtTime(hz, HX._sharedAudioCtx.currentTime, 0.015);
        },
      }, hz >= 1000 ? (hz / 1000) + 'k' : hz + 'Hz')
    ));

    drawer = h('aside.hx-tuner-drawer#hxTunerDrawer', { role: 'region', 'aria-label': 'Chromatic Tuner and Signal Generator', hidden: true },
      h('div.hx-tuner-head', null,
        h('div.hx-tuner-title', null, 'Chromatic Tuner & Signal Generator', h('span.hx-tuner-badge', null, typeof HX.prettyKey === 'function' ? HX.prettyKey('⌥⇧U') : '⌥⇧U')),
        h('button.hx-tuner-close#hxTunerClose', { type: 'button', 'aria-label': 'Close Tuner', onclick: close }, '×'),
      ),
      h('div.hx-tuner-body', null,
        h('div.hx-tuner-dial-wrap', null,
          canvas,
          h('div.hx-tuner-readout', null,
            noteEl,
            h('div.hx-tuner-meta', null, centsEl, hzEl),
          ),
        ),
        h('div.hx-tuner-row', null, micBtn, testBtn, a4Sel),
        h('div.hx-tuner-row', null, presetSel, stringsWrap),
        h('div.hx-tuner-section', null,
          h('div.hx-tuner-sec-h', null, h('span', null, 'Calibration Signal Generator'), h('span', null, 'Safety Limit -6 dBFS')),
          h('div.hx-tuner-row', null, waveSel, genBtn),
          h('div.hx-tuner-slider-row', null, h('span', null, 'Freq'), freqSlider, freqValEl),
          quickFreqs,
          h('div.hx-tuner-slider-row', null, h('span', null, 'Level'), dbSlider, dbValEl),
        ),
        statusEl,
      ),
    );
    document.body.appendChild(drawer);
    return drawer;
  }

  window.addEventListener('resize', () => { cachedDialW = 0; ensureRaf(); });
  if (typeof HX.on === 'function') HX.on('theme', () => { cachedDialTheme = ''; ensureRaf(); });

  function open() {
    buildDrawer();
    state.open = true;
    cachedDialW = 0;
    drawer.hidden = false;
    if (rafId) cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(tick);
  }

  function close() {
    state.open = false;
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
    stopMic();
    stopGen();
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
    if (!e.metaKey && !e.ctrlKey && e.altKey && e.shiftKey && e.code === 'KeyU' && !isTextEditable) {
      e.preventDefault();
      toggle();
    }
  });

  function wireMenu() {
    const btn = document.getElementById('btnOptTunerGen');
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

  HX.tunerGen = { open, close, toggle, freqToNoteInfo, detectPitch, isOpen: () => state.open };
})();
