/* HypnoDAW · 24-Pad Push 3 MPE Expressive Drum Kit Synthesizer (window.HX.mpeDrums)
 *
 * Studio-grade WebAudio 3D MPE drum kit laid out specifically for Ableton Push 3's lower 3 pad rows
 * (rows 0, 1, 2 x 8 cols = 24 pads):
 *   - Row 0 (bottom): 8 distinct Kicks (808 Sub, Punch, 909, Acoustic, Dist, Sub Thump, Lo-Fi, Tech)
 *   - Row 1 (middle): 8 Snares, Claps & Rimshots (Crisp, 909, Fat Clap, Rimshot, Sidestick, Trap, Lo-Fi, Snap)
 *   - Row 2 (top):    8 Clicks, Hats & Accessories (Closed Hat, Open Hat, Micro Click, Shaker, Tamb, Woodblock, Cowbell, Crash/Ride)
 *
 * Continuous 3D MPE Expression per Pad:
 *   - X-Axis (pitchBend, -1..+1): Continuous pitch glide via oscillator/resonator detune (+-12 st on 808/kicks/snares/woodblock/cowbell)
 *   - Y-Axis (slideY,     0..1):  Continuous timbre / decay / brightness morph (Closed Hat morphs cleanly into Open Hat; snares/kicks brighten & saturate)
 *   - Z-Axis (pressureZ,  0..1):  Continuous pressure drive/bloom + buzz-roll retrigger when pressureZ > 0.72 on snare/hat/shaker pads
 *
 * Supports routing output to any WebAudio destination node (e.g. HX.looperAudio capture bus) or AudioContext.destination,
 * 4 global MPE kit presets, curated FOSS/CC0 external MPE drum kit metadata, and full headless/Node VM operation.
 * Strict CSP safe: pure WebAudio DSP & state engine without dynamic HTML or script execution.
 */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const BUZZ_PRESSURE_THRESHOLD = 0.72;
  const BUZZ_ENGAGE_HOLD_MS = 140;
  const LIVE_RETRIGGER_GUARD_MS = 28;
  const MAX_BUZZ_DURATION_MS = 10000;
  const WAVESHAPER_SAMPLES = 2048;
  const OVERRIDES_STORAGE_KEY = 'hx.mpeDrums.overrides.v1';
  const CHOKE_GROUP_NAMES = Object.freeze([null, 'hats', 'kit_a', 'kit_b']);
  const PAD_ID_ALIASES = Object.freeze({
    noise_snap: 'snap_noise',
  });

  /* ── Per-Pad Live Sound Editor Schema (24 Params across 3 Pages x 8 Knobs) ── */
  const EDITOR_PAGES = Object.freeze([
    Object.freeze({
      index: 0,
      id: 'tone_env',
      name: 'TONE & ENV',
      label: 'TONE & ENV',
      params: Object.freeze([
        Object.freeze({ key: 'tune',        label: 'TUNE',   unit: 'st', min: -24,  max: 24,    step: 1,  default: 0 }),
        Object.freeze({ key: 'decay',       label: 'DECAY',  unit: 'ms', min: 20,   max: 2000,  step: 5,  default: 320,   padDefault: true }),
        Object.freeze({ key: 'punch',       label: 'PUNCH',  unit: '%',  min: 0,    max: 100,   step: 1,  default: 50 }),
        Object.freeze({ key: 'filter_freq', label: 'FILTER', unit: 'Hz', min: 80,   max: 18000, step: 10, default: 12000, padDefault: true, log: true }),
        Object.freeze({ key: 'filter_res',  label: 'RES',    unit: '%',  min: 0,    max: 100,   step: 1,  default: 18 }),
        Object.freeze({ key: 'drive',       label: 'DRIVE',  unit: '%',  min: 0,    max: 100,   step: 1,  default: 20 }),
        Object.freeze({ key: 'tone',        label: 'TONE',   unit: '%',  min: -100, max: 100,   step: 1,  default: 0 }),
        Object.freeze({ key: 'level',       label: 'LEVEL',  unit: '%',  min: 0,    max: 125,   step: 1,  default: 100 }),
      ]),
    }),
    Object.freeze({
      index: 1,
      id: 'drum_buss_fx',
      name: 'DRUM BUSS & FX',
      label: 'DRUM BUSS & FX',
      params: Object.freeze([
        Object.freeze({ key: 'boom',        label: 'BOOM',   unit: '%',  min: 0,    max: 100,   step: 1,  default: 0 }),
        Object.freeze({ key: 'damp',        label: 'DAMP',   unit: '%',  min: 0,    max: 100,   step: 1,  default: 15 }),
        Object.freeze({ key: 'snap',        label: 'SNAP',   unit: '%',  min: 0,    max: 100,   step: 1,  default: 25 }),
        Object.freeze({ key: 'pitch_env',   label: 'P.ENV',  unit: '%',  min: 0,    max: 100,   step: 1,  default: 40 }),
        Object.freeze({ key: 'crush',       label: 'CRUSH',  unit: '%',  min: 0,    max: 100,   step: 1,  default: 0 }),
        Object.freeze({ key: 'reverb_send', label: 'REVERB', unit: '%',  min: 0,    max: 100,   step: 1,  default: 10 }),
        Object.freeze({ key: 'delay_send',  label: 'DELAY',  unit: '%',  min: 0,    max: 100,   step: 1,  default: 0 }),
        Object.freeze({ key: 'pan',         label: 'PAN',    unit: '%',  min: -100, max: 100,   step: 1,  default: 0 }),
      ]),
    }),
    Object.freeze({
      index: 2,
      id: 'mpe_hypnomix',
      name: 'MPE & HYPNOMIX',
      label: 'MPE & HYPNOMIX',
      params: Object.freeze([
        Object.freeze({ key: 'mpe_pitch',   label: 'MPE X',  unit: 'st', min: 0,    max: 24,    step: 1,  default: 12 }),
        Object.freeze({ key: 'mpe_timbre',  label: 'MPE Y',  unit: '%',  min: 0,    max: 100,   step: 1,  default: 80 }),
        Object.freeze({ key: 'mpe_press',   label: 'MPE Z',  unit: '%',  min: 0,    max: 100,   step: 1,  default: 80 }),
        Object.freeze({ key: 'vel_sens',    label: 'VEL',    unit: '%',  min: 0,    max: 100,   step: 1,  default: 85 }),
        Object.freeze({ key: 'choke',       label: 'CHOKE',  unit: '',   min: 0,    max: 3,     step: 1,  default: 0, padDefault: true, labels: Object.freeze(['Off', 'Hats', 'Kit A', 'Kit B']) }),
        Object.freeze({ key: 'width',       label: 'WIDTH',  unit: '%',  min: 0,    max: 100,   step: 1,  default: 30 }),
        Object.freeze({ key: 'hypno_morph', label: 'HYPNO',  unit: '%',  min: 0,    max: 100,   step: 1,  default: 0 }),
        Object.freeze({ key: 'reset',       label: 'RESET',  unit: '',   min: 0,    max: 1,     step: 1,  default: 0, momentary: true }),
      ]),
    }),
  ]);

  const EDITOR_PARAM_BY_KEY = Object.create(null);
  for (let pIdx = 0; pIdx < EDITOR_PAGES.length; pIdx++) {
    const pg = EDITOR_PAGES[pIdx];
    for (let kIdx = 0; kIdx < pg.params.length; kIdx++) {
      EDITOR_PARAM_BY_KEY[pg.params[kIdx].key] = pg.params[kIdx];
    }
  }

  /* ── Exact 24-Pad Push 3 Lower-3-Row Layout (Row 0 = bottom, Row 2 = top drum row) ── */
  const PADS = Object.freeze([
    // Row 0 (bottom row — 8 Distinct Kicks, crimson/red/orange palette)
    Object.freeze({ id: 'kick_808',      row: 0, col: 0, label: '808 SUB',  category: 'kick',  color: 'crimson', note: 36 }),
    Object.freeze({ id: 'kick_punch',    row: 0, col: 1, label: 'PUNCH BD', category: 'kick',  color: 'crimson', note: 37 }),
    Object.freeze({ id: 'kick_909',      row: 0, col: 2, label: '909 KICK', category: 'kick',  color: 'red',     note: 38 }),
    Object.freeze({ id: 'kick_acoustic', row: 0, col: 3, label: 'ACOUSTIC', category: 'kick',  color: 'orange',  note: 39 }),
    Object.freeze({ id: 'kick_dist',     row: 0, col: 4, label: 'DIST BD',  category: 'kick',  color: 'crimson', note: 40 }),
    Object.freeze({ id: 'kick_sub',      row: 0, col: 5, label: 'SUB THMP', category: 'kick',  color: 'red',     note: 41 }),
    Object.freeze({ id: 'kick_lofi',     row: 0, col: 6, label: 'LOFI BD',  category: 'kick',  color: 'amber',   note: 42 }),
    Object.freeze({ id: 'kick_tech',     row: 0, col: 7, label: 'TECH BD',  category: 'kick',  color: 'orange',  note: 43 }),

    // Row 1 (middle row — 8 Snares, Claps & Rimshots, amber/yellow/magenta palette)
    Object.freeze({ id: 'snare_crisp',   row: 1, col: 0, label: 'CRISP SN', category: 'snare', color: 'amber',   note: 44 }),
    Object.freeze({ id: 'snare_909',     row: 1, col: 1, label: '909 SN',   category: 'snare', color: 'amber',   note: 45 }),
    Object.freeze({ id: 'clap_fat',      row: 1, col: 2, label: 'FAT CLAP', category: 'snare', color: 'orange',  note: 46 }),
    Object.freeze({ id: 'rimshot',       row: 1, col: 3, label: 'RIMSHOT',  category: 'snare', color: 'yellow',  note: 47 }),
    Object.freeze({ id: 'sidestick',     row: 1, col: 4, label: 'SIDESTK',  category: 'snare', color: 'brass',   note: 48 }),
    Object.freeze({ id: 'snare_trap',    row: 1, col: 5, label: 'TRAP SN',  category: 'snare', color: 'magenta', note: 49 }),
    Object.freeze({ id: 'snare_lofi',    row: 1, col: 6, label: 'LOFI SN',  category: 'snare', color: 'amber',   note: 50 }),
    Object.freeze({ id: 'snap_noise',    row: 1, col: 7, label: 'SNAP',     category: 'snare', color: 'pink',    note: 51 }),

    // Row 2 (top drum row — 8 Clicks, Hats & Drum Accessory Instruments, cyan/teal/emerald/violet palette)
    Object.freeze({ id: 'hat_closed',    row: 2, col: 0, label: 'CH HAT',   category: 'acc',   color: 'cyan',    note: 52 }),
    Object.freeze({ id: 'hat_open',      row: 2, col: 1, label: 'OP HAT',   category: 'acc',   color: 'teal',    note: 53 }),
    Object.freeze({ id: 'micro_click',   row: 2, col: 2, label: 'CLICK',    category: 'acc',   color: 'white',   note: 54 }),
    Object.freeze({ id: 'shaker',        row: 2, col: 3, label: 'SHAKER',   category: 'acc',   color: 'emerald', note: 55 }),
    Object.freeze({ id: 'tambourine',    row: 2, col: 4, label: 'TAMB',     category: 'acc',   color: 'lime',    note: 56 }),
    Object.freeze({ id: 'woodblock',     row: 2, col: 5, label: 'WOODBLK',  category: 'acc',   color: 'cobalt',  note: 57 }),
    Object.freeze({ id: 'cowbell',       row: 2, col: 6, label: 'COWBELL',  category: 'acc',   color: 'violet',  note: 58 }),
    Object.freeze({ id: 'crash_ride',    row: 2, col: 7, label: 'CRASH',    category: 'acc',   color: 'yellow',  note: 59 }),
  ]);

  /* ── 10 Global Selectable MPE & Classic Kit Presets ── */
  const KITS = Object.freeze([
    Object.freeze({
      id: 'modern_club',
      label: 'Modern Club',
      name: 'Modern Club',
      subtitle: 'Balanced studio punch, clean sub weight & crystalline hats',
      tuningSemitones: 0,
      kickTune: 0,
      snareTune: 0,
      accTune: 0,
      drive: 1.0,
      saturationCurve: 'warm',
      decayScale: 1.0,
      kickDecayScale: 1.0,
      snareDecayScale: 1.0,
      accDecayScale: 1.0,
      filterScale: 1.0,
      toneCutoffHz: 15500,
      punch: 1.08,
      noiseMix: 1.0,
      subBoost: 1.06,
    }),
    Object.freeze({
      id: 'trap_808',
      label: 'Trap 808',
      name: 'Trap 808',
      subtitle: 'Long-glide booming 808 subs, crisp high-tuned snares & rapid hat rolls',
      tuningSemitones: -0.5,
      kickTune: -1.5,
      snareTune: 2.2,
      accTune: 1.0,
      drive: 1.44,
      saturationCurve: 'tape',
      decayScale: 1.12,
      kickDecayScale: 1.42,
      snareDecayScale: 0.90,
      accDecayScale: 0.88,
      filterScale: 1.14,
      toneCutoffHz: 17000,
      punch: 1.18,
      noiseMix: 1.10,
      subBoost: 1.30,
    }),
    Object.freeze({
      id: 'organic_lofi',
      label: 'Organic Lo-Fi',
      name: 'Organic Lo-Fi',
      subtitle: 'Warm dusty tape saturation, damped vintage shells & rolled-off highs',
      tuningSemitones: -2.0,
      kickTune: -1.6,
      snareTune: -2.4,
      accTune: -1.4,
      drive: 1.32,
      saturationCurve: 'lofi',
      decayScale: 0.85,
      kickDecayScale: 0.84,
      snareDecayScale: 0.88,
      accDecayScale: 0.80,
      filterScale: 0.66,
      toneCutoffHz: 5400,
      punch: 0.92,
      noiseMix: 0.88,
      subBoost: 0.98,
    }),
    Object.freeze({
      id: 'industrial_tech',
      label: 'Industrial Tech',
      name: 'Industrial Tech',
      mpe: true,
      subtitle: 'Overdriven techno kicks, biting metallic snares & surgical clicks',
      tuningSemitones: 1.0,
      kickTune: 0.6,
      snareTune: 1.4,
      accTune: 2.0,
      drive: 2.25,
      saturationCurve: 'hard',
      decayScale: 0.94,
      kickDecayScale: 1.05,
      snareDecayScale: 0.96,
      accDecayScale: 0.92,
      filterScale: 1.24,
      toneCutoffHz: 14800,
      punch: 1.32,
      noiseMix: 1.20,
      subBoost: 1.14,
    }),
    Object.freeze({
      id: 'classic_909_trance',
      label: 'Classic 909 Trance [Classic]',
      name: 'Classic 909 Trance [Classic]',
      mpe: false,
      subtitle: 'Punchy 909 festival kicks, crisp open hats & classic trance claps',
      tuningSemitones: 0.5,
      kickTune: 0.4,
      snareTune: 0.8,
      accTune: 1.2,
      drive: 1.22,
      saturationCurve: 'warm',
      decayScale: 0.92,
      kickDecayScale: 0.94,
      snareDecayScale: 0.88,
      accDecayScale: 1.05,
      filterScale: 1.18,
      toneCutoffHz: 16800,
      punch: 1.28,
      noiseMix: 1.12,
      subBoost: 1.15,
    }),
    Object.freeze({
      id: 'classic_808_electro',
      label: 'Classic 808 Electro [Classic]',
      name: 'Classic 808 Electro [Classic]',
      mpe: false,
      subtitle: 'Iconic Roland TR-808 deep sub booms, snappy claps & bright cowbells',
      tuningSemitones: -0.5,
      kickTune: -1.0,
      snareTune: 0.5,
      accTune: 0.0,
      drive: 1.16,
      saturationCurve: 'tape',
      decayScale: 1.16,
      kickDecayScale: 1.38,
      snareDecayScale: 0.86,
      accDecayScale: 0.94,
      filterScale: 1.08,
      toneCutoffHz: 15000,
      punch: 1.12,
      noiseMix: 1.05,
      subBoost: 1.28,
    }),
    Object.freeze({
      id: 'deep_house_groove',
      label: 'Deep House Groove [Classic]',
      name: 'Deep House Groove [Classic]',
      mpe: false,
      subtitle: 'Warm rounded club kicks, swung rimshots & silky shaker tops',
      tuningSemitones: -1.0,
      kickTune: -0.8,
      snareTune: -0.6,
      accTune: 0.4,
      drive: 1.18,
      saturationCurve: 'tape',
      decayScale: 0.90,
      kickDecayScale: 0.92,
      snareDecayScale: 0.84,
      accDecayScale: 0.96,
      filterScale: 0.92,
      toneCutoffHz: 11800,
      punch: 1.06,
      noiseMix: 0.96,
      subBoost: 1.12,
    }),
    Object.freeze({
      id: 'liquid_dnb_break',
      label: 'Liquid DnB Break',
      name: 'Liquid DnB Break',
      mpe: true,
      subtitle: 'Tight pitched-up breakbeat snares, punchy fast kicks & airy MPE hats',
      tuningSemitones: 2.0,
      kickTune: 1.6,
      snareTune: 3.0,
      accTune: 1.8,
      drive: 1.36,
      saturationCurve: 'warm',
      decayScale: 0.72,
      kickDecayScale: 0.68,
      snareDecayScale: 0.74,
      accDecayScale: 0.82,
      filterScale: 1.22,
      toneCutoffHz: 17400,
      punch: 1.26,
      noiseMix: 1.16,
      subBoost: 1.02,
    }),
    Object.freeze({
      id: 'psytrance_punch',
      label: 'Psytrance Punch [Classic]',
      name: 'Psytrance Punch [Classic]',
      mpe: false,
      subtitle: 'Laser-tight psy kicks, fast gated snares & razor-sharp 16th hats',
      tuningSemitones: 1.2,
      kickTune: 0.8,
      snareTune: 1.6,
      accTune: 2.4,
      drive: 1.55,
      saturationCurve: 'hard',
      decayScale: 0.74,
      kickDecayScale: 0.76,
      snareDecayScale: 0.72,
      accDecayScale: 0.70,
      filterScale: 1.30,
      toneCutoffHz: 18000,
      punch: 1.40,
      noiseMix: 1.08,
      subBoost: 1.18,
    }),
    Object.freeze({
      id: 'synthwave_linn',
      label: 'Synthwave Linn [Classic]',
      name: 'Synthwave Linn [Classic]',
      mpe: false,
      subtitle: 'Big 80s gated-reverb snares, fat retro kicks & sparkling vintage rides',
      tuningSemitones: -1.5,
      kickTune: -1.2,
      snareTune: -1.8,
      accTune: -0.6,
      drive: 1.28,
      saturationCurve: 'tape',
      decayScale: 1.18,
      kickDecayScale: 1.04,
      snareDecayScale: 1.38,
      accDecayScale: 1.20,
      filterScale: 0.88,
      toneCutoffHz: 12400,
      punch: 1.22,
      noiseMix: 1.18,
      subBoost: 1.10,
    }),
  ]);

  /* ── Curated Open-Source / CC0 External MPE-Ready Drum Kits for Store & Controller Companion ── */
  const FREE_EXTERNAL_MPE_KITS = Object.freeze([
    Object.freeze({
      id: 'avl-drumkits',
      name: 'AVL Drumkits (Red Zeppelin & Black Pearl)',
      vendor: 'Glen MacArthur / Robin Gareus (x42)',
      license: 'GPL-2.0 / CC-BY-SA-3.0',
      format: 'LV2 / SFZ / Multi-Velocity WAV',
      category: 'Acoustic Drum Kits',
      mpeAxes: ['velocity', 'slideY-filter', 'pitchBend-shell'],
      description: 'Multi-velocity studio acoustic kits with rich snare/hat articulations ready for Push 3 MPE pad mapping.',
      url: 'https://x42-plugins.com/x42/x42-avldrumkits',
      storeId: 'avl-drumkits',
      free: true,
      openSource: true,
    }),
    Object.freeze({
      id: 'drumgizmo-muldjordkit',
      name: 'DrumGizmo MuldjordKit',
      vendor: 'DrumGizmo Project / FreePats',
      license: 'CC-BY-4.0',
      format: 'DrumGizmo XML / SFZ',
      category: 'Multi-Mic Acoustic Kit',
      mpeAxes: ['velocity', 'pressureZ-bleed', 'slideY-mic-blend'],
      description: 'Deeply sampled multi-mic acoustic drum kit with natural cymbal bleed and multi-layer ghost strokes.',
      url: 'https://drumgizmo.org/wiki/doku.php?id=kits:muldjordkit',
      storeId: 'muldjordkit',
      free: true,
      openSource: true,
    }),
    Object.freeze({
      id: 'surrealistic-open-drums',
      name: 'Surrealistic MG-1 / Open Drum Samples',
      vendor: 'FreePats & Open Synth Drum Community',
      license: 'CC0-1.0',
      format: 'SFZ / 24-bit WAV',
      category: 'Analog & Modular Percussion',
      mpeAxes: ['pitchBend-12st', 'slideY-filter', 'pressureZ-drive'],
      description: 'Public-domain analog drum synthesizer hits, modular kicks, zaps, and metallic noise percussion.',
      url: 'https://freepats.zenvoid.org/Percussion/synthesizer-percussion.html',
      storeId: 'freepats-synthesizer-percussion',
      free: true,
      openSource: true,
    }),
    Object.freeze({
      id: 'librewave-karoryfer-drums',
      name: 'LibreWave / Karoryfer Open Drum Collection',
      vendor: 'Karoryfer Samples & Versilian Studios',
      license: 'CC0-1.0',
      format: 'SFZ / FLAC / WAV',
      category: 'Expressive Acoustic & Junk Percussion',
      mpeAxes: ['velocity', 'slideY-damping', 'pressureZ-buzz'],
      description: 'CC0 kits including Big Rusty Drums, Virtuosity Drums, Frankensnare, and Swirly Drums built for expressive playing.',
      url: 'https://www.karoryfer.com/karoryfer-samples',
      storeId: 'big-rusty-drums',
      free: true,
      openSource: true,
    }),
    Object.freeze({
      id: 'membrum-32-pad',
      name: 'Membrum 32-Pad Physical Drum Synth',
      vendor: 'Krate Audio',
      license: 'MIT',
      format: 'CLAP / VST3 / AU',
      category: 'Physical Modeling Drum Synth',
      mpeAxes: ['pitchBend-12st', 'slideY-material', 'pressureZ-excite'],
      description: 'Open-source 32-pad modal/membrane drum synthesizer with per-pad tonal excitation ideal for Push 3.',
      url: 'https://github.com/krateaudio/membrum',
      storeId: 'membrum',
      free: true,
      openSource: true,
    }),
    Object.freeze({
      id: 'chowkick-synth',
      name: 'ChowKick Resonant Kick Synthesizer',
      vendor: 'Chowdhury DSP',
      license: 'BSD-3-Clause',
      format: 'CLAP / VST3 / AU / LV2',
      category: 'Physical Kick Synthesizer',
      mpeAxes: ['pitchBend-12st', 'slideY-pulse', 'pressureZ-nonlinear'],
      description: 'Nonlinear resonant filter physical modeling kick drum synthesizer with expressive bounce and drive.',
      url: 'https://chowdsp.com/products.html#kick',
      storeId: 'chowkick',
      free: true,
      openSource: true,
    }),
  ]);

  /* ── Per-Pad MPE Expression Metadata, Recipe Defaults & Choke Configuration ── */
  const PAD_DSP_META = {
    kick_808:      { bendSemitones: 12, buzzRoll: false, sustainHold: true,  chokeGroup: null,   defaultChoke: 0, releaseFade: 0.14, defaultDecayMs: 950,  defaultFilterHz: 11500, boomHz: 43.65, shimmerHz: 220.00 },
    kick_punch:    { bendSemitones: 12, buzzRoll: false, sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.08, defaultDecayMs: 320,  defaultFilterHz: 12000, boomHz: 51.91, shimmerHz: 246.94 },
    kick_909:      { bendSemitones: 12, buzzRoll: false, sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.08, defaultDecayMs: 360,  defaultFilterHz: 12000, boomHz: 55.00, shimmerHz: 220.00 },
    kick_acoustic: { bendSemitones: 12, buzzRoll: false, sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.07, defaultDecayMs: 300,  defaultFilterHz: 10500, boomHz: 61.74, shimmerHz: 261.63 },
    kick_dist:     { bendSemitones: 12, buzzRoll: false, sustainHold: true,  chokeGroup: null,   defaultChoke: 0, releaseFade: 0.10, defaultDecayMs: 440,  defaultFilterHz: 12500, boomHz: 48.99, shimmerHz: 246.94 },
    kick_sub:      { bendSemitones: 12, buzzRoll: false, sustainHold: true,  chokeGroup: null,   defaultChoke: 0, releaseFade: 0.16, defaultDecayMs: 780,  defaultFilterHz: 950,   boomHz: 36.71, shimmerHz: 196.00 },
    kick_lofi:     { bendSemitones: 12, buzzRoll: false, sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.07, defaultDecayMs: 260,  defaultFilterHz: 3800,  boomHz: 55.00, shimmerHz: 220.00 },
    kick_tech:     { bendSemitones: 12, buzzRoll: false, sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.08, defaultDecayMs: 300,  defaultFilterHz: 12500, boomHz: 50.00, shimmerHz: 261.63 },

    snare_crisp:   { bendSemitones: 12, buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.06, defaultDecayMs: 200,  defaultFilterHz: 15500, boomHz: 69.30, shimmerHz: 392.00 },
    snare_909:     { bendSemitones: 12, buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.06, defaultDecayMs: 220,  defaultFilterHz: 15000, boomHz: 73.42, shimmerHz: 415.30 },
    clap_fat:      { bendSemitones: 7,  buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.06, defaultDecayMs: 260,  defaultFilterHz: 14500, boomHz: 65.41, shimmerHz: 440.00 },
    rimshot:       { bendSemitones: 12, buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.05, defaultDecayMs: 55,   defaultFilterHz: 15500, boomHz: 82.41, shimmerHz: 493.88 },
    sidestick:     { bendSemitones: 12, buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.05, defaultDecayMs: 42,   defaultFilterHz: 14500, boomHz: 82.41, shimmerHz: 523.25 },
    snare_trap:    { bendSemitones: 12, buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.06, defaultDecayMs: 170,  defaultFilterHz: 16000, boomHz: 77.78, shimmerHz: 466.16 },
    snare_lofi:    { bendSemitones: 12, buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.06, defaultDecayMs: 185,  defaultFilterHz: 6200,  boomHz: 65.41, shimmerHz: 349.23 },
    snap_noise:    { bendSemitones: 9,  buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.05, defaultDecayMs: 68,   defaultFilterHz: 15500, boomHz: 87.31, shimmerHz: 587.33 },

    hat_closed:    { bendSemitones: 7,  buzzRoll: true,  sustainHold: true,  chokeGroup: 'hats', defaultChoke: 1, releaseFade: 0.05, defaultDecayMs: 52,   defaultFilterHz: 17500, boomHz: 73.42, shimmerHz: 659.25 },
    hat_open:      { bendSemitones: 7,  buzzRoll: true,  sustainHold: true,  chokeGroup: 'hats', defaultChoke: 1, releaseFade: 0.08, defaultDecayMs: 480,  defaultFilterHz: 17500, boomHz: 73.42, shimmerHz: 659.25 },
    micro_click:   { bendSemitones: 12, buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.03, defaultDecayMs: 22,   defaultFilterHz: 16500, boomHz: 98.00, shimmerHz: 783.99 },
    shaker:        { bendSemitones: 7,  buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.05, defaultDecayMs: 120,  defaultFilterHz: 16500, boomHz: 82.41, shimmerHz: 587.33 },
    tambourine:    { bendSemitones: 7,  buzzRoll: true,  sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.06, defaultDecayMs: 200,  defaultFilterHz: 17500, boomHz: 87.31, shimmerHz: 698.46 },
    woodblock:     { bendSemitones: 12, buzzRoll: false, sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.05, defaultDecayMs: 75,   defaultFilterHz: 15000, boomHz: 92.50, shimmerHz: 587.33 },
    cowbell:       { bendSemitones: 12, buzzRoll: false, sustainHold: false, chokeGroup: null,   defaultChoke: 0, releaseFade: 0.07, defaultDecayMs: 270,  defaultFilterHz: 15500, boomHz: 69.30, shimmerHz: 523.25 },
    crash_ride:    { bendSemitones: 7,  buzzRoll: false, sustainHold: true,  chokeGroup: null,   defaultChoke: 0, releaseFade: 0.14, defaultDecayMs: 1100, defaultFilterHz: 17500, boomHz: 65.41, shimmerHz: 523.25 },
  };

  /* ── Fast Lookup Tables ── */
  const PAD_BY_ID = Object.create(null);
  const PAD_BY_COORD = Object.create(null);
  const PAD_BY_NOTE = Object.create(null);
  for (let i = 0; i < PADS.length; i++) {
    const p = PADS[i];
    PAD_BY_ID[p.id] = p;
    PAD_BY_COORD[p.row + ':' + p.col] = p;
    PAD_BY_NOTE[p.note] = p;
  }

  const KIT_BY_ID = Object.create(null);
  for (let i = 0; i < KITS.length; i++) {
    KIT_BY_ID[KITS[i].id] = KITS[i];
  }

  /* ── Math & Utility Helpers ── */
  function clamp(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return n < lo ? lo : n > hi ? hi : n;
  }

  function lerp(a, b, t) {
    return a + (b - a) * clamp(t, 0, 1);
  }

  function expLerp(a, b, t) {
    const lo = Math.max(1e-4, a);
    const hi = Math.max(1e-4, b);
    return lo * Math.pow(hi / lo, clamp(t, 0, 1));
  }

  function semitonesToRatio(st) {
    return Math.pow(2, Number(st || 0) / 12);
  }

  function safeFreq(ctx, hz) {
    const sr = (ctx && ctx.sampleRate) ? ctx.sampleRate : 48000;
    return clamp(hz, 20, Math.min(20000, sr * 0.45));
  }

  function nowMs() {
    if (typeof performance !== 'undefined' && typeof performance.now === 'function') {
      return performance.now();
    }
    return Date.now();
  }

  function cloneKit(k) {
    return Object.assign({}, k);
  }

  function safeSetParam(param, val, t) {
    if (!param) return;
    try {
      if (typeof param.setValueAtTime === 'function') {
        param.setValueAtTime(val, t);
      } else {
        param.value = val;
      }
    } catch (_) {}
  }

  function safeTargetParam(param, val, t, tau) {
    if (!param) return;
    try {
      if (typeof param.setTargetAtTime === 'function') {
        param.setTargetAtTime(val, t, tau);
      } else if (typeof param.setValueAtTime === 'function') {
        param.setValueAtTime(val, t);
      } else {
        param.value = val;
      }
    } catch (_) {}
  }

  function safeExpRamp(param, val, t) {
    if (!param) return;
    const v = Math.max(0.0001, val);
    try {
      if (typeof param.exponentialRampToValueAtTime === 'function') {
        param.exponentialRampToValueAtTime(v, t);
      } else if (typeof param.linearRampToValueAtTime === 'function') {
        param.linearRampToValueAtTime(v, t);
      } else {
        param.value = v;
      }
    } catch (_) {}
  }

  function safeLinearRamp(param, val, t) {
    if (!param) return;
    try {
      if (typeof param.linearRampToValueAtTime === 'function') {
        param.linearRampToValueAtTime(val, t);
      } else {
        param.value = val;
      }
    } catch (_) {}
  }

  /* ── Waveshaper Curve Generators & Deterministic Noise Buffers ── */
  function buildWaveshaperCurve(kind) {
    const curve = new Float32Array(WAVESHAPER_SAMPLES);
    const n = WAVESHAPER_SAMPLES;
    for (let i = 0; i < n; i++) {
      const x = (i * 2) / (n - 1) - 1; // -1..+1
      if (kind === 'tape') {
        // Warm asymmetric tape saturation with subtle even harmonic bias
        const shifted = x + 0.08 * x * x;
        curve[i] = Math.tanh(shifted * 2.15) / Math.tanh(2.15);
      } else if (kind === 'lofi') {
        // Stepped warm SP-1200 crunch + gentle soft clip
        const q = Math.round(x * 28) / 28;
        const blended = x * 0.45 + q * 0.55;
        curve[i] = Math.tanh(blended * 1.9) / Math.tanh(1.9);
      } else if (kind === 'hard') {
        // Aggressive diode / industrial distortion with crisp harmonic fold
        const k = 4.6;
        const y = Math.tanh(x * k + 0.18 * Math.sin(x * Math.PI * 2));
        curve[i] = clamp(y * 1.05, -1, 1);
      } else if (kind === 'crush') {
        // Quantized lo-fi bit-crush stair-step transfer curve with subtle harmonic edge
        const steps = 10;
        const stepped = Math.round(x * steps) / steps;
        curve[i] = clamp(stepped * 0.92 + Math.tanh(x * 2.2) * 0.08, -1, 1);
      } else {
        // 'warm' — clean musical studio tanh saturation
        curve[i] = Math.tanh(x * 1.55) / Math.tanh(1.55);
      }
    }
    return curve;
  }

  const SHARED_CURVES = {
    warm: buildWaveshaperCurve('warm'),
    tape: buildWaveshaperCurve('tape'),
    lofi: buildWaveshaperCurve('lofi'),
    hard: buildWaveshaperCurve('hard'),
    crush: buildWaveshaperCurve('crush'),
  };

  function buildReverbImpulseBuffer(ctx, durationSec) {
    if (!ctx || typeof ctx.createBuffer !== 'function') return null;
    const sr = ctx.sampleRate || 48000;
    const dur = clamp(durationSec || 1.15, 0.3, 3.0);
    const len = Math.max(2048, Math.floor(sr * dur));
    const channels = 2;
    let buf;
    try {
      buf = ctx.createBuffer(channels, len, sr);
    } catch (_) {
      buf = ctx.createBuffer(1, len, sr);
    }
    const chCount = Math.max(1, Math.min(2, buf.numberOfChannels || 1));
    // Early studio plate/room reflection tap offsets (in seconds)
    const earlyTaps = [0.007, 0.013, 0.019, 0.029, 0.041];
    for (let ch = 0; ch < chCount; ch++) {
      let data;
      try {
        data = buf.getChannelData(ch);
      } catch (_) {
        continue;
      }
      let seed = ch === 0 ? 0x243f6a88 : 0x85a308d3;
      let lp = 0;
      for (let i = 0; i < len; i++) {
        seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
        const white = (seed / 2147483648) - 1.0;
        const u = i / len;
        // Fast warm plate envelope with progressive high-frequency damping
        const env = Math.pow(1 - u, 2.75) * Math.exp(-u * 2.2);
        const dampCoeff = 0.24 + u * 0.56;
        lp = lp + (1 - dampCoeff) * (white - lp);
        data[i] = lp * env * 0.72;
      }
      for (let e = 0; e < earlyTaps.length; e++) {
        const idx = Math.floor((earlyTaps[e] + ch * 0.0023) * sr);
        if (idx > 0 && idx < len) {
          const sign = ((e + ch) % 2 === 0) ? 1 : -1;
          data[idx] = clamp(data[idx] + sign * (0.48 / (e + 1)), -1, 1);
        }
      }
    }
    return buf;
  }

  function buildNoiseBuffer(ctx, durationSec, bright) {
    if (!ctx || typeof ctx.createBuffer !== 'function') return null;
    const sr = ctx.sampleRate || 48000;
    const len = Math.max(1024, Math.floor(sr * durationSec));
    const buf = ctx.createBuffer(1, len, sr);
    const data = buf.getChannelData(0);
    let seed = bright ? 0x9e3779b9 : 0x51a7c0de;
    let prev = 0;
    for (let i = 0; i < len; i++) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      const white = (seed / 2147483648) - 1.0;
      if (bright) {
        // Subtle 1st-order high-emphasis tilt for crisp metallic/cymbal air
        data[i] = clamp(white - prev * 0.42, -1, 1);
        prev = white;
      } else {
        data[i] = white;
      }
    }
    return buf;
  }

  /* ── Create Studio MPE Drum Synthesizer Engine ── */
  function createMpeDrumsEngine() {
    let currentKit = KITS[0]; // 'modern_club'
    let ownAudioCtx = null;
    let connectedAudioCtx = null;
    let defaultDestination = null;
    let masterGainLevel = 0.92;
    let disposed = false;
    let lastHit = null;

    const ctxCache = typeof WeakMap === 'function' ? new WeakMap() : null;
    const activeVoices = new Map(); // padId -> ActiveVoice
    const padStates = Object.create(null);
    const padOverrides = Object.create(null); // padId -> { key: value }
    const listeners = new Map();

    function getDefaultPadParams(padId) {
      const meta = PAD_DSP_META[padId] || {
        defaultDecayMs: 320,
        defaultFilterHz: 12000,
        defaultChoke: 0,
      };
      return {
        // Page 0: TONE & ENV
        tune: 0,
        decay: meta.defaultDecayMs,
        punch: 50,
        filter_freq: meta.defaultFilterHz,
        filter_res: 18,
        drive: 20,
        tone: 0,
        level: 100,
        // Page 1: DRUM BUSS & FX
        boom: 0,
        damp: 15,
        snap: 25,
        pitch_env: 40,
        crush: 0,
        reverb_send: 10,
        delay_send: 0,
        pan: 0,
        // Page 2: MPE & HYPNOMIX
        mpe_pitch: 12,
        mpe_timbre: 80,
        mpe_press: 80,
        vel_sens: 85,
        choke: meta.defaultChoke || 0,
        width: 30,
        hypno_morph: 0,
        reset: 0,
      };
    }

    function loadOverridesFromStorage() {
      try {
        if (!root.localStorage || typeof root.localStorage.getItem !== 'function') return;
        const raw = root.localStorage.getItem(OVERRIDES_STORAGE_KEY);
        if (!raw) return;
        const parsed = JSON.parse(raw);
        if (!parsed || typeof parsed !== 'object') return;
        const keys = Object.keys(parsed);
        for (let i = 0; i < keys.length; i++) {
          const rawId = keys[i];
          const canonId = PAD_ID_ALIASES[rawId] || rawId;
          if (!PAD_BY_ID[canonId]) continue;
          const srcObj = parsed[rawId];
          if (!srcObj || typeof srcObj !== 'object') continue;
          const clean = Object.create(null);
          const pKeys = Object.keys(srcObj);
          for (let j = 0; j < pKeys.length; j++) {
            const pk = pKeys[j];
            if (pk === 'reset') continue;
            const spec = EDITOR_PARAM_BY_KEY[pk];
            if (!spec) continue;
            let v = clamp(srcObj[pk], spec.min, spec.max);
            if (pk === 'choke') v = Math.round(v);
            clean[pk] = v;
          }
          if (Object.keys(clean).length > 0) {
            padOverrides[canonId] = clean;
          }
        }
      } catch (_) {}
    }

    /* Turning a drum-editor knob calls setPadParam on every tick. Writing storage each time is a
       synchronous disk hit while the pads are being played, so save once the knob comes to rest. */
    let persistTimer = null;
    function flushPersistOverrides() {
      if (persistTimer == null) return;
      clearTimeout(persistTimer);
      persistTimer = null;
      persistOverridesToStorage();
    }
    function schedulePersistOverrides() {
      if (typeof setTimeout !== 'function') {
        persistOverridesToStorage();
        return;
      }
      if (persistTimer != null) return;
      persistTimer = setTimeout(() => {
        persistTimer = null;
        persistOverridesToStorage();
      }, 250);
      if (persistTimer && typeof persistTimer.unref === 'function') {
        try { persistTimer.unref(); } catch (_) {}
      }
    }

    function persistOverridesToStorage() {
      if (persistTimer != null) {
        clearTimeout(persistTimer);
        persistTimer = null;
      }
      try {
        if (!root.localStorage || typeof root.localStorage.setItem !== 'function') return;
        const plain = {};
        const ids = Object.keys(padOverrides);
        for (let i = 0; i < ids.length; i++) {
          const ov = padOverrides[ids[i]];
          if (ov && Object.keys(ov).length > 0) {
            plain[ids[i]] = Object.assign({}, ov);
          }
        }
        root.localStorage.setItem(OVERRIDES_STORAGE_KEY, JSON.stringify(plain));
      } catch (_) {}
    }

    loadOverridesFromStorage();

    for (let i = 0; i < PADS.length; i++) {
      const p = PADS[i];
      padStates[p.id] = {
        id: p.id,
        row: p.row,
        col: p.col,
        label: p.label,
        category: p.category,
        color: p.color,
        note: p.note,
        active: false,
        velocity: 0,
        pitchBend: 0,
        slideY: 0.5,
        pressureZ: 0,
        buzzActive: false,
        buzzRateHz: 0,
        triggerCount: 0,
        lastTriggeredAt: 0,
      };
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

    function emit(ev, payload) {
      const set = listeners.get(ev);
      if (set) {
        set.forEach((fn) => {
          try { fn(payload); } catch (_) {}
        });
      }
      if (typeof root.dispatchEvent === 'function' && typeof root.CustomEvent === 'function') {
        try {
          root.dispatchEvent(new root.CustomEvent('hx:mpe-drums:' + ev, { detail: payload }));
        } catch (_) {}
      }
    }

    function getPadByCoords(row, col) {
      const r = Number(row);
      const c = Number(col);
      if (!Number.isInteger(r) || !Number.isInteger(c)) return null;
      return PAD_BY_COORD[r + ':' + c] || null;
    }

    function getPadById(id) {
      if (typeof id !== 'string') return null;
      const raw = id.trim().toLowerCase();
      const key = PAD_ID_ALIASES[raw] || raw;
      return PAD_BY_ID[key] || null;
    }

    function getPadByNote(note) {
      const n = Number(note);
      if (!Number.isInteger(n)) return null;
      return PAD_BY_NOTE[n] || null;
    }

    function resolvePad(padOrId) {
      if (padOrId == null) return null;
      if (typeof padOrId === 'string') {
        return getPadById(padOrId);
      }
      if (typeof padOrId === 'number') {
        if (Number.isInteger(padOrId) && padOrId >= 0 && padOrId < PADS.length) {
          return PADS[padOrId];
        }
        return getPadByNote(padOrId);
      }
      if (typeof padOrId === 'object') {
        if (typeof padOrId.id === 'string') {
          const byId = getPadById(padOrId.id);
          if (byId) return byId;
        }
        if (padOrId.row != null && padOrId.col != null) {
          const byCoord = getPadByCoords(padOrId.row, padOrId.col);
          if (byCoord) return byCoord;
        }
        if (padOrId.note != null) {
          const byNote = getPadByNote(padOrId.note);
          if (byNote) return byNote;
        }
      }
      return null;
    }

    function hasWebAudio() {
      if (connectedAudioCtx || ownAudioCtx) return true;
      const AC = root.AudioContext || root.webkitAudioContext;
      return typeof AC === 'function';
    }

    /* Safari parks a context as "interrupted" (a call, the lid, another app taking the output), not
       "suspended", and resume() answers with a promise whose rejection a try/catch never sees. */
    function wakeContext(c) {
      if (!c || typeof c.resume !== 'function') return;
      if (typeof c.state !== 'string' || c.state === 'running' || c.state === 'closed') return;
      try {
        const p = c.resume();
        if (p && typeof p.catch === 'function') p.catch(() => {});
      } catch (_) {}
    }

    function isClosedContext(c) {
      return !!c && c.state === 'closed';
    }

    /* A frozen clock (suspended / interrupted / closed) piles every hit onto one instant */
    function isContextRunning(c) {
      return !!c && (typeof c.state !== 'string' || c.state === 'running');
    }

    function ensureContext(opts) {
      if (disposed) return null;
      if (opts && opts.audioCtx) {
        const externalCtx = opts.audioCtx;
        wakeContext(externalCtx);
        return externalCtx;
      }
      if (opts && opts.destination && opts.destination.context) {
        const destCtx = opts.destination.context;
        wakeContext(destCtx);
        return destCtx;
      }
      /* A closed context never plays again: forget it so this hit can use a live one */
      if (isClosedContext(connectedAudioCtx)) connectedAudioCtx = null;
      if (isClosedContext(ownAudioCtx)) ownAudioCtx = null;
      if (connectedAudioCtx) {
        wakeContext(connectedAudioCtx);
        return connectedAudioCtx;
      }
      if (defaultDestination && defaultDestination.context && !isClosedContext(defaultDestination.context)) {
        const defCtx = defaultDestination.context;
        wakeContext(defCtx);
        return defCtx;
      }
      if (ownAudioCtx) {
        wakeContext(ownAudioCtx);
        return ownAudioCtx;
      }
      const AC = root.AudioContext || root.webkitAudioContext;
      if (typeof AC !== 'function') return null;
      try {
        try { ownAudioCtx = new AC({ latencyHint: 'interactive' }); } catch (_) { ownAudioCtx = new AC(); }
        return ownAudioCtx;
      } catch (_) {
        return null;
      }
    }

    function getContextResources(ctx) {
      if (!ctx) return null;
      if (ctxCache && ctxCache.has(ctx)) {
        return ctxCache.get(ctx);
      }

      const noiseWhite = buildNoiseBuffer(ctx, 1.5, false);
      const noiseBright = buildNoiseBuffer(ctx, 1.2, true);
      const reverbIR = buildReverbImpulseBuffer(ctx, 1.15);

      // Default per-context output bus with gentle dynamics limiter -> ctx.destination
      let defaultBus = null;
      let defaultGain = null;
      if (typeof ctx.createGain === 'function' && ctx.destination) {
        defaultBus = ctx.createGain();
        defaultBus.gain.value = 1.0;
        defaultGain = ctx.createGain();
        defaultGain.gain.value = masterGainLevel;

        if (typeof ctx.createDynamicsCompressor === 'function') {
          const limiter = ctx.createDynamicsCompressor();
          limiter.threshold.value = -2.5;
          limiter.knee.value = 6.0;
          limiter.ratio.value = 10.0;
          limiter.attack.value = 0.002;
          limiter.release.value = 0.075;
          defaultBus.connect(limiter);
          limiter.connect(defaultGain);
        } else {
          defaultBus.connect(defaultGain);
        }
        defaultGain.connect(ctx.destination);
      }

      const sendBusByDest = typeof WeakMap === 'function' ? new WeakMap() : null;
      const res = { noiseWhite, noiseBright, reverbIR, defaultBus, defaultGain, sendBusByDest };
      if (ctxCache) ctxCache.set(ctx, res);
      return res;
    }

    function getSendBuses(ctx, res, destNode) {
      if (!ctx || !res || !destNode || typeof ctx.createGain !== 'function') return null;
      if (res.sendBusByDest && res.sendBusByDest.has(destNode)) {
        return res.sendBusByDest.get(destNode);
      }

      // 1. Short Algorithmic Plate / Room Reverb Send Bus -> destNode
      const reverbIn = ctx.createGain();
      reverbIn.gain.value = 1.0;
      const reverbReturn = ctx.createGain();
      reverbReturn.gain.value = 0.72;

      let reverbTailOut = reverbIn;
      if (typeof ctx.createConvolver === 'function' && res.reverbIR) {
        try {
          const conv = ctx.createConvolver();
          conv.buffer = res.reverbIR;
          reverbIn.connect(conv);
          reverbTailOut = conv;
        } catch (_) {
          reverbTailOut = reverbIn;
        }
      } else if (typeof ctx.createDelay === 'function') {
        // Lightweight multi-tap diffused room fallback when ConvolverNode is absent
        const tapA = ctx.createDelay(0.25);
        const tapB = ctx.createDelay(0.25);
        tapA.delayTime.value = 0.031;
        tapB.delayTime.value = 0.057;
        const fbA = ctx.createGain();
        const fbB = ctx.createGain();
        fbA.gain.value = 0.34;
        fbB.gain.value = 0.28;
        const sum = ctx.createGain();
        sum.gain.value = 0.6;
        reverbIn.connect(tapA);
        reverbIn.connect(tapB);
        tapA.connect(fbA);
        fbA.connect(tapB);
        tapB.connect(fbB);
        fbB.connect(tapA);
        tapA.connect(sum);
        tapB.connect(sum);
        reverbTailOut = sum;
      }

      if (typeof ctx.createBiquadFilter === 'function') {
        const revDamp = ctx.createBiquadFilter();
        revDamp.type = 'lowpass';
        revDamp.frequency.value = safeFreq(ctx, 6800);
        revDamp.Q.value = 0.7;
        reverbTailOut.connect(revDamp);
        revDamp.connect(reverbReturn);
      } else {
        reverbTailOut.connect(reverbReturn);
      }
      reverbReturn.connect(destNode);

      // 2. Stereo Slap / Dub Feedback Delay Send Bus -> destNode
      const delayIn = ctx.createGain();
      delayIn.gain.value = 1.0;
      const delayReturn = ctx.createGain();
      delayReturn.gain.value = 0.68;

      if (typeof ctx.createDelay === 'function') {
        const bpm = (HX.S && HX.S.session && Number(HX.S.session.tempo) >= 40) ? clamp((HX.grid && HX.grid.playedTempo ? HX.grid.playedTempo() : HX.S.session.tempo), 40, 240) : 120;
        const beatSec = 60 / bpm;
        const timeL = clamp(beatSec * 0.375, 0.08, 0.45); // dotted-16th slap
        const timeR = clamp(beatSec * 0.5,   0.11, 0.65); // eighth-note stereo dub

        const delL = ctx.createDelay(1.0);
        const delR = ctx.createDelay(1.0);
        delL.delayTime.value = timeL;
        delR.delayTime.value = timeR;

        const fbL = ctx.createGain();
        const fbR = ctx.createGain();
        fbL.gain.value = 0.36;
        fbR.gain.value = 0.34;

        let fbToneL = delL;
        let fbToneR = delR;
        if (typeof ctx.createBiquadFilter === 'function') {
          const dubFltL = ctx.createBiquadFilter();
          dubFltL.type = 'lowpass';
          dubFltL.frequency.value = safeFreq(ctx, 3200);
          dubFltL.Q.value = 0.8;
          delL.connect(dubFltL);
          fbToneL = dubFltL;

          const dubFltR = ctx.createBiquadFilter();
          dubFltR.type = 'lowpass';
          dubFltR.frequency.value = safeFreq(ctx, 2900);
          dubFltR.Q.value = 0.8;
          delR.connect(dubFltR);
          fbToneR = dubFltR;
        }

        // Cross-feedback stereo ping-pong dub path
        delayIn.connect(delL);
        delayIn.connect(delR);
        fbToneL.connect(fbL);
        fbL.connect(delR);
        fbToneR.connect(fbR);
        fbR.connect(delL);

        if (typeof ctx.createChannelMerger === 'function') {
          const merger = ctx.createChannelMerger(2);
          fbToneL.connect(merger, 0, 0);
          fbToneR.connect(merger, 0, 1);
          merger.connect(delayReturn);
        } else {
          fbToneL.connect(delayReturn);
          fbToneR.connect(delayReturn);
        }
      } else {
        delayIn.connect(delayReturn);
      }
      delayReturn.connect(destNode);

      const buses = { reverbIn, reverbReturn, delayIn, delayReturn, destination: destNode };
      if (res.sendBusByDest) res.sendBusByDest.set(destNode, buses);
      return buses;
    }

    function resolveOutputNode(ctx, res, opts) {
      if (opts && opts.destination) {
        if (!opts.destination.context || opts.destination.context === ctx) {
          return opts.destination;
        }
      }
      if (defaultDestination && (!defaultDestination.context || defaultDestination.context === ctx)) {
        return defaultDestination;
      }
      if (res && res.defaultBus) return res.defaultBus;
      return ctx ? ctx.destination : null;
    }

    /* ── Kit Global Parameter Helpers ── */
    function kitTuneRatio(kit, category) {
      let st = kit.tuningSemitones || 0;
      if (category === 'kick') st += (kit.kickTune || 0);
      else if (category === 'snare') st += (kit.snareTune || 0);
      else st += (kit.accTune || 0);
      return semitonesToRatio(st);
    }

    function kitDecayMult(kit, category) {
      let d = kit.decayScale || 1.0;
      if (category === 'kick') d *= (kit.kickDecayScale || 1.0);
      else if (category === 'snare') d *= (kit.snareDecayScale || 1.0);
      else d *= (kit.accDecayScale || 1.0);
      return clamp(d, 0.35, 2.5);
    }

    /* ── Voice Node Creation Helpers (tracking all live MPE + Sound Editor AudioParams) ── */
    function computeFilterBounds(kit, toneMinHz, toneMaxHz, params) {
      const kitCap = kit ? (kit.toneCutoffHz || 15500) : 15500;
      const filterScale = kit ? (kit.filterScale || 1.0) : 1.0;
      const userFreq = params && Number.isFinite(params.filter_freq) ? clamp(params.filter_freq, 80, 18000) : toneMaxHz;
      // Scale tone window cleanly around user's edited filter_freq cutoff
      const effMax = clamp(Math.min(kitCap, userFreq * filterScale), 80, 18500);
      const ratio = clamp(toneMinHz / Math.max(100, toneMaxHz), 0.08, 0.65);
      const effMin = clamp(effMax * ratio, 60, effMax);
      return { effMin, effMax };
    }

    function computeFilterQ(params, pressureZ) {
      const resPct = params && Number.isFinite(params.filter_res) ? clamp(params.filter_res, 0, 100) : 18;
      const qBase = 0.55 + Math.pow(resPct / 100, 1.55) * 11.5;
      return clamp(qBase + (pressureZ || 0) * 0.45, 0.5, 14.0);
    }

    function computeDampHz(ctx, params) {
      const dampPct = params && Number.isFinite(params.damp) ? clamp(params.damp, 0, 100) : 15;
      return safeFreq(ctx, expLerp(20000, 1150, dampPct / 100));
    }

    function createVoiceStage(ctx, res, destNode, kit, slideY, pressureZ, baseDrive, toneMinHz, toneMaxHz, params) {
      // Full Studio Signal Chain:
      // voiceIn -> driveGain -> analog WaveShaper -> postDriveGain
      //   -> [parallel bit-crush stage] -> toneFilter (filter_freq + filter_res)
      //   -> tiltLowShelf -> tiltHighShelf (tone) -> dampFilter (damp)
      //   -> levelGain (level) -> [Haas stereo width] -> panNode (pan)
      //   -> masterEnvGain -> destNode + reverbSendGain -> reverbBus + delaySendGain -> delayBus
      const p = params || getDefaultPadParams('kick_808');
      const voiceIn = ctx.createGain();
      voiceIn.gain.value = 1.0;

      const driveGain = ctx.createGain();
      const postDriveGain = ctx.createGain();
      const totalDrive = computeDriveAmount(kit, baseDrive, slideY, pressureZ, p);
      driveGain.gain.value = totalDrive;
      postDriveGain.gain.value = computeMakeupGain(totalDrive);

      let shaper = null;
      if (typeof ctx.createWaveShaper === 'function') {
        shaper = ctx.createWaveShaper();
        shaper.curve = SHARED_CURVES[kit.saturationCurve] || SHARED_CURVES.warm;
        shaper.oversample = '2x';
      }

      voiceIn.connect(driveGain);
      if (shaper) {
        driveGain.connect(shaper);
        shaper.connect(postDriveGain);
      } else {
        driveGain.connect(postDriveGain);
      }

      // Parallel Lo-Fi Bit-Crush Waveshaper Stage (crush: 0..100%)
      let crushDryGain = null;
      let crushWetGain = null;
      let postCrushOut = postDriveGain;
      if (typeof ctx.createWaveShaper === 'function') {
        const crushAmt = clamp((p.crush || 0) / 100, 0, 1);
        crushDryGain = ctx.createGain();
        crushWetGain = ctx.createGain();
        crushDryGain.gain.value = 1.0 - crushAmt * 0.48;
        crushWetGain.gain.value = crushAmt * 0.85;
        const crushShaper = ctx.createWaveShaper();
        crushShaper.curve = SHARED_CURVES.crush;
        crushShaper.oversample = 'none';
        const crushSum = ctx.createGain();
        crushSum.gain.value = 1.0;

        postDriveGain.connect(crushDryGain);
        postDriveGain.connect(crushShaper);
        crushShaper.connect(crushWetGain);
        crushDryGain.connect(crushSum);
        crushWetGain.connect(crushSum);
        postCrushOut = crushSum;
      }

      // Primary Voice Filter (filter_freq + filter_res + slideY + pressureZ)
      const toneFilter = ctx.createBiquadFilter();
      toneFilter.type = 'lowpass';
      const bounds = computeFilterBounds(kit, toneMinHz, toneMaxHz, p);
      toneFilter.frequency.value = safeFreq(ctx, expLerp(bounds.effMin, bounds.effMax, slideY) + pressureZ * 650);
      toneFilter.Q.value = computeFilterQ(p, pressureZ);
      postCrushOut.connect(toneFilter);

      // Tilt Shelf EQ (tone: -100..+100%, dark <-> bright)
      const toneTilt = clamp((p.tone || 0) / 100, -1, 1);
      const tiltLow = ctx.createBiquadFilter();
      tiltLow.type = 'lowshelf';
      tiltLow.frequency.value = 320;
      if (tiltLow.gain) tiltLow.gain.value = -toneTilt * 6.0;

      const tiltHigh = ctx.createBiquadFilter();
      tiltHigh.type = 'highshelf';
      tiltHigh.frequency.value = 2600;
      if (tiltHigh.gain) tiltHigh.gain.value = toneTilt * 8.0;

      // Gentle High-Frequency LPF Damping (damp: 0..100%)
      const dampFilter = ctx.createBiquadFilter();
      dampFilter.type = 'lowpass';
      dampFilter.frequency.value = computeDampHz(ctx, p);
      dampFilter.Q.value = 0.6;

      // Per-Pad Output Level (level: 0..125%)
      const levelGain = ctx.createGain();
      levelGain.gain.value = clamp((p.level == null ? 100 : p.level) / 100, 0, 1.25);

      toneFilter.connect(tiltLow);
      tiltLow.connect(tiltHigh);
      tiltHigh.connect(dampFilter);
      dampFilter.connect(levelGain);

      // Stereo Width Haas Micro-Delay Spread (width: 0..100%)
      let widthDelayR = null;
      let postWidthOut = levelGain;
      if (
        typeof ctx.createDelay === 'function' &&
        typeof ctx.createChannelMerger === 'function' &&
        (p.width || 0) > 0
      ) {
        const wNorm = clamp((p.width || 0) / 100, 0, 1);
        widthDelayR = ctx.createDelay(0.03);
        widthDelayR.delayTime.value = clamp(wNorm * 0.011, 0, 0.012);
        const widthMerger = ctx.createChannelMerger(2);
        levelGain.connect(widthMerger, 0, 0);
        levelGain.connect(widthDelayR);
        widthDelayR.connect(widthMerger, 0, 1);
        postWidthOut = widthMerger;
      }

      // Stereo Panning (pan: -100..+100%)
      let panNode = null;
      let postPanOut = postWidthOut;
      if (typeof ctx.createStereoPanner === 'function') {
        panNode = ctx.createStereoPanner();
        if (panNode.pan) panNode.pan.value = clamp((p.pan || 0) / 100, -1, 1);
        postWidthOut.connect(panNode);
        postPanOut = panNode;
      }

      const masterEnvGain = ctx.createGain();
      masterEnvGain.gain.value = 1.0;
      postPanOut.connect(masterEnvGain);
      if (destNode) masterEnvGain.connect(destNode);

      // Built-In Algorithmic Plate/Room Reverb & Stereo Slap/Dub Delay Sends
      let reverbSendGain = null;
      let delaySendGain = null;
      const sendBuses = getSendBuses(ctx, res, destNode);
      if (sendBuses) {
        reverbSendGain = ctx.createGain();
        reverbSendGain.gain.value = clamp((p.reverb_send || 0) / 100, 0, 1) * 0.65;
        masterEnvGain.connect(reverbSendGain);
        reverbSendGain.connect(sendBuses.reverbIn);

        delaySendGain = ctx.createGain();
        delaySendGain.gain.value = clamp((p.delay_send || 0) / 100, 0, 1) * 0.62;
        masterEnvGain.connect(delaySendGain);
        delaySendGain.connect(sendBuses.delayIn);
      }

      return {
        voiceIn,
        driveGain,
        shaper,
        postDriveGain,
        crushDryGain,
        crushWetGain,
        toneFilter,
        tiltLow,
        tiltHigh,
        dampFilter,
        levelGain,
        widthDelayR,
        panNode,
        masterEnvGain,
        reverbSendGain,
        delaySendGain,
        baseDrive,
        rawToneMinHz: toneMinHz,
        rawToneMaxHz: toneMaxHz,
        toneMinHz: bounds.effMin,
        toneMaxHz: bounds.effMax,
      };
    }

    function computeDriveAmount(kit, baseDrive, slideY, pressureZ, params) {
      const kDrive = kit ? (kit.drive || 1.0) : 1.0;
      const drivePct = params && Number.isFinite(params.drive) ? clamp(params.drive, 0, 100) : 20;
      // 20% = 1.0 neutral studio glue; 0% = clean 0.62; 100% = rich 2.85 analog overdrive
      const userDriveMult = 0.62 + (drivePct / 100) * 2.23;
      // Slide Y adds musical brightness/saturation; Pressure Z blooms rich drive
      const slideBoost = 0.75 + slideY * 0.65;
      const pressBoost = 1.0 + pressureZ * 1.15;
      return clamp(baseDrive * kDrive * userDriveMult * slideBoost * pressBoost, 0.45, 7.5);
    }

    function computeMakeupGain(driveAmt) {
      // Gentle gain compensation so increasing drive thickens without clipping output
      return clamp(1.0 / Math.pow(Math.max(1.0, driveAmt), 0.46), 0.34, 1.18);
    }

    function addPitchOsc(voice, ctx, dest, t, opts) {
      const osc = ctx.createOscillator();
      osc.type = opts.wave || 'sine';
      const rawStart = Math.max(20, opts.fStart);
      const rawEnd = Math.max(20, opts.fEnd);
      const pitchEnvPct = voice.params && Number.isFinite(voice.params.pitch_env) ? voice.params.pitch_env : 40;
      const pitchEnvScale = opts.ignorePitchEnv ? 1.0 : clamp(pitchEnvPct / 40, 0, 2.5);
      const scaledStart = (Math.abs(rawStart - rawEnd) > 0.5 && pitchEnvScale !== 1.0)
        ? rawEnd * Math.pow(rawStart / rawEnd, pitchEnvScale)
        : rawStart;
      const fStart = safeFreq(ctx, scaledStart);
      const fEnd = safeFreq(ctx, rawEnd);
      const pitchDur = Math.max(0.004, opts.pitchDur || 0.04);
      const ampDur = Math.max(0.01, opts.ampDur || 0.25);
      const holdDur = Math.max(ampDur, opts.holdDur || ampDur);
      const gainAmt = Math.max(0.0001, opts.gain || 0.5);
      const baseDetune = opts.baseDetune || 0;
      const bendScale = opts.bendScale == null ? 1.0 : opts.bendScale;
      const tuneCents = voice.tuneCents || 0;

      safeSetParam(osc.frequency, fStart, t);
      if (Math.abs(fStart - fEnd) > 0.5) {
        safeExpRamp(osc.frequency, fEnd, t + pitchDur);
      }
      const initDetune = baseDetune + tuneCents + voice.pitchBend * voice.bendSemitones * 100 * bendScale;
      safeSetParam(osc.detune, initDetune, t);

      const g = ctx.createGain();
      if (opts.attack && opts.attack > 0.001) {
        safeSetParam(g.gain, 0.0001, t);
        safeLinearRamp(g.gain, gainAmt, t + opts.attack);
      } else {
        safeSetParam(g.gain, gainAmt, t);
      }
      safeExpRamp(g.gain, 0.0001, t + ampDur);
      safeLinearRamp(g.gain, 0, t + holdDur + 0.015);

      osc.connect(g);
      g.connect(dest);

      const stopTime = t + holdDur + 0.04;
      osc.start(t);
      osc.stop(stopTime);

      voice.oscHandles.push({ node: osc, baseDetuneCents: baseDetune, bendScale });
      voice.stopNodes.push(osc);
      if (stopTime > voice.stopAt) voice.stopAt = stopTime;
      return { osc, gain: g };
    }

    function addNoiseLayer(voice, ctx, buffer, dest, t, opts) {
      if (!buffer) return null;
      const src = ctx.createBufferSource();
      src.buffer = buffer;
      if (opts.loop) src.loop = true;

      const filter = ctx.createBiquadFilter();
      filter.type = opts.filterType || 'bandpass';
      const fMin = safeFreq(ctx, opts.slideFreqMin != null ? opts.slideFreqMin : opts.freq);
      const fMax = safeFreq(ctx, opts.slideFreqMax != null ? opts.slideFreqMax : opts.freq);
      const startFreq = safeFreq(ctx, expLerp(fMin, fMax, voice.slideY));
      safeSetParam(filter.frequency, startFreq, t);
      if (opts.q != null) filter.Q.value = opts.q;
      const fBendScale = opts.bendScale || 0;
      if (fBendScale !== 0) {
        const tuneCents = voice.tuneCents || 0;
        safeSetParam(filter.detune, (tuneCents + voice.pitchBend * voice.bendSemitones * 100) * fBendScale, t);
      }

      const env = ctx.createGain();
      const baseGain = Math.max(0.0001, opts.gain || 0.4);
      const slideMinMult = opts.slideMinMult == null ? 1.0 : opts.slideMinMult;
      const slideMaxMult = opts.slideMaxMult == null ? 1.0 : opts.slideMaxMult;
      const effGain = Math.max(0.0001, baseGain * lerp(slideMinMult, slideMaxMult, voice.slideY));

      const startAt = t + (opts.delay || 0);
      const dur = Math.max(0.008, opts.dur || 0.12);
      const holdDur = Math.max(dur, opts.holdDur || dur);

      if (opts.attack && opts.attack > 0.001) {
        safeSetParam(env.gain, 0.0001, startAt);
        safeLinearRamp(env.gain, effGain, startAt + opts.attack);
      } else {
        safeSetParam(env.gain, effGain, startAt);
      }
      safeExpRamp(env.gain, 0.0001, startAt + dur);
      safeLinearRamp(env.gain, 0, startAt + holdDur + 0.015);

      // Optional dynamic wire/level trim node so continuous slideY works cleanly without colliding with env ramp
      const trim = ctx.createGain();
      trim.gain.value = lerp(slideMinMult, slideMaxMult, voice.slideY);
      // Re-normalize env peak when trim handles slide scaling
      if (slideMinMult !== 1.0 || slideMaxMult !== 1.0) {
        if (opts.attack && opts.attack > 0.001) {
          safeSetParam(env.gain, 0.0001, startAt);
          safeLinearRamp(env.gain, baseGain, startAt + opts.attack);
        } else {
          safeSetParam(env.gain, baseGain, startAt);
        }
        safeExpRamp(env.gain, 0.0001, startAt + dur);
        safeLinearRamp(env.gain, 0, startAt + holdDur + 0.015);
        voice.wireGainHandles.push({ node: trim, baseGain: 1.0, slideMinMult, slideMaxMult });
      }

      src.connect(filter);
      filter.connect(env);
      env.connect(trim);
      trim.connect(dest);

      if (opts.morphOpenTail && voice.sustainGain) {
        const openNoiseEnv = ctx.createGain();
        safeSetParam(openNoiseEnv.gain, baseGain * 0.78, startAt);
        safeExpRamp(openNoiseEnv.gain, 0.0001, startAt + holdDur);
        safeLinearRamp(openNoiseEnv.gain, 0, startAt + holdDur + 0.02);
        filter.connect(openNoiseEnv);
        openNoiseEnv.connect(voice.sustainGain);
      }

      const stopTime = startAt + holdDur + 0.04;
      src.start(startAt, opts.offset || 0);
      src.stop(stopTime);

      voice.filterHandles.push({
        node: filter,
        slideFreqMin: fMin,
        slideFreqMax: fMax,
        bendScale: fBendScale,
        pressureBoostHz: opts.pressureBoostHz || 0,
      });
      voice.stopNodes.push(src);
      if (stopTime > voice.stopAt) voice.stopAt = stopTime;
      return { src, filter, env, trim };
    }

    function addMetallicCluster(voice, ctx, dest, t, opts) {
      // Classic 6-oscillator inharmonic metallic FM/square cluster (TR-808/909 + FM shimmer)
      const ratios = opts.ratios || [205.3, 304.4, 369.6, 522.7, 540.0, 800.0];
      const scale = opts.freqScale || 1.0;
      const dur = Math.max(0.02, opts.dur || 0.25);
      const holdDur = Math.max(dur, opts.holdDur || dur);
      const gainAmt = Math.max(0.0001, opts.gain || 0.28);
      const wave = opts.wave || 'square';
      const bendScale = opts.bendScale == null ? 0.85 : opts.bendScale;

      const clusterBus = ctx.createGain();
      clusterBus.gain.value = 1.0 / Math.sqrt(ratios.length);

      // Optional FM modulator adding real cymbal shimmer
      let fmMod = null;
      let fmDepth = null;
      if (opts.fmIndex && opts.fmIndex > 0) {
        fmMod = ctx.createOscillator();
        fmMod.type = 'sine';
        safeSetParam(fmMod.frequency, safeFreq(ctx, (opts.fmFreq || 1340) * scale), t);
        fmDepth = ctx.createGain();
        fmDepth.gain.value = opts.fmIndex * (0.65 + voice.slideY * 0.75);
        fmMod.connect(fmDepth);
        fmMod.start(t);
        fmMod.stop(t + holdDur + 0.05);
        voice.stopNodes.push(fmMod);
      }

      for (let i = 0; i < ratios.length; i++) {
        const osc = ctx.createOscillator();
        osc.type = (i % 2 === 0) ? wave : (opts.altWave || wave);
        safeSetParam(osc.frequency, safeFreq(ctx, ratios[i] * scale), t);
        const detune = (i - 2.5) * 4 + (voice.tuneCents || 0) + voice.pitchBend * voice.bendSemitones * 100 * bendScale;
        safeSetParam(osc.detune, detune, t);
        if (fmDepth) fmDepth.connect(osc.frequency);
        osc.connect(clusterBus);
        osc.start(t);
        osc.stop(t + holdDur + 0.04);
        voice.oscHandles.push({ node: osc, baseDetuneCents: (i - 2.5) * 4, bendScale });
        voice.stopNodes.push(osc);
      }

      const hpf = ctx.createBiquadFilter();
      hpf.type = 'highpass';
      const hpMin = safeFreq(ctx, opts.hpMin || 4500);
      const hpMax = safeFreq(ctx, opts.hpMax || 7200);
      safeSetParam(hpf.frequency, safeFreq(ctx, expLerp(hpMax, hpMin, voice.slideY)), t);
      hpf.Q.value = opts.hpQ || 0.9;

      const bpf = ctx.createBiquadFilter();
      bpf.type = 'bandpass';
      const bpMin = safeFreq(ctx, opts.bpMin || 6800);
      const bpMax = safeFreq(ctx, opts.bpMax || 11500);
      safeSetParam(bpf.frequency, safeFreq(ctx, expLerp(bpMin, bpMax, voice.slideY)), t);
      bpf.Q.value = opts.bpQ || 1.25;

      const env = ctx.createGain();
      safeSetParam(env.gain, gainAmt, t);
      safeExpRamp(env.gain, 0.0001, t + dur);
      safeLinearRamp(env.gain, 0, t + holdDur + 0.015);

      clusterBus.connect(hpf);
      hpf.connect(bpf);
      bpf.connect(env);
      env.connect(dest);

      // Optional live morphing open-tail parallel gate (for Closed Hat -> Open Hat slideY morph!)
      let sustainGain = null;
      if (opts.morphOpenTail) {
        const openEnv = ctx.createGain();
        safeSetParam(openEnv.gain, gainAmt * 0.82, t);
        safeExpRamp(openEnv.gain, 0.0001, t + holdDur);
        safeLinearRamp(openEnv.gain, 0, t + holdDur + 0.02);

        sustainGain = ctx.createGain();
        const openAmt = clamp((voice.slideY - 0.25) / 0.75, 0, 1);
        sustainGain.gain.value = openAmt * openAmt * 0.95;

        bpf.connect(openEnv);
        openEnv.connect(sustainGain);
        sustainGain.connect(dest);
        voice.sustainGain = sustainGain;
      }

      voice.filterHandles.push({
        node: bpf,
        slideFreqMin: bpMin,
        slideFreqMax: bpMax,
        bendScale: 0.45,
        pressureBoostHz: 800,
      });
      if (t + holdDur + 0.05 > voice.stopAt) voice.stopAt = t + holdDur + 0.05;
      return { clusterBus, hpf, bpf, env, sustainGain };
    }

    /* ── 24 Distinct Studio-Grade Drum Voice Recipes ── */
    function synthesizeVoice(voice, ctx, res, destNode, kit, t, isBuzzStroke) {
      const pad = voice.pad;
      const id = pad.id;
      const meta = PAD_DSP_META[id] || { defaultDecayMs: 320, defaultFilterHz: 12000, boomHz: 55, shimmerHz: 440 };
      const params = voice.params || getPadParams(id);
      const vel = voice.velocity;
      const timbreScale = clamp((params.mpe_timbre == null ? 80 : params.mpe_timbre) / 100, 0, 1);
      const pressScale = clamp((params.mpe_press == null ? 80 : params.mpe_press) / 100, 0, 1);
      const slideY = clamp(0.5 + (voice.slideY - 0.5) * timbreScale, 0, 1);
      const pressZ = clamp(voice.pressureZ * pressScale, 0, 1);
      const tune = kitTuneRatio(kit, pad.category);
      const userDecayRatio = clamp((params.decay || meta.defaultDecayMs) / Math.max(20, meta.defaultDecayMs || 320), 0.12, 8.0);
      const decay = kitDecayMult(kit, pad.category) * userDecayRatio * (isBuzzStroke ? 0.68 : 1.0);
      const punchPct = params.punch == null ? 50 : clamp(params.punch, 0, 100);
      const punch = (kit.punch || 1.0) * (0.35 + (punchPct / 100) * 1.30);
      const noiseMix = kit.noiseMix || 1.0;
      const subBoost = kit.subBoost || 1.0;

      voice.tuneCents = clamp(params.tune || 0, -24, 24) * 100;
      voice.bendSemitones = clamp(params.mpe_pitch == null ? 12 : params.mpe_pitch, 0, 24);

      // Per-pad base saturation & tone filter bounds
      let baseDrive = 1.0;
      let toneMin = 1600;
      let toneMax = 16000;
      if (pad.category === 'kick') {
        baseDrive = id === 'kick_dist' ? 2.85 : id === 'kick_lofi' ? 1.55 : id === 'kick_909' ? 1.35 : 1.12;
        toneMin = id === 'kick_sub' ? 150 : id === 'kick_lofi' ? 680 : 320;
        toneMax = id === 'kick_sub' ? 1200 : id === 'kick_lofi' ? 4200 : 12500;
      } else if (pad.category === 'snare') {
        baseDrive = id === 'snare_trap' ? 1.55 : id === 'snare_lofi' ? 1.48 : 1.15;
        toneMin = id === 'snare_lofi' ? 1400 : 2400;
        toneMax = id === 'snare_lofi' ? 6800 : 16500;
      } else {
        baseDrive = id === 'cowbell' ? 1.30 : id === 'crash_ride' ? 1.15 : 1.05;
        toneMin = 3200;
        toneMax = 18500;
      }

      const stage = createVoiceStage(ctx, res, destNode, kit, slideY, pressZ, baseDrive, toneMin, toneMax, params);
      voice.driveGain = stage.driveGain;
      voice.postDriveGain = stage.postDriveGain;
      voice.crushDryGain = stage.crushDryGain;
      voice.crushWetGain = stage.crushWetGain;
      voice.toneFilter = stage.toneFilter;
      voice.tiltLow = stage.tiltLow;
      voice.tiltHigh = stage.tiltHigh;
      voice.dampFilter = stage.dampFilter;
      voice.levelGain = stage.levelGain;
      voice.widthDelayR = stage.widthDelayR;
      voice.panNode = stage.panNode;
      voice.masterEnvGain = stage.masterEnvGain;
      voice.reverbSendGain = stage.reverbSendGain;
      voice.delaySendGain = stage.delaySendGain;
      voice.baseDrive = stage.baseDrive;
      voice.rawToneMinHz = stage.rawToneMinHz;
      voice.rawToneMaxHz = stage.rawToneMaxHz;
      voice.filterHandles.push({
        node: stage.toneFilter,
        isToneFilter: true,
        slideFreqMin: stage.toneMinHz,
        slideFreqMax: stage.toneMaxHz,
        bendScale: 0,
        pressureBoostHz: pad.category === 'kick' ? 420 : 950,
      });

      const vIn = stage.voiceIn;

      // Subtle DC blocker highpass on all kicks for ultra-clean sub headroom
      let kickIn = vIn;
      if (pad.category === 'kick') {
        const dcBlock = ctx.createBiquadFilter();
        dcBlock.type = 'highpass';
        dcBlock.frequency.value = id === 'kick_sub' ? 22 : 27;
        dcBlock.Q.value = 0.7;
        dcBlock.connect(vIn);
        kickIn = dcBlock;
      }

      // ── Ableton Drum Buss Resonant Sub-Bass Enhancer (boom: 0..100%) ──
      const boomPct = clamp(params.boom || 0, 0, 100);
      if (boomPct > 0.5) {
        const boomNorm = boomPct / 100;
        const boomRoot = (meta.boomHz || 55.0) * tune;
        const boomTrim = ctx.createGain();
        boomTrim.gain.value = clamp(boomNorm * 0.78, 0.0001, 1.0);
        const boomLP = ctx.createBiquadFilter();
        boomLP.type = 'lowpass';
        boomLP.frequency.value = safeFreq(ctx, boomRoot * 2.4);
        boomLP.Q.value = 2.6 + boomNorm * 3.8;
        boomTrim.connect(boomLP);
        boomLP.connect(vIn);
        voice.boomLevelGain = boomTrim;
        addPitchOsc(voice, ctx, boomTrim, t, {
          wave: 'sine',
          fStart: boomRoot * 1.18,
          fEnd: boomRoot,
          pitchDur: 0.024,
          ampDur: lerp(0.24, 0.78, boomNorm) * Math.min(2.2, Math.max(0.45, decay)),
          gain: vel * 0.85,
          ignorePitchEnv: true,
        });
      }

      // ── Drum Buss Crisp Click / Transient Exciter (snap: 0..100%) ──
      const snapPct = clamp(params.snap == null ? 25 : params.snap, 0, 100);
      if (snapPct > 1) {
        const snapNorm = snapPct / 100;
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          filterType: 'bandpass',
          freq: 4600,
          slideFreqMin: 2800,
          slideFreqMax: 7800,
          q: 2.2,
          dur: lerp(0.006, 0.014, snapNorm),
          gain: vel * snapNorm * 0.38 * punch,
          bendScale: 0.3,
        });
        if (snapNorm > 0.35) {
          addPitchOsc(voice, ctx, vIn, t, {
            wave: 'triangle',
            fStart: 3200 * tune,
            fEnd: 920 * tune,
            pitchDur: 0.004,
            ampDur: 0.009,
            gain: vel * (snapNorm - 0.3) * 0.32,
            ignorePitchEnv: true,
          });
        }
      }

      // ── HypnoMix Harmonic Shimmer / Entrancer Overtone Bloom (hypno_morph: 0..100%) ──
      const hypnoPct = clamp(params.hypno_morph || 0, 0, 100);
      if (hypnoPct > 0.5) {
        const hypnoNorm = hypnoPct / 100;
        const baseShim = (meta.shimmerHz || 440) * tune;
        const hypnoTrim = ctx.createGain();
        hypnoTrim.gain.value = clamp(hypnoNorm * 0.42, 0.0001, 0.75);
        const hypnoBP = ctx.createBiquadFilter();
        hypnoBP.type = 'bandpass';
        hypnoBP.frequency.value = safeFreq(ctx, expLerp(baseShim * 1.4, baseShim * 3.8, slideY));
        hypnoBP.Q.value = 1.6 + hypnoNorm * 2.2;
        hypnoTrim.connect(hypnoBP);
        hypnoBP.connect(vIn);
        voice.hypnoLevelGain = hypnoTrim;
        voice.filterHandles.push({
          node: hypnoBP,
          slideFreqMin: safeFreq(ctx, baseShim * 1.4),
          slideFreqMax: safeFreq(ctx, baseShim * 3.8),
          bendScale: 0.5,
          pressureBoostHz: 600,
        });

        const shimmerDur = lerp(0.22, 0.92, hypnoNorm) * clamp(decay, 0.4, 2.2);
        // Entrancer fifth (+7st) + crystalline octave (+12st) pair with gentle shimmer detune
        addPitchOsc(voice, ctx, hypnoTrim, t, {
          wave: 'sine',
          fStart: baseShim * 1.4983,
          fEnd: baseShim * 1.4983,
          attack: 0.014,
          ampDur: shimmerDur,
          gain: vel * 0.48,
          baseDetune: -7,
          bendScale: 0.85,
          ignorePitchEnv: true,
        });
        addPitchOsc(voice, ctx, hypnoTrim, t, {
          wave: 'triangle',
          fStart: baseShim * 2.0,
          fEnd: baseShim * 2.0,
          attack: 0.022,
          ampDur: shimmerDur * 0.88,
          gain: vel * 0.36,
          baseDetune: 9,
          bendScale: 0.85,
          ignorePitchEnv: true,
        });
      }

      /* ══════════════════ ROW 0: 8 DISTINCT KICKS ══════════════════ */
      if (id === 'kick_808') {
        // Iconic TR-808 Long Sub Glide Kick (±12st continuous glide!)
        const tailDur = lerp(0.72, 1.38, slideY) * decay;
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'sine',
          fStart: 148 * tune,
          fEnd: 43.65 * tune, // F1
          pitchDur: 0.048,
          ampDur: tailDur,
          holdDur: tailDur + 0.12,
          gain: vel * 0.96 * subBoost,
        });
        // Warm 2nd-harmonic bloom layer driven by slideY & pressureZ (separate trim node preserves amp envelope)
        const bloom808 = ctx.createGain();
        bloom808.gain.value = clamp(0.16 + slideY * 0.22 + pressZ * 0.34, 0.0001, 1.0);
        bloom808.connect(kickIn);
        addPitchOsc(voice, ctx, bloom808, t, {
          wave: 'triangle',
          fStart: 240 * tune,
          fEnd: 87.3 * tune,
          pitchDur: 0.045,
          ampDur: tailDur * 0.78,
          gain: vel * 0.72,
        });
        voice.bloomGain = bloom808;
        // Soft punch click
        addNoiseLayer(voice, ctx, res.noiseWhite, kickIn, t, {
          filterType: 'bandpass',
          freq: 2200,
          slideFreqMin: 1200,
          slideFreqMax: 4200,
          q: 1.6,
          dur: 0.011,
          gain: vel * 0.24 * punch,
        });
      } else if (id === 'kick_punch') {
        // Modern EDM / Club Punchy Kick
        const dur = lerp(0.24, 0.42, slideY) * decay;
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'sine',
          fStart: 196 * tune,
          fEnd: 51.9 * tune,
          pitchDur: 0.036,
          ampDur: dur,
          gain: vel * 0.95 * subBoost,
        });
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'triangle',
          fStart: 420 * tune,
          fEnd: 112 * tune,
          pitchDur: 0.016,
          ampDur: 0.042,
          gain: vel * 0.46 * punch,
        });
        addNoiseLayer(voice, ctx, res.noiseBright, kickIn, t, {
          filterType: 'bandpass',
          freq: 3400,
          slideFreqMin: 1800,
          slideFreqMax: 5600,
          q: 1.4,
          dur: 0.012,
          gain: vel * 0.34 * punch * noiseMix,
        });
      } else if (id === 'kick_909') {
        // Classic TR-909 House / Techno Kick
        const dur = lerp(0.26, 0.48, slideY) * decay;
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'sine',
          fStart: 225 * tune,
          fEnd: 55.0 * tune,
          pitchDur: 0.042,
          ampDur: dur,
          gain: vel * 0.92 * subBoost,
        });
        // Signature 909 square-pulse click transient
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'square',
          fStart: 780 * tune,
          fEnd: 155 * tune,
          pitchDur: 0.012,
          ampDur: 0.022,
          gain: vel * (0.24 + slideY * 0.16) * punch,
        });
        addNoiseLayer(voice, ctx, res.noiseWhite, kickIn, t, {
          filterType: 'highpass',
          freq: 3200,
          slideFreqMin: 2200,
          slideFreqMax: 5800,
          q: 0.8,
          dur: 0.014,
          gain: vel * 0.28 * punch * noiseMix,
        });
      } else if (id === 'kick_acoustic') {
        // Warm Studio Acoustic Bass Drum
        const dur = lerp(0.22, 0.38, slideY) * decay;
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'sine',
          fStart: 138 * tune,
          fEnd: 61.7 * tune,
          pitchDur: 0.052,
          ampDur: dur,
          gain: vel * 0.88,
        });
        // Woody shell overtone resonance
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'triangle',
          fStart: 270 * tune,
          fEnd: 142 * tune,
          pitchDur: 0.032,
          ampDur: 0.075 * decay,
          gain: vel * 0.32,
        });
        // Felt beater thud + mic air snap
        addNoiseLayer(voice, ctx, res.noiseWhite, kickIn, t, {
          filterType: 'bandpass',
          freq: 1450,
          slideFreqMin: 850,
          slideFreqMax: 2900,
          q: 1.8,
          dur: 0.024,
          gain: vel * 0.36 * noiseMix,
        });
        addNoiseLayer(voice, ctx, res.noiseBright, kickIn, t, {
          filterType: 'bandpass',
          freq: 3500,
          slideFreqMin: 2200,
          slideFreqMax: 5200,
          q: 1.5,
          dur: 0.014,
          gain: vel * 0.22 * slideY * noiseMix,
        });
      } else if (id === 'kick_dist') {
        // Aggressive Overdriven Hardcore / Industrial Kick
        const dur = lerp(0.32, 0.56, slideY) * decay;
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'sine',
          fStart: 250 * tune,
          fEnd: 48.9 * tune,
          pitchDur: 0.055,
          ampDur: dur,
          gain: vel * 0.94 * subBoost,
        });
        // Growling sawtooth crunch layer through mid-bite bandpass
        const biteFilter = ctx.createBiquadFilter();
        biteFilter.type = 'bandpass';
        safeSetParam(biteFilter.frequency, safeFreq(ctx, expLerp(480, 1450, slideY)), t);
        biteFilter.Q.value = 1.9;
        biteFilter.connect(kickIn);
        voice.filterHandles.push({
          node: biteFilter,
          slideFreqMin: 480,
          slideFreqMax: 1450,
          bendScale: 0.65,
          pressureBoostHz: 500,
        });
        const bloomDist = ctx.createGain();
        bloomDist.gain.value = clamp(0.38 + slideY * 0.20 + pressZ * 0.36, 0.0001, 1.0);
        bloomDist.connect(biteFilter);
        addPitchOsc(voice, ctx, bloomDist, t, {
          wave: 'sawtooth',
          fStart: 310 * tune,
          fEnd: 97.8 * tune,
          pitchDur: 0.05,
          ampDur: dur * 0.85,
          gain: vel * 0.85,
        });
        voice.bloomGain = bloomDist;
      } else if (id === 'kick_sub') {
        // Ultra-Deep Dark Cinematic / Dub Sub Thump
        const dur = lerp(0.55, 1.05, slideY) * decay;
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'sine',
          fStart: 98 * tune,
          fEnd: 36.7 * tune, // D1
          pitchDur: 0.068,
          ampDur: dur,
          holdDur: dur + 0.10,
          gain: vel * 0.98 * subBoost,
        });
        const bloomSub = ctx.createGain();
        bloomSub.gain.value = clamp(0.16 + slideY * 0.16 + pressZ * 0.36, 0.0001, 1.0);
        bloomSub.connect(kickIn);
        addPitchOsc(voice, ctx, bloomSub, t, {
          wave: 'sine',
          fStart: 146 * tune,
          fEnd: 73.4 * tune,
          pitchDur: 0.055,
          ampDur: dur * 0.60,
          gain: vel * 0.78,
        });
        voice.bloomGain = bloomSub;
      } else if (id === 'kick_lofi') {
        // Dusty SP-1200 / Boom-Bap Lo-Fi Kick
        const dur = lerp(0.18, 0.34, slideY) * decay;
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'triangle',
          fStart: 162 * tune,
          fEnd: 54.0 * tune,
          pitchDur: 0.044,
          ampDur: dur,
          gain: vel * 0.88,
        });
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'sine',
          fStart: 118 * tune,
          fEnd: 49.0 * tune,
          pitchDur: 0.038,
          ampDur: dur * 0.9,
          gain: vel * 0.56,
        });
        // Dusty vinyl thump & grit
        addNoiseLayer(voice, ctx, res.noiseWhite, kickIn, t, {
          filterType: 'bandpass',
          freq: 920,
          slideFreqMin: 580,
          slideFreqMax: 1950,
          q: 1.3,
          dur: 0.036,
          gain: vel * 0.32 * noiseMix,
        });
      } else if (id === 'kick_tech') {
        // Surgical Dark Techno Kick with FM Metallic Click
        const dur = lerp(0.22, 0.38, slideY) * decay;
        addPitchOsc(voice, ctx, kickIn, t, {
          wave: 'sine',
          fStart: 320 * tune,
          fEnd: 50.0 * tune,
          pitchDur: 0.026,
          ampDur: dur,
          gain: vel * 0.94 * subBoost,
        });
        // Tight FM transient click
        const fmCar = ctx.createOscillator();
        const fmMod = ctx.createOscillator();
        const fmGain = ctx.createGain();
        const clickEnv = ctx.createGain();
        fmCar.type = 'sine';
        fmMod.type = 'sine';
        safeSetParam(fmCar.frequency, safeFreq(ctx, 1620 * tune), t);
        safeExpRamp(fmCar.frequency, safeFreq(ctx, 290 * tune), t + 0.014);
        safeSetParam(fmMod.frequency, safeFreq(ctx, 2430 * tune), t);
        fmGain.gain.value = 1100 * (0.6 + slideY * 0.8);
        safeSetParam(clickEnv.gain, vel * 0.38 * punch, t);
        safeExpRamp(clickEnv.gain, 0.0001, t + 0.018);
        fmMod.connect(fmGain);
        fmGain.connect(fmCar.frequency);
        fmCar.connect(clickEnv);
        clickEnv.connect(kickIn);
        fmCar.start(t);
        fmMod.start(t);
        fmCar.stop(t + 0.03);
        fmMod.stop(t + 0.03);
        voice.oscHandles.push({ node: fmCar, baseDetuneCents: 0, bendScale: 0.7 });
        voice.stopNodes.push(fmCar, fmMod);

      /* ══════════════════ ROW 1: 8 SNARES, CLAPS & RIMSHOTS ══════════════════ */
      } else if (id === 'snare_crisp') {
        // Studio Modern Crisp Snare (Dual-resonator body + dual-band wires)
        const wireDur = lerp(0.12, 0.28, slideY) * decay;
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'triangle',
          fStart: 332 * tune,
          fEnd: 186 * tune,
          pitchDur: 0.036,
          ampDur: 0.11 * decay,
          gain: vel * 0.56,
        });
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'sine',
          fStart: 196 * tune,
          fEnd: 152 * tune,
          pitchDur: 0.042,
          ampDur: 0.13 * decay,
          gain: vel * 0.44,
        });
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          filterType: 'highpass',
          freq: 2100,
          slideFreqMin: 1250,
          slideFreqMax: 4200,
          q: 0.9,
          dur: wireDur,
          gain: vel * 0.64 * noiseMix,
          slideMinMult: 0.75,
          slideMaxMult: 1.32,
          pressureBoostHz: 900,
        });
        addNoiseLayer(voice, ctx, res.noiseWhite, vIn, t, {
          filterType: 'bandpass',
          freq: 3400,
          slideFreqMin: 2200,
          slideFreqMax: 5600,
          q: 1.7,
          dur: wireDur * 0.52,
          gain: vel * 0.36 * punch * noiseMix,
          bendScale: 0.35,
        });
      } else if (id === 'snare_909') {
        // Classic TR-909 Dual-Oscillator Punchy Snare
        const wireDur = lerp(0.14, 0.30, slideY) * decay;
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'triangle',
          fStart: 338 * tune,
          fEnd: 184 * tune,
          pitchDur: 0.04,
          ampDur: 0.12 * decay,
          gain: vel * 0.58,
        });
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'triangle',
          fStart: 214 * tune,
          fEnd: 164 * tune,
          pitchDur: 0.045,
          ampDur: 0.14 * decay,
          gain: vel * 0.46,
        });
        addNoiseLayer(voice, ctx, res.noiseWhite, vIn, t, {
          filterType: 'highpass',
          freq: 1450,
          slideFreqMin: 1050,
          slideFreqMax: 3400,
          q: 0.8,
          dur: wireDur,
          gain: vel * 0.68 * noiseMix,
          slideMinMult: 0.78,
          slideMaxMult: 1.28,
        });
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          filterType: 'bandpass',
          freq: 2950,
          slideFreqMin: 1900,
          slideFreqMax: 4800,
          q: 1.3,
          dur: 0.075 * decay,
          gain: vel * 0.34 * punch * noiseMix,
        });
      } else if (id === 'clap_fat') {
        // Studio Layered Multi-Tap Fat Handclap (4 staggered bursts + lush diffused tail)
        const tapSpacing = lerp(0.009, 0.015, slideY);
        const tailDur = lerp(0.15, 0.36, slideY) * decay;
        for (let tap = 0; tap < 3; tap++) {
          addNoiseLayer(voice, ctx, res.noiseWhite, vIn, t, {
            delay: tap * tapSpacing,
            offset: tap * 0.13,
            filterType: 'bandpass',
            freq: 1220 + tap * 140,
            slideFreqMin: 920 + tap * 110,
            slideFreqMax: 2150 + tap * 180,
            q: 2.1,
            dur: 0.026,
            gain: vel * (0.50 + tap * 0.06) * noiseMix,
            bendScale: 0.4,
          });
        }
        // Main fat stereo-feel diffused clap bloom tail
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          delay: 3 * tapSpacing,
          offset: 0.42,
          filterType: 'bandpass',
          freq: 1320,
          slideFreqMin: 980,
          slideFreqMax: 2650,
          q: 1.45,
          dur: tailDur,
          gain: vel * 0.72 * noiseMix,
          slideMinMult: 0.80,
          slideMaxMult: 1.35,
          bendScale: 0.35,
          pressureBoostHz: 700,
        });
        // Subtle body palm thump
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'sine',
          fStart: 210 * tune,
          fEnd: 135 * tune,
          pitchDur: 0.018,
          ampDur: 0.045,
          gain: vel * 0.20,
        });
      } else if (id === 'rimshot') {
        // Razor-Sharp Rimshot Crack (Dual high-Q shell modes + metallic transient)
        const dur = lerp(0.032, 0.075, slideY) * decay;
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'triangle',
          fStart: 1740 * tune,
          fEnd: 940 * tune,
          pitchDur: 0.011,
          ampDur: dur,
          gain: vel * 0.62 * punch,
        });
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'sine',
          fStart: 510 * tune,
          fEnd: 345 * tune,
          pitchDur: 0.015,
          ampDur: dur * 1.15,
          gain: vel * 0.48,
        });
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          filterType: 'bandpass',
          freq: 2950,
          slideFreqMin: 1850,
          slideFreqMax: 5200,
          q: 2.8,
          dur: dur * 0.9,
          gain: vel * 0.46 * noiseMix,
          bendScale: 0.5,
        });
      } else if (id === 'sidestick') {
        // Dry Woody Cross-Stick Click (3 wooden modal resonators + stick contact)
        const dur = lerp(0.024, 0.058, slideY) * decay;
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'sine',
          fStart: 830 * tune,
          fEnd: 765 * tune,
          pitchDur: 0.009,
          ampDur: dur,
          gain: vel * 0.54,
        });
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'triangle',
          fStart: 1610 * tune,
          fEnd: 1495 * tune,
          pitchDur: 0.008,
          ampDur: dur * 0.78,
          gain: vel * 0.40,
        });
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'sine',
          fStart: 2890 * tune,
          fEnd: 2740 * tune,
          pitchDur: 0.006,
          ampDur: dur * 0.42,
          gain: vel * 0.22 * (0.6 + slideY * 0.7),
        });
        addNoiseLayer(voice, ctx, res.noiseWhite, vIn, t, {
          filterType: 'bandpass',
          freq: 2150,
          slideFreqMin: 1400,
          slideFreqMax: 3800,
          q: 3.4,
          dur: 0.015,
          gain: vel * 0.34 * noiseMix,
          bendScale: 0.55,
        });
      } else if (id === 'snare_trap') {
        // Piercing High-Tuned Trap / Drill Snare
        const dur = lerp(0.11, 0.23, slideY) * decay;
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'triangle',
          fStart: 305 * tune,
          fEnd: 212 * tune,
          pitchDur: 0.024,
          ampDur: 0.085 * decay,
          gain: vel * 0.64 * punch,
        });
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'sine',
          fStart: 440 * tune,
          fEnd: 295 * tune,
          pitchDur: 0.018,
          ampDur: 0.055 * decay,
          gain: vel * 0.28,
        });
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          filterType: 'bandpass',
          freq: 2450,
          slideFreqMin: 1700,
          slideFreqMax: 4400,
          q: 1.55,
          dur: dur,
          gain: vel * 0.66 * noiseMix,
          slideMinMult: 0.80,
          slideMaxMult: 1.35,
          bendScale: 0.4,
        });
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          filterType: 'highpass',
          freq: 5600,
          slideFreqMin: 3800,
          slideFreqMax: 8400,
          q: 0.8,
          dur: dur * 0.85,
          gain: vel * 0.42 * noiseMix,
          slideMinMult: 0.65,
          slideMaxMult: 1.45,
        });
      } else if (id === 'snare_lofi') {
        // Warm Dusty Vinyl Boom-Bap Lo-Fi Snare
        const dur = lerp(0.13, 0.24, slideY) * decay;
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'triangle',
          fStart: 196 * tune,
          fEnd: 126 * tune,
          pitchDur: 0.048,
          ampDur: 0.13 * decay,
          gain: vel * 0.66,
        });
        addNoiseLayer(voice, ctx, res.noiseWhite, vIn, t, {
          filterType: 'bandpass',
          freq: 1620,
          slideFreqMin: 980,
          slideFreqMax: 2950,
          q: 1.05,
          dur: dur,
          gain: vel * 0.60 * noiseMix,
          slideMinMult: 0.72,
          slideMaxMult: 1.25,
          bendScale: 0.3,
        });
      } else if (id === 'snap_noise') {
        // Crisp Finger Snap / Percussive Formant Noise Pop
        const dur = lerp(0.038, 0.095, slideY) * decay;
        // Pre-friction rub
        addNoiseLayer(voice, ctx, res.noiseWhite, vIn, t, {
          filterType: 'bandpass',
          freq: 2900,
          slideFreqMin: 2100,
          slideFreqMax: 4600,
          q: 3.4,
          dur: 0.014,
          gain: vel * 0.36 * noiseMix,
          bendScale: 0.45,
        });
        // Main snappy resonant pop
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          delay: 0.009,
          offset: 0.22,
          filterType: 'bandpass',
          freq: 2550,
          slideFreqMin: 1850,
          slideFreqMax: 4400,
          q: 4.1,
          dur: dur,
          gain: vel * 0.66 * noiseMix,
          bendScale: 0.55,
        });
        addPitchOsc(voice, ctx, vIn, t + 0.009, {
          wave: 'sine',
          fStart: 1180 * tune,
          fEnd: 620 * tune,
          pitchDur: 0.012,
          ampDur: 0.028,
          gain: vel * 0.34,
        });

      /* ══════════════════ ROW 2: 8 CLICKS, HATS & ACCESSORIES ══════════════════ */
      } else if (id === 'hat_closed') {
        // MPE Closed Hi-Hat: slideY morphs tightly closed 36ms -> lush open 480ms hat!
        const coreDur = lerp(0.036, 0.46, slideY * slideY) * decay;
        const holdDur = Math.max(coreDur, 0.68 * decay);
        addMetallicCluster(voice, ctx, vIn, t, {
          ratios: [205.3, 304.4, 369.6, 522.7, 540.0, 800.0],
          freqScale: 10.2 * tune,
          dur: coreDur,
          holdDur,
          gain: vel * 0.36,
          wave: 'square',
          altWave: 'sawtooth',
          fmIndex: 280,
          fmFreq: 1940,
          hpMin: 5800,
          hpMax: 8400,
          bpMin: 7600,
          bpMax: 12200,
          bpQ: 1.2,
          morphOpenTail: true,
        });
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          loop: true,
          filterType: 'highpass',
          freq: 8200,
          slideFreqMin: 6000,
          slideFreqMax: 10800,
          q: 1.0,
          dur: coreDur * 1.08,
          holdDur,
          gain: vel * 0.56 * noiseMix,
          slideMinMult: 0.72,
          slideMaxMult: 1.38,
          bendScale: 0.35,
          pressureBoostHz: 1100,
          morphOpenTail: true,
        });
      } else if (id === 'hat_open') {
        // Shimmering Studio Open Hi-Hat (choked cleanly by Closed Hat)
        const dur = lerp(0.24, 0.82, slideY) * decay;
        addMetallicCluster(voice, ctx, vIn, t, {
          ratios: [205.3, 304.4, 369.6, 522.7, 540.0, 800.0],
          freqScale: 9.4 * tune,
          dur,
          holdDur: dur + 0.10,
          gain: vel * 0.38,
          wave: 'square',
          altWave: 'triangle',
          fmIndex: 360,
          fmFreq: 1620,
          hpMin: 4800,
          hpMax: 7400,
          bpMin: 6800,
          bpMax: 11400,
          bpQ: 1.05,
          morphOpenTail: true,
        });
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          loop: true,
          filterType: 'highpass',
          freq: 6600,
          slideFreqMin: 5000,
          slideFreqMax: 9600,
          q: 0.85,
          dur: dur * 1.05,
          gain: vel * 0.54 * noiseMix,
          slideMinMult: 0.78,
          slideMaxMult: 1.32,
          bendScale: 0.35,
        });
      } else if (id === 'micro_click') {
        // Micro-House / IDM Razor Click & Resonant Impulse
        const dur = lerp(0.009, 0.032, slideY) * decay;
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'sine',
          fStart: 3900 * tune,
          fEnd: 1380 * tune,
          pitchDur: 0.005,
          ampDur: dur,
          gain: vel * 0.66 * punch,
        });
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'triangle',
          fStart: 7200 * tune,
          fEnd: 4100 * tune,
          pitchDur: 0.004,
          ampDur: dur * 0.55,
          gain: vel * 0.34 * (0.5 + slideY * 0.8),
        });
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          filterType: 'bandpass',
          freq: 5200,
          slideFreqMin: 2400,
          slideFreqMax: 9400,
          q: 4.5,
          dur: dur * 0.7,
          gain: vel * 0.42 * noiseMix,
          bendScale: 0.6,
        });
      } else if (id === 'shaker') {
        // Expressive Realistic Sand / Cabasa Shaker (swell attack + dual formant bandpass)
        const dur = lerp(0.065, 0.18, slideY) * decay;
        const atk = lerp(0.008, 0.026, 1 - slideY);
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          filterType: 'bandpass',
          freq: 5600,
          slideFreqMin: 3800,
          slideFreqMax: 7800,
          q: 2.5,
          attack: atk,
          dur,
          gain: vel * 0.54 * noiseMix,
          slideMinMult: 0.78,
          slideMaxMult: 1.30,
          bendScale: 0.4,
        });
        addNoiseLayer(voice, ctx, res.noiseWhite, vIn, t, {
          delay: 0.012,
          offset: 0.31,
          filterType: 'bandpass',
          freq: 8900,
          slideFreqMin: 6400,
          slideFreqMax: 11800,
          q: 2.1,
          attack: atk * 0.7,
          dur: dur * 0.82,
          gain: vel * 0.36 * noiseMix,
          bendScale: 0.35,
        });
      } else if (id === 'tambourine') {
        // Bright Metallic Jingling Tambourine (Double-jingle FM cluster + crisp shimmer)
        const dur = lerp(0.11, 0.29, slideY) * decay;
        addMetallicCluster(voice, ctx, vIn, t, {
          ratios: [318.0, 468.5, 612.2, 795.4, 982.1, 1245.0],
          freqScale: 7.2 * tune,
          dur,
          gain: vel * 0.38,
          wave: 'triangle',
          altWave: 'square',
          fmIndex: 420,
          fmFreq: 2150,
          hpMin: 5600,
          hpMax: 8400,
          bpMin: 7400,
          bpMax: 12000,
          bpQ: 1.9,
        });
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          filterType: 'bandpass',
          freq: 8400,
          slideFreqMin: 6200,
          slideFreqMax: 11400,
          q: 2.4,
          dur: dur * 0.95,
          gain: vel * 0.48 * noiseMix,
          bendScale: 0.35,
        });
        // Second subtle jingle bounce
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          delay: 0.022,
          offset: 0.55,
          filterType: 'bandpass',
          freq: 9200,
          slideFreqMin: 6800,
          slideFreqMax: 12200,
          q: 2.8,
          dur: dur * 0.68,
          gain: vel * 0.32 * noiseMix,
        });
      } else if (id === 'woodblock') {
        // Resonant woodblock / clave (hollow body, ±12st melodic MPE bend!)
        const dur = lerp(0.042, 0.11, slideY) * decay;
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'sine',
          fStart: 790 * tune,
          fEnd: 765 * tune,
          pitchDur: 0.012,
          ampDur: dur,
          gain: vel * 0.68,
        });
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'triangle',
          fStart: 1205 * tune,
          fEnd: 1175 * tune,
          pitchDur: 0.010,
          ampDur: dur * 0.72,
          gain: vel * 0.34,
        });
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'sine',
          fStart: 2190 * tune,
          fEnd: 2110 * tune,
          pitchDur: 0.008,
          ampDur: dur * 0.38,
          gain: vel * 0.22 * (0.55 + slideY * 0.8),
        });
        addNoiseLayer(voice, ctx, res.noiseWhite, vIn, t, {
          filterType: 'bandpass',
          freq: 1950,
          slideFreqMin: 1250,
          slideFreqMax: 3400,
          q: 3.2,
          dur: 0.010,
          gain: vel * 0.28 * noiseMix,
          bendScale: 0.65,
        });
      } else if (id === 'cowbell') {
        // Classic TR-808/909 + FM Metallic Cowbell (±12st melodic MPE bend!)
        const dur = lerp(0.16, 0.42, slideY) * decay;
        const bp = ctx.createBiquadFilter();
        bp.type = 'bandpass';
        const bpMin = safeFreq(ctx, 760 * tune);
        const bpMax = safeFreq(ctx, 1480 * tune);
        safeSetParam(bp.frequency, safeFreq(ctx, expLerp(bpMin, bpMax, slideY)), t);
        bp.Q.value = 2.6;
        safeSetParam(bp.detune, voice.pitchBend * voice.bendSemitones * 100 * 0.85, t);
        bp.connect(vIn);
        voice.filterHandles.push({
          node: bp,
          slideFreqMin: bpMin,
          slideFreqMax: bpMax,
          bendScale: 0.85,
          pressureBoostHz: 420,
        });

        addPitchOsc(voice, ctx, bp, t, {
          wave: 'square',
          fStart: 540 * tune,
          fEnd: 538 * tune,
          pitchDur: 0.02,
          ampDur: dur,
          gain: vel * 0.58,
        });
        addPitchOsc(voice, ctx, bp, t, {
          wave: 'square',
          fStart: 800 * tune,
          fEnd: 798 * tune,
          pitchDur: 0.02,
          ampDur: dur * 0.92,
          gain: vel * 0.50,
        });
        // Metallic attack ring overtone
        addPitchOsc(voice, ctx, bp, t, {
          wave: 'triangle',
          fStart: 1340 * tune,
          fEnd: 1325 * tune,
          pitchDur: 0.015,
          ampDur: 0.048 * decay,
          gain: vel * 0.28 * (0.5 + slideY * 0.7),
        });
      } else if (id === 'crash_ride') {
        // Expressive Crash / Ride Hybrid: low slideY = crisp Ride bell; high slideY = massive Crash wash!
        const dur = lerp(0.55, 1.55, slideY) * decay;
        addMetallicCluster(voice, ctx, vIn, t, {
          ratios: [198.4, 294.8, 376.1, 518.6, 611.2, 834.7],
          freqScale: 7.4 * tune,
          dur,
          holdDur: dur + 0.14,
          gain: vel * 0.42,
          wave: 'square',
          altWave: 'sawtooth',
          fmIndex: 520,
          fmFreq: 1410,
          hpMin: 3400,
          hpMax: 5800,
          bpMin: 5200,
          bpMax: 10200,
          bpQ: 0.85,
          morphOpenTail: true,
        });
        // Ride bell harmonic ping (stronger at low/mid slideY)
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'sine',
          fStart: 3160 * tune,
          fEnd: 3110 * tune,
          pitchDur: 0.04,
          ampDur: dur * 0.55,
          gain: vel * (0.24 - slideY * 0.10),
          bendScale: 0.7,
        });
        addPitchOsc(voice, ctx, vIn, t, {
          wave: 'triangle',
          fStart: 4880 * tune,
          fEnd: 4820 * tune,
          pitchDur: 0.04,
          ampDur: dur * 0.36,
          gain: vel * (0.14 - slideY * 0.05),
          bendScale: 0.7,
        });
        // Splash air noise wash
        addNoiseLayer(voice, ctx, res.noiseBright, vIn, t, {
          loop: true,
          filterType: 'highpass',
          freq: 4200,
          slideFreqMin: 3100,
          slideFreqMax: 6800,
          q: 0.65,
          dur,
          gain: vel * 0.52 * noiseMix,
          slideMinMult: 0.62,
          slideMaxMult: 1.42,
          bendScale: 0.25,
          pressureBoostHz: 1100,
        });
      }
    }

    /* ── Voice Lifecycle, Choke & Buzz-Roll Management ── */
    function stopBuzzTimer(voice) {
      if (!voice) return;
      if (voice.buzzTimer != null) {
        clearTimeout(voice.buzzTimer);
        voice.buzzTimer = null;
      }
      voice.buzzActive = false;
      voice.buzzRateHz = 0;
    }

    function fadeOutVoiceAudio(voice, fadeSec) {
      if (!voice || !voice.ctx || !voice.masterEnvGain) return;
      const now = voice.ctx.currentTime || 0;
      const dur = Math.max(0.008, fadeSec || 0.018);
      try {
        if (typeof voice.masterEnvGain.gain.cancelScheduledValues === 'function') {
          voice.masterEnvGain.gain.cancelScheduledValues(now);
        }
        const cur = clamp(voice.masterEnvGain.gain.value, 0.0001, 1.5);
        safeSetParam(voice.masterEnvGain.gain, cur, now);
        safeExpRamp(voice.masterEnvGain.gain, 0.0001, now + dur);
        safeLinearRamp(voice.masterEnvGain.gain, 0, now + dur + 0.008);
      } catch (_) {}
      const stopAt = now + dur + 0.025;
      for (let i = 0; i < voice.stopNodes.length; i++) {
        try {
          if (typeof voice.stopNodes[i].stop === 'function') {
            voice.stopNodes[i].stop(stopAt);
          }
        } catch (_) {}
      }
    }

    function chokeGroupForPad(padId) {
      const p = getPadParams(padId);
      const idx = p && Number.isInteger(p.choke) ? clamp(p.choke, 0, 3) : 0;
      return CHOKE_GROUP_NAMES[idx] || null;
    }

    function chokeGroupVoices(groupName, exceptPadId) {
      if (!groupName) return;
      activeVoices.forEach((v, id) => {
        if (id === exceptPadId) return;
        const padGroup = chokeGroupForPad(id);
        if (padGroup === groupName) {
          stopBuzzTimer(v);
          v.released = true;
          v.releasedAt = nowMs();
          fadeOutVoiceAudio(v, 0.015);
          activeVoices.delete(id);
          if (padStates[id]) {
            padStates[id].active = false;
            padStates[id].buzzActive = false;
            padStates[id].buzzRateHz = 0;
          }
        }
      });
    }

    function computeBuzzRateHz(pressureZ) {
      if (pressureZ <= BUZZ_PRESSURE_THRESHOLD) return 0;
      const norm = clamp((pressureZ - BUZZ_PRESSURE_THRESHOLD) / (1 - BUZZ_PRESSURE_THRESHOLD), 0, 1);
      // Smooth continuous buzz rate: 10 Hz (16th roll) -> 32 Hz (tight snare buzz / rapid trap hat roll)
      return Number((10 + norm * 22).toFixed(2));
    }

    function scheduleNextBuzzStroke(voice) {
      if (!voice || voice.released || disposed) return;
      if (!voice.buzzEnabled || voice.pressureZ <= BUZZ_PRESSURE_THRESHOLD) {
        stopBuzzTimer(voice);
        if (padStates[voice.id]) {
          padStates[voice.id].buzzActive = false;
          padStates[voice.id].buzzRateHz = 0;
        }
        return;
      }

      if (nowMs() - voice.buzzStartMs > MAX_BUZZ_DURATION_MS) {
        stopBuzzTimer(voice);
        if (padStates[voice.id]) {
          padStates[voice.id].buzzActive = false;
          padStates[voice.id].buzzRateHz = 0;
        }
        return;
      }

      const rateHz = computeBuzzRateHz(voice.pressureZ);
      voice.buzzActive = true;
      voice.buzzRateHz = rateHz;
      if (padStates[voice.id]) {
        padStates[voice.id].buzzActive = true;
        padStates[voice.id].buzzRateHz = rateHz;
      }

      const intervalMs = Math.max(28, Math.round(1000 / Math.max(1, rateHz)));
      voice.buzzTimer = setTimeout(() => {
        voice.buzzTimer = null;
        if (voice.released || disposed || !activeVoices.has(voice.id)) return;
        if (voice.pressureZ <= BUZZ_PRESSURE_THRESHOLD) {
          stopBuzzTimer(voice);
          return;
        }

        voice.buzzCount += 1;
        // Organic alternating hand velocity micro-dynamics on buzz strokes
        const alt = (voice.buzzCount % 2 === 0) ? 1.0 : 0.84;
        const buzzVel = clamp(voice.velocity * (0.44 + voice.pressureZ * 0.44) * alt, 0.08, 0.96);

        /* While the context is not running its clock stands still: every stroke built now would land
           on the same instant and fire as one loud burst when audio comes back. Keep the roll's
           timing going, but only build strokes that can actually be heard. */
        if (voice.ctx && voice.destination && isContextRunning(voice.ctx)) {
          const res = getContextResources(voice.ctx);
          const curParams = getPadParams(voice.id);
          const strokeVoice = {
            id: voice.id,
            pad: voice.pad,
            params: curParams,
            tuneCents: clamp(curParams.tune || 0, -24, 24) * 100,
            velocity: buzzVel,
            pitchBend: clamp(voice.pitchBend + ((voice.buzzCount % 2 === 0 ? 1 : -1) * 0.015), -1, 1),
            slideY: voice.slideY,
            pressureZ: voice.pressureZ,
            bendSemitones: clamp(curParams.mpe_pitch == null ? voice.bendSemitones : curParams.mpe_pitch, 0, 24),
            oscHandles: [],
            filterHandles: [],
            wireGainHandles: [],
            stopNodes: [],
            stopAt: 0,
            driveGain: null,
            postDriveGain: null,
            crushDryGain: null,
            crushWetGain: null,
            toneFilter: null,
            tiltLow: null,
            tiltHigh: null,
            dampFilter: null,
            levelGain: null,
            widthDelayR: null,
            panNode: null,
            reverbSendGain: null,
            delaySendGain: null,
            boomLevelGain: null,
            hypnoLevelGain: null,
            bloomGain: null,
            masterEnvGain: null,
            sustainGain: null,
            baseDrive: 1.0,
            rawToneMinHz: 1600,
            rawToneMaxHz: 16000,
          };
          try {
            synthesizeVoice(strokeVoice, voice.ctx, res, voice.destination, currentKit, voice.ctx.currentTime || 0, true);
          } catch (_) {}
        }

        const ps = padStates[voice.id];
        if (ps) {
          ps.triggerCount += 1;
          ps.lastTriggeredAt = nowMs();
        }
        const buzzEvt = {
          id: voice.id,
          pad: voice.pad,
          kitId: currentKit.id,
          velocity: buzzVel,
          pitchBend: voice.pitchBend,
          slideY: voice.slideY,
          pressureZ: voice.pressureZ,
          buzzCount: voice.buzzCount,
          buzzRateHz: voice.buzzRateHz,
          headless: voice.headless,
          timestamp: nowMs(),
        };
        lastHit = buzzEvt;
        emit('buzz', buzzEvt);

        scheduleNextBuzzStroke(voice);
      }, intervalMs);

      // Never keep headless Node.js processes alive on an unreleased buzz timer
      if (voice.buzzTimer && typeof voice.buzzTimer.unref === 'function') {
        voice.buzzTimer.unref();
      }
    }

    function applyLiveModulation(voice) {
      if (!voice || !voice.ctx) return;
      const now = voice.ctx.currentTime || 0;
      const params = voice.params || getPadParams(voice.id);
      const timbreScale = clamp((params.mpe_timbre == null ? 80 : params.mpe_timbre) / 100, 0, 1);
      const pressScale = clamp((params.mpe_press == null ? 80 : params.mpe_press) / 100, 0, 1);
      const effSlideY = clamp(0.5 + (voice.slideY - 0.5) * timbreScale, 0, 1);
      const effPressZ = clamp(voice.pressureZ * pressScale, 0, 1);
      voice.bendSemitones = clamp(params.mpe_pitch == null ? 12 : params.mpe_pitch, 0, 24);
      voice.tuneCents = clamp(params.tune || 0, -24, 24) * 100;
      const bendCents = voice.pitchBend * voice.bendSemitones * 100;

      // X-Axis + Per-Pad Tune: smooth continuous pitch glide across all oscillators
      for (let i = 0; i < voice.oscHandles.length; i++) {
        const h = voice.oscHandles[i];
        safeTargetParam(h.node.detune, h.baseDetuneCents + voice.tuneCents + bendCents * h.bendScale, now, 0.012);
      }

      // Y-Axis + Z-Axis + Sound Editor Filter/Resonance
      for (let i = 0; i < voice.filterHandles.length; i++) {
        const fh = voice.filterHandles[i];
        let minF = fh.slideFreqMin;
        let maxF = fh.slideFreqMax;
        if (fh.isToneFilter && voice.rawToneMinHz && voice.rawToneMaxHz) {
          const b = computeFilterBounds(currentKit, voice.rawToneMinHz, voice.rawToneMaxHz, params);
          minF = b.effMin;
          maxF = b.effMax;
          fh.slideFreqMin = minF;
          fh.slideFreqMax = maxF;
          safeTargetParam(fh.node.Q, computeFilterQ(params, effPressZ), now, 0.016);
        }
        const targetHz = safeFreq(
          voice.ctx,
          expLerp(minF, maxF, effSlideY) + effPressZ * (fh.pressureBoostHz || 0)
        );
        safeTargetParam(fh.node.frequency, targetHz, now, 0.016);
        if (fh.bendScale) {
          safeTargetParam(fh.node.detune, (voice.tuneCents + bendCents) * fh.bendScale, now, 0.014);
        }
      }

      // Y-Axis: snare-wire / brightness gain layers
      for (let i = 0; i < voice.wireGainHandles.length; i++) {
        const wh = voice.wireGainHandles[i];
        const gVal = Math.max(0.0001, wh.baseGain * lerp(wh.slideMinMult, wh.slideMaxMult, effSlideY));
        safeTargetParam(wh.node.gain, gVal, now, 0.016);
      }

      // Y-Axis + Z-Axis + Editor Drive: continuous waveshaper drive & gain compensation
      if (voice.driveGain && voice.postDriveGain) {
        const d = computeDriveAmount(currentKit, voice.baseDrive || 1.0, effSlideY, effPressZ, params);
        safeTargetParam(voice.driveGain.gain, d, now, 0.016);
        safeTargetParam(voice.postDriveGain.gain, computeMakeupGain(d), now, 0.016);
      }

      // Sound Editor Live FX & Mixing Controls (crush, tone, damp, level, pan, width, sends, boom, hypno)
      if (voice.crushDryGain && voice.crushWetGain) {
        const crushAmt = clamp((params.crush || 0) / 100, 0, 1);
        safeTargetParam(voice.crushDryGain.gain, 1.0 - crushAmt * 0.48, now, 0.016);
        safeTargetParam(voice.crushWetGain.gain, crushAmt * 0.85, now, 0.016);
      }
      if (voice.tiltLow && voice.tiltHigh) {
        const tilt = clamp((params.tone || 0) / 100, -1, 1);
        safeTargetParam(voice.tiltLow.gain, -tilt * 6.0, now, 0.018);
        safeTargetParam(voice.tiltHigh.gain, tilt * 8.0, now, 0.018);
      }
      if (voice.dampFilter) {
        safeTargetParam(voice.dampFilter.frequency, computeDampHz(voice.ctx, params), now, 0.018);
      }
      if (voice.levelGain) {
        safeTargetParam(voice.levelGain.gain, clamp((params.level == null ? 100 : params.level) / 100, 0, 1.25), now, 0.016);
      }
      if (voice.widthDelayR && voice.widthDelayR.delayTime) {
        safeTargetParam(voice.widthDelayR.delayTime, clamp((params.width || 0) / 100 * 0.011, 0, 0.012), now, 0.02);
      }
      if (voice.panNode && voice.panNode.pan) {
        safeTargetParam(voice.panNode.pan, clamp((params.pan || 0) / 100, -1, 1), now, 0.016);
      }
      if (voice.reverbSendGain) {
        safeTargetParam(voice.reverbSendGain.gain, clamp((params.reverb_send || 0) / 100, 0, 1) * 0.65, now, 0.018);
      }
      if (voice.delaySendGain) {
        safeTargetParam(voice.delaySendGain.gain, clamp((params.delay_send || 0) / 100, 0, 1) * 0.62, now, 0.018);
      }
      if (voice.boomLevelGain) {
        safeTargetParam(voice.boomLevelGain.gain, clamp((params.boom || 0) / 100 * 0.78, 0.0001, 1.0), now, 0.02);
      }
      if (voice.hypnoLevelGain) {
        safeTargetParam(voice.hypnoLevelGain.gain, clamp((params.hypno_morph || 0) / 100 * 0.42, 0.0001, 0.75), now, 0.02);
      }

      // Y-Axis: Closed Hat -> Open Hat live sustain/bloom morph
      if (voice.sustainGain) {
        const openAmt = clamp((effSlideY - 0.25) / 0.75, 0, 1);
        const sVal = openAmt * openAmt * (0.95 + effPressZ * 0.25);
        safeTargetParam(voice.sustainGain.gain, sVal, now, 0.018);
      }

      // Z-Axis: sub/harmonic pressure bloom on held 808s & distorted kicks
      if (voice.bloomGain) {
        const bVal = clamp(voice.velocity * (0.14 + effSlideY * 0.18 + effPressZ * 0.34), 0.0001, 1.0);
        safeTargetParam(voice.bloomGain.gain, bVal, now, 0.022);
      }
    }

    /* ── Per-Pad Sound Editor API ── */
    function getPadParams(padId) {
      const pad = resolvePad(padId);
      if (!pad) return null;
      const defaults = getDefaultPadParams(pad.id);
      const ov = padOverrides[pad.id];
      const merged = ov ? Object.assign({}, defaults, ov) : defaults;
      merged.reset = 0;
      return merged;
    }

    function getEditorPages(padId) {
      const pad = padId != null ? resolvePad(padId) : null;
      const current = pad ? getPadParams(pad.id) : null;
      const defaults = pad ? getDefaultPadParams(pad.id) : null;
      return EDITOR_PAGES.map((pg) => ({
        index: pg.index,
        id: pg.id,
        name: pg.name,
        label: pg.label,
        params: pg.params.map((spec) => {
          const item = Object.assign({}, spec);
          if (defaults && Object.prototype.hasOwnProperty.call(defaults, spec.key)) {
            item.default = defaults[spec.key];
          }
          if (current && Object.prototype.hasOwnProperty.call(current, spec.key)) {
            item.value = current[spec.key];
          }
          return item;
        }),
      }));
    }

    function resetPadParams(padId) {
      const pad = resolvePad(padId);
      if (!pad) return null;
      delete padOverrides[pad.id];
      persistOverridesToStorage();

      const fresh = getPadParams(pad.id);
      const voice = activeVoices.get(pad.id);
      if (voice && !voice.released) {
        voice.params = fresh;
        applyLiveModulation(voice);
      }
      emit('pad_reset', { padId: pad.id, pad, params: fresh, timestamp: nowMs() });
      emit('state', getState());
      return fresh;
    }

    function resetAllPadParams() {
      const ids = Object.keys(padOverrides);
      for (let i = 0; i < ids.length; i++) {
        delete padOverrides[ids[i]];
      }
      persistOverridesToStorage();

      activeVoices.forEach((voice, id) => {
        if (!voice.released) {
          voice.params = getPadParams(id);
          applyLiveModulation(voice);
        }
      });
      emit('pad_reset', { padId: null, all: true, timestamp: nowMs() });
      emit('state', getState());
      return true;
    }

    function setPadParam(padId, key, value) {
      const pad = resolvePad(padId);
      if (!pad || typeof key !== 'string') return null;
      const paramKey = key.trim();
      const spec = EDITOR_PARAM_BY_KEY[paramKey];
      if (!spec) return null;

      if (paramKey === 'reset') {
        const vNum = Number(value);
        if (Number.isFinite(vNum) && vNum >= 0.5) {
          const resetParams = resetPadParams(pad.id);
          emit('pad_param', {
            padId: pad.id,
            pad,
            key: 'reset',
            value: 0,
            reset: true,
            params: resetParams,
            timestamp: nowMs(),
          });
          return resetParams;
        }
        return getPadParams(pad.id);
      }

      /* a knob that reports NaN must not snap the parameter to its minimum */
      if (value == null || !Number.isFinite(Number(value))) return getPadParams(pad.id);

      let clamped = clamp(value, spec.min, spec.max);
      if (paramKey === 'choke') clamped = Math.round(clamped);

      const defaults = getDefaultPadParams(pad.id);
      if (!padOverrides[pad.id]) padOverrides[pad.id] = Object.create(null);
      if (clamped === defaults[paramKey]) {
        delete padOverrides[pad.id][paramKey];
        if (Object.keys(padOverrides[pad.id]).length === 0) {
          delete padOverrides[pad.id];
        }
      } else {
        padOverrides[pad.id][paramKey] = clamped;
      }
      schedulePersistOverrides();

      const merged = getPadParams(pad.id);
      const voice = activeVoices.get(pad.id);
      if (voice && !voice.released) {
        voice.params = merged;
        applyLiveModulation(voice);
        if (paramKey === 'mpe_press' && merged.mpe_press <= 0) {
          stopBuzzTimer(voice);
        }
      }

      emit('pad_param', {
        padId: pad.id,
        pad,
        key: paramKey,
        value: clamped,
        params: merged,
        timestamp: nowMs(),
      });
      return merged;
    }

    /* ── Public API Methods ── */
    function getKit() {
      return cloneKit(currentKit);
    }

    function setKit(kitId) {
      let key = kitId;
      if (typeof kitId === 'object' && kitId !== null && typeof kitId.id === 'string') {
        key = kitId.id;
      } else if (typeof kitId === 'number' && Number.isInteger(kitId) && kitId >= 0 && kitId < KITS.length) {
        key = KITS[kitId].id;
      }
      if (typeof key !== 'string') return null;
      const found = KIT_BY_ID[key.trim().toLowerCase()];
      if (!found) return null;

      currentKit = found;
      // Update any currently sounding voices' waveshaper curve & drive cleanly
      activeVoices.forEach((voice) => {
        voice.kitId = currentKit.id;
        applyLiveModulation(voice);
      });

      const snapshot = cloneKit(currentKit);
      emit('kit', snapshot);
      emit('state', getState());
      return snapshot;
    }

    function setDestination(node) {
      defaultDestination = node || null;
      if (defaultDestination && defaultDestination.context) {
        connectedAudioCtx = defaultDestination.context;
        const res = getContextResources(connectedAudioCtx);
        getSendBuses(connectedAudioCtx, res, defaultDestination);
      }
      return defaultDestination;
    }

    function connectDestination(audioCtx, destNode) {
      // Convenience alias: connectDestination(audioCtx, destNode) or connectDestination(destNode)
      let ctx = audioCtx;
      let target = destNode;
      if (target == null && ctx && ctx.context && typeof ctx.connect === 'function') {
        target = ctx;
        ctx = target.context;
      } else if (!ctx && target && target.context) {
        ctx = target.context;
      }
      if (ctx) connectedAudioCtx = ctx;
      defaultDestination = target || (ctx ? ctx.destination : null);

      let sendBuses = null;
      if (ctx && defaultDestination) {
        const res = getContextResources(ctx);
        sendBuses = getSendBuses(ctx, res, defaultDestination);
      }
      emit('destination', { audioCtx: ctx || null, destination: defaultDestination });
      return {
        audioCtx: ctx || null,
        destination: defaultDestination,
        sendBuses,
      };
    }

    function setMasterGain(level) {
      masterGainLevel = clamp(level, 0, 1.5);
      const activeCtx = connectedAudioCtx || ownAudioCtx;
      if (activeCtx) {
        const res = getContextResources(activeCtx);
        if (res && res.defaultGain) {
          safeTargetParam(res.defaultGain.gain, masterGainLevel, activeCtx.currentTime || 0, 0.015);
        }
      }
      return masterGainLevel;
    }

    function trigger(padOrId, optsOrVel, mpeObj) {
      if (disposed) return null;
      const pad = resolvePad(padOrId);
      if (!pad) return null;

      // Support both trigger(padId, optsObj) and trigger(padId, velocityNumber, mpeObj)
      let options;
      if (typeof optsOrVel === 'number') {
        options = Object.assign({}, mpeObj && typeof mpeObj === 'object' ? mpeObj : {}, { velocity: optsOrVel });
      } else if (optsOrVel && typeof optsOrVel === 'object') {
        options = optsOrVel;
      } else if (mpeObj && typeof mpeObj === 'object') {
        options = mpeObj;
      } else {
        options = {};
      }

      const params = getPadParams(pad.id);
      const rawVelocity = clamp(options.velocity == null ? 0.88 : options.velocity, 0.02, 1.0);
      const velSens = clamp((params.vel_sens == null ? 85 : params.vel_sens) / 100, 0, 1);
      const velocity = clamp(lerp(0.85, rawVelocity, velSens), 0.02, 1.0);
      const pitchBend = clamp(options.pitchBend != null ? options.pitchBend : (options.x != null ? options.x : 0), -1, 1);
      const slideY = clamp(options.slideY != null ? options.slideY : (options.y != null ? options.y : 0.5), 0, 1);
      const pressureZ = clamp(
        options.pressureZ != null ? options.pressureZ : (options.z != null ? options.z : (options.pressure != null ? options.pressure : 0)),
        0,
        1
      );

      const meta = PAD_DSP_META[pad.id] || { bendSemitones: 12, buzzRoll: false, sustainHold: false, chokeGroup: null, releaseFade: 0.06 };
      const chokeGroup = chokeGroupForPad(pad.id);

      const ctx = ensureContext(options);
      const res = ctx ? getContextResources(ctx) : null;
      const destNode = ctx ? resolveOutputNode(ctx, res, options) : null;
      const hasAudio = !!(ctx && destNode && typeof ctx.createOscillator === 'function' && typeof ctx.createGain === 'function');
      const startTime = hasAudio ? Math.max(ctx.currentTime || 0, Number(options.time) || 0) : 0;
      const ts = nowMs();

      // Guard live audio playback against duplicate pad triggers (hardware bounce / dual listeners)
      const prevState = padStates[pad.id];
      if (
        hasAudio &&
        !options.allowFastRetrigger &&
        !(Number(options.time) > 0) &&
        prevState &&
        prevState.lastTriggeredAt &&
        (ts - prevState.lastTriggeredAt) < LIVE_RETRIGGER_GUARD_MS
      ) {
        return lastHit;
      }

      // Choke previous instance of same pad cleanly
      const prev = activeVoices.get(pad.id);
      if (prev) {
        stopBuzzTimer(prev);
        prev.released = true;
        fadeOutVoiceAudio(prev, 0.012);
        activeVoices.delete(pad.id);
      }

      // Choke same chokeGroup (e.g. Closed Hat chokes Open Hat, or custom Kit A / Kit B choke groups)
      if (options.choke !== false && chokeGroup) {
        chokeGroupVoices(chokeGroup, pad.id);
      }

      const voice = {
        id: pad.id,
        pad,
        kitId: currentKit.id,
        params,
        tuneCents: clamp(params.tune || 0, -24, 24) * 100,
        triggeredAt: ts,
        audioStartTime: startTime,
        released: false,
        releasedAt: null,
        velocity,
        pitchBend,
        slideY,
        pressureZ,
        bendSemitones: clamp(params.mpe_pitch == null ? meta.bendSemitones : params.mpe_pitch, 0, 24),
        buzzEnabled: !!meta.buzzRoll,
        buzzActive: false,
        buzzRateHz: 0,
        buzzCount: 0,
        buzzTimer: null,
        buzzStartMs: 0,
        headless: !hasAudio,
        ctx: hasAudio ? ctx : null,
        destination: hasAudio ? destNode : null,
        oscHandles: [],
        filterHandles: [],
        wireGainHandles: [],
        driveGain: null,
        postDriveGain: null,
        crushDryGain: null,
        crushWetGain: null,
        toneFilter: null,
        tiltLow: null,
        tiltHigh: null,
        dampFilter: null,
        levelGain: null,
        widthDelayR: null,
        panNode: null,
        reverbSendGain: null,
        delaySendGain: null,
        boomLevelGain: null,
        hypnoLevelGain: null,
        bloomGain: null,
        masterEnvGain: null,
        sustainGain: null,
        baseDrive: 1.0,
        rawToneMinHz: 1600,
        rawToneMaxHz: 16000,
        stopNodes: [],
        stopAt: startTime,
      };

      if (hasAudio) {
        synthesizeVoice(voice, ctx, res, destNode, currentKit, startTime, false);
      }

      activeVoices.set(pad.id, voice);

      const ps = padStates[pad.id];
      if (ps) {
        ps.active = true;
        ps.velocity = velocity;
        ps.pitchBend = pitchBend;
        ps.slideY = slideY;
        ps.pressureZ = pressureZ;
        ps.triggerCount += 1;
        ps.lastTriggeredAt = ts;
        ps.buzzActive = false;
        ps.buzzRateHz = 0;
      }

      // Engage buzz-roll immediately if initial pressure exceeds threshold on eligible pads
      if (voice.buzzEnabled && (params.mpe_press == null || params.mpe_press > 0) && pressureZ > BUZZ_PRESSURE_THRESHOLD) {
        voice.buzzStartMs = ts;
        scheduleNextBuzzStroke(voice);
      }

      const hitInfo = {
        id: pad.id,
        pad,
        kitId: currentKit.id,
        velocity,
        pitchBend,
        slideY,
        pressureZ,
        buzzActive: voice.buzzActive,
        buzzRateHz: voice.buzzRateHz,
        headless: voice.headless,
        params,
        timestamp: ts,
      };
      lastHit = hitInfo;
      emit('trigger', hitInfo);
      return hitInfo;
    }

    function modulate(padOrId, expr) {
      if (disposed) return null;
      const pad = resolvePad(padOrId);
      if (!pad) return null;

      const input = expr && typeof expr === 'object' ? expr : {};
      const ps = padStates[pad.id];
      const voice = activeVoices.get(pad.id) || null;

      const nextBend = input.pitchBend != null ? clamp(input.pitchBend, -1, 1)
        : (input.x != null ? clamp(input.x, -1, 1) : (voice ? voice.pitchBend : ps.pitchBend));
      const nextSlide = input.slideY != null ? clamp(input.slideY, 0, 1)
        : (input.y != null ? clamp(input.y, 0, 1) : (voice ? voice.slideY : ps.slideY));
      const nextPress = input.pressureZ != null ? clamp(input.pressureZ, 0, 1)
        : (input.z != null ? clamp(input.z, 0, 1)
          : (input.pressure != null ? clamp(input.pressure, 0, 1) : (voice ? voice.pressureZ : ps.pressureZ)));

      if (ps) {
        ps.pitchBend = nextBend;
        ps.slideY = nextSlide;
        ps.pressureZ = nextPress;
      }

      let buzzActive = false;
      let buzzRateHz = 0;

      if (voice && !voice.released) {
        voice.pitchBend = nextBend;
        voice.slideY = nextSlide;
        voice.pressureZ = nextPress;

        applyLiveModulation(voice);

        // Engage, update, or disengage buzz-roll based on Z-axis pressure threshold (> 0.72)
        const pressEnabled = !voice.params || voice.params.mpe_press == null || voice.params.mpe_press > 0;
        const heldLongEnough = voice.headless || (nowMs() - (voice.triggeredAt || 0)) >= BUZZ_ENGAGE_HOLD_MS;
        if (voice.buzzEnabled) {
          if (pressEnabled && nextPress > BUZZ_PRESSURE_THRESHOLD && heldLongEnough) {
            const rate = computeBuzzRateHz(nextPress);
            voice.buzzActive = true;
            voice.buzzRateHz = rate;
            if (voice.buzzTimer == null) {
              voice.buzzStartMs = nowMs();
              scheduleNextBuzzStroke(voice);
            }
          } else {
            stopBuzzTimer(voice);
          }
        }
        buzzActive = voice.buzzActive;
        buzzRateHz = voice.buzzRateHz;
      }

      if (ps) {
        ps.buzzActive = buzzActive;
        ps.buzzRateHz = buzzRateHz;
      }

      const modInfo = {
        id: pad.id,
        pad,
        kitId: currentKit.id,
        active: !!(voice && !voice.released),
        pitchBend: nextBend,
        slideY: nextSlide,
        pressureZ: nextPress,
        buzzActive,
        buzzRateHz,
        timestamp: nowMs(),
      };
      emit('modulate', modInfo);
      return modInfo;
    }

    function release(padOrId) {
      const pad = resolvePad(padOrId);
      if (!pad) return null;

      const ts = nowMs();
      const voice = activeVoices.get(pad.id);
      if (voice) {
        stopBuzzTimer(voice);
        voice.released = true;
        voice.releasedAt = ts;

        const meta = PAD_DSP_META[pad.id];
        if (voice.ctx) {
          const now = voice.ctx.currentTime || 0;
          if (voice.sustainGain) {
            safeTargetParam(voice.sustainGain.gain, 0.0001, now, 0.025);
          }
          if (voice.bloomGain) {
            safeTargetParam(voice.bloomGain.gain, 0.0001, now, 0.03);
          }
          // Smoothly taper long sustained voices (808 sub / sub thump / crash) if released early
          if (meta && meta.sustainHold && voice.masterEnvGain) {
            fadeOutVoiceAudio(voice, meta.releaseFade || 0.12);
          }
        }
        activeVoices.delete(pad.id);
      }

      const ps = padStates[pad.id];
      if (ps) {
        ps.active = false;
        ps.pressureZ = 0;
        ps.buzzActive = false;
        ps.buzzRateHz = 0;
      }

      const relInfo = {
        id: pad.id,
        pad,
        released: true,
        timestamp: ts,
      };
      emit('release', relInfo);
      return relInfo;
    }

    function releaseAll() {
      const ids = Array.from(activeVoices.keys());
      for (let i = 0; i < ids.length; i++) {
        release(ids[i]);
      }
    }

    function stopAll() {
      activeVoices.forEach((voice) => {
        stopBuzzTimer(voice);
        voice.released = true;
        fadeOutVoiceAudio(voice, 0.015);
      });
      activeVoices.clear();
      for (let i = 0; i < PADS.length; i++) {
        const ps = padStates[PADS[i].id];
        if (ps) {
          ps.active = false;
          ps.pressureZ = 0;
          ps.buzzActive = false;
          ps.buzzRateHz = 0;
        }
      }
      emit('state', getState());
    }

    function getState() {
      const activeList = [];
      activeVoices.forEach((v) => {
        activeList.push({
          id: v.id,
          row: v.pad.row,
          col: v.pad.col,
          label: v.pad.label,
          category: v.pad.category,
          color: v.pad.color,
          note: v.pad.note,
          kitId: v.kitId,
          velocity: v.velocity,
          pitchBend: v.pitchBend,
          slideY: v.slideY,
          pressureZ: v.pressureZ,
          buzzEnabled: v.buzzEnabled,
          buzzActive: v.buzzActive,
          buzzRateHz: v.buzzRateHz,
          buzzCount: v.buzzCount,
          headless: v.headless,
          triggeredAt: v.triggeredAt,
        });
      });

      const padsSnapshot = [];
      for (let i = 0; i < PADS.length; i++) {
        const pId = PADS[i].id;
        padsSnapshot.push(Object.assign({}, padStates[pId], {
          params: getPadParams(pId),
          hasOverrides: !!(padOverrides[pId] && Object.keys(padOverrides[pId]).length > 0),
        }));
      }

      const overridesSnapshot = {};
      const ovKeys = Object.keys(padOverrides);
      for (let i = 0; i < ovKeys.length; i++) {
        overridesSnapshot[ovKeys[i]] = Object.assign({}, padOverrides[ovKeys[i]]);
      }

      return {
        kitId: currentKit.id,
        kit: cloneKit(currentKit),
        kits: KITS.map(cloneKit),
        padCount: PADS.length,
        hasWebAudio: hasWebAudio(),
        buzzThreshold: BUZZ_PRESSURE_THRESHOLD,
        masterGain: masterGainLevel,
        activeVoiceCount: activeList.length,
        activeVoices: activeList,
        pads: padsSnapshot,
        padOverrides: overridesSnapshot,
        editorPages: getEditorPages(),
        lastHit: lastHit ? Object.assign({}, lastHit) : null,
      };
    }

    /* ── Lost-release protection ──
       A pad released while the window is not looking (app switch, tab hidden, page going away) never
       delivers its pointer-up: a sustained 808 or a buzz roll would carry on. Let every pad go, and
       make sure knob edits still waiting to be saved reach storage before the page leaves. */
    const lifecycleUnbinders = [];
    function bindLifecycle(target, type, fn) {
      if (!target || typeof target.addEventListener !== 'function') return;
      try {
        target.addEventListener(type, fn);
        lifecycleUnbinders.push(() => {
          try { target.removeEventListener(type, fn); } catch (_) {}
        });
      } catch (_) {}
    }
    function releaseHeldPads() {
      if (disposed || !activeVoices.size) return;
      releaseAll();
    }
    function wakeKnownContexts() {
      if (disposed) return;
      wakeContext(connectedAudioCtx);
      if (ownAudioCtx && ownAudioCtx !== connectedAudioCtx) wakeContext(ownAudioCtx);
    }
    (function installLifecycleGuards() {
      const doc = typeof document !== 'undefined' ? document : null;
      bindLifecycle(root, 'blur', releaseHeldPads);
      bindLifecycle(root, 'focus', wakeKnownContexts);
      bindLifecycle(root, 'pagehide', () => {
        flushPersistOverrides();
        if (!disposed && activeVoices.size) stopAll();
      });
      bindLifecycle(doc, 'visibilitychange', () => {
        if (!doc) return;
        if (doc.hidden || doc.visibilityState === 'hidden') {
          flushPersistOverrides();
          releaseHeldPads();
        } else {
          wakeKnownContexts();
        }
      });
    })();

    function dispose() {
      disposed = true;
      flushPersistOverrides();
      stopAll();
      for (let i = 0; i < lifecycleUnbinders.length; i++) lifecycleUnbinders[i]();
      lifecycleUnbinders.length = 0;
      if (ownAudioCtx && typeof ownAudioCtx.close === 'function' && ownAudioCtx.state !== 'closed') {
        try {
          const closing = ownAudioCtx.close();
          if (closing && typeof closing.catch === 'function') closing.catch(() => {});
        } catch (_) {}
      }
      ownAudioCtx = null;
      connectedAudioCtx = null;
      defaultDestination = null;
      listeners.clear();
    }

    return {
      PADS,
      KITS,
      FREE_EXTERNAL_MPE_KITS,
      EDITOR_PAGES,
      BUZZ_PRESSURE_THRESHOLD,
      getKit,
      setKit,
      getPadByCoords,
      getPadById,
      getPadByNote,
      getEditorPages,
      getPadParams,
      setPadParam,
      resetPadParams,
      resetAllPadParams,
      connectDestination,
      trigger,
      modulate,
      release,
      releaseAll,
      stopAll,
      setDestination,
      setMasterGain,
      getState,
      on,
      off,
      dispose,
    };
  }

  HX.mpeDrums = createMpeDrumsEngine();
})();
