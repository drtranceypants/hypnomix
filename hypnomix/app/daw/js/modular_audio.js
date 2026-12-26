/* HypnoMix · Clean-Room Modular Eurorack DSP Engine (window.HX.modularAudio)
 * 10 stock modules: seq, vco, lfo, adsr, vcf, drums, delay, reverb, mixer, crt.
 * Zero external dependencies; runs in browsers (Web Audio API) and headless Node.js VMs.
 * Strict CSP-safe implementation: pure JS state, Web Audio graph, and pub/sub events. */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const STORAGE_KEY = 'hx.modular.presets';
  const SERVER_DEVICE_KEY = 'hypnomix-modular-rack';
  const NUM_STEPS = 16;

  /* ── Helpers ── */
  function clamp(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return n < lo ? lo : n > hi ? hi : n;
  }

  function clone(obj) {
    if (obj === null || typeof obj !== 'object') return obj;
    return JSON.parse(JSON.stringify(obj));
  }

  function midiToHz(midi) {
    return 440 * Math.pow(2, (midi - 69) / 12);
  }

  /* Deterministic PRNG (Mulberry32) for clean-room reverb impulse responses */
  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a |= 0;
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  /* ── Musical Scales & Division Multipliers ── */
  const SCALES = {
    minor: [0, 2, 3, 5, 7, 8, 10],
    major: [0, 2, 4, 5, 7, 9, 11],
    dorian: [0, 2, 3, 5, 7, 9, 10],
    phrygian: [0, 1, 3, 5, 7, 8, 10],
    pent_minor: [0, 3, 5, 7, 10],
    chromatic: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
  };

  const SEQ_RATE_BEATS = {
    '1/16': 0.25,
    '1/8': 0.5,
    '1/4': 1.0,
    '1/8T': 1 / 3,
  };

  const LFO_DIV_BEATS = {
    '1/1': 4.0,
    '1/2': 2.0,
    '1/4': 1.0,
    '1/8': 0.5,
    '1/16': 0.25,
  };

  const DELAY_DIV_BEATS = {
    '1/8': 0.5,
    '1/8D': 0.75,
    '1/4': 1.0,
    '3/16': 0.75,
    '1/16': 0.25,
  };

  /* ── 10 Core Eurorack Module Specifications ── */
  const MODULES = [
    {
      id: 'seq',
      title: 'Step Sequencer',
      subtitle: '16-Step CV / Gate / Accent',
      hp: 20,
      finish: 'anodized-black',
      params: [
        { id: 'bpm', label: 'Tempo', type: 'float', min: 40, max: 220, step: 1, default: 124, unit: 'BPM' },
        { id: 'sync', label: 'DAW Sync', type: 'bool', default: false },
        { id: 'rate', label: 'Rate', type: 'enum', options: ['1/16', '1/8', '1/4', '1/8T'], default: '1/16' },
        { id: 'swing', label: 'Swing', type: 'float', min: 0, max: 0.6, step: 0.01, default: 0.08 },
        { id: 'gateLen', label: 'Gate Len', type: 'float', min: 0.1, max: 0.95, step: 0.01, default: 0.55 },
        { id: 'root', label: 'Root', type: 'int', min: 0, max: 11, step: 1, default: 0 },
        { id: 'scale', label: 'Scale', type: 'enum', options: ['minor', 'major', 'dorian', 'phrygian', 'pent_minor', 'chromatic'], default: 'minor' },
        /* transposes every step the sequencer plays, in whole octaves (played keys are not moved) */
        { id: 'octave', label: 'Octave', type: 'int', min: -2, max: 2, step: 1, default: 0, unit: 'oct' },
      ],
      jacks: [
        { id: 'clock_in', label: 'CLK IN', dir: 'in', type: 'gate' },
        { id: 'reset_in', label: 'RST IN', dir: 'in', type: 'gate' },
        { id: 'pitch_out', label: 'PITCH', dir: 'out', type: 'cv' },
        { id: 'gate_out', label: 'GATE', dir: 'out', type: 'gate' },
        { id: 'clock_out', label: 'CLK', dir: 'out', type: 'gate' },
        { id: 'accent_out', label: 'ACC', dir: 'out', type: 'cv' },
      ],
    },
    {
      id: 'vco',
      title: 'Unison VCO',
      subtitle: 'Super-Unison · Sub · Thru-Zero FM',
      hp: 16,
      finish: 'brushed-silver',
      params: [
        { id: 'wave', label: 'Wave', type: 'enum', options: ['sawtooth', 'square', 'triangle', 'sine'], default: 'sawtooth' },
        { id: 'unison', label: 'Unison', type: 'int', min: 1, max: 7, step: 1, default: 3 },
        { id: 'detune', label: 'Detune', type: 'float', min: 0, max: 60, step: 0.5, default: 14, unit: 'ct' },
        { id: 'coarse', label: 'Coarse', type: 'int', min: -24, max: 24, step: 1, default: 0, unit: 'st' },
        { id: 'fine', label: 'Fine', type: 'float', min: -50, max: 50, step: 0.5, default: 0, unit: 'ct' },
        { id: 'subLevel', label: 'Sub Level', type: 'float', min: 0, max: 1, step: 0.01, default: 0.35 },
        { id: 'subOct', label: 'Sub Oct', type: 'enum', options: [-1, -2], default: -1 },
        { id: 'fmDepth', label: 'FM Depth', type: 'float', min: 0, max: 1, step: 0.01, default: 0 },
        { id: 'pw', label: 'PW', type: 'float', min: 0.1, max: 0.9, step: 0.01, default: 0.5 },
      ],
      jacks: [
        { id: 'pitch_in', label: '1V/OCT', dir: 'in', type: 'cv' },
        { id: 'fm_in', label: 'FM IN', dir: 'in', type: 'audio' },
        { id: 'pwm_in', label: 'PWM', dir: 'in', type: 'cv' },
        { id: 'main_out', label: 'MAIN', dir: 'out', type: 'audio' },
        { id: 'sub_out', label: 'SUB', dir: 'out', type: 'audio' },
      ],
    },
    {
      id: 'lfo',
      title: 'Multi-Wave LFO',
      subtitle: 'Clock-Sync · S&H · Bipolar CV',
      hp: 10,
      finish: 'slate-steel',
      params: [
        { id: 'wave', label: 'Wave', type: 'enum', options: ['sine', 'triangle', 'sawtooth', 'square', 'sh'], default: 'sine' },
        { id: 'rate', label: 'Rate', type: 'float', min: 0.05, max: 20, step: 0.01, default: 1.4, unit: 'Hz' },
        { id: 'sync', label: 'Sync', type: 'bool', default: false },
        { id: 'syncDiv', label: 'Div', type: 'enum', options: ['1/1', '1/2', '1/4', '1/8', '1/16'], default: '1/4' },
        { id: 'depth', label: 'Depth', type: 'float', min: 0, max: 1, step: 0.01, default: 0.65 },
        { id: 'phase', label: 'Phase', type: 'float', min: 0, max: 360, step: 1, default: 0, unit: 'deg' },
      ],
      jacks: [
        { id: 'rate_in', label: 'RATE CV', dir: 'in', type: 'cv' },
        { id: 'reset_in', label: 'RST', dir: 'in', type: 'gate' },
        { id: 'uni_out', label: 'UNI', dir: 'out', type: 'cv' },
        { id: 'bi_out', label: 'BI', dir: 'out', type: 'cv' },
      ],
    },
    {
      id: 'adsr',
      title: 'ADSR Envelope',
      subtitle: 'Snappy Analog Contour',
      hp: 12,
      finish: 'anodized-black',
      params: [
        { id: 'attack', label: 'Attack', type: 'float', min: 0.002, max: 2.5, step: 0.002, default: 0.012, unit: 's' },
        { id: 'decay', label: 'Decay', type: 'float', min: 0.01, max: 3.0, step: 0.005, default: 0.24, unit: 's' },
        { id: 'sustain', label: 'Sustain', type: 'float', min: 0, max: 1, step: 0.01, default: 0.35 },
        { id: 'release', label: 'Release', type: 'float', min: 0.01, max: 4.0, step: 0.005, default: 0.28, unit: 's' },
        { id: 'curve', label: 'Curve', type: 'float', min: 0, max: 1, step: 0.01, default: 0.5 },
      ],
      jacks: [
        { id: 'gate_in', label: 'GATE', dir: 'in', type: 'gate' },
        { id: 'retrig_in', label: 'RETRIG', dir: 'in', type: 'gate' },
        { id: 'env_out', label: 'ENV', dir: 'out', type: 'cv' },
        { id: 'inv_out', label: 'INV', dir: 'out', type: 'cv' },
      ],
    },
    {
      id: 'vcf',
      title: '24/12dB VCF',
      subtitle: 'Dual-Slope Ladder & Drive',
      hp: 14,
      finish: 'brushed-silver',
      params: [
        { id: 'slope', label: 'Slope', type: 'enum', options: ['24dB', '12dB'], default: '24dB' },
        { id: 'mode', label: 'Mode', type: 'enum', options: ['LP', 'HP', 'BP'], default: 'LP' },
        { id: 'cutoff', label: 'Cutoff', type: 'float', min: 40, max: 18000, step: 1, default: 1400, unit: 'Hz' },
        { id: 'res', label: 'Resonance', type: 'float', min: 0, max: 1, step: 0.01, default: 0.42 },
        { id: 'drive', label: 'Drive', type: 'float', min: 0, max: 1, step: 0.01, default: 0.25 },
        { id: 'cvAmt', label: 'CV Amt', type: 'float', min: -1, max: 1, step: 0.01, default: 0.55 },
        { id: 'keytrack', label: 'Keytrack', type: 'float', min: 0, max: 1, step: 0.01, default: 0.35 },
      ],
      jacks: [
        { id: 'audio_in', label: 'IN', dir: 'in', type: 'audio' },
        { id: 'cutoff_in', label: 'CUT CV', dir: 'in', type: 'cv' },
        { id: 'res_in', label: 'RES CV', dir: 'in', type: 'cv' },
        { id: 'audio_out', label: 'OUT', dir: 'out', type: 'audio' },
      ],
    },
    {
      id: 'drums',
      title: 'Analog Drums',
      subtitle: 'Kick · Snare · Metallic Hat',
      hp: 16,
      finish: 'midnight-panel',
      params: [
        { id: 'kickTune', label: 'Kick Tune', type: 'float', min: 35, max: 95, step: 0.5, default: 52, unit: 'Hz' },
        { id: 'kickDecay', label: 'Kick Decay', type: 'float', min: 0.08, max: 0.8, step: 0.01, default: 0.34, unit: 's' },
        { id: 'kickDrive', label: 'Kick Drive', type: 'float', min: 0, max: 1, step: 0.01, default: 0.28 },
        { id: 'snareTone', label: 'Snare Tone', type: 'float', min: 120, max: 320, step: 1, default: 195, unit: 'Hz' },
        { id: 'snareSnap', label: 'Snare Snap', type: 'float', min: 0, max: 1, step: 0.01, default: 0.65 },
        { id: 'hatTone', label: 'Hat Tone', type: 'float', min: 4000, max: 12000, step: 50, default: 7600, unit: 'Hz' },
        { id: 'hatDecay', label: 'Hat Decay', type: 'float', min: 0.03, max: 0.5, step: 0.005, default: 0.09, unit: 's' },
        { id: 'level', label: 'Level', type: 'float', min: 0, max: 1, step: 0.01, default: 0.85 },
      ],
      jacks: [
        { id: 'kick_in', label: 'KICK', dir: 'in', type: 'gate' },
        { id: 'snare_in', label: 'SNARE', dir: 'in', type: 'gate' },
        { id: 'hat_in', label: 'HAT', dir: 'in', type: 'gate' },
        { id: 'accent_in', label: 'ACC', dir: 'in', type: 'cv' },
        { id: 'mix_out', label: 'MIX', dir: 'out', type: 'audio' },
        { id: 'kick_out', label: 'KICK OUT', dir: 'out', type: 'audio' },
      ],
    },
    {
      id: 'delay',
      title: 'Tape Delay',
      subtitle: 'Stereo Ping-Pong · Wow/Flutter',
      hp: 14,
      finish: 'slate-steel',
      params: [
        { id: 'time', label: 'Time', type: 'float', min: 0.04, max: 1.2, step: 0.005, default: 0.36, unit: 's' },
        { id: 'sync', label: 'Sync', type: 'bool', default: true },
        { id: 'syncDiv', label: 'Div', type: 'enum', options: ['1/8', '1/8D', '1/4', '3/16', '1/16'], default: '1/8D' },
        { id: 'feedback', label: 'Feedback', type: 'float', min: 0, max: 0.92, step: 0.01, default: 0.45 },
        { id: 'wow', label: 'Wow', type: 'float', min: 0, max: 1, step: 0.01, default: 0.18 },
        { id: 'damp', label: 'Damp', type: 'float', min: 800, max: 16000, step: 50, default: 5200, unit: 'Hz' },
        { id: 'mix', label: 'Mix', type: 'float', min: 0, max: 1, step: 0.01, default: 0.28 },
        /* on: each side's repeats feed the other side (echoes bounce left-right); off: a plain stereo delay */
        { id: 'pingPong', label: 'Ping-Pong', type: 'bool', default: true },
      ],
      jacks: [
        { id: 'in_l', label: 'IN L', dir: 'in', type: 'audio' },
        { id: 'in_r', label: 'IN R', dir: 'in', type: 'audio' },
        { id: 'time_in', label: 'TIME CV', dir: 'in', type: 'cv' },
        { id: 'fb_in', label: 'FB CV', dir: 'in', type: 'cv' },
        { id: 'out_l', label: 'OUT L', dir: 'out', type: 'audio' },
        { id: 'out_r', label: 'OUT R', dir: 'out', type: 'audio' },
      ],
    },
    {
      id: 'reverb',
      title: 'Chamber Reverb',
      subtitle: 'Algorithmic Stereo IR',
      hp: 14,
      finish: 'anodized-black',
      params: [
        { id: 'size', label: 'Size', type: 'float', min: 0.2, max: 4.5, step: 0.05, default: 1.8, unit: 's' },
        { id: 'predelay', label: 'Pre-Delay', type: 'float', min: 0, max: 0.12, step: 0.002, default: 0.018, unit: 's' },
        { id: 'damp', label: 'Damp', type: 'float', min: 1200, max: 16000, step: 50, default: 6400, unit: 'Hz' },
        { id: 'mod', label: 'Mod', type: 'float', min: 0, max: 1, step: 0.01, default: 0.25 },
        { id: 'mix', label: 'Mix', type: 'float', min: 0, max: 1, step: 0.01, default: 0.26 },
        /* how long the tail takes to fall 60 dB (RT60). Size is the room: how far apart its first echoes are. */
        { id: 'decay', label: 'Decay', type: 'float', min: 0.2, max: 12, step: 0.05, default: 1.5, unit: 's' },
      ],
      jacks: [
        { id: 'in_l', label: 'IN L', dir: 'in', type: 'audio' },
        { id: 'in_r', label: 'IN R', dir: 'in', type: 'audio' },
        { id: 'mix_in', label: 'MIX CV', dir: 'in', type: 'cv' },
        { id: 'out_l', label: 'OUT L', dir: 'out', type: 'audio' },
        { id: 'out_r', label: 'OUT R', dir: 'out', type: 'audio' },
      ],
    },
    {
      id: 'mixer',
      title: '4-Ch Mixer',
      subtitle: 'Stereo Sum · VCA · Analog Drive',
      hp: 14,
      finish: 'brushed-silver',
      params: [
        { id: 'ch1', label: 'Ch 1', type: 'float', min: 0, max: 1, step: 0.01, default: 0.85 },
        { id: 'ch2', label: 'Ch 2', type: 'float', min: 0, max: 1, step: 0.01, default: 0.72 },
        { id: 'ch3', label: 'Ch 3', type: 'float', min: 0, max: 1, step: 0.01, default: 0.65 },
        { id: 'ch4', label: 'Ch 4', type: 'float', min: 0, max: 1, step: 0.01, default: 0.55 },
        { id: 'pan1', label: 'Pan 1', type: 'float', min: -1, max: 1, step: 0.01, default: 0 },
        { id: 'pan2', label: 'Pan 2', type: 'float', min: -1, max: 1, step: 0.01, default: -0.18 },
        { id: 'pan3', label: 'Pan 3', type: 'float', min: -1, max: 1, step: 0.01, default: 0.18 },
        { id: 'pan4', label: 'Pan 4', type: 'float', min: -1, max: 1, step: 0.01, default: 0 },
        { id: 'mute1', label: 'Mute 1', type: 'bool', default: false },
        { id: 'mute2', label: 'Mute 2', type: 'bool', default: false },
        { id: 'mute3', label: 'Mute 3', type: 'bool', default: false },
        { id: 'mute4', label: 'Mute 4', type: 'bool', default: false },
        { id: 'drive', label: 'Drive', type: 'float', min: 0, max: 1, step: 0.01, default: 0.12 },
        { id: 'master', label: 'Master', type: 'float', min: 0, max: 1, step: 0.01, default: 0.85 },
      ],
      jacks: [
        { id: 'in1', label: 'IN 1', dir: 'in', type: 'audio' },
        { id: 'in2', label: 'IN 2', dir: 'in', type: 'audio' },
        { id: 'in3', label: 'IN 3', dir: 'in', type: 'audio' },
        { id: 'in4', label: 'IN 4', dir: 'in', type: 'audio' },
        { id: 'cv1', label: 'CV 1', dir: 'in', type: 'cv' },
        { id: 'cv2', label: 'CV 2', dir: 'in', type: 'cv' },
        { id: 'cv3', label: 'CV 3', dir: 'in', type: 'cv' },
        { id: 'cv4', label: 'CV 4', dir: 'in', type: 'cv' },
        { id: 'out_l', label: 'OUT L', dir: 'out', type: 'audio' },
        { id: 'out_r', label: 'OUT R', dir: 'out', type: 'audio' },
      ],
    },
    {
      id: 'crt',
      title: 'P31 CRT Monitor',
      subtitle: 'Phosphor Scope · FFT · Limiter',
      hp: 20,
      finish: 'midnight-panel',
      params: [
        { id: 'mode', label: 'Mode', type: 'enum', options: ['split', 'scope', 'fft', 'vu'], default: 'split' },
        { id: 'gain', label: 'Gain', type: 'float', min: 0.2, max: 2.0, step: 0.01, default: 1.0 },
        { id: 'persistence', label: 'Persist', type: 'float', min: 0.1, max: 0.95, step: 0.01, default: 0.65 },
        { id: 'trigger', label: 'Trigger', type: 'bool', default: true },
        { id: 'mute', label: 'Mute', type: 'bool', default: false },
      ],
      jacks: [
        { id: 'in_l', label: 'IN L', dir: 'in', type: 'audio' },
        { id: 'in_r', label: 'IN R', dir: 'in', type: 'audio' },
        { id: 'trig_in', label: 'TRIG', dir: 'in', type: 'gate' },
      ],
    },
  ];

  /* Fast lookup tables for module specs, params, and jacks */
  const MODULE_MAP = Object.create(null);
  const PARAM_MAP = Object.create(null);
  const JACK_MAP = Object.create(null);

  MODULES.forEach((mod) => {
    MODULE_MAP[mod.id] = mod;
    PARAM_MAP[mod.id] = Object.create(null);
    mod.params.forEach((p) => {
      PARAM_MAP[mod.id][p.id] = p;
    });
    mod.jacks.forEach((j) => {
      JACK_MAP[mod.id + '.' + j.id] = {
        addr: mod.id + '.' + j.id,
        modId: mod.id,
        jackId: j.id,
        dir: j.dir,
        type: j.type,
        label: j.label,
      };
    });
  });

  function defaultModuleParams() {
    const out = Object.create(null);
    MODULES.forEach((mod) => {
      out[mod.id] = Object.create(null);
      mod.params.forEach((p) => {
        out[mod.id][p.id] = p.default;
      });
    });
    return out;
  }

  function makeSteps(tuples) {
    const out = [];
    for (let i = 0; i < NUM_STEPS; i++) {
      const t = tuples[i % tuples.length] || [48, true, false, false];
      out.push({
        note: Math.round(clamp(t[0], 36, 84)),
        gate: Boolean(t[1]),
        accent: Boolean(t[2]),
        slide: Boolean(t[3]),
      });
    }
    return out;
  }

  /* ── 5 Rich Musical Built-In Presets ── */
  const PRESETS = [
    {
      id: 'hypnotic-acid-lead',
      name: 'Hypnotic Acid Lead',
      description: '303-inspired resonant acid sequence with accent filter sweeps, sub reinforcement, and tape echo.',
      builtin: true,
      modules: Object.assign(defaultModuleParams(), {
        seq: { bpm: 132, sync: false, rate: '1/16', swing: 0.1, gateLen: 0.48, root: 9, scale: 'phrygian' },
        vco: { wave: 'sawtooth', unison: 2, detune: 8, coarse: -12, fine: 0, subLevel: 0.45, subOct: -1, fmDepth: 0.05, pw: 0.5 },
        lfo: { wave: 'sine', rate: 0.35, sync: true, syncDiv: '1/1', depth: 0.4, phase: 0 },
        adsr: { attack: 0.004, decay: 0.19, sustain: 0.12, release: 0.14, curve: 0.65 },
        vcf: { slope: '24dB', mode: 'LP', cutoff: 520, res: 0.72, drive: 0.52, cvAmt: 0.78, keytrack: 0.45 },
        drums: { kickTune: 50, kickDecay: 0.36, kickDrive: 0.35, snareTone: 190, snareSnap: 0.6, hatTone: 8200, hatDecay: 0.07, level: 0.75 },
        delay: { time: 0.34, sync: true, syncDiv: '1/8D', feedback: 0.46, wow: 0.15, damp: 4200, mix: 0.3 },
        reverb: { size: 1.4, predelay: 0.012, damp: 5200, mod: 0.2, mix: 0.18 },
        mixer: { ch1: 0.88, ch2: 0.55, ch3: 0.62, ch4: 0.0, pan1: 0, pan2: -0.1, pan3: 0, pan4: 0, mute1: false, mute2: false, mute3: false, mute4: true, drive: 0.22, master: 0.86 },
        crt: { mode: 'split', gain: 1.1, persistence: 0.72, trigger: true, mute: false },
      }),
      steps: makeSteps([
        [45, true, true, false], [45, true, false, true], [57, true, false, false], [45, false, false, false],
        [46, true, true, false], [45, true, false, false], [52, true, false, true], [57, true, true, false],
        [45, true, false, false], [48, true, false, true], [45, false, false, false], [55, true, false, false],
        [45, true, true, true], [57, true, false, false], [52, true, false, false], [48, true, false, false],
      ]),
      cables: [
        { id: 'c_acid_1', from: 'seq.pitch_out', to: 'vco.pitch_in', type: 'cv' },
        { id: 'c_acid_2', from: 'seq.gate_out', to: 'adsr.gate_in', type: 'gate' },
        { id: 'c_acid_3', from: 'seq.accent_out', to: 'vcf.cutoff_in', type: 'cv' },
        { id: 'c_acid_4', from: 'adsr.env_out', to: 'vcf.cutoff_in', type: 'cv' },
        { id: 'c_acid_5', from: 'adsr.env_out', to: 'mixer.cv1', type: 'cv' },
        { id: 'c_acid_6', from: 'lfo.uni_out', to: 'vco.pwm_in', type: 'cv' },
        { id: 'c_acid_7', from: 'vco.main_out', to: 'vcf.audio_in', type: 'audio' },
        { id: 'c_acid_8', from: 'vco.sub_out', to: 'mixer.in2', type: 'audio' },
        { id: 'c_acid_9', from: 'vcf.audio_out', to: 'mixer.in1', type: 'audio' },
        { id: 'c_acid_10', from: 'seq.clock_out', to: 'drums.kick_in', type: 'gate' },
        { id: 'c_acid_11', from: 'drums.mix_out', to: 'mixer.in3', type: 'audio' },
        { id: 'c_acid_12', from: 'mixer.out_l', to: 'delay.in_l', type: 'audio' },
        { id: 'c_acid_13', from: 'mixer.out_r', to: 'delay.in_r', type: 'audio' },
        { id: 'c_acid_14', from: 'delay.out_l', to: 'reverb.in_l', type: 'audio' },
        { id: 'c_acid_15', from: 'delay.out_r', to: 'reverb.in_r', type: 'audio' },
        { id: 'c_acid_16', from: 'reverb.out_l', to: 'crt.in_l', type: 'audio' },
        { id: 'c_acid_17', from: 'reverb.out_r', to: 'crt.in_r', type: 'audio' },
      ],
    },
    {
      id: 'berlin-school-pulse',
      name: 'Berlin School Pulse',
      description: 'Hypnotic 16th-note motorik arpeggio with slow filter LFO sweep, dotted-eighth tape delay, and wide chamber.',
      builtin: true,
      modules: Object.assign(defaultModuleParams(), {
        seq: { bpm: 116, sync: false, rate: '1/16', swing: 0.04, gateLen: 0.62, root: 2, scale: 'dorian' },
        vco: { wave: 'square', unison: 4, detune: 18, coarse: 0, fine: 0, subLevel: 0.3, subOct: -1, fmDepth: 0.08, pw: 0.36 },
        lfo: { wave: 'triangle', rate: 0.18, sync: true, syncDiv: '1/1', depth: 0.72, phase: 45 },
        adsr: { attack: 0.008, decay: 0.32, sustain: 0.25, release: 0.42, curve: 0.45 },
        vcf: { slope: '24dB', mode: 'LP', cutoff: 1150, res: 0.44, drive: 0.18, cvAmt: 0.62, keytrack: 0.55 },
        drums: { kickTune: 54, kickDecay: 0.28, kickDrive: 0.15, snareTone: 210, snareSnap: 0.5, hatTone: 9000, hatDecay: 0.06, level: 0.6 },
        delay: { time: 0.388, sync: true, syncDiv: '1/8D', feedback: 0.62, wow: 0.24, damp: 4800, mix: 0.44 },
        reverb: { size: 2.8, predelay: 0.028, damp: 5800, mod: 0.38, mix: 0.34 },
        mixer: { ch1: 0.82, ch2: 0.58, ch3: 0.4, ch4: 0.0, pan1: -0.08, pan2: 0.08, pan3: 0, pan4: 0, mute1: false, mute2: false, mute3: true, mute4: true, drive: 0.08, master: 0.85 },
        crt: { mode: 'split', gain: 1.0, persistence: 0.7, trigger: true, mute: false },
      }),
      steps: makeSteps([
        [50, true, true, false], [57, true, false, false], [62, true, false, false], [60, true, false, false],
        [50, true, false, false], [57, true, true, false], [64, true, false, false], [62, true, false, false],
        [53, true, true, false], [57, true, false, false], [65, true, false, false], [62, true, false, false],
        [55, true, false, false], [59, true, true, false], [67, true, false, false], [62, true, false, true],
      ]),
      cables: [
        { id: 'c_ber_1', from: 'seq.pitch_out', to: 'vco.pitch_in', type: 'cv' },
        { id: 'c_ber_2', from: 'seq.gate_out', to: 'adsr.gate_in', type: 'gate' },
        { id: 'c_ber_3', from: 'seq.clock_out', to: 'lfo.reset_in', type: 'gate' },
        { id: 'c_ber_4', from: 'lfo.bi_out', to: 'vcf.cutoff_in', type: 'cv' },
        { id: 'c_ber_5', from: 'adsr.env_out', to: 'vcf.cutoff_in', type: 'cv' },
        { id: 'c_ber_6', from: 'adsr.env_out', to: 'mixer.cv1', type: 'cv' },
        { id: 'c_ber_7', from: 'vco.main_out', to: 'vcf.audio_in', type: 'audio' },
        { id: 'c_ber_8', from: 'vco.sub_out', to: 'mixer.in2', type: 'audio' },
        { id: 'c_ber_9', from: 'vcf.audio_out', to: 'mixer.in1', type: 'audio' },
        { id: 'c_ber_10', from: 'mixer.out_l', to: 'delay.in_l', type: 'audio' },
        { id: 'c_ber_11', from: 'mixer.out_r', to: 'delay.in_r', type: 'audio' },
        { id: 'c_ber_12', from: 'delay.out_l', to: 'reverb.in_l', type: 'audio' },
        { id: 'c_ber_13', from: 'delay.out_r', to: 'reverb.in_r', type: 'audio' },
        { id: 'c_ber_14', from: 'reverb.out_l', to: 'crt.in_l', type: 'audio' },
        { id: 'c_ber_15', from: 'reverb.out_r', to: 'crt.in_r', type: 'audio' },
      ],
    },
    {
      id: 'analog-electro-kit',
      name: 'Analog Electro Kit',
      description: 'Electro groove driven by the 3-voice analog drum synth, sub-bass pulse, and tight chamber ambience.',
      builtin: true,
      modules: Object.assign(defaultModuleParams(), {
        seq: { bpm: 128, sync: false, rate: '1/16', swing: 0.16, gateLen: 0.42, root: 4, scale: 'pent_minor' },
        vco: { wave: 'sawtooth', unison: 2, detune: 10, coarse: -12, fine: 0, subLevel: 0.72, subOct: -1, fmDepth: 0.12, pw: 0.5 },
        lfo: { wave: 'square', rate: 4.2, sync: true, syncDiv: '1/8', depth: 0.55, phase: 0 },
        adsr: { attack: 0.003, decay: 0.16, sustain: 0.08, release: 0.12, curve: 0.7 },
        vcf: { slope: '12dB', mode: 'LP', cutoff: 760, res: 0.48, drive: 0.34, cvAmt: 0.6, keytrack: 0.3 },
        drums: { kickTune: 47, kickDecay: 0.42, kickDrive: 0.42, snareTone: 185, snareSnap: 0.78, hatTone: 8400, hatDecay: 0.08, level: 0.92 },
        delay: { time: 0.234, sync: true, syncDiv: '1/16', feedback: 0.3, wow: 0.08, damp: 6800, mix: 0.18 },
        reverb: { size: 0.85, predelay: 0.01, damp: 7200, mod: 0.15, mix: 0.16 },
        mixer: { ch1: 0.68, ch2: 0.75, ch3: 0.92, ch4: 0.6, pan1: 0, pan2: 0, pan3: 0, pan4: 0, mute1: false, mute2: false, mute3: false, mute4: false, drive: 0.25, master: 0.88 },
        crt: { mode: 'vu', gain: 1.05, persistence: 0.6, trigger: true, mute: false },
      }),
      steps: makeSteps([
        [40, true, true, false], [40, false, false, false], [47, true, false, false], [40, true, false, false],
        [43, true, true, false], [40, false, false, false], [40, true, false, true], [52, true, false, false],
        [40, true, true, false], [45, true, false, false], [40, false, false, false], [47, true, true, false],
        [40, true, false, false], [43, true, false, true], [50, true, false, false], [47, true, true, false],
      ]),
      cables: [
        { id: 'c_el_1', from: 'seq.pitch_out', to: 'vco.pitch_in', type: 'cv' },
        { id: 'c_el_2', from: 'seq.gate_out', to: 'adsr.gate_in', type: 'gate' },
        { id: 'c_el_3', from: 'seq.clock_out', to: 'drums.kick_in', type: 'gate' },
        { id: 'c_el_4', from: 'seq.gate_out', to: 'drums.snare_in', type: 'gate' },
        { id: 'c_el_5', from: 'lfo.uni_out', to: 'drums.hat_in', type: 'gate' },
        { id: 'c_el_6', from: 'seq.accent_out', to: 'drums.accent_in', type: 'cv' },
        { id: 'c_el_7', from: 'vco.main_out', to: 'vcf.audio_in', type: 'audio' },
        { id: 'c_el_8', from: 'vcf.audio_out', to: 'mixer.in1', type: 'audio' },
        { id: 'c_el_9', from: 'adsr.env_out', to: 'mixer.cv1', type: 'cv' },
        { id: 'c_el_10', from: 'drums.kick_out', to: 'mixer.in2', type: 'audio' },
        { id: 'c_el_11', from: 'drums.mix_out', to: 'mixer.in3', type: 'audio' },
        { id: 'c_el_12', from: 'vco.sub_out', to: 'mixer.in4', type: 'audio' },
        { id: 'c_el_13', from: 'mixer.out_l', to: 'reverb.in_l', type: 'audio' },
        { id: 'c_el_14', from: 'mixer.out_r', to: 'reverb.in_r', type: 'audio' },
        { id: 'c_el_15', from: 'reverb.out_l', to: 'crt.in_l', type: 'audio' },
        { id: 'c_el_16', from: 'reverb.out_r', to: 'crt.in_r', type: 'audio' },
      ],
    },
    {
      id: 'fm-cosmic-drone',
      name: 'FM Cosmic Drone',
      description: 'Slowly shifting FM partials sculpted by resonant bandpass filtering, tape wow, and cavernous chamber reverb.',
      builtin: true,
      modules: Object.assign(defaultModuleParams(), {
        seq: { bpm: 84, sync: false, rate: '1/4', swing: 0, gateLen: 0.92, root: 7, scale: 'minor' },
        vco: { wave: 'triangle', unison: 6, detune: 34, coarse: -5, fine: 7, subLevel: 0.65, subOct: -2, fmDepth: 0.58, pw: 0.5 },
        lfo: { wave: 'sine', rate: 0.14, sync: false, syncDiv: '1/1', depth: 0.85, phase: 90 },
        adsr: { attack: 1.15, decay: 1.8, sustain: 0.82, release: 2.6, curve: 0.35 },
        vcf: { slope: '24dB', mode: 'BP', cutoff: 920, res: 0.64, drive: 0.32, cvAmt: 0.72, keytrack: 0.2 },
        drums: { kickTune: 45, kickDecay: 0.4, kickDrive: 0.1, snareTone: 180, snareSnap: 0.3, hatTone: 6500, hatDecay: 0.12, level: 0.4 },
        delay: { time: 0.68, sync: false, syncDiv: '1/4', feedback: 0.72, wow: 0.62, damp: 3100, mix: 0.52 },
        reverb: { size: 4.1, predelay: 0.055, damp: 4400, mod: 0.65, mix: 0.64 },
        mixer: { ch1: 0.78, ch2: 0.64, ch3: 0.0, ch4: 0.0, pan1: -0.22, pan2: 0.22, pan3: 0, pan4: 0, mute1: false, mute2: false, mute3: true, mute4: true, drive: 0.18, master: 0.8 },
        crt: { mode: 'fft', gain: 1.2, persistence: 0.85, trigger: false, mute: false },
      }),
      steps: makeSteps([
        [43, true, false, true], [43, true, false, true], [50, true, false, true], [50, true, false, true],
        [46, true, true, true], [46, true, false, true], [55, true, false, true], [55, true, false, true],
        [48, true, false, true], [48, true, false, true], [43, true, false, true], [43, true, false, true],
        [51, true, true, true], [51, true, false, true], [50, true, false, true], [43, true, false, true],
      ]),
      cables: [
        { id: 'c_cos_1', from: 'seq.pitch_out', to: 'vco.pitch_in', type: 'cv' },
        { id: 'c_cos_2', from: 'seq.gate_out', to: 'adsr.gate_in', type: 'gate' },
        { id: 'c_cos_3', from: 'lfo.bi_out', to: 'vco.fm_in', type: 'audio' },
        { id: 'c_cos_4', from: 'lfo.uni_out', to: 'vcf.cutoff_in', type: 'cv' },
        { id: 'c_cos_5', from: 'adsr.env_out', to: 'vcf.res_in', type: 'cv' },
        { id: 'c_cos_6', from: 'vco.main_out', to: 'vcf.audio_in', type: 'audio' },
        { id: 'c_cos_7', from: 'vco.sub_out', to: 'mixer.in2', type: 'audio' },
        { id: 'c_cos_8', from: 'vcf.audio_out', to: 'mixer.in1', type: 'audio' },
        { id: 'c_cos_9', from: 'mixer.out_l', to: 'delay.in_l', type: 'audio' },
        { id: 'c_cos_10', from: 'mixer.out_r', to: 'delay.in_r', type: 'audio' },
        { id: 'c_cos_11', from: 'delay.out_l', to: 'reverb.in_l', type: 'audio' },
        { id: 'c_cos_12', from: 'delay.out_r', to: 'reverb.in_r', type: 'audio' },
        { id: 'c_cos_13', from: 'reverb.out_l', to: 'crt.in_l', type: 'audio' },
        { id: 'c_cos_14', from: 'reverb.out_r', to: 'crt.in_r', type: 'audio' },
      ],
    },
    {
      id: 'deep-dub-chord',
      name: 'Deep Dub Chord',
      description: 'Sparse dub techno stabs washed through tape-modulated ping-pong delay and dark chamber reflections.',
      builtin: true,
      modules: Object.assign(defaultModuleParams(), {
        seq: { bpm: 118, sync: false, rate: '1/8', swing: 0.14, gateLen: 0.3, root: 5, scale: 'minor' },
        vco: { wave: 'sawtooth', unison: 5, detune: 26, coarse: 0, fine: -4, subLevel: 0.4, subOct: -1, fmDepth: 0.04, pw: 0.5 },
        lfo: { wave: 'sine', rate: 0.25, sync: true, syncDiv: '1/2', depth: 0.5, phase: 0 },
        adsr: { attack: 0.006, decay: 0.22, sustain: 0.05, release: 0.38, curve: 0.6 },
        vcf: { slope: '12dB', mode: 'LP', cutoff: 640, res: 0.38, drive: 0.28, cvAmt: 0.85, keytrack: 0.4 },
        drums: { kickTune: 48, kickDecay: 0.35, kickDrive: 0.2, snareTone: 170, snareSnap: 0.4, hatTone: 6800, hatDecay: 0.07, level: 0.72 },
        delay: { time: 0.381, sync: true, syncDiv: '3/16', feedback: 0.74, wow: 0.35, damp: 2600, mix: 0.58 },
        reverb: { size: 3.1, predelay: 0.032, damp: 3600, mod: 0.42, mix: 0.48 },
        mixer: { ch1: 0.82, ch2: 0.45, ch3: 0.58, ch4: 0.0, pan1: -0.14, pan2: 0.14, pan3: 0, pan4: 0, mute1: false, mute2: false, mute3: false, mute4: true, drive: 0.14, master: 0.84 },
        crt: { mode: 'scope', gain: 1.0, persistence: 0.78, trigger: true, mute: false },
      }),
      steps: makeSteps([
        [53, true, true, false], [53, false, false, false], [56, true, false, false], [53, false, false, false],
        [53, false, false, false], [60, true, false, false], [53, false, false, false], [58, true, false, false],
        [53, true, true, false], [53, false, false, false], [53, false, false, false], [61, true, false, false],
        [53, false, false, false], [56, true, false, false], [53, false, false, false], [51, true, false, false],
      ]),
      cables: [
        { id: 'c_dub_1', from: 'seq.pitch_out', to: 'vco.pitch_in', type: 'cv' },
        { id: 'c_dub_2', from: 'seq.gate_out', to: 'adsr.gate_in', type: 'gate' },
        { id: 'c_dub_3', from: 'adsr.env_out', to: 'vcf.cutoff_in', type: 'cv' },
        { id: 'c_dub_4', from: 'adsr.env_out', to: 'mixer.cv1', type: 'cv' },
        { id: 'c_dub_5', from: 'lfo.bi_out', to: 'delay.time_in', type: 'cv' },
        { id: 'c_dub_6', from: 'lfo.uni_out', to: 'reverb.mix_in', type: 'cv' },
        { id: 'c_dub_7', from: 'vco.main_out', to: 'vcf.audio_in', type: 'audio' },
        { id: 'c_dub_8', from: 'vco.sub_out', to: 'mixer.in2', type: 'audio' },
        { id: 'c_dub_9', from: 'vcf.audio_out', to: 'mixer.in1', type: 'audio' },
        { id: 'c_dub_10', from: 'seq.clock_out', to: 'drums.kick_in', type: 'gate' },
        { id: 'c_dub_11', from: 'drums.kick_out', to: 'mixer.in3', type: 'audio' },
        { id: 'c_dub_12', from: 'mixer.out_l', to: 'delay.in_l', type: 'audio' },
        { id: 'c_dub_13', from: 'mixer.out_r', to: 'delay.in_r', type: 'audio' },
        { id: 'c_dub_14', from: 'delay.out_l', to: 'reverb.in_l', type: 'audio' },
        { id: 'c_dub_15', from: 'delay.out_r', to: 'reverb.in_r', type: 'audio' },
        { id: 'c_dub_16', from: 'reverb.out_l', to: 'crt.in_l', type: 'audio' },
        { id: 'c_dub_17', from: 'reverb.out_r', to: 'crt.in_r', type: 'audio' },
      ],
    },
  ];

  /* ── Engine State ── */
  const state = {
    version: 1,
    presetId: PRESETS[0].id,
    modules: defaultModuleParams(),
    steps: makeSteps(PRESETS[0].steps.map((s) => [s.note, s.gate, s.accent, s.slide])),
    cables: clone(PRESETS[0].cables),
  };

  let userPresets = [];
  let initialized = false;
  let hxWired = false;
  let running = false;
  let playing = false;
  let currentStep = 0;
  let lastMidiNote = 60;
  let midiActive = false;
  const heldNotes = [];

  /* Software telemetry / envelope / LFO state */
  let envVal = 0;
  let adsrStage = 'idle';
  let envStageStartMs = 0;
  let envStartLevel = 0;
  let lfoVal = 0;
  let lfoPhaseRad = 0;
  let shHeld = 0;
  let shLastCycle = -1;
  let lastTickMs = 0;
  let seqTimer = null;
  let telemetryTimer = null;
  const gateTimers = new Set();
  let cableSeq = 1;

  function clearGateTimers() {
    gateTimers.forEach((id) => {
      try { clearTimeout(id); } catch (_) {}
    });
    gateTimers.clear();
  }

  const signalLevels = Object.create(null);
  const drumLevels = { kick: 0, snare: 0, hat: 0 };

  const scopeIdle = new Float32Array(128);
  const fftIdle = new Uint8Array(64);
  let scopeLive = null;
  let scopeLiveR = null;
  let fftLive = null;
  const _IS_LITTLE_ENDIAN = (function () {
    const b = new ArrayBuffer(2);
    new DataView(b).setInt16(0, 1, true);
    return new Int16Array(b)[0] === 1;
  })();
  const _fastTel = {
    running: false,
    playing: false,
    step: 0,
    bpm: 120,
    lastMidiNote: -1,
    midiActive: false,
    scope: scopeIdle,
    fft: fftIdle,
    vuL: 0,
    vuR: 0,
    peakL: 0,
    peakR: 0,
    envVal: 0,
    lfoVal: 0,
    signalLevels,
    adsrStage: 'idle',
  };
  const _fastSig = { running: false, playing: false, signalLevels };

  /* ── Pub/Sub ── */
  const listeners = Object.create(null);
  function on(ev, fn) {
    if (typeof fn !== 'function') return function () {};
    (listeners[ev] = listeners[ev] || []).push(fn);
    return function () { off(ev, fn); };
  }
  function off(ev, fn) {
    if (!listeners[ev]) return;
    listeners[ev] = listeners[ev].filter((f) => f !== fn);
  }
  function emit(ev, data) {
    const list = listeners[ev] ? listeners[ev].slice() : [];
    for (let i = 0; i < list.length; i++) {
      try { list[i](data); } catch (_) {}
    }
  }

  function nowMs() {
    if (typeof performance !== 'undefined' && typeof performance.now === 'function') {
      return performance.now();
    }
    return Date.now();
  }

  function getEffectiveBpm() {
    if (state.modules.seq.sync && HX.S && HX.S.session && Number.isFinite(Number(HX.S.session.tempo))) {
      return clamp((HX.grid && HX.grid.playedTempo ? HX.grid.playedTempo() : HX.S.session.tempo), 40, 220);
    }
    return clamp(state.modules.seq.bpm, 40, 220);
  }

  function coerceParamValue(spec, value) {
    if (!spec) return value;
    if (spec.type === 'bool') return Boolean(value);
    if (spec.type === 'enum') {
      const opts = spec.options || [];
      if (opts.indexOf(value) >= 0) return value;
      const num = Number(value);
      if (Number.isFinite(num) && opts.indexOf(num) >= 0) return num;
      const str = String(value);
      const match = opts.find((o) => String(o) === str);
      return match !== undefined ? match : spec.default;
    }
    if (spec.type === 'int') {
      return Math.round(clamp(value, spec.min, spec.max));
    }
    return clamp(value, spec.min, spec.max);
  }

  /* ── Connection Validation ── */
  function parseJack(addr) {
    if (typeof addr !== 'string') return null;
    return JACK_MAP[addr] || null;
  }

  function normalizePair(addrA, addrB) {
    const a = parseJack(addrA);
    const b = parseJack(addrB);
    if (!a || !b) return null;
    if (a.modId === b.modId) return null; /* reject self-loops (same jack or same module) */
    if (a.dir === b.dir) return null; /* reject in->in and out->out */
    if (a.dir === 'out') return { from: a, to: b };
    return { from: b, to: a };
  }

  const DELAY_MODULES = { delay: true, reverb: true };

  function wouldCreateZeroDelayCycle(fromJack, toJack, cablesList) {
    if (!fromJack || !toJack) return false;
    const fromMod = fromJack.modId;
    const toMod = toJack.modId;
    if (fromMod === toMod) return true;
    /* Cycles that traverse delay or reverb have non-zero delay and are valid in WebAudio */
    if (DELAY_MODULES[fromMod] || DELAY_MODULES[toMod]) return false;

    const adj = Object.create(null);
    const list = Array.isArray(cablesList) ? cablesList : state.cables;
    for (let i = 0; i < list.length; i++) {
      const c = list[i];
      const src = parseJack(c && c.from);
      const dst = parseJack(c && c.to);
      if (!src || !dst) continue;
      if (DELAY_MODULES[src.modId] || DELAY_MODULES[dst.modId]) continue;
      if (!adj[src.modId]) adj[src.modId] = [];
      adj[src.modId].push(dst.modId);
    }

    const visited = new Set([toMod]);
    const queue = [toMod];
    while (queue.length > 0) {
      const cur = queue.shift();
      const nexts = adj[cur];
      if (!nexts) continue;
      for (let i = 0; i < nexts.length; i++) {
        const nxt = nexts[i];
        if (nxt === fromMod) return true;
        if (!visited.has(nxt)) {
          visited.add(nxt);
          queue.push(nxt);
        }
      }
    }
    return false;
  }

  function canConnect(addrA, addrB) {
    const pair = normalizePair(addrA, addrB);
    if (!pair) return false;
    return !wouldCreateZeroDelayCycle(pair.from, pair.to, state.cables);
  }

  /* ── Web Audio Graph State ── */
  let ctx = null;
  let nodes = null;

  function makeSaturationCurve(amount) {
    const n = 512;
    const curve = new Float32Array(n);
    const k = 1 + clamp(amount, 0, 1) * 14;
    const norm = Math.tanh(k) || 1;
    for (let i = 0; i < n; i++) {
      const x = (i * 2) / (n - 1) - 1;
      curve[i] = Math.tanh(k * x) / norm;
    }
    return curve;
  }

  /* The reverb's two times. Decay is how long the tail takes to fall 60 dB; the tail's envelope reaches that point
     REVERB_TAIL_SHAPE of the way through, so the impulse is Decay / 0.84 long. Size is the room: it spaces the first
     echoes (1.8 s is the room this module has always had). A patch saved before Decay existed had one knob for both,
     and its tail was 0.84 x Size long: reverbDecayForSize gives it that same tail back. The impulse is never longer
     than REVERB_MAX_IR_SEC (a longer one costs too much to run); a tail that is still sounding there is faded out. */
  const REVERB_TAIL_SHAPE = 0.84;
  const REVERB_MAX_IR_SEC = 6;
  const REVERB_REF_SIZE = 1.8;

  function reverbDecayForSize(sizeSec) {
    return Math.round(clamp(sizeSec, 0.2, 4.5) * REVERB_TAIL_SHAPE * 100) / 100;
  }

  function makeReverbIR(audioCtx, sizeSec, dampHz, modAmt, decaySec) {
    const sr = audioCtx.sampleRate || 48000;
    const size = clamp(sizeSec, 0.2, 4.5);
    const decay = Number.isFinite(Number(decaySec)) ? clamp(Number(decaySec), 0.2, 12) : size * REVERB_TAIL_SHAPE;
    const fullLen = Math.max(256, Math.round(sr * decay / REVERB_TAIL_SHAPE));
    const len = Math.min(sr * REVERB_MAX_IR_SEC, fullLen);
    const fadeLen = len < fullLen ? Math.floor(sr * 0.5) : 0;
    const buf = audioCtx.createBuffer(2, len, sr);
    const rnd = mulberry32(0x5a17c0de ^ Math.round(sizeSec * 1000) ^ Math.round(dampHz));
    const dampRatio = clamp((dampHz - 1200) / (16000 - 1200), 0, 1);
    const hfCoeff = 0.2 + 0.72 * dampRatio;
    const room = size / REVERB_REF_SIZE;
    const earlyEnd = sr * 0.045 * room;
    const tapEvery = [Math.max(8, Math.round(197 * room)), Math.max(9, Math.round(223 * room))];

    for (let ch = 0; ch < 2; ch++) {
      const data = buf.getChannelData(ch);
      const tap = tapEvery[ch];
      let lp = 0;
      for (let i = 0; i < len; i++) {
        const t = i / fullLen;
        let env = Math.pow(1 - t, 2.2) * Math.exp(-3.4 * t);
        if (fadeLen && i >= len - fadeLen) {
          const u = (len - i) / fadeLen;
          env *= u * u;
        }
        const earlyBoost = i < earlyEnd && (i % tap === 0) ? 1.35 : 1.0;
        const modWobble = 1 + modAmt * 0.12 * Math.sin(i * 0.004 + ch * 1.3);
        const raw = (rnd() * 2 - 1) * env * earlyBoost * modWobble;
        lp = lp + hfCoeff * (raw - lp);
        data[i] = lp * 0.45;
      }
    }
    return buf;
  }

  function createNoiseBuffer(audioCtx) {
    const sr = audioCtx.sampleRate || 48000;
    const len = sr;
    const buf = audioCtx.createBuffer(1, len, sr);
    const data = buf.getChannelData(0);
    const rnd = mulberry32(0xdeadbeef);
    for (let i = 0; i < len; i++) data[i] = rnd() * 2 - 1;
    return buf;
  }

  function rebuildVcoOscillators() {
    if (!ctx || !nodes) return;
    const v = state.modules.vco;
    const now = ctx.currentTime;
    nodes.vcoOscs.forEach((o) => {
      try { o.stop(); o.disconnect(); } catch (_) {}
    });
    nodes.vcoOscs = [];
    try { nodes.vcoFmGain.disconnect(); } catch (_) {}

    const count = Math.round(clamp(v.unison, 1, 7));
    const baseHz = clamp(midiToHz(lastMidiNote + v.coarse + v.fine / 100), 16, 16000);
    const gainPerVoice = 0.55 / Math.sqrt(count);
    nodes.vcoMainGain.gain.setTargetAtTime(gainPerVoice, now, 0.01);

    for (let i = 0; i < count; i++) {
      const osc = ctx.createOscillator();
      osc.type = v.wave;
      const spread = count === 1 ? 0 : ((i / (count - 1)) * 2 - 1) * v.detune;
      osc.frequency.setValueAtTime(baseHz, now);
      osc.detune.setValueAtTime(spread, now);
      osc.connect(nodes.vcoMainGain);
      nodes.vcoFmGain.connect(osc.frequency);
      osc.start(now);
      nodes.vcoOscs.push(osc);
    }

    if (nodes.vcoSubOsc) {
      const subMult = Number(v.subOct) === -2 ? 0.25 : 0.5;
      nodes.vcoSubOsc.frequency.setTargetAtTime(clamp(baseHz * subMult, 12, 8000), now, 0.01);
      nodes.vcoSubGain.gain.setTargetAtTime(clamp(v.subLevel, 0, 1) * 0.65, now, 0.01);
    }
  }

  function updateVcfGraph() {
    if (!ctx || !nodes) return;
    const f = state.modules.vcf;
    const now = ctx.currentTime;
    const typeMap = { LP: 'lowpass', HP: 'highpass', BP: 'bandpass' };
    const bType = typeMap[f.mode] || 'lowpass';
    const q = 0.7071 + clamp(f.res, 0, 1) * 14.0;
    const keyOffset = clamp(f.keytrack, 0, 1) * (midiToHz(lastMidiNote) - 261.63) * 0.5;
    const freq = clamp(f.cutoff + keyOffset, 40, 18000);

    nodes.vcf1.type = bType;
    nodes.vcf2.type = bType;
    nodes.vcf1.frequency.setTargetAtTime(freq, now, 0.015);
    nodes.vcf2.frequency.setTargetAtTime(freq, now, 0.015);
    nodes.vcf1.Q.setTargetAtTime(q, now, 0.015);
    nodes.vcf2.Q.setTargetAtTime(q, now, 0.015);
    nodes.vcfDrive.curve = makeSaturationCurve(f.drive);
    nodes.vcfCvGain.gain.setTargetAtTime(clamp(f.cvAmt, -1, 1) * 4800, now, 0.015);

    const is24 = f.slope === '24dB';
    nodes.vcf12OutGain.gain.setTargetAtTime(is24 ? 0 : 1, now, 0.01);
    nodes.vcf24OutGain.gain.setTargetAtTime(is24 ? 1 : 0, now, 0.01);
  }

  /* Ping-Pong on: each side's repeats feed the other side, so echoes bounce left-right. Off: each side feeds itself,
     a plain stereo delay. Either way the loop runs through a delay line, so there is never a zero-delay cycle. */
  function routeDelayFeedback(pingPong) {
    if (!nodes) return;
    const want = pingPong ? 'cross' : 'straight';
    if ((nodes.delayFbRoute || 'cross') === want) return;
    try { nodes.delayFbL.disconnect(); } catch (_) {}
    try { nodes.delayFbR.disconnect(); } catch (_) {}
    nodes.delayFbL.connect(pingPong ? nodes.delayR : nodes.delayL);
    nodes.delayFbR.connect(pingPong ? nodes.delayL : nodes.delayR);
    nodes.delayFbRoute = want;
  }

  function updateDelayGraph() {
    if (!ctx || !nodes) return;
    const d = state.modules.delay;
    const now = ctx.currentTime;
    routeDelayFeedback(d.pingPong !== false);
    const bpm = getEffectiveBpm();
    const divBeats = DELAY_DIV_BEATS[d.syncDiv] || 0.75;
    const t = d.sync ? clamp((60 / bpm) * divBeats, 0.04, 1.2) : clamp(d.time, 0.04, 1.2);
    nodes.delayL.delayTime.setTargetAtTime(t, now, 0.02);
    nodes.delayR.delayTime.setTargetAtTime(clamp(t * 0.985, 0.04, 1.2), now, 0.02);
    nodes.delayFbL.gain.setTargetAtTime(clamp(d.feedback, 0, 0.92), now, 0.02);
    nodes.delayFbR.gain.setTargetAtTime(clamp(d.feedback, 0, 0.92), now, 0.02);
    nodes.delayDampL.frequency.setTargetAtTime(clamp(d.damp, 800, 16000), now, 0.02);
    nodes.delayDampR.frequency.setTargetAtTime(clamp(d.damp, 800, 16000), now, 0.02);
    nodes.delayWowGain.gain.setTargetAtTime(clamp(d.wow, 0, 1) * 0.004, now, 0.03);
    const mix = clamp(d.mix, 0, 1);
    const dryGain = 1 - mix * 0.5;
    nodes.delayDryGain.gain.setTargetAtTime(dryGain, now, 0.02);
    nodes.delayDryGainR.gain.setTargetAtTime(dryGain, now, 0.02);
    nodes.delayWetGain.gain.setTargetAtTime(mix, now, 0.02);
    nodes.delayWetGainR.gain.setTargetAtTime(mix, now, 0.02);
  }

  /* Size, Decay, Damp and Mod each rebuild the whole impulse (up to 6 s x 2 channels of filtered noise, tens of
     milliseconds on an older Intel Mac). Dragging one of those knobs used to rebuild it on every pointer move, and the
     drag stuttered. While a pointer is held (or a wheel turned a moment ago) the rebuild now waits until the knob has
     rested REVERB_IR_DEBOUNCE_MS (trailing); letting go builds it at once. A call from code (a preset, a loaded patch,
     MIDI, the first build, the tests) still builds at once. The same settings are never built twice. */
  const REVERB_IR_DEBOUNCE_MS = 50;
  const REVERB_WHEEL_GESTURE_MS = 150;
  let reverbIrTimer = null;
  let reverbGestureHeld = false;
  let reverbWheelUntil = 0;
  const reverbIrStats = { builds: 0, deferred: 0, skipped: 0 };

  function reverbIrKey(r) {
    return [ctx && ctx.sampleRate, r.size, r.damp, r.mod, r.decay].join('|');
  }

  function buildReverbIRNow() {
    if (reverbIrTimer != null) { clearTimeout(reverbIrTimer); reverbIrTimer = null; }
    if (!ctx || !nodes || !nodes.reverbConvolver) return false;
    const r = state.modules.reverb;
    const key = reverbIrKey(r);
    if (nodes.reverbIrKey === key && nodes.reverbConvolver.buffer) { reverbIrStats.skipped++; return false; }
    try {
      nodes.reverbConvolver.buffer = makeReverbIR(ctx, r.size, r.damp, r.mod, r.decay);
      nodes.reverbIrKey = key;
      reverbIrStats.builds++;
      return true;
    } catch (_) {
      return false;
    }
  }

  function reverbGestureActive() {
    return reverbGestureHeld || nowMs() < reverbWheelUntil;
  }

  /* the first impulse of a graph is always built at once (a convolver with no buffer is silent) */
  function scheduleReverbIR(immediate) {
    const hasIR = !!(nodes && nodes.reverbConvolver && nodes.reverbConvolver.buffer);
    if (immediate || !hasIR || !reverbGestureActive() || typeof setTimeout !== 'function') {
      buildReverbIRNow();
      return;
    }
    if (reverbIrTimer != null) clearTimeout(reverbIrTimer);
    reverbIrStats.deferred++;
    reverbIrTimer = setTimeout(() => { reverbIrTimer = null; buildReverbIRNow(); }, REVERB_IR_DEBOUNCE_MS);
  }

  /* a pending rebuild (a knob let go) is built now */
  function flushReverbIR() {
    if (reverbIrTimer == null) return false;
    return buildReverbIRNow();
  }

  if (typeof document !== 'undefined' && document && typeof document.addEventListener === 'function') {
    const held = () => { reverbGestureHeld = true; };
    const released = () => { reverbGestureHeld = false; flushReverbIR(); };
    try {
      document.addEventListener('pointerdown', held, { capture: true, passive: true });
      document.addEventListener('pointerup', released, { capture: true, passive: true });
      document.addEventListener('pointercancel', released, { capture: true, passive: true });
      document.addEventListener('wheel', () => { reverbWheelUntil = nowMs() + REVERB_WHEEL_GESTURE_MS; }, { capture: true, passive: true });
    } catch (_) {}
  }
  if (typeof window !== 'undefined' && window && typeof window.addEventListener === 'function') {
    try { window.addEventListener('blur', () => { reverbGestureHeld = false; flushReverbIR(); }); } catch (_) {}
  }

  function updateReverbGraph(rebuildIR, immediate) {
    if (!ctx || !nodes) return;
    const r = state.modules.reverb;
    const now = ctx.currentTime;
    nodes.reverbPredelay.delayTime.setTargetAtTime(clamp(r.predelay, 0, 0.12), now, 0.02);
    nodes.reverbDamp.frequency.setTargetAtTime(clamp(r.damp, 1200, 16000), now, 0.02);
    const mix = clamp(r.mix, 0, 1);
    const dryGain = 1 - mix * 0.5;
    nodes.reverbDryGain.gain.setTargetAtTime(dryGain, now, 0.02);
    nodes.reverbDryGainR.gain.setTargetAtTime(dryGain, now, 0.02);
    nodes.reverbWetGain.gain.setTargetAtTime(mix, now, 0.02);
    if (rebuildIR) scheduleReverbIR(immediate);
  }

  function updateMixerGraph() {
    if (!ctx || !nodes) return;
    const m = state.modules.mixer;
    const now = ctx.currentTime;
    for (let i = 1; i <= 4; i++) {
      const chGain = m['mute' + i] ? 0 : clamp(m['ch' + i], 0, 1);
      nodes.mixerChGains[i - 1].gain.setTargetAtTime(chGain, now, 0.01);
      nodes.mixerPans[i - 1].pan.setTargetAtTime(clamp(m['pan' + i], -1, 1), now, 0.01);
    }
    nodes.mixerDrive.curve = makeSaturationCurve(m.drive);
    nodes.mixerMaster.gain.setTargetAtTime(clamp(m.master, 0, 1), now, 0.01);
  }

  function updateCrtGraph() {
    if (!ctx || !nodes) return;
    const c = state.modules.crt;
    const now = ctx.currentTime;
    nodes.crtGain.gain.setTargetAtTime(clamp(c.gain, 0.2, 2.0), now, 0.015);
    nodes.crtMute.gain.setTargetAtTime(c.mute ? 0 : 0.9, now, 0.015);
  }

  function updateLfoGraph() {
    if (!ctx || !nodes) return;
    const l = state.modules.lfo;
    const now = ctx.currentTime;
    const bpm = getEffectiveBpm();
    const beats = LFO_DIV_BEATS[l.syncDiv] || 1.0;
    const hz = l.sync ? clamp(bpm / 60 / beats, 0.05, 20) : clamp(l.rate, 0.05, 20);
    nodes.lfoOsc.type = l.wave === 'sh' ? 'square' : l.wave;
    nodes.lfoOsc.frequency.setTargetAtTime(hz, now, 0.02);
    nodes.lfoBiGain.gain.setTargetAtTime(clamp(l.depth, 0, 1), now, 0.02);
    nodes.lfoUniGain.gain.setTargetAtTime(clamp(l.depth, 0, 1) * 0.5, now, 0.02);
  }

  function rebuildCableConnections() {
    if (!ctx || !nodes) return;
    Object.keys(nodes.outJacks).forEach((k) => {
      try { nodes.outJacks[k].disconnect(); } catch (_) {}
    });
    for (let i = 0; i < state.cables.length; i++) {
      const c = state.cables[i];
      const src = nodes.outJacks[c.from];
      const dst = nodes.inJacks[c.to];
      if (src && dst) {
        try { src.connect(dst); } catch (_) {}
      }
    }
  }

  function buildAudioGraph(audioCtx) {
    const outJacks = Object.create(null);
    const inJacks = Object.create(null);

    /* VCO */
    const vcoMainGain = audioCtx.createGain();
    const vcoSubGain = audioCtx.createGain();
    const vcoSubOsc = audioCtx.createOscillator();
    vcoSubOsc.type = 'square';
    vcoSubOsc.connect(vcoSubGain);
    vcoSubOsc.start();
    const vcoFmGain = audioCtx.createGain();
    vcoFmGain.gain.value = clamp(state.modules.vco.fmDepth, 0, 1) * 400;
    const vcoPitchCv = audioCtx.createGain();
    const vcoPwmCv = audioCtx.createGain();

    outJacks['vco.main_out'] = vcoMainGain;
    outJacks['vco.sub_out'] = vcoSubGain;
    inJacks['vco.pitch_in'] = vcoPitchCv;
    inJacks['vco.fm_in'] = vcoFmGain;
    inJacks['vco.pwm_in'] = vcoPwmCv;

    /* LFO */
    const lfoOsc = audioCtx.createOscillator();
    const lfoBiGain = audioCtx.createGain();
    const lfoUniGain = audioCtx.createGain();
    const lfoOffset = audioCtx.createConstantSource();
    lfoOffset.offset.value = 0.5;
    const lfoUniSum = audioCtx.createGain();
    lfoOsc.connect(lfoBiGain);
    lfoOsc.connect(lfoUniGain);
    lfoUniGain.connect(lfoUniSum);
    lfoOffset.connect(lfoUniSum);
    lfoOsc.start();
    lfoOffset.start();
    const lfoRateCv = audioCtx.createGain();
    lfoRateCv.gain.value = 4;
    lfoRateCv.connect(lfoOsc.frequency);

    outJacks['lfo.bi_out'] = lfoBiGain;
    outJacks['lfo.uni_out'] = lfoUniSum;
    inJacks['lfo.rate_in'] = lfoRateCv;
    inJacks['lfo.reset_in'] = audioCtx.createGain();

    /* ADSR */
    const adsrSrc = audioCtx.createConstantSource();
    adsrSrc.offset.value = 0;
    adsrSrc.start();
    const adsrEnvTap = audioCtx.createGain();
    const adsrInv = audioCtx.createGain();
    adsrInv.gain.value = -1;
    adsrSrc.connect(adsrEnvTap);
    adsrSrc.connect(adsrInv);
    outJacks['adsr.env_out'] = adsrEnvTap;
    outJacks['adsr.inv_out'] = adsrInv;
    inJacks['adsr.gate_in'] = audioCtx.createGain();
    inJacks['adsr.retrig_in'] = audioCtx.createGain();

    /* SEQ virtual CV/gate taps */
    const seqPitch = audioCtx.createConstantSource();
    seqPitch.offset.value = 0;
    seqPitch.start();
    const seqGate = audioCtx.createGain();
    const seqClock = audioCtx.createGain();
    const seqAccent = audioCtx.createConstantSource();
    seqAccent.offset.value = 0;
    seqAccent.start();
    outJacks['seq.pitch_out'] = seqPitch;
    outJacks['seq.gate_out'] = seqGate;
    outJacks['seq.clock_out'] = seqClock;
    outJacks['seq.accent_out'] = seqAccent;
    inJacks['seq.clock_in'] = audioCtx.createGain();
    inJacks['seq.reset_in'] = audioCtx.createGain();

    /* VCF (24dB = 2 cascaded BiquadFilters, 12dB = 1 BiquadFilter + WaveShaper drive) */
    const vcfIn = audioCtx.createGain();
    const vcfDrive = audioCtx.createWaveShaper();
    vcfDrive.oversample = '2x';
    const vcf1 = audioCtx.createBiquadFilter();
    const vcf2 = audioCtx.createBiquadFilter();
    const vcf12OutGain = audioCtx.createGain();
    const vcf24OutGain = audioCtx.createGain();
    const vcfOut = audioCtx.createGain();
    const vcfCvGain = audioCtx.createGain();
    const vcfResCv = audioCtx.createGain();
    vcfResCv.gain.value = 8;

    vcfIn.connect(vcfDrive);
    vcfDrive.connect(vcf1);
    vcf1.connect(vcf12OutGain);
    vcf1.connect(vcf2);
    vcf2.connect(vcf24OutGain);
    vcf12OutGain.connect(vcfOut);
    vcf24OutGain.connect(vcfOut);
    vcfCvGain.connect(vcf1.frequency);
    vcfCvGain.connect(vcf2.frequency);
    vcfResCv.connect(vcf1.Q);
    vcfResCv.connect(vcf2.Q);

    inJacks['vcf.audio_in'] = vcfIn;
    inJacks['vcf.cutoff_in'] = vcfCvGain;
    inJacks['vcf.res_in'] = vcfResCv;
    outJacks['vcf.audio_out'] = vcfOut;

    /* Drums */
    const drumsMix = audioCtx.createGain();
    const drumsKickOut = audioCtx.createGain();
    const drumsKickTap = audioCtx.createGain();
    drumsKickOut.connect(drumsMix);
    drumsKickOut.connect(drumsKickTap);
    outJacks['drums.mix_out'] = drumsMix;
    outJacks['drums.kick_out'] = drumsKickTap;
    inJacks['drums.kick_in'] = audioCtx.createGain();
    inJacks['drums.snare_in'] = audioCtx.createGain();
    inJacks['drums.hat_in'] = audioCtx.createGain();
    inJacks['drums.accent_in'] = audioCtx.createGain();

    /* Ping-Pong Tape Delay */
    const delayInL = audioCtx.createGain();
    const delayInR = audioCtx.createGain();
    const delayDryGain = audioCtx.createGain();
    const delayDryGainR = audioCtx.createGain();
    const delayWetGain = audioCtx.createGain();
    const delayWetGainR = audioCtx.createGain();
    const delayL = audioCtx.createDelay(2.0);
    const delayR = audioCtx.createDelay(2.0);
    const delayFbL = audioCtx.createGain();
    const delayFbR = audioCtx.createGain();
    const delayDampL = audioCtx.createBiquadFilter();
    const delayDampR = audioCtx.createBiquadFilter();
    delayDampL.type = 'lowpass';
    delayDampR.type = 'lowpass';
    const delayWowOsc = audioCtx.createOscillator();
    delayWowOsc.frequency.value = 1.8;
    const delayWowGain = audioCtx.createGain();
    delayWowOsc.connect(delayWowGain);
    delayWowGain.connect(delayL.delayTime);
    delayWowGain.connect(delayR.delayTime);
    delayWowOsc.start();
    const delayOutL = audioCtx.createGain();
    const delayOutR = audioCtx.createGain();
    const delayTimeCv = audioCtx.createGain();
    delayTimeCv.gain.value = 0.08;
    delayTimeCv.connect(delayL.delayTime);
    delayTimeCv.connect(delayR.delayTime);
    const delayFbCv = audioCtx.createGain();
    delayFbCv.gain.value = 0.25;
    delayFbCv.connect(delayFbL.gain);
    delayFbCv.connect(delayFbR.gain);

    delayInL.connect(delayDryGain);
    delayDryGain.connect(delayOutL);
    delayInR.connect(delayDryGainR);
    delayDryGainR.connect(delayOutR);
    delayInL.connect(delayL);
    delayInR.connect(delayR);
    delayL.connect(delayDampL);
    delayR.connect(delayDampR);
    delayDampL.connect(delayWetGain);
    delayWetGain.connect(delayOutL);
    delayDampR.connect(delayWetGainR);
    delayWetGainR.connect(delayOutR);
    delayDampL.connect(delayFbL);
    delayDampR.connect(delayFbR);
    delayFbL.connect(delayR);
    delayFbR.connect(delayL);

    inJacks['delay.in_l'] = delayInL;
    inJacks['delay.in_r'] = delayInR;
    inJacks['delay.time_in'] = delayTimeCv;
    inJacks['delay.fb_in'] = delayFbCv;
    outJacks['delay.out_l'] = delayOutL;
    outJacks['delay.out_r'] = delayOutR;

    /* Chamber Reverb */
    const reverbInL = audioCtx.createGain();
    const reverbInR = audioCtx.createGain();
    const reverbDryGain = audioCtx.createGain();
    const reverbDryGainR = audioCtx.createGain();
    const reverbWetGain = audioCtx.createGain();
    const reverbPredelay = audioCtx.createDelay(0.25);
    const reverbConvolver = audioCtx.createConvolver();
    const reverbDamp = audioCtx.createBiquadFilter();
    reverbDamp.type = 'lowpass';
    const reverbSplitter = audioCtx.createChannelSplitter(2);
    const reverbOutL = audioCtx.createGain();
    const reverbOutR = audioCtx.createGain();
    const reverbMixCv = audioCtx.createGain();
    reverbMixCv.gain.value = 0.35;
    reverbMixCv.connect(reverbWetGain.gain);

    reverbInL.connect(reverbDryGain);
    reverbDryGain.connect(reverbOutL);
    reverbInR.connect(reverbDryGainR);
    reverbDryGainR.connect(reverbOutR);
    reverbInL.connect(reverbPredelay);
    reverbInR.connect(reverbPredelay);
    reverbPredelay.connect(reverbDamp);
    reverbDamp.connect(reverbConvolver);
    reverbConvolver.connect(reverbWetGain);
    reverbWetGain.connect(reverbSplitter);
    reverbSplitter.connect(reverbOutL, 0);
    reverbSplitter.connect(reverbOutR, 1);

    inJacks['reverb.in_l'] = reverbInL;
    inJacks['reverb.in_r'] = reverbInR;
    inJacks['reverb.mix_in'] = reverbMixCv;
    outJacks['reverb.out_l'] = reverbOutL;
    outJacks['reverb.out_r'] = reverbOutR;

    /* 4-Ch Mixer */
    const mixerChGains = [];
    const mixerPans = [];
    const mixerSum = audioCtx.createGain();
    const mixerDrive = audioCtx.createWaveShaper();
    mixerDrive.oversample = '2x';
    const mixerMaster = audioCtx.createGain();
    const mixerSplit = audioCtx.createChannelSplitter(2);
    const mixerOutL = audioCtx.createGain();
    const mixerOutR = audioCtx.createGain();
    for (let i = 0; i < 4; i++) {
      const cg = audioCtx.createGain();
      const pan = audioCtx.createStereoPanner();
      const cv = audioCtx.createGain();
      cv.gain.value = 0.85;
      cv.connect(cg.gain);
      cg.connect(pan);
      pan.connect(mixerSum);
      inJacks['mixer.in' + (i + 1)] = cg;
      inJacks['mixer.cv' + (i + 1)] = cv;
      mixerChGains.push(cg);
      mixerPans.push(pan);
    }
    mixerSum.connect(mixerDrive);
    mixerDrive.connect(mixerMaster);
    mixerMaster.connect(mixerSplit);
    mixerSplit.connect(mixerOutL, 0);
    mixerSplit.connect(mixerOutR, 1);
    outJacks['mixer.out_l'] = mixerOutL;
    outJacks['mixer.out_r'] = mixerOutR;

    /* CRT Monitor + Analysers + Safety Limiter */
    const crtInL = audioCtx.createGain();
    const crtInR = audioCtx.createGain();
    const crtGain = audioCtx.createGain();
    const crtMerger = audioCtx.createChannelMerger(2);
    const analyserL = audioCtx.createAnalyser();
    const analyserR = audioCtx.createAnalyser();
    analyserL.fftSize = 256;
    analyserR.fftSize = 256;
    const limiter = audioCtx.createDynamicsCompressor();
    limiter.threshold.value = -1.5;
    limiter.knee.value = 6;
    limiter.ratio.value = 20;
    limiter.attack.value = 0.002;
    limiter.release.value = 0.08;
    const crtMute = audioCtx.createGain();

    crtInL.connect(analyserL);
    crtInR.connect(analyserR);
    analyserL.connect(crtMerger, 0, 0);
    analyserR.connect(crtMerger, 0, 1);
    crtMerger.connect(crtGain);
    crtGain.connect(limiter);
    limiter.connect(crtMute);
    crtMute.connect(audioCtx.destination);

    inJacks['crt.in_l'] = crtInL;
    inJacks['crt.in_r'] = crtInR;
    inJacks['crt.trig_in'] = audioCtx.createGain();

    scopeLive = new Float32Array(analyserL.fftSize);
    scopeLiveR = new Float32Array(analyserR.fftSize);
    fftLive = new Uint8Array(analyserL.frequencyBinCount);

    return {
      outJacks,
      inJacks,
      vcoOscs: [],
      vcoMainGain,
      vcoSubGain,
      vcoSubOsc,
      vcoFmGain,
      lfoOsc,
      lfoBiGain,
      lfoUniGain,
      lfoOffset,
      adsrSrc,
      adsrInv,
      seqPitch,
      seqAccent,
      drumsMix,
      drumsKickOut,
      vcfDrive,
      vcf1,
      vcf2,
      vcf12OutGain,
      vcf24OutGain,
      vcfCvGain,
      delayL,
      delayR,
      delayFbL,
      delayFbR,
      delayDampL,
      delayDampR,
      delayWowOsc,
      delayWowGain,
      delayDryGain,
      delayDryGainR,
      delayWetGain,
      delayWetGainR,
      reverbPredelay,
      reverbConvolver,
      reverbDamp,
      reverbDryGain,
      reverbDryGainR,
      reverbWetGain,
      mixerChGains,
      mixerPans,
      mixerDrive,
      mixerMaster,
      crtGain,
      limiter,
      crtMute,
      analyserL,
      analyserR,
      noiseBuffer: createNoiseBuffer(audioCtx),
    };
  }

  /* ── ADSR & Note / Drum Triggers ── */
  function triggerAdsrGate(onGate, accent) {
    const a = state.modules.adsr;
    const now = nowMs();
    envStartLevel = envVal;
    envStageStartMs = now;
    if (onGate) {
      adsrStage = 'attack';
      if (ctx && nodes) {
        const t = ctx.currentTime;
        const peak = accent ? 1.0 : 0.82;
        const p = nodes.adsrSrc.offset;
        p.cancelScheduledValues(t);
        p.setValueAtTime(envVal, t);
        p.linearRampToValueAtTime(peak, t + Math.max(0.002, a.attack));
        p.exponentialRampToValueAtTime(Math.max(0.001, a.sustain * peak), t + Math.max(0.002, a.attack) + Math.max(0.01, a.decay));
      }
    } else {
      adsrStage = 'release';
      if (ctx && nodes) {
        const t = ctx.currentTime;
        const p = nodes.adsrSrc.offset;
        p.cancelScheduledValues(t);
        p.setValueAtTime(envVal, t);
        p.linearRampToValueAtTime(0, t + Math.max(0.01, a.release));
      }
    }
  }

  function applyVcoPitch(midiNote, slide) {
    lastMidiNote = Math.round(clamp(midiNote, 0, 127));
    if (!ctx || !nodes) return;
    const v = state.modules.vco;
    const now = ctx.currentTime;
    const tc = slide ? 0.065 : 0.004;
    const baseHz = clamp(midiToHz(lastMidiNote + v.coarse + v.fine / 100), 16, 16000);
    nodes.vcoOscs.forEach((o) => {
      o.frequency.setTargetAtTime(baseHz, now, tc);
    });
    if (nodes.vcoSubOsc) {
      const subMult = Number(v.subOct) === -2 ? 0.25 : 0.5;
      nodes.vcoSubOsc.frequency.setTargetAtTime(clamp(baseHz * subMult, 12, 8000), now, tc);
    }
    updateVcfGraph();
  }

  function noteOn(midiNote, velocity) {
    const note = Math.round(clamp(midiNote, 0, 127));
    const rawVel = velocity === undefined ? 0.85 : Number(velocity);
    const vel = rawVel > 1 ? clamp(rawVel / 127, 0, 1) : clamp(rawVel, 0, 1);
    const idx = heldNotes.indexOf(note);
    if (idx >= 0) heldNotes.splice(idx, 1);
    heldNotes.push(note);
    midiActive = true;
    applyVcoPitch(note, heldNotes.length > 1);
    triggerAdsrGate(true, vel >= 0.85);
    emit('midi', { note, velocity: vel, on: true });
    return { note, velocity: vel, active: true };
  }

  function noteOff(midiNote) {
    const note = Math.round(clamp(midiNote, 0, 127));
    const idx = heldNotes.indexOf(note);
    if (idx >= 0) heldNotes.splice(idx, 1);
    if (heldNotes.length > 0) {
      const prev = heldNotes[heldNotes.length - 1];
      applyVcoPitch(prev, true);
    } else {
      midiActive = false;
      triggerAdsrGate(false, false);
    }
    emit('midi', { note, on: false, active: midiActive });
    return { note, active: midiActive };
  }

  function triggerDrum(voice, accent) {
    const raw = String(voice || 'kick').toLowerCase();
    const vName = raw === 'hihat' || raw === 'hi-hat' ? 'hat' : raw;
    if (vName !== 'kick' && vName !== 'snare' && vName !== 'hat') return false;
    const acc = typeof accent === 'boolean' ? (accent ? 1.0 : 0.78) : clamp(accent === undefined ? 0.85 : accent, 0.1, 1.2);
    drumLevels[vName] = Math.min(1, acc);
    signalLevels['drums.' + (vName === 'kick' ? 'kick_out' : 'mix_out')] = Math.min(1, acc);
    signalLevels['drums.mix_out'] = Math.min(1, acc);

    if (ctx && nodes) {
      const d = state.modules.drums;
      const now = ctx.currentTime;
      const level = clamp(d.level, 0, 1) * acc;

      if (vName === 'kick') {
        const osc = ctx.createOscillator();
        osc.type = 'sine';
        const gain = ctx.createGain();
        const shaper = ctx.createWaveShaper();
        shaper.curve = makeSaturationCurve(d.kickDrive);
        const f0 = clamp(d.kickTune, 35, 95);
        const dec = clamp(d.kickDecay, 0.08, 0.8);
        osc.frequency.setValueAtTime(f0 * 3.6, now);
        osc.frequency.exponentialRampToValueAtTime(f0, now + 0.045);
        if (level > 0.0001) {
          gain.gain.setValueAtTime(0.0001, now);
          gain.gain.linearRampToValueAtTime(level, now + 0.003);
          gain.gain.exponentialRampToValueAtTime(0.0001, now + dec);
        } else {
          gain.gain.setValueAtTime(0, now);
          gain.gain.linearRampToValueAtTime(0, now + dec);
        }
        osc.connect(shaper);
        shaper.connect(gain);
        gain.connect(nodes.drumsKickOut);
        osc.start(now);
        osc.stop(now + dec + 0.02);
      } else if (vName === 'snare') {
        const toneA = ctx.createOscillator();
        const toneB = ctx.createOscillator();
        toneA.type = 'triangle';
        toneB.type = 'sine';
        const st = clamp(d.snareTone, 120, 320);
        toneA.frequency.setValueAtTime(st * 1.15, now);
        toneA.frequency.exponentialRampToValueAtTime(st, now + 0.05);
        toneB.frequency.setValueAtTime(st * 1.72, now);
        const bodyGain = ctx.createGain();
        const bodyLevel = level * 0.5;
        if (bodyLevel > 0.0001) {
          bodyGain.gain.setValueAtTime(bodyLevel, now);
          bodyGain.gain.exponentialRampToValueAtTime(0.0001, now + 0.14);
        } else {
          bodyGain.gain.setValueAtTime(0, now);
          bodyGain.gain.linearRampToValueAtTime(0, now + 0.14);
        }
        toneA.connect(bodyGain);
        toneB.connect(bodyGain);
        bodyGain.connect(nodes.outJacks['drums.mix_out']);
        toneA.start(now);
        toneB.start(now);
        toneA.stop(now + 0.16);
        toneB.stop(now + 0.16);

        const noise = ctx.createBufferSource();
        noise.buffer = nodes.noiseBuffer;
        const bp = ctx.createBiquadFilter();
        bp.type = 'bandpass';
        bp.frequency.setValueAtTime(1800 + clamp(d.snareSnap, 0, 1) * 1800, now);
        bp.Q.value = 1.2;
        const nGain = ctx.createGain();
        const noiseLevel = level * clamp(d.snareSnap, 0.05, 1) * 0.85;
        if (noiseLevel > 0.0001) {
          nGain.gain.setValueAtTime(noiseLevel, now);
          nGain.gain.exponentialRampToValueAtTime(0.0001, now + 0.18);
        } else {
          nGain.gain.setValueAtTime(0, now);
          nGain.gain.linearRampToValueAtTime(0, now + 0.18);
        }
        noise.connect(bp);
        bp.connect(nGain);
        nGain.connect(nodes.outJacks['drums.mix_out']);
        noise.start(now);
        noise.stop(now + 0.2);
      } else if (vName === 'hat') {
        const ratios = [205.3, 304.4, 369.6, 522.7, 540.0, 800.0];
        const scaleF = clamp(d.hatTone, 4000, 12000) / 8000;
        const dec = clamp(d.hatDecay, 0.03, 0.5);
        const hpf = ctx.createBiquadFilter();
        hpf.type = 'highpass';
        hpf.frequency.setValueAtTime(clamp(d.hatTone, 4000, 12000), now);
        const hGain = ctx.createGain();
        const hatLevel = level * 0.28;
        if (hatLevel > 0.0001) {
          hGain.gain.setValueAtTime(hatLevel, now);
          hGain.gain.exponentialRampToValueAtTime(0.0001, now + dec);
        } else {
          hGain.gain.setValueAtTime(0, now);
          hGain.gain.linearRampToValueAtTime(0, now + dec);
        }
        hpf.connect(hGain);
        hGain.connect(nodes.outJacks['drums.mix_out']);
        ratios.forEach((r) => {
          const osc = ctx.createOscillator();
          osc.type = 'square';
          osc.frequency.setValueAtTime(r * scaleF * 3.1, now);
          osc.connect(hpf);
          osc.start(now);
          osc.stop(now + dec + 0.02);
        });
      }
    }
    emit('drum', { voice: vName, accent: acc });
    return true;
  }

  /* ── Software Telemetry & Sequencer Stepper ── */
  function updateTelemetryPhysics() {
    const tNow = nowMs();
    if (!lastTickMs) lastTickMs = tNow;
    const dt = Math.min(0.1, Math.max(0.001, (tNow - lastTickMs) / 1000));
    lastTickMs = tNow;

    /* LFO software model */
    const l = state.modules.lfo;
    const bpm = getEffectiveBpm();
    const beats = LFO_DIV_BEATS[l.syncDiv] || 1.0;
    const hz = l.sync ? clamp(bpm / 60 / beats, 0.05, 20) : clamp(l.rate, 0.05, 20);
    lfoPhaseRad = (lfoPhaseRad + 2 * Math.PI * hz * dt) % (2 * Math.PI);
    const pNorm = ((lfoPhaseRad + (clamp(l.phase, 0, 360) * Math.PI) / 180) % (2 * Math.PI)) / (2 * Math.PI);
    let rawLfo = 0;
    if (l.wave === 'sine') rawLfo = Math.sin(pNorm * 2 * Math.PI);
    else if (l.wave === 'triangle') rawLfo = 1 - 4 * Math.abs(Math.round(pNorm - 0.25) - (pNorm - 0.25));
    else if (l.wave === 'sawtooth') rawLfo = 2 * pNorm - 1;
    else if (l.wave === 'square') rawLfo = pNorm < 0.5 ? 1 : -1;
    else {
      const cyc = Math.floor((tNow * hz) / 1000);
      if (cyc !== shLastCycle) {
        shLastCycle = cyc;
        shHeld = Math.sin(cyc * 12.9898) * 43758.5453;
        shHeld = (shHeld - Math.floor(shHeld)) * 2 - 1;
      }
      rawLfo = shHeld;
    }
    lfoVal = clamp(rawLfo * clamp(l.depth, 0, 1), -1, 1);

    /* ADSR software contour */
    const a = state.modules.adsr;
    const elapsed = Math.max(0, (tNow - envStageStartMs) / 1000);
    if (adsrStage === 'attack') {
      const dur = Math.max(0.002, a.attack);
      const frac = Math.min(1, elapsed / dur);
      envVal = envStartLevel + (1 - envStartLevel) * frac;
      if (frac >= 1) {
        adsrStage = 'decay';
        envStageStartMs = tNow;
        envStartLevel = 1;
      }
    } else if (adsrStage === 'decay') {
      const dur = Math.max(0.01, a.decay);
      const frac = Math.min(1, elapsed / dur);
      envVal = 1 - (1 - a.sustain) * frac;
      if (frac >= 1) {
        adsrStage = 'sustain';
        envVal = a.sustain;
      }
    } else if (adsrStage === 'sustain') {
      envVal = a.sustain;
    } else if (adsrStage === 'release') {
      const dur = Math.max(0.01, a.release);
      const frac = Math.min(1, elapsed / dur);
      envVal = envStartLevel * (1 - frac);
      if (frac >= 1) {
        adsrStage = 'idle';
        envVal = 0;
      }
    } else {
      envVal = 0;
    }

    /* Decay drum peak indicators */
    const dDecay = Math.exp(-dt * 9);
    drumLevels.kick *= dDecay;
    drumLevels.snare *= dDecay;
    drumLevels.hat *= dDecay;

    /* Per-jack / per-cable signal levels */
    const lfoUni = (lfoVal + 1) * 0.5;
    signalLevels['lfo.bi_out'] = Math.abs(lfoVal);
    signalLevels['lfo.uni_out'] = lfoUni;
    signalLevels['adsr.env_out'] = clamp(envVal, 0, 1);
    signalLevels['adsr.inv_out'] = clamp(1 - envVal, 0, 1);
    signalLevels['vco.main_out'] = running ? Math.max(0.15, envVal * 0.9) : (playing ? 0.65 : 0);
    signalLevels['vco.sub_out'] = running ? Math.max(0.12, envVal * 0.8) : (playing ? 0.55 : 0);
    signalLevels['vcf.audio_out'] = signalLevels['vco.main_out'];
    signalLevels['drums.kick_out'] = drumLevels.kick;
    signalLevels['drums.mix_out'] = Math.max(drumLevels.kick, drumLevels.snare, drumLevels.hat);
    signalLevels['mixer.out_l'] = Math.max(signalLevels['vcf.audio_out'], signalLevels['drums.mix_out']) * state.modules.mixer.master;
    signalLevels['mixer.out_r'] = signalLevels['mixer.out_l'];
    signalLevels['delay.out_l'] = signalLevels['mixer.out_l'] * 0.85;
    signalLevels['delay.out_r'] = signalLevels['mixer.out_r'] * 0.85;
    signalLevels['reverb.out_l'] = signalLevels['delay.out_l'] * 0.8;
    signalLevels['reverb.out_r'] = signalLevels['delay.out_r'] * 0.8;
    signalLevels['seq.pitch_out'] = playing ? 0.75 : 0.25;
    signalLevels['seq.gate_out'] = adsrStage === 'attack' || adsrStage === 'decay' || adsrStage === 'sustain' ? 1 : 0;
    signalLevels['seq.clock_out'] = playing && (currentStep % 2 === 0) ? 0.9 : 0.15;
    signalLevels['seq.accent_out'] = state.steps[currentStep] && state.steps[currentStep].accent ? 1 : 0.15;

    for (let i = 0; i < state.cables.length; i++) {
      const c = state.cables[i];
      signalLevels[c.id] = signalLevels[c.from] !== undefined ? signalLevels[c.from] : 0;
    }
  }

  function advanceSeqStep() {
    if (!playing) return;
    const step = state.steps[currentStep];
    if (step) {
      if (step.gate) {
        applyVcoPitch(step.note + 12 * Math.round(clamp(Number(state.modules.seq.octave) || 0, -2, 2)), step.slide);
        triggerAdsrGate(true, step.accent);
        const bpm = getEffectiveBpm();
        const stepBeats = SEQ_RATE_BEATS[state.modules.seq.rate] || 0.25;
        const gateMs = Math.max(25, (60000 / bpm) * stepBeats * clamp(state.modules.seq.gateLen, 0.1, 0.95));
        const gTimer = setTimeout(() => {
          gateTimers.delete(gTimer);
          if (playing && heldNotes.length === 0) triggerAdsrGate(false, false);
        }, gateMs);
        gateTimers.add(gTimer);
        if (gTimer && typeof gTimer.unref === 'function') gTimer.unref();
      }
      /* Trigger connected drum voices when seq clock/gate drives drums */
      for (let i = 0; i < state.cables.length; i++) {
        const c = state.cables[i];
        if (c.from === 'seq.clock_out' && c.to === 'drums.kick_in' && currentStep % 4 === 0) {
          triggerDrum('kick', step.accent ? 1.0 : 0.82);
        } else if (c.from === 'seq.gate_out' && c.to === 'drums.snare_in' && currentStep % 8 === 4) {
          triggerDrum('snare', 0.85);
        } else if (c.from === 'seq.clock_out' && c.to === 'drums.hat_in' && currentStep % 2 === 1) {
          triggerDrum('hat', 0.65);
        }
      }
    }
    emit('step', { step: currentStep, data: clone(step) });
    currentStep = (currentStep + 1) % NUM_STEPS;
  }

  function scheduleSeqLoop() {
    if (seqTimer) { clearTimeout(seqTimer); seqTimer = null; }
    if (!playing) return;
    const bpm = getEffectiveBpm();
    const stepBeats = SEQ_RATE_BEATS[state.modules.seq.rate] || 0.25;
    const baseMs = (60000 / bpm) * stepBeats;
    const swing = clamp(state.modules.seq.swing, 0, 0.6);
    const swungMs = currentStep % 2 === 1 ? baseMs * (1 - swing * 0.45) : baseMs * (1 + swing * 0.45);
    advanceSeqStep();
    seqTimer = setTimeout(scheduleSeqLoop, Math.max(30, Math.round(swungMs)));
    if (seqTimer && typeof seqTimer.unref === 'function') seqTimer.unref();
  }

  /* ── Analytical Filter Magnitude Response (20Hz .. 20kHz) ── */
  function getFilterResponse(numPoints) {
    const n = Math.max(8, Math.min(1024, Math.round(numPoints || 96)));
    const f = state.modules.vcf;
    const fs = ctx && ctx.sampleRate ? ctx.sampleRate : 48000;
    const fc = clamp(f.cutoff, 40, Math.min(18000, fs * 0.45));
    const res = clamp(f.res, 0, 1);
    const Q = 0.7071 + res * 14.0;
    const w0 = (2 * Math.PI * fc) / fs;
    const cosw = Math.cos(w0);
    const sinw = Math.sin(w0);
    const alpha = sinw / (2 * Q);

    let b0, b1, b2, a0, a1, a2;
    if (f.mode === 'HP') {
      b0 = (1 + cosw) / 2;
      b1 = -(1 + cosw);
      b2 = (1 + cosw) / 2;
    } else if (f.mode === 'BP') {
      b0 = alpha;
      b1 = 0;
      b2 = -alpha;
    } else {
      b0 = (1 - cosw) / 2;
      b1 = 1 - cosw;
      b2 = (1 - cosw) / 2;
    }
    a0 = 1 + alpha;
    a1 = -2 * cosw;
    a2 = 1 - alpha;

    const stages = f.slope === '24dB' ? 2 : 1;
    const out = new Array(n);
    const fMin = 20;
    const fMax = 20000;
    const ratio = fMax / fMin;

    for (let i = 0; i < n; i++) {
      const freq = n === 1 ? fMin : fMin * Math.pow(ratio, i / (n - 1));
      const w = (2 * Math.PI * freq) / fs;
      const c1 = Math.cos(w);
      const s1 = Math.sin(w);
      const c2 = Math.cos(2 * w);
      const s2 = Math.sin(2 * w);
      const nr = b0 + b1 * c1 + b2 * c2;
      const ni = -b1 * s1 - b2 * s2;
      const dr = a0 + a1 * c1 + a2 * c2;
      const di = -a1 * s1 - a2 * s2;
      const magSq = (nr * nr + ni * ni) / Math.max(1e-24, dr * dr + di * di);
      const db = 10 * Math.log10(Math.max(1e-12, Math.pow(magSq, stages)));
      out[i] = Math.max(-96, Math.min(36, db));
    }
    return out;
  }

  /* ── Telemetry ── */
  function _sampleTelemetryCore() {
    updateTelemetryPhysics();
    let scope = scopeIdle;
    let fft = fftIdle;
    let vuL = 0;
    let vuR = 0;
    let peakL = 0;
    let peakR = 0;

    if (running && nodes && nodes.analyserL && nodes.analyserR && scopeLive && fftLive) {
      nodes.analyserL.getFloatTimeDomainData(scopeLive);
      nodes.analyserL.getByteFrequencyData(fftLive);
      if (!scopeLiveR || scopeLiveR.length !== nodes.analyserR.fftSize) {
        scopeLiveR = new Float32Array(nodes.analyserR.fftSize);
      }
      nodes.analyserR.getFloatTimeDomainData(scopeLiveR);

      let sumL = 0;
      let sumR = 0;
      const len = scopeLive.length;
      const lenR = scopeLiveR.length;
      for (let i = 0; i < len; i++) {
        const sL = Math.abs(scopeLive[i]);
        const sR = i < lenR ? Math.abs(scopeLiveR[i]) : sL;
        sumL += sL * sL;
        sumR += sR * sR;
        if (sL > peakL) peakL = sL;
        if (sR > peakR) peakR = sR;
      }
      vuL = clamp(Math.sqrt(sumL / len) * 2.2, 0, 1);
      vuR = clamp(Math.sqrt(sumR / Math.max(1, lenR)) * 2.2, 0, 1);
      peakL = clamp(peakL, 0, 1);
      peakR = clamp(peakR, 0, 1);
      scope = scopeLive;
      fft = fftLive;
    } else if (playing) {
      const level = clamp(signalLevels['mixer.out_l'] || 0, 0, 1);
      vuL = level * 0.7;
      vuR = level * 0.7;
      peakL = level;
      peakR = level;
    }

    _fastTel.running = running;
    _fastTel.playing = playing;
    _fastTel.step = currentStep;
    _fastTel.bpm = getEffectiveBpm();
    _fastTel.lastMidiNote = lastMidiNote;
    _fastTel.midiActive = midiActive;
    _fastTel.scope = scope;
    _fastTel.fft = fft;
    _fastTel.vuL = vuL;
    _fastTel.vuR = vuR;
    _fastTel.peakL = peakL;
    _fastTel.peakR = peakR;
    _fastTel.envVal = envVal;
    _fastTel.lfoVal = lfoVal;
    _fastTel.signalLevels = signalLevels;
    _fastTel.adsrStage = adsrStage;
    return _fastTel;
  }

  function getTelemetryFast() {
    return _sampleTelemetryCore();
  }

  function getSignalLevels() {
    _fastSig.running = running;
    _fastSig.playing = playing;
    _fastSig.signalLevels = signalLevels;
    return _fastSig;
  }

  function getTelemetry() {
    const t = _sampleTelemetryCore();
    return {
      running: t.running,
      playing: t.playing,
      step: t.step,
      bpm: t.bpm,
      lastMidiNote: t.lastMidiNote,
      midiActive: t.midiActive,
      scope: Array.from(t.scope),
      fft: Array.from(t.fft),
      vuL: t.vuL,
      vuR: t.vuR,
      peakL: t.peakL,
      peakR: t.peakR,
      envVal: t.envVal,
      lfoVal: t.lfoVal,
      signalLevels: Object.assign({}, signalLevels),
      adsrStage: t.adsrStage,
    };
  }

  /* ── State Get/Load/Import/Export ── */
  function getState() {
    return {
      version: state.version,
      presetId: state.presetId,
      playing,
      bpm: getEffectiveBpm(),
      modules: clone(state.modules),
      steps: clone(state.steps),
      cables: clone(state.cables),
    };
  }

  function loadState(patchObj, opts) {
    const src = patchObj && patchObj.state && typeof patchObj.state === 'object' ? patchObj.state : patchObj;
    if (!src || typeof src !== 'object') return false;

    const nextModules = defaultModuleParams();
    if (src.modules && typeof src.modules === 'object') {
      MODULES.forEach((mod) => {
        const incoming = src.modules[mod.id];
        if (incoming && typeof incoming === 'object') {
          mod.params.forEach((p) => {
            if (incoming[p.id] !== undefined) {
              nextModules[mod.id][p.id] = coerceParamValue(p, incoming[p.id]);
            }
          });
          /* a patch from before the reverb had a Decay knob: its tail followed Size, so it keeps that tail */
          if (mod.id === 'reverb' && incoming.decay === undefined && incoming.size !== undefined) {
            nextModules.reverb.decay = reverbDecayForSize(nextModules.reverb.size);
          }
        }
      });
    }
    state.modules = nextModules;

    if (Array.isArray(src.steps) && src.steps.length > 0) {
      const nextSteps = [];
      for (let i = 0; i < NUM_STEPS; i++) {
        const s = src.steps[i] || src.steps[i % src.steps.length] || {};
        nextSteps.push({
          note: Math.round(clamp(s.note !== undefined ? s.note : 48, 36, 84)),
          gate: s.gate !== undefined ? Boolean(s.gate) : true,
          accent: Boolean(s.accent),
          slide: Boolean(s.slide),
        });
      }
      state.steps = nextSteps;
    }

    if (Array.isArray(src.cables)) {
      const nextCables = [];
      const seen = new Set();
      const seenIds = new Set();
      for (let i = 0; i < src.cables.length; i++) {
        const raw = src.cables[i];
        if (!raw || typeof raw !== 'object') continue;
        const pair = normalizePair(raw.from, raw.to);
        if (!pair) continue;
        const key = pair.from.addr + '->' + pair.to.addr;
        if (seen.has(key)) continue;
        if (wouldCreateZeroDelayCycle(pair.from, pair.to, nextCables)) continue;
        seen.add(key);
        let id = raw.id ? String(raw.id) : '';
        if (!id || seenIds.has(id)) {
          do {
            id = 'c_' + cableSeq++;
          } while (seenIds.has(id));
        }
        seenIds.add(id);
        nextCables.push({
          id,
          from: pair.from.addr,
          to: pair.to.addr,
          type: pair.from.type,
        });
      }
      state.cables = nextCables;
    }

    if (src.presetId) state.presetId = String(src.presetId);

    if (ctx && nodes) {
      rebuildVcoOscillators();
      updateVcfGraph();
      updateLfoGraph();
      updateDelayGraph();
      updateReverbGraph(true, true);
      updateMixerGraph();
      updateCrtGraph();
      rebuildCableConnections();
    }

    if (!opts || !opts.silent) emit('state', getState());
    return true;
  }

  function exportJSON() {
    return JSON.stringify(getState(), null, 2);
  }

  function importJSON(strOrObj) {
    let parsed = strOrObj;
    if (typeof strOrObj === 'string') {
      try {
        parsed = JSON.parse(strOrObj);
      } catch (err) {
        return { ok: false, error: 'Invalid JSON: ' + (err && err.message ? err.message : 'parse error') };
      }
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { ok: false, error: 'Patch must be a JSON object' };
    }
    const src = parsed.state && typeof parsed.state === 'object' ? parsed.state : parsed;
    const hasModules = src.modules && typeof src.modules === 'object' && !Array.isArray(src.modules);
    const hasSteps = Array.isArray(src.steps);
    const hasCables = Array.isArray(src.cables);
    if (!hasModules && !hasSteps && !hasCables) {
      return { ok: false, error: 'Missing modular patch fields (modules, steps, or cables)' };
    }
    if (!loadState(src)) {
      return { ok: false, error: 'Failed to apply modular patch state' };
    }
    return { ok: true, state: getState() };
  }

  /* ── Parameter & Step Accessors ── */
  function getParam(modId, paramId) {
    const mod = state.modules[modId];
    return mod ? mod[paramId] : undefined;
  }

  function setParam(modId, paramId, value, opts) {
    const spec = PARAM_MAP[modId] && PARAM_MAP[modId][paramId];
    if (!spec) return undefined;
    const nextVal = coerceParamValue(spec, value);
    state.modules[modId][paramId] = nextVal;

    if (ctx && nodes) {
      if (modId === 'vco') {
        if (paramId === 'unison' || paramId === 'wave' || paramId === 'detune' || paramId === 'coarse' || paramId === 'fine' || paramId === 'subLevel' || paramId === 'subOct') {
          rebuildVcoOscillators();
        } else if (paramId === 'fmDepth') {
          nodes.vcoFmGain.gain.setTargetAtTime(clamp(nextVal, 0, 1) * 400, ctx.currentTime, 0.015);
        }
      } else if (modId === 'lfo') {
        updateLfoGraph();
      } else if (modId === 'vcf') {
        updateVcfGraph();
      } else if (modId === 'delay') {
        updateDelayGraph();
      } else if (modId === 'reverb') {
        updateReverbGraph(paramId === 'size' || paramId === 'decay' || paramId === 'damp' || paramId === 'mod');
      } else if (modId === 'mixer') {
        updateMixerGraph();
      } else if (modId === 'crt') {
        updateCrtGraph();
      } else if (modId === 'seq' && (paramId === 'bpm' || paramId === 'sync')) {
        updateLfoGraph();
        if (state.modules.delay.sync) updateDelayGraph();
      }
    }

    if (!opts || !opts.silent) emit('param', { modId, paramId, value: nextVal });
    return nextVal;
  }

  function getSteps() {
    return clone(state.steps);
  }

  function setStep(idx, patch) {
    const i = Math.round(Number(idx));
    if (!Number.isFinite(i) || i < 0 || i >= NUM_STEPS || !patch || typeof patch !== 'object') return null;
    const cur = state.steps[i];
    if (patch.note !== undefined) cur.note = Math.round(clamp(patch.note, 36, 84));
    if (patch.gate !== undefined) cur.gate = Boolean(patch.gate);
    if (patch.accent !== undefined) cur.accent = Boolean(patch.accent);
    if (patch.slide !== undefined) cur.slide = Boolean(patch.slide);
    emit('steps', { index: i, step: clone(cur) });
    return clone(cur);
  }

  /* ── Cable Management ── */
  function getCables() {
    return clone(state.cables);
  }

  function addCable(fromAddr, toAddr, opts) {
    const pair = normalizePair(fromAddr, toAddr);
    if (!pair) return null;
    const existing = state.cables.find((c) => c.from === pair.from.addr && c.to === pair.to.addr);
    if (existing) return clone(existing);
    if (wouldCreateZeroDelayCycle(pair.from, pair.to, state.cables)) return null;
    const usedIds = new Set(state.cables.map((c) => c.id));
    let id = (opts && opts.id) ? String(opts.id) : '';
    if (!id || usedIds.has(id)) {
      do {
        id = 'c_' + cableSeq++;
      } while (usedIds.has(id));
    }
    const cable = {
      id,
      from: pair.from.addr,
      to: pair.to.addr,
      type: pair.from.type,
    };
    state.cables.push(cable);
    rebuildCableConnections();
    emit('cables', getCables());
    return clone(cable);
  }

  function removeCable(cableId) {
    const before = state.cables.length;
    state.cables = state.cables.filter((c) => c.id !== cableId);
    if (state.cables.length === before) return false;
    rebuildCableConnections();
    emit('cables', getCables());
    return true;
  }

  function removeCablesAtJack(jackAddr) {
    const before = state.cables.length;
    state.cables = state.cables.filter((c) => c.from !== jackAddr && c.to !== jackAddr);
    const removed = before - state.cables.length;
    if (removed > 0) {
      rebuildCableConnections();
      emit('cables', getCables());
    }
    return removed;
  }

  function clearCables() {
    if (state.cables.length === 0) return;
    state.cables = [];
    rebuildCableConnections();
    emit('cables', []);
  }

  /* ── Presets & Persistence ── */
  function readLocalUserPresets() {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return [];
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return [];
      const arr = JSON.parse(raw);
      return Array.isArray(arr) ? arr : [];
    } catch (_) {
      return [];
    }
  }

  function writeLocalUserPresets(list) {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return;
      localStorage.setItem(STORAGE_KEY, JSON.stringify(list));
    } catch (_) {}
  }

  function getAllPresets() {
    return clone(PRESETS).concat(clone(userPresets));
  }

  function loadPreset(presetId) {
    const found = PRESETS.find((p) => p.id === presetId) || userPresets.find((p) => p.id === presetId);
    if (!found) return false;
    state.presetId = found.id;
    loadState(found.state ? found.state : found);
    emit('preset', { id: found.id, name: found.name });
    return true;
  }

  function flattenParamsForServer() {
    const out = [];
    let pi = 0;
    MODULES.forEach((mod) => {
      mod.params.forEach((p) => {
        const val = state.modules[mod.id][p.id];
        if (typeof val === 'number' && Number.isFinite(val)) {
          out.push({ n: mod.id + '.' + p.id, pi: pi++, v: val });
        } else if (typeof val === 'boolean') {
          out.push({ n: mod.id + '.' + p.id, pi: pi++, v: val ? 1 : 0 });
        }
      });
    });
    return out;
  }

  function saveUserPreset(name) {
    const cleanName = String(name || '').trim().slice(0, 120) || ('Modular Patch ' + (userPresets.length + 1));
    const id = 'usr_' + Date.now().toString(36) + '_' + (cableSeq++);
    const rec = {
      id,
      name: cleanName,
      title: cleanName,
      builtin: false,
      updatedAt: Date.now(),
      state: getState(),
    };
    userPresets.push(rec);
    writeLocalUserPresets(userPresets);
    if (HX.api && typeof HX.api.post === 'function') {
      try {
        Promise.resolve(
          HX.api.post('/api/daw/device-presets', {
            action: 'save',
            device_key: SERVER_DEVICE_KEY,
            device_name: 'HypnoMix Modular Rack',
            uid: 'hx.modular',
            id,
            title: cleanName,
            params: flattenParamsForServer(),
          })
        ).catch(() => {});
      } catch (_) {}
    }
    emit('presets', getAllPresets());
    return clone(rec);
  }

  function deleteUserPreset(id) {
    const before = userPresets.length;
    userPresets = userPresets.filter((p) => p.id !== id);
    if (userPresets.length === before) return false;
    writeLocalUserPresets(userPresets);
    if (HX.api && typeof HX.api.post === 'function') {
      try {
        Promise.resolve(
          HX.api.post('/api/daw/device-presets', {
            action: 'delete',
            device_key: SERVER_DEVICE_KEY,
            id,
          })
        ).catch(() => {});
      } catch (_) {}
    }
    emit('presets', getAllPresets());
    return true;
  }

  /* ── Audio Lifecycle ── */
  function startAudio() {
    const AudioCtx =
      (typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext)) ||
      (typeof globalThis !== 'undefined' && (globalThis.AudioContext || globalThis.webkitAudioContext)) ||
      null;
    if (!AudioCtx) {
      running = false;
      return { ok: false, reason: 'AudioContext unavailable' };
    }
    if (!ctx) {
      try {
        ctx = new AudioCtx({ latencyHint: 'interactive' });
      } catch (_) {
        ctx = new AudioCtx();
      }
      nodes = buildAudioGraph(ctx);
      rebuildVcoOscillators();
      updateVcfGraph();
      updateLfoGraph();
      updateDelayGraph();
      updateReverbGraph(true, true);
      updateMixerGraph();
      updateCrtGraph();
      rebuildCableConnections();
    }
    if (ctx.state === 'suspended' && typeof ctx.resume === 'function') {
      try { ctx.resume().catch(() => {}); } catch (_) {}
    }
    running = true;
    if (!telemetryTimer) {
      telemetryTimer = setInterval(() => {
        if (!running && !playing) return;
        if (typeof document !== 'undefined' && document.hidden) return;
        const subs = listeners.telemetry;
        if (!subs || !subs.length) return;
        emit('telemetry', getTelemetry());
      }, 50);
      if (telemetryTimer && typeof telemetryTimer.unref === 'function') telemetryTimer.unref();
    }
    emit('audio-state', { running: true, playing });
    return { ok: true, sampleRate: ctx.sampleRate || 48000 };
  }

  /* ── Stereo PCM WAV Recorder (Record Modular Performance to Song Track) ── */
  let recActive = false;
  let recChunksL = [];
  let recChunksR = [];
  let recSampleRate = 48000;
  let recStartBeat = 0;
  let recStartMs = 0;
  let recProcessor = null;
  let recSink = null;

  function encodeWavPCM16(leftChunks, rightChunks, sampleRate) {
    const sr = Math.max(8000, Math.round(Number(sampleRate) || 48000));
    const lList = Array.isArray(leftChunks) ? leftChunks : [];
    const rList = Array.isArray(rightChunks) ? rightChunks : lList;
    let totalFrames = 0;
    for (let i = 0; i < lList.length; i++) totalFrames += (lList[i] && lList[i].length) || 0;
    const dataBytes = totalFrames * 4; // 2 channels * 2 bytes/sample
    const buf = new ArrayBuffer(44 + dataBytes);
    const view = new DataView(buf);
    const writeStr = (off, s) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); };
    writeStr(0, 'RIFF');
    view.setUint32(4, 36 + dataBytes, true);
    writeStr(8, 'WAVE');
    writeStr(12, 'fmt ');
    view.setUint32(16, 16, true);       // PCM fmt chunk size
    view.setUint16(20, 1, true);        // PCM format
    view.setUint16(22, 2, true);        // stereo
    view.setUint32(24, sr, true);       // sample rate
    view.setUint32(28, sr * 4, true);   // byte rate
    view.setUint16(32, 4, true);        // block align
    view.setUint16(34, 16, true);       // bits per sample
    writeStr(36, 'data');
    view.setUint32(40, dataBytes, true);
    if (_IS_LITTLE_ENDIAN) {
      const pcm = new Int16Array(buf, 44, totalFrames * 2);
      let idx = 0;
      for (let c = 0; c < lList.length; c++) {
        const chL = lList[c];
        const chR = rList[c] || chL;
        if (!chL) continue;
        const len = chL.length;
        for (let i = 0; i < len; i++) {
          let sl = chL[i];
          if (sl > 1) sl = 1;
          else if (sl < -1) sl = -1;
          else if (sl !== sl) sl = 0;
          let srVal = chR[i];
          if (srVal == null) srVal = sl;
          else if (srVal > 1) srVal = 1;
          else if (srVal < -1) srVal = -1;
          else if (srVal !== srVal) srVal = 0;
          pcm[idx++] = sl < 0 ? Math.round(sl * 32768) : Math.round(sl * 32767);
          pcm[idx++] = srVal < 0 ? Math.round(srVal * 32768) : Math.round(srVal * 32767);
        }
      }
    } else {
      let offset = 44;
      for (let c = 0; c < lList.length; c++) {
        const chL = lList[c];
        const chR = rList[c] || chL;
        if (!chL) continue;
        for (let i = 0; i < chL.length; i++) {
          const sl = clamp(chL[i], -1, 1);
          const srVal = clamp(chR[i] != null ? chR[i] : sl, -1, 1);
          view.setInt16(offset, sl < 0 ? Math.round(sl * 32768) : Math.round(sl * 32767), true);
          view.setInt16(offset + 2, srVal < 0 ? Math.round(srVal * 32768) : Math.round(srVal * 32767), true);
          offset += 4;
        }
      }
    }
    return new Uint8Array(buf);
  }

  function bytesToBase64(bytes) {
    if (typeof Buffer !== 'undefined' && typeof Buffer.from === 'function') {
      return Buffer.from(bytes.buffer, bytes.byteOffset, bytes.byteLength).toString('base64');
    }
    const parts = [];
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      parts.push(String.fromCharCode.apply(null, bytes.subarray(i, Math.min(i + chunk, bytes.length))));
    }
    return typeof btoa === 'function' ? btoa(parts.join('')) : '';
  }

  function disconnectRecorderNodes() {
    if (recProcessor) {
      try { recProcessor.onaudioprocess = null; } catch (_) {}
      try { if (nodes && nodes.limiter) nodes.limiter.disconnect(recProcessor); } catch (_) {}
      try { recProcessor.disconnect(); } catch (_) {}
      recProcessor = null;
    }
    if (recSink) {
      try { recSink.disconnect(); } catch (_) {}
      recSink = null;
    }
  }

  async function startRecording(opts) {
    if (recActive) return { ok: true, alreadyRecording: true, startBeat: recStartBeat };
    const startBeat = Math.max(0, Number(opts && opts.startBeat) || 0);
    if (!running) {
      try { await startAudio(); } catch (_) {}
    }
    recChunksL = [];
    recChunksR = [];
    recStartBeat = startBeat;
    recStartMs = nowMs();
    recSampleRate = (ctx && ctx.sampleRate) ? ctx.sampleRate : 48000;
    recActive = true;

    if (ctx && nodes && nodes.limiter && typeof ctx.createScriptProcessor === 'function') {
      try {
        recProcessor = ctx.createScriptProcessor(4096, 2, 2);
        recSink = ctx.createGain();
        recSink.gain.value = 0;
        recProcessor.onaudioprocess = (ev) => {
          if (!recActive || !ev || !ev.inputBuffer) return;
          const inBuf = ev.inputBuffer;
          const l = inBuf.getChannelData(0);
          const r = inBuf.numberOfChannels > 1 ? inBuf.getChannelData(1) : l;
          recChunksL.push(new Float32Array(l));
          recChunksR.push(new Float32Array(r));
        };
        nodes.limiter.connect(recProcessor);
        recProcessor.connect(recSink);
        recSink.connect(ctx.destination);
      } catch (_) {
        disconnectRecorderNodes();
      }
    }

    emit('record-state', { recording: true, startBeat: recStartBeat, sampleRate: recSampleRate });
    return { ok: true, recording: true, startBeat: recStartBeat, sampleRate: recSampleRate };
  }

  function stopRecording() {
    if (!recActive) return { ok: false, error: 'Not recording' };
    recActive = false;
    disconnectRecorderNodes();

    let totalFrames = 0;
    for (let i = 0; i < recChunksL.length; i++) totalFrames += recChunksL[i].length;
    if (totalFrames === 0) {
      // Headless / silent fallback: synthesize duration from wall-clock elapsed ms
      const elapsedSec = Math.max(0.25, Math.min(30, (nowMs() - recStartMs) / 1000));
      const fallbackFrames = Math.max(256, Math.round(elapsedSec * recSampleRate));
      recChunksL = [new Float32Array(fallbackFrames)];
      recChunksR = [new Float32Array(fallbackFrames)];
      totalFrames = fallbackFrames;
    }

    const wavBytes = encodeWavPCM16(recChunksL, recChunksR, recSampleRate);
    const base64 = bytesToBase64(wavBytes);
    const durationSec = totalFrames / recSampleRate;
    const startBeat = recStartBeat;
    recChunksL = [];
    recChunksR = [];

    emit('record-state', { recording: false, durationSec, startBeat, frames: totalFrames });
    return {
      ok: true,
      wavBytes,
      base64,
      durationSec,
      sampleRate: recSampleRate,
      frames: totalFrames,
      startBeat,
    };
  }

  function isRecording() {
    return recActive;
  }

  function stopAudio() {
    if (recActive) {
      try { stopRecording(); } catch (_) { recActive = false; disconnectRecorderNodes(); }
    }
    setPlaying(false);
    clearGateTimers();
    if (telemetryTimer) { clearInterval(telemetryTimer); telemetryTimer = null; }
    if (nodes) {
      nodes.vcoOscs.forEach((o) => {
        try { o.stop(); o.disconnect(); } catch (_) {}
      });
      try { nodes.vcoSubOsc.stop(); } catch (_) {}
      try { nodes.lfoOsc.stop(); } catch (_) {}
      try { nodes.lfoOffset.stop(); } catch (_) {}
      try { nodes.adsrSrc.stop(); } catch (_) {}
      try { if (nodes.seqPitch) nodes.seqPitch.stop(); } catch (_) {}
      try { if (nodes.seqAccent) nodes.seqAccent.stop(); } catch (_) {}
      try { if (nodes.delayWowOsc) nodes.delayWowOsc.stop(); } catch (_) {}
    }
    if (ctx && typeof ctx.close === 'function') {
      try { ctx.close().catch(() => {}); } catch (_) {}
    }
    if (reverbIrTimer != null) { clearTimeout(reverbIrTimer); reverbIrTimer = null; }
    ctx = null;
    nodes = null;
    scopeLive = null;
    scopeLiveR = null;
    fftLive = null;
    running = false;
    emit('audio-state', { running: false, playing: false });
  }

  function allNotesOff() {
    clearGateTimers();
    heldNotes.length = 0;
    midiActive = false;
    triggerAdsrGate(false, false);
    emit('midi', { note: -1, on: false, active: false, allNotesOff: true });
    return true;
  }

  function panic() {
    setPlaying(false);
    clearGateTimers();
    heldNotes.length = 0;
    midiActive = false;
    adsrStage = 'idle';
    envVal = 0;
    envStartLevel = 0;
    if (ctx && nodes && nodes.adsrSrc && nodes.adsrSrc.offset) {
      const t = ctx.currentTime;
      try {
        nodes.adsrSrc.offset.cancelScheduledValues(t);
        nodes.adsrSrc.offset.setValueAtTime(0, t);
      } catch (_) {}
    }
    emit('midi', { note: -1, on: false, active: false, panic: true });
    return true;
  }

  function setPlaying(flag) {
    const next = Boolean(flag);
    if (next === playing) return playing;
    playing = next;
    if (playing) {
      currentStep = 0;
      lastTickMs = nowMs();
      scheduleSeqLoop();
    } else {
      if (seqTimer) { clearTimeout(seqTimer); seqTimer = null; }
      clearGateTimers();
      if (heldNotes.length === 0) triggerAdsrGate(false, false);
    }
    emit('audio-state', { running, playing });
    return playing;
  }

  function wireHxBus() {
    if (hxWired || typeof HX.on !== 'function') return;
    hxWired = true;
    HX.on('midi-note', (ev) => {
      if (!ev || typeof ev !== 'object') return;
      if (ev.on) noteOn(ev.note, ev.velocity);
      else noteOff(ev.note);
    });
    HX.on('tempo', (ev) => {
      if (ev && Number.isFinite(Number(ev.tempo || ev.bpm))) {
        if (!state.modules.seq.sync) return;
        updateLfoGraph();
        if (state.modules.delay.sync) updateDelayGraph();
      }
      emit('tempo', getEffectiveBpm());
    });
    HX.on('transport', () => {
      if (state.modules.seq.sync) {
        updateLfoGraph();
        if (state.modules.delay.sync) updateDelayGraph();
      }
      emit('tempo', getEffectiveBpm());
    });
  }

  function init() {
    userPresets = readLocalUserPresets();
    if (!initialized) {
      initialized = true;
      loadPreset(PRESETS[0].id);
    }
    wireHxBus();
    return api;
  }

  const api = {
    MODULES,
    PRESETS,
    init,
    startAudio,
    stopAudio,
    isRunning: () => running,
    isPlaying: () => playing,
    setPlaying,
    getState,
    loadState,
    exportJSON,
    importJSON,
    getParam,
    setParam,
    getSteps,
    setStep,
    getCables,
    addCable,
    removeCable,
    removeCablesAtJack,
    clearCables,
    canConnect,
    loadPreset,
    getAllPresets,
    saveUserPreset,
    deleteUserPreset,
    noteOn,
    noteOff,
    allNotesOff,
    panic,
    triggerDrum,
    startRecording,
    stopRecording,
    isRecording,
    encodeWavPCM16,
    getFilterResponse,
    getTelemetry,
    getTelemetryFast,
    getSignalLevels,
    /* pure helpers, exported so the reverb's impulse can be measured without a sound card */
    makeReverbIR,
    reverbDecayForSize,
    flushReverbIR,
    reverbIrStats: () => Object.assign({ pending: reverbIrTimer != null }, reverbIrStats),
    on,
    off,
  };

  HX.modularAudio = api;
})();
