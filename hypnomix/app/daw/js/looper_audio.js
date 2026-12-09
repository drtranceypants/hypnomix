/* HypnoMix Studio · Studio-Grade 8-Slot Hardware Loop Station Audio Engine (window.HX.looperAudio)
 * Boss RC-505 × TC Ditto ergonomics with:
 *   - Dedicated Per-Slot Zero-Bleed Audio/MIDI Routing Matrix:
 *     'drums' | 'synth' | 'input_1' | 'input_2' | 'stereo_1_2' | 'all'
 *     Exposes getAudioContext(), getDrumBus(), getSynthBus() so HX.mpeDrums & HX.mpeSynth
 *     route directly into capture & master monitor buses.
 *   - Per-Slot assignedSource ('follow' or locked), auto-stamping on empty record, & 1-click Live Rig Preset.
 *   - Grid Mode (DAW BPM + fixed bars + non-bleeding metronome) vs Freeform Mode
 *     (exact millisecond masterDurationSec set by 1st loop; subsequent loops snap to 1x/2x/3x...).
 *   - Seamless delegation to HX.mpeDrums (24-pad MPE Drum Kit) & HX.mpeSynth (20-patch MPE Synth)
 *     with clean-room built-in WebAudio & headless/Node VM fallbacks.
 * Strict CSP safe: pure WebAudio DSP & state engine without dynamic HTML or script evaluation.
 */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const SLOT_COUNT = 8;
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
    if (x > 0.96 || x < -0.96) return Math.tanh(x);
    return x;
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

  function applyLoopCrossfade(pcmL, pcmR, lengthSamples) {
    if (!pcmL || lengthSamples < 64) return;
    const fade = Math.min(128, Math.floor(lengthSamples / 16));
    for (let i = 0; i < fade; i++) {
      const g = i / fade;
      pcmL[i] *= g;
      pcmL[lengthSamples - 1 - i] *= g;
      if (pcmR) {
        pcmR[i] *= g;
        pcmR[lengthSamples - 1 - i] *= g;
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
    let captureSink = null;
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
    let connectedDrumsRef = null;
    let connectedSynthRef = null;
    const fallbackSynthVoices = new Map();
    let disposed = false;

    const slots = Array.from({ length: SLOT_COUNT }, (_, idx) => ({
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
      assignedSource: 'follow', // 'follow' | 'drums' | 'synth' | 'input_1' | 'input_2' | 'stereo_1_2' | 'all'
      stampedSource: null, // auto-stamped capture source when recorded under 'follow'
      sourceBadge: '', // e.g. 'DRUMS', 'BASS', 'LEAD', 'IN 1', 'IN 2', 'ST 1+2', 'ALL'
      inputSource: null, // mirror for backward compat (null when follow)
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
      playStartMs: 0,
      playStartCtxTime: 0,
      playOffsetPhase: 0,
      audioBuffer: null,
      revAudioBuffer: null,
      sourceNode: null,
      gainNode: null,
      lastTransitionMs: 0,
      lastTransitionFrom: 'empty',
    }));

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
        config.tempo = clamp(HX.S.session.tempo, 30, 300);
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
      const s = slots[clamp(slotIdx, 0, SLOT_COUNT - 1)];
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
      for (let i = 0; i < SLOT_COUNT; i++) {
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

    function ensureContext() {
      if (disposed) return null;
      if (ctx) {
        if (ctx.state === 'suspended' && typeof ctx.resume === 'function') {
          try { ctx.resume(); } catch (_) {}
        }
        connectExternalEngines();
        return ctx;
      }
      const AC = root.AudioContext || root.webkitAudioContext;
      if (typeof AC !== 'function') {
        config.hasWebAudio = false;
        return null;
      }
      try {
        ctx = new AC();
        config.hasWebAudio = true;
      } catch (_) {
        config.hasWebAudio = false;
        return null;
      }

      masterGain = ctx.createGain();
      masterGain.gain.value = 0.92;

      if (typeof ctx.createDynamicsCompressor === 'function') {
        masterLimiter = ctx.createDynamicsCompressor();
        masterLimiter.threshold.value = -2.0;
        masterLimiter.knee.value = 6.0;
        masterLimiter.ratio.value = 12.0;
        masterLimiter.attack.value = 0.002;
        masterLimiter.release.value = 0.08;
        masterGain.connect(masterLimiter);
        masterLimiter.connect(ctx.destination);
      } else {
        masterGain.connect(ctx.destination);
      }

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
      synthBus.gain.value = 0.88;
      synthMonitorGain = ctx.createGain();
      synthMonitorGain.gain.value = 0.92;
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

      // Per-slot playback gains -> masterGain (never loop back into captureBus!)
      for (let i = 0; i < SLOT_COUNT; i++) {
        const g = ctx.createGain();
        g.gain.value = slots[i].level;
        g.connect(masterGain);
        slots[i].gainNode = g;
      }

      if (typeof ctx.createScriptProcessor === 'function') {
        captureProc = ctx.createScriptProcessor(1024, 2, 2);
        captureSink = ctx.createGain();
        captureSink.gain.value = 0.0;
        captureProc.onaudioprocess = handleAudioProcess;
        captureBus.connect(captureProc);
        captureProc.connect(captureSink);
        captureSink.connect(ctx.destination);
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
    function updateInputRouting() {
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
          node.gain.setTargetAtTime(val, t, 0.005);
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

    /* ── Real-Time Capture & Seamless Overdubbing ── */
    function handleAudioProcess(ev) {
      if (disposed) return;
      const inBuf = ev.inputBuffer;
      const inL = inBuf.getChannelData(0);
      const inR = inBuf.numberOfChannels > 1 ? inBuf.getChannelData(1) : inL;
      const n = inL.length;

      let pkL = 0;
      let pkR = 0;
      for (let i = 0; i < n; i += 2) {
        const aL = Math.abs(inL[i]);
        const aR = Math.abs(inR[i]);
        if (aL > pkL) pkL = aL;
        if (aR > pkR) pkR = aR;
      }
      inputLevelL = Math.max(pkL, inputLevelL * 0.72);
      inputLevelR = Math.max(pkR, inputLevelR * 0.72);

      for (let si = 0; si < SLOT_COUNT; si++) {
        const s = slots[si];
        if (s.state === 'recording') {
          const copyL = new Float32Array(n);
          const copyR = new Float32Array(n);
          copyL.set(inL);
          copyR.set(inR);
          s.recChunksL.push(copyL);
          s.recChunksR.push(copyR);
          s.recSamples += n;

          const bin = Math.floor(getSlotPhase(si) * PEAK_BINS) % PEAK_BINS;
          s.peaks[bin] = Math.max(s.peaks[bin] * 0.6, clamp(Math.max(pkL, pkR) * 1.4, 0, 1));

          if (config.timingMode === 'grid') {
            const target = barsToSamples(s.bars);
            if (s.recSamples >= target) {
              finalizeRecording(si, true);
            }
          } else if (s.recSamples >= getSampleRate() * MAX_LOOP_SEC) {
            finalizeRecording(si, true);
          }
        } else if (s.state === 'overdubbing' && s.pcmL && s.lengthSamples > 0) {
          const len = s.lengthSamples;
          const phase = getSlotPhase(si);
          const baseIdx = Math.floor(phase * len) % len;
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

          const bin = Math.floor((s.reverse ? (1 - phase) : phase) * PEAK_BINS) % PEAK_BINS;
          s.peaks[bin] = clamp(Math.max(s.peaks[bin], Math.max(pkL, pkR) * 1.25), 0, 1);
        }
      }
    }

    /* ── Playback AudioBuffer & Source Node Management ── */
    function rebuildSlotBuffers(s) {
      if (!s.pcmL || s.lengthSamples <= 0) {
        s.audioBuffer = null;
        s.revAudioBuffer = null;
        s.peaks = new Array(PEAK_BINS).fill(0);
        return;
      }
      s.peaks = computePeaks(s.pcmL, s.pcmR, s.lengthSamples, PEAK_BINS);
      if (!ctx) return;
      const len = s.lengthSamples;
      const sr = s.sampleRate || getSampleRate();
      const buf = ctx.createBuffer(2, len, sr);
      buf.getChannelData(0).set(s.pcmL.subarray(0, len));
      buf.getChannelData(1).set((s.pcmR || s.pcmL).subarray(0, len));
      s.audioBuffer = buf;

      const rev = ctx.createBuffer(2, len, sr);
      const rL = rev.getChannelData(0);
      const rR = rev.getChannelData(1);
      const srcR = s.pcmR || s.pcmL;
      for (let i = 0; i < len; i++) {
        rL[i] = s.pcmL[len - 1 - i];
        rR[i] = srcR[len - 1 - i];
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
      for (let i = 0; i < SLOT_COUNT; i++) {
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
    function startRecording(slotIdx) {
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
      updateInputRouting();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function finalizeRecording(slotIdx, autoFromCycle) {
      const s = slots[slotIdx];
      const sr = getSampleRate();
      const captured = s.recSamples;
      let targetLen;
      let startPhase = 0;

      if (config.timingMode === 'freeform') {
        const elapsedSec = Math.max(0.05, (nowMs() - s.recStartMs) / 1000);
        const exactSec = captured > 0 ? Math.max(0.05, captured / sr) : elapsedSec;

        if (config.masterDurationSec === null) {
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
          const masterSec = Math.max(0.05, config.masterDurationSec);
          const masterSamples = config.masterLoopSamples > 0
            ? config.masterLoopSamples
            : Math.max(1024, Math.round(masterSec * sr));
          const mult = Math.max(1, Math.round(exactSec / masterSec));
          s.multiplier = mult;
          targetLen = Math.min(masterSamples * mult, sr * MAX_LOOP_SEC);
          const implied = config.impliedBpm || estimateImpliedBpm(masterSec);
          s.bars = clamp(Math.max(1, Math.round((targetLen / sr) / (4 * (60 / implied)))), 1, 16);
          const totalDurSec = targetLen / sr;
          const sinceOrigin = Math.max(0, (nowMs() - config.masterOriginMs) / 1000);
          startPhase = (sinceOrigin % totalDurSec) / totalDurSec;
        }
      } else {
        const bars = Math.max(1, s.bars || config.defaultBars || 4);
        s.bars = bars;
        s.multiplier = 1;
        targetLen = barsToSamples(bars);
        if (config.masterLoopSamples <= 0) {
          config.masterLoopSamples = targetLen;
          config.masterOriginMs = nowMs();
        }
      }

      let pcmL;
      let pcmR;
      if (captured > 0 && s.recChunksL.length > 0) {
        pcmL = new Float32Array(targetLen);
        pcmR = new Float32Array(targetLen);
        let offset = 0;
        for (let c = 0; c < s.recChunksL.length && offset < targetLen; c++) {
          const cL = s.recChunksL[c];
          const cR = s.recChunksR[c];
          const take = Math.min(cL.length, targetLen - offset);
          pcmL.set(cL.subarray(0, take), offset);
          pcmR.set(cR.subarray(0, take), offset);
          offset += take;
        }
        applyLoopCrossfade(pcmL, pcmR, targetLen);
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
      s.has_audio = true;
      s.layers = Math.max(1, s.layers);
      rebuildSlotBuffers(s);

      const nextState = (!autoFromCycle && config.cycleOrder === 'rec_overdub_play') ? 'overdubbing' : 'playing';
      if (nextState === 'overdubbing') {
        pushUndo(s);
        s.layers += 1;
      }
      s.state = nextState;
      startSlotPlayback(s, startPhase);
      updateInputRouting();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    /* ── Public One-Button Ditto / Boss Loop Cycle ── */
    function tap(slotIdx) {
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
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
        return finalizeRecording(idx, false);
      }

      if (s.state === 'playing') {
        pushUndo(s);
        s.state = 'overdubbing';
        s.layers += 1;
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
        updateInputRouting();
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
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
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
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
      const s = slots[idx];
      config.selectedSlot = idx;
      pushUndo(s);
      stopSlotSource(s);
      s.state = 'armed';
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function resetMasterIfAllEmpty() {
      if (!slots.some((sl) => sl.has_audio)) {
        config.masterLoopSamples = 0;
        config.masterDurationSec = null;
        config.impliedBpm = null;
      }
    }

    function clear(slotIdx) {
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
      const s = slots[idx];
      config.selectedSlot = idx;
      if (s.has_audio || s.state !== 'empty') {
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
      emit('clear', { slot: idx });
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function undo(slotIdx) {
      const idx = slotIdx === undefined || slotIdx === null
        ? config.selectedSlot
        : clamp(slotIdx, 0, SLOT_COUNT - 1);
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

      if (s.has_audio && config.timingMode === 'freeform' && config.masterDurationSec === null && s.lengthSamples > 0) {
        const baseSamples = Math.max(1024, Math.round(s.lengthSamples / Math.max(1, s.multiplier)));
        config.masterLoopSamples = baseSamples;
        config.masterDurationSec = Number((baseSamples / (s.sampleRate || DEFAULT_SR)).toFixed(4));
        config.impliedBpm = estimateImpliedBpm(config.masterDurationSec);
      } else {
        resetMasterIfAllEmpty();
      }

      if (s.has_audio && (s.state === 'playing' || s.state === 'overdubbing')) {
        s.state = 'playing';
        startSlotPlayback(s, curPhase);
      } else if (s.state === 'recording') {
        s.state = s.has_audio ? 'stopped' : 'empty';
      }

      updateAllSlotGains();
      updateInputRouting();
      emit('undo', { slot: idx });
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    /* ── Per-Slot & Global Source Routing Matrix Controls ── */
    function setSlotSource(slotIdx, src) {
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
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
      for (let i = 0; i < SLOT_COUNT; i++) {
        const s = slots[i];
        const src = presetSources[i];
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
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
      const s = slots[idx];
      s.level = clamp(level, 0, 1);
      updateAllSlotGains();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function setMuted(slotIdx, muted) {
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
      const s = slots[idx];
      s.muted = !!muted;
      if (s.has_audio) {
        if (s.muted && s.state === 'playing') s.state = 'muted';
        else if (!s.muted && s.state === 'muted') s.state = 'playing';
      }
      updateAllSlotGains();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function toggleMute(slotIdx) {
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
      return setMuted(idx, !slots[idx].muted);
    }

    function setSolo(slotIdx, solo) {
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
      const s = slots[idx];
      s.solo = !!solo;
      updateAllSlotGains();
      emit('slot', serializeSlot(s));
      emit('state', getState());
      return serializeSlot(s);
    }

    function toggleSolo(slotIdx) {
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
      return setSolo(idx, !slots[idx].solo);
    }

    function setSpeed(slotIdx, speed) {
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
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
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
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
      const idx = clamp(slotIdx, 0, SLOT_COUNT - 1);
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
        const s = slots[clamp(slotIdx, 0, SLOT_COUNT - 1)];
        s.bars = b;
      } else {
        for (let i = 0; i < SLOT_COUNT; i++) {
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
      config.selectedSlot = clamp(slotIdx, 0, SLOT_COUNT - 1);
      emit('state', getState());
      return config.selectedSlot;
    }

    function stopAll() {
      for (let i = 0; i < SLOT_COUNT; i++) {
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
      for (let i = 0; i < SLOT_COUNT; i++) {
        clear(i);
      }
      config.masterLoopSamples = 0;
      config.masterDurationSec = null;
      config.impliedBpm = null;
      emit('state', getState());
      return getState();
    }

    /* ── Synth Delegation (HX.mpeSynth) + Built-in Warm Polyphonic Fallback ── */
    function injectPeakForBus(busKind, vel) {
      for (let i = 0; i < SLOT_COUNT; i++) {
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

    function triggerDrum(drumId, velocity, mpe) {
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
      const s = slots[clamp(slotIdx, 0, SLOT_COUNT - 1)];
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
      const s = slots[clamp(slotIdx, 0, SLOT_COUNT - 1)];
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
        inputStatus: config.inputStatus,
        inputError: config.inputError,
        inputDeviceId: config.inputDeviceId,
        availableInputs: config.availableInputs.slice(),
        hasWebAudio: config.hasWebAudio,
        lastDrumHit: config.lastDrumHit,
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
      if (typeof remoteLooper.selected_slot === 'number') {
        config.selectedSlot = clamp(remoteLooper.selected_slot, 0, SLOT_COUNT - 1);
      }

      for (let i = 0; i < Math.min(SLOT_COUNT, remoteLooper.slots.length); i++) {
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
      Array.from(fallbackSynthVoices.keys()).forEach((vid) => noteOffSynth(vid));
      for (let i = 0; i < SLOT_COUNT; i++) stopSlotSource(slots[i]);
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

    return {
      SLOT_COUNT,
      PEAK_BINS,
      VALID_INPUTS,
      VALID_SLOT_SOURCES,
      VALID_CYCLES,
      VALID_QUANTIZE,
      VALID_TIMING_MODES,
      DRUM_KIT_PADS,
      getAudioContext,
      getDrumBus,
      getSynthBus,
      tap,
      doubleTap,
      arm,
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
      enableLiveInput,
      listAudioInputs,
      setAudioInputDevice,
      getInputLevel,
      getInputLevels,
      getSlotPhase,
      getSlotPeaks,
      getState,
      syncFromExternalState,
      on,
      off,
      dispose,
    };
  }

  HX.looperAudio = createLooperAudio();
})();
