/* HypnoDAW · Studio-Grade Expandable 32-Track Hardware Loop Station Audio Engine (window.HX.looperAudio)
 * Boss RC-505 × TC Ditto ergonomics with:
 *   - Dedicated Per-Slot Zero-Bleed Audio/MIDI Routing Matrix:
 *     'drums' | 'synth' | 'input_1' | 'input_2' | 'stereo_1_2' | 'all'
 *     Exposes getAudioContext(), getDrumBus(), getSynthBus() so HX.mpeDrums & HX.mpeSynth
 *     route directly into capture & master monitor buses.
 *   - Per-Slot assignedSource ('follow' or locked), auto-stamping on empty record, & 1-click Live Rig Preset.
 *   - Grid Mode (DAW BPM + fixed bars + non-bleeding metronome) vs Freeform Mode
 *     (exact millisecond masterDurationSec set by 1st loop; subsequent loops snap to 1x/2x/3x...).
 *   - Seamless delegation to HX.mpeDrums (24-pad MPE Drum Kit, 10 kits) & HX.mpeSynth (40-patch MPE & Classic Synth)
 *     with clean-room built-in WebAudio & headless/Node VM fallbacks.
 * Strict CSP safe: pure WebAudio DSP & state engine without dynamic HTML or script evaluation.
 */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const SLOT_COUNT = 8;
  const MAX_SLOTS = 32;
  const PEAK_BINS = 64;
  const MAX_UNDO = 16;
  const DEFAULT_SR = 48000;
  const MAX_LOOP_SEC = 60;
  const VALID_INPUTS = ['drums', 'synth', 'input_1', 'input_2', 'stereo_1_2', 'all'];
  const VALID_SLOT_SOURCES = ['follow', 'drums', 'synth', 'input_1', 'input_2', 'stereo_1_2', 'all'];
  const VALID_CYCLES = ['rec_play_overdub', 'rec_overdub_play'];
  const VALID_QUANTIZE = ['Off', '1 Beat', '1 Bar'];
  const VALID_TIMING_MODES = ['grid', 'freeform'];
  const VALID_SPEEDS = [0.5, 1, 2];

  const SOURCE_BADGES = {
    follow: 'FOLLOW',
    drums: 'DRUMS',
    synth: 'SYNTH',
    input_1: 'IN 1',
    input_2: 'IN 2',
    stereo_1_2: 'ST 1+2',
    all: 'ALL',
  };

  /* ── Exact 24-Pad Push 3 Lower-3-Row MPE Drum Kit Layout (mirrors HX.mpeDrums.PADS) ── */
  const DRUM_KIT_PADS = [
    // Row 2 (top drum row — 8 Clicks, Hats & Accessories)
    { id: 'hat_closed',    row: 2, col: 0, label: 'CH HAT',   category: 'acc',   color: 'cyan',    note: 52 },
    { id: 'hat_open',      row: 2, col: 1, label: 'OP HAT',   category: 'acc',   color: 'teal',    note: 53 },
    { id: 'micro_click',   row: 2, col: 2, label: 'CLICK',    category: 'acc',   color: 'white',   note: 54 },
    { id: 'shaker',        row: 2, col: 3, label: 'SHAKER',   category: 'acc',   color: 'emerald', note: 55 },
    { id: 'tambourine',    row: 2, col: 4, label: 'TAMB',     category: 'acc',   color: 'lime',    note: 56 },
    { id: 'woodblock',     row: 2, col: 5, label: 'WOODBLK',  category: 'acc',   color: 'cobalt',  note: 57 },
    { id: 'cowbell',       row: 2, col: 6, label: 'COWBELL',  category: 'acc',   color: 'violet',  note: 58 },
    { id: 'crash_ride',    row: 2, col: 7, label: 'CRASH',    category: 'acc',   color: 'yellow',  note: 59 },
    // Row 1 (middle drum row — 8 Snares, Claps & Rimshots)
    { id: 'snare_crisp',   row: 1, col: 0, label: 'CRISP SN', category: 'snare', color: 'amber',   note: 44 },
    { id: 'snare_909',     row: 1, col: 1, label: '909 SN',   category: 'snare', color: 'amber',   note: 45 },
    { id: 'clap_fat',      row: 1, col: 2, label: 'FAT CLAP', category: 'snare', color: 'orange',  note: 46 },
    { id: 'rimshot',       row: 1, col: 3, label: 'RIMSHOT',  category: 'snare', color: 'yellow',  note: 47 },
    { id: 'sidestick',     row: 1, col: 4, label: 'SIDESTK',  category: 'snare', color: 'brass',   note: 48 },
    { id: 'snare_trap',    row: 1, col: 5, label: 'TRAP SN',  category: 'snare', color: 'magenta', note: 49 },
    { id: 'snare_lofi',    row: 1, col: 6, label: 'LOFI SN',  category: 'snare', color: 'amber',   note: 50 },
    { id: 'snap_noise',    row: 1, col: 7, label: 'SNAP',     category: 'snare', color: 'pink',    note: 51 },
    // Row 0 (bottom row — 8 Distinct Kicks)
    { id: 'kick_808',      row: 0, col: 0, label: '808 SUB',  category: 'kick',  color: 'crimson', note: 36 },
    { id: 'kick_punch',    row: 0, col: 1, label: 'PUNCH BD', category: 'kick',  color: 'crimson', note: 37 },
    { id: 'kick_909',      row: 0, col: 2, label: '909 KICK', category: 'kick',  color: 'red',     note: 38 },
    { id: 'kick_acoustic', row: 0, col: 3, label: 'ACOUSTIC', category: 'kick',  color: 'orange',  note: 39 },
    { id: 'kick_dist',     row: 0, col: 4, label: 'DIST BD',  category: 'kick',  color: 'crimson', note: 40 },
    { id: 'kick_sub',      row: 0, col: 5, label: 'SUB THMP', category: 'kick',  color: 'red',     note: 41 },
    { id: 'kick_lofi',     row: 0, col: 6, label: 'LOFI BD',  category: 'kick',  color: 'amber',   note: 42 },
    { id: 'kick_tech',     row: 0, col: 7, label: 'TECH BD',  category: 'kick',  color: 'orange',  note: 43 },
  ];

  // Backward-compatible legacy aliases for older Push 3 / drummer IDs
  const LEGACY_DRUM_ALIASES = {
    kick: 'kick_808',
    sub808: 'kick_sub',
    snare: 'snare_crisp',
    clap: 'clap_fat',
    rim: 'rimshot',
    snap: 'snap_noise',
    hat_c: 'hat_closed',
    hat_p: 'hat_closed',
    hat_o: 'hat_open',
    tamb: 'tambourine',
    crash: 'crash_ride',
    ride: 'crash_ride',
    tom_l: 'kick_acoustic',
    tom_m: 'kick_lofi',
    tom_h: 'woodblock',
    conga_l: 'kick_lofi',
    conga_h: 'woodblock',
    bongo: 'sidestick',
  };

  const DRUM_PAD_MAP = {};
  for (let i = 0; i < DRUM_KIT_PADS.length; i++) {
    DRUM_PAD_MAP[DRUM_KIT_PADS[i].id] = DRUM_KIT_PADS[i];
  }

  function clamp(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return n < lo ? lo : n > hi ? hi : n;
  }

  function nowMs() {
    if (typeof performance !== 'undefined' && typeof performance.now === 'function') {
      return performance.now();
    }
    return Date.now();
  }

  function midiToHz(midi) {
    return 440 * Math.pow(2, (Number(midi) - 69) / 12);
  }

  function softClip(x) {
    // C1-continuous smooth soft limiter: exact unity below 0.90, smooth knee above (zero waveform discontinuity)
    const ax = x < 0 ? -x : x;
    if (ax <= 0.90) return x;
    const limited = 0.90 + 0.095 * Math.tanh((ax - 0.90) / 0.095);
    return x < 0 ? -limited : limited;
  }

  function sourceToBadge(src) {
    return SOURCE_BADGES[String(src || 'follow')] || 'DRUMS';
  }

  function estimateImpliedBpm(durationSec) {
    const sec = Number(durationSec);
    if (!Number.isFinite(sec) || sec <= 0.05) return 120;
    const beatCandidates = [1, 2, 4, 8, 16, 32, 64];
    let bestBpm = 120;
    let bestScore = Infinity;
    for (let i = 0; i < beatCandidates.length; i++) {
      const bpm = (beatCandidates[i] * 60) / sec;
      const penalty = (bpm >= 75 && bpm <= 160) ? 0 : 1000;
      const score = penalty + Math.abs(bpm - 118);
      if (score < bestScore) {
        bestScore = score;
        bestBpm = bpm;
      }
    }
    return Math.round(clamp(bestBpm, 40, 240));
  }

  function computePeaks(pcmL, pcmR, lengthSamples, bins) {
    const out = new Array(bins);
    const len = Math.max(0, Math.min(lengthSamples || 0, pcmL ? pcmL.length : 0));
    if (!pcmL || len === 0) {
      for (let i = 0; i < bins; i++) out[i] = 0;
      return out;
    }
    const step = len / bins;
    for (let b = 0; b < bins; b++) {
      const start = Math.floor(b * step);
      const end = Math.max(start + 1, Math.min(len, Math.floor((b + 1) * step)));
      const stride = Math.max(1, Math.floor((end - start) / 48));
      let peak = 0;
      for (let i = start; i < end; i += stride) {
        const aL = Math.abs(pcmL[i] || 0);
        const aR = pcmR ? Math.abs(pcmR[i] || 0) : aL;
        const m = aL > aR ? aL : aR;
        if (m > peak) peak = m;
      }
      out[b] = clamp(peak, 0, 1);
    }
    return out;
  }

  function applyLoopCrossfade(pcmL, pcmR, lengthSamples, overhangL, overhangR) {
    if (!pcmL || lengthSamples < 64) return;
    // Check if continuous post-loop overhang samples were captured past sample N-1
    const ovLen = overhangL ? Math.min(overhangL.length, Math.min(2048, Math.floor(lengthSamples / 6))) : 0;
    const hasOverhang = ovLen >= 64;

    // 1. Short raised-cosine fade-in at sample 0 so start[0] === 0.0 ALWAYS without dulling Beat 1's kick attack:
    //    64 samples (~1.3ms) when overhang wraps across the seam; 128 samples (~2.7ms) on hard manual cut.
    const inFade = Math.min(hasOverhang ? 64 : 128, Math.floor(lengthSamples / 16));
    for (let i = 0; i < inFade; i++) {
      const g = 0.5 * (1 - Math.cos((Math.PI * i) / inFade));
      pcmL[i] *= g;
      if (pcmR) pcmR[i] *= g;
    }

    if (hasOverhang) {
      // 2a. Sample-continuous wrap-tail blend: pcm[N-1] flows directly into overhang[0] with ZERO step discontinuity!
      //     Do NOT fade pcm[N-1] down to 0 here — fading N-1 to 0 while adding overhang[0] at sample 0 causes a loud click.
      for (let i = 0; i < ovLen; i++) {
        const w = 0.5 * (1 + Math.cos((Math.PI * i) / ovLen));
        pcmL[i] = softClip(pcmL[i] + overhangL[i] * w);
        if (pcmR && overhangR) {
          pcmR[i] = softClip(pcmR[i] + overhangR[i] * w);
        }
      }
    } else {
      // 2b. No overhang captured (e.g. manual/freeform stop right at the cut):
      //     Smooth 256-sample (~5.3ms) raised-cosine fade-out at the loop end so N-1 -> 0 meets cleanly at 0.0
      //     with zero pop even on a deep 50Hz 808 sub bass wave.
      const endFade = Math.min(256, Math.floor(lengthSamples / 12));
      for (let i = 0; i < endFade; i++) {
        const g = 0.5 * (1 + Math.cos((Math.PI * (i + 1)) / endFade));
        const idx = lengthSamples - endFade + i;
        pcmL[idx] *= g;
        if (pcmR) pcmR[idx] *= g;
      }
    }
  }

  function computeGateMatrix(source) {
    const s = String(source || 'drums');
    if (s === 'drums') {
      return { drums: 1, synth: 0, input_1_L: 0, input_1_R: 0, input_2_L: 0, input_2_R: 0, input_1: 0, input_2: 0 };
    }
    if (s === 'synth') {
      return { drums: 0, synth: 1, input_1_L: 0, input_1_R: 0, input_2_L: 0, input_2_R: 0, input_1: 0, input_2: 0 };
    }
    if (s === 'input_1') {
      return { drums: 0, synth: 0, input_1_L: 1, input_1_R: 1, input_2_L: 0, input_2_R: 0, input_1: 1, input_2: 0 };
    }
    if (s === 'input_2') {
      return { drums: 0, synth: 0, input_1_L: 0, input_1_R: 0, input_2_L: 1, input_2_R: 1, input_1: 0, input_2: 1 };
    }
    if (s === 'stereo_1_2') {
      return { drums: 0, synth: 0, input_1_L: 1, input_1_R: 0, input_2_L: 0, input_2_R: 1, input_1: 1, input_2: 1 };
    }
    // 'all': drums + synth + stereo hardware input all feed captureBus
    return { drums: 1, synth: 1, input_1_L: 1, input_1_R: 0, input_2_L: 0, input_2_R: 1, input_1: 1, input_2: 1 };
  }

  function createLooperAudio() {
    const listeners = new Map();

    // Global engine settings
    const config = {
      timingMode: 'grid', // 'grid' (default DAW BPM + bars) | 'freeform' (1st loop sets masterDurationSec)
      metronome: false,
      masterDurationSec: null,
      impliedBpm: null,
      globalInput: 'drums', // 'drums' | 'synth' | 'input_1' | 'input_2' | 'stereo_1_2' | 'all'
      activeSourceLabel: 'DRUMS',
      activeCaptureSource: 'drums',
      busGates: computeGateMatrix('drums'),
      monitor: false,
      cycleOrder: 'rec_play_overdub', // 'rec_play_overdub' | 'rec_overdub_play'
      defaultBars: 4,
      quantize: '1 Bar',
      tempo: 120,
      selectedSlot: 0,
      slotOffset: 0,
      masterLoopSamples: 0,
      masterOriginMs: nowMs(),
      inputDeviceId: '',
      inputStatus: 'idle',
      inputError: '',
      availableInputs: [],
      hasWebAudio: false,
      lastDrumHit: null,
    };

    // WebAudio graph references
    let ctx = null;
    let masterGain = null;
    let masterLimiter = null;
    let captureBus = null;
    let captureProc = null;
    let captureWorklet = null;
    let captureWorkletReady = false;
    let captureWorkletLoading = false;
    let captureSink = null;
    let arrangeRecEnabled = false;
    let arrangeRecActive = false;
    let arrangeRecBusy = false;
    let arrangeRecStartMs = 0;
    let arrangeRecStartBeat = 0;
    let arrangeRecChunksL = [];
    let arrangeRecChunksR = [];
    let arrangeRecSamples = 0;
    let arrangeRecProc = null;
    let arrangeRecSink = null;
    let monitorGain = null;
    let synthBus = null;
    let synthMonitorGain = null;
    let synthToCapture = null;
    let drumBus = null;
    let drumMonitorGain = null;
    let drumToCapture = null;
    let noiseBuffer = null;
    let mediaStream = null;
    let mediaSource = null;
    let inputSplitter = null;
    let ch1ToCaptureL = null;
    let ch1ToCaptureR = null;
    let ch2ToCaptureL = null;
    let ch2ToCaptureR = null;
    let captureMerger = null;
    let vuSplitter = null;
    let vuAnalyserL = null;
    let vuAnalyserR = null;
    let vuTimeL = null;
    let vuTimeR = null;
    let synthVuPeak = 0;
    let drumVuPeak = 0;
    let inputLevelL = 0;
    let inputLevelR = 0;
    let metTimer = null;
    let metNextTime = 0;
    let metBeatIdx = 0;
    let recWatchdogTimer = null;
    let connectedDrumsRef = null;
    let connectedSynthRef = null;
    const LATE_TAP_GRACE = 0.35;
    const TRACK_FX_SPECS = [
      { id: 'smart_eq',     label: 'SMART EQ',  min: -1, max: 1, def: 0, bipolar: true },
      { id: 'smart_comp',   label: 'SMART CMP', min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'drive',        label: 'DRIVE',     min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'filter',       label: 'FILTER',    min: -1, max: 1, def: 0, bipolar: true },
      { id: 'width',        label: 'WIDTH',     min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'smart_delay',  label: 'SMART DLY', min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'smart_reverb', label: 'SMART REV', min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'pump',         label: 'PUMP',      min: 0,  max: 1, def: 0, bipolar: false },
    ];
    const MASTER_FX_SPECS = [
      { id: 'filter', label: 'FILTER', min: -1, max: 1, def: 0, bipolar: true },
      { id: 'reverb', label: 'REVERB', min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'delay',  label: 'DELAY',  min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'pump',   label: 'PUMP',   min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'trance', label: 'TRANCE', min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'drive',  label: 'DRIVE',  min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'crush',  label: 'LO-FI',  min: 0,  max: 1, def: 0, bipolar: false },
      { id: 'width',  label: 'WIDTH',  min: -1, max: 1, def: 0, bipolar: true },
    ];
    function defaultTrackFx() {
      const o = {};
      for (let i = 0; i < TRACK_FX_SPECS.length; i++) o[TRACK_FX_SPECS[i].id] = TRACK_FX_SPECS[i].def;
      return o;
    }
    function defaultMasterFx() {
      const o = {};
      for (let i = 0; i < MASTER_FX_SPECS.length; i++) o[MASTER_FX_SPECS[i].id] = MASTER_FX_SPECS[i].def;
      return o;
    }
    config.fxMode = 'none';
    config.masterFx = defaultMasterFx();
    config.masterFxBypass = false;

    let sharedDelayBus = null;
    let sharedDelayL = null;
    let sharedDelayR = null;
    let sharedDelayFbL = null;
    let sharedDelayFbR = null;
    let sharedDelayFilt = null;
    let sharedDelayOut = null;
    let sharedRevBus = null;
    let sharedRevConv = null;
    let sharedRevOut = null;
    let masterFxFilter = null;
    let masterFxDrive = null;
    let masterFxDriveGain = null;
    let masterFxCrush = null;
    let masterFxPumpGain = null;
    let masterFxWidthDelay = null;
    let masterFxWidthWet = null;
    let masterFxDelaySend = null;
    let masterFxRevSend = null;
    let fxModTimer = null;

    function buildDriveCurve(driveAmt, compAmt) {
      const n = 1024;
      const curve = new Float32Array(n);
      const drv = 1.0 + clamp(driveAmt, 0, 1) * 7.5;
      const cmp = clamp(compAmt, 0, 1);
      const norm = Math.tanh(drv);
      for (let i = 0; i < n; i++) {
        let x = (i * 2) / (n - 1) - 1;
        if (cmp > 0.005) {
          const ax = Math.abs(x);
          const lifted = Math.pow(ax, 1.0 - cmp * 0.44);
          x = (x < 0 ? -lifted : lifted);
        }
        if (driveAmt > 0.005) {
          x = Math.tanh((x + 0.06 * driveAmt * x * x) * drv) / Math.max(0.001, norm);
        }
        curve[i] = clamp(x, -1, 1);
      }
      return curve;
    }

    function buildCrushCurve(crushAmt) {
      const n = 1024;
      const curve = new Float32Array(n);
      const amt = clamp(crushAmt, 0, 1);
      if (amt <= 0.01) {
        for (let i = 0; i < n; i++) curve[i] = (i * 2) / (n - 1) - 1;
        return curve;
      }
      const steps = Math.max(4, Math.round(48 * Math.pow(1 - amt * 0.88, 2.0)));
      for (let i = 0; i < n; i++) {
        const x = (i * 2) / (n - 1) - 1;
        const q = Math.round(x * steps) / steps;
        curve[i] = x * (1 - amt) + q * amt;
      }
      return curve;
    }

    function buildReverbIr(ac) {
      const sr = ac.sampleRate || DEFAULT_SR;
      const len = Math.floor(sr * 2.2);
      const buf = ac.createBuffer(2, len, sr);
      for (let ch = 0; ch < 2; ch++) {
        const d = buf.getChannelData(ch);
        let lp = 0;
        let seed = ch === 0 ? 1234567 : 7654321;
        for (let i = 0; i < len; i++) {
          seed = (seed * 1664525 + 1013904223) | 0;
          const rnd = ((seed >>> 0) / 4294967295) * 2 - 1;
          const t = i / len;
          const env = Math.pow(1 - t, 2.75) * (i < 640 ? (i / 640) : 1.0);
          lp = lp * 0.62 + rnd * 0.38;
          d[i] = lp * env * 0.65;
        }
      }
      return buf;
    }

    function updateSharedDelayTempo() {
      if (!ctx || !sharedDelayL || !sharedDelayR) return;
      const beatSec = 60 / clamp(getTempo(), 40, 240);
      const tNow = ctx.currentTime;
      try {
        sharedDelayL.delayTime.setTargetAtTime(clamp(beatSec * 0.75, 0.06, 1.4), tNow, 0.03);
        sharedDelayR.delayTime.setTargetAtTime(clamp(beatSec * 0.5, 0.06, 1.4), tNow, 0.03);
      } catch (_) {}
    }

    function buildMasterFxBus() {
      if (!ctx || !masterGain || !masterLimiter) return;
      if (typeof ctx.createBiquadFilter !== 'function') return;

      sharedDelayBus = ctx.createGain();
      sharedDelayBus.gain.value = 1.0;
      sharedDelayL = ctx.createDelay(2.0);
      sharedDelayR = ctx.createDelay(2.0);
      sharedDelayFbL = ctx.createGain();
      sharedDelayFbR = ctx.createGain();
      sharedDelayFbL.gain.value = 0.44;
      sharedDelayFbR.gain.value = 0.44;
      sharedDelayFilt = ctx.createBiquadFilter();
      sharedDelayFilt.type = 'lowpass';
      sharedDelayFilt.frequency.value = 3400;
      sharedDelayOut = ctx.createGain();
      sharedDelayOut.gain.value = 0.82;
      const dMerger = ctx.createChannelMerger(2);
      sharedDelayBus.connect(sharedDelayFilt);
      sharedDelayFilt.connect(sharedDelayL);
      sharedDelayL.connect(sharedDelayFbL);
      sharedDelayFbL.connect(sharedDelayR);
      sharedDelayR.connect(sharedDelayFbR);
      sharedDelayFbR.connect(sharedDelayL);
      sharedDelayL.connect(dMerger, 0, 0);
      sharedDelayR.connect(dMerger, 0, 1);
      dMerger.connect(sharedDelayOut);
      sharedDelayOut.connect(masterLimiter);
      updateSharedDelayTempo();

      sharedRevBus = ctx.createGain();
      sharedRevBus.gain.value = 1.0;
      sharedRevOut = ctx.createGain();
      sharedRevOut.gain.value = 0.85;
      if (typeof ctx.createConvolver === 'function') {
        sharedRevConv = ctx.createConvolver();
        sharedRevConv.buffer = buildReverbIr(ctx);
        sharedRevBus.connect(sharedRevConv);
        sharedRevConv.connect(sharedRevOut);
      } else {
        sharedRevBus.connect(sharedRevOut);
      }
      sharedRevOut.connect(masterLimiter);

      masterFxFilter = ctx.createBiquadFilter();
      masterFxFilter.type = 'lowpass';
      masterFxFilter.frequency.value = 20000;
      masterFxFilter.Q.value = 0.7;

      masterFxDrive = typeof ctx.createWaveShaper === 'function' ? ctx.createWaveShaper() : ctx.createGain();
      if (masterFxDrive.curve !== undefined) masterFxDrive.curve = buildDriveCurve(0, 0);
      masterFxDriveGain = ctx.createGain();
      masterFxDriveGain.gain.value = 1.0;

      masterFxCrush = typeof ctx.createWaveShaper === 'function' ? ctx.createWaveShaper() : ctx.createGain();
      if (masterFxCrush.curve !== undefined) masterFxCrush.curve = buildCrushCurve(0);

      masterFxPumpGain = ctx.createGain();
      masterFxPumpGain.gain.value = 1.0;

      masterFxWidthDelay = ctx.createDelay(0.05);
      masterFxWidthDelay.delayTime.value = 0.011;
      masterFxWidthWet = ctx.createGain();
      masterFxWidthWet.gain.value = 0.0;

      masterFxDelaySend = ctx.createGain();
      masterFxDelaySend.gain.value = 0.0;
      masterFxRevSend = ctx.createGain();
      masterFxRevSend.gain.value = 0.0;

      try { masterGain.disconnect(); } catch (_) {}
      masterGain.connect(masterFxFilter);
      masterFxFilter.connect(masterFxDrive);
      masterFxDrive.connect(masterFxDriveGain);
      masterFxDriveGain.connect(masterFxCrush);
      masterFxCrush.connect(masterFxPumpGain);
      masterFxPumpGain.connect(masterLimiter);
      masterFxPumpGain.connect(masterFxWidthDelay);
      masterFxWidthDelay.connect(masterFxWidthWet);
      masterFxWidthWet.connect(masterLimiter);
      masterFxPumpGain.connect(masterFxDelaySend);
      masterFxDelaySend.connect(sharedDelayBus);
      masterFxPumpGain.connect(masterFxRevSend);
      masterFxRevSend.connect(sharedRevBus);

      applyMasterFxNodes();
    }

    function ensureSlotFxNodes(s) {
      if (!ctx || !masterGain || !s) return;
      if (s.fxNodes) return;
      if (!s.gainNode) {
        s.gainNode = ctx.createGain();
        s.gainNode.gain.value = s.level;
      }
      if (typeof ctx.createBiquadFilter !== 'function') {
        try { s.gainNode.disconnect(); } catch (_) {}
        s.gainNode.connect(masterGain);
        return;
      }
      const eqLow = ctx.createBiquadFilter();
      eqLow.type = 'lowshelf';
      eqLow.frequency.value = 160;
      eqLow.gain.value = 0;

      const eqMid = ctx.createBiquadFilter();
      eqMid.type = 'peaking';
      eqMid.frequency.value = 2600;
      eqMid.Q.value = 1.1;
      eqMid.gain.value = 0;

      const eqHigh = ctx.createBiquadFilter();
      eqHigh.type = 'highshelf';
      eqHigh.frequency.value = 7200;
      eqHigh.gain.value = 0;

      const flt = ctx.createBiquadFilter();
      flt.type = 'lowpass';
      flt.frequency.value = 20000;
      flt.Q.value = 0.7;

      const shaper = typeof ctx.createWaveShaper === 'function' ? ctx.createWaveShaper() : ctx.createGain();
      if (shaper.curve !== undefined) shaper.curve = buildDriveCurve(0, 0);
      const makeup = ctx.createGain();
      makeup.gain.value = 1.0;

      const pumpG = ctx.createGain();
      pumpG.gain.value = 1.0;

      const widthDel = ctx.createDelay(0.05);
      widthDel.delayTime.value = 0.013;
      const widthWet = ctx.createGain();
      widthWet.gain.value = 0.0;

      const dlySend = ctx.createGain();
      dlySend.gain.value = 0.0;
      const revSend = ctx.createGain();
      revSend.gain.value = 0.0;

      try { s.gainNode.disconnect(); } catch (_) {}
      s.gainNode.connect(eqLow);
      eqLow.connect(eqMid);
      eqMid.connect(eqHigh);
      eqHigh.connect(flt);
      flt.connect(shaper);
      shaper.connect(makeup);
      makeup.connect(pumpG);
      pumpG.connect(masterGain);
      pumpG.connect(widthDel);
      widthDel.connect(widthWet);
      widthWet.connect(masterGain);
      if (sharedDelayBus) {
        pumpG.connect(dlySend);
        dlySend.connect(sharedDelayBus);
      }
      if (sharedRevBus) {
        pumpG.connect(revSend);
        revSend.connect(sharedRevBus);
      }
      s.fxNodes = { eqLow, eqMid, eqHigh, flt, shaper, makeup, pumpG, widthDel, widthWet, dlySend, revSend };
      applySlotFxNodes(s);
    }

    function applySlotFxNodes(s) {
      if (!ctx || !s || !s.fxNodes) return;
      const t = ctx.currentTime;
      const n = s.fxNodes;
      const byp = !!s.fx_bypass;
      const fx = s.fx || defaultTrackFx();
      const eq = byp ? 0 : clamp(fx.smart_eq || 0, -1, 1);
      const cmp = byp ? 0 : clamp(fx.smart_comp || 0, 0, 1);
      const drv = byp ? 0 : clamp(fx.drive || 0, 0, 1);
      const flt = byp ? 0 : clamp(fx.filter || 0, -1, 1);
      const wid = byp ? 0 : clamp(fx.width || 0, 0, 1);
      const dly = byp ? 0 : clamp(fx.smart_delay || 0, 0, 1);
      const rev = byp ? 0 : clamp(fx.smart_reverb || 0, 0, 1);

      n.eqLow.gain.setTargetAtTime(-eq * 6.5 + cmp * 1.8, t, 0.015);
      n.eqMid.gain.setTargetAtTime((eq > 0 ? eq * 4.0 : eq * 1.5) + cmp * 1.4, t, 0.015);
      n.eqHigh.gain.setTargetAtTime(eq * 7.5 + cmp * 1.2, t, 0.015);

      if (flt < -0.025) {
        n.flt.type = 'lowpass';
        const f = 140 * Math.pow(18500 / 140, 1 - Math.abs(flt));
        n.flt.frequency.setTargetAtTime(clamp(f, 120, 20000), t, 0.015);
        n.flt.Q.setTargetAtTime(0.8 + Math.abs(flt) * 5.2, t, 0.015);
      } else if (flt > 0.025) {
        n.flt.type = 'highpass';
        const f = 35 * Math.pow(5200 / 35, flt);
        n.flt.frequency.setTargetAtTime(clamp(f, 25, 6000), t, 0.015);
        n.flt.Q.setTargetAtTime(0.8 + flt * 4.5, t, 0.015);
      } else {
        n.flt.type = 'lowpass';
        n.flt.frequency.setTargetAtTime(20000, t, 0.015);
        n.flt.Q.setTargetAtTime(0.7, t, 0.015);
      }

      if (n.shaper && n.shaper.curve !== undefined) {
        n.shaper.curve = buildDriveCurve(drv, cmp);
      }
      n.makeup.gain.setTargetAtTime(1.0 + cmp * 0.25 - drv * 0.14, t, 0.02);
      n.widthWet.gain.setTargetAtTime(wid * 0.52, t, 0.02);
      n.dlySend.gain.setTargetAtTime(dly * 0.72, t, 0.02);
      n.revSend.gain.setTargetAtTime(rev * 0.85, t, 0.02);
      if (byp || (fx.pump || 0) <= 0.01) {
        n.pumpG.gain.setTargetAtTime(1.0, t, 0.02);
      }
      syncPumpGateTimer();
    }

    function applyMasterFxNodes() {
      if (!ctx || !masterFxFilter) return;
      const t = ctx.currentTime;
      const byp = !!config.masterFxBypass;
      const mf = config.masterFx || defaultMasterFx();
      const flt = byp ? 0 : clamp(mf.filter || 0, -1, 1);
      const rev = byp ? 0 : clamp(mf.reverb || 0, 0, 1);
      const dly = byp ? 0 : clamp(mf.delay || 0, 0, 1);
      const drv = byp ? 0 : clamp(mf.drive || 0, 0, 1);
      const cr = byp ? 0 : clamp(mf.crush || 0, 0, 1);
      const wid = byp ? 0 : clamp(mf.width || 0, -1, 1);

      if (flt < -0.025) {
        masterFxFilter.type = 'lowpass';
        const f = 130 * Math.pow(19000 / 130, 1 - Math.abs(flt));
        masterFxFilter.frequency.setTargetAtTime(clamp(f, 110, 20000), t, 0.015);
        masterFxFilter.Q.setTargetAtTime(0.85 + Math.abs(flt) * 6.0, t, 0.015);
      } else if (flt > 0.025) {
        masterFxFilter.type = 'highpass';
        const f = 35 * Math.pow(5800 / 35, flt);
        masterFxFilter.frequency.setTargetAtTime(clamp(f, 25, 6500), t, 0.015);
        masterFxFilter.Q.setTargetAtTime(0.85 + flt * 5.0, t, 0.015);
      } else {
        masterFxFilter.type = 'lowpass';
        masterFxFilter.frequency.setTargetAtTime(20000, t, 0.015);
        masterFxFilter.Q.setTargetAtTime(0.7, t, 0.015);
      }

      if (masterFxDrive && masterFxDrive.curve !== undefined) {
        masterFxDrive.curve = buildDriveCurve(drv, 0);
      }
      if (masterFxDriveGain) masterFxDriveGain.gain.setTargetAtTime(1.0 - drv * 0.16, t, 0.02);
      if (masterFxCrush && masterFxCrush.curve !== undefined) {
        masterFxCrush.curve = buildCrushCurve(cr);
      }
      if (masterFxDelaySend) masterFxDelaySend.gain.setTargetAtTime(dly * 0.78, t, 0.02);
      if (masterFxRevSend) masterFxRevSend.gain.setTargetAtTime(rev * 0.92, t, 0.02);
      if (masterFxWidthWet) masterFxWidthWet.gain.setTargetAtTime(wid > 0 ? wid * 0.52 : 0, t, 0.02);
      if (byp || ((mf.pump || 0) <= 0.01 && (mf.trance || 0) <= 0.01)) {
        if (masterFxPumpGain) masterFxPumpGain.gain.setTargetAtTime(1.0, t, 0.02);
      }
      syncPumpGateTimer();
    }

    const TRANCE_GATE_PATTERN = [1, 0, 1, 1, 0, 1, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0];

    function syncPumpGateTimer() {
      const needMaster = !config.masterFxBypass && ((config.masterFx.pump || 0) > 0.01 || (config.masterFx.trance || 0) > 0.01);
      const needSlot = slots.some((sl) => !sl.fx_bypass && sl.fx && (sl.fx.pump || 0) > 0.01);
      if (!needMaster && !needSlot) {
        if (fxModTimer !== null) {
          clearInterval(fxModTimer);
          fxModTimer = null;
        }
        return;
      }
      if (fxModTimer !== null || disposed) return;
      fxModTimer = setInterval(() => {
        if (disposed || !ctx) return;
        const t = ctx.currentTime;
        const beats = t * (clamp(getTempo(), 40, 240) / 60);
        const beatFrac = beats - Math.floor(beats);
        const step16 = Math.floor(beats * 4) % 16;
        for (let i = 0; i < slots.length; i++) {
          const sl = slots[i];
          if (!sl.fxNodes) continue;
          const p = (!sl.fx_bypass && sl.fx) ? clamp(sl.fx.pump || 0, 0, 1) : 0;
          const gVal = p > 0.01 ? (1.0 - p * 0.82 * Math.pow(1.0 - beatFrac, 2.3)) : 1.0;
          sl.fxNodes.pumpG.gain.setTargetAtTime(clamp(gVal, 0.08, 1.0), t, 0.008);
        }
        if (masterFxPumpGain) {
          const mp = !config.masterFxBypass ? clamp(config.masterFx.pump || 0, 0, 1) : 0;
          const mt = !config.masterFxBypass ? clamp(config.masterFx.trance || 0, 0, 1) : 0;
          let mg = mp > 0.01 ? (1.0 - mp * 0.85 * Math.pow(1.0 - beatFrac, 2.2)) : 1.0;
          if (mt > 0.01) {
            const gOpen = TRANCE_GATE_PATTERN[step16] ? 1.0 : (1.0 - mt * 0.92);
            mg *= gOpen;
          }
          masterFxPumpGain.gain.setTargetAtTime(clamp(mg, 0.06, 1.0), t, 0.006);
        }
      }, 24);
    }

    function setFxMode(mode, toggle) {
      const m = ['none', 'track', 'master'].includes(String(mode || '').toLowerCase())
        ? String(mode).toLowerCase()
        : 'none';
      config.fxMode = (toggle && config.fxMode === m) ? 'none' : m;
      emit('state', getState());
      return config.fxMode;
    }

    function setTrackFx(slotIdx, param, val, isDelta) {
      const idx = clamp(slotIdx != null ? slotIdx : config.selectedSlot, 0, slots.length - 1);
      const s = slots[idx];
      if (!s) return null;
      config.selectedSlot = idx;
      let spec = null;
      if (typeof param === 'number') spec = TRACK_FX_SPECS[param] || null;
      else spec = TRACK_FX_SPECS.find((sp) => sp.id === String(param || '').toLowerCase()) || null;
      if (!spec) return Object.assign({}, s.fx);
      const cur = s.fx[spec.id] != null ? s.fx[spec.id] : spec.def;
      const next = isDelta
        ? clamp(cur + Number(val || 0) * (spec.max - spec.min), spec.min, spec.max)
        : clamp(Number(val), spec.min, spec.max);
      s.fx[spec.id] = Math.round(next * 10000) / 10000;
      s.fx_bypass = false;
      if (ctx) ensureSlotFxNodes(s);
      applySlotFxNodes(s);
      scheduleAutosave();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return Object.assign({}, s.fx);
    }

    function toggleTrackFxBypass(slotIdx) {
      const idx = clamp(slotIdx != null ? slotIdx : config.selectedSlot, 0, slots.length - 1);
      const s = slots[idx];
      if (!s) return false;
      s.fx_bypass = !s.fx_bypass;
      applySlotFxNodes(s);
      scheduleAutosave();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return s.fx_bypass;
    }

    function resetTrackFx(slotIdx) {
      const idx = clamp(slotIdx != null ? slotIdx : config.selectedSlot, 0, slots.length - 1);
      const s = slots[idx];
      if (!s) return null;
      s.fx = defaultTrackFx();
      s.fx_bypass = false;
      applySlotFxNodes(s);
      scheduleAutosave();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return Object.assign({}, s.fx);
    }

    function setMasterFx(param, val, isDelta) {
      let spec = null;
      if (typeof param === 'number') spec = MASTER_FX_SPECS[param] || null;
      else spec = MASTER_FX_SPECS.find((sp) => sp.id === String(param || '').toLowerCase()) || null;
      if (!spec) return Object.assign({}, config.masterFx);
      const cur = config.masterFx[spec.id] != null ? config.masterFx[spec.id] : spec.def;
      const next = isDelta
        ? clamp(cur + Number(val || 0) * (spec.max - spec.min), spec.min, spec.max)
        : clamp(Number(val), spec.min, spec.max);
      config.masterFx[spec.id] = Math.round(next * 10000) / 10000;
      config.masterFxBypass = false;
      applyMasterFxNodes();
      scheduleAutosave();
      emit('state', getState());
      return Object.assign({}, config.masterFx);
    }

    function toggleMasterFxBypass() {
      config.masterFxBypass = !config.masterFxBypass;
      applyMasterFxNodes();
      scheduleAutosave();
      emit('state', getState());
      return config.masterFxBypass;
    }

    function resetMasterFx(dropOnly) {
      if (dropOnly) {
        config.masterFx.filter = 0;
        config.masterFx.reverb = 0;
        config.masterFx.delay = 0;
        config.masterFx.trance = 0;
      } else {
        config.masterFx = defaultMasterFx();
      }
      config.masterFxBypass = false;
      applyMasterFxNodes();
      scheduleAutosave();
      emit('state', getState());
      return Object.assign({}, config.masterFx);
    }
    const fallbackSynthVoices = new Map();
    const clearAllUndoStack = [];
    let lastUndoSlot = -1;
    let lastActionWasClearAll = false;
    let autosaveTimer = null;
    let autosaveDbPromise = null;
    let lastAutosaveAt = 0;
    const AUTOSAVE_DB_NAME = 'hx_looper_autosave_v1';
    const AUTOSAVE_STORE = 'sessions';
    const AUTOSAVE_KEY = 'latest';
    let disposed = false;

    function openAutosaveDb() {
      if (autosaveDbPromise) return autosaveDbPromise;
      if (typeof indexedDB === 'undefined' || !indexedDB || typeof indexedDB.open !== 'function') {
        return Promise.resolve(null);
      }
      autosaveDbPromise = new Promise((resolve) => {
        try {
          const req = indexedDB.open(AUTOSAVE_DB_NAME, 1);
          req.onupgradeneeded = () => {
            try {
              const db = req.result;
              if (!db.objectStoreNames.contains(AUTOSAVE_STORE)) {
                db.createObjectStore(AUTOSAVE_STORE);
              }
            } catch (_) {}
          };
          req.onsuccess = () => resolve(req.result || null);
          req.onerror = () => resolve(null);
        } catch (_) {
          resolve(null);
        }
      });
      return autosaveDbPromise;
    }

    function writeAutosaveNow() {
      if (disposed) return Promise.resolve(false);
      return openAutosaveDb().then((db) => {
        if (!db) return false;
        return new Promise((resolve) => {
          try {
            const payload = {
              version: 1,
              savedAt: Date.now(),
              timingMode: config.timingMode,
              tempo: config.tempo,
              defaultBars: config.defaultBars,
              slotOffset: config.slotOffset,
              slotCount: slots.length,
              masterLoopSamples: config.masterLoopSamples,
              masterDurationSec: config.masterDurationSec,
              impliedBpm: config.impliedBpm,
              masterFx: Object.assign({}, config.masterFx),
              masterFxBypass: !!config.masterFxBypass,
              slots: slots.map((sl) => ({
                slot: sl.slot,
                name: sl.name,
                bars: sl.bars,
                multiplier: sl.multiplier,
                level: sl.level,
                muted: sl.muted,
                speed: sl.speed,
                reverse: sl.reverse,
                fx: Object.assign({}, sl.fx),
                fx_bypass: !!sl.fx_bypass,
                assignedSource: sl.assignedSource,
                stampedSource: sl.stampedSource,
                sourceBadge: sl.sourceBadge,
                layers: sl.layers,
                has_audio: sl.has_audio,
                lengthSamples: sl.lengthSamples,
                sampleRate: sl.sampleRate,
                peaks: sl.peaks.slice(),
                pcmL: sl.has_audio && sl.pcmL ? new Float32Array(sl.pcmL) : null,
                pcmR: sl.has_audio && sl.pcmR ? new Float32Array(sl.pcmR) : null,
              })),
            };
            let settled = false;
            const finish = (ok) => {
              if (settled) return;
              settled = true;
              resolve(ok);
            };
            const tx = db.transaction(AUTOSAVE_STORE, 'readwrite');
            const req = tx.objectStore(AUTOSAVE_STORE).put(payload, AUTOSAVE_KEY);
            tx.oncomplete = () => {
              lastAutosaveAt = payload.savedAt;
              finish(true);
            };
            tx.onerror = () => finish(false);
            tx.onabort = () => finish(false);
            if (req && typeof req === 'object') {
              req.onerror = () => finish(false);
            }
          } catch (_) {
            resolve(false);
          }
        });
      });
    }

    function scheduleAutosave() {
      if (disposed || typeof indexedDB === 'undefined') return;
      if (autosaveTimer !== null) clearTimeout(autosaveTimer);
      autosaveTimer = setTimeout(() => {
        autosaveTimer = null;
        writeAutosaveNow();
      }, 350);
    }

    function sanitizeSampleRate(sr) {
      const n = Number(sr);
      if (Number.isFinite(n) && n >= 8000 && n <= 384000) return Math.round(n);
      const ctxSr = ctx && Number.isFinite(ctx.sampleRate) && ctx.sampleRate >= 8000 && ctx.sampleRate <= 384000
        ? Math.round(ctx.sampleRate)
        : DEFAULT_SR;
      return ctxSr;
    }

    function coerceFloat32Array(raw) {
      if (!raw) return null;
      if (raw instanceof Float32Array) return raw;
      if (Array.isArray(raw) || (ArrayBuffer.isView(raw) && !(raw instanceof DataView))) {
        try {
          return new Float32Array(raw);
        } catch (_) {
          return null;
        }
      }
      return null;
    }

    function restoreAutosave() {
      return openAutosaveDb().then((db) => {
        if (!db || disposed) return false;
        return new Promise((resolve) => {
          let settled = false;
          const finish = (ok) => {
            if (settled) return;
            settled = true;
            resolve(ok);
          };
          try {
            const tx = db.transaction(AUTOSAVE_STORE, 'readonly');
            const req = tx.objectStore(AUTOSAVE_STORE).get(AUTOSAVE_KEY);
            tx.onabort = () => finish(false);
            tx.onerror = () => finish(false);
            req.onsuccess = () => {
              try {
                const data = req.result;
                if (!data || !Array.isArray(data.slots) || !data.slots.some((x) => x && x.has_audio && x.pcmL)) {
                  finish(false);
                  return;
                }
                // Never overwrite live loops recorded during this session
                if (slots.some((sl) => sl.has_audio || sl.state === 'recording' || sl.state === 'overdubbing')) {
                  finish(false);
                  return;
                }
                const wantCount = Math.min(MAX_SLOTS, Math.max(SLOT_COUNT, data.slotCount || data.slots.length));
                while (slots.length < wantCount) {
                  slots.push(makeSlot(slots.length, 'input_1'));
                }
                if (data.timingMode && VALID_TIMING_MODES.includes(data.timingMode)) config.timingMode = data.timingMode;
                if (typeof data.defaultBars === 'number' && Number.isFinite(data.defaultBars) && data.defaultBars >= 1) config.defaultBars = clamp(data.defaultBars, 1, 16);
                if (typeof data.slotOffset === 'number' && Number.isFinite(data.slotOffset)) config.slotOffset = clamp(data.slotOffset, 0, Math.max(0, slots.length - 8));
                if (typeof data.masterLoopSamples === 'number' && Number.isFinite(data.masterLoopSamples) && data.masterLoopSamples > 0) config.masterLoopSamples = Math.floor(data.masterLoopSamples);
                if (typeof data.masterDurationSec === 'number' && Number.isFinite(data.masterDurationSec) && data.masterDurationSec > 0) config.masterDurationSec = data.masterDurationSec;
                if (typeof data.impliedBpm === 'number' && Number.isFinite(data.impliedBpm) && data.impliedBpm > 0) config.impliedBpm = data.impliedBpm;
                if (data.masterFx && typeof data.masterFx === 'object') {
                  config.masterFx = Object.assign(defaultMasterFx(), data.masterFx);
                  config.masterFxBypass = !!data.masterFxBypass;
                  applyMasterFxNodes();
                }
                lastAutosaveAt = Number(data.savedAt || Date.now());

                for (let i = 0; i < Math.min(slots.length, data.slots.length); i++) {
                  const src = data.slots[i];
                  const dst = slots[i];
                  if (!src || !dst) continue;
                  dst.bars = Number.isFinite(Number(src.bars)) && Number(src.bars) >= 1 ? clamp(Math.round(src.bars), 1, 16) : 4;
                  dst.multiplier = Number.isFinite(Number(src.multiplier)) && Number(src.multiplier) >= 1 ? clamp(Math.round(src.multiplier), 1, 16) : 1;
                  dst.level = clamp(src.level != null ? src.level : 0.85, 0, 1);
                  dst.muted = !!src.muted;
                  dst.speed = VALID_SPEEDS.includes(src.speed) ? src.speed : 1;
                  dst.reverse = !!src.reverse;
                  if (src.fx && typeof src.fx === 'object') {
                    dst.fx = Object.assign(defaultTrackFx(), src.fx);
                    dst.fx_bypass = !!src.fx_bypass;
                  }
                  dst.assignedSource = src.assignedSource || 'follow';
                  dst.stampedSource = src.stampedSource || null;
                  dst.sourceBadge = src.sourceBadge || '';
                  dst.inputSource = dst.assignedSource === 'follow' ? null : dst.assignedSource;
                  if (src.has_audio && src.pcmL) {
                    const rawL = coerceFloat32Array(src.pcmL);
                    const rawR = coerceFloat32Array(src.pcmR) || rawL;
                    const declaredLen = Number.isFinite(Number(src.lengthSamples)) ? Math.floor(Number(src.lengthSamples)) : 0;
                    const maxLen = Math.min(DEFAULT_SR * MAX_LOOP_SEC, rawL ? rawL.length : 0, rawR ? rawR.length : 0);
                    const len = declaredLen > 0 ? Math.min(declaredLen, maxLen) : 0;
                    if (rawL && rawR && len > 0) {
                      const cleanL = new Float32Array(len);
                      const cleanR = new Float32Array(len);
                      for (let k = 0; k < len; k++) {
                        const vL = rawL[k];
                        const vR = rawR[k];
                        cleanL[k] = Number.isFinite(vL) ? vL : 0;
                        cleanR[k] = Number.isFinite(vR) ? vR : 0;
                      }
                      dst.pcmL = cleanL;
                      dst.pcmR = cleanR;
                      dst.lengthSamples = len;
                      dst.sampleRate = sanitizeSampleRate(src.sampleRate);
                      dst.has_audio = true;
                      dst.layers = Math.max(1, Number.isFinite(Number(src.layers)) ? Math.floor(Number(src.layers)) : 1);
                      dst.state = 'stopped'; // Restored safely stopped so audio never blasts unexpectedly on boot
                      const validPeaks = Array.isArray(src.peaks) && src.peaks.length === PEAK_BINS && src.peaks.every((p) => Number.isFinite(Number(p)));
                      dst.peaks = validPeaks
                        ? src.peaks.map((p) => clamp(p, 0, 1))
                        : computePeaks(dst.pcmL, dst.pcmR, dst.lengthSamples, PEAK_BINS);
                      rebuildSlotBuffers(dst);
                    }
                  }
                }
                emit('autosave_restored', { savedAt: lastAutosaveAt, count: slots.filter((x) => x.has_audio).length });
                emit('state', getState());
                finish(true);
              } catch (_) {
                finish(false);
              }
            };
            req.onerror = () => finish(false);
          } catch (_) {
            finish(false);
          }
        });
      });
    }

    function clearAutosave() {
      return openAutosaveDb().then((db) => {
        if (!db) return false;
        return new Promise((resolve) => {
          let settled = false;
          const finish = (ok) => {
            if (settled) return;
            settled = true;
            resolve(ok);
          };
          try {
            const tx = db.transaction(AUTOSAVE_STORE, 'readwrite');
            tx.objectStore(AUTOSAVE_STORE).delete(AUTOSAVE_KEY);
            tx.oncomplete = () => { lastAutosaveAt = 0; finish(true); };
            tx.onerror = () => finish(false);
            tx.onabort = () => finish(false);
          } catch (_) { finish(false); }
        });
      });
    }

    function makeSlot(idx, assignedSrc) {
      const src = assignedSrc && VALID_SLOT_SOURCES.includes(assignedSrc) ? assignedSrc : 'follow';
      const s = {
        slot: idx,
        name: 'LOOP ' + (idx + 1),
        state: 'empty', // empty | armed | recording | overdubbing | playing | muted | stopped
        bars: config.defaultBars || 4,
        multiplier: 1,
        phase: 0,
        level: 0.85,
        muted: false,
        solo: false,
        speed: 1,
        reverse: false,
        fx: defaultTrackFx(),
        fx_bypass: false,
        fxNodes: null,
        assignedSource: src,
        stampedSource: src === 'follow' ? null : src,
        sourceBadge: src === 'follow' ? '' : sourceToBadge(src),
        inputSource: src === 'follow' ? null : src,
        layers: 0,
        has_audio: false,
        pcmL: null,
        pcmR: null,
        lengthSamples: 0,
        sampleRate: DEFAULT_SR,
        peaks: new Array(PEAK_BINS).fill(0),
        undoStack: [],
        recChunksL: [],
        recChunksR: [],
        recSamples: 0,
        recStartMs: 0,
        waitForOnset: false,
        onsetSearchedSamples: 0,
        overdubCursor: 0,
        playStartMs: 0,
        playStartCtxTime: 0,
        playOffsetPhase: 0,
        audioBuffer: null,
        revAudioBuffer: null,
        sourceNode: null,
        gainNode: null,
        lastTransitionMs: 0,
        lastTransitionFrom: 'empty',
      };
      if (ctx && masterGain) {
        const g = ctx.createGain();
        g.gain.value = s.level;
        s.gainNode = g;
        ensureSlotFxNodes(s);
      }
      return s;
    }

    const slots = Array.from({ length: SLOT_COUNT }, (_, idx) => makeSlot(idx, 'follow'));

    function addTrack(opts) {
      if (slots.length >= MAX_SLOTS) return serializeSlot(slots[slots.length - 1]);
      const defSrc = (opts && opts.inputSource)
        || (isHardwareInputSource(config.globalInput) ? config.globalInput : 'input_1');
      const s = makeSlot(slots.length, defSrc);
      slots.push(s);
      if (isHardwareInputSource(defSrc) && config.inputStatus !== 'ready' && config.inputStatus !== 'requesting') {
        enableLiveInput();
      }
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function pageRight(opts) {
      let created = false;
      if (config.slotOffset + 8 >= slots.length && slots.length < MAX_SLOTS) {
        addTrack(opts);
        created = true;
      }
      const maxOff = Math.max(0, slots.length - 8);
      config.slotOffset = Math.min(maxOff, config.slotOffset + 1);
      config.selectedSlot = Math.min(slots.length - 1, config.slotOffset + 7);
      emit('state', getState());
      return {
        slotOffset: config.slotOffset,
        slotCount: slots.length,
        selectedSlot: config.selectedSlot,
        created,
        newSlot: serializeSlot(slots[config.selectedSlot]),
      };
    }

    function pageLeft() {
      config.slotOffset = Math.max(0, config.slotOffset - 1);
      if (config.selectedSlot > config.slotOffset + 7) {
        config.selectedSlot = config.slotOffset + 7;
      }
      emit('state', getState());
      return { slotOffset: config.slotOffset, slotCount: slots.length, selectedSlot: config.selectedSlot, created: false };
    }

    function setSlotOffset(off) {
      const maxOff = Math.max(0, slots.length - 8);
      config.slotOffset = clamp(Math.round(Number(off) || 0), 0, maxOff);
      emit('state', getState());
      return config.slotOffset;
    }

    function emit(ev, payload) {
      const set = listeners.get(ev);
      if (!set || !set.size) return;
      set.forEach((fn) => {
        try {
          fn(payload);
        } catch (_) {}
      });
    }

    function on(ev, fn) {
      if (typeof fn !== 'function') return () => {};
      if (!listeners.has(ev)) listeners.set(ev, new Set());
      listeners.get(ev).add(fn);
      return () => off(ev, fn);
    }

    function off(ev, fn) {
      const set = listeners.get(ev);
      if (set) set.delete(fn);
    }

    function getSampleRate() {
      return (ctx && ctx.sampleRate) ? ctx.sampleRate : DEFAULT_SR;
    }

    function getTempo() {
      if (HX.S && HX.S.session && Number(HX.S.session.tempo) >= 30) {
        config.tempo = clamp((HX.grid && HX.grid.playedTempo ? HX.grid.playedTempo() : HX.S.session.tempo), 30, 300);
      }
      return config.tempo;
    }

    function barsToSamples(bars) {
      const b = Math.max(1, Number(bars) || 4);
      const secPerBeat = 60 / getTempo();
      return Math.max(1024, Math.round(b * 4 * secPerBeat * getSampleRate()));
    }

    function isHardwareInputSource(src) {
      return src === 'input_1' || src === 'input_2' || src === 'stereo_1_2' || src === 'all';
    }

    function effectiveInputSource(slotIdx) {
      const s = slots[clamp(slotIdx, 0, slots.length - 1)];
      if (!s) return config.globalInput;
      if (s.assignedSource && s.assignedSource !== 'follow') {
        return s.assignedSource;
      }
      // During overdubbing on a 'follow' slot, respect active instrument source so user can layer freely,
      // or use stampedSource during initial recording
      if (s.state === 'recording' && s.stampedSource) {
        return s.stampedSource;
      }
      return config.globalInput;
    }

    function activeRecordingSlot() {
      for (let i = 0; i < slots.length; i++) {
        if (slots[i].state === 'recording' || slots[i].state === 'overdubbing') return slots[i];
      }
      return null;
    }

    function sourceAllowsBus(captureSource, busKind) {
      const g = computeGateMatrix(captureSource);
      return !!g[busKind];
    }

    /* ── WebAudio Graph Setup & External MPE Engine Bus Attachment ── */
    function buildNoiseBuffer(c) {
      const len = Math.floor(c.sampleRate * 1.2);
      const buf = c.createBuffer(1, len, c.sampleRate);
      const data = buf.getChannelData(0);
      let seed = 0x51a7c0de;
      for (let i = 0; i < len; i++) {
        seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
        data[i] = (seed / 2147483648) - 1.0;
      }
      return buf;
    }

    function connectExternalEngines() {
      if (HX.mpeDrums && connectedDrumsRef !== HX.mpeDrums) {
        try {
          if (typeof HX.mpeDrums.connectDestination === 'function' && ctx && drumBus) {
            HX.mpeDrums.connectDestination(ctx, drumBus);
            connectedDrumsRef = HX.mpeDrums;
          } else if (typeof HX.mpeDrums.setDestination === 'function' && drumBus) {
            HX.mpeDrums.setDestination(drumBus);
            connectedDrumsRef = HX.mpeDrums;
          }
        } catch (_) {}
      }
      if (HX.mpeSynth && connectedSynthRef !== HX.mpeSynth) {
        try {
          if (typeof HX.mpeSynth.connectDestination === 'function' && ctx && synthBus) {
            HX.mpeSynth.connectDestination(ctx, synthBus);
            connectedSynthRef = HX.mpeSynth;
          } else if (typeof HX.mpeSynth.setDestination === 'function' && synthBus) {
            HX.mpeSynth.setDestination(synthBus);
            connectedSynthRef = HX.mpeSynth;
          }
        } catch (_) {}
      }
    }

    /* Wake the context whenever it is not running. Safari parks it as "interrupted" (not "suspended") after
       another app, a headset change or a sleep took the sound device, and a check for "suspended" alone left the
       Looper silent until the page was reloaded. resume() answers with a promise: a refusal (no user gesture yet)
       is swallowed here instead of surfacing as an unhandled rejection. */
    function wakeContext() {
      if (!ctx || typeof ctx.state !== 'string' || ctx.state === 'running' || ctx.state === 'closed' || typeof ctx.resume !== 'function') return;
      try {
        const p = ctx.resume();
        if (p && typeof p.catch === 'function') p.catch(() => {});
      } catch (_) {}
    }

    function ensureContext() {
      if (disposed) return null;
      if (ctx) {
        wakeContext();
        connectExternalEngines();
        return ctx;
      }
      const AC = root.AudioContext || root.webkitAudioContext;
      if (typeof AC !== 'function') {
        config.hasWebAudio = false;
        return null;
      }
      try {
        try {
          ctx = new AC({ latencyHint: 'interactive' });
        } catch (_) {
          ctx = new AC();
        }
        config.hasWebAudio = true;
      } catch (_) {
        config.hasWebAudio = false;
        return null;
      }

      masterGain = ctx.createGain();
      masterGain.gain.value = 0.92;

      // Zero-latency tanh soft-clipper on the live monitor bus instead of DynamicsCompressorNode
      // (WebAudio DynamicsCompressorNode adds a hardcoded 6ms lookahead delay on every hit).
      if (typeof ctx.createWaveShaper === 'function') {
        masterLimiter = ctx.createWaveShaper();
        const n = 2048;
        const curve = new Float32Array(n);
        for (let i = 0; i < n; i++) {
          const x = (i * 2) / (n - 1) - 1;
          curve[i] = Math.tanh(x * 1.15) / Math.tanh(1.15);
        }
        masterLimiter.curve = curve;
        masterLimiter.oversample = 'none';
        masterGain.connect(masterLimiter);
        masterLimiter.connect(ctx.destination);
      } else {
        masterGain.connect(ctx.destination);
      }
      buildMasterFxBus();

      // Dedicated zero-bleed capture & metering bus (stereo)
      captureBus = ctx.createGain();
      captureBus.gain.value = 1.0;

      captureMerger = ctx.createChannelMerger(2);
      captureMerger.connect(captureBus);

      // Stereo VU analyser branch
      vuSplitter = ctx.createChannelSplitter(2);
      vuAnalyserL = ctx.createAnalyser();
      vuAnalyserR = ctx.createAnalyser();
      vuAnalyserL.fftSize = 256;
      vuAnalyserR.fftSize = 256;
      vuTimeL = new Float32Array(vuAnalyserL.fftSize);
      vuTimeR = new Float32Array(vuAnalyserR.fftSize);
      captureBus.connect(vuSplitter);
      vuSplitter.connect(vuAnalyserL, 0);
      vuSplitter.connect(vuAnalyserR, 1);

      // Hardware input monitor branch -> masterGain (when Monitor In enabled)
      monitorGain = ctx.createGain();
      monitorGain.gain.value = 0.0;
      captureMerger.connect(monitorGain);
      monitorGain.connect(masterGain);

      // Dedicated Synth Bus (HX.mpeSynth + fallback synth):
      // Always heard live on masterGain; gated cleanly into captureBus via synthToCapture
      synthBus = ctx.createGain();
      synthBus.gain.value = 1.08;
      synthMonitorGain = ctx.createGain();
      synthMonitorGain.gain.value = 1.0;
      synthBus.connect(synthMonitorGain);
      synthMonitorGain.connect(masterGain);

      synthToCapture = ctx.createGain();
      synthToCapture.gain.value = 0.0;
      synthBus.connect(synthToCapture);
      synthToCapture.connect(captureBus);

      // Dedicated Drum Bus (HX.mpeDrums + fallback drum synth):
      // Always heard live on masterGain; gated cleanly into captureBus via drumToCapture
      drumBus = ctx.createGain();
      drumBus.gain.value = 0.94;
      drumMonitorGain = ctx.createGain();
      drumMonitorGain.gain.value = 0.96;
      drumBus.connect(drumMonitorGain);
      drumMonitorGain.connect(masterGain);

      drumToCapture = ctx.createGain();
      drumToCapture.gain.value = 1.0;
      drumBus.connect(drumToCapture);
      drumToCapture.connect(captureBus);

      noiseBuffer = buildNoiseBuffer(ctx);

      // Per-slot playback gains -> Per-Slot Smart FX -> masterGain (never loop back into captureBus!)
      for (let i = 0; i < slots.length; i++) {
        const g = ctx.createGain();
        g.gain.value = slots[i].level;
        slots[i].gainNode = g;
        ensureSlotFxNodes(slots[i]);
        if (slots[i].has_audio && slots[i].pcmL && !slots[i].audioBuffer) {
          rebuildSlotBuffers(slots[i]);
        }
      }

      // Install ScriptProcessor fallback immediately so capture works synchronously on frame 0,
      // then seamlessly upgrade to the real-time AudioWorklet thread (zero main-thread glitches!).
      if (typeof ctx.createScriptProcessor === 'function') {
        captureProc = ctx.createScriptProcessor(2048, 2, 2);
        captureSink = ctx.createGain();
        captureSink.gain.value = 0.0;
        captureProc.onaudioprocess = handleAudioProcess;
        captureBus.connect(captureProc);
        captureProc.connect(captureSink);
        captureSink.connect(ctx.destination);
      }

      if (ctx.audioWorklet && typeof ctx.audioWorklet.addModule === 'function' && typeof root.AudioWorkletNode === 'function' && !captureWorkletLoading) {
        captureWorkletLoading = true;
        ctx.audioWorklet.addModule('js/looper_worklet.js').then(() => {
          if (disposed || !ctx || !captureBus) return;
          try {
            const node = new root.AudioWorkletNode(ctx, 'hx-looper-capture', {
              numberOfInputs: 1,
              numberOfOutputs: 1,
              outputChannelCount: [2],
            });
            node.port.onmessage = (ev) => {
              const msg = ev && ev.data;
              if (!msg || msg.type !== 'chunk') return;
              ingestAudioBlock(msg.l, msg.r, msg.n, msg.peakL, msg.peakR);
              // Return full-sized buffers to the AudioWorklet pool so the real-time audio thread stays zero-GC.
              if (
                msg.l && msg.r &&
                msg.l.buffer && msg.r.buffer &&
                msg.l.buffer !== msg.r.buffer &&
                msg.l.length === 256 && msg.r.length === 256 &&
                node.port && typeof node.port.postMessage === 'function'
              ) {
                try {
                  node.port.postMessage({ type: 'recycle', l: msg.l, r: msg.r }, [msg.l.buffer, msg.r.buffer]);
                } catch (_) {}
              }
            };
            captureBus.connect(node);
            if (!captureSink) {
              captureSink = ctx.createGain();
              captureSink.gain.value = 0.0;
              captureSink.connect(ctx.destination);
            }
            node.connect(captureSink);
            captureWorklet = node;
            captureWorkletReady = true;
            // Detach main-thread ScriptProcessor now that real-time AudioWorklet is live!
            if (captureProc) {
              try { captureProc.disconnect(); } catch (_) {}
              captureProc.onaudioprocess = null;
              captureProc = null;
            }
            syncWorkletCaptureActive();
          } catch (_) {
            captureWorkletReady = false;
          }
        }).catch(() => {
          captureWorkletReady = false;
        });
      }

      connectExternalEngines();
      updateInputRouting();
      if (config.metronome && config.timingMode === 'grid') {
        startMetronomeScheduler();
      }
      return ctx;
    }

    function getAudioContext() {
      return ensureContext();
    }

    function getDrumBus() {
      ensureContext();
      return drumBus;
    }

    function getSynthBus() {
      ensureContext();
      return synthBus;
    }

    /* ── Zero-Bleed Bus Gating Matrix ── */
    function updateInputRouting(immediate) {
      const active = activeRecordingSlot();
      const src = active ? effectiveInputSource(active.slot) : config.globalInput;
      const gates = computeGateMatrix(src);
      config.activeCaptureSource = src;
      config.busGates = gates;

      if (!ctx) return;
      const t = ctx.currentTime;

      const setG = (node, val) => {
        if (!node) return;
        try {
          if (immediate && typeof node.gain.setValueAtTime === 'function') {
            if (typeof node.gain.cancelScheduledValues === 'function') {
              node.gain.cancelScheduledValues(t);
            }
            node.gain.setValueAtTime(val, t);
            node.gain.value = val;
          } else {
            node.gain.setTargetAtTime(val, t, 0.005);
          }
        } catch (_) {
          node.gain.value = val;
        }
      };

      setG(drumToCapture, gates.drums);
      setG(synthToCapture, gates.synth);
      setG(ch1ToCaptureL, gates.input_1_L);
      setG(ch1ToCaptureR, gates.input_1_R);
      setG(ch2ToCaptureL, gates.input_2_L);
      setG(ch2ToCaptureR, gates.input_2_R);

      // Monitor In applies strictly to external hardware inputs (drums & synth are always live on masterGain)
      const monLevel = (config.monitor && isHardwareInputSource(src)) ? 0.85 : 0.0;
      setG(monitorGain, monLevel);
    }

    /* ── Non-Bleeding Grid Mode Metronome Click Track ── */
    function scheduleClickAt(atTime, accented) {
      if (!ctx || !masterGain) return;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(accented ? 1480 : 980, atTime);
      osc.frequency.exponentialRampToValueAtTime(accented ? 760 : 540, atTime + 0.025);

      gain.gain.setValueAtTime(0.0001, atTime);
      gain.gain.linearRampToValueAtTime(accented ? 0.24 : 0.14, atTime + 0.002);
      gain.gain.exponentialRampToValueAtTime(0.0001, atTime + 0.036);

      osc.connect(gain);
      gain.connect(masterGain);
      osc.start(atTime);
      osc.stop(atTime + 0.042);
    }

    function stopMetronomeScheduler() {
      if (metTimer !== null) {
        clearInterval(metTimer);
        metTimer = null;
      }
    }

    function startMetronomeScheduler() {
      stopMetronomeScheduler();
      if (!config.metronome || config.timingMode !== 'grid') return;
      const c = ensureContext();
      if (!c) return;
      metNextTime = c.currentTime + 0.02;
      metBeatIdx = 0;
      metTimer = setInterval(() => {
        if (disposed || !ctx || !config.metronome || config.timingMode !== 'grid') {
          stopMetronomeScheduler();
          return;
        }
        const beatDur = 60 / getTempo();
        while (metNextTime < ctx.currentTime + 0.12) {
          scheduleClickAt(metNextTime, (metBeatIdx % 4) === 0);
          metNextTime += beatDur;
          metBeatIdx = (metBeatIdx + 1) % 4;
        }
      }, 25);
    }

    async function listAudioInputs() {
      if (typeof navigator === 'undefined' || !navigator.mediaDevices || typeof navigator.mediaDevices.enumerateDevices !== 'function') {
        config.availableInputs = [];
        return [];
      }
      try {
        const devs = await navigator.mediaDevices.enumerateDevices();
        const inputs = devs
          .filter((d) => d && d.kind === 'audioinput')
          .map((d, idx) => ({
            deviceId: d.deviceId || '',
            label: d.label || ('Audio Input ' + (idx + 1)),
          }));
        config.availableInputs = inputs;
        emit('input', getInputTelemetry());
        return inputs;
      } catch (_) {
        return config.availableInputs;
      }
    }

    async function enableLiveInput(deviceId) {
      if (deviceId !== undefined) config.inputDeviceId = String(deviceId || '');
      if (typeof navigator === 'undefined' || !navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function') {
        config.inputStatus = 'unavailable';
        config.inputError = 'Browser mediaDevices unavailable';
        emit('input', getInputTelemetry());
        return false;
      }
      const c = ensureContext();
      if (!c) {
        config.inputStatus = 'unavailable';
        config.inputError = 'WebAudio AudioContext unavailable';
        emit('input', getInputTelemetry());
        return false;
      }
      if (mediaStream && !deviceId && config.inputStatus === 'ready') {
        updateInputRouting();
        return true;
      }

      if (mediaStream) {
        try { mediaStream.getTracks().forEach((tr) => tr.stop()); } catch (_) {}
        mediaStream = null;
      }
      if (mediaSource) {
        try { mediaSource.disconnect(); } catch (_) {}
        mediaSource = null;
      }

      config.inputStatus = 'requesting';
      config.inputError = '';
      emit('input', getInputTelemetry());

      const audioConstraints = {
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
        channelCount: { ideal: 2 },
      };
      if (config.inputDeviceId) {
        audioConstraints.deviceId = { exact: config.inputDeviceId };
      }

      try {
        mediaStream = await navigator.mediaDevices.getUserMedia({ audio: audioConstraints });
        mediaSource = c.createMediaStreamSource(mediaStream);
        inputSplitter = c.createChannelSplitter(2);
        ch1ToCaptureL = c.createGain();
        ch1ToCaptureR = c.createGain();
        ch2ToCaptureL = c.createGain();
        ch2ToCaptureR = c.createGain();

        mediaSource.connect(inputSplitter);
        // Channel 0 (Input 1) -> Merger L & R
        inputSplitter.connect(ch1ToCaptureL, 0);
        inputSplitter.connect(ch1ToCaptureR, 0);
        ch1ToCaptureL.connect(captureMerger, 0, 0);
        ch1ToCaptureR.connect(captureMerger, 0, 1);

        // Channel 1 (Input 2 / Push 3 Audio Input 2) -> Merger L & R
        inputSplitter.connect(ch2ToCaptureL, 1);
        inputSplitter.connect(ch2ToCaptureR, 1);
        ch2ToCaptureL.connect(captureMerger, 0, 0);
        ch2ToCaptureR.connect(captureMerger, 0, 1);

        config.inputStatus = 'ready';
        config.inputError = '';
        updateInputRouting();
        listAudioInputs();
        emit('input', getInputTelemetry());
        return true;
      } catch (err) {
        config.inputStatus = 'denied';
        config.inputError = (err && err.message) ? String(err.message) : 'Microphone / audio input permission denied';
        emit('input', getInputTelemetry());
        return false;
      }
    }

    function setAudioInputDevice(deviceId) {
      config.inputDeviceId = String(deviceId || '');
      if (isHardwareInputSource(config.globalInput)) {
        return enableLiveInput(config.inputDeviceId);
      }
      emit('input', getInputTelemetry());
      return Promise.resolve(true);
    }

    function syncWorkletCaptureActive() {
      const need = slots.some((sl) => sl.state === 'recording' || sl.state === 'overdubbing');
      if (captureWorklet && captureWorkletReady && captureWorklet.port) {
        try {
          captureWorklet.port.postMessage({ type: 'active', value: need });
        } catch (_) {}
      }
    }

    function stopRecWatchdog() {
      if (recWatchdogTimer !== null) {
        clearInterval(recWatchdogTimer);
        recWatchdogTimer = null;
      }
    }

    function startRecWatchdog() {
      if (recWatchdogTimer !== null) return;
      recWatchdogTimer = setInterval(() => {
        if (disposed) {
          stopRecWatchdog();
          return;
        }
        wakeContext();
        let anyRec = false;
        const sr = getSampleRate();
        for (let si = 0; si < slots.length; si++) {
          const s = slots[si];
          if (s.state !== 'recording') continue;
          anyRec = true;
          const elapsedSec = Math.max(0, (nowMs() - s.recStartMs) / 1000);
          const isFirstLoop = config.masterLoopSamples <= 0;
          if (config.timingMode === 'grid' && isFirstLoop) {
            const targetSamples = barsToSamples(s.bars);
            const targetSec = targetSamples / sr;
            // When real audio samples are flowing from AudioWorklet/WebAudio, let the exact
            // audio-thread sample counter own the loop end (never cut short by wall-clock drift!).
            // Only use wall-clock auto-close when headless (!ctx) or audio capture stalled (recSamples === 0).
            const audioThreadActive = !!(ctx && (s.recSamples > 0 || s.waitForOnset));
            if ((!audioThreadActive && elapsedSec >= targetSec) || (audioThreadActive && elapsedSec >= targetSec + 0.35)) {
              finalizeRecording(si, true);
              continue;
            }
          } else if (!isFirstLoop && config.masterLoopSamples > 0) {
            const masterSec = Math.max(0.05, config.masterLoopSamples / sr);
            const curMult = Math.max(1, Math.floor(elapsedSec / masterSec) + 1);
            const masterBars = Math.max(1, Math.round(masterSec / (4 * (60 / getTempo()))));
            const liveBars = clamp(masterBars * curMult, 1, 64);
            if (s.multiplier !== curMult || s.bars !== liveBars) {
              s.multiplier = curMult;
              s.bars = liveBars;
              emit('slot', serializeSlot(s));
              emit('state', getState());
            }
          }
          if (elapsedSec >= MAX_LOOP_SEC || s.recSamples >= sr * MAX_LOOP_SEC) {
            finalizeRecording(si, true);
          }
        }
        if (!anyRec) {
          stopRecWatchdog();
        }
      }, 30);
    }

    /* ── Real-Time Capture & Seamless Overdubbing (AudioWorklet + ScriptProcessor fallback) ── */
    function ingestAudioBlock(inL, inR, n, prePeakL, prePeakR) {
      if (disposed || !inL || n <= 0) return;
      const sr = getSampleRate();
      let pkL = prePeakL != null ? prePeakL : 0;
      let pkR = prePeakR != null ? prePeakR : 0;
      if (prePeakL == null) {
        for (let i = 0; i < n; i += 2) {
          const aL = Math.abs(inL[i]);
          const aR = Math.abs(inR[i]);
          if (aL > pkL) pkL = aL;
          if (aR > pkR) pkR = aR;
        }
      }
      inputLevelL = Math.max(pkL, inputLevelL * 0.72);
      inputLevelR = Math.max(pkR, inputLevelR * 0.72);

      for (let si = 0; si < slots.length; si++) {
        const s = slots[si];
        if (s.state === 'recording') {
          let srcL = inL;
          let srcR = inR;
          let takeN = n;

          // Onset-lock for L1 first-hit recording: skip pre-roll pipeline latency silence (up to 160ms)
          // so Beat 1 of Bar 1 lands DEAD ON SAMPLE 0 instead of 30-80ms late!
          if (s.waitForOnset) {
            let onsetIdx = -1;
            const thresh = 0.0025;
            for (let i = 0; i < n; i++) {
              if (Math.abs(inL[i]) > thresh || Math.abs(inR[i]) > thresh) {
                onsetIdx = i;
                break;
              }
            }
            if (onsetIdx >= 0) {
              const startIdx = Math.max(0, onsetIdx - 16); // 0.33ms micro pre-roll preserves full kick transient
              srcL = inL.subarray(startIdx, n);
              srcR = inR.subarray(startIdx, n);
              takeN = n - startIdx;
              s.waitForOnset = false;
              s.recStartMs = nowMs() - Math.round((takeN / sr) * 1000);
            } else {
              s.onsetSearchedSamples += n;
              if (s.onsetSearchedSamples >= Math.round(sr * 0.16)) {
                s.waitForOnset = false;
              } else {
                continue;
              }
            }
          }

          const copyL = new Float32Array(takeN);
          const copyR = new Float32Array(takeN);
          copyL.set(srcL.subarray(0, takeN));
          copyR.set(srcR.subarray(0, takeN));
          s.recChunksL.push(copyL);
          s.recChunksR.push(copyR);
          s.recSamples += takeN;

          const bin = Math.floor(getSlotPhase(si) * PEAK_BINS) % PEAK_BINS;
          s.peaks[bin] = Math.max(s.peaks[bin] * 0.6, clamp(Math.max(pkL, pkR) * 1.4, 0, 1));

          const isFirstLoop = config.masterLoopSamples <= 0;
          if (config.timingMode === 'grid' && isFirstLoop) {
            const target = barsToSamples(s.bars);
            // Capture 2048 extra overhang samples (~42ms) past bar end for seamless wrap-tail crossfade!
            const overhang = Math.min(2048, Math.floor(target / 12));
            if (s.recSamples >= target + overhang) {
              finalizeRecording(si, true);
            }
          } else if (s.recSamples >= sr * MAX_LOOP_SEC) {
            finalizeRecording(si, true);
          }
        } else if (s.state === 'overdubbing' && s.pcmL && s.lengthSamples > 0) {
          const len = s.lengthSamples;
          const baseIdx = s.overdubCursor % len;
          const bufL = s.audioBuffer ? s.audioBuffer.getChannelData(0) : null;
          const bufR = s.audioBuffer && s.audioBuffer.numberOfChannels > 1 ? s.audioBuffer.getChannelData(1) : null;
          const revL = s.revAudioBuffer ? s.revAudioBuffer.getChannelData(0) : null;
          const revR = s.revAudioBuffer && s.revAudioBuffer.numberOfChannels > 1 ? s.revAudioBuffer.getChannelData(1) : null;

          for (let i = 0; i < n; i++) {
            const playIdx = (baseIdx + i) % len;
            const fwdIdx = s.reverse ? (len - 1 - playIdx) : playIdx;
            const mixedL = softClip(s.pcmL[fwdIdx] + inL[i]);
            const mixedR = softClip(s.pcmR[fwdIdx] + inR[i]);
            s.pcmL[fwdIdx] = mixedL;
            s.pcmR[fwdIdx] = mixedR;
            if (bufL) bufL[fwdIdx] = mixedL;
            if (bufR) bufR[fwdIdx] = mixedR;
            if (revL) revL[len - 1 - fwdIdx] = mixedL;
            if (revR) revR[len - 1 - fwdIdx] = mixedR;
          }
          s.overdubCursor = (baseIdx + n) % len;

          const phase = baseIdx / len;
          const bin = Math.floor((s.reverse ? (1 - phase) : phase) * PEAK_BINS) % PEAK_BINS;
          s.peaks[bin] = clamp(Math.max(s.peaks[bin], Math.max(pkL, pkR) * 1.25), 0, 1);
        }
      }
    }

    function handleAudioProcess(ev) {
      if (disposed || captureWorkletReady) return;
      const inBuf = ev.inputBuffer;
      const inL = inBuf.getChannelData(0);
      const inR = inBuf.numberOfChannels > 1 ? inBuf.getChannelData(1) : inL;
      ingestAudioBlock(inL, inR, inL.length);
    }

    /* ── Playback AudioBuffer & Source Node Management ── */
    function rebuildSlotBuffers(s) {
      const srcL = coerceFloat32Array(s.pcmL);
      const srcR = coerceFloat32Array(s.pcmR) || srcL;
      const declaredLen = Number.isFinite(Number(s.lengthSamples)) ? Math.floor(Number(s.lengthSamples)) : 0;
      const len = srcL && srcR ? Math.max(0, Math.min(declaredLen, srcL.length, srcR.length)) : 0;
      if (!srcL || !srcR || len <= 0) {
        s.lengthSamples = 0;
        s.audioBuffer = null;
        s.revAudioBuffer = null;
        s.peaks = new Array(PEAK_BINS).fill(0);
        return;
      }
      s.pcmL = srcL;
      s.pcmR = srcR;
      s.lengthSamples = len;
      s.sampleRate = sanitizeSampleRate(s.sampleRate);
      for (let i = 0; i < len; i++) {
        if (!Number.isFinite(srcL[i])) srcL[i] = 0;
        if (!Number.isFinite(srcR[i])) srcR[i] = 0;
      }
      s.peaks = computePeaks(srcL, srcR, len, PEAK_BINS);
      if (!ctx) return;
      const sr = s.sampleRate;
      const buf = ctx.createBuffer(2, len, sr);
      buf.getChannelData(0).set(srcL.subarray(0, len));
      buf.getChannelData(1).set(srcR.subarray(0, len));
      s.audioBuffer = buf;

      const rev = ctx.createBuffer(2, len, sr);
      const rL = rev.getChannelData(0);
      const rR = rev.getChannelData(1);
      const revLen = Math.min(len, rL.length, rR.length, srcL.length, srcR.length);
      for (let i = 0; i < revLen; i++) {
        const revIdx = revLen - 1 - i;
        const vL = srcL[revIdx];
        const vR = srcR[revIdx];
        rL[i] = Number.isFinite(vL) ? vL : 0;
        rR[i] = Number.isFinite(vR) ? vR : 0;
      }
      s.revAudioBuffer = rev;
    }

    function stopSlotSource(s) {
      if (s.sourceNode) {
        try { s.sourceNode.stop(); } catch (_) {}
        try { s.sourceNode.disconnect(); } catch (_) {}
        s.sourceNode = null;
      }
    }

    function updateAllSlotGains() {
      const anySolo = slots.some((sl) => sl.solo);
      for (let i = 0; i < slots.length; i++) {
        const s = slots[i];
        const audible = !s.muted && s.state !== 'muted' && (!anySolo || s.solo);
        const gainVal = audible ? clamp(s.level, 0, 1) : 0;
        if (s.gainNode && ctx) {
          try {
            s.gainNode.gain.setTargetAtTime(gainVal, ctx.currentTime, 0.008);
          } catch (_) {
            s.gainNode.gain.value = gainVal;
          }
        }
      }
    }

    function startSlotPlayback(s, startPhase) {
      stopSlotSource(s);
      const ph = clamp(startPhase || 0, 0, 0.9999);
      s.playOffsetPhase = ph;
      s.playStartMs = nowMs();

      if (!ctx || !s.audioBuffer) return;
      const buf = s.reverse && s.revAudioBuffer ? s.revAudioBuffer : s.audioBuffer;
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.loop = true;
      src.playbackRate.value = s.speed;
      src.connect(s.gainNode);
      const offsetSec = ph * buf.duration;
      s.playStartCtxTime = ctx.currentTime;
      try {
        src.start(ctx.currentTime, offsetSec);
      } catch (_) {
        try { src.start(0); } catch (__) {}
      }
      s.sourceNode = src;
      updateAllSlotGains();
    }

    /* ── Undo Snapshots ── */
    function pushUndo(s) {
      lastUndoSlot = s.slot;
      lastActionWasClearAll = false;
      const snap = {
        state: s.state,
        bars: s.bars,
        multiplier: s.multiplier,
        layers: s.layers,
        has_audio: s.has_audio,
        level: s.level,
        muted: s.muted,
        solo: s.solo,
        speed: s.speed,
        reverse: s.reverse,
        stampedSource: s.stampedSource,
        sourceBadge: s.sourceBadge,
        lengthSamples: s.lengthSamples,
        sampleRate: s.sampleRate,
        pcmL: s.pcmL ? new Float32Array(s.pcmL) : null,
        pcmR: s.pcmR ? new Float32Array(s.pcmR) : null,
        peaks: s.peaks.slice(),
      };
      s.undoStack.push(snap);
      if (s.undoStack.length > MAX_UNDO) s.undoStack.shift();
    }

    function buildSynthesizedMockPcm(lengthSamples, slotIdx, layerSeed) {
      const len = Math.max(1024, Math.min(Math.round(lengthSamples), DEFAULT_SR * MAX_LOOP_SEC));
      const L = new Float32Array(len);
      const R = new Float32Array(len);
      const freq = midiToHz(48 + ((slotIdx * 5 + layerSeed * 7) % 24));
      for (let i = 0; i < len; i++) {
        const t = i / DEFAULT_SR;
        const env = 0.28 * (0.65 + 0.35 * Math.sin(2 * Math.PI * t * 2));
        const sig = Math.sin(2 * Math.PI * freq * t) + 0.35 * Math.sin(2 * Math.PI * freq * 1.5 * t);
        L[i] = softClip(sig * env);
        R[i] = softClip(sig * env * 0.94);
      }
      applyLoopCrossfade(L, R, len);
      return { L, R, len };
    }

    /* ── Recording Start (with Auto-Stamp) & Finalization (Grid vs Freeform) ── */
    function startRecording(slotIdx, opts) {
      const s = slots[slotIdx];
      ensureContext();
      stopSlotSource(s);
      s.state = 'recording';
      s.muted = false;
      s.has_audio = true;
      s.layers = 1;
      s.bars = Math.max(1, config.defaultBars || 4);
      s.multiplier = 1;
      s.phase = 0;
      s.recChunksL = [];
      s.recChunksR = [];
      s.recSamples = 0;
      s.recStartMs = nowMs();
      s.waitForOnset = !!(opts && opts.fromFirstHit && config.masterLoopSamples <= 0 && ctx);
      s.onsetSearchedSamples = 0;
      s.peaks = new Array(PEAK_BINS).fill(0);
      config.selectedSlot = slotIdx;

      // Auto-stamp sourceBadge & effective capture source on empty slot in 'follow' mode
      if (s.assignedSource === 'follow') {
        s.stampedSource = config.globalInput;
        s.sourceBadge = config.activeSourceLabel || sourceToBadge(config.globalInput);
      } else {
        s.stampedSource = s.assignedSource;
        s.sourceBadge = sourceToBadge(s.assignedSource);
      }

      const src = effectiveInputSource(slotIdx);
      if (isHardwareInputSource(src) && config.inputStatus !== 'ready' && config.inputStatus !== 'requesting') {
        enableLiveInput();
      }
      updateInputRouting(true);
      syncWorkletCaptureActive();
      startRecWatchdog();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function snapLayeredMultiplier(ratio) {
      if (!Number.isFinite(ratio) || ratio <= 1 + LATE_TAP_GRACE + 1e-6) return 1;
      const k = Math.max(1, Math.floor(ratio));
      const frac = ratio - k;
      return frac <= LATE_TAP_GRACE + 1e-6 ? k : (k + 1);
    }

    function snapFirstLoopBars(elapsedBars, fallbackBars) {
      const candidates = [1, 2, 4, 8, 16];
      if (!Number.isFinite(elapsedBars) || elapsedBars <= 0.15) {
        return Math.max(1, fallbackBars || 4);
      }
      // Late-tap grace: if user tapped slightly after a bar candidate (<= 35% of that bar count, capped at 1 bar), cut there!
      for (let i = candidates.length - 1; i >= 0; i--) {
        const c = candidates[i];
        const grace = Math.min(1.0, c * LATE_TAP_GRACE);
        if (elapsedBars >= c && elapsedBars <= c + grace) return c;
      }
      // Otherwise pick nearest musical bar length
      let best = candidates[0];
      let bestDist = Infinity;
      for (let i = 0; i < candidates.length; i++) {
        const d = Math.abs(elapsedBars - candidates[i]);
        if (d < bestDist) {
          bestDist = d;
          best = candidates[i];
        }
      }
      return best;
    }

    function finalizeRecording(slotIdx, autoFromCycle) {
      const s = slots[slotIdx];
      const sr = getSampleRate();
      const captured = s.recSamples;
      const elapsedSec = Math.max(0.05, (nowMs() - s.recStartMs) / 1000);
      const exactSec = captured > 0 ? Math.max(0.05, captured / sr) : elapsedSec;
      const exactSamples = captured > 0 ? captured : Math.max(1024, Math.round(elapsedSec * sr));
      let targetLen;
      let startPhase = 0;

      if (config.masterLoopSamples > 0) {
        // Layered loop (L2..L8) in EITHER Grid or Freeform mode:
        // Keeps recording past L1's length (1x, 2x, 3x...) until stopped, with smart late-tap trim
        // (stopping up to 35% past a cycle boundary cuts cleanly at that boundary and starts looping in phase!).
        const masterSamples = config.masterLoopSamples;
        const ratio = exactSamples / masterSamples;
        const mult = snapLayeredMultiplier(ratio);
        s.multiplier = mult;
        targetLen = Math.max(1024, Math.min(masterSamples * mult, sr * MAX_LOOP_SEC));
        const masterSec = masterSamples / sr;
        const bpmRef = (config.timingMode === 'freeform' && config.impliedBpm) ? config.impliedBpm : getTempo();
        const masterBars = Math.max(1, Math.round(masterSec / (4 * (60 / bpmRef))));
        s.bars = clamp(Math.max(1, Math.round(masterBars * mult)), 1, 64);

        // Phase-lock seamlessly to where recStartMs landed in the loop cycle
        const totalDurSec = targetLen / sr;
        const sinceRecStart = Math.max(0, (nowMs() - s.recStartMs) / 1000);
        startPhase = totalDurSec > 0 ? ((sinceRecStart % totalDurSec) / totalDurSec) : 0;
      } else if (config.timingMode === 'freeform') {
        const masterSamples = Math.max(1024, Math.min(Math.round(exactSec * sr), sr * MAX_LOOP_SEC));
        config.masterDurationSec = Number((masterSamples / sr).toFixed(4));
        config.masterLoopSamples = masterSamples;
        config.masterOriginMs = nowMs();
        config.impliedBpm = estimateImpliedBpm(config.masterDurationSec);
        s.multiplier = 1;
        s.bars = clamp(Math.max(1, Math.round(config.masterDurationSec / (4 * (60 / config.impliedBpm)))), 1, 16);
        targetLen = masterSamples;
        startPhase = 0;
      } else {
        // First loop (L1) in Grid mode:
        // - Auto-close at s.bars (exact grid cycle): lock to exact bar length (capped at captured if audio was shorter).
        // - Manual stop (!autoFromCycle): NEVER pad dead silence past captured audio!
        //   If tapped slightly late after a completed musical bar boundary (captured >= barLen), trim back cleanly
        //   to that exact bar (using the extra audio as seamless wrap-tail crossfade). Otherwise cut right at
        //   captured so the loop restarts IMMEDIATELY on Beat 1 with zero trailing silence!
        const barSec = 4 * (60 / getTempo());
        if (autoFromCycle) {
          const bars = Math.max(1, s.bars || config.defaultBars || 4);
          s.bars = bars;
          s.multiplier = 1;
          targetLen = barsToSamples(bars);
          if (captured >= 2048 && captured < targetLen) {
            targetLen = captured;
          }
        } else {
          const elapsedBars = exactSec / barSec;
          const candidates = [1, 2, 4, 8, 16];
          let snappedBars = 0;
          for (let i = candidates.length - 1; i >= 0; i--) {
            const c = candidates[i];
            const grace = Math.min(1.0, c * LATE_TAP_GRACE);
            if (elapsedBars >= c && elapsedBars <= c + grace) {
              snappedBars = c;
              break;
            }
          }
          if (snappedBars > 0 && captured >= barsToSamples(snappedBars)) {
            s.bars = snappedBars;
            targetLen = barsToSamples(snappedBars);
          } else {
            targetLen = Math.max(1024, Math.min(exactSamples, sr * MAX_LOOP_SEC));
            s.bars = clamp(Math.max(1, Math.round(exactSec / barSec)), 1, 16);
          }
          s.multiplier = 1;
        }
        startPhase = 0;
        config.masterLoopSamples = targetLen;
        config.masterOriginMs = nowMs();
      }

      let pcmL;
      let pcmR;
      if (captured > 0 && s.recChunksL.length > 0) {
        pcmL = new Float32Array(targetLen);
        pcmR = new Float32Array(targetLen);
        // Extract up to 2048 overhang tail samples past targetLen for seamless wrap-tail crossfade
        const ovAvail = Math.max(0, captured - targetLen);
        const ovTake = Math.min(ovAvail, 2048);
        const overhangL = ovTake >= 16 ? new Float32Array(ovTake) : null;
        const overhangR = ovTake >= 16 ? new Float32Array(ovTake) : null;
        let offset = 0;
        let ovOffset = 0;
        for (let c = 0; c < s.recChunksL.length; c++) {
          const cL = s.recChunksL[c];
          const cR = s.recChunksR[c];
          let chunkPos = 0;
          if (offset < targetLen) {
            const take = Math.min(cL.length, targetLen - offset);
            pcmL.set(cL.subarray(0, take), offset);
            pcmR.set(cR.subarray(0, take), offset);
            offset += take;
            chunkPos = take;
          }
          if (overhangL && chunkPos < cL.length && ovOffset < ovTake) {
            const rem = Math.min(cL.length - chunkPos, ovTake - ovOffset);
            overhangL.set(cL.subarray(chunkPos, chunkPos + rem), ovOffset);
            overhangR.set(cR.subarray(chunkPos, chunkPos + rem), ovOffset);
            ovOffset += rem;
          }
          if (offset >= targetLen && (!overhangL || ovOffset >= ovTake)) break;
        }
        applyLoopCrossfade(pcmL, pcmR, targetLen, overhangL, overhangR);
      } else if (ctx) {
        // Live WebAudio active without any input signal yet: keep clean silence rather than synthetic beep
        pcmL = new Float32Array(targetLen);
        pcmR = new Float32Array(targetLen);
      } else {
        const sim = buildSynthesizedMockPcm(targetLen, slotIdx, 1);
        pcmL = sim.L;
        pcmR = sim.R;
        targetLen = sim.len;
      }

      s.pcmL = pcmL;
      s.pcmR = pcmR;
      s.lengthSamples = targetLen;
      s.sampleRate = sr;
      s.recChunksL = [];
      s.recChunksR = [];
      s.recSamples = 0;
      s.waitForOnset = false;
      s.onsetSearchedSamples = 0;
      s.has_audio = true;
      s.layers = Math.max(1, s.layers);
      rebuildSlotBuffers(s);

      const nextState = (!autoFromCycle && config.cycleOrder === 'rec_overdub_play') ? 'overdubbing' : 'playing';
      if (nextState === 'overdubbing') {
        pushUndo(s);
        s.layers += 1;
        s.overdubCursor = Math.floor(clamp(startPhase, 0, 0.9999) * targetLen) % targetLen;
      }
      s.state = nextState;
      startSlotPlayback(s, startPhase);
      if (!slots.some((sl) => sl.state === 'recording')) {
        stopRecWatchdog();
      }
      updateInputRouting();
      syncWorkletCaptureActive();
      scheduleAutosave();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    /* ── Public One-Button Ditto / Boss Loop Cycle ── */
    function tap(slotIdx) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      const s = slots[idx];
      const prevState = s.state;
      s.lastTransitionFrom = prevState;
      s.lastTransitionMs = nowMs();
      config.selectedSlot = idx;

      ensureContext();

      if (s.state === 'empty' || s.state === 'armed') {
        pushUndo(s);
        return startRecording(idx);
      }

      if (s.state === 'recording') {
        if (captureWorklet && captureWorkletReady && captureWorklet.port) {
          try { captureWorklet.port.postMessage({ type: 'flush' }); } catch (_) {}
        }
        return finalizeRecording(idx, false);
      }

      if (s.state === 'playing') {
        pushUndo(s);
        s.state = 'overdubbing';
        s.layers += 1;
        s.overdubCursor = s.lengthSamples > 0 ? (Math.floor(getSlotPhase(idx) * s.lengthSamples) % s.lengthSamples) : 0;
        if (!ctx && s.pcmL && s.lengthSamples > 0) {
          const add = buildSynthesizedMockPcm(s.lengthSamples, idx, s.layers);
          for (let i = 0; i < s.lengthSamples; i++) {
            s.pcmL[i] = softClip(s.pcmL[i] + add.L[i] * 0.45);
            s.pcmR[i] = softClip(s.pcmR[i] + add.R[i] * 0.45);
          }
          s.peaks = computePeaks(s.pcmL, s.pcmR, s.lengthSamples, PEAK_BINS);
        }
        const src = effectiveInputSource(idx);
        if (isHardwareInputSource(src) && config.inputStatus !== 'ready' && config.inputStatus !== 'requesting') {
          enableLiveInput();
        }
        updateInputRouting(true);
        syncWorkletCaptureActive();
        emit('slot', serializeSlot(s));
        emit('state', getState());
        return serializeSlot(s);
      }

      if (s.state === 'overdubbing') {
        s.state = 'playing';
        if (s.pcmL && s.lengthSamples > 0) {
          s.peaks = computePeaks(s.pcmL, s.pcmR, s.lengthSamples, PEAK_BINS);
        }
        updateInputRouting();
        syncWorkletCaptureActive();
        emit('slot', serializeSlot(s));
        emit('state', getState());
        return serializeSlot(s);
      }

      if (s.state === 'stopped' || s.state === 'muted') {
        if (s.has_audio) {
          s.muted = false;
          s.state = 'playing';
          const syncPhase = computeMasterSyncPhase(s);
          startSlotPlayback(s, syncPhase);
          updateAllSlotGains();
          emit('slot', serializeSlot(s));
          emit('state', getState());
          return serializeSlot(s);
        }
        pushUndo(s);
        return startRecording(idx);
      }

      return serializeSlot(s);
    }

    function computeMasterSyncPhase(s) {
      if (config.timingMode === 'grid' && config.quantize === 'Off') return 0;
      const durSec = Math.max(0.1, (s.lengthSamples || barsToSamples(s.bars)) / (s.sampleRate || DEFAULT_SR));
      const elapsedSec = Math.max(0, (nowMs() - config.masterOriginMs) / 1000);
      return ((elapsedSec * s.speed) % durSec) / durSec;
    }

    function doubleTap(slotIdx) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      const s = slots[idx];
      config.selectedSlot = idx;

      if (s.state === 'empty') {
        return serializeSlot(s);
      }
      if (s.state === 'recording') {
        finalizeRecording(idx, false);
      }
      if (s.state === 'overdubbing' && s.lastTransitionFrom === 'playing' && (nowMs() - s.lastTransitionMs) <= 360) {
        if (s.undoStack.length > 0) {
          const prev = s.undoStack.pop();
          s.pcmL = prev.pcmL;
          s.pcmR = prev.pcmR;
          s.lengthSamples = prev.lengthSamples;
          s.layers = prev.layers;
          s.peaks = prev.peaks;
          rebuildSlotBuffers(s);
        }
      }

      stopSlotSource(s);
      s.state = s.has_audio ? 'stopped' : 'empty';
      s.phase = 0;
      updateInputRouting();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function arm(slotIdx) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      const s = slots[idx];
      config.selectedSlot = idx;
      ensureContext();

      // If this slot already has a recorded loop, ARM adds a new layer on top (overdub)
      // instead of stopping or deleting the existing loop!
      if (s.has_audio && s.lengthSamples > 0) {
        if (s.state === 'overdubbing') {
          s.state = 'playing';
          updateInputRouting();
          syncWorkletCaptureActive();
          emit('slot', serializeSlot(s));
          emit('state', getState());
          return serializeSlot(s);
        }
        if (s.state === 'recording') {
          return finalizeRecording(idx, false);
        }
        pushUndo(s);
        s.muted = false;
        const wasPlaying = s.state === 'playing' && !!s.sourceNode;
        const syncPhase = wasPlaying ? getSlotPhase(idx) : computeMasterSyncPhase(s);
        s.layers += 1;
        s.state = 'overdubbing';
        s.lastTransitionMs = nowMs();
        s.lastTransitionFrom = wasPlaying ? 'playing' : 'stopped';
        s.overdubCursor = Math.floor(clamp(syncPhase, 0, 0.9999) * s.lengthSamples) % s.lengthSamples;
        if (!wasPlaying) {
          startSlotPlayback(s, syncPhase);
        } else {
          updateAllSlotGains();
        }
        updateInputRouting(true);
        syncWorkletCaptureActive();
        emit('slot', serializeSlot(s));
        emit('state', getState());
        return serializeSlot(s);
      }

      // Empty slot: toggle armed-for-first-hit state (never wipes existing audio)
      if (s.state === 'armed') {
        s.state = 'empty';
      } else {
        pushUndo(s);
        stopSlotSource(s);
        s.state = 'armed';
      }
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function getArmedSlot() {
      for (let i = 0; i < slots.length; i++) {
        if (slots[i].state === 'armed') return i;
      }
      return -1;
    }

    function armForFirstHit(slotIdx) {
      let idx;
      if (slotIdx != null && Number.isFinite(Number(slotIdx))) {
        idx = clamp(Math.round(Number(slotIdx)), 0, slots.length - 1);
      } else {
        const sel = clamp(config.selectedSlot || 0, 0, slots.length - 1);
        if (slots[sel].state === 'empty') {
          idx = sel;
        } else {
          const firstEmpty = slots.findIndex((sl) => sl.state === 'empty');
          idx = firstEmpty >= 0 ? firstEmpty : sel;
        }
      }
      for (let i = 0; i < slots.length; i++) {
        if (i !== idx && slots[i].state === 'armed') {
          slots[i].state = slots[i].has_audio ? 'stopped' : 'empty';
        }
      }
      return arm(idx);
    }

    function disarmAll() {
      let changed = false;
      for (let i = 0; i < slots.length; i++) {
        if (slots[i].state === 'armed') {
          slots[i].state = slots[i].has_audio ? 'stopped' : 'empty';
          emit('slot', serializeSlot(slots[i]));
          changed = true;
        }
      }
      if (changed) emit('state', getState());
      return changed;
    }

    function encodeStereoWavBlob(chunksL, chunksR, totalSamples, sr) {
      const numSamples = Math.max(0, totalSamples | 0);
      const dataBytes = numSamples * 4; // 2 channels * 16-bit PCM
      const buf = new ArrayBuffer(44 + dataBytes);
      const view = new DataView(buf);
      const writeStr = (off, str) => {
        for (let i = 0; i < str.length; i++) view.setUint8(off + i, str.charCodeAt(i));
      };
      writeStr(0, 'RIFF');
      view.setUint32(4, 36 + dataBytes, true);
      writeStr(8, 'WAVE');
      writeStr(12, 'fmt ');
      view.setUint32(16, 16, true);
      view.setUint16(20, 1, true); // PCM
      view.setUint16(22, 2, true); // stereo
      view.setUint32(24, sr, true);
      view.setUint32(28, sr * 4, true);
      view.setUint16(32, 4, true);
      view.setUint16(34, 16, true);
      writeStr(36, 'data');
      view.setUint32(40, dataBytes, true);
      let outOff = 44;
      let written = 0;
      for (let ci = 0; ci < chunksL.length && written < numSamples; ci++) {
        const cL = chunksL[ci];
        const cR = chunksR[ci];
        const n = Math.min(cL.length, numSamples - written);
        for (let i = 0; i < n; i++) {
          const sl = clamp(cL[i], -1, 1);
          const sR = clamp(cR[i], -1, 1);
          view.setInt16(outOff, sl < 0 ? Math.round(sl * 32768) : Math.round(sl * 32767), true);
          view.setInt16(outOff + 2, sR < 0 ? Math.round(sR * 32768) : Math.round(sR * 32767), true);
          outOff += 4;
        }
        written += n;
      }
      return new Blob([buf], { type: 'audio/wav' });
    }

    function detachArrangeRecorder() {
      if (arrangeRecProc) {
        try { arrangeRecProc.disconnect(); } catch (_) {}
        arrangeRecProc.onaudioprocess = null;
        arrangeRecProc = null;
      }
      if (arrangeRecSink) {
        try { arrangeRecSink.disconnect(); } catch (_) {}
        arrangeRecSink = null;
      }
    }

    function startArrangeCapture() {
      if (arrangeRecActive) return true;
      const c = ensureContext();
      arrangeRecChunksL = [];
      arrangeRecChunksR = [];
      arrangeRecSamples = 0;
      arrangeRecStartMs = nowMs();
      arrangeRecStartBeat = (HX.S && HX.S.ui && typeof HX.S.ui.insertBeat === 'number')
        ? HX.S.ui.insertBeat
        : ((HX.S && HX.S.transport && typeof HX.S.transport.pos === 'number') ? HX.S.transport.pos : 0);
      arrangeRecActive = true;
      if (c && masterGain && typeof c.createScriptProcessor === 'function') {
        detachArrangeRecorder();
        arrangeRecProc = c.createScriptProcessor(2048, 2, 2);
        arrangeRecSink = c.createGain();
        arrangeRecSink.gain.value = 0.0;
        arrangeRecProc.onaudioprocess = (ev) => {
          if (!arrangeRecActive) return;
          const inL = ev.inputBuffer.getChannelData(0);
          const inR = ev.inputBuffer.numberOfChannels > 1 ? ev.inputBuffer.getChannelData(1) : inL;
          arrangeRecChunksL.push(new Float32Array(inL));
          arrangeRecChunksR.push(new Float32Array(inR));
          arrangeRecSamples += inL.length;
        };
        masterGain.connect(arrangeRecProc);
        arrangeRecProc.connect(arrangeRecSink);
        arrangeRecSink.connect(c.destination);
      }
      emit('state', getState());
      return true;
    }

    async function stopArrangeRecord(importToArrange) {
      if (!arrangeRecActive) {
        arrangeRecEnabled = false;
        emit('state', getState());
        return { ok: false, samples: 0 };
      }
      arrangeRecActive = false;
      detachArrangeRecorder();
      const chunksL = arrangeRecChunksL;
      const chunksR = arrangeRecChunksR;
      const samples = arrangeRecSamples;
      const sr = getSampleRate();
      const durSec = samples > 0 ? (samples / sr) : Math.max(0, (nowMs() - arrangeRecStartMs) / 1000);
      const startBeat = arrangeRecStartBeat;
      arrangeRecChunksL = [];
      arrangeRecChunksR = [];
      arrangeRecSamples = 0;
      arrangeRecEnabled = false;
      emit('state', getState());

      if (importToArrange === false || samples < 512) {
        if (HX.toast) HX.toast('Stopped Arrangement loop capture (too short to save)', 1800);
        return { ok: false, samples };
      }

      if (typeof Blob === 'undefined' || typeof HX.uploadForImport !== 'function' || typeof HX.importAudio !== 'function') {
        if (HX.toast) HX.toast('Recorded ' + durSec.toFixed(1) + 's Looper performance', 2000);
        return { ok: true, samples, durationSec: durSec, imported: false };
      }

      arrangeRecBusy = true;
      emit('state', getState());
      try {
        const wavBlob = encodeStereoWavBlob(chunksL, chunksR, samples, sr);
        const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
        const fname = 'Looper_Performance_' + stamp + '.wav';
        const fileObj = (typeof File === 'function')
          ? new File([wavBlob], fname, { type: 'audio/wav' })
          : Object.assign(wavBlob, { name: fname });
        if (HX.toast) HX.toast('Saving ' + durSec.toFixed(1) + 's Looper performance to Arrangement…', 2400);
        const up = await HX.uploadForImport(fileObj);
        if (up && up.path) {
          await HX.importAudio([up.path], { beat: startBeat });
          if (HX.toast) HX.toast('Saved Looper performance (' + durSec.toFixed(1) + 's) to Arrangement!', 2800);
          return { ok: true, samples, durationSec: durSec, imported: true, path: up.path };
        }
        return { ok: false, samples, durationSec: durSec, imported: false };
      } catch (err) {
        if (HX.toast) HX.toast('Could not save Looper capture to Arrangement: ' + (err && err.message ? err.message : 'engine offline'), 3000);
        return { ok: false, samples, durationSec: durSec, error: String(err && err.message || err) };
      } finally {
        arrangeRecBusy = false;
        emit('state', getState());
      }
    }

    function setArrangeRecordEnabled(on) {
      const want = !!on;
      if (!want) {
        if (arrangeRecActive) {
          return stopArrangeRecord(true);
        }
        arrangeRecEnabled = false;
        emit('state', getState());
        return Promise.resolve({ ok: true, enabled: false });
      }
      arrangeRecEnabled = true;
      // If any loop is already active/recording, begin capturing live performance right away;
      // otherwise wait cleanly until the first armed pad hit starts the performance!
      const alreadyRolling = slots.some((sl) => sl.state === 'recording' || sl.state === 'overdubbing' || sl.state === 'playing');
      if (alreadyRolling) {
        startArrangeCapture();
      } else if (getArmedSlot() < 0) {
        armForFirstHit();
      }
      emit('state', getState());
      return Promise.resolve({ ok: true, enabled: true, active: arrangeRecActive });
    }

    function toggleArrangeRecord() {
      return setArrangeRecordEnabled(!arrangeRecEnabled);
    }

    function getArrangeRecordState() {
      const sr = getSampleRate();
      const sec = arrangeRecActive
        ? (arrangeRecSamples > 0 ? (arrangeRecSamples / sr) : Math.max(0, (nowMs() - arrangeRecStartMs) / 1000))
        : 0;
      return {
        enabled: arrangeRecEnabled,
        active: arrangeRecActive,
        busy: arrangeRecBusy,
        durationSec: Number(sec.toFixed(1)),
      };
    }

    function triggerArmedOnFirstHit(sourceHint) {
      const armedIdx = getArmedSlot();
      let startedSlot = -1;
      if (armedIdx >= 0) {
        const s = slots[armedIdx];
        if ((sourceHint === 'drums' || sourceHint === 'synth') && s.assignedSource === 'follow') {
          config.globalInput = sourceHint;
        }
        startRecording(armedIdx, { fromFirstHit: true });
        startedSlot = armedIdx;
      }
      if (arrangeRecEnabled && !arrangeRecActive) {
        startArrangeCapture();
      }
      return startedSlot;
    }

    function toggleRecord(slotIdx) {
      const activeRec = slots.findIndex((sl) => sl.state === 'recording' || sl.state === 'overdubbing');
      if (activeRec >= 0) {
        tap(activeRec);
        return { action: 'finalized', slot: activeRec, state: slots[activeRec].state };
      }
      const armedIdx = getArmedSlot();
      if (armedIdx >= 0) {
        disarmAll();
        return { action: 'disarmed', slot: armedIdx, state: slots[armedIdx].state };
      }
      const armed = armForFirstHit(slotIdx);
      return { action: 'armed', slot: armed.index, state: armed.state };
    }

    function resetMasterIfAllEmpty() {
      if (!slots.some((sl) => sl.has_audio)) {
        config.masterLoopSamples = 0;
        config.masterDurationSec = null;
        config.impliedBpm = null;
      }
    }

    function clear(slotIdx, opts) {
      const skipUndo = !!(opts && opts.skipUndo);
      const idx = clamp(slotIdx, 0, slots.length - 1);
      const s = slots[idx];
      config.selectedSlot = idx;
      if (!skipUndo && (s.has_audio || s.state !== 'empty')) {
        pushUndo(s);
      }
      stopSlotSource(s);
      s.state = 'empty';
      s.has_audio = false;
      s.layers = 0;
      s.multiplier = 1;
      s.phase = 0;
      s.muted = false;
      s.solo = false;
      s.stampedSource = null;
      s.sourceBadge = s.assignedSource === 'follow' ? '' : sourceToBadge(s.assignedSource);
      s.pcmL = null;
      s.pcmR = null;
      s.lengthSamples = 0;
      s.audioBuffer = null;
      s.revAudioBuffer = null;
      s.recChunksL = [];
      s.recChunksR = [];
      s.recSamples = 0;
      s.peaks = new Array(PEAK_BINS).fill(0);

      resetMasterIfAllEmpty();
      updateAllSlotGains();
      updateInputRouting();
      scheduleAutosave();
      emit('clear', { slot: idx });
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function undo(slotIdx) {
      // If user just pressed Clear All, Undo restores ALL cleared loops at once!
      if ((slotIdx === undefined || slotIdx === null) && lastActionWasClearAll && clearAllUndoStack.length > 0) {
        const batch = clearAllUndoStack.pop();
        lastActionWasClearAll = false;
        config.masterLoopSamples = batch.masterLoopSamples || 0;
        config.masterDurationSec = batch.masterDurationSec != null ? batch.masterDurationSec : null;
        config.impliedBpm = batch.impliedBpm != null ? batch.impliedBpm : null;
        for (let i = 0; i < batch.slots.length; i++) {
          const prev = batch.slots[i];
          const sl = slots[prev.slot];
          if (!sl) continue;
          stopSlotSource(sl);
          sl.state = prev.has_audio
            ? (prev.state === 'playing' || prev.state === 'overdubbing'
              ? 'playing'
              : (prev.state === 'muted' ? 'muted' : 'stopped'))
            : 'empty';
          sl.bars = prev.bars;
          sl.multiplier = prev.multiplier || 1;
          sl.layers = prev.layers;
          sl.has_audio = prev.has_audio;
          sl.level = prev.level;
          sl.muted = prev.muted;
          sl.solo = prev.solo;
          sl.speed = prev.speed;
          sl.reverse = prev.reverse;
          sl.stampedSource = prev.stampedSource || null;
          sl.sourceBadge = prev.sourceBadge || '';
          sl.lengthSamples = prev.lengthSamples;
          sl.sampleRate = prev.sampleRate;
          sl.pcmL = prev.pcmL;
          sl.pcmR = prev.pcmR;
          sl.peaks = prev.peaks ? prev.peaks.slice() : new Array(PEAK_BINS).fill(0);
          rebuildSlotBuffers(sl);
          if (sl.has_audio && (sl.state === 'playing' || sl.state === 'muted')) {
            startSlotPlayback(sl, 0);
          }
          emit('slot', serializeSlot(sl));
        }
        updateAllSlotGains();
        updateInputRouting();
        scheduleAutosave();
        emit('undo', { slot: config.selectedSlot, restoredAll: true });
        emit('state', getState());
        return serializeSlot(slots[config.selectedSlot] || slots[0]);
      }

      let idx = slotIdx === undefined || slotIdx === null
        ? config.selectedSlot
        : clamp(slotIdx, 0, slots.length - 1);
      // If selected slot has no undo history (e.g. user cleared L1 then clicked L2), fall back to most recently modified/deleted slot!
      if ((slotIdx === undefined || slotIdx === null) && !slots[idx].undoStack.length && lastUndoSlot >= 0 && lastUndoSlot < slots.length && slots[lastUndoSlot].undoStack.length) {
        idx = lastUndoSlot;
      }
      const s = slots[idx];
      config.selectedSlot = idx;
      if (!s.undoStack.length) return serializeSlot(s);

      const prev = s.undoStack.pop();
      const curPhase = getSlotPhase(idx);
      stopSlotSource(s);

      s.state = prev.state;
      s.bars = prev.bars;
      s.multiplier = prev.multiplier || 1;
      s.layers = prev.layers;
      s.has_audio = prev.has_audio;
      s.level = prev.level;
      s.muted = prev.muted;
      s.solo = prev.solo;
      s.speed = prev.speed;
      s.reverse = prev.reverse;
      s.stampedSource = prev.stampedSource || null;
      s.sourceBadge = prev.sourceBadge || (s.assignedSource === 'follow' ? '' : sourceToBadge(s.assignedSource));
      s.lengthSamples = prev.lengthSamples;
      s.sampleRate = prev.sampleRate;
      s.pcmL = prev.pcmL;
      s.pcmR = prev.pcmR;
      s.peaks = prev.peaks ? prev.peaks.slice() : new Array(PEAK_BINS).fill(0);
      rebuildSlotBuffers(s);

      if (s.has_audio && s.lengthSamples > 0 && config.masterLoopSamples <= 0) {
        const baseSamples = Math.max(1024, Math.round(s.lengthSamples / Math.max(1, s.multiplier)));
        config.masterLoopSamples = baseSamples;
        if (config.timingMode === 'freeform') {
          config.masterDurationSec = Number((baseSamples / (s.sampleRate || DEFAULT_SR)).toFixed(4));
          config.impliedBpm = estimateImpliedBpm(config.masterDurationSec);
        }
      } else {
        resetMasterIfAllEmpty();
      }

      if (s.has_audio && (s.state === 'playing' || s.state === 'overdubbing')) {
        s.state = 'playing';
        startSlotPlayback(s, curPhase);
      } else if (s.has_audio && s.state === 'muted') {
        startSlotPlayback(s, curPhase);
      } else if (s.state === 'recording') {
        s.state = s.has_audio ? 'stopped' : 'empty';
      }

      updateAllSlotGains();
      updateInputRouting();
      scheduleAutosave();
      emit('undo', { slot: idx });
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    /* ── Per-Slot & Global Source Routing Matrix Controls ── */
    function setSlotSource(slotIdx, src) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      const s = slots[idx];
      const norm = (src === null || src === undefined || src === '' || src === 'global' || src === 'follow')
        ? 'follow'
        : String(src);
      if (!VALID_SLOT_SOURCES.includes(norm)) return serializeSlot(s);

      s.assignedSource = norm;
      s.inputSource = norm === 'follow' ? null : norm;
      if (norm === 'follow') {
        if (!s.has_audio) {
          s.stampedSource = null;
          s.sourceBadge = '';
        }
      } else {
        s.stampedSource = norm;
        s.sourceBadge = sourceToBadge(norm);
        if (isHardwareInputSource(norm) && config.inputStatus !== 'ready' && config.inputStatus !== 'requesting') {
          enableLiveInput();
        }
      }
      updateInputRouting();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function setInputSource(slotIdx, src) {
      return setSlotSource(slotIdx, src);
    }

    function setActiveInstrumentSource(src, label) {
      const norm = String(src || 'drums');
      if (!VALID_INPUTS.includes(norm)) return config.globalInput;
      config.globalInput = norm;
      config.activeSourceLabel = String(label || sourceToBadge(norm)).toUpperCase();
      ensureContext();
      if (isHardwareInputSource(norm) && config.inputStatus !== 'ready' && config.inputStatus !== 'requesting') {
        enableLiveInput();
      }
      updateInputRouting();
      emit('input', getInputTelemetry());
      emit('state', getState());
      return config.globalInput;
    }

    function setGlobalInput(src) {
      return setActiveInstrumentSource(src, sourceToBadge(src));
    }

    function applyLiveRigPreset() {
      const presetSources = [
        'drums',      // L1
        'drums',      // L2
        'synth',      // L3
        'synth',      // L4
        'input_1',    // L5
        'input_2',    // L6
        'stereo_1_2', // L7
        'all',        // L8
      ];
      for (let i = 0; i < slots.length; i++) {
        const s = slots[i];
        const src = presetSources[i] || 'input_1';
        s.assignedSource = src;
        s.inputSource = src;
        s.stampedSource = src;
        s.sourceBadge = sourceToBadge(src);
      }
      updateInputRouting();
      emit('state', getState());
      return getState();
    }

    function setTimingMode(mode) {
      const m = String(mode || '').toLowerCase();
      if (!VALID_TIMING_MODES.includes(m)) return config.timingMode;
      if (config.timingMode === m) return config.timingMode;
      config.timingMode = m;
      if (m === 'freeform') {
        stopMetronomeScheduler();
        if (!slots.some((sl) => sl.has_audio)) {
          config.masterDurationSec = null;
          config.masterLoopSamples = 0;
          config.impliedBpm = null;
        }
      } else {
        if (config.defaultBars <= 0) config.defaultBars = 4;
        if (config.metronome) startMetronomeScheduler();
      }
      emit('state', getState());
      return config.timingMode;
    }

    function setMetronome(enabled) {
      config.metronome = !!enabled;
      if (config.metronome && config.timingMode === 'grid') {
        ensureContext();
        startMetronomeScheduler();
      } else {
        stopMetronomeScheduler();
      }
      emit('state', getState());
      return config.metronome;
    }

    function toggleMetronome() {
      return setMetronome(!config.metronome);
    }

    function setLevel(slotIdx, level) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      const s = slots[idx];
      s.level = clamp(level, 0, 1);
      updateAllSlotGains();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function setMuted(slotIdx, muted) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      const s = slots[idx];
      s.muted = !!muted;
      if (s.has_audio) {
        if (s.muted && s.state === 'playing') {
          s.state = 'muted';
        } else if (!s.muted && s.state === 'muted') {
          s.state = 'playing';
          if (!s.sourceNode) {
            ensureContext();
            if (!s.audioBuffer && s.pcmL && s.lengthSamples > 0) rebuildSlotBuffers(s);
            startSlotPlayback(s, getSlotPhase(idx));
          }
        }
      }
      updateAllSlotGains();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function toggleMute(slotIdx) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      return setMuted(idx, !slots[idx].muted);
    }

    function setSolo(slotIdx, solo) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      const s = slots[idx];
      s.solo = !!solo;
      updateAllSlotGains();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function toggleSolo(slotIdx) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      return setSolo(idx, !slots[idx].solo);
    }

    function setSpeed(slotIdx, speed) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      const s = slots[idx];
      const sp = VALID_SPEEDS.includes(Number(speed)) ? Number(speed) : 1;
      const curPhase = getSlotPhase(idx);
      s.speed = sp;
      if (s.sourceNode && ctx) {
        try {
          s.sourceNode.playbackRate.setTargetAtTime(sp, ctx.currentTime, 0.01);
        } catch (_) {
          s.sourceNode.playbackRate.value = sp;
        }
      }
      s.playOffsetPhase = curPhase;
      s.playStartMs = nowMs();
      if (ctx) s.playStartCtxTime = ctx.currentTime;
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function setReverse(slotIdx, rev) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      const s = slots[idx];
      const next = !!rev;
      if (s.reverse === next) return serializeSlot(s);
      const curPhase = getSlotPhase(idx);
      s.reverse = next;
      if (s.has_audio && (s.state === 'playing' || s.state === 'overdubbing' || s.state === 'muted')) {
        startSlotPlayback(s, (1 - curPhase) % 1);
      }
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function toggleReverse(slotIdx) {
      const idx = clamp(slotIdx, 0, slots.length - 1);
      return setReverse(idx, !slots[idx].reverse);
    }

    function setMonitor(enabled) {
      config.monitor = !!enabled;
      ensureContext();
      if (config.monitor && isHardwareInputSource(config.globalInput) && config.inputStatus !== 'ready') {
        enableLiveInput();
      }
      updateInputRouting();
      emit('input', getInputTelemetry());
      emit('state', getState());
      return config.monitor;
    }

    function setCycleOrder(order) {
      if (!VALID_CYCLES.includes(String(order))) return config.cycleOrder;
      config.cycleOrder = String(order);
      emit('state', getState());
      return config.cycleOrder;
    }

    function setBars(bars, slotIdx) {
      const raw = Number(bars);
      if (raw === 0) {
        setTimingMode('freeform');
        return 0;
      }
      const b = clamp(Math.round(raw || 4), 1, 16);
      config.defaultBars = b;
      if (slotIdx !== undefined && slotIdx !== null) {
        const s = slots[clamp(slotIdx, 0, slots.length - 1)];
        s.bars = b;
      } else {
        for (let i = 0; i < slots.length; i++) {
          if (!slots[i].has_audio) slots[i].bars = b;
        }
      }
      emit('state', getState());
      return config.defaultBars;
    }

    function setQuantize(q) {
      if (!VALID_QUANTIZE.includes(String(q))) return config.quantize;
      config.quantize = String(q);
      emit('state', getState());
      return config.quantize;
    }

    function setTempo(bpm) {
      config.tempo = clamp(bpm, 30, 300);
      emit('state', getState());
      return config.tempo;
    }

    function setSelectedSlot(slotIdx) {
      config.selectedSlot = clamp(slotIdx, 0, slots.length - 1);
      emit('state', getState());
      return config.selectedSlot;
    }

    function stopAll() {
      for (let i = 0; i < slots.length; i++) {
        const s = slots[i];
        if (s.state === 'recording') finalizeRecording(i, false);
        stopSlotSource(s);
        if (s.has_audio) {
          s.state = 'stopped';
          s.phase = 0;
        } else if (s.state === 'armed') {
          s.state = 'empty';
        }
      }
      updateInputRouting();
      emit('state', getState());
      return getState();
    }

    function clearAll() {
      const nonEmpty = slots.filter((sl) => sl.has_audio || sl.state !== 'empty');
      if (nonEmpty.length > 0) {
        clearAllUndoStack.push({
          masterLoopSamples: config.masterLoopSamples,
          masterDurationSec: config.masterDurationSec,
          impliedBpm: config.impliedBpm,
          slots: nonEmpty.map((s) => ({
            slot: s.slot,
            state: s.state,
            bars: s.bars,
            multiplier: s.multiplier,
            layers: s.layers,
            has_audio: s.has_audio,
            level: s.level,
            muted: s.muted,
            solo: s.solo,
            speed: s.speed,
            reverse: s.reverse,
            stampedSource: s.stampedSource,
            sourceBadge: s.sourceBadge,
            lengthSamples: s.lengthSamples,
            sampleRate: s.sampleRate,
            pcmL: s.pcmL ? new Float32Array(s.pcmL) : null,
            pcmR: s.pcmR ? new Float32Array(s.pcmR) : null,
            peaks: s.peaks.slice(),
          })),
        });
        if (clearAllUndoStack.length > 8) clearAllUndoStack.shift();
      }
      for (let i = 0; i < slots.length; i++) {
        clear(i, { skipUndo: true });
      }
      if (nonEmpty.length > 0) lastActionWasClearAll = true;
      config.selectedSlot = 0;
      config.masterLoopSamples = 0;
      config.masterDurationSec = null;
      config.impliedBpm = null;
      scheduleAutosave();
      emit('state', getState());
      return getState();
    }

    /* ── Synth Delegation (HX.mpeSynth) + Built-in Warm Polyphonic Fallback ── */
    function injectPeakForBus(busKind, vel) {
      for (let i = 0; i < slots.length; i++) {
        const s = slots[i];
        if (s.state === 'recording' || s.state === 'overdubbing') {
          if (sourceAllowsBus(effectiveInputSource(i), busKind)) {
            const bin = Math.floor(getSlotPhase(i) * PEAK_BINS) % PEAK_BINS;
            s.peaks[bin] = clamp(Math.max(s.peaks[bin], vel * 0.88), 0, 1);
          }
        }
      }
    }

    function triggerSynthVoice(c, targetBus, midiNote, vel, dur) {
      const now = c.currentTime;
      const freq = midiToHz(midiNote);

      const voiceGain = c.createGain();
      voiceGain.gain.setValueAtTime(0.0001, now);
      voiceGain.gain.linearRampToValueAtTime(vel * 0.28, now + 0.012);
      voiceGain.gain.exponentialRampToValueAtTime(vel * 0.14, now + Math.min(dur * 0.45, 0.24));
      voiceGain.gain.exponentialRampToValueAtTime(0.0001, now + dur + 0.18);

      const filter = c.createBiquadFilter();
      filter.type = 'lowpass';
      filter.Q.value = 2.4;
      filter.frequency.setValueAtTime(Math.min(7200, freq * 6.5), now);
      filter.frequency.exponentialRampToValueAtTime(Math.max(320, freq * 2.1), now + dur);

      const osc1 = c.createOscillator();
      osc1.type = 'sawtooth';
      osc1.frequency.setValueAtTime(freq, now);
      osc1.detune.value = -5;

      const osc2 = c.createOscillator();
      osc2.type = 'triangle';
      osc2.frequency.setValueAtTime(freq * 0.5, now);
      osc2.detune.value = 6;

      const osc3 = c.createOscillator();
      osc3.type = 'sine';
      osc3.frequency.setValueAtTime(freq * 1.003, now);

      const g1 = c.createGain(); g1.gain.value = 0.48;
      const g2 = c.createGain(); g2.gain.value = 0.40;
      const g3 = c.createGain(); g3.gain.value = 0.34;

      osc1.connect(g1); g1.connect(filter);
      osc2.connect(g2); g2.connect(filter);
      osc3.connect(g3); g3.connect(filter);
      filter.connect(voiceGain);
      voiceGain.connect(targetBus);

      const stopAt = now + dur + 0.22;
      osc1.start(now); osc1.stop(stopAt);
      osc2.start(now); osc2.stop(stopAt);
      osc3.start(now); osc3.stop(stopAt);
    }

    function noteOnSynth(voiceId, midiNote, velocity, mpe) {
      triggerArmedOnFirstHit('synth');
      // Guard against 2/3-arg callers passing (midiNote, velocity, channel) instead of (voiceId, midiNote, velocity, mpe)
      if (typeof voiceId === 'number' && typeof midiNote === 'number' && midiNote > 0 && midiNote <= 1.0 && voiceId >= 12) {
        mpe = (typeof velocity === 'object' && velocity) ? velocity : { channel: velocity || 0 };
        velocity = midiNote;
        midiNote = voiceId;
        voiceId = 'note:' + midiNote;
      }
      const vid = String(voiceId != null ? voiceId : ('v-' + midiNote));
      const note = clamp(midiNote == null ? 60 : midiNote, 24, 108);
      const vel = clamp(velocity == null ? 0.8 : velocity, 0.05, 1.0);
      const expr = (mpe && typeof mpe === 'object') ? mpe : {};
      synthVuPeak = Math.max(synthVuPeak, vel * 0.92);

      const c = ensureContext();
      injectPeakForBus('synth', vel);

      if (HX.mpeSynth && typeof HX.mpeSynth.noteOn === 'function') {
        connectExternalEngines();
        try {
          const res = HX.mpeSynth.noteOn(vid, note, vel, expr);
          emit('synth', { kind: 'noteOn', voiceId: vid, midi: note, velocity: vel });
          return res || { voiceId: vid, midi: note, velocity: vel, delegated: true };
        } catch (_) {}
      }

      if (!c || !synthBus) {
        emit('synth', { kind: 'noteOn', voiceId: vid, midi: note, velocity: vel, headless: true });
        return { voiceId: vid, midi: note, velocity: vel, headless: true };
      }

      // Clean sustained MPE-ready fallback voice on synthBus
      noteOffSynth(vid);
      const now = c.currentTime;
      const baseFreq = midiToHz(note);
      const bendSemi = clamp(expr.x != null ? expr.x : (expr.pitchBend || 0), -1, 1) * 12;
      const slideY = clamp(expr.y != null ? expr.y : (expr.slideY != null ? expr.slideY : 0.5), 0, 1);

      const voiceGain = c.createGain();
      voiceGain.gain.setValueAtTime(0.0001, now);
      voiceGain.gain.linearRampToValueAtTime(vel * 0.28, now + 0.015);
      voiceGain.gain.setTargetAtTime(vel * 0.2, now + 0.04, 0.08);

      const filter = c.createBiquadFilter();
      filter.type = 'lowpass';
      filter.Q.value = 1.8 + slideY * 4.5;
      filter.frequency.setValueAtTime(clamp(320 + slideY * 5600, 180, 12000), now);

      const osc1 = c.createOscillator();
      osc1.type = 'sawtooth';
      osc1.frequency.setValueAtTime(baseFreq, now);
      osc1.detune.setValueAtTime(bendSemi * 100 - 4, now);

      const osc2 = c.createOscillator();
      osc2.type = 'triangle';
      osc2.frequency.setValueAtTime(baseFreq * 0.5, now);
      osc2.detune.setValueAtTime(bendSemi * 100 + 5, now);

      const g1 = c.createGain(); g1.gain.value = 0.52;
      const g2 = c.createGain(); g2.gain.value = 0.42;
      osc1.connect(g1); g1.connect(filter);
      osc2.connect(g2); g2.connect(filter);
      filter.connect(voiceGain);
      voiceGain.connect(synthBus);
      osc1.start(now);
      osc2.start(now);

      fallbackSynthVoices.set(vid, { osc1, osc2, filter, voiceGain, baseFreq });
      emit('synth', { kind: 'noteOn', voiceId: vid, midi: note, velocity: vel });
      return { voiceId: vid, midi: note, velocity: vel, headless: false };
    }

    function modulateSynth(voiceId, mpe) {
      const vid = String(voiceId != null ? voiceId : '');
      const expr = (mpe && typeof mpe === 'object') ? mpe : {};
      if (HX.mpeSynth && typeof HX.mpeSynth.modulate === 'function') {
        try {
          return HX.mpeSynth.modulate(vid, expr);
        } catch (_) {}
      }
      const v = fallbackSynthVoices.get(vid);
      if (!v || !ctx) return null;
      const now = ctx.currentTime;
      if (expr.x != null || expr.pitchBend != null) {
        const bend = clamp(expr.x != null ? expr.x : expr.pitchBend, -1, 1) * 1200;
        v.osc1.detune.setTargetAtTime(bend - 4, now, 0.01);
        v.osc2.detune.setTargetAtTime(bend + 5, now, 0.01);
      }
      if (expr.y != null || expr.slideY != null) {
        const y = clamp(expr.y != null ? expr.y : expr.slideY, 0, 1);
        v.filter.frequency.setTargetAtTime(clamp(280 + y * 6800, 160, 14000), now, 0.012);
        v.filter.Q.setTargetAtTime(1.5 + y * 5.0, now, 0.015);
      }
      return { voiceId: vid, modulated: true };
    }

    function noteOffSynth(voiceId) {
      const vid = String(voiceId != null ? voiceId : '');
      if (HX.mpeSynth && typeof HX.mpeSynth.noteOff === 'function') {
        try {
          return HX.mpeSynth.noteOff(vid);
        } catch (_) {}
      }
      const v = fallbackSynthVoices.get(vid);
      if (!v) return null;
      fallbackSynthVoices.delete(vid);
      if (ctx) {
        const now = ctx.currentTime;
        try {
          v.voiceGain.gain.cancelScheduledValues(now);
          v.voiceGain.gain.setTargetAtTime(0.0001, now, 0.045);
          v.osc1.stop(now + 0.25);
          v.osc2.stop(now + 0.25);
        } catch (_) {}
      }
      return { voiceId: vid, released: true };
    }

    function playTestNote(midiNote, velocity, durationSec) {
      const note = clamp(midiNote == null ? 60 : midiNote, 24, 108);
      const vel = clamp(velocity == null ? 0.72 : velocity, 0.05, 1.0);
      const dur = clamp(durationSec == null ? 0.65 : durationSec, 0.06, 4.0);
      synthVuPeak = Math.max(synthVuPeak, vel * 0.92);

      const c = ensureContext();
      injectPeakForBus('synth', vel);

      if (HX.mpeSynth && typeof HX.mpeSynth.noteOn === 'function') {
        const vid = 'aud-' + note + '-' + Math.floor(nowMs());
        noteOnSynth(vid, note, vel, { x: 0, y: 0.55, z: 0.4 });
        if (typeof setTimeout === 'function') {
          setTimeout(() => noteOffSynth(vid), Math.round(dur * 1000));
        }
        return { midi: note, freq: midiToHz(note), headless: !c };
      }

      if (!c || !synthBus) {
        return { midi: note, freq: midiToHz(note), headless: true };
      }

      triggerSynthVoice(c, synthBus, note, vel, dur);
      return { midi: note, freq: midiToHz(note), headless: false };
    }

    const CHORD_BANK = [
      [57, 60, 64, 67], // Am7
      [53, 57, 60, 64], // Fmaj7
      [55, 59, 62, 67], // G6
      [52, 55, 59, 64], // Em7
    ];
    let chordCursor = 0;

    function playTestChord(rootNotes) {
      const notes = Array.isArray(rootNotes) && rootNotes.length
        ? rootNotes
        : CHORD_BANK[chordCursor++ % CHORD_BANK.length];
      notes.forEach((n, i) => {
        if (typeof setTimeout === 'function' && i > 0) {
          setTimeout(() => playTestNote(n, 0.68 - i * 0.04, 0.85), i * 24);
        } else {
          playTestNote(n, 0.72, 0.9);
        }
      });
      return notes.slice();
    }

    /* ── 24-Pad MPE Drum Kit Delegation (HX.mpeDrums) + Clean-Room Fallback Synth ── */
    function resolveDrumPad(drumId) {
      const raw = String(drumId || 'kick_808').toLowerCase();
      const mapped = LEGACY_DRUM_ALIASES[raw] || raw;
      if (HX.mpeDrums && typeof HX.mpeDrums.getPadById === 'function') {
        const p = HX.mpeDrums.getPadById(mapped) || HX.mpeDrums.getPadById(raw);
        if (p) return p;
      }
      return DRUM_PAD_MAP[mapped] || DRUM_PAD_MAP[raw] || null;
    }

    function makeNoiseBurst(c, dest, atTime, dur, filterType, freq, q, gainAmt) {
      if (!noiseBuffer) return;
      const src = c.createBufferSource();
      src.buffer = noiseBuffer;
      const filt = c.createBiquadFilter();
      filt.type = filterType;
      filt.frequency.setValueAtTime(freq, atTime);
      filt.Q.value = q;
      const g = c.createGain();
      g.gain.setValueAtTime(Math.max(0.0001, gainAmt), atTime);
      g.gain.exponentialRampToValueAtTime(0.0001, atTime + dur);
      src.connect(filt);
      filt.connect(g);
      g.connect(dest);
      src.start(atTime);
      src.stop(atTime + dur + 0.02);
    }

    function makePitchDrop(c, dest, atTime, wave, fStart, fEnd, pitchDur, ampDur, gainAmt) {
      const osc = c.createOscillator();
      osc.type = wave;
      osc.frequency.setValueAtTime(Math.max(20, fStart), atTime);
      osc.frequency.exponentialRampToValueAtTime(Math.max(20, fEnd), atTime + pitchDur);
      const g = c.createGain();
      g.gain.setValueAtTime(Math.max(0.0001, gainAmt), atTime);
      g.gain.exponentialRampToValueAtTime(0.0001, atTime + ampDur);
      osc.connect(g);
      g.connect(dest);
      osc.start(atTime);
      osc.stop(atTime + ampDur + 0.02);
    }

    function panicSynth() {
      if (HX.mpeSynth && typeof HX.mpeSynth.panic === 'function') {
        try { HX.mpeSynth.panic(); } catch (_) {}
      }
      for (const vid of Array.from(fallbackSynthVoices.keys())) {
        noteOffSynth(vid);
      }
      return true;
    }

    function triggerDrum(drumId, velocity, mpe) {
      triggerArmedOnFirstHit('drums');
      const spec = resolveDrumPad(drumId);
      if (!spec) return null;

      const vel = clamp(velocity == null ? 0.88 : velocity, 0.05, 1.0);
      const expr = (mpe && typeof mpe === 'object') ? mpe : {};
      const pitchBend = clamp(expr.pitchBend != null ? expr.pitchBend : (expr.x != null ? expr.x : 0), -1, 1);
      const slideY = clamp(expr.slideY != null ? expr.slideY : (expr.y != null ? expr.y : 0.5), 0, 1);
      const pressureZ = clamp(expr.pressureZ != null ? expr.pressureZ : (expr.z != null ? expr.z : 0), 0, 1);

      drumVuPeak = Math.max(drumVuPeak, vel * 0.96);
      const hitInfo = {
        drumId: spec.id,
        label: spec.label,
        velocity: vel,
        pitchBend,
        slideY,
        pressureZ,
        timestamp: nowMs(),
        delegated: false,
        headless: false,
      };
      config.lastDrumHit = hitInfo;

      const c = ensureContext();
      injectPeakForBus('drums', vel);

      // Prefer HX.mpeDrums when loaded (auto-connected to drumBus!)
      if (HX.mpeDrums && typeof HX.mpeDrums.trigger === 'function') {
        connectExternalEngines();
        try {
          const opts = {
            velocity: vel,
            pitchBend,
            slideY,
            pressureZ,
            x: pitchBend,
            y: slideY,
            z: pressureZ,
            ctx: c || undefined,
            destination: drumBus || undefined,
          };
          if (HX.mpeDrums.trigger.length >= 3) {
            HX.mpeDrums.trigger(spec.id, vel, opts);
          } else {
            HX.mpeDrums.trigger(spec.id, opts);
          }
          hitInfo.delegated = true;
          hitInfo.headless = !c;
          emit('drum', hitInfo);
          return hitInfo;
        } catch (_) {}
      }

      if (!c || !drumBus) {
        hitInfo.headless = true;
        emit('drum', hitInfo);
        return hitInfo;
      }

      // Clean-room built-in WebAudio synthesis fallback for all 24 MPE drum pads
      const t = c.currentTime;
      const ratio = Math.pow(2, (pitchBend * 7) / 12);
      const bright = 0.7 + slideY * 0.9;
      const id = spec.id;

      if (spec.category === 'kick') {
        const isLong = id === 'kick_808' || id === 'kick_sub';
        const fHi = (id === 'kick_tech' ? 210 : id === 'kick_909' ? 185 : 155) * ratio;
        const fLo = (id === 'kick_sub' ? 38 : id === 'kick_808' ? 42 : 48) * ratio;
        makePitchDrop(c, drumBus, t, 'sine', fHi, fLo, isLong ? 0.08 : 0.055, isLong ? 0.58 : 0.30, vel * 0.94);
        makePitchDrop(c, drumBus, t, 'triangle', 460 * bright, 95, 0.014, 0.03, vel * (0.28 + slideY * 0.25));
      } else if (spec.category === 'snare') {
        if (id === 'clap_fat' || id === 'snap_noise') {
          const freq = (id === 'snap_noise' ? 2500 : 1250) * bright;
          makeNoiseBurst(c, drumBus, t, 0.022, 'bandpass', freq, 2.4, vel * 0.54);
          makeNoiseBurst(c, drumBus, t + 0.011, 0.022, 'bandpass', freq * 1.08, 2.2, vel * 0.56);
          makeNoiseBurst(c, drumBus, t + 0.021, id === 'snap_noise' ? 0.07 : 0.21, 'bandpass', freq * 0.94, 1.8, vel * 0.62);
        } else if (id === 'rimshot' || id === 'sidestick') {
          makePitchDrop(c, drumBus, t, 'triangle', 1650 * ratio, 900 * ratio, 0.012, 0.04, vel * 0.55);
          makeNoiseBurst(c, drumBus, t, 0.035, 'bandpass', 2400 * bright, 3.0, vel * 0.34);
        } else {
          makePitchDrop(c, drumBus, t, 'triangle', 240 * ratio, 140 * ratio, 0.045, 0.13, vel * 0.62);
          makeNoiseBurst(c, drumBus, t, 0.18, 'highpass', 1600 * bright, 0.9, vel * 0.62);
        }
      } else {
        if (id === 'woodblock' || id === 'cowbell') {
          const base = (id === 'woodblock' ? 760 : 545) * ratio;
          makePitchDrop(c, drumBus, t, id === 'cowbell' ? 'square' : 'triangle', base, base * 0.96, 0.02, id === 'cowbell' ? 0.22 : 0.08, vel * 0.55);
          if (id === 'cowbell') {
            makePitchDrop(c, drumBus, t, 'square', base * 1.49, base * 1.47, 0.02, 0.20, vel * 0.42);
          }
        } else if (id === 'micro_click') {
          makePitchDrop(c, drumBus, t, 'sine', 3400 * ratio, 1200 * ratio, 0.008, 0.022, vel * 0.65);
        } else {
          const dur = id === 'crash_ride' ? 0.85 : (id === 'hat_open' ? 0.32 : (id === 'tambourine' ? 0.16 : 0.055 + slideY * 0.2));
          const freq = (id === 'shaker' ? 5800 : 7200) * bright;
          makeNoiseBurst(c, drumBus, t, dur, id === 'shaker' ? 'bandpass' : 'highpass', clamp(freq, 2200, 14000), 1.1, vel * 0.52);
        }
      }

      emit('drum', hitInfo);
      return hitInfo;
    }

    function modulateDrum(drumId, mpe) {
      const spec = resolveDrumPad(drumId);
      if (!spec) return null;
      if (HX.mpeDrums && typeof HX.mpeDrums.modulate === 'function') {
        try {
          return HX.mpeDrums.modulate(spec.id, mpe || {});
        } catch (_) {}
      }
      return null;
    }

    function releaseDrum(drumId) {
      const spec = resolveDrumPad(drumId);
      if (!spec) return null;
      if (HX.mpeDrums && typeof HX.mpeDrums.release === 'function') {
        try {
          return HX.mpeDrums.release(spec.id);
        } catch (_) {}
      }
      return null;
    }

    /* ── Real-Time Telemetry ── */
    function sampleAnalyserPeak(analyser, arr) {
      if (!analyser || !arr) return 0;
      try {
        analyser.getFloatTimeDomainData(arr);
        let max = 0;
        for (let i = 0; i < arr.length; i += 2) {
          const a = Math.abs(arr[i]);
          if (a > max) max = a;
        }
        return clamp(max * 1.35, 0, 1);
      } catch (_) {
        return 0;
      }
    }

    function getInputLevels() {
      synthVuPeak *= 0.88;
      if (synthVuPeak < 0.002) synthVuPeak = 0;
      drumVuPeak *= 0.84;
      if (drumVuPeak < 0.002) drumVuPeak = 0;

      if (ctx && vuAnalyserL && vuAnalyserR) {
        const aL = sampleAnalyserPeak(vuAnalyserL, vuTimeL);
        const aR = sampleAnalyserPeak(vuAnalyserR, vuTimeR);
        inputLevelL = Math.max(aL, inputLevelL * 0.82);
        inputLevelR = Math.max(aR, inputLevelR * 0.82);
      } else {
        inputLevelL *= 0.84;
        inputLevelR *= 0.84;
      }

      const gates = config.busGates || computeGateMatrix(config.activeCaptureSource);
      const gatedDrum = gates.drums ? drumVuPeak : 0;
      const gatedSynth = gates.synth ? synthVuPeak : 0;
      const internalPeak = Math.max(gatedDrum, gatedSynth);
      const l = clamp(Math.max(inputLevelL, internalPeak), 0, 1);
      const r = clamp(Math.max(inputLevelR, internalPeak * 0.96), 0, 1);
      return { left: l, right: r, peak: Math.max(l, r) };
    }

    function getInputLevel() {
      return getInputLevels().peak;
    }

    function getSlotPhase(slotIdx) {
      const s = slots[clamp(slotIdx, 0, slots.length - 1)];
      if (s.state === 'empty' || s.state === 'stopped' || s.state === 'armed') {
        s.phase = 0;
        return 0;
      }
      if (s.state === 'recording') {
        let cycleSec;
        if (config.timingMode === 'freeform') {
          cycleSec = config.masterDurationSec ? Math.max(0.25, config.masterDurationSec) : 4.0;
        } else {
          const targetBars = Math.max(1, s.bars || config.defaultBars || 4);
          cycleSec = Math.max(0.5, targetBars * 4 * (60 / getTempo()));
        }
        const elapsedSec = Math.max(0, (nowMs() - s.recStartMs) / 1000);
        s.phase = (elapsedSec % cycleSec) / cycleSec;
        return s.phase;
      }
      const durSec = s.lengthSamples > 0
        ? Math.max(0.05, s.lengthSamples / (s.sampleRate || DEFAULT_SR))
        : Math.max(0.5, (s.bars || 4) * 4 * (60 / getTempo()));
      let elapsedSec;
      if (ctx && s.sourceNode) {
        elapsedSec = Math.max(0, ctx.currentTime - s.playStartCtxTime);
      } else {
        elapsedSec = Math.max(0, (nowMs() - s.playStartMs) / 1000);
      }
      const p = (s.playOffsetPhase + (elapsedSec * s.speed) / durSec) % 1;
      s.phase = p < 0 ? p + 1 : p;
      return s.phase;
    }

    function getSlotPeaks(slotIdx) {
      const s = slots[clamp(slotIdx, 0, slots.length - 1)];
      return s.peaks.slice();
    }

    function getInputTelemetry() {
      const lv = getInputLevels();
      return {
        globalInput: config.globalInput,
        activeSourceLabel: config.activeSourceLabel,
        activeCaptureSource: config.activeCaptureSource,
        busGates: Object.assign({}, config.busGates),
        monitor: config.monitor,
        inputStatus: config.inputStatus,
        inputError: config.inputError,
        inputDeviceId: config.inputDeviceId,
        availableInputs: config.availableInputs.slice(),
        level: lv.peak,
        left: lv.left,
        right: lv.right,
      };
    }

    function serializeSlot(s) {
      return {
        slot: s.slot,
        name: s.name,
        state: s.state,
        bars: s.bars,
        multiplier: s.multiplier || 1,
        phase: Number(getSlotPhase(s.slot).toFixed(4)),
        level: Number(s.level.toFixed(3)),
        muted: s.muted,
        solo: s.solo,
        speed: s.speed,
        reverse: s.reverse,
        fx: Object.assign({}, s.fx || defaultTrackFx()),
        fx_bypass: !!s.fx_bypass,
        assignedSource: s.assignedSource,
        sourceBadge: s.sourceBadge || (s.assignedSource === 'follow' ? '' : sourceToBadge(s.assignedSource)),
        inputSource: s.assignedSource === 'follow' ? null : s.assignedSource,
        effectiveInput: effectiveInputSource(s.slot),
        layers: s.layers,
        has_audio: s.has_audio,
        can_undo: s.undoStack.length > 0,
        durationSec: s.lengthSamples > 0 ? Number((s.lengthSamples / (s.sampleRate || DEFAULT_SR)).toFixed(4)) : 0,
      };
    }

    function getState() {
      return {
        timingMode: config.timingMode,
        metronome: config.metronome,
        masterDurationSec: config.masterDurationSec,
        impliedBpm: config.impliedBpm,
        globalInput: config.globalInput,
        activeSourceLabel: config.activeSourceLabel,
        activeCaptureSource: config.activeCaptureSource,
        busGates: Object.assign({}, config.busGates),
        monitor: config.monitor,
        cycleOrder: config.cycleOrder,
        defaultBars: config.defaultBars,
        quantize: config.quantize,
        tempo: getTempo(),
        selectedSlot: config.selectedSlot,
        slotOffset: config.slotOffset,
        slotCount: slots.length,
        fxMode: config.fxMode,
        masterFx: Object.assign({}, config.masterFx),
        masterFxBypass: !!config.masterFxBypass,
        inputStatus: config.inputStatus,
        inputError: config.inputError,
        inputDeviceId: config.inputDeviceId,
        availableInputs: config.availableInputs.slice(),
        hasWebAudio: config.hasWebAudio,
        lastDrumHit: config.lastDrumHit,
        armedSlot: getArmedSlot(),
        arrangeRecEnabled,
        arrangeRecActive,
        arrangeRecBusy,
        arrangeRecSec: getArrangeRecordState().durationSec,
        lastAutosaveAt,
        canUndoClearAll: lastActionWasClearAll && clearAllUndoStack.length > 0,
        slots: slots.map(serializeSlot),
      };
    }

    function syncFromExternalState(remoteLooper) {
      if (!remoteLooper || !Array.isArray(remoteLooper.slots)) return;
      let changed = false;
      if (remoteLooper.timing_mode && VALID_TIMING_MODES.includes(String(remoteLooper.timing_mode)) && remoteLooper.timing_mode !== config.timingMode) {
        setTimingMode(remoteLooper.timing_mode);
        changed = true;
      }
      if (typeof remoteLooper.default_bars === 'number' && remoteLooper.default_bars >= 1 && config.timingMode === 'grid' && remoteLooper.default_bars !== config.defaultBars) {
        config.defaultBars = clamp(remoteLooper.default_bars, 1, 16);
        changed = true;
      }
      if (typeof remoteLooper.slot_count === 'number' && remoteLooper.slot_count > slots.length) {
        const want = Math.min(MAX_SLOTS, Math.round(remoteLooper.slot_count));
        while (slots.length < want) {
          const rsNew = remoteLooper.slots[slots.length];
          const srcNew = rsNew && rsNew.input_source && VALID_SLOT_SOURCES.includes(rsNew.input_source) ? rsNew.input_source : 'input_1';
          slots.push(makeSlot(slots.length, srcNew));
          changed = true;
        }
      }
      if (typeof remoteLooper.slot_offset === 'number') {
        const nextOff = clamp(Math.round(remoteLooper.slot_offset), 0, Math.max(0, slots.length - 8));
        if (nextOff !== config.slotOffset) { config.slotOffset = nextOff; changed = true; }
      }
      if (typeof remoteLooper.selected_slot === 'number') {
        config.selectedSlot = clamp(remoteLooper.selected_slot, 0, slots.length - 1);
      }

      for (let i = 0; i < Math.min(slots.length, remoteLooper.slots.length); i++) {
        const rs = remoteLooper.slots[i];
        const ls = slots[i];
        if (!rs || !ls) continue;
        if (typeof rs.level === 'number' && Math.abs(rs.level - ls.level) > 0.025) {
          ls.level = clamp(rs.level, 0, 1);
          updateAllSlotGains();
          changed = true;
        }
        if (rs.state && rs.state !== ls.state) {
          if (rs.state === 'empty') {
            clear(i);
            changed = true;
          } else if (rs.state === 'armed') {
            arm(i);
            changed = true;
          } else if (rs.state === 'stopped') {
            doubleTap(i);
            changed = true;
          } else if (rs.state === 'muted') {
            setMuted(i, true);
            changed = true;
          } else if (rs.state === 'recording' && (ls.state === 'empty' || ls.state === 'armed')) {
            tap(i);
            changed = true;
          } else if (rs.state === 'playing' && (ls.state === 'recording' || ls.state === 'overdubbing' || ls.state === 'stopped' || ls.state === 'muted')) {
            tap(i);
            changed = true;
          } else if (rs.state === 'overdubbing' && ls.state === 'playing') {
            tap(i);
            changed = true;
          }
        }
      }
      if (changed) emit('state', getState());
    }

    function dispose() {
      disposed = true;
      stopMetronomeScheduler();
      stopRecWatchdog();
      if (fxModTimer !== null) {
        clearInterval(fxModTimer);
        fxModTimer = null;
      }
      Array.from(fallbackSynthVoices.keys()).forEach((vid) => noteOffSynth(vid));
      for (let i = 0; i < slots.length; i++) stopSlotSource(slots[i]);
      if (captureWorklet) {
        try { captureWorklet.port.postMessage({ type: 'active', value: false }); } catch (_) {}
        try { captureWorklet.disconnect(); } catch (_) {}
        captureWorklet = null;
        captureWorkletReady = false;
      }
      if (captureProc) {
        try { captureProc.disconnect(); } catch (_) {}
        captureProc.onaudioprocess = null;
        captureProc = null;
      }
      if (mediaStream) {
        try { mediaStream.getTracks().forEach((tr) => tr.stop()); } catch (_) {}
        mediaStream = null;
      }
      if (ctx && typeof ctx.close === 'function') {
        try { ctx.close(); } catch (_) {}
      }
      ctx = null;
      drumBus = null;
      synthBus = null;
      connectedDrumsRef = null;
      connectedSynthRef = null;
      listeners.clear();
    }

      if (typeof root.addEventListener === 'function') {
        const unlockAudio = () => wakeContext();
        try {
          root.addEventListener('pointerdown', unlockAudio, { passive: true });
          root.addEventListener('keydown', unlockAudio, { passive: true });
        } catch (_) {}
      }
      // Crash-safe IndexedDB auto-restore on launch (non-blocking; restores loops in stopped state)
      if (typeof indexedDB !== 'undefined') {
        try { restoreAutosave(); } catch (_) {}
      }
      return {
        SLOT_COUNT,
        PEAK_BINS,
        VALID_INPUTS,
        VALID_SLOT_SOURCES,
        VALID_CYCLES,
        VALID_QUANTIZE,
        VALID_TIMING_MODES,
        DRUM_KIT_PADS,
        TRACK_FX_SPECS,
        MASTER_FX_SPECS,
        LATE_TAP_GRACE,
        snapLayeredMultiplier,
        snapFirstLoopBars,
        getAudioContext,
      getDrumBus,
      getSynthBus,
      tap,
      doubleTap,
      arm,
      armForFirstHit,
      disarmAll,
      getArmedSlot,
      triggerArmedOnFirstHit,
      toggleRecord,
      setArrangeRecordEnabled,
      toggleArrangeRecord,
      stopArrangeRecord,
      getArrangeRecordState,
      clear,
      undo,
      setTimingMode,
      setMetronome,
      toggleMetronome,
      setLevel,
      setMuted,
      toggleMute,
      setSolo,
      toggleSolo,
      setSpeed,
      setReverse,
      toggleReverse,
      setSlotSource,
      setInputSource,
      setGlobalInput,
      setActiveInstrumentSource,
      applyLiveRigPreset,
      setMonitor,
      setCycleOrder,
      setBars,
      setQuantize,
      setTempo,
      setSelectedSlot,
      addTrack,
      pageRight,
      pageLeft,
      setSlotOffset,
      setFxMode,
      setTrackFx,
      toggleTrackFxBypass,
      resetTrackFx,
      setMasterFx,
      toggleMasterFxBypass,
      resetMasterFx,
      getTrackFx: (idx) => {
        const s = slots[clamp(idx != null ? idx : config.selectedSlot, 0, slots.length - 1)];
        return s ? { slot: s.slot, fx: Object.assign({}, s.fx), fx_bypass: !!s.fx_bypass } : null;
      },
      getMasterFx: () => ({ masterFx: Object.assign({}, config.masterFx), masterFxBypass: !!config.masterFxBypass }),
      stopAll,
      clearAll,
      playTestNote,
      playTestChord,
      triggerDrum,
      modulateDrum,
      releaseDrum,
      noteOnSynth,
      modulateSynth,
      noteOffSynth,
      panicSynth,
      enableLiveInput,
      listAudioInputs,
      setAudioInputDevice,
      getInputLevel,
      getInputLevels,
      getSlotPhase,
      getSlotPeaks,
      getSlotBuffer: (idx) => {
        const s = slots[clamp(idx != null ? idx : config.selectedSlot, 0, slots.length - 1)];
        return (s && s.audioBuffer) ? s.audioBuffer : null;
      },
      getState,
      writeAutosaveNow,
      restoreAutosave,
      clearAutosave,
      syncFromExternalState,
      on,
      off,
      dispose,
    };
  }

  HX.looperAudio = createLooperAudio();
})();
