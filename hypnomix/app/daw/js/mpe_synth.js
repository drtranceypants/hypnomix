/* HypnoMix Studio · Expressive MPE Synth & Isomorphic Scale Engine (window.HX.mpeSynth)
 *
 * Studio-grade 12-voice polyphonic 3D MPE WebAudio synthesizer + Ableton Push 3 isomorphic
 * 4ths pad grid engine built for HypnoMix DAW, Loop Station capture routing, and Push 3 MPE:
 *   - 20 Studio-Grade MPE Patches across 4 categories (5 each):
 *       bass (#b06bff) | lead (#38e8ff) | pad (#6b8cff) | strings_keys (#34d399)
 *   - Multi-oscillator unison, sub osc, 2-op FM, noise/bow/breath/felt-hammer layers,
 *     12/24dB resonant filters, A->E->I->O vowel formant morphing, cello/piano body resonators,
 *     per-voice saturation, stereo BBD chorus, shimmer stereo delay, and algorithmic stereo reverb.
 *   - Continuous per-voice 3D MPE expression:
 *       X (-1..+1): Continuous pitch bend (+-mpe_pitch_range semitones)
 *       Y ( 0..+1): Patch-specific timbre/filter/FM/formant/saturation/sparkle morph
 *       Z ( 0..+1): Patch-specific pressure bloom, vibrato, bow/breath swell, shimmer halo & grit
 *   - Full Push 3 4ths Scale & Pad Grid Engine supporting both 3x8 (Looper+Synth) and 8x8 (64-pad)
 *     layouts across 12 roots and 12 scales in both In-Key (+3 degrees/row) and Chromatic (+5 st/row).
 *   - 3 Live Sound Editor pages x 8 encoders = 24 real-time parameters.
 *   - Direct WebAudio bus routing into HX.looperAudio capture bus + optional DAW track MIDI forwarding.
 *   - Strict CSP safe: pure WebAudio DSP & state engine without dynamic markup or script compilation.
 */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const MAX_VOICES = 12;
  const WAVESHAPER_SAMPLES = 2048;

  /* ── 12 Chromatic Roots & 12 Musical Scales ── */
  const ROOTS = Object.freeze(['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']);

  const ROOT_ALIASES = Object.freeze({
    'c': 0, 'b#': 0,
    'c#': 1, 'db': 1,
    'd': 2,
    'd#': 3, 'eb': 3,
    'e': 4, 'fb': 4,
    'f': 5, 'e#': 5,
    'f#': 6, 'gb': 6,
    'g': 7,
    'g#': 8, 'ab': 8,
    'a': 9,
    'a#': 10, 'bb': 10,
    'b': 11, 'cb': 11,
  });

  const SCALES = Object.freeze({
    minor: Object.freeze({
      id: 'minor',
      name: 'Natural Minor',
      label: 'Natural Minor',
      intervals: Object.freeze([0, 2, 3, 5, 7, 8, 10]),
    }),
    major: Object.freeze({
      id: 'major',
      name: 'Major',
      label: 'Major',
      intervals: Object.freeze([0, 2, 4, 5, 7, 9, 11]),
    }),
    dorian: Object.freeze({
      id: 'dorian',
      name: 'Dorian',
      label: 'Dorian',
      intervals: Object.freeze([0, 2, 3, 5, 7, 9, 10]),
    }),
    phrygian: Object.freeze({
      id: 'phrygian',
      name: 'Phrygian',
      label: 'Phrygian',
      intervals: Object.freeze([0, 1, 3, 5, 7, 8, 10]),
    }),
    lydian: Object.freeze({
      id: 'lydian',
      name: 'Lydian',
      label: 'Lydian',
      intervals: Object.freeze([0, 2, 4, 6, 7, 9, 11]),
    }),
    mixolydian: Object.freeze({
      id: 'mixolydian',
      name: 'Mixolydian',
      label: 'Mixolydian',
      intervals: Object.freeze([0, 2, 4, 5, 7, 9, 10]),
    }),
    harmonic_minor: Object.freeze({
      id: 'harmonic_minor',
      name: 'Harmonic Minor',
      label: 'Harmonic Minor',
      intervals: Object.freeze([0, 2, 3, 5, 7, 8, 11]),
    }),
    pentatonic_minor: Object.freeze({
      id: 'pentatonic_minor',
      name: 'Pentatonic Minor',
      label: 'Pentatonic Minor',
      intervals: Object.freeze([0, 3, 5, 7, 10]),
    }),
    pentatonic_major: Object.freeze({
      id: 'pentatonic_major',
      name: 'Pentatonic Major',
      label: 'Pentatonic Major',
      intervals: Object.freeze([0, 2, 4, 7, 9]),
    }),
    blues: Object.freeze({
      id: 'blues',
      name: 'Blues',
      label: 'Blues',
      intervals: Object.freeze([0, 3, 5, 6, 7, 10]),
    }),
    hirajoshi: Object.freeze({
      id: 'hirajoshi',
      name: 'Hirajoshi',
      label: 'Hirajoshi',
      intervals: Object.freeze([0, 2, 3, 7, 8]),
    }),
    chromatic: Object.freeze({
      id: 'chromatic',
      name: 'Chromatic',
      label: 'Chromatic',
      intervals: Object.freeze([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]),
    }),
  });

  const SCALE_ALIASES = Object.freeze({
    minor: 'minor',
    'natural minor': 'minor',
    natural_minor: 'minor',
    aeolian: 'minor',
    major: 'major',
    ionian: 'major',
    dorian: 'dorian',
    phrygian: 'phrygian',
    lydian: 'lydian',
    mixolydian: 'mixolydian',
    harmonic_minor: 'harmonic_minor',
    'harmonic minor': 'harmonic_minor',
    pentatonic_minor: 'pentatonic_minor',
    'pentatonic minor': 'pentatonic_minor',
    'minor pentatonic': 'pentatonic_minor',
    minor_pentatonic: 'pentatonic_minor',
    pentatonic_major: 'pentatonic_major',
    'pentatonic major': 'pentatonic_major',
    'major pentatonic': 'pentatonic_major',
    major_pentatonic: 'pentatonic_major',
    blues: 'blues',
    hirajoshi: 'hirajoshi',
    chromatic: 'chromatic',
  });

  /* ── 4 Synth Patch Categories ── */
  const CATEGORIES = Object.freeze([
    Object.freeze({
      id: 'bass',
      name: 'Bass',
      shortName: 'BASS',
      color: '#b06bff',
      rgb: Object.freeze([176, 107, 255]),
    }),
    Object.freeze({
      id: 'lead',
      name: 'Leads',
      shortName: 'LEAD',
      color: '#38e8ff',
      rgb: Object.freeze([56, 232, 255]),
    }),
    Object.freeze({
      id: 'pad',
      name: 'Atmospheric / Pads',
      shortName: 'PAD',
      color: '#6b8cff',
      rgb: Object.freeze([107, 140, 255]),
    }),
    Object.freeze({
      id: 'strings_keys',
      name: 'Strings & Keys',
      shortName: 'STR/KY',
      color: '#34d399',
      rgb: Object.freeze([52, 211, 153]),
    }),
  ]);

  const CATEGORY_MAP = {};
  for (let i = 0; i < CATEGORIES.length; i++) {
    CATEGORY_MAP[CATEGORIES[i].id] = CATEGORIES[i];
  }

  /* ── Vowel Formant Morph Table (A -> E -> I -> O) for Vocal Formant Lead & Glass Choir ── */
  const VOWEL_FORMANTS = Object.freeze([
    Object.freeze({ vowel: 'A', f1: 730, f2: 1090 }),
    Object.freeze({ vowel: 'E', f1: 530, f2: 1840 }),
    Object.freeze({ vowel: 'I', f1: 270, f2: 2290 }),
    Object.freeze({ vowel: 'O', f1: 570, f2: 840 }),
  ]);

  /* ── 3 Pages x 8 Encoders = 24 Live Sound Editor Parameters ── */
  const EDITOR_PAGES = Object.freeze([
    Object.freeze({
      index: 0,
      id: 'osc_tone',
      name: 'OSC & TONE',
      title: 'OSC & TONE',
      params: Object.freeze([
        Object.freeze({ key: 'cutoff',    id: 'cutoff',    label: 'Cutoff',     shortLabel: 'CUTOFF',  min: 40,    max: 18000, step: 1,     curve: 'log', unit: 'Hz', defaultValue: 2200 }),
        Object.freeze({ key: 'resonance', id: 'resonance', label: 'Resonance',  shortLabel: 'RESO',    min: 0,     max: 1,     step: 0.01,  curve: 'lin', unit: '%',  defaultValue: 0.25 }),
        Object.freeze({ key: 'detune',    id: 'detune',    label: 'Detune',     shortLabel: 'DETUNE',  min: 0,     max: 1,     step: 0.01,  curve: 'lin', unit: '%',  defaultValue: 0.25 }),
        Object.freeze({ key: 'sub_level', id: 'sub_level', label: 'Sub Level',  shortLabel: 'SUB',     min: 0,     max: 1,     step: 0.01,  curve: 'lin', unit: '%',  defaultValue: 0.25 }),
        Object.freeze({ key: 'fm_amount', id: 'fm_amount', label: 'FM Amount',  shortLabel: 'FM AMT',  min: 0,     max: 1,     step: 0.01,  curve: 'lin', unit: '%',  defaultValue: 0.0  }),
        Object.freeze({ key: 'attack',    id: 'attack',    label: 'Attack',     shortLabel: 'ATTACK',  min: 0.002, max: 3.0,   step: 0.001, curve: 'log', unit: 's',  defaultValue: 0.015 }),
        Object.freeze({ key: 'release',   id: 'release',   label: 'Release',    shortLabel: 'RELEASE', min: 0.02,  max: 5.0,   step: 0.01,  curve: 'log', unit: 's',  defaultValue: 0.35 }),
        Object.freeze({ key: 'level',     id: 'level',     label: 'Level',      shortLabel: 'LEVEL',   min: 0,     max: 1,     step: 0.01,  curve: 'lin', unit: '%',  defaultValue: 0.82 }),
      ]),
    }),
    Object.freeze({
      index: 1,
      id: 'env_mod',
      name: 'ENV & MOD',
      title: 'ENV & MOD',
      params: Object.freeze([
        Object.freeze({ key: 'filter_env',    id: 'filter_env',    label: 'Filter Env',  shortLabel: 'FLT ENV', min: -1,   max: 1,   step: 0.01,  curve: 'lin', unit: '%',  defaultValue: 0.35 }),
        Object.freeze({ key: 'env_decay',     id: 'env_decay',     label: 'Env Decay',   shortLabel: 'DECAY',   min: 0.02, max: 4.0, step: 0.01,  curve: 'log', unit: 's',  defaultValue: 0.35 }),
        Object.freeze({ key: 'sustain',       id: 'sustain',       label: 'Sustain',     shortLabel: 'SUSTAIN', min: 0,    max: 1,   step: 0.01,  curve: 'lin', unit: '%',  defaultValue: 0.78 }),
        Object.freeze({ key: 'glide',         id: 'glide',         label: 'Glide',       shortLabel: 'GLIDE',   min: 0,    max: 0.6, step: 0.005, curve: 'lin', unit: 's',  defaultValue: 0.04 }),
        Object.freeze({ key: 'vibrato_rate',  id: 'vibrato_rate',  label: 'Vib Rate',    shortLabel: 'VIB HZ',  min: 0.2,  max: 12,  step: 0.1,   curve: 'lin', unit: 'Hz', defaultValue: 5.2  }),
        Object.freeze({ key: 'vibrato_depth', id: 'vibrato_depth', label: 'Vib Depth',   shortLabel: 'VIB AMT', min: 0,    max: 1,   step: 0.01,  curve: 'lin', unit: '%',  defaultValue: 0.14 }),
        Object.freeze({ key: 'noise_air',     id: 'noise_air',     label: 'Noise / Air', shortLabel: 'AIR',     min: 0,    max: 1,   step: 0.01,  curve: 'lin', unit: '%',  defaultValue: 0.0  }),
        Object.freeze({ key: 'drive',         id: 'drive',         label: 'Drive',       shortLabel: 'DRIVE',   min: 0,    max: 1,   step: 0.01,  curve: 'lin', unit: '%',  defaultValue: 0.18 }),
      ]),
    }),
    Object.freeze({
      index: 2,
      id: 'fx_mpe',
      name: 'FX & MPE',
      title: 'FX & MPE',
      params: Object.freeze([
        Object.freeze({ key: 'chorus',          id: 'chorus',          label: 'Chorus',        shortLabel: 'CHORUS',  min: 0, max: 1,  step: 0.01, curve: 'lin', unit: '%',  defaultValue: 0.25 }),
        Object.freeze({ key: 'delay_mix',       id: 'delay_mix',       label: 'Delay Mix',     shortLabel: 'DELAY',   min: 0, max: 1,  step: 0.01, curve: 'lin', unit: '%',  defaultValue: 0.20 }),
        Object.freeze({ key: 'reverb_mix',      id: 'reverb_mix',      label: 'Reverb Mix',    shortLabel: 'REVERB',  min: 0, max: 1,  step: 0.01, curve: 'lin', unit: '%',  defaultValue: 0.28 }),
        Object.freeze({ key: 'stereo_width',    id: 'stereo_width',    label: 'Stereo Width',  shortLabel: 'WIDTH',   min: 0, max: 1,  step: 0.01, curve: 'lin', unit: '%',  defaultValue: 0.70 }),
        Object.freeze({ key: 'mpe_pitch_range', id: 'mpe_pitch_range', label: 'MPE Pitch ±',   shortLabel: 'PITCH±',  min: 1, max: 48, step: 1,    curve: 'lin', unit: 'st', defaultValue: 12   }),
        Object.freeze({ key: 'mpe_y_depth',     id: 'mpe_y_depth',     label: 'MPE Y Slide',   shortLabel: 'Y DEPTH', min: 0, max: 1,  step: 0.01, curve: 'lin', unit: '%',  defaultValue: 0.85 }),
        Object.freeze({ key: 'mpe_z_depth',     id: 'mpe_z_depth',     label: 'MPE Z Press',   shortLabel: 'Z DEPTH', min: 0, max: 1,  step: 0.01, curve: 'lin', unit: '%',  defaultValue: 0.85 }),
        Object.freeze({ key: 'hypno_shimmer',   id: 'hypno_shimmer',   label: 'Hypno Shimmer', shortLabel: 'SHIMMER', min: 0, max: 1,  step: 0.01, curve: 'lin', unit: '%',  defaultValue: 0.20 }),
      ]),
    }),
  ]);

  const PARAM_SPEC_MAP = {};
  const ALL_PARAM_KEYS = [];
  for (let p = 0; p < EDITOR_PAGES.length; p++) {
    const page = EDITOR_PAGES[p];
    for (let k = 0; k < page.params.length; k++) {
      const spec = page.params[k];
      PARAM_SPEC_MAP[spec.key] = spec;
      ALL_PARAM_KEYS.push(spec.key);
    }
  }

  /* ── Helpers for Building Frozen Patch Definitions ── */
  function buildDefaultParams(overrides) {
    const out = {};
    for (let i = 0; i < ALL_PARAM_KEYS.length; i++) {
      const key = ALL_PARAM_KEYS[i];
      const spec = PARAM_SPEC_MAP[key];
      const raw = overrides && overrides[key] != null ? overrides[key] : spec.defaultValue;
      out[key] = clamp(raw, spec.min, spec.max);
    }
    return Object.freeze(out);
  }

  function makePatch(cfg) {
    const cat = CATEGORY_MAP[cfg.category];
    return Object.freeze({
      id: cfg.id,
      name: cfg.name,
      shortName: cfg.shortName || cfg.name.slice(0, 12).toUpperCase(),
      category: cfg.category,
      categoryName: cat ? cat.name : cfg.category,
      mpe: cfg.mpe !== false,
      color: cat ? cat.color : '#38e8ff',
      rgb: cat ? cat.rgb : Object.freeze([56, 232, 255]),
      description: cfg.description,
      mpeHints: Object.freeze({
        x: (cfg.mpeHints && cfg.mpeHints.x) || 'Pitch Glide',
        y: (cfg.mpeHints && cfg.mpeHints.y) || 'Timbre Morph',
        z: (cfg.mpeHints && cfg.mpeHints.z) || 'Expression Bloom',
      }),
      recipe: Object.freeze(Object.assign({
        osc1Type: 'sawtooth',
        osc2Type: null,
        osc2Mix: 0,
        osc2Semitones: 0,
        unisonVoices: 1,
        unisonSpreadCents: 26,
        subType: 'sine',
        subSemitones: -12,
        fmRatio: 2.0,
        fmHarmonicRatio: 0,
        fmDecay: 0.25,
        fmSustainRatio: 0.22,
        pitchDropSemitones: 0,
        pitchDropTime: 0.045,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.35,
        filterAttack: 0.004,
        secondaryFilterType: null,
        secondaryFreqRatio: 1.0,
        secondaryFreqHz: 0,
        secondaryQ: 2.0,
        secondaryGainDb: 0,
        bodyFormants: null,
        formantMorph: false,
        formantQ: 6.0,
        formantGainDb: 11,
        noiseFilterType: 'bandpass',
        noiseFilterFreq: 2400,
        noiseFilterQ: 1.2,
        noiseBurst: false,
        noiseBurstDur: 0.04,
        shimmerSemitones: 12,
        shimmerBaseMix: 0,
        driftDepth: 0,
        driftRate: 0.35,
        tremoloRate: 0,
        tremoloDepth: 0,
        pulseRate: 0,
        pulseDepth: 0,
        airShelfDb: 0,
        driveCurve: 'warm',
        voiceDrive: false,
        // 3D MPE expression weights (Y & Z)
        yCutoffOct: 2.0,
        yReso: 0,
        yDetune: 0,
        yFm: 0,
        yDrive: 0,
        yAir: 0,
        yFormant: 0,
        ySecondaryOct: 0,
        yShimmer: 0,
        zCutoffOct: 0.8,
        zReso: 0,
        zFm: 0,
        zDrive: 0,
        zHarmonic: 0,
        zSubBoost: 0,
        zVibrato: 0.25,
        zGainBoost: 0.20,
        zAir: 0,
        zDrift: 0,
        zTremolo: 0,
        zPulse: 0,
        zShimmer: 0,
      }, cfg.recipe || {})),
      defaults: buildDefaultParams(cfg.defaults || {}),
    });
  }

  /* ── 40 Studio-Grade MPE & Classic Synth Patches (4 Categories x 10 Patches) ── */
  const PATCHES = Object.freeze([
    /* ═══ CATEGORY 1: BASS (#b06bff) ═══ */
    makePatch({
      id: 'sub_808_glide',
      name: 'Sub 808 Glide',
      shortName: '808 GLIDE',
      category: 'bass',
      mpe: true,
      description: 'Fat saturated 808 sub+triangle bass with punchy attack; Z adds warm tape harmonics, Y opens cutoff & drive.',
      mpeHints: { x: '808 Glide', y: 'Tape Sat + Warmth', z: 'Harmonic Drive' },
      recipe: {
        osc1Type: 'triangle',
        osc2Type: 'sawtooth',
        osc2Mix: 0.36,
        osc2Semitones: 0,
        unisonVoices: 1,
        subType: 'sine',
        subSemitones: -12,
        pitchDropSemitones: 7,
        pitchDropTime: 0.032,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.45,
        driveCurve: 'tape',
        voiceDrive: true,
        yCutoffOct: 2.3,
        yDrive: 0.70,
        zCutoffOct: 1.4,
        zDrive: 0.74,
        zHarmonic: 0.60,
        zSubBoost: 0.35,
        zVibrato: 0.06,
        zGainBoost: 0.24,
      },
      defaults: {
        cutoff: 880, resonance: 0.18, detune: 0.04, sub_level: 0.58, fm_amount: 0.0,
        attack: 0.004, release: 0.38, level: 0.96,
        filter_env: 0.38, env_decay: 0.24, sustain: 0.86, glide: 0.07,
        vibrato_rate: 4.5, vibrato_depth: 0.03, noise_air: 0.0, drive: 0.48,
        chorus: 0.0, delay_mix: 0.0, reverb_mix: 0.03, stereo_width: 0.16,
        mpe_pitch_range: 12, mpe_y_depth: 0.88, mpe_z_depth: 0.88, hypno_shimmer: 0.0,
      },
    }),

    makePatch({
      id: 'reese_neuro',
      name: 'Reese Neuro Bass',
      shortName: 'REESE NEURO',
      category: 'bass',
      description: '3x detuned saws + sub with dual lowpass/notch movement; Y sweeps notch/cutoff, Z drives neuro grit.',
      mpeHints: { x: 'Neuro Bend', y: 'Notch / Cutoff', z: 'Neuro Grit' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: null,
        unisonVoices: 3,
        unisonSpreadCents: 38,
        subType: 'sine',
        subSemitones: -12,
        fmRatio: 1.5,
        fmDecay: 0.4,
        fmSustainRatio: 0.65,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.3,
        secondaryFilterType: 'notch',
        secondaryFreqRatio: 0.75,
        secondaryQ: 3.6,
        driveCurve: 'neuro',
        voiceDrive: true,
        yCutoffOct: 2.8,
        ySecondaryOct: 3.2,
        yReso: 0.32,
        zDrive: 0.86,
        zFm: 0.36,
        zCutoffOct: 1.3,
        zSubBoost: 0.30,
        zVibrato: 0.16,
        zGainBoost: 0.24,
      },
      defaults: {
        cutoff: 920, resonance: 0.42, detune: 0.58, sub_level: 0.64, fm_amount: 0.10,
        attack: 0.012, release: 0.26, level: 0.84,
        filter_env: 0.42, env_decay: 0.48, sustain: 0.88, glide: 0.09,
        vibrato_rate: 4.0, vibrato_depth: 0.10, noise_air: 0.04, drive: 0.52,
        chorus: 0.32, delay_mix: 0.08, reverb_mix: 0.12, stereo_width: 0.72,
        mpe_pitch_range: 12, mpe_y_depth: 0.92, mpe_z_depth: 0.90, hypno_shimmer: 0.05,
      },
    }),

    makePatch({
      id: 'acid_squelch',
      name: 'Moog Acid Squelch',
      shortName: 'ACID SQUELCH',
      category: 'bass',
      description: 'Saw/square 24dB ladder-style resonant filter with snappy env; Y sweeps reso/cutoff, Z adds overdrive.',
      mpeHints: { x: 'Acid Slide', y: 'Reso + Cutoff', z: 'Ladder Drive' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: 'square',
        osc2Mix: 0.44,
        unisonVoices: 1,
        subType: 'square',
        subSemitones: -12,
        filterType: 'lowpass',
        filterSlope: 24,
        filterKeyTrack: 0.42,
        driveCurve: 'acid',
        voiceDrive: true,
        yCutoffOct: 3.4,
        yReso: 0.42,
        yDrive: 0.25,
        zDrive: 0.84,
        zReso: 0.28,
        zCutoffOct: 1.5,
        zVibrato: 0.12,
        zGainBoost: 0.22,
      },
      defaults: {
        cutoff: 340, resonance: 0.76, detune: 0.12, sub_level: 0.30, fm_amount: 0.0,
        attack: 0.003, release: 0.16, level: 0.84,
        filter_env: 0.82, env_decay: 0.22, sustain: 0.46, glide: 0.075,
        vibrato_rate: 5.5, vibrato_depth: 0.06, noise_air: 0.0, drive: 0.46,
        chorus: 0.08, delay_mix: 0.18, reverb_mix: 0.10, stereo_width: 0.36,
        mpe_pitch_range: 12, mpe_y_depth: 0.94, mpe_z_depth: 0.88, hypno_shimmer: 0.04,
      },
    }),

    makePatch({
      id: 'fm_pluck_bass',
      name: 'FM Pluck Bass',
      shortName: 'FM PLUCK BS',
      category: 'bass',
      description: '2-op FM ratio 2.0/3.0 woody metallic attack; Y increases FM index, Z sustains harmonic tail.',
      mpeHints: { x: 'Pitch Bend', y: 'FM Index', z: 'Harmonic Tail' },
      recipe: {
        osc1Type: 'sine',
        osc2Type: 'triangle',
        osc2Mix: 0.18,
        unisonVoices: 1,
        subType: 'sine',
        subSemitones: -12,
        fmRatio: 2.0,
        fmHarmonicRatio: 3.0,
        fmDecay: 0.15,
        fmSustainRatio: 0.20,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.40,
        driveCurve: 'warm',
        voiceDrive: true,
        yFm: 0.88,
        yCutoffOct: 2.1,
        zGainBoost: 0.58,
        zFm: 0.48,
        zCutoffOct: 1.4,
        zHarmonic: 0.45,
        zVibrato: 0.14,
      },
      defaults: {
        cutoff: 1450, resonance: 0.22, detune: 0.06, sub_level: 0.40, fm_amount: 0.58,
        attack: 0.002, release: 0.19, level: 0.86,
        filter_env: 0.56, env_decay: 0.19, sustain: 0.28, glide: 0.02,
        vibrato_rate: 5.0, vibrato_depth: 0.06, noise_air: 0.02, drive: 0.22,
        chorus: 0.14, delay_mix: 0.12, reverb_mix: 0.12, stereo_width: 0.42,
        mpe_pitch_range: 12, mpe_y_depth: 0.90, mpe_z_depth: 0.88, hypno_shimmer: 0.05,
      },
    }),

    makePatch({
      id: 'warm_analog_bass',
      name: 'Warm Analog Bass',
      shortName: 'ANALOG BASS',
      category: 'bass',
      description: 'Dual detuned saw + sub octave with lush analog pitch drift; Y opens warmth, Z swells sub drive.',
      mpeHints: { x: 'Analog Glide', y: 'Filter Warmth', z: 'Sub Drive' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: 'sawtooth',
        osc2Mix: 0.45,
        unisonVoices: 2,
        unisonSpreadCents: 18,
        subType: 'triangle',
        subSemitones: -12,
        driftDepth: 6,
        driftRate: 0.34,
        filterType: 'lowpass',
        filterSlope: 24,
        filterKeyTrack: 0.38,
        driveCurve: 'tape',
        voiceDrive: true,
        yCutoffOct: 2.9,
        yReso: 0.18,
        zDrive: 0.70,
        zSubBoost: 0.58,
        zCutoffOct: 1.1,
        zVibrato: 0.18,
        zGainBoost: 0.24,
      },
      defaults: {
        cutoff: 640, resonance: 0.28, detune: 0.28, sub_level: 0.58, fm_amount: 0.0,
        attack: 0.008, release: 0.28, level: 0.86,
        filter_env: 0.44, env_decay: 0.34, sustain: 0.74, glide: 0.05,
        vibrato_rate: 4.8, vibrato_depth: 0.08, noise_air: 0.02, drive: 0.30,
        chorus: 0.22, delay_mix: 0.08, reverb_mix: 0.14, stereo_width: 0.48,
        mpe_pitch_range: 12, mpe_y_depth: 0.86, mpe_z_depth: 0.86, hypno_shimmer: 0.04,
      },
    }),

    /* ═══ CATEGORY 2: LEADS (#38e8ff) ═══ */
    makePatch({
      id: 'silk_saw_lead',
      name: 'Silk Saw Lead',
      shortName: 'SILK SAW',
      category: 'lead',
      description: 'Expressive detuned saw+tri with silky glide; Y opens brilliance, Z adds expressive vibrato + swell.',
      mpeHints: { x: 'Expressive Bend', y: 'Brilliance', z: 'Vibrato + Swell' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: 'triangle',
        osc2Mix: 0.42,
        unisonVoices: 2,
        unisonSpreadCents: 22,
        subType: 'sine',
        subSemitones: -12,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.55,
        airShelfDb: 2.5,
        driveCurve: 'warm',
        yCutoffOct: 2.8,
        yAir: 0.32,
        zVibrato: 0.80,
        zGainBoost: 0.36,
        zCutoffOct: 1.2,
      },
      defaults: {
        cutoff: 2400, resonance: 0.26, detune: 0.26, sub_level: 0.14, fm_amount: 0.0,
        attack: 0.018, release: 0.42, level: 0.82,
        filter_env: 0.36, env_decay: 0.38, sustain: 0.84, glide: 0.11,
        vibrato_rate: 5.4, vibrato_depth: 0.18, noise_air: 0.03, drive: 0.16,
        chorus: 0.36, delay_mix: 0.28, reverb_mix: 0.26, stereo_width: 0.68,
        mpe_pitch_range: 24, mpe_y_depth: 0.88, mpe_z_depth: 0.90, hypno_shimmer: 0.18,
      },
    }),

    makePatch({
      id: 'hyper_supersaw',
      name: 'Hyper Supersaw',
      shortName: 'SUPERSAW',
      category: 'lead',
      description: '5-voice stereo detuned saws with bright air shelf; Y widens detune & cutoff, Z pumps saturation.',
      mpeHints: { x: 'Pitch Glide', y: 'Unison + Cutoff', z: 'Pump Saturation' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: null,
        unisonVoices: 5,
        unisonSpreadCents: 44,
        subType: 'sawtooth',
        subSemitones: -12,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.50,
        airShelfDb: 4.5,
        driveCurve: 'tube',
        voiceDrive: true,
        yDetune: 0.68,
        yCutoffOct: 2.4,
        zDrive: 0.78,
        zGainBoost: 0.32,
        zCutoffOct: 1.0,
        zVibrato: 0.24,
      },
      defaults: {
        cutoff: 4800, resonance: 0.20, detune: 0.66, sub_level: 0.18, fm_amount: 0.0,
        attack: 0.012, release: 0.46, level: 0.80,
        filter_env: 0.28, env_decay: 0.35, sustain: 0.88, glide: 0.04,
        vibrato_rate: 5.0, vibrato_depth: 0.12, noise_air: 0.04, drive: 0.26,
        chorus: 0.48, delay_mix: 0.32, reverb_mix: 0.34, stereo_width: 0.96,
        mpe_pitch_range: 12, mpe_y_depth: 0.90, mpe_z_depth: 0.88, hypno_shimmer: 0.34,
      },
    }),

    makePatch({
      id: 'expressive_brass',
      name: 'Expressive Brass',
      shortName: 'EXPR BRASS',
      category: 'lead',
      description: 'Saw+pulse brass bloom envelope; Z swells horn brightness like a breath controller, Y opens flare.',
      mpeHints: { x: 'Lip Bend', y: 'Brass Flare', z: 'Breath Swell' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: 'square',
        osc2Mix: 0.38,
        unisonVoices: 2,
        unisonSpreadCents: 18,
        subType: 'sawtooth',
        subSemitones: -12,
        filterType: 'lowpass',
        filterSlope: 24,
        filterKeyTrack: 0.48,
        filterAttack: 0.085,
        driveCurve: 'warm',
        voiceDrive: true,
        yCutoffOct: 2.4,
        yDrive: 0.45,
        zCutoffOct: 3.1,
        zGainBoost: 0.68,
        zVibrato: 0.52,
        zDrive: 0.35,
      },
      defaults: {
        cutoff: 720, resonance: 0.24, detune: 0.22, sub_level: 0.16, fm_amount: 0.0,
        attack: 0.055, release: 0.32, level: 0.82,
        filter_env: 0.66, env_decay: 0.55, sustain: 0.78, glide: 0.04,
        vibrato_rate: 4.8, vibrato_depth: 0.12, noise_air: 0.05, drive: 0.24,
        chorus: 0.22, delay_mix: 0.14, reverb_mix: 0.30, stereo_width: 0.60,
        mpe_pitch_range: 12, mpe_y_depth: 0.86, mpe_z_depth: 0.94, hypno_shimmer: 0.08,
      },
    }),

    makePatch({
      id: 'liquid_acid_lead',
      name: 'Liquid Acid Lead',
      shortName: 'LIQUID ACID',
      category: 'lead',
      description: 'Resonant vocal-like squelch lead with feedback stereo delay; Y sweeps filter, Z pushes bite.',
      mpeHints: { x: 'Liquid Glide', y: 'Squelch Sweep', z: 'Acid Bite' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: 'triangle',
        osc2Mix: 0.26,
        osc2Semitones: 12,
        unisonVoices: 1,
        subType: 'sine',
        subSemitones: -12,
        filterType: 'lowpass',
        filterSlope: 24,
        filterKeyTrack: 0.52,
        driveCurve: 'acid',
        voiceDrive: true,
        yCutoffOct: 3.5,
        yReso: 0.34,
        zDrive: 0.78,
        zReso: 0.28,
        zVibrato: 0.36,
        zCutoffOct: 1.3,
      },
      defaults: {
        cutoff: 880, resonance: 0.78, detune: 0.18, sub_level: 0.12, fm_amount: 0.06,
        attack: 0.005, release: 0.28, level: 0.80,
        filter_env: 0.72, env_decay: 0.26, sustain: 0.65, glide: 0.085,
        vibrato_rate: 5.8, vibrato_depth: 0.14, noise_air: 0.0, drive: 0.42,
        chorus: 0.24, delay_mix: 0.44, reverb_mix: 0.26, stereo_width: 0.76,
        mpe_pitch_range: 24, mpe_y_depth: 0.94, mpe_z_depth: 0.90, hypno_shimmer: 0.28,
      },
    }),

    makePatch({
      id: 'vocal_formant_lead',
      name: 'Vocal Formant Lead',
      shortName: 'VOCAL LEAD',
      category: 'lead',
      description: 'Dual peaking formant filters morphing A->E->I->O via Y slide; Z adds lush choir vibrato.',
      mpeHints: { x: 'Vocal Slide', y: 'Vowel A-E-I-O', z: 'Choir Vibrato' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: 'square',
        osc2Mix: 0.32,
        unisonVoices: 2,
        unisonSpreadCents: 18,
        subType: 'sine',
        subSemitones: -12,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.45,
        formantMorph: true,
        formantQ: 6.5,
        formantGainDb: 13,
        noiseFilterType: 'highpass',
        noiseFilterFreq: 2800,
        driveCurve: 'warm',
        yFormant: 1.0,
        yCutoffOct: 1.2,
        zVibrato: 0.86,
        zGainBoost: 0.42,
        zAir: 0.40,
        zCutoffOct: 0.9,
      },
      defaults: {
        cutoff: 3600, resonance: 0.18, detune: 0.18, sub_level: 0.10, fm_amount: 0.0,
        attack: 0.032, release: 0.38, level: 0.82,
        filter_env: 0.24, env_decay: 0.42, sustain: 0.86, glide: 0.09,
        vibrato_rate: 5.6, vibrato_depth: 0.22, noise_air: 0.12, drive: 0.14,
        chorus: 0.40, delay_mix: 0.30, reverb_mix: 0.38, stereo_width: 0.78,
        mpe_pitch_range: 24, mpe_y_depth: 1.0, mpe_z_depth: 0.90, hypno_shimmer: 0.32,
      },
    }),

    /* ═══ CATEGORY 3: ATMOSPHERIC / PADS (#6b8cff) ═══ */
    makePatch({
      id: 'nebula_shimmer',
      name: 'Nebula Shimmer Pad',
      shortName: 'NEBULA PAD',
      category: 'pad',
      description: 'Octave-shifted shimmer fifths + lush stereo wash with slow attack; Y opens celestial air, Z blooms shimmer.',
      mpeHints: { x: 'Celestial Drift', y: 'Celestial Air', z: 'Shimmer Bloom' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: 'triangle',
        osc2Mix: 0.42,
        osc2Semitones: 7,
        unisonVoices: 2,
        unisonSpreadCents: 30,
        subType: 'sine',
        subSemitones: -12,
        shimmerSemitones: 12,
        shimmerBaseMix: 0.38,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.40,
        noiseFilterType: 'highpass',
        noiseFilterFreq: 4200,
        airShelfDb: 3.5,
        driveCurve: 'warm',
        yCutoffOct: 2.8,
        yAir: 0.45,
        yShimmer: 0.65,
        zShimmer: 0.88,
        zGainBoost: 0.45,
        zCutoffOct: 1.4,
        zVibrato: 0.25,
      },
      defaults: {
        cutoff: 1650, resonance: 0.22, detune: 0.42, sub_level: 0.28, fm_amount: 0.0,
        attack: 0.62, release: 2.10, level: 0.78,
        filter_env: 0.32, env_decay: 1.40, sustain: 0.90, glide: 0.06,
        vibrato_rate: 4.2, vibrato_depth: 0.14, noise_air: 0.08, drive: 0.08,
        chorus: 0.68, delay_mix: 0.48, reverb_mix: 0.72, stereo_width: 0.96,
        mpe_pitch_range: 12, mpe_y_depth: 0.90, mpe_z_depth: 0.92, hypno_shimmer: 0.84,
      },
    }),

    makePatch({
      id: 'tape_drift_pad',
      name: 'Tape Drift Pad',
      shortName: 'TAPE DRIFT',
      category: 'pad',
      description: 'Warm analog poly pad with gentle pitch drift LFO + dusty LPF; Y brightens, Z adds tape flutter/warmth.',
      mpeHints: { x: 'Tape Warp', y: 'Dusty Bright', z: 'Flutter + Warmth' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: 'triangle',
        osc2Mix: 0.48,
        unisonVoices: 3,
        unisonSpreadCents: 28,
        subType: 'triangle',
        subSemitones: -12,
        driftDepth: 11,
        driftRate: 0.42,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.35,
        noiseFilterType: 'bandpass',
        noiseFilterFreq: 2200,
        noiseFilterQ: 1.0,
        driveCurve: 'tape',
        voiceDrive: true,
        yCutoffOct: 2.6,
        yAir: 0.35,
        zVibrato: 0.62,
        zDrive: 0.58,
        zDrift: 0.75,
        zCutoffOct: 0.9,
      },
      defaults: {
        cutoff: 1150, resonance: 0.24, detune: 0.46, sub_level: 0.22, fm_amount: 0.0,
        attack: 0.48, release: 1.85, level: 0.80,
        filter_env: 0.24, env_decay: 1.20, sustain: 0.88, glide: 0.08,
        vibrato_rate: 3.4, vibrato_depth: 0.16, noise_air: 0.14, drive: 0.32,
        chorus: 0.56, delay_mix: 0.32, reverb_mix: 0.56, stereo_width: 0.84,
        mpe_pitch_range: 12, mpe_y_depth: 0.86, mpe_z_depth: 0.88, hypno_shimmer: 0.26,
      },
    }),

    makePatch({
      id: 'glass_choir',
      name: 'Glass Choir Pad',
      shortName: 'GLASS CHOIR',
      category: 'pad',
      description: 'Crystalline FM bell-choir overtones + formant resonance; Y morphs vowel, Z swells ethereal glow.',
      mpeHints: { x: 'Pitch Glide', y: 'Choir Vowel', z: 'Ethereal Glow' },
      recipe: {
        osc1Type: 'sine',
        osc2Type: 'triangle',
        osc2Mix: 0.32,
        osc2Semitones: 12,
        unisonVoices: 2,
        unisonSpreadCents: 20,
        subType: 'sine',
        subSemitones: -12,
        fmRatio: 3.0,
        fmDecay: 1.1,
        fmSustainRatio: 0.48,
        shimmerSemitones: 12,
        shimmerBaseMix: 0.24,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.45,
        formantMorph: true,
        formantQ: 5.0,
        formantGainDb: 10,
        airShelfDb: 3.0,
        driveCurve: 'warm',
        yFormant: 1.0,
        yFm: 0.52,
        yCutoffOct: 1.4,
        zGainBoost: 0.50,
        zShimmer: 0.72,
        zVibrato: 0.44,
      },
      defaults: {
        cutoff: 3200, resonance: 0.22, detune: 0.28, sub_level: 0.14, fm_amount: 0.38,
        attack: 0.52, release: 2.00, level: 0.78,
        filter_env: 0.20, env_decay: 1.15, sustain: 0.86, glide: 0.05,
        vibrato_rate: 4.8, vibrato_depth: 0.14, noise_air: 0.06, drive: 0.05,
        chorus: 0.60, delay_mix: 0.42, reverb_mix: 0.74, stereo_width: 0.94,
        mpe_pitch_range: 12, mpe_y_depth: 0.95, mpe_z_depth: 0.90, hypno_shimmer: 0.76,
      },
    }),

    makePatch({
      id: 'hypno_drone',
      name: 'Hypno Drone Wash',
      shortName: 'HYPNO DRONE',
      category: 'pad',
      description: 'Deep evolving harmonic drone + sub fifth; Y sweeps resonant comb/filter, Z intensifies hypnotic pulse.',
      mpeHints: { x: 'Drone Detune', y: 'Comb / Filter', z: 'Hypno Pulse' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: 'triangle',
        osc2Mix: 0.44,
        osc2Semitones: 7,
        unisonVoices: 2,
        unisonSpreadCents: 34,
        subType: 'sine',
        subSemitones: -12,
        shimmerSemitones: 7,
        shimmerBaseMix: 0.22,
        pulseRate: 1.6,
        pulseDepth: 0.22,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.30,
        secondaryFilterType: 'peaking',
        secondaryFreqRatio: 1.5,
        secondaryQ: 6.5,
        secondaryGainDb: 11,
        driveCurve: 'tape',
        voiceDrive: true,
        yCutoffOct: 3.1,
        ySecondaryOct: 3.4,
        yReso: 0.32,
        zPulse: 0.84,
        zDrive: 0.55,
        zShimmer: 0.56,
        zCutoffOct: 1.2,
      },
      defaults: {
        cutoff: 780, resonance: 0.56, detune: 0.48, sub_level: 0.64, fm_amount: 0.08,
        attack: 0.78, release: 2.60, level: 0.80,
        filter_env: 0.30, env_decay: 1.80, sustain: 0.94, glide: 0.14,
        vibrato_rate: 2.2, vibrato_depth: 0.12, noise_air: 0.08, drive: 0.28,
        chorus: 0.64, delay_mix: 0.52, reverb_mix: 0.76, stereo_width: 0.92,
        mpe_pitch_range: 12, mpe_y_depth: 0.92, mpe_z_depth: 0.92, hypno_shimmer: 0.68,
      },
    }),

    makePatch({
      id: 'arctic_subcloud',
      name: 'Arctic Sub-Cloud',
      shortName: 'ARCTIC CLOUD',
      category: 'pad',
      description: 'Icy triangle+sine cloud with high-passed breath noise + wide stereo tail; Y frost brightness, Z swell.',
      mpeHints: { x: 'Ice Glide', y: 'Frost Bright', z: 'Cloud Swell' },
      recipe: {
        osc1Type: 'triangle',
        osc2Type: 'sine',
        osc2Mix: 0.46,
        osc2Semitones: 12,
        unisonVoices: 2,
        unisonSpreadCents: 24,
        subType: 'sine',
        subSemitones: -12,
        shimmerSemitones: 12,
        shimmerBaseMix: 0.26,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.45,
        noiseFilterType: 'highpass',
        noiseFilterFreq: 3800,
        airShelfDb: 4.0,
        driveCurve: 'warm',
        yCutoffOct: 2.7,
        yAir: 0.72,
        yShimmer: 0.55,
        zGainBoost: 0.56,
        zAir: 0.48,
        zShimmer: 0.62,
        zVibrato: 0.20,
      },
      defaults: {
        cutoff: 2600, resonance: 0.26, detune: 0.34, sub_level: 0.48, fm_amount: 0.0,
        attack: 0.58, release: 2.35, level: 0.78,
        filter_env: 0.22, env_decay: 1.30, sustain: 0.88, glide: 0.05,
        vibrato_rate: 3.8, vibrato_depth: 0.10, noise_air: 0.34, drive: 0.04,
        chorus: 0.58, delay_mix: 0.44, reverb_mix: 0.78, stereo_width: 0.98,
        mpe_pitch_range: 12, mpe_y_depth: 0.90, mpe_z_depth: 0.90, hypno_shimmer: 0.72,
      },
    }),

    /* ═══ CATEGORY 4: STRINGS & KEYS (#34d399) ═══ */
    makePatch({
      id: 'cinematic_strings',
      name: 'Cinematic Bowed Strings',
      shortName: 'CINE STRINGS',
      category: 'strings_keys',
      description: 'Layered ensemble saws with bowed attack + rosin air noise; Z controls bow pressure/volume, Y brightens bow.',
      mpeHints: { x: 'String Glide', y: 'Bow Position', z: 'Bow Pressure' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: null,
        unisonVoices: 4,
        unisonSpreadCents: 30,
        subType: 'triangle',
        subSemitones: -12,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.48,
        filterAttack: 0.22,
        secondaryFilterType: 'peaking',
        secondaryFreqHz: 520,
        secondaryQ: 1.6,
        secondaryGainDb: 4.5,
        noiseFilterType: 'bandpass',
        noiseFilterFreq: 2400,
        noiseFilterQ: 1.4,
        driveCurve: 'warm',
        yCutoffOct: 2.5,
        yAir: 0.46,
        zGainBoost: 0.78,
        zCutoffOct: 2.0,
        zAir: 0.52,
        zVibrato: 0.48,
      },
      defaults: {
        cutoff: 2100, resonance: 0.20, detune: 0.44, sub_level: 0.18, fm_amount: 0.0,
        attack: 0.28, release: 0.95, level: 0.80,
        filter_env: 0.30, env_decay: 0.85, sustain: 0.88, glide: 0.04,
        vibrato_rate: 5.2, vibrato_depth: 0.20, noise_air: 0.24, drive: 0.08,
        chorus: 0.52, delay_mix: 0.16, reverb_mix: 0.58, stereo_width: 0.90,
        mpe_pitch_range: 12, mpe_y_depth: 0.88, mpe_z_depth: 0.94, hypno_shimmer: 0.28,
      },
    }),

    makePatch({
      id: 'chamber_cello',
      name: 'Chamber Cello',
      shortName: 'CELLO',
      category: 'strings_keys',
      description: 'Rich warm cello formant resonance; expressive vibrato on Z, Y adds bow bite.',
      mpeHints: { x: 'Finger Slide', y: 'Bow Bite', z: 'Cello Vibrato' },
      recipe: {
        osc1Type: 'sawtooth',
        osc2Type: 'triangle',
        osc2Mix: 0.36,
        unisonVoices: 2,
        unisonSpreadCents: 14,
        subType: 'sine',
        subSemitones: -12,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.45,
        filterAttack: 0.11,
        bodyFormants: Object.freeze([
          Object.freeze({ freq: 240, q: 2.4, gainDb: 6.5 }),
          Object.freeze({ freq: 620, q: 2.2, gainDb: 5.0 }),
        ]),
        noiseFilterType: 'bandpass',
        noiseFilterFreq: 1850,
        noiseFilterQ: 1.8,
        driveCurve: 'warm',
        yCutoffOct: 2.4,
        yAir: 0.62,
        yDrive: 0.35,
        zVibrato: 0.86,
        zGainBoost: 0.58,
        zCutoffOct: 1.4,
      },
      defaults: {
        cutoff: 1650, resonance: 0.24, detune: 0.18, sub_level: 0.14, fm_amount: 0.0,
        attack: 0.11, release: 0.48, level: 0.84,
        filter_env: 0.34, env_decay: 0.65, sustain: 0.84, glide: 0.06,
        vibrato_rate: 5.3, vibrato_depth: 0.22, noise_air: 0.18, drive: 0.14,
        chorus: 0.22, delay_mix: 0.12, reverb_mix: 0.44, stereo_width: 0.62,
        mpe_pitch_range: 12, mpe_y_depth: 0.88, mpe_z_depth: 0.94, hypno_shimmer: 0.10,
      },
    }),

    makePatch({
      id: 'warm_rhodes',
      name: 'Warm Rhodes Electric',
      shortName: 'WARM RHODES',
      category: 'strings_keys',
      description: 'Sine fundamental + bell tine FM transient + stereo tremolo; Y brightens tine bark, Z deepens tremolo.',
      mpeHints: { x: 'Subtle Bend', y: 'Tine Bark', z: 'Stereo Tremolo' },
      recipe: {
        osc1Type: 'sine',
        osc2Type: 'triangle',
        osc2Mix: 0.20,
        unisonVoices: 1,
        subType: 'sine',
        subSemitones: -12,
        fmRatio: 7.0,
        fmDecay: 0.14,
        fmSustainRatio: 0.08,
        tremoloRate: 4.2,
        tremoloDepth: 0.24,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.50,
        driveCurve: 'tube',
        voiceDrive: true,
        yFm: 0.82,
        yCutoffOct: 2.2,
        yDrive: 0.45,
        zTremolo: 0.82,
        zDrive: 0.48,
        zGainBoost: 0.25,
        zVibrato: 0.12,
      },
      defaults: {
        cutoff: 2400, resonance: 0.14, detune: 0.08, sub_level: 0.08, fm_amount: 0.34,
        attack: 0.004, release: 0.52, level: 0.86,
        filter_env: 0.42, env_decay: 1.15, sustain: 0.28, glide: 0.0,
        vibrato_rate: 4.2, vibrato_depth: 0.06, noise_air: 0.03, drive: 0.22,
        chorus: 0.42, delay_mix: 0.20, reverb_mix: 0.32, stereo_width: 0.78,
        mpe_pitch_range: 12, mpe_y_depth: 0.90, mpe_z_depth: 0.88, hypno_shimmer: 0.16,
      },
    }),

    makePatch({
      id: 'felt_lofi_piano',
      name: 'Felt Lo-Fi Piano',
      shortName: 'FELT PIANO',
      category: 'strings_keys',
      description: 'Warm muted felt hammer transient + soft woody resonance + mechanical key thump; Y opens lid, Z adds warmth.',
      mpeHints: { x: 'Tape Pitch', y: 'Open Lid', z: 'Felt Warmth' },
      recipe: {
        osc1Type: 'triangle',
        osc2Type: 'sine',
        osc2Mix: 0.52,
        unisonVoices: 1,
        subType: 'sine',
        subSemitones: -12,
        fmRatio: 2.0,
        fmDecay: 0.07,
        fmSustainRatio: 0.05,
        driftDepth: 5,
        driftRate: 0.36,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.42,
        secondaryFilterType: 'peaking',
        secondaryFreqHz: 390,
        secondaryQ: 1.5,
        secondaryGainDb: 4.0,
        noiseFilterType: 'lowpass',
        noiseFilterFreq: 680,
        noiseBurst: true,
        noiseBurstDur: 0.045,
        driveCurve: 'tape',
        voiceDrive: true,
        yCutoffOct: 3.0,
        yFm: 0.38,
        yAir: 0.35,
        zDrive: 0.48,
        zGainBoost: 0.40,
        zCutoffOct: 0.9,
        zVibrato: 0.10,
      },
      defaults: {
        cutoff: 1080, resonance: 0.14, detune: 0.14, sub_level: 0.10, fm_amount: 0.14,
        attack: 0.009, release: 0.62, level: 0.86,
        filter_env: 0.38, env_decay: 1.45, sustain: 0.16, glide: 0.0,
        vibrato_rate: 3.6, vibrato_depth: 0.06, noise_air: 0.22, drive: 0.20,
        chorus: 0.28, delay_mix: 0.16, reverb_mix: 0.46, stereo_width: 0.68,
        mpe_pitch_range: 12, mpe_y_depth: 0.88, mpe_z_depth: 0.86, hypno_shimmer: 0.18,
      },
    }),

    makePatch({
      id: 'crystal_harp',
      name: 'Crystal Pluck Harp',
      shortName: 'CRYSTAL HARP',
      category: 'strings_keys',
      description: 'Karplus/FM plucked crystal strings with shimmering delay; Y increases sparkle, Z adds sustained shimmer halo.',
      mpeHints: { x: 'String Bend', y: 'Crystal Sparkle', z: 'Shimmer Halo' },
      recipe: {
        osc1Type: 'triangle',
        osc2Type: 'sine',
        osc2Mix: 0.38,
        osc2Semitones: 12,
        unisonVoices: 2,
        unisonSpreadCents: 14,
        subType: 'sine',
        subSemitones: -12,
        fmRatio: 4.0,
        fmDecay: 0.095,
        fmSustainRatio: 0.10,
        shimmerSemitones: 12,
        shimmerBaseMix: 0.16,
        filterType: 'lowpass',
        filterSlope: 12,
        filterKeyTrack: 0.55,
        noiseFilterType: 'bandpass',
        noiseFilterFreq: 4200,
        noiseFilterQ: 2.2,
        noiseBurst: true,
        noiseBurstDur: 0.022,
        airShelfDb: 4.0,
        driveCurve: 'warm',
        yFm: 0.78,
        yCutoffOct: 2.3,
        yShimmer: 0.55,
        zShimmer: 0.92,
        zGainBoost: 0.68,
        zCutoffOct: 1.2,
        zVibrato: 0.22,
      },
      defaults: {
        cutoff: 4200, resonance: 0.30, detune: 0.16, sub_level: 0.08, fm_amount: 0.52,
        attack: 0.002, release: 1.15, level: 0.82,
        filter_env: 0.56, env_decay: 0.92, sustain: 0.08, glide: 0.0,
        vibrato_rate: 5.0, vibrato_depth: 0.10, noise_air: 0.26, drive: 0.06,
        chorus: 0.42, delay_mix: 0.48, reverb_mix: 0.58, stereo_width: 0.88,
        mpe_pitch_range: 12, mpe_y_depth: 0.92, mpe_z_depth: 0.94, hypno_shimmer: 0.72,
      },
    }),

    /* ═══ CLASSIC NON-MPE PRESETS (20 Rock-Solid Locked-Pitch Club & Studio Patches) ═══ */
    // Classic Bass (5)
    makePatch({
      id: 'moog_sub_punch',
      name: 'Moog Sub Punch [Classic]',
      shortName: 'MOOG PUNCH',
      category: 'bass',
      mpe: false,
      description: 'Classic non-MPE fat 24dB Moog ladder bass with tight punchy attack and locked pitch.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Punch' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'square', osc2Mix: 0.38, osc2Semitones: 0,
        unisonVoices: 2, unisonSpreadCents: 10, subType: 'sine', subSemitones: -12,
        filterType: 'lowpass', filterSlope: 24, filterKeyTrack: 0.4, driveCurve: 'warm', voiceDrive: true,
      },
      defaults: {
        cutoff: 680, resonance: 0.26, detune: 0.14, sub_level: 0.62, fm_amount: 0.0,
        attack: 0.003, release: 0.22, level: 0.96, filter_env: 0.55, env_decay: 0.22, sustain: 0.72,
        glide: 0.0, vibrato_rate: 4.0, vibrato_depth: 0.0, noise_air: 0.0, drive: 0.42,
        chorus: 0.0, delay_mix: 0.0, reverb_mix: 0.02, stereo_width: 0.18,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),
    makePatch({
      id: 'house_organ_bass',
      name: 'House Organ Bass [Classic]',
      shortName: 'ORGAN BASS',
      category: 'bass',
      mpe: false,
      description: 'Classic 90s house M1 percussive organ bass with octave+fifth punch.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Punch' },
      recipe: {
        osc1Type: 'triangle', osc2Type: 'sine', osc2Mix: 0.55, osc2Semitones: 19,
        unisonVoices: 1, subType: 'sine', subSemitones: -12, fmRatio: 2.0, fmDecay: 0.08, fmSustainRatio: 0.1,
        filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.5, driveCurve: 'warm',
      },
      defaults: {
        cutoff: 1650, resonance: 0.14, detune: 0.02, sub_level: 0.68, fm_amount: 0.28,
        attack: 0.002, release: 0.14, level: 0.96, filter_env: 0.45, env_decay: 0.16, sustain: 0.35,
        glide: 0.0, vibrato_rate: 4.0, vibrato_depth: 0.0, noise_air: 0.0, drive: 0.26,
        chorus: 0.08, delay_mix: 0.0, reverb_mix: 0.04, stereo_width: 0.22,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),
    makePatch({
      id: 'trance_rolling_saw',
      name: 'Trance Rolling Saw [Classic]',
      shortName: 'TRANCE SAW',
      category: 'bass',
      mpe: false,
      description: 'Tight 16th-note trance rolling sawtooth bass with snappy resonant filter pluck.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Punch' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'sawtooth', osc2Mix: 0.42, osc2Semitones: 0,
        unisonVoices: 2, unisonSpreadCents: 14, subType: 'sine', subSemitones: -12,
        filterType: 'lowpass', filterSlope: 24, filterKeyTrack: 0.35, driveCurve: 'tube', voiceDrive: true,
      },
      defaults: {
        cutoff: 520, resonance: 0.32, detune: 0.18, sub_level: 0.58, fm_amount: 0.0,
        attack: 0.002, release: 0.12, level: 0.95, filter_env: 0.74, env_decay: 0.14, sustain: 0.42,
        glide: 0.0, vibrato_rate: 4.0, vibrato_depth: 0.0, noise_air: 0.0, drive: 0.38,
        chorus: 0.0, delay_mix: 0.0, reverb_mix: 0.02, stereo_width: 0.24,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),
    makePatch({
      id: 'juno_106_bass',
      name: 'Juno 106 Bass [Classic]',
      shortName: 'JUNO BASS',
      category: 'bass',
      mpe: false,
      description: 'Warm vintage Juno pulse+sub bass with subtle stereo BBD chorus width.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Punch' },
      recipe: {
        osc1Type: 'square', osc2Type: 'sawtooth', osc2Mix: 0.34, osc2Semitones: 0,
        unisonVoices: 1, subType: 'square', subSemitones: -12,
        filterType: 'lowpass', filterSlope: 24, filterKeyTrack: 0.45, driveCurve: 'tape',
      },
      defaults: {
        cutoff: 820, resonance: 0.22, detune: 0.06, sub_level: 0.55, fm_amount: 0.0,
        attack: 0.004, release: 0.24, level: 0.94, filter_env: 0.48, env_decay: 0.28, sustain: 0.68,
        glide: 0.0, vibrato_rate: 4.0, vibrato_depth: 0.0, noise_air: 0.0, drive: 0.24,
        chorus: 0.34, delay_mix: 0.0, reverb_mix: 0.04, stereo_width: 0.45,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),
    makePatch({
      id: 'donk_fm_bass',
      name: 'Donk FM Club Bass [Classic]',
      shortName: 'DONK FM',
      category: 'bass',
      mpe: false,
      description: 'Snappy hollow 2-op FM bounce/donk bass built to cut straight through heavy drums.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Punch' },
      recipe: {
        osc1Type: 'sine', osc2Type: 'triangle', osc2Mix: 0.22, osc2Semitones: 0,
        unisonVoices: 1, subType: 'sine', subSemitones: -12,
        fmRatio: 3.0, fmHarmonicRatio: 2.0, fmDecay: 0.11, fmSustainRatio: 0.08,
        filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.5, driveCurve: 'tube', voiceDrive: true,
      },
      defaults: {
        cutoff: 2400, resonance: 0.20, detune: 0.0, sub_level: 0.60, fm_amount: 0.72,
        attack: 0.002, release: 0.16, level: 0.96, filter_env: 0.36, env_decay: 0.18, sustain: 0.32,
        glide: 0.0, vibrato_rate: 4.0, vibrato_depth: 0.0, noise_air: 0.0, drive: 0.44,
        chorus: 0.0, delay_mix: 0.0, reverb_mix: 0.05, stereo_width: 0.20,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),

    // Classic Leads (5)
    makePatch({
      id: 'trance_anthem_pluck',
      name: 'Trance Anthem Pluck [Classic]',
      shortName: 'TRANCE PLK',
      category: 'lead',
      mpe: false,
      description: 'Uplifting unison supersaw trance pluck with sparkling dotted ping-pong delay.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Pluck' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'sawtooth', osc2Mix: 0.35, osc2Semitones: 12,
        unisonVoices: 4, unisonSpreadCents: 24, subType: 'sine', subSemitones: -12,
        filterType: 'lowpass', filterSlope: 24, filterKeyTrack: 0.55, airShelfDb: 3.0, driveCurve: 'warm',
      },
      defaults: {
        cutoff: 920, resonance: 0.24, detune: 0.42, sub_level: 0.14, fm_amount: 0.0,
        attack: 0.002, release: 0.38, level: 0.90, filter_env: 0.78, env_decay: 0.24, sustain: 0.16,
        glide: 0.0, vibrato_rate: 5.0, vibrato_depth: 0.0, noise_air: 0.0, drive: 0.20,
        chorus: 0.32, delay_mix: 0.44, reverb_mix: 0.36, stereo_width: 0.86,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.25,
      },
    }),
    makePatch({
      id: 'festival_bigroom_saw',
      name: 'Festival Bigroom Saw [Classic]',
      shortName: 'BIGROOM SAW',
      category: 'lead',
      mpe: false,
      description: 'Massive 5-voice detuned stadium supersaw lead with huge stereo spread.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Power' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'square', osc2Mix: 0.26, osc2Semitones: 12,
        unisonVoices: 5, unisonSpreadCents: 38, subType: 'sawtooth', subSemitones: -12,
        filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.5, airShelfDb: 4.0, driveCurve: 'tube', voiceDrive: true,
      },
      defaults: {
        cutoff: 7600, resonance: 0.18, detune: 0.62, sub_level: 0.26, fm_amount: 0.0,
        attack: 0.005, release: 0.34, level: 0.90, filter_env: 0.32, env_decay: 0.35, sustain: 0.88,
        glide: 0.0, vibrato_rate: 5.2, vibrato_depth: 0.02, noise_air: 0.05, drive: 0.36,
        chorus: 0.45, delay_mix: 0.24, reverb_mix: 0.34, stereo_width: 0.96,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.18,
      },
    }),
    makePatch({
      id: 'retro_chiptune_lead',
      name: 'Retro 8-Bit Chiptune [Classic]',
      shortName: '8-BIT CHIP',
      category: 'lead',
      mpe: false,
      description: 'Crisp classic NES/GameBoy square lead with zero mush and instant attack.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Snap' },
      recipe: {
        osc1Type: 'square', osc2Type: 'square', osc2Mix: 0.22, osc2Semitones: 12,
        unisonVoices: 1, subType: 'triangle', subSemitones: -12,
        filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.6, driveCurve: 'warm',
      },
      defaults: {
        cutoff: 11000, resonance: 0.10, detune: 0.0, sub_level: 0.18, fm_amount: 0.0,
        attack: 0.002, release: 0.10, level: 0.88, filter_env: 0.12, env_decay: 0.18, sustain: 0.78,
        glide: 0.0, vibrato_rate: 6.2, vibrato_depth: 0.04, noise_air: 0.0, drive: 0.14,
        chorus: 0.0, delay_mix: 0.22, reverb_mix: 0.10, stereo_width: 0.35,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),
    makePatch({
      id: 'classic_mono_square',
      name: 'Classic Mono Square [Classic]',
      shortName: 'MONO SQUARE',
      category: 'lead',
      mpe: false,
      description: 'Woody resonant analog square lead with creamy portamento glide.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Warmth' },
      recipe: {
        osc1Type: 'square', osc2Type: 'triangle', osc2Mix: 0.28, osc2Semitones: 0,
        unisonVoices: 2, unisonSpreadCents: 12, subType: 'sine', subSemitones: -12,
        filterType: 'lowpass', filterSlope: 24, filterKeyTrack: 0.5, driveCurve: 'tape',
      },
      defaults: {
        cutoff: 2400, resonance: 0.26, detune: 0.16, sub_level: 0.20, fm_amount: 0.0,
        attack: 0.006, release: 0.24, level: 0.90, filter_env: 0.34, env_decay: 0.32, sustain: 0.82,
        glide: 0.06, vibrato_rate: 5.0, vibrato_depth: 0.05, noise_air: 0.0, drive: 0.22,
        chorus: 0.20, delay_mix: 0.26, reverb_mix: 0.22, stereo_width: 0.55,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),
    makePatch({
      id: 'acid_arp_stab',
      name: 'Acid Arp Stab [Classic]',
      shortName: 'ACID STAB',
      category: 'lead',
      mpe: false,
      description: 'Punchy 24dB resonant 303 acid stab lead for hypnotic rave hooks.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Bite' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'square', osc2Mix: 0.25, osc2Semitones: 0,
        unisonVoices: 1, subType: 'sine', subSemitones: -12,
        filterType: 'lowpass', filterSlope: 24, filterKeyTrack: 0.45, driveCurve: 'acid', voiceDrive: true,
      },
      defaults: {
        cutoff: 740, resonance: 0.68, detune: 0.04, sub_level: 0.18, fm_amount: 0.0,
        attack: 0.002, release: 0.18, level: 0.90, filter_env: 0.86, env_decay: 0.20, sustain: 0.26,
        glide: 0.03, vibrato_rate: 4.0, vibrato_depth: 0.0, noise_air: 0.0, drive: 0.56,
        chorus: 0.08, delay_mix: 0.34, reverb_mix: 0.18, stereo_width: 0.42,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),

    // Classic Pads (5)
    makePatch({
      id: 'juno_warm_strings',
      name: 'Juno Warm Strings [Classic]',
      shortName: 'JUNO STR',
      category: 'pad',
      mpe: false,
      description: 'Iconic lush vintage Juno-60 chorus string pad with silky slow swell.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Swell' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'square', osc2Mix: 0.28, osc2Semitones: 0,
        unisonVoices: 3, unisonSpreadCents: 20, subType: 'sine', subSemitones: -12,
        filterType: 'lowpass', filterSlope: 24, filterKeyTrack: 0.4, driveCurve: 'tape',
      },
      defaults: {
        cutoff: 2600, resonance: 0.16, detune: 0.34, sub_level: 0.22, fm_amount: 0.0,
        attack: 0.28, release: 1.4, level: 0.88, filter_env: 0.24, env_decay: 0.85, sustain: 0.88,
        glide: 0.0, vibrato_rate: 4.2, vibrato_depth: 0.04, noise_air: 0.04, drive: 0.12,
        chorus: 0.72, delay_mix: 0.16, reverb_mix: 0.48, stereo_width: 0.92,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.14,
      },
    }),
    makePatch({
      id: 'trance_gate_pad',
      name: 'Trance Gate Pad [Classic]',
      shortName: 'TRANCE GATE',
      category: 'pad',
      mpe: false,
      description: 'Rhythmic pulsing euphoric trance chord pad with shimmering wide tail.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Pulse' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'sawtooth', osc2Mix: 0.32, osc2Semitones: 12,
        unisonVoices: 4, unisonSpreadCents: 30, subType: 'sine', subSemitones: -12,
        pulseRate: 8.0, pulseDepth: 0.46, shimmerBaseMix: 0.24,
        filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.45, airShelfDb: 3.5, driveCurve: 'warm',
      },
      defaults: {
        cutoff: 3800, resonance: 0.22, detune: 0.48, sub_level: 0.16, fm_amount: 0.0,
        attack: 0.04, release: 0.95, level: 0.88, filter_env: 0.28, env_decay: 0.65, sustain: 0.86,
        glide: 0.0, vibrato_rate: 4.5, vibrato_depth: 0.02, noise_air: 0.06, drive: 0.16,
        chorus: 0.55, delay_mix: 0.38, reverb_mix: 0.54, stereo_width: 0.95,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.48,
      },
    }),
    makePatch({
      id: 'euphoric_air_pad',
      name: 'Euphoric Air Pad [Classic]',
      shortName: 'EUPHORIC',
      category: 'pad',
      mpe: false,
      description: 'Bright airy cathedral supersaw pad designed for hands-in-the-air breakdowns.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Air' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'triangle', osc2Mix: 0.34, osc2Semitones: 12,
        unisonVoices: 5, unisonSpreadCents: 32, subType: 'sine', subSemitones: -12,
        shimmerBaseMix: 0.36, filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.5,
        airShelfDb: 5.0, driveCurve: 'warm',
      },
      defaults: {
        cutoff: 5200, resonance: 0.16, detune: 0.52, sub_level: 0.14, fm_amount: 0.0,
        attack: 0.35, release: 1.8, level: 0.86, filter_env: 0.22, env_decay: 1.1, sustain: 0.90,
        glide: 0.0, vibrato_rate: 3.8, vibrato_depth: 0.03, noise_air: 0.12, drive: 0.08,
        chorus: 0.62, delay_mix: 0.32, reverb_mix: 0.66, stereo_width: 0.98,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.68,
      },
    }),
    makePatch({
      id: 'dark_techno_texture',
      name: 'Dark Techno Texture [Classic]',
      shortName: 'DARK TECH',
      category: 'pad',
      mpe: false,
      description: 'Gritty Berlin warehouse chord drone with resonant lowpass movement and tape grit.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Dark' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'square', osc2Mix: 0.44, osc2Semitones: 7,
        unisonVoices: 3, unisonSpreadCents: 28, subType: 'sine', subSemitones: -12,
        secondaryFilterType: 'notch', secondaryFreqRatio: 0.8, secondaryQ: 2.8,
        filterType: 'lowpass', filterSlope: 24, filterKeyTrack: 0.28, driveCurve: 'neuro', voiceDrive: true,
      },
      defaults: {
        cutoff: 1150, resonance: 0.38, detune: 0.44, sub_level: 0.42, fm_amount: 0.08,
        attack: 0.18, release: 1.25, level: 0.88, filter_env: 0.34, env_decay: 0.95, sustain: 0.84,
        glide: 0.0, vibrato_rate: 2.8, vibrato_depth: 0.04, noise_air: 0.14, drive: 0.50,
        chorus: 0.36, delay_mix: 0.36, reverb_mix: 0.52, stereo_width: 0.84,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.10,
      },
    }),
    makePatch({
      id: 'subliminal_fifths',
      name: 'Subliminal Fifths [Classic]',
      shortName: 'FIFTHS PAD',
      category: 'pad',
      mpe: false,
      description: 'Hypnotic power-fifth analog poly pad that makes single-finger pads sound like lush chords.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Swell' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'triangle', osc2Mix: 0.62, osc2Semitones: 7,
        unisonVoices: 3, unisonSpreadCents: 22, subType: 'sine', subSemitones: -12,
        filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.42, driveCurve: 'tape',
      },
      defaults: {
        cutoff: 2200, resonance: 0.18, detune: 0.32, sub_level: 0.28, fm_amount: 0.0,
        attack: 0.22, release: 1.45, level: 0.88, filter_env: 0.26, env_decay: 0.90, sustain: 0.86,
        glide: 0.0, vibrato_rate: 3.6, vibrato_depth: 0.03, noise_air: 0.06, drive: 0.16,
        chorus: 0.54, delay_mix: 0.28, reverb_mix: 0.54, stereo_width: 0.90,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.26,
      },
    }),

    // Classic Strings & Keys (5)
    makePatch({
      id: 'house_m1_piano',
      name: 'House M1 Piano [Classic]',
      shortName: 'M1 PIANO',
      category: 'strings_keys',
      mpe: false,
      description: 'Bright percussive 90s house rave piano for energetic chord stabs.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Attack' },
      recipe: {
        osc1Type: 'triangle', osc2Type: 'sawtooth', osc2Mix: 0.36, osc2Semitones: 12,
        unisonVoices: 2, unisonSpreadCents: 10, subType: 'sine', subSemitones: -12,
        fmRatio: 2.0, fmDecay: 0.12, fmSustainRatio: 0.06,
        noiseFilterType: 'bandpass', noiseFilterFreq: 3200, noiseFilterQ: 1.8, noiseBurst: true, noiseBurstDur: 0.02,
        filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.6, airShelfDb: 4.5, driveCurve: 'warm',
      },
      defaults: {
        cutoff: 6400, resonance: 0.12, detune: 0.12, sub_level: 0.16, fm_amount: 0.42,
        attack: 0.002, release: 0.42, level: 0.92, filter_env: 0.44, env_decay: 0.45, sustain: 0.24,
        glide: 0.0, vibrato_rate: 4.0, vibrato_depth: 0.0, noise_air: 0.18, drive: 0.18,
        chorus: 0.22, delay_mix: 0.14, reverb_mix: 0.28, stereo_width: 0.72,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),
    makePatch({
      id: 'fm_epiano',
      name: 'FM Tine Electric Piano [Classic]',
      shortName: 'FM EP',
      category: 'strings_keys',
      mpe: false,
      description: 'Classic 80s crystal FM bell-tine electric piano with warm stereo chorus.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Tine' },
      recipe: {
        osc1Type: 'sine', osc2Type: 'sine', osc2Mix: 0.32, osc2Semitones: 12,
        unisonVoices: 2, unisonSpreadCents: 8, subType: 'sine', subSemitones: -12,
        fmRatio: 14.0, fmHarmonicRatio: 1.0, fmDecay: 0.18, fmSustainRatio: 0.08,
        filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.5, airShelfDb: 3.0, driveCurve: 'warm',
      },
      defaults: {
        cutoff: 7800, resonance: 0.10, detune: 0.10, sub_level: 0.10, fm_amount: 0.46,
        attack: 0.002, release: 0.65, level: 0.90, filter_env: 0.22, env_decay: 0.75, sustain: 0.36,
        glide: 0.0, vibrato_rate: 4.6, vibrato_depth: 0.02, noise_air: 0.0, drive: 0.08,
        chorus: 0.46, delay_mix: 0.18, reverb_mix: 0.34, stereo_width: 0.80,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.12,
      },
    }),
    makePatch({
      id: 'classic_clavinet',
      name: 'Classic Clavinet [Classic]',
      shortName: 'CLAVINET',
      category: 'strings_keys',
      mpe: false,
      description: 'Funky snapping Hohner clavinet with biting midrange resonance.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Bite' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'square', osc2Mix: 0.48, osc2Semitones: 0,
        unisonVoices: 1, subType: 'sine', subSemitones: -12,
        secondaryFilterType: 'peaking', secondaryFreqHz: 1800, secondaryQ: 2.4, secondaryGainDb: 6.0,
        filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.65, driveCurve: 'tube', voiceDrive: true,
      },
      defaults: {
        cutoff: 4800, resonance: 0.28, detune: 0.02, sub_level: 0.08, fm_amount: 0.16,
        attack: 0.002, release: 0.14, level: 0.92, filter_env: 0.62, env_decay: 0.22, sustain: 0.18,
        glide: 0.0, vibrato_rate: 4.0, vibrato_depth: 0.0, noise_air: 0.06, drive: 0.34,
        chorus: 0.10, delay_mix: 0.08, reverb_mix: 0.16, stereo_width: 0.45,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),
    makePatch({
      id: 'church_pipe_organ',
      name: 'Church Pipe Organ [Classic]',
      shortName: 'PIPE ORGAN',
      category: 'strings_keys',
      mpe: false,
      description: 'Full-drawbar cathedral pipe organ with rich harmonics and grand hall reverb.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Full Drawbar' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'triangle', osc2Mix: 0.48, osc2Semitones: 12,
        unisonVoices: 3, unisonSpreadCents: 14, subType: 'triangle', subSemitones: -12,
        shimmerBaseMix: 0.26, filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.5, driveCurve: 'warm',
      },
      defaults: {
        cutoff: 4600, resonance: 0.12, detune: 0.18, sub_level: 0.46, fm_amount: 0.0,
        attack: 0.025, release: 0.55, level: 0.88, filter_env: 0.08, env_decay: 0.40, sustain: 0.96,
        glide: 0.0, vibrato_rate: 5.5, vibrato_depth: 0.02, noise_air: 0.08, drive: 0.12,
        chorus: 0.24, delay_mix: 0.08, reverb_mix: 0.62, stereo_width: 0.82,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.24,
      },
    }),
    makePatch({
      id: 'staccato_strings',
      name: 'Staccato Strings [Classic]',
      shortName: 'STACC STR',
      category: 'strings_keys',
      mpe: false,
      description: 'Tight cinematic rhythmic staccato string section with woody bow attack.',
      mpeHints: { x: 'Locked Pitch', y: 'Fixed Tone', z: 'Velocity Bow' },
      recipe: {
        osc1Type: 'sawtooth', osc2Type: 'sawtooth', osc2Mix: 0.32, osc2Semitones: 12,
        unisonVoices: 4, unisonSpreadCents: 22, subType: 'sine', subSemitones: -12,
        noiseFilterType: 'bandpass', noiseFilterFreq: 2600, noiseFilterQ: 1.5, noiseBurst: true, noiseBurstDur: 0.035,
        filterType: 'lowpass', filterSlope: 12, filterKeyTrack: 0.55, driveCurve: 'warm',
      },
      defaults: {
        cutoff: 3600, resonance: 0.16, detune: 0.34, sub_level: 0.14, fm_amount: 0.0,
        attack: 0.012, release: 0.26, level: 0.90, filter_env: 0.42, env_decay: 0.24, sustain: 0.32,
        glide: 0.0, vibrato_rate: 5.4, vibrato_depth: 0.04, noise_air: 0.22, drive: 0.12,
        chorus: 0.32, delay_mix: 0.12, reverb_mix: 0.42, stereo_width: 0.84,
        mpe_pitch_range: 2, mpe_y_depth: 0.0, mpe_z_depth: 0.0, hypno_shimmer: 0.0,
      },
    }),
  ]);

  const PATCH_MAP = {};
  const PATCHES_BY_CATEGORY = {
    bass: [],
    lead: [],
    pad: [],
    strings_keys: [],
  };
  for (let i = 0; i < PATCHES.length; i++) {
    const p = PATCHES[i];
    PATCH_MAP[p.id] = p;
    if (PATCHES_BY_CATEGORY[p.category]) {
      PATCHES_BY_CATEGORY[p.category].push(p);
    }
  }

  /* ── Numeric & Musical Utility Helpers ── */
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

  function midiToNoteName(midi) {
    const m = Math.round(clamp(midi, 0, 127));
    const pc = ((m % 12) + 12) % 12;
    const oct = Math.floor(m / 12) - 1;
    return ROOTS[pc] + String(oct);
  }

  function normalizeRoot(input) {
    if (typeof input === 'number' && Number.isFinite(input)) {
      const idx = ((Math.round(input) % 12) + 12) % 12;
      return ROOTS[idx];
    }
    if (typeof input === 'string') {
      const trimmed = input.trim();
      if (ROOTS.indexOf(trimmed) !== -1) return trimmed;
      const lower = trimmed.toLowerCase();
      if (ROOT_ALIASES[lower] != null) return ROOTS[ROOT_ALIASES[lower]];
    }
    return null;
  }

  function normalizeScaleId(input) {
    if (typeof input !== 'string') return null;
    const raw = input.trim();
    if (SCALES[raw]) return raw;
    const lower = raw.toLowerCase();
    if (SCALE_ALIASES[lower]) return SCALE_ALIASES[lower];
    const snake = lower.replace(/[\s-]+/g, '_');
    if (SCALES[snake]) return snake;
    if (SCALE_ALIASES[snake]) return SCALE_ALIASES[snake];
    return null;
  }

  function interpolateFormants(yVal) {
    const y = clamp(yVal, 0, 1);
    const segs = VOWEL_FORMANTS.length - 1; // 3 segments: A->E, E->I, I->O
    const scaled = y * segs;
    const idx = Math.min(segs - 1, Math.floor(scaled));
    const frac = scaled - idx;
    const a = VOWEL_FORMANTS[idx];
    const b = VOWEL_FORMANTS[idx + 1];
    return {
      f1: a.f1 * Math.pow(b.f1 / a.f1, frac),
      f2: a.f2 * Math.pow(b.f2 / a.f2, frac),
    };
  }

  function paramToNorm(spec, val) {
    const v = clamp(val, spec.min, spec.max);
    if (spec.curve === 'log' && spec.min > 0 && spec.max > spec.min) {
      return clamp(Math.log(v / spec.min) / Math.log(spec.max / spec.min), 0, 1);
    }
    return clamp((v - spec.min) / Math.max(1e-9, spec.max - spec.min), 0, 1);
  }

  function normToParam(spec, norm) {
    const n = clamp(norm, 0, 1);
    let raw;
    if (spec.curve === 'log' && spec.min > 0 && spec.max > spec.min) {
      raw = spec.min * Math.pow(spec.max / spec.min, n);
    } else {
      raw = spec.min + n * (spec.max - spec.min);
    }
    if (spec.step && spec.step >= 1) {
      raw = Math.round(raw / spec.step) * spec.step;
    }
    return clamp(raw, spec.min, spec.max);
  }

  function formatParamValue(key, val) {
    const spec = PARAM_SPEC_MAP[key];
    if (!spec) return String(val);
    const v = clamp(val, spec.min, spec.max);
    if (spec.unit === 'Hz') {
      if (v >= 1000) return (v / 1000).toFixed(2) + ' kHz';
      if (spec.max <= 20) return v.toFixed(1) + ' Hz';
      return Math.round(v) + ' Hz';
    }
    if (spec.unit === 's') {
      if (v < 0.1) return Math.round(v * 1000) + ' ms';
      return v.toFixed(2) + ' s';
    }
    if (spec.unit === 'st') {
      return '±' + Math.round(v) + ' st';
    }
    if (spec.unit === '%') {
      return Math.round(v * 100) + '%';
    }
    return String(v);
  }

  /* ── Defensive WebAudio AudioParam Helpers ── */
  function safeSetValue(param, val, t) {
    if (!param) return;
    const safe = Number.isFinite(val) ? val : 0;
    try {
      if (typeof param.setValueAtTime === 'function') {
        param.setValueAtTime(safe, t);
      } else {
        param.value = safe;
      }
    } catch (_) {
      try { param.value = safe; } catch (_2) {}
    }
  }

  function safeLinearRamp(param, val, t) {
    if (!param) return;
    const safe = Number.isFinite(val) ? val : 0;
    try {
      if (typeof param.linearRampToValueAtTime === 'function') {
        param.linearRampToValueAtTime(safe, t);
      } else {
        param.value = safe;
      }
    } catch (_) {
      try { param.value = safe; } catch (_2) {}
    }
  }

  function safeExpRamp(param, val, t) {
    if (!param) return;
    const safe = Math.max(0.0001, Number.isFinite(val) ? val : 0.0001);
    try {
      if (typeof param.exponentialRampToValueAtTime === 'function') {
        param.exponentialRampToValueAtTime(safe, t);
      } else if (typeof param.linearRampToValueAtTime === 'function') {
        param.linearRampToValueAtTime(safe, t);
      } else {
        param.value = safe;
      }
    } catch (_) {
      try { param.value = safe; } catch (_2) {}
    }
  }

  function safeSetTarget(param, val, t, tc) {
    if (!param) return;
    const safe = Number.isFinite(val) ? val : 0;
    const tau = Math.max(0.001, Number.isFinite(tc) ? tc : 0.02);
    try {
      if (typeof param.setTargetAtTime === 'function') {
        param.setTargetAtTime(safe, t, tau);
      } else if (typeof param.linearRampToValueAtTime === 'function') {
        param.linearRampToValueAtTime(safe, t + tau * 2);
      } else {
        param.value = safe;
      }
    } catch (_) {
      try { param.value = safe; } catch (_2) {}
    }
  }

  function safeCancel(param, t) {
    if (!param) return;
    try {
      if (typeof param.cancelScheduledValues === 'function') {
        param.cancelScheduledValues(t);
      }
    } catch (_) {}
  }

  function safeDisconnect(node) {
    if (!node) return;
    try {
      if (typeof node.disconnect === 'function') node.disconnect();
    } catch (_) {}
  }

  function safeStop(source, t) {
    if (!source) return;
    try {
      if (typeof source.stop === 'function') {
        if (t != null) source.stop(t);
        else source.stop();
      }
    } catch (_) {}
  }

  function createTimer(fn, ms) {
    if (typeof setTimeout !== 'function') return null;
    const id = setTimeout(fn, ms);
    if (id && typeof id.unref === 'function') {
      try { id.unref(); } catch (_) {}
    }
    return id;
  }

  /* ── Cached Waveshaper Curves & Synthesized Buffers ── */
  const SHAPER_CURVES = {};

  function getSaturationCurve(kind) {
    const key = kind || 'warm';
    if (SHAPER_CURVES[key]) return SHAPER_CURVES[key];
    const curve = new Float32Array(WAVESHAPER_SAMPLES);
    for (let i = 0; i < WAVESHAPER_SAMPLES; i++) {
      const x = (i * 2) / (WAVESHAPER_SAMPLES - 1) - 1;
      let y;
      if (key === 'tape') {
        // Asymmetric warm tape saturation (subtle 2nd harmonic)
        const s = x * 2.4 + 0.09 * x * x;
        y = Math.tanh(s) / Math.tanh(2.5);
      } else if (key === 'neuro') {
        // Aggressive folded neuro grit with controlled ceiling
        const s = x * 4.2;
        y = Math.tanh(s + 0.25 * Math.sin(s * 1.8));
      } else if (key === 'acid') {
        // Punchy diode-ladder clip
        const s = x * 3.6;
        y = (2 / Math.PI) * Math.atan(s * 1.4);
      } else if (key === 'tube') {
        // Warm triode tube overdrive
        const s = x * 2.8 + 0.14 * x * x;
        y = Math.tanh(s);
      } else {
        // Clean warm soft clip
        y = Math.tanh(x * 2.0) / Math.tanh(2.0);
      }
      curve[i] = clamp(y, -1, 1);
    }
    SHAPER_CURVES[key] = curve;
    return curve;
  }

  function buildNoiseBuffer(c) {
    if (!c || typeof c.createBuffer !== 'function') return null;
    const sr = Number(c.sampleRate) || 48000;
    const len = Math.max(1024, Math.min(sr * 2, Math.floor(sr * 1.5)));
    try {
      const buf = c.createBuffer(1, len, sr);
      const data = buf && typeof buf.getChannelData === 'function' ? buf.getChannelData(0) : null;
      if (data) {
        let seed = 0x31415927;
        for (let i = 0; i < len; i++) {
          seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
          data[i] = (seed / 2147483648) - 1.0;
        }
      }
      return buf;
    } catch (_) {
      return null;
    }
  }

  function buildShimmerImpulseBuffer(c) {
    if (!c || typeof c.createBuffer !== 'function') return null;
    const sr = Number(c.sampleRate) || 48000;
    const durSec = 2.6;
    const len = Math.max(1024, Math.min(sr * 3, Math.floor(sr * durSec)));
    try {
      const buf = c.createBuffer(2, len, sr);
      const chL = buf && typeof buf.getChannelData === 'function' ? buf.getChannelData(0) : null;
      const chR = buf && typeof buf.getChannelData === 'function' ? buf.getChannelData(1) : null;
      if (chL && chR) {
        let seedL = 0x9e3779b9;
        let seedR = 0x85ebca6b;
        let lpL = 0;
        let lpR = 0;
        for (let i = 0; i < len; i++) {
          const t = i / len;
          const env = Math.pow(1 - t, 2.75) * (1 - Math.exp(-i / Math.max(1, sr * 0.008)));
          seedL = (Math.imul(seedL, 1664525) + 1013904223) >>> 0;
          seedR = (Math.imul(seedR, 1664525) + 1013904223) >>> 0;
          const nL = (seedL / 2147483648) - 1.0;
          const nR = (seedR / 2147483648) - 1.0;
          // Progressive high-frequency damping across the velvet tail
          const damp = 0.22 + 0.68 * (1 - t);
          lpL = lpL + damp * (nL - lpL);
          lpR = lpR + damp * (nR - lpR);
          chL[i] = lpL * env * 0.65;
          chR[i] = lpR * env * 0.65;
        }
      }
      return buf;
    } catch (_) {
      return null;
    }
  }

  /* ── Core MPE Synth & Scale Engine Factory ── */
  function createMpeSynthEngine() {
    const listeners = new Map();
    const midiNoteListeners = new Set();

    // Scale state
    const scaleState = {
      root: 'C',
      scale: 'minor',
      inKey: true,
      octave: 3,
    };

    // Active patch & 24 live parameters
    let activePatch = PATCHES[0]; // sub_808_glide
    const params = Object.assign({}, activePatch.defaults);
    let forwardToDawTrack = false;
    let lastMidiNote = null;
    let disposed = false;

    // Polyphonic voice storage
    const activeVoices = new Map();   // voiceId -> voice
    const releasingVoices = new Set(); // voices currently in release tail

    // WebAudio graph references
    let ctx = null;
    let ownAudioCtx = null;
    let destinationNode = null;
    let graph = null;
    let cachedNoiseBuffer = null;
    let cachedImpulseBuffer = null;

    /* ── Event Bus ── */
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
      if (!set || !set.size) return;
      set.forEach((fn) => {
        try { fn(payload); } catch (_) {}
      });
    }

    function onMidiNote(cb) {
      if (typeof cb !== 'function') return () => {};
      midiNoteListeners.add(cb);
      return () => { midiNoteListeners.delete(cb); };
    }

    let lastVirtualRouteTrackId = null;
    /* Notes the native engine is holding for this instrument: `${channel}:${note}` -> { note, ch, count }.
       Each one gets exactly one note-off, whatever happens to its voice, the target track or the bridge. */
    const forwardedHeld = new Map();

    function engineNoteBridge() {
      const mcp = HX.mcp;
      if (!mcp || !mcp.connected || typeof mcp.call !== 'function') return null;
      const hasTool = (name) => !!(typeof mcp.has === 'function' ? mcp.has(name) : (Array.isArray(mcp.tools) ? mcp.tools.includes(name) : true));
      return hasTool('midi_virtual_note') ? { mcp, hasTool } : null;
    }

    function callEngineQuiet(mcp, tool, args) {
      try {
        const p = mcp.call(tool, args, { quiet: true });
        if (p && typeof p.catch === 'function') p.catch(() => {});
      } catch (_) {}
    }

    /* Send a note-off for every note the engine is still holding (route change, bridge off, panic) */
    function flushForwardedNotes() {
      if (!forwardedHeld.size) return 0;
      const held = Array.from(forwardedHeld.values());
      forwardedHeld.clear();
      const bridge = engineNoteBridge();
      if (!bridge) return 0;
      for (let i = 0; i < held.length; i++) {
        callEngineQuiet(bridge.mcp, 'midi_virtual_note', { note: held[i].note, velocity: 0, on: false, channel: held[i].ch });
      }
      return held.length;
    }

    function resolveForwardTrack() {
      const session = HX.S && HX.S.session;
      const tracks = session && Array.isArray(session.tracks) ? session.tracks : [];
      let targetTrack = null;
      const selId = HX.S && ((HX.S.ui && HX.S.ui.trackId) || HX.S.selectedTrackId || HX.S.selectedTrack);
      if (selId != null) {
        targetTrack = tracks.find((tr) => tr && tr.id === selId && tr.kind === 'midi' && !tr.isMaster && !tr.isReturn) || null;
      }
      if (!targetTrack) {
        targetTrack = tracks.find((tr) => tr && tr.kind === 'midi' && !tr.isMaster && !tr.isReturn && (tr.arm || tr.armed)) || null;
      }
      if (!targetTrack) {
        targetTrack = tracks.find((tr) => tr && tr.kind === 'midi' && !tr.isMaster && !tr.isReturn) || null;
      }
      return targetTrack;
    }

    function dispatchMidiForward(evt) {
      if (midiNoteListeners.size) {
        midiNoteListeners.forEach((cb) => {
          try { cb(evt); } catch (_) {}
        });
      }
      if (!forwardToDawTrack) return;
      if (evt.type !== 'noteOn' && evt.type !== 'noteOff') return;
      try {
        const noteNum = Math.max(0, Math.min(127, Math.round(Number(evt.midiNote) || 0)));
        const ch = (evt.channel != null && isFinite(evt.channel))
          ? Math.max(1, Math.min(16, Math.round(evt.channel) >= 1 ? Math.round(evt.channel) : Math.round(evt.channel) + 1))
          : 1;
        const heldKey = ch + ':' + noteNum;

        /* Bridge directly to the native DAW engine via midi_virtual_note (+ midi_virtual_route) so playing MPE Synth drives & records live engine MIDI tracks */
        const bridge = engineNoteBridge();

        if (evt.type === 'noteOff') {
          /* A note-off goes where its note-on went: never re-resolve or re-route the track here,
             and keep the note sounding while another voice still holds the same pitch. */
          const held = forwardedHeld.get(heldKey);
          if (held && held.count > 1) {
            held.count -= 1;
            return;
          }
          forwardedHeld.delete(heldKey);
          if (bridge) {
            callEngineQuiet(bridge.mcp, 'midi_virtual_note', { note: noteNum, velocity: 0, on: false, channel: ch });
          }
          return;
        }

        if (!bridge) return;
        const targetTrack = resolveForwardTrack();
        if (!targetTrack) return;
        const tid = String(targetTrack.id);
        if (lastVirtualRouteTrackId !== tid && bridge.hasTool('midi_virtual_route')) {
          /* Release what the previous track is holding before the route moves away from it */
          flushForwardedNotes();
          lastVirtualRouteTrackId = tid;
          callEngineQuiet(bridge.mcp, 'midi_virtual_route', { track_id: tid });
        }
        const velOn = Math.max(1, Math.min(127, Math.round(clamp(evt.velocity != null ? evt.velocity : 0.8, 0, 1) * 127)));
        const already = forwardedHeld.get(heldKey);
        if (already) already.count += 1;
        else forwardedHeld.set(heldKey, { note: noteNum, ch, count: 1 });
        callEngineQuiet(bridge.mcp, 'midi_virtual_note', { note: noteNum, velocity: velOn, on: true, channel: ch });
      } catch (_) {}
    }

    /* A voice that is replaced or stolen never sees its own noteOff(): release its engine note now */
    function forwardVoiceGone(voice) {
      if (!voice) return;
      dispatchMidiForward({
        type: 'noteOff',
        voiceId: voice.id,
        midiNote: voice.midiNote,
        noteName: voice.noteName,
        patchId: voice.patch ? voice.patch.id : null,
        timestamp: nowMs(),
      });
    }

    async function loadNativeEngineOnTrack(trackId) {
      const session = HX.S && HX.S.session;
      const tracks = session && Array.isArray(session.tracks) ? session.tracks : [];
      let t = trackId ? tracks.find((tr) => tr && tr.id === trackId) : (HX.track && HX.S && HX.S.ui && HX.track(HX.S.ui.trackId));
      if (!t || t.kind !== 'midi' || t.isMaster || t.isReturn) {
        t = tracks.find((tr) => tr && tr.kind === 'midi' && !tr.isMaster && !tr.isReturn) || null;
      }
      if (!t && typeof HX.addTrack === 'function') {
        await Promise.resolve(HX.addTrack('midi')).catch(() => {});
        const updated = (HX.S && HX.S.session && HX.S.session.tracks) || [];
        t = updated.slice().reverse().find((tr) => tr && tr.kind === 'midi') || null;
      }
      if (!t) {
        if (HX.toast) HX.toast('Add or select a MIDI track first to load native hx-synth');
        return false;
      }
      const pluginDesc = { name: 'hx-synth', pluginId: 'hx-synth', uniqueId: 'hx-synth', type: 'CLAP', format: 'CLAP', isInstrument: true };
      if (typeof HX.insertPlugin === 'function') {
        await HX.insertPlugin(t, pluginDesc);
      } else if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
        await HX.mcp.call('plugin_add', { id: t.id, pluginId: 'hx-synth', uniqueId: 'hx-synth', type: 'CLAP' });
      }
      forwardToDawTrack = true;
      emit('state', getState());
      if (HX.toast) HX.toast('Loaded Native Engine hx-synth on ' + t.name + ' & enabled live MIDI bridge');
      return true;
    }

    function getAudioMode() {
      const connected = !!(HX.mcp && HX.mcp.connected);
      return {
        mode: connected && forwardToDawTrack ? 'engine-bridged' : 'webaudio',
        label: connected && forwardToDawTrack ? 'Native Engine Bridged (MIDI)' : 'WebAudio Preview',
        engineConnected: connected,
        forwardToDawTrack: !!forwardToDawTrack,
      };
    }

    /* ── Scale & Push 3 Isomorphic 4ths Pad Grid Engine ── */
    function getScaleConfig() {
      const sc = SCALES[scaleState.scale] || SCALES.minor;
      const rootIndex = ROOTS.indexOf(scaleState.root);
      return {
        root: scaleState.root,
        rootIndex: rootIndex >= 0 ? rootIndex : 0,
        scale: sc.id,
        scaleName: sc.name,
        intervals: sc.intervals.slice(),
        inKey: !!scaleState.inKey,
        octave: scaleState.octave,
      };
    }

    function setScaleConfig(cfg) {
      if (!cfg || typeof cfg !== 'object') return getScaleConfig();
      let changed = false;

      if (cfg.root != null) {
        const normRoot = normalizeRoot(cfg.root);
        if (normRoot && normRoot !== scaleState.root) {
          scaleState.root = normRoot;
          changed = true;
        }
      }
      if (cfg.scale != null) {
        const normScale = normalizeScaleId(cfg.scale);
        if (normScale && normScale !== scaleState.scale) {
          scaleState.scale = normScale;
          changed = true;
        }
      }
      if (cfg.inKey != null) {
        const nextInKey = Boolean(cfg.inKey);
        if (nextInKey !== scaleState.inKey) {
          scaleState.inKey = nextInKey;
          changed = true;
        }
      }
      if (cfg.octave != null && Number.isFinite(Number(cfg.octave))) {
        const nextOct = Math.round(clamp(cfg.octave, 0, 7));
        if (nextOct !== scaleState.octave) {
          scaleState.octave = nextOct;
          changed = true;
        }
      }

      const snap = getScaleConfig();
      if (changed) {
        emit('scale', snap);
        emit('state', getState());
      }
      return snap;
    }

    function noteForPad(row, col, totalRows) {
      const r = Math.max(0, Math.floor(Number(row) || 0));
      const c = Math.max(0, Math.floor(Number(col) || 0));
      const rowsBound = totalRows != null ? Math.max(1, Math.floor(Number(totalRows) || 8)) : 8;
      const clampedRow = Math.min(r, rowsBound - 1);

      const sc = SCALES[scaleState.scale] || SCALES.minor;
      const intervals = sc.intervals;
      const scaleLen = intervals.length;
      const rootIndex = Math.max(0, ROOTS.indexOf(scaleState.root));
      const baseMidi = (scaleState.octave + 1) * 12 + rootIndex;

      let rawMidi;
      if (scaleState.inKey && sc.id !== 'chromatic') {
        // Ableton Push 3 In-Key 4ths layout: +3 scale degrees per row, +1 per col
        const step = clampedRow * 3 + c;
        const octShift = Math.floor(step / scaleLen);
        const degInScale = ((step % scaleLen) + scaleLen) % scaleLen;
        rawMidi = baseMidi + octShift * 12 + intervals[degInScale];
      } else {
        // Ableton Push 3 Chromatic 4ths layout: +5 semitones per row, +1 per col
        rawMidi = baseMidi + clampedRow * 5 + c;
      }

      const midiNote = Math.round(clamp(rawMidi, 0, 127));
      const pitchClass = ((midiNote % 12) + 12) % 12;
      const relPc = (((pitchClass - rootIndex) % 12) + 12) % 12;
      const degIdx = intervals.indexOf(relPc);
      const inScale = degIdx !== -1;
      const isRoot = relPc === 0;
      const degree = inScale ? degIdx : -1;

      const cat = CATEGORY_MAP[activePatch.category] || CATEGORIES[0];
      let color;
      let rgb;
      if (isRoot) {
        color = cat.color;
        rgb = cat.rgb.slice();
      } else if (inScale) {
        color = '#e2e8f8';
        rgb = [226, 232, 248];
      } else {
        color = '#1e2433';
        rgb = [30, 36, 51];
      }

      return {
        row: clampedRow,
        col: c,
        midiNote,
        noteName: midiToNoteName(midiNote),
        pitchClass,
        isRoot,
        inScale,
        degree,
        color,
        rgb,
      };
    }

    function getPadGrid(rows, cols) {
      const numRows = Math.max(1, Math.min(16, Math.floor(Number(rows != null ? rows : 8) || 8)));
      const numCols = Math.max(1, Math.min(16, Math.floor(Number(cols != null ? cols : 8) || 8)));
      const grid = [];
      for (let r = 0; r < numRows; r++) {
        for (let c = 0; c < numCols; c++) {
          grid.push(noteForPad(r, c, numRows));
        }
      }
      return grid;
    }

    /* ── WebAudio Master FX Bus Graph ── */
    function getTempoBpm() {
      if (HX.S && HX.S.session && Number(HX.S.session.tempo) >= 40) {
        return clamp(HX.S.session.tempo, 40, 240);
      }
      return 120;
    }

    function teardownMasterGraph() {
      if (!graph) return;
      safeStop(graph.chorusLfo);
      const nodes = graph.allNodes || [];
      for (let i = 0; i < nodes.length; i++) {
        safeDisconnect(nodes[i]);
      }
      graph = null;
    }

    function createOptionalStereoPanner(c) {
      if (typeof c.createStereoPanner === 'function') {
        try { return c.createStereoPanner(); } catch (_) {}
      }
      return null;
    }

    function createOptionalWaveShaper(c, curve) {
      if (typeof c.createWaveShaper === 'function') {
        try {
          const ws = c.createWaveShaper();
          ws.curve = curve;
          try { ws.oversample = '2x'; } catch (_) {}
          return ws;
        } catch (_) {}
      }
      return null;
    }

    function buildMasterGraph(c, dest) {
      teardownMasterGraph();
      const allNodes = [];
      const track = (n) => {
        if (n) allNodes.push(n);
        return n;
      };

      const voiceSum = track(c.createGain());
      voiceSum.gain.value = 1.0;

      // 1. Master Saturation / Warmth parallel stage
      const dryDriveGain = track(c.createGain());
      const wetDriveGain = track(c.createGain());
      const drivePreGain = track(c.createGain());
      const driveShaper = track(createOptionalWaveShaper(c, getSaturationCurve(activePatch.recipe.driveCurve)));
      const postDrive = track(c.createGain());

      voiceSum.connect(dryDriveGain);
      dryDriveGain.connect(postDrive);

      voiceSum.connect(drivePreGain);
      if (driveShaper) {
        drivePreGain.connect(driveShaper);
        driveShaper.connect(wetDriveGain);
      } else {
        drivePreGain.connect(wetDriveGain);
      }
      wetDriveGain.connect(postDrive);

      // 2. Lush Stereo BBD Chorus Stage
      const dryChorusGain = track(c.createGain());
      dryChorusGain.gain.value = 1.0;
      const chorusWetGain = track(c.createGain());
      const chorusSum = track(c.createGain());

      postDrive.connect(dryChorusGain);
      dryChorusGain.connect(chorusSum);

      let chorusLfo = null;
      let chorusDepthL = null;
      let chorusDepthR = null;
      let chorusPanL = null;
      let chorusPanR = null;

      if (typeof c.createDelay === 'function' && typeof c.createOscillator === 'function') {
        const chorusDelayL = track(c.createDelay(0.1));
        const chorusDelayR = track(c.createDelay(0.1));
        chorusDelayL.delayTime.value = 0.016;
        chorusDelayR.delayTime.value = 0.023;

        chorusLfo = track(c.createOscillator());
        chorusLfo.type = 'sine';
        chorusLfo.frequency.value = 0.62;

        chorusDepthL = track(c.createGain());
        chorusDepthR = track(c.createGain());
        chorusDepthL.gain.value = 0.0028;
        chorusDepthR.gain.value = -0.0028;

        chorusLfo.connect(chorusDepthL);
        chorusLfo.connect(chorusDepthR);
        chorusDepthL.connect(chorusDelayL.delayTime);
        chorusDepthR.connect(chorusDelayR.delayTime);
        try { chorusLfo.start(); } catch (_) {}

        postDrive.connect(chorusDelayL);
        postDrive.connect(chorusDelayR);

        chorusPanL = track(createOptionalStereoPanner(c));
        chorusPanR = track(createOptionalStereoPanner(c));
        if (chorusPanL && chorusPanR) {
          chorusPanL.pan.value = -0.75;
          chorusPanR.pan.value = 0.75;
          chorusDelayL.connect(chorusPanL);
          chorusDelayR.connect(chorusPanR);
          chorusPanL.connect(chorusWetGain);
          chorusPanR.connect(chorusWetGain);
        } else {
          chorusDelayL.connect(chorusWetGain);
          chorusDelayR.connect(chorusWetGain);
        }
        chorusWetGain.connect(chorusSum);
      }

      // 3. Stereo Shimmer Ping-Pong Delay Send
      const fxSum = track(c.createGain());
      chorusSum.connect(fxSum);

      const delaySendGain = track(c.createGain());
      const delayFeedbackGain = track(c.createGain());
      let delayL = null;
      let delayR = null;
      let delayTone = null;
      let delayPanL = null;
      let delayPanR = null;

      if (typeof c.createDelay === 'function') {
        const beatSec = 60 / getTempoBpm();
        delayL = track(c.createDelay(2.0));
        delayR = track(c.createDelay(2.0));
        delayL.delayTime.value = clamp(beatSec * 0.75, 0.12, 1.2);
        delayR.delayTime.value = clamp(beatSec * 1.0, 0.16, 1.5);

        delayTone = typeof c.createBiquadFilter === 'function' ? track(c.createBiquadFilter()) : null;
        if (delayTone) {
          delayTone.type = 'lowpass';
          delayTone.frequency.value = 5400;
        }

        chorusSum.connect(delaySendGain);
        delaySendGain.connect(delayL);
        if (delayTone) {
          delayL.connect(delayTone);
          delayTone.connect(delayR);
        } else {
          delayL.connect(delayR);
        }
        delayR.connect(delayFeedbackGain);
        delayFeedbackGain.connect(delayL);

        delayPanL = track(createOptionalStereoPanner(c));
        delayPanR = track(createOptionalStereoPanner(c));
        if (delayPanL && delayPanR) {
          delayPanL.pan.value = -0.68;
          delayPanR.pan.value = 0.68;
          delayL.connect(delayPanL);
          delayR.connect(delayPanR);
          delayPanL.connect(fxSum);
          delayPanR.connect(fxSum);
        } else {
          delayL.connect(fxSum);
          delayR.connect(fxSum);
        }
      }

      // 4. Algorithmic Stereo Impulse Reverb + Hypno Shimmer Send
      const reverbSendGain = track(c.createGain());
      const reverbReturnGain = track(c.createGain());
      const shimmerAirFilter = typeof c.createBiquadFilter === 'function' ? track(c.createBiquadFilter()) : null;
      let reverbNode = null;

      if (typeof c.createConvolver === 'function') {
        try {
          reverbNode = track(c.createConvolver());
          if (!cachedImpulseBuffer) cachedImpulseBuffer = buildShimmerImpulseBuffer(c);
          if (cachedImpulseBuffer) reverbNode.buffer = cachedImpulseBuffer;
        } catch (_) {
          reverbNode = null;
        }
      }
      if (!reverbNode && typeof c.createDelay === 'function') {
        reverbNode = track(c.createDelay(0.5));
        reverbNode.delayTime.value = 0.068;
      }

      if (reverbNode) {
        chorusSum.connect(reverbSendGain);
        if (delayR) delayR.connect(reverbSendGain); // shimmer delay feeds into reverb tail
        reverbSendGain.connect(reverbNode);
        if (shimmerAirFilter) {
          shimmerAirFilter.type = 'highshelf';
          shimmerAirFilter.frequency.value = 3400;
          shimmerAirFilter.gain.value = 2.0;
          reverbNode.connect(shimmerAirFilter);
          shimmerAirFilter.connect(reverbReturnGain);
        } else {
          reverbNode.connect(reverbReturnGain);
        }
        reverbReturnGain.connect(fxSum);
      }

      // 5. Master Air Shelf + Level + Limiter + Output
      const airShelf = typeof c.createBiquadFilter === 'function' ? track(c.createBiquadFilter()) : null;
      const masterLevelGain = track(c.createGain());
      const masterOut = track(c.createGain());
      masterOut.gain.value = 0.92;

      let prev = fxSum;
      if (airShelf) {
        airShelf.type = 'highshelf';
        airShelf.frequency.value = 6500;
        airShelf.gain.value = 0;
        prev.connect(airShelf);
        prev = airShelf;
      }
      prev.connect(masterLevelGain);

      // Zero-latency smooth waveshaper limiter (replaces DynamicsCompressorNode which adds 6ms lookahead latency!)
      let limiter = null;
      if (typeof c.createWaveShaper === 'function') {
        try {
          limiter = track(c.createWaveShaper());
          const nLim = 2048;
          const limCurve = new Float32Array(nLim);
          for (let i = 0; i < nLim; i++) {
            const x = (i * 2) / (nLim - 1) - 1;
            const ax = x < 0 ? -x : x;
            limCurve[i] = ax <= 0.86 ? x : (x < 0 ? -1 : 1) * (0.86 + 0.13 * Math.tanh((ax - 0.86) / 0.13));
          }
          limiter.curve = limCurve;
          limiter.oversample = 'none';
          masterLevelGain.connect(limiter);
          limiter.connect(masterOut);
        } catch (_) {
          masterLevelGain.connect(masterOut);
        }
      } else {
        masterLevelGain.connect(masterOut);
      }

      const finalDest = dest || c.destination;
      if (finalDest) {
        masterOut.connect(finalDest);
      }

      graph = {
        ctx: c,
        allNodes,
        voiceSum,
        dryDriveGain,
        wetDriveGain,
        drivePreGain,
        driveShaper,
        chorusWetGain,
        chorusLfo,
        chorusDepthL,
        chorusDepthR,
        chorusPanL,
        chorusPanR,
        delaySendGain,
        delayFeedbackGain,
        delayL,
        delayR,
        delayTone,
        delayPanL,
        delayPanR,
        reverbSendGain,
        reverbReturnGain,
        shimmerAirFilter,
        airShelf,
        masterLevelGain,
        masterOut,
      };

      syncMasterFxParams();
      return graph;
    }

    function syncMasterFxParams() {
      if (!graph || !ctx) return;
      const t = Number(ctx.currentTime) || 0;
      const drive = clamp(params.drive, 0, 1);
      const chorus = clamp(params.chorus, 0, 1);
      const delayMix = clamp(params.delay_mix, 0, 1);
      const reverbMix = clamp(params.reverb_mix, 0, 1);
      const width = clamp(params.stereo_width, 0, 1);
      const shimmer = clamp(params.hypno_shimmer, 0, 1);
      const level = clamp(params.level, 0, 1);

      if (graph.driveShaper) {
        /* Only swap the curve when the patch asks for a different one: re-assigning it on every
           knob tick is wasted work, and a curve that is already set has to be cleared first. */
        const curveKey = activePatch.recipe.driveCurve || 'warm';
        if (graph.driveCurveKey !== curveKey) {
          try { graph.driveShaper.curve = null; } catch (_) {}
          try {
            graph.driveShaper.curve = getSaturationCurve(curveKey);
            graph.driveCurveKey = curveKey;
          } catch (_) {}
        }
      }
      safeSetTarget(graph.dryDriveGain.gain, 1.0 - drive * 0.52, t, 0.02);
      safeSetTarget(graph.drivePreGain.gain, 1.0 + drive * 3.4, t, 0.02);
      safeSetTarget(graph.wetDriveGain.gain, drive * 0.64, t, 0.02);

      safeSetTarget(graph.chorusWetGain.gain, chorus * 0.58, t, 0.025);
      if (graph.chorusDepthL && graph.chorusDepthR) {
        const modDepth = 0.0012 + chorus * 0.0038;
        safeSetTarget(graph.chorusDepthL.gain, modDepth, t, 0.03);
        safeSetTarget(graph.chorusDepthR.gain, -modDepth, t, 0.03);
      }
      if (graph.chorusPanL && graph.chorusPanR) {
        safeSetTarget(graph.chorusPanL.pan, -width * 0.92, t, 0.025);
        safeSetTarget(graph.chorusPanR.pan, width * 0.92, t, 0.025);
      }

      safeSetTarget(graph.delaySendGain.gain, delayMix * 0.62, t, 0.025);
      safeSetTarget(graph.delayFeedbackGain.gain, clamp(0.28 + delayMix * 0.34 + shimmer * 0.16, 0.1, 0.78), t, 0.03);
      if (graph.delayTone) {
        safeSetTarget(graph.delayTone.frequency, 3200 + shimmer * 6800, t, 0.03);
      }
      if (graph.delayPanL && graph.delayPanR) {
        safeSetTarget(graph.delayPanL.pan, -width * 0.85, t, 0.025);
        safeSetTarget(graph.delayPanR.pan, width * 0.85, t, 0.025);
      }

      safeSetTarget(graph.reverbSendGain.gain, clamp(reverbMix * 0.72 + shimmer * 0.24, 0, 1.0), t, 0.03);
      safeSetTarget(graph.reverbReturnGain.gain, clamp(0.45 + reverbMix * 0.55 + shimmer * 0.22, 0, 1.1), t, 0.03);
      if (graph.shimmerAirFilter) {
        safeSetTarget(graph.shimmerAirFilter.gain, -1.5 + shimmer * 11.5, t, 0.03);
      }

      if (graph.airShelf) {
        const airDb = (activePatch.recipe.airShelfDb || 0) + shimmer * 4.5;
        safeSetTarget(graph.airShelf.gain, airDb, t, 0.03);
      }

      safeSetTarget(graph.masterLevelGain.gain, level * 1.08, t, 0.015);
    }

    /* Safari parks a context as "interrupted" (a call, the lid, another app taking the output), not
       "suspended", and resume() answers with a promise whose rejection a try/catch never sees. */
    function wakeAudioContext(c) {
      if (!c || typeof c.resume !== 'function') return;
      if (typeof c.state !== 'string' || c.state === 'running' || c.state === 'closed') return;
      try {
        const p = c.resume();
        if (p && typeof p.catch === 'function') p.catch(() => {});
      } catch (_) {}
    }

    function closeContextQuietly(c) {
      if (!c || typeof c.close !== 'function' || c.state === 'closed') return;
      try {
        const p = c.close();
        if (p && typeof p.catch === 'function') p.catch(() => {});
      } catch (_) {}
    }

    function ensureAudioContext() {
      if (disposed) return null;
      if (ctx && ctx.state === 'closed') {
        /* A closed context never plays again: let go of it and build a fresh one below */
        teardownMasterGraph();
        if (ownAudioCtx === ctx) ownAudioCtx = null;
        ctx = null;
        destinationNode = null;
        cachedNoiseBuffer = null;
        cachedImpulseBuffer = null;
      }
      if (ctx) {
        wakeAudioContext(ctx);
        if (!graph) {
          buildMasterGraph(ctx, destinationNode || ctx.destination);
        }
        return ctx;
      }
      const AC = root.AudioContext || root.webkitAudioContext;
      if (typeof AC !== 'function') return null;
      try {
        try { ownAudioCtx = new AC({ latencyHint: 'interactive' }); } catch (_) { ownAudioCtx = new AC(); }
        ctx = ownAudioCtx;
        destinationNode = ctx.destination;
        cachedNoiseBuffer = buildNoiseBuffer(ctx);
        cachedImpulseBuffer = buildShimmerImpulseBuffer(ctx);
        buildMasterGraph(ctx, destinationNode);
        return ctx;
      } catch (_) {
        return null;
      }
    }

    function connectDestination(audioCtx, destNode) {
      if (disposed) return { connected: false, audioCtx: null, destination: null };
      if (!audioCtx || typeof audioCtx.createGain !== 'function') {
        return { connected: false, audioCtx: ctx, destination: destinationNode };
      }

      const targetDest = destNode || audioCtx.destination || null;
      if (ctx === audioCtx && graph) {
        if (destinationNode !== targetDest) {
          safeDisconnect(graph.masterOut);
          if (targetDest) {
            /* a node from another context throws here; stay disconnected instead of breaking the caller */
            try { graph.masterOut.connect(targetDest); } catch (_) {}
          }
          destinationNode = targetDest;
        }
        return { connected: true, audioCtx: ctx, destination: destinationNode };
      }

      // Switching to a new AudioContext (e.g. HX.looperAudio's shared AudioContext)
      panic();
      teardownMasterGraph();
      if (ownAudioCtx && ownAudioCtx !== audioCtx && typeof ownAudioCtx.close === 'function') {
        closeContextQuietly(ownAudioCtx);
        ownAudioCtx = null;
      }

      ctx = audioCtx;
      destinationNode = targetDest;
      cachedNoiseBuffer = buildNoiseBuffer(ctx);
      cachedImpulseBuffer = buildShimmerImpulseBuffer(ctx);
      buildMasterGraph(ctx, destinationNode);

      emit('destination', { connected: true, sampleRate: ctx.sampleRate || 48000 });
      return { connected: true, audioCtx: ctx, destination: destinationNode };
    }

    /* ── Per-Voice Live 3D MPE Modulation Calculator ── */
    function applyVoiceModulation(voice, immediate) {
      if (!voice || !voice.ctx || voice.disposed) return;
      const c = voice.ctx;
      const t = Number(c.currentTime) || 0;
      const tc = immediate ? 0.004 : 0.018;
      const rec = voice.patch.recipe;

      const isMpePatch = voice.patch && voice.patch.mpe !== false;
      const x = isMpePatch ? clamp(voice.mpe.x, -1, 1) : 0;
      const y = isMpePatch ? clamp(voice.mpe.y, 0, 1) * clamp(params.mpe_y_depth, 0, 1) : 0;
      const z = isMpePatch ? clamp(voice.mpe.z, 0, 1) * clamp(params.mpe_z_depth, 0, 1) : 0;

      // 1. Pitch Bend (X axis -> +-mpe_pitch_range semitones) + Unison Detune Spread (Y-reactive on supersaw)
      const bendCents = x * clamp(params.mpe_pitch_range, 1, 48) * 100;
      const detuneScale = clamp(params.detune + y * (rec.yDetune || 0), 0, 1.5);
      const spreadCents = (rec.unisonSpreadCents || 24) * detuneScale;

      for (let i = 0; i < voice.mainOscs.length; i++) {
        const entry = voice.mainOscs[i];
        const targetDetune = bendCents + entry.spreadFactor * spreadCents;
        safeSetTarget(entry.osc.detune, targetDetune, t, tc);
      }
      if (voice.osc2) {
        safeSetTarget(voice.osc2.detune, bendCents + (rec.osc2Semitones || 0) * 100 + spreadCents * 0.25, t, tc);
      }
      if (voice.subOsc) {
        safeSetTarget(voice.subOsc.detune, bendCents, t, tc);
      }
      if (voice.shimmerOsc) {
        safeSetTarget(voice.shimmerOsc.detune, bendCents + (rec.shimmerSemitones || 12) * 100, t, tc);
      }
      if (voice.fmOsc) {
        safeSetTarget(voice.fmOsc.detune, bendCents, t, tc);
      }
      if (voice.fmOsc2) {
        safeSetTarget(voice.fmOsc2.detune, bendCents, t, tc);
      }

      // 2. Primary Filter Cutoff & Resonance (base cutoff + keytrack + MPE Y + MPE Z)
      const keyTrackMult = Math.pow(2, ((voice.midiNote - 60) / 12) * (rec.filterKeyTrack || 0.35));
      const baseCut = clamp(params.cutoff * keyTrackMult, 40, 18000);
      const modOct = y * (rec.yCutoffOct || 0) + z * (rec.zCutoffOct || 0);
      const targetCut = clamp(baseCut * Math.pow(2, modOct), 40, 18500);
      const resoNorm = clamp(params.resonance + y * (rec.yReso || 0) + z * (rec.zReso || 0), 0, 0.98);
      const targetQ = 0.55 + Math.pow(resoNorm, 1.55) * (rec.filterSlope === 24 ? 11.5 : 16.5);

      if (voice.filter1) {
        if (!immediate) {
          safeSetTarget(voice.filter1.frequency, targetCut, t, tc);
        }
        safeSetTarget(voice.filter1.Q, targetQ, t, tc);
      }
      if (voice.filter2 && rec.filterSlope === 24) {
        if (!immediate) {
          safeSetTarget(voice.filter2.frequency, targetCut, t, tc);
        }
        safeSetTarget(voice.filter2.Q, 0.55 + Math.pow(resoNorm, 1.5) * 6.5, t, tc);
      }

      // 3. Secondary Moving Filter (Reese Notch / Hypno Comb)
      if (voice.secondaryFilter && !rec.secondaryFreqHz) {
        const secBase = clamp(baseCut * (rec.secondaryFreqRatio || 1.0), 80, 14000);
        const secFreq = clamp(secBase * Math.pow(2, y * (rec.ySecondaryOct || 0) + z * 0.6), 80, 15000);
        safeSetTarget(voice.secondaryFilter.frequency, secFreq, t, tc);
      }

      // 4. Dual Vocal Formant Morph (A -> E -> I -> O via Y)
      if (voice.formant1 && voice.formant2 && rec.formantMorph) {
        const morphY = clamp(voice.mpe.y * clamp(params.mpe_y_depth, 0, 1), 0, 1);
        const f = interpolateFormants(morphY);
        safeSetTarget(voice.formant1.frequency, f.f1, t, tc);
        safeSetTarget(voice.formant2.frequency, f.f2, t, tc);
      }

      // 5. FM Index Modulation (Y / Z) — preserve onset attack-decay ramp when immediate=true
      if (!immediate) {
        if (voice.fmDepthGain) {
          const fmBase = clamp(params.fm_amount + y * (rec.yFm || 0) + z * (rec.zFm || 0), 0, 1.6);
          const fmHz = voice.baseHz * fmBase * 2.8 * (rec.fmSustainRatio || 0.25);
          safeSetTarget(voice.fmDepthGain.gain, Math.max(0, fmHz), t, tc);
        }
        if (voice.fmDepthGain2) {
          const fmBase = clamp(params.fm_amount + y * (rec.yFm || 0) + z * (rec.zFm || 0), 0, 1.6);
          safeSetTarget(voice.fmDepthGain2.gain, Math.max(0, voice.baseHz * fmBase * 1.4 * (rec.fmSustainRatio || 0.2)), t, tc);
        }
      }

      // 6. Harmonic Osc2, Sub Boost & Shimmer Halo (Z & Y)
      if (voice.osc2Gain) {
        const o2Base = (rec.osc2Mix || 0) + z * (rec.zHarmonic || 0) * 0.45;
        safeSetTarget(voice.osc2Gain.gain, clamp(o2Base, 0, 0.9), t, tc);
      }
      if (voice.subGain) {
        const subLvl = clamp(params.sub_level * (1 + z * (rec.zSubBoost || 0)), 0, 1.2) * 0.55;
        safeSetTarget(voice.subGain.gain, subLvl, t, tc);
      }
      if (voice.shimmerGain) {
        const shimLvl = clamp(
          (rec.shimmerBaseMix || 0) * (0.4 + params.hypno_shimmer * 0.9) +
          y * (rec.yShimmer || 0) * 0.35 +
          z * (rec.zShimmer || 0) * 0.58,
          0,
          0.95
        ) * 0.42;
        safeSetTarget(voice.shimmerGain.gain, shimLvl, t, 0.03);
      }

      // 7. Noise / Bow / Rosin / Breath Layer
      if (voice.noiseGain && !rec.noiseBurst) {
        const airLvl = clamp(params.noise_air + y * (rec.yAir || 0) * 0.5 + z * (rec.zAir || 0) * 0.55, 0, 1) * 0.34;
        safeSetTarget(voice.noiseGain.gain, airLvl, t, tc);
      }

      // 8. Vibrato & Tape Drift LFOs
      if (voice.vibLfo) {
        safeSetTarget(voice.vibLfo.frequency, clamp(params.vibrato_rate, 0.2, 12), t, 0.03);
      }
      if (voice.vibDepthGain) {
        const vibNorm = clamp(params.vibrato_depth * 0.45 + z * (rec.zVibrato || 0.25), 0, 1.2);
        safeSetTarget(voice.vibDepthGain.gain, vibNorm * 58, t, 0.025);
      }
      if (voice.driftDepthGain) {
        const driftCents = (rec.driftDepth || 0) * (1 + z * (rec.zDrift || 0) * 2.2);
        safeSetTarget(voice.driftDepthGain.gain, driftCents, t, 0.04);
      }

      // 9. Stereo Tremolo / Hypno Pulse Depth (Z deepens Rhodes tremolo & Hypno Drone pulse)
      if (voice.tremDepthGain) {
        const baseDepth = rec.tremoloDepth || rec.pulseDepth || 0;
        const modDepth = clamp(baseDepth + z * ((rec.zTremolo || 0) + (rec.zPulse || 0)) * 0.42, 0, 0.65);
        safeSetTarget(voice.tremDepthGain.gain, modDepth, t, 0.03);
      }

      // 10. Per-Voice Saturation Drive (Y & Z)
      if (voice.voiceDrivePre && voice.voiceDriveWet && voice.voiceDriveDry) {
        const vDrive = clamp(params.drive * 0.4 + y * (rec.yDrive || 0) + z * (rec.zDrive || 0), 0, 1.2);
        safeSetTarget(voice.voiceDrivePre.gain, 1.0 + vDrive * 3.8, t, tc);
        safeSetTarget(voice.voiceDriveWet.gain, clamp(vDrive * 0.72, 0, 0.85), t, tc);
        safeSetTarget(voice.voiceDriveDry.gain, clamp(1.0 - vDrive * 0.45, 0.28, 1.0), t, tc);
      }

      // 11. Pressure Swell / Breath / Bow Gain Bloom (Z)
      if (voice.pressureGain) {
        const bloom = 1.0 + z * (rec.zGainBoost || 0.20) * 0.95;
        safeSetTarget(voice.pressureGain.gain, clamp(bloom, 0.4, 2.2), t, 0.022);
      }
    }

    function cleanupVoiceNow(voice) {
      if (!voice || voice.disposed) return;
      voice.disposed = true;
      for (let i = 0; i < voice.timers.length; i++) {
        clearTimeout(voice.timers[i]);
      }
      voice.timers.length = 0;
      for (let i = 0; i < voice.sources.length; i++) {
        safeStop(voice.sources[i]);
      }
      for (let i = 0; i < voice.nodes.length; i++) {
        safeDisconnect(voice.nodes[i]);
      }
      releasingVoices.delete(voice);
    }

    function fadeAndDisposeVoice(voice, fadeSec) {
      if (!voice || voice.disposed) return;
      const dur = Math.max(0.008, Number(fadeSec) || 0.015);
      voice.released = true;
      releasingVoices.add(voice);

      if (voice.ctx && voice.envGain) {
        const t = Number(voice.ctx.currentTime) || 0;
        safeCancel(voice.envGain.gain, t);
        const cur = Number.isFinite(voice.envGain.gain.value) ? Math.max(0.0001, voice.envGain.gain.value) : 0.2;
        safeSetValue(voice.envGain.gain, cur, t);
        safeExpRamp(voice.envGain.gain, 0.0001, t + dur);
        for (let i = 0; i < voice.sources.length; i++) {
          safeStop(voice.sources[i], t + dur + 0.03);
        }
        const tid = createTimer(() => cleanupVoiceNow(voice), Math.ceil((dur + 0.05) * 1000));
        if (tid != null) voice.timers.push(tid);
      } else {
        cleanupVoiceNow(voice);
      }
    }

    function stealVoiceIfNeeded() {
      // Keep lingering release tails bounded so total live DSP voices stay light
      while (releasingVoices.size >= MAX_VOICES) {
        const oldestRel = releasingVoices.values().next().value;
        if (!oldestRel) break;
        cleanupVoiceNow(oldestRel);
      }

      // Enforce hard MAX_VOICES (12) active polyphony by smoothly stealing oldest active voice(s)
      while (activeVoices.size >= MAX_VOICES) {
        let oldestId = null;
        let oldestTime = Infinity;
        activeVoices.forEach((v, id) => {
          if (v.startedAt < oldestTime) {
            oldestTime = v.startedAt;
            oldestId = id;
          }
        });
        if (oldestId === null) break;
        const victim = activeVoices.get(oldestId);
        activeVoices.delete(oldestId);
        fadeAndDisposeVoice(victim, 0.014);
        forwardVoiceGone(victim);
      }
    }

    function buildAudioVoice(voice, prevMidiNote) {
      const c = ensureAudioContext();
      if (!c || !graph) {
        voice.headless = true;
        return;
      }
      voice.ctx = c;
      voice.headless = false;

      const t = Number(c.currentTime) || 0;
      const rec = voice.patch.recipe;
      const nodes = voice.nodes;
      const sources = voice.sources;
      const trackNode = (n) => { if (n) nodes.push(n); return n; };
      const trackSrc = (s) => { if (s) { sources.push(s); nodes.push(s); } return s; };

      const baseHz = voice.baseHz;
      const glideSec = clamp(params.glide, 0, 0.6);
      // True legato glide: only glide from prevMidiNote when a previous voice is actively held;
      // otherwise strike the new pad's pitch cleanly (with optional short 808 punch pitch drop).
      const useLegatoGlide = glideSec > 0.002 && activeVoices.size > 0 && prevMidiNote != null && prevMidiNote !== voice.midiNote;
      const startHz = useLegatoGlide
        ? midiToHz(prevMidiNote)
        : (rec.pitchDropSemitones ? baseHz * Math.pow(2, rec.pitchDropSemitones / 12) : baseHz);

      function applyPitchStart(osc, freqMult) {
        const mult = freqMult || 1;
        const sHz = Math.max(10, startHz * mult);
        const eHz = Math.max(10, baseHz * mult);
        // Set .value explicitly before automation so WebKit never falls back to default 440Hz
        try { osc.frequency.value = eHz; } catch (_) {}
        safeSetValue(osc.frequency, sHz, t);
        if (useLegatoGlide && sHz !== eHz) {
          safeExpRamp(osc.frequency, eHz, t + glideSec);
        } else if (rec.pitchDropSemitones && rec.pitchDropTime > 0 && sHz !== eHz) {
          safeExpRamp(osc.frequency, eHz, t + rec.pitchDropTime);
        }
      }

      const oscSum = trackNode(c.createGain());
      oscSum.gain.value = 1.0;

      // 1. Main Unison Oscillators (1..5 voices with stereo spread)
      const unisonCount = Math.max(1, Math.min(5, rec.unisonVoices || 1));
      const voiceScale = 0.56 / Math.sqrt(unisonCount);
      const width = clamp(params.stereo_width, 0, 1);

      for (let i = 0; i < unisonCount; i++) {
        const spreadFactor = unisonCount === 1 ? 0 : ((i / (unisonCount - 1)) * 2 - 1);
        const osc = trackSrc(c.createOscillator());
        osc.type = rec.osc1Type || 'sawtooth';
        applyPitchStart(osc, 1);

        const g = trackNode(c.createGain());
        g.gain.value = voiceScale;
        osc.connect(g);

        const panner = unisonCount > 1 ? trackNode(createOptionalStereoPanner(c)) : null;
        if (panner) {
          panner.pan.value = clamp(spreadFactor * width * 0.85, -1, 1);
          g.connect(panner);
          panner.connect(oscSum);
        } else {
          g.connect(oscSum);
        }

        voice.mainOscs.push({ osc, gain: g, spreadFactor });
      }

      // 2. Secondary Oscillator (triangle/square/sine/fifth/octave layer)
      if (rec.osc2Type) {
        const osc2 = trackSrc(c.createOscillator());
        osc2.type = rec.osc2Type;
        applyPitchStart(osc2, 1);
        const osc2Gain = trackNode(c.createGain());
        osc2Gain.gain.value = clamp(rec.osc2Mix || 0.25, 0, 0.9) * 0.55;
        osc2.connect(osc2Gain);
        osc2Gain.connect(oscSum);
        voice.osc2 = osc2;
        voice.osc2Gain = osc2Gain;
      }

      // 3. Sub Oscillator (directly tuned to subSemitones frequency multiplier — zero detune ramp lag!)
      if (params.sub_level > 0.001 || (rec.zSubBoost && rec.zSubBoost > 0)) {
        const subOsc = trackSrc(c.createOscillator());
        subOsc.type = rec.subType || 'sine';
        const subMult = Math.pow(2, (rec.subSemitones != null ? rec.subSemitones : -12) / 12);
        applyPitchStart(subOsc, subMult);
        const subGain = trackNode(c.createGain());
        subGain.gain.value = clamp(params.sub_level, 0, 1) * 0.62;
        subOsc.connect(subGain);
        subGain.connect(oscSum);
        voice.subOsc = subOsc;
        voice.subGain = subGain;
      }

      // 4. Shimmer Octave/Fifth Layer
      if ((rec.shimmerBaseMix && rec.shimmerBaseMix > 0) || params.hypno_shimmer > 0.05 || (rec.zShimmer && rec.zShimmer > 0)) {
        const shimmerOsc = trackSrc(c.createOscillator());
        shimmerOsc.type = 'sine';
        applyPitchStart(shimmerOsc, 1);
        const shimmerGain = trackNode(c.createGain());
        shimmerGain.gain.value = clamp((rec.shimmerBaseMix || 0) * params.hypno_shimmer * 0.4, 0, 0.6);
        shimmerOsc.connect(shimmerGain);
        shimmerGain.connect(oscSum);
        voice.shimmerOsc = shimmerOsc;
        voice.shimmerGain = shimmerGain;
      }

      // 5. 2-Op FM Modulator (with punchy FM attack-decay envelope)
      const needsFm = params.fm_amount > 0.004 || (rec.yFm && rec.yFm > 0) || (rec.zFm && rec.zFm > 0);
      if (needsFm && voice.mainOscs.length > 0) {
        const fmOsc = trackSrc(c.createOscillator());
        fmOsc.type = 'sine';
        applyPitchStart(fmOsc, rec.fmRatio || 2.0);

        const fmDepthGain = trackNode(c.createGain());
        const initFmY = clamp(voice.mpe.y, 0, 1) * clamp(params.mpe_y_depth, 0, 1);
        const initFmZ = clamp(voice.mpe.z, 0, 1) * clamp(params.mpe_z_depth, 0, 1);
        const peakFmHz = baseHz * clamp(params.fm_amount + initFmY * (rec.yFm || 0) + initFmZ * (rec.zFm || 0), 0, 1.6) * 3.4 * (0.45 + voice.velocity * 0.75);
        const susFmHz = Math.max(0.0001, peakFmHz * (rec.fmSustainRatio || 0.22));
        safeSetValue(fmDepthGain.gain, Math.max(0.0001, peakFmHz), t);
        safeExpRamp(fmDepthGain.gain, susFmHz, t + Math.max(0.025, rec.fmDecay || 0.20));

        fmOsc.connect(fmDepthGain);
        fmDepthGain.connect(voice.mainOscs[0].osc.frequency);
        voice.fmOsc = fmOsc;
        voice.fmDepthGain = fmDepthGain;

        // Optional 2nd harmonic FM ratio (e.g. ratio 3.0 on FM Pluck Bass)
        if (rec.fmHarmonicRatio && rec.fmHarmonicRatio > 0) {
          const fmOsc2 = trackSrc(c.createOscillator());
          fmOsc2.type = 'sine';
          applyPitchStart(fmOsc2, rec.fmHarmonicRatio);
          const fmDepthGain2 = trackNode(c.createGain());
          const peak2 = Math.max(0.0001, peakFmHz * 0.42);
          safeSetValue(fmDepthGain2.gain, peak2, t);
          safeExpRamp(fmDepthGain2.gain, Math.max(0.0001, peak2 * 0.14), t + Math.max(0.02, (rec.fmDecay || 0.16) * 0.75));
          fmOsc2.connect(fmDepthGain2);
          fmDepthGain2.connect(voice.mainOscs[0].osc.frequency);
          voice.fmOsc2 = fmOsc2;
          voice.fmDepthGain2 = fmDepthGain2;
        }
      }

      // 6. Noise / Bow Rosin / Breath / Felt Hammer / Harp Pluck Layer
      const needsNoise = params.noise_air > 0.004 || (rec.yAir && rec.yAir > 0) || (rec.zAir && rec.zAir > 0);
      if (needsNoise && typeof c.createBufferSource === 'function') {
        if (!cachedNoiseBuffer) cachedNoiseBuffer = buildNoiseBuffer(c);
        if (cachedNoiseBuffer) {
          const nSrc = trackSrc(c.createBufferSource());
          nSrc.buffer = cachedNoiseBuffer;
          nSrc.loop = !rec.noiseBurst;

          const nFilter = typeof c.createBiquadFilter === 'function' ? trackNode(c.createBiquadFilter()) : null;
          if (nFilter) {
            nFilter.type = rec.noiseFilterType || 'bandpass';
            nFilter.frequency.value = rec.noiseFilterFreq || 2400;
            if (nFilter.Q && rec.noiseFilterQ) nFilter.Q.value = rec.noiseFilterQ;
          }

          const nGain = trackNode(c.createGain());
          if (rec.noiseBurst) {
            const burstPeak = clamp(params.noise_air, 0.02, 1) * (0.28 + voice.velocity * 0.36);
            safeSetValue(nGain.gain, Math.max(0.0001, burstPeak), t);
            safeExpRamp(nGain.gain, 0.0001, t + Math.max(0.015, rec.noiseBurstDur || 0.04));
          } else {
            nGain.gain.value = clamp(params.noise_air, 0, 1) * 0.32;
          }

          if (nFilter) {
            nSrc.connect(nFilter);
            nFilter.connect(nGain);
          } else {
            nSrc.connect(nGain);
          }
          nGain.connect(oscSum);
          voice.noiseGain = nGain;
        }
      }

      // 7. Vibrato LFO + Analog Tape Drift LFO
      const vibLfo = trackSrc(c.createOscillator());
      vibLfo.type = 'sine';
      vibLfo.frequency.value = clamp(params.vibrato_rate, 0.2, 12);
      const vibDepthGain = trackNode(c.createGain());
      vibDepthGain.gain.value = clamp(params.vibrato_depth, 0, 1) * 24;
      vibLfo.connect(vibDepthGain);
      for (let i = 0; i < voice.mainOscs.length; i++) {
        vibDepthGain.connect(voice.mainOscs[i].osc.detune);
      }
      if (voice.osc2) vibDepthGain.connect(voice.osc2.detune);
      voice.vibLfo = vibLfo;
      voice.vibDepthGain = vibDepthGain;

      if (rec.driftDepth && rec.driftDepth > 0) {
        const driftLfo = trackSrc(c.createOscillator());
        driftLfo.type = 'triangle';
        driftLfo.frequency.value = rec.driftRate || 0.38;
        const driftDepthGain = trackNode(c.createGain());
        driftDepthGain.gain.value = rec.driftDepth;
        driftLfo.connect(driftDepthGain);
        for (let i = 0; i < voice.mainOscs.length; i++) {
          driftDepthGain.connect(voice.mainOscs[i].osc.detune);
        }
        voice.driftDepthGain = driftDepthGain;
      }

      // 8. Filter, Cascaded 24dB Ladder, Formant Morph, & Acoustic Body Stage
      let chain = oscSum;

      if (typeof c.createBiquadFilter === 'function') {
        const filter1 = trackNode(c.createBiquadFilter());
        filter1.type = rec.filterType || 'lowpass';
        const initY = clamp(voice.mpe.y, 0, 1) * clamp(params.mpe_y_depth, 0, 1);
        const initZ = clamp(voice.mpe.z, 0, 1) * clamp(params.mpe_z_depth, 0, 1);
        const keyTrackMult = Math.pow(2, ((voice.midiNote - 60) / 12) * (rec.filterKeyTrack || 0.35));
        const baseCut = clamp(params.cutoff * keyTrackMult * Math.pow(2, initY * (rec.yCutoffOct || 0) + initZ * (rec.zCutoffOct || 0)), 40, 18000);
        const envDepth = clamp(params.filter_env, -1, 1);
        const envPeakCut = clamp(baseCut * Math.pow(2, envDepth * 3.6 * (0.45 + voice.velocity * 0.65)), 40, 18500);
        const fAtk = Math.max(0.002, rec.filterAttack || params.attack * 0.45);
        const fDec = Math.max(0.025, params.env_decay);

        safeSetValue(filter1.frequency, baseCut, t);
        if (Math.abs(envDepth) > 0.01) {
          safeExpRamp(filter1.frequency, envPeakCut, t + fAtk);
          safeExpRamp(filter1.frequency, clamp(baseCut * Math.pow(2, envDepth * params.sustain * 1.4), 40, 18500), t + fAtk + fDec);
        }
        filter1.Q.value = 0.6 + Math.pow(clamp(params.resonance, 0, 0.98), 1.5) * 12;

        chain.connect(filter1);
        chain = filter1;
        voice.filter1 = filter1;

        // 24dB cascaded ladder stage
        if (rec.filterSlope === 24) {
          const filter2 = trackNode(c.createBiquadFilter());
          filter2.type = rec.filterType || 'lowpass';
          safeSetValue(filter2.frequency, baseCut, t);
          if (Math.abs(envDepth) > 0.01) {
            safeExpRamp(filter2.frequency, envPeakCut, t + fAtk);
            safeExpRamp(filter2.frequency, clamp(baseCut * Math.pow(2, envDepth * params.sustain * 1.4), 40, 18500), t + fAtk + fDec);
          }
          filter2.Q.value = 0.6 + Math.pow(clamp(params.resonance, 0, 0.98), 1.5) * 6;
          chain.connect(filter2);
          chain = filter2;
          voice.filter2 = filter2;
        }

        // Secondary sculpting filter (Reese Notch, Hypno Comb Peak, Piano/Strings Woody Peak)
        if (rec.secondaryFilterType) {
          const secF = trackNode(c.createBiquadFilter());
          secF.type = rec.secondaryFilterType;
          secF.frequency.value = rec.secondaryFreqHz || clamp(baseCut * (rec.secondaryFreqRatio || 1.0), 80, 14000);
          if (secF.Q) secF.Q.value = rec.secondaryQ || 2.0;
          if (secF.gain && rec.secondaryGainDb) secF.gain.value = rec.secondaryGainDb;
          chain.connect(secF);
          chain = secF;
          voice.secondaryFilter = secF;
        }

        // Dual Vocal Formant Filters (A -> E -> I -> O)
        if (rec.formantMorph) {
          const fInit = interpolateFormants(voice.mpe.y);
          const f1 = trackNode(c.createBiquadFilter());
          const f2 = trackNode(c.createBiquadFilter());
          f1.type = 'peaking';
          f2.type = 'peaking';
          f1.frequency.value = fInit.f1;
          f2.frequency.value = fInit.f2;
          f1.Q.value = rec.formantQ || 6.0;
          f2.Q.value = rec.formantQ || 6.0;
          f1.gain.value = rec.formantGainDb || 12;
          f2.gain.value = (rec.formantGainDb || 12) * 0.88;
          chain.connect(f1);
          f1.connect(f2);
          chain = f2;
          voice.formant1 = f1;
          voice.formant2 = f2;
        }

        // Fixed Acoustic Body Formants (Chamber Cello wood resonances)
        if (Array.isArray(rec.bodyFormants) && rec.bodyFormants.length) {
          for (let b = 0; b < rec.bodyFormants.length; b++) {
            const bf = rec.bodyFormants[b];
            const node = trackNode(c.createBiquadFilter());
            node.type = 'peaking';
            node.frequency.value = bf.freq;
            node.Q.value = bf.q || 2.0;
            node.gain.value = bf.gainDb || 4.0;
            chain.connect(node);
            chain = node;
          }
        }
      }

      // 9. Optional Per-Voice Saturation Stage (for polyphonic per-note MPE drive/grit)
      if (rec.voiceDrive) {
        const ws = trackNode(createOptionalWaveShaper(c, getSaturationCurve(rec.driveCurve)));
        if (ws) {
          const vDry = trackNode(c.createGain());
          const vPre = trackNode(c.createGain());
          const vWet = trackNode(c.createGain());
          const vSum = trackNode(c.createGain());
          vDry.gain.value = 0.85;
          vPre.gain.value = 1.4;
          vWet.gain.value = 0.25;
          chain.connect(vDry);
          vDry.connect(vSum);
          chain.connect(vPre);
          vPre.connect(ws);
          ws.connect(vWet);
          vWet.connect(vSum);
          chain = vSum;
          voice.voiceDriveDry = vDry;
          voice.voiceDrivePre = vPre;
          voice.voiceDriveWet = vWet;
        }
      }

      // 10. Tremolo / Hypno Pulse Stage (Warm Rhodes & Hypno Drone)
      if ((rec.tremoloRate && rec.tremoloRate > 0) || (rec.pulseRate && rec.pulseRate > 0)) {
        const tremGain = trackNode(c.createGain());
        tremGain.gain.value = 0.86;
        const tremLfo = trackSrc(c.createOscillator());
        tremLfo.type = 'sine';
        tremLfo.frequency.value = rec.tremoloRate || rec.pulseRate || 4.0;
        const tremDepthGain = trackNode(c.createGain());
        tremDepthGain.gain.value = rec.tremoloDepth || rec.pulseDepth || 0.2;
        tremLfo.connect(tremDepthGain);
        tremDepthGain.connect(tremGain.gain);
        chain.connect(tremGain);
        chain = tremGain;
        voice.tremDepthGain = tremDepthGain;
      }

      // 11. Pressure Swell Gain (MPE Z) + Click-Free ADSR Amplitude Envelope
      const pressureGain = trackNode(c.createGain());
      pressureGain.gain.value = 1.0;
      chain.connect(pressureGain);
      voice.pressureGain = pressureGain;

      const envGain = trackNode(c.createGain());
      const atk = Math.max(0.002, clamp(params.attack, 0.002, 3.0));
      const dec = Math.max(0.02, clamp(params.env_decay, 0.02, 4.0));
      const sus = clamp(params.sustain, 0.02, 1.0);
      const velCurve = Math.pow(clamp(voice.velocity, 0.05, 1), 0.55);
      const peakAmp = clamp(0.32 + velCurve * 0.52, 0.20, 0.85);
      const susAmp = Math.max(0.0002, peakAmp * sus);

      safeSetValue(envGain.gain, 0.0001, t);
      safeLinearRamp(envGain.gain, peakAmp, t + atk);
      safeExpRamp(envGain.gain, susAmp, t + atk + dec);

      pressureGain.connect(envGain);
      envGain.connect(graph.voiceSum);
      voice.envGain = envGain;

      // Start all oscillators & buffer sources together sample-synchronously
      for (let i = 0; i < sources.length; i++) {
        try {
          if (typeof sources[i].start === 'function') sources[i].start(t);
        } catch (_) {}
      }

      // Apply initial MPE X/Y/Z state immediately
      applyVoiceModulation(voice, true);
    }

    /* ── Public Polyphonic MPE Playback Controls ── */
    function normalizeMpe(raw, prev) {
      const base = prev ? { x: prev.x, y: prev.y, z: prev.z } : { x: 0, y: 0, z: 0 };
      if (!raw || typeof raw !== 'object') return base;
      if (raw.x != null) base.x = clamp(raw.x, -1, 1);
      else if (raw.pitchBend != null) base.x = clamp(raw.pitchBend, -1, 1);

      if (raw.y != null) base.y = clamp(raw.y, 0, 1);
      else if (raw.slideY != null) base.y = clamp(raw.slideY, 0, 1);
      else if (raw.slide != null) base.y = clamp(raw.slide, 0, 1);

      if (raw.z != null) base.z = clamp(raw.z, 0, 1);
      else if (raw.pressureZ != null) base.z = clamp(raw.pressureZ, 0, 1);
      else if (raw.pressure != null) base.z = clamp(raw.pressure, 0, 1);

      return base;
    }

    function noteOn(voiceId, midiNote, velocity, mpe) {
      if (disposed) return null;
      const note = Math.round(clamp(midiNote != null ? midiNote : 60, 0, 127));
      const id = voiceId != null ? String(voiceId) : ('note_' + note);

      let velNorm = 0.85;
      if (velocity != null && Number.isFinite(Number(velocity))) {
        const vNum = Number(velocity);
        velNorm = vNum > 1 ? clamp(vNum / 127, 0.02, 1) : clamp(vNum, 0.02, 1);
      }

      const expr = normalizeMpe(mpe, null);

      // Cleanly replace any existing voice sharing the same voiceId
      if (activeVoices.has(id)) {
        const prev = activeVoices.get(id);
        activeVoices.delete(id);
        fadeAndDisposeVoice(prev, 0.012);
        forwardVoiceGone(prev);
      }

      stealVoiceIfNeeded();

      const prevMidi = lastMidiNote;
      lastMidiNote = note;

      const voice = {
        id,
        midiNote: note,
        noteName: midiToNoteName(note),
        baseHz: midiToHz(note),
        velocity: velNorm,
        mpe: expr,
        patch: activePatch,
        startedAt: nowMs(),
        released: false,
        disposed: false,
        headless: true,
        ctx: null,
        nodes: [],
        sources: [],
        timers: [],
        mainOscs: [],
        osc2: null,
        osc2Gain: null,
        subOsc: null,
        subGain: null,
        shimmerOsc: null,
        shimmerGain: null,
        fmOsc: null,
        fmDepthGain: null,
        fmOsc2: null,
        fmDepthGain2: null,
        noiseGain: null,
        vibLfo: null,
        vibDepthGain: null,
        driftDepthGain: null,
        tremDepthGain: null,
        filter1: null,
        filter2: null,
        secondaryFilter: null,
        formant1: null,
        formant2: null,
        voiceDriveDry: null,
        voiceDrivePre: null,
        voiceDriveWet: null,
        pressureGain: null,
        envGain: null,
      };

      buildAudioVoice(voice, prevMidi);
      activeVoices.set(id, voice);

      const info = {
        type: 'noteOn',
        voiceId: id,
        midiNote: note,
        noteName: voice.noteName,
        velocity: velNorm,
        mpe: Object.assign({}, expr),
        patchId: activePatch.id,
        headless: voice.headless,
        timestamp: voice.startedAt,
      };
      dispatchMidiForward(info);
      emit('noteOn', info);
      return info;
    }

    function modulate(voiceId, mpe) {
      if (disposed || voiceId == null) return null;
      const id = String(voiceId);
      const voice = activeVoices.get(id);
      if (!voice || voice.released || voice.disposed) return null;

      voice.mpe = normalizeMpe(mpe, voice.mpe);
      applyVoiceModulation(voice, false);

      const info = {
        type: 'modulate',
        voiceId: id,
        midiNote: voice.midiNote,
        noteName: voice.noteName,
        velocity: voice.velocity,
        mpe: Object.assign({}, voice.mpe),
        patchId: voice.patch.id,
        timestamp: nowMs(),
      };
      dispatchMidiForward(info);
      emit('modulate', info);
      return info;
    }

    function noteOff(voiceId) {
      if (voiceId == null) return null;
      const id = String(voiceId);
      const voice = activeVoices.get(id);
      if (!voice) return null;

      activeVoices.delete(id);
      const relSec = Math.max(0.02, clamp(params.release, 0.02, 5.0));
      fadeAndDisposeVoice(voice, relSec);

      const info = {
        type: 'noteOff',
        voiceId: id,
        midiNote: voice.midiNote,
        noteName: voice.noteName,
        patchId: voice.patch.id,
        releaseSec: relSec,
        timestamp: nowMs(),
      };
      dispatchMidiForward(info);
      emit('noteOff', info);
      return info;
    }

    function allNotesOff() {
      const ids = Array.from(activeVoices.keys());
      for (let i = 0; i < ids.length; i++) {
        noteOff(ids[i]);
      }
      emit('allNotesOff', { count: ids.length, timestamp: nowMs() });
      return ids.length;
    }

    function panic() {
      const activeCount = activeVoices.size;
      activeVoices.forEach((voice) => {
        fadeAndDisposeVoice(voice, 0.010);
      });
      activeVoices.clear();

      releasingVoices.forEach((voice) => {
        cleanupVoiceNow(voice);
      });
      releasingVoices.clear();

      // The native engine must let go of everything these voices were holding too
      flushForwardedNotes();

      // Briefly flush delay feedback tail to avoid runaway feedback on panic
      if (graph && ctx && graph.delayFeedbackGain) {
        const t = Number(ctx.currentTime) || 0;
        safeSetValue(graph.delayFeedbackGain.gain, 0.0, t);
        const tid = createTimer(() => syncMasterFxParams(), 60);
        if (tid && typeof tid.unref === 'function') {
          try { tid.unref(); } catch (_) {}
        }
      }

      emit('panic', { stoppedVoices: activeCount, timestamp: nowMs() });
      emit('state', getState());
      return activeCount;
    }

    /* ── Patch, Category & 24-Param Live Sound Editor API ── */
    function clonePatch(p) {
      return {
        id: p.id,
        name: p.name,
        shortName: p.shortName,
        category: p.category,
        categoryName: p.categoryName,
        mpe: p.mpe !== false,
        color: p.color,
        rgb: p.rgb.slice(),
        description: p.description,
        mpeHints: Object.assign({}, p.mpeHints),
        recipe: Object.assign({}, p.recipe),
        defaults: Object.assign({}, p.defaults),
      };
    }

    function getCategories() {
      return CATEGORIES.map((c) => ({
        id: c.id,
        name: c.name,
        shortName: c.shortName,
        color: c.color,
        rgb: c.rgb.slice(),
        patchCount: PATCHES_BY_CATEGORY[c.id] ? PATCHES_BY_CATEGORY[c.id].length : 0,
      }));
    }

    function getPatchList(categoryId) {
      const list = categoryId && PATCHES_BY_CATEGORY[categoryId]
        ? PATCHES_BY_CATEGORY[categoryId]
        : PATCHES;
      return list.map(clonePatch);
    }

    function getActivePatch() {
      const cloned = clonePatch(activePatch);
      cloned.params = getParams();
      return cloned;
    }

    function applyPatchDefaults(patch) {
      for (let i = 0; i < ALL_PARAM_KEYS.length; i++) {
        const key = ALL_PARAM_KEYS[i];
        params[key] = patch.defaults[key];
      }
      syncMasterFxParams();
      activeVoices.forEach((voice) => applyVoiceModulation(voice, false));
    }

    function selectPatch(patchIdOrIdx) {
      let target = null;
      if (typeof patchIdOrIdx === 'number' && Number.isFinite(patchIdOrIdx)) {
        const idx = ((Math.floor(patchIdOrIdx) % PATCHES.length) + PATCHES.length) % PATCHES.length;
        target = PATCHES[idx];
      } else if (typeof patchIdOrIdx === 'string') {
        target = PATCH_MAP[patchIdOrIdx] || null;
      }
      if (!target) return getActivePatch();

      activePatch = target;
      applyPatchDefaults(activePatch);

      const snap = getActivePatch();
      emit('patch', snap);
      emit('state', getState());
      return snap;
    }

    function selectCategory(catId, cycleIfSame) {
      const list = PATCHES_BY_CATEGORY[catId];
      if (!list || !list.length) return getActivePatch();

      // Auto-fit octave into musical range when switching into Bass vs melodic categories
      if (catId === 'bass' && scaleState.octave > 1) {
        scaleState.octave = 1;
        emit('scale', getScaleConfig());
      } else if (catId !== 'bass' && scaleState.octave < 2) {
        scaleState.octave = 3;
        emit('scale', getScaleConfig());
      }

      if (activePatch.category === catId) {
        if (!cycleIfSame) return getActivePatch();
        const curIdx = list.findIndex((p) => p.id === activePatch.id);
        const nextIdx = (curIdx + 1) % list.length;
        return selectPatch(list[nextIdx].id);
      }
      return selectPatch(list[0].id);
    }

    function nextPatch() {
      const curIdx = PATCHES.findIndex((p) => p.id === activePatch.id);
      const nextIdx = (curIdx + 1) % PATCHES.length;
      return selectPatch(PATCHES[nextIdx].id);
    }

    function prevPatch() {
      const curIdx = PATCHES.findIndex((p) => p.id === activePatch.id);
      const prevIdx = (curIdx - 1 + PATCHES.length) % PATCHES.length;
      return selectPatch(PATCHES[prevIdx].id);
    }

    function getEditorPages() {
      return EDITOR_PAGES.map((page) => ({
        index: page.index,
        id: page.id,
        name: page.name,
        title: page.title,
        params: page.params.map((spec) => {
          const val = params[spec.key];
          return {
            key: spec.key,
            id: spec.id,
            label: spec.label,
            shortLabel: spec.shortLabel,
            min: spec.min,
            max: spec.max,
            step: spec.step,
            curve: spec.curve,
            unit: spec.unit,
            value: val,
            norm: paramToNorm(spec, val),
            displayValue: formatParamValue(spec.key, val),
            defaultValue: activePatch.defaults[spec.key],
          };
        }),
      }));
    }

    function getParams() {
      return Object.assign({}, params);
    }

    function setParam(key, value) {
      const spec = PARAM_SPEC_MAP[key];
      if (!spec) return null;
      /* a knob that reports NaN must not snap the parameter to its minimum (Level would go silent) */
      if (value == null || !Number.isFinite(Number(value))) return params[key];
      let nextVal = clamp(value, spec.min, spec.max);
      if (spec.step && spec.step >= 1) {
        nextVal = Math.round(nextVal / spec.step) * spec.step;
        nextVal = clamp(nextVal, spec.min, spec.max);
      }
      params[key] = nextVal;
      syncMasterFxParams();
      activeVoices.forEach((voice) => applyVoiceModulation(voice, false));

      const payload = {
        key,
        value: nextVal,
        norm: paramToNorm(spec, nextVal),
        displayValue: formatParamValue(key, nextVal),
        params: getParams(),
      };
      emit('param', payload);
      emit('state', getState());
      return nextVal;
    }

    function setParamNorm(key, norm01) {
      const spec = PARAM_SPEC_MAP[key];
      if (!spec) return null;
      return setParam(key, normToParam(spec, norm01));
    }

    function resetPatchParams() {
      applyPatchDefaults(activePatch);
      const snap = getParams();
      emit('param', { key: '*', reset: true, params: snap });
      emit('state', getState());
      return snap;
    }

    function setForwardToDawTrack(enabled) {
      /* switching the bridge off while notes are held must still release them in the engine */
      if (!enabled) flushForwardedNotes();
      forwardToDawTrack = Boolean(enabled);
      emit('state', getState());
      return forwardToDawTrack;
    }

    function getForwardToDawTrack() {
      return forwardToDawTrack;
    }

    function getActiveVoices() {
      const list = [];
      activeVoices.forEach((v) => {
        list.push({
          voiceId: v.id,
          midiNote: v.midiNote,
          noteName: v.noteName,
          velocity: v.velocity,
          mpe: Object.assign({}, v.mpe),
          patchId: v.patch.id,
          startedAt: v.startedAt,
        });
      });
      return list;
    }

    function getState() {
      return {
        patchId: activePatch.id,
        category: activePatch.category,
        activePatch: getActivePatch(),
        params: getParams(),
        scale: getScaleConfig(),
        activeVoiceCount: activeVoices.size,
        activeVoices: getActiveVoices(),
        forwardToDawTrack,
        hasWebAudio: !!(ctx || root.AudioContext || root.webkitAudioContext),
        connected: !!(ctx && graph),
      };
    }

    /* ── Lost-release protection ──
       A pad released while the window is not looking (app switch, tab hidden, page going away) never
       delivers its pointer-up, so its voice would drone on. Let every held note go instead. */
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
    function releaseHeldNotes() {
      if (disposed || !activeVoices.size) return;
      allNotesOff();
    }
    (function installLifecycleGuards() {
      const doc = typeof document !== 'undefined' ? document : null;
      bindLifecycle(root, 'blur', releaseHeldNotes);
      bindLifecycle(root, 'focus', () => { if (!disposed && ctx) wakeAudioContext(ctx); });
      bindLifecycle(root, 'pagehide', () => {
        if (!disposed && (activeVoices.size || releasingVoices.size || forwardedHeld.size)) panic();
      });
      bindLifecycle(doc, 'visibilitychange', () => {
        if (!doc) return;
        if (doc.hidden || doc.visibilityState === 'hidden') releaseHeldNotes();
        else if (!disposed && ctx) wakeAudioContext(ctx);
      });
    })();

    function dispose() {
      disposed = true;
      panic();
      for (let i = 0; i < lifecycleUnbinders.length; i++) lifecycleUnbinders[i]();
      lifecycleUnbinders.length = 0;
      teardownMasterGraph();
      closeContextQuietly(ownAudioCtx);
      ownAudioCtx = null;
      ctx = null;
      destinationNode = null;
      cachedNoiseBuffer = null;
      cachedImpulseBuffer = null;
      listeners.clear();
      midiNoteListeners.clear();
    }

    return {
      // Constants
      ROOTS,
      SCALES,
      CATEGORIES,
      PATCHES,
      EDITOR_PAGES,
      MAX_VOICES,

      // Scale & Push 3 Isomorphic Pad Grid Engine
      getScaleConfig,
      setScaleConfig,
      getPadGrid,
      noteForPad,
      midiToNoteName,
      midiToHz,

      // Polyphonic 3D MPE Voice Engine
      noteOn,
      modulate,
      noteOff,
      panic,
      allNotesOff,
      getActiveVoices,

      // Audio Routing & DAW Forwarding
      connectDestination,
      setDestination: connectDestination,
      getAudioContext: () => ctx,
      getOutputNode: () => (graph ? graph.masterOut : null),
      onMidiNote,
      setForwardToDawTrack,
      getForwardToDawTrack,
      loadNativeEngineOnTrack,
      getAudioMode,

      // Patch & Category Navigation
      getPatchList,
      getCategories,
      getActivePatch,
      selectPatch,
      selectCategory,
      nextPatch,
      prevPatch,

      // Live Sound Editor (3 Pages x 8 Params = 24 Params)
      getEditorPages,
      getParams,
      setParam,
      setParamNorm,
      formatParamValue,
      resetPatchParams,

      // State, Events & Lifecycle
      getState,
      on,
      off,
      dispose,
    };
  }

  HX.mpeSynth = createMpeSynthEngine();
})();
