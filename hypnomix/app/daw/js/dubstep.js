/* HypnoMix Studio — Dubstep Mode (HypnoMix Dubstep live performance & sound-design rack)
 * Dedicated dubstep effects chain inspired by The Hypnotizer, DJ Mode, and AI Remixer:
 *   LR4 Mono Sub Split -> Apply-To Target -> Pre-Grit -> 24 dB/oct Rhythmic Wobble Filter
 *   (Auto Pump: downbeats lock to 1/1, upbeats surge, last upbeat hits highest divisions)
 *   -> Dual Talking Formant Growl -> Metallic Comb + Allpass Disperser -> 3-Band OTT Squash
 *   -> Half-Time Sidechain Pump -> Dubstep Chop -> Stereo Dub Throw Delay -> Pre-Drop Cavern Reverb
 *   -> Hyper Width -> Soft Ceiling.
 */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};

  const PLUGIN_NAME = 'HypnoMix Dubstep';
  const WOBBLE_DIVS = ['1/1', '1/2', '1/4', '1/4T', '1/8', '1/8T', '1/16', '1/16T'];
  const CHOP_DIVS = ['1/8', '1/8T', '1/16', '1/32'];
  const DELAY_DIVS = ['1/8', '3/16', '1/4', '1/8T'];
  const PUMP_RATES = ['1/2', '1/4', '1/8'];
  const APPLY_TARGETS = [
    { id: 'full',       label: 'Full Mix',     idx: 0 },
    { id: 'bass_drums', label: 'Bass + Drums', idx: 1 },
    { id: 'bass_only',  label: 'Bass Only',    idx: 2 },
    { id: 'no_vocals',  label: 'No Vocals',    idx: 3 },
  ];
  const WOBBLE_SHAPES = [
    { id: 'sine',     label: 'Sine',           idx: 0 },
    { id: 'saw_down', label: 'Saw-Down (Wub)', idx: 1 },
    { id: 'ramp_up',  label: 'Ramp-Up (Yuh)',  idx: 2 },
    { id: 'square',   label: 'Square',         idx: 3 },
  ];
  const GRIT_MODES = [
    { id: 'tube',     label: 'Tube Growl', idx: 0 },
    { id: 'wavefold', label: 'Wavefold',   idx: 1 },
    { id: 'hard',     label: 'Hard Clip',  idx: 2 },
    { id: 'bitcrush', label: 'Bitcrush',   idx: 3 },
  ];

  const PRESETS = HX.DUBSTEP_PRESETS = [
    {
      id: 'instant_dubstep',
      label: 'Call & Response (Auto)',
      autoBars: 4,
      autoKnobs: { wobble: true, wobble_res: true, vowel: true, dub_delay: true },
      cfg: {
        wobble: 0.80, wobble_div: '1/2', wobble_res: 0.55, wobble_shape: 'ramp_up',
        formant: 0.54, vowel: 0.48, grit: 0.44, grit_mode: 'tube',
        comb: 0.0, comb_hz: 165, disperser: 0.0, ott: 0.50,
        pump: 0.58, pump_rate: '1/2', chop: 0.0, chop_div: '1/16',
        dub_delay: 0.16, delay_div: '3/16', delay_fb: 0.44,
        cavern: 0.0, width: 0.35, sub_weight: 0.50, mix: 1.0,
        sub_split_hz: 105, apply_to: 'bass_only',
        auto_pump: true, auto_last_upbeat: 0.92, auto_rest: 0.72, auto_return: '1&3',
      },
    },
    {
      id: 'riddim_sweeps',
      label: 'Riddim Sweeps (Morph)',
      autoBars: 4,
      autoKnobs: { wobble: true, wobble_res: true, chop: true, comb: true },
      cfg: {
        wobble: 0.88, wobble_div: '1/8', wobble_res: 0.68, wobble_shape: 'square',
        formant: 0.36, vowel: 0.44, grit: 0.28, grit_mode: 'tube',
        comb: 0.18, comb_hz: 175, disperser: 0.0, ott: 0.45,
        pump: 0.60, pump_rate: '1/2', chop: 0.18, chop_div: '1/8',
        dub_delay: 0.18, delay_div: '3/16', delay_fb: 0.46,
        cavern: 0.0, width: 0.35, sub_weight: 0.45, mix: 1.0,
        sub_split_hz: 105, apply_to: 'bass_only',
        auto_pump: true, auto_last_upbeat: 0.92, auto_rest: 0.82, auto_return: '1&3',
      },
    },
    {
      id: 'pass19_steady',
      label: 'Steady Wobble (Pass 19)',
      autoBars: 4,
      autoKnobs: { wobble: true, wobble_res: true, vowel: true, dub_delay: true },
      cfg: {
        wobble: 0.78, wobble_div: '1/8', wobble_res: 0.52, wobble_shape: 'saw_down',
        formant: 0.52, vowel: 0.48, grit: 0.42, grit_mode: 'tube',
        comb: 0.0, comb_hz: 165, disperser: 0.0, ott: 0.48,
        pump: 0.58, pump_rate: '1/2', chop: 0.0, chop_div: '1/16',
        dub_delay: 0.14, delay_div: '3/16', delay_fb: 0.42,
        cavern: 0.0, width: 0.35, sub_weight: 0.50, mix: 1.0,
        sub_split_hz: 105, apply_to: 'bass_only',
        auto_pump: false, auto_last_upbeat: 0.50, auto_rest: 0.16, auto_return: '1&3',
      },
    },
    {
      id: 'subtronics_riddim',
      label: 'Subtronics Quarter-Note Riddim',
      autoBars: 4,
      autoKnobs: { wobble: true, comb: true, disperser: true, chop: true },
      cfg: {
        wobble: 0.88, wobble_div: '1/4', wobble_res: 0.68, wobble_shape: 'square',
        formant: 0.34, vowel: 0.42, grit: 0.36, grit_mode: 'hard',
        comb: 0.46, comb_hz: 155, disperser: 0.72, ott: 0.55,
        pump: 0.65, pump_rate: '1/2', chop: 0.24, chop_div: '1/8',
        dub_delay: 0.14, delay_div: '1/8', delay_fb: 0.38,
        cavern: 0.0, width: 0.38, sub_weight: 0.48, mix: 1.0,
        sub_split_hz: 105, apply_to: 'bass_only',
        auto_pump: true, auto_last_upbeat: 0.92, auto_rest: 0.18, auto_return: '1&3',
      },
    },
    {
      id: 'skrillex_growl',
      label: 'Skrillex "YoI" Talking Growl',
      autoBars: 4,
      autoKnobs: { wobble: true, wobble_res: true, formant: true, vowel: true },
      cfg: {
        wobble: 0.88, wobble_div: '1/8', wobble_res: 0.66, wobble_shape: 'saw_down',
        formant: 0.78, vowel: 0.56, grit: 0.52, grit_mode: 'bitcrush',
        comb: 0.12, comb_hz: 165, disperser: 0.35, ott: 0.52,
        pump: 0.58, pump_rate: '1/2', chop: 0.0, chop_div: '1/16',
        dub_delay: 0.16, delay_div: '1/8', delay_fb: 0.40,
        cavern: 0.0, width: 0.40, sub_weight: 0.44, mix: 1.0,
        sub_split_hz: 105, apply_to: 'bass_only',
        auto_pump: true, auto_last_upbeat: 0.94, auto_rest: 0.52, auto_return: '1&3',
      },
    },
    {
      id: 'virtual_riot_color',
      label: 'Virtual Riot Color Bass (Sweeps)',
      autoBars: 4,
      autoKnobs: { wobble: true, comb: true, disperser: true, dub_delay: true },
      cfg: {
        wobble: 0.84, wobble_div: '1/2', wobble_res: 0.58, wobble_shape: 'ramp_up',
        formant: 0.48, vowel: 0.62, grit: 0.34, grit_mode: 'tube',
        comb: 0.58, comb_hz: 220, disperser: 0.82, ott: 0.58,
        pump: 0.56, pump_rate: '1/2', chop: 0.0, chop_div: '1/16',
        dub_delay: 0.24, delay_div: '3/16', delay_fb: 0.48,
        cavern: 0.12, width: 0.52, sub_weight: 0.46, mix: 1.0,
        sub_split_hz: 105, apply_to: 'bass_only',
        auto_pump: true, auto_last_upbeat: 0.92, auto_rest: 0.78, auto_return: '1&3',
      },
    },
    {
      id: 'tearout_ott',
      label: 'Excision / Svdden Death Tearout',
      autoBars: 4,
      autoKnobs: { wobble: true, wobble_res: true, grit: true, chop: true },
      cfg: {
        wobble: 0.92, wobble_div: '1/8T', wobble_res: 0.68, wobble_shape: 'saw_down',
        formant: 0.46, vowel: 0.50, grit: 0.68, grit_mode: 'wavefold',
        comb: 0.30, comb_hz: 195, disperser: 0.55, ott: 0.64,
        pump: 0.64, pump_rate: '1/2', chop: 0.32, chop_div: '1/16',
        dub_delay: 0.14, delay_div: '1/8T', delay_fb: 0.38,
        cavern: 0.14, width: 0.42, sub_weight: 0.50, mix: 1.0,
        sub_split_hz: 105, apply_to: 'bass_only',
        auto_pump: true, auto_last_upbeat: 1.0, auto_rest: 0.48, auto_return: '1&3',
      },
    },
    {
      id: 'noisia_neuro',
      label: 'Noisia Neuro Reese (Long Sweeps)',
      autoBars: 8,
      autoKnobs: { wobble: true, formant: true, vowel: true, disperser: true },
      cfg: {
        wobble: 0.82, wobble_div: '1/1', wobble_res: 0.62, wobble_shape: 'ramp_up',
        formant: 0.62, vowel: 0.44, grit: 0.48, grit_mode: 'wavefold',
        comb: 0.14, comb_hz: 130, disperser: 0.60, ott: 0.50,
        pump: 0.52, pump_rate: '1/2', chop: 0.0, chop_div: '1/8',
        dub_delay: 0.16, delay_div: '3/16', delay_fb: 0.42,
        cavern: 0.08, width: 0.58, sub_weight: 0.54, mix: 1.0,
        sub_split_hz: 105, apply_to: 'bass_only',
        auto_pump: true, auto_last_upbeat: 0.85, auto_rest: 0.90, auto_return: '1&3',
      },
    },
    {
      id: 'uk_deep_140',
      label: 'Mala / Skream UK Deep 140',
      autoBars: 8,
      autoKnobs: { wobble: true, vowel: true, dub_delay: true, cavern: true },
      cfg: {
        wobble: 0.78, wobble_div: '1/4', wobble_res: 0.48, wobble_shape: 'sine',
        formant: 0.22, vowel: 0.34, grit: 0.18, grit_mode: 'tube',
        comb: 0.0, comb_hz: 120, disperser: 0.0, ott: 0.28,
        pump: 0.50, pump_rate: '1/2', chop: 0.0, chop_div: '1/8',
        dub_delay: 0.24, delay_div: '3/16', delay_fb: 0.48,
        cavern: 0.12, width: 0.22, sub_weight: 0.58, mix: 1.0,
        sub_split_hz: 95, apply_to: 'bass_only',
        auto_pump: true, auto_last_upbeat: 0.80, auto_rest: 0.55, auto_return: '1&3',
      },
    },
    {
      id: 'riddim_metallic',
      label: 'Riddim Bounce (Classic)',
      autoBars: 4,
      autoKnobs: { wobble: true, wobble_res: true, chop: true, comb: true },
      cfg: {
        wobble: 0.88, wobble_div: '1/8', wobble_res: 0.70, wobble_shape: 'square',
        formant: 0.32, vowel: 0.42, grit: 0.24, grit_mode: 'tube',
        comb: 0.20, comb_hz: 175, disperser: 0.0, ott: 0.0,
        pump: 0.60, pump_rate: '1/2', chop: 0.22, chop_div: '1/8',
        dub_delay: 0.12, delay_div: '1/8', delay_fb: 0.36,
        cavern: 0.0, width: 0.20, sub_weight: 0.36, mix: 1.0,
        sub_split_hz: 85, apply_to: 'bass_drums',
        auto_pump: true, auto_last_upbeat: 0.92, auto_rest: 0.12, auto_return: '1&3',
      },
    },
    {
      id: 'melodic_seven_lions',
      label: 'Melodic Bass (Vocal Safe)',
      autoBars: 8,
      autoKnobs: { wobble: true, vowel: true, dub_delay: true, cavern: true },
      cfg: {
        wobble: 0.74, wobble_div: '1/4', wobble_res: 0.46, wobble_shape: 'sine',
        formant: 0.22, vowel: 0.54, grit: 0.12, grit_mode: 'tube',
        comb: 0.0, comb_hz: 135, disperser: 0.0, ott: 0.0,
        pump: 0.52, pump_rate: '1/2', chop: 0.0, chop_div: '1/16',
        dub_delay: 0.18, delay_div: '3/16', delay_fb: 0.44,
        cavern: 0.12, width: 0.24, sub_weight: 0.32, mix: 1.0,
        sub_split_hz: 85, apply_to: 'bass_drums',
        auto_pump: true, auto_last_upbeat: 0.84, auto_rest: 0.20, auto_return: '1&3',
      },
    },
    {
      id: 'halftime_cavern',
      label: 'Half-Time Cavern (Auto)',
      autoBars: 8,
      autoKnobs: { wobble: true, pump: true, dub_delay: true, cavern: true },
      cfg: {
        wobble: 0.78, wobble_div: '1/2', wobble_res: 0.52, wobble_shape: 'ramp_up',
        formant: 0.24, vowel: 0.44, grit: 0.14, grit_mode: 'tube',
        comb: 0.0, comb_hz: 110, disperser: 0.0, ott: 0.0,
        pump: 0.60, pump_rate: '1/2', chop: 0.0, chop_div: '1/8',
        dub_delay: 0.24, delay_div: '3/16', delay_fb: 0.50,
        cavern: 0.16, width: 0.22, sub_weight: 0.36, mix: 1.0,
        sub_split_hz: 85, apply_to: 'bass_drums',
        auto_pump: true, auto_last_upbeat: 0.86, auto_rest: 0.22, auto_return: '1',
      },
    },
    {
      id: 'clean_flat',
      label: 'Clean Flat (Bypass)',
      autoBars: 4,
      autoKnobs: {},
      cfg: {
        wobble: 0.0, wobble_div: '1/1', wobble_res: 0.0, wobble_shape: 'sine',
        formant: 0.0, vowel: 0.45, grit: 0.0, grit_mode: 'tube',
        comb: 0.0, comb_hz: 130, disperser: 0.0, ott: 0.0,
        pump: 0.0, pump_rate: '1/2', chop: 0.0, chop_div: '1/16',
        dub_delay: 0.0, delay_div: '3/16', delay_fb: 0.42,
        cavern: 0.0, width: 0.0, sub_weight: 0.0, mix: 0.0,
        sub_split_hz: 85, apply_to: 'bass_drums',
        auto_pump: false, auto_last_upbeat: 0.90, auto_rest: 0.16, auto_return: '1&3',
      },
    },
  ];

  const KNOBS = [
    { id: 'wobble',     label: 'Wobble',      port: 0,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%`, hasSync: true, syncKey: 'wobble_div', syncOpts: WOBBLE_DIVS, hasAutoCurve: true },
    { id: 'wobble_res', label: 'Wobble Res',  port: 2,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'formant',    label: 'Formant',     port: 3,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'vowel',      label: 'Vowel Morph', port: 4,  min: 0, max: 1, step: 0.01, fmt: v => v < 0.25 ? 'Oo' : v < 0.55 ? 'Ah' : v < 0.8 ? 'Yai' : 'Ee' },
    { id: 'grit',       label: 'Pre-Grit',    port: 5,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'comb',       label: 'Metal Comb',  port: 6,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'disperser',  label: 'Disperser',   port: 7,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'ott',        label: 'OTT Squash',  port: 8,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'pump',       label: 'Half-Time',   port: 9,  min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%`, hasSync: true, syncKey: 'pump_rate', syncOpts: PUMP_RATES },
    { id: 'chop',       label: 'Stutter Chop',port: 10, min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%`, hasSync: true, syncKey: 'chop_div', syncOpts: CHOP_DIVS },
    { id: 'dub_delay',  label: 'Dub Throw',   port: 11, min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%`, hasSync: true, syncKey: 'delay_div', syncOpts: DELAY_DIVS },
    { id: 'cavern',     label: 'Cavern Wash', port: 12, min: 0, max: 1, step: 0.01, fmt: v => `${Math.round(v * 100)}%` },
  ];

  const KNOB_PRESETS = {
    wobble:     [
      { id: 'wub_saw',  label: 'Snappy Wub (1/8)',   set: { wobble: 0.65, wobble_div: '1/8',  wobble_shape: 'saw_down', wobble_res: 0.60 } },
      { id: 'trip_yuh', label: 'Triplet Yuh (1/8T)', set: { wobble: 0.72, wobble_div: '1/8T', wobble_shape: 'ramp_up',  wobble_res: 0.65 } },
      { id: 'deep_sub', label: 'Deep Sine (1/4)',    set: { wobble: 0.56, wobble_div: '1/4',  wobble_shape: 'sine',     wobble_res: 0.42 } },
      { id: 'riddim_sq',label: 'Riddim Square',      set: { wobble: 0.70, wobble_div: '1/8',  wobble_shape: 'square',   wobble_res: 0.70 } },
    ],
    wobble_res: [
      { id: 'smooth', label: 'Warm Peak (35%)',   set: { wobble_res: 0.35 } },
      { id: 'punch',  label: 'Modern Punch (58%)',set: { wobble_res: 0.58 } },
      { id: 'scream', label: 'Acid Scream (82%)', set: { wobble_res: 0.82 } },
    ],
    formant:    [
      { id: 'subtle', label: 'Subtle Throat',     set: { formant: 0.30, vowel: 0.40 } },
      { id: 'yoi',    label: 'Classic YOI Growl', set: { formant: 0.68, vowel: 0.56 } },
      { id: 'monster',label: 'Monster Talk',      set: { formant: 0.86, vowel: 0.45 } },
    ],
    vowel:      [
      { id: 'oo',  label: 'Oo (Dark Sub)',   set: { vowel: 0.15 } },
      { id: 'ah',  label: 'Ah (Open Mid)',   set: { vowel: 0.45 } },
      { id: 'yai', label: 'Yai (Skrillex)',  set: { vowel: 0.68 } },
      { id: 'ee',  label: 'Ee (Bright Bite)',set: { vowel: 0.90 } },
    ],
    grit:       [
      { id: 'tube',     label: 'Tube Growl',     set: { grit: 0.42, grit_mode: 'tube' } },
      { id: 'wavefold', label: 'Metallic Fold',  set: { grit: 0.58, grit_mode: 'wavefold' } },
      { id: 'hard',     label: 'Tearout Clip',   set: { grit: 0.72, grit_mode: 'hard' } },
      { id: 'bitcrush', label: 'Digital Crush',  set: { grit: 0.50, grit_mode: 'bitcrush' } },
    ],
    comb:       [
      { id: 'subtle_ring', label: 'Subtle Ring (110 Hz)', set: { comb: 0.16, comb_hz: 110 } },
      { id: 'riddim_165',  label: 'Riddim Metal (165 Hz)',set: { comb: 0.55, comb_hz: 165 } },
      { id: 'laser_280',   label: 'Laser Screech (280 Hz)',set: { comb: 0.68, comb_hz: 280 } },
    ],
    disperser:  [
      { id: 'tight', label: 'Tight Thwack (30%)', set: { disperser: 0.30 } },
      { id: 'color', label: 'Color Bass (55%)',   set: { disperser: 0.55 } },
      { id: 'laser', label: 'Wet Laser (85%)',    set: { disperser: 0.85 } },
    ],
    ott:        [
      { id: 'glue',  label: 'Parallel Glue (35%)', set: { ott: 0.35 } },
      { id: 'club',  label: 'Festival OTT (55%)',  set: { ott: 0.55 } },
      { id: 'crush', label: 'Tearout Smash (82%)', set: { ott: 0.82 } },
    ],
    pump:       [
      { id: 'ht_half', label: 'Half-Time 1/2 (Beats 1&3)', set: { pump: 0.48, pump_rate: '1/2' } },
      { id: 'club_14', label: '4-on-Floor 1/4',            set: { pump: 0.52, pump_rate: '1/4' } },
      { id: 'fast_18', label: 'Double-Time 1/8',           set: { pump: 0.42, pump_rate: '1/8' } },
    ],
    chop:       [
      { id: 'chop_18',  label: '1/8 Riddim Bounce', set: { chop: 0.45, chop_div: '1/8' } },
      { id: 'chop_18t', label: '1/8T Triplet Roll', set: { chop: 0.58, chop_div: '1/8T' } },
      { id: 'chop_116', label: '1/16 Stutter',      set: { chop: 0.65, chop_div: '1/16' } },
      { id: 'chop_132', label: '1/32 Zipper',       set: { chop: 0.72, chop_div: '1/32' } },
    ],
    dub_delay:  [
      { id: 'throw_316', label: 'Dub Throw 3/16',  set: { dub_delay: 0.24, delay_div: '3/16', delay_fb: 0.50 } },
      { id: 'slap_18',   label: 'Tight 1/8 Bounce',set: { dub_delay: 0.20, delay_div: '1/8',  delay_fb: 0.38 } },
      { id: 'trip_18t',  label: 'Triplet 1/8T',    set: { dub_delay: 0.28, delay_div: '1/8T', delay_fb: 0.56 } },
    ],
    cavern:     [
      { id: 'room',     label: 'Tight Club Room',  set: { cavern: 0.14 } },
      { id: 'predrop',  label: 'Pre-Drop Cliff',   set: { cavern: 0.62 } },
      { id: 'abyss',    label: 'Infinite Abyss',   set: { cavern: 0.88 } },
    ],
  };

  const PADS = [
    { id: 'pad_116',    key: '1', label: '1/16 Roll',     patch: { wobble: 0.92, wobble_div: '1/16', auto_pump: false } },
    { id: 'pad_18t',    key: '2', label: '1/8T Growl',    patch: { wobble: 0.88, wobble_div: '1/8T', formant: 0.82, auto_pump: false } },
    { id: 'pad_comb',   key: '3', label: 'Metal Rise',    patch: { comb: 0.78, comb_hz: 240, disperser: 0.75 } },
    { id: 'pad_cavern', key: '4', label: 'Pre-Drop Wash', patch: { cavern: 0.88, dub_delay: 0.55, delay_fb: 0.76, sub_weight: 0.0 } },
    { id: 'pad_chop',   key: '5', label: '1/16 Chop',     patch: { chop: 0.85, chop_div: '1/16' } },
    { id: 'pad_subkill',key: '6', label: 'Sub Cut',       patch: { sub_weight: 0.0, wobble: 0.15 } },
    { id: 'pad_throw',  key: '7', label: 'Dub Throw',     patch: { dub_delay: 0.72, delay_div: '3/16', delay_fb: 0.78 } },
    { id: 'pad_ott',    key: '8', label: 'OTT Smash',     patch: { ott: 0.92, grit: 0.80, grit_mode: 'wavefold' } },
  ];

  const state = Object.assign({
    enabled: false, // Default OFF when importing songs — user must enable Dubstep Mode to activate FX
    preset: 'instant_dubstep',
    bus: 'bass',    // Default to Bass track/bus so Drums & Vocals stay 100% untouched (falls back to Master Bass-Only if no Bass track)
    connected: false,
    bpm: 140,
    enabledKnobs: {},
    autoKnobs: { wobble: true, formant: true, vowel: true, comb: false, ott: false },
    knobSpeeds: {},
    knobLimits: {},
    knobWet: {},
    activePads: {},
    _padSnap: null,
    _liveBeat: 0,
    _liveDiv: '1/1',
  }, PRESETS[0].cfg);

  const link = { trackId: null, pluginIndex: null, portMap: null, syncing: false };
  let advPop = null;
  let _closeAdvPop = null;
  let rafId = null;

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  function isKnobEnabled(id) { return state.enabledKnobs[id] !== false; }

  function getKnobLimits(specOrId) {
    const spec = typeof specOrId === 'string' ? KNOBS.find(x => x.id === specOrId) : specOrId;
    if (!spec) return { min: 0, max: 1, isCustom: false };
    const raw = state.knobLimits[spec.id];
    const lo = raw && Number.isFinite(+raw.min) ? clamp(+raw.min, spec.min, spec.max - 0.04) : spec.min;
    const hi = raw && Number.isFinite(+raw.max) ? clamp(+raw.max, lo + 0.04, spec.max) : spec.max;
    return { min: +lo.toFixed(2), max: +hi.toFixed(2), isCustom: lo > spec.min + 1e-4 || hi < spec.max - 1e-4 };
  }

  function setKnobLimits(id, lo, hi) {
    const spec = KNOBS.find(x => x.id === id);
    if (!spec) return;
    const nLo = +clamp(lo, spec.min, spec.max - 0.04).toFixed(2);
    const nHi = +clamp(hi, nLo + 0.04, spec.max).toFixed(2);
    if (nLo <= spec.min + 1e-4 && nHi >= spec.max - 1e-4) delete state.knobLimits[id];
    else state.knobLimits[id] = { min: nLo, max: nHi };
    state[id] = clamp(state[id], nLo, nHi);
    pushState();
    render();
  }

  function autoWobbleDivIndex(beat) {
    const baseIdx = Math.max(0, WOBBLE_DIVS.indexOf(state.wobble_div));
    const barBeat = ((beat % 4) + 4) % 4;
    const cycleBeats = state.auto_return === '1' ? 4 : 2;
    const cycIdx = Math.floor(beat / cycleBeats);
    const ph = ((beat % cycleBeats) + cycleBeats) % cycleBeats / cycleBeats;
    const h1 = Math.abs(Math.sin(cycIdx * 127.1 + 311.7) * 43758.5453) % 1;
    const h2 = Math.abs(Math.sin(cycIdx * 269.5 + 183.3) * 43758.5453) % 1;

    if (ph < 0.22) return 0; // 1/1 downbeat lock
    if (barBeat >= 3.0 && barBeat < 3.92 && state.auto_last_upbeat > 0.05) {
      const surge = (barBeat - 3.0) / 0.92;
      return Math.max(baseIdx, Math.min(7, Math.round(4 + surge * state.auto_last_upbeat * 3)));
    }
    if (h1 < state.auto_rest || ph > 0.92) return 0;
    const u = (ph - 0.22) / 0.70;
    const curve = Math.sin(u * Math.PI);
    const maxIdx = Math.min(7, Math.max(baseIdx, Math.round(3 + state.auto_last_upbeat * (2.5 + 1.5 * h2))));
    return clamp(Math.round(curve * maxIdx), 0, 7);
  }

  /* ── Engine Link (HypnoMix Dubstep Lua DSP plugin via HX.mcp) ── */
  function sess() { return HX.S && HX.S.session; }
  function mcpAlive() { return !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function'); }

  function busTracks(busId) {
    const s = sess();
    if (!s) return [];
    if (busId === 'master') return s.master ? [s.master] : [];
    const re = busId === 'bass' ? /bass|sub|808/i : busId === 'drums' ? /drum|perc|kick/i : /music|synth|inst/i;
    const active = (s.tracks || []).filter(t => t && !t.isMaster && !t.isReturn && !t.mute && !t.muted && re.test(t.name || ''));
    if (!active.length) return s.master ? [s.master] : [];
    const grp = active.find(t => t.isGroup || /bus|group/i.test(t.name || ''));
    if (grp) return [grp];
    // Prefer melodic/mid bass tracks before pure sub-bass tracks, and attach to all active matching tracks (up to 4)
    const sorted = active.slice().sort((a, b) => {
      const aSub = /\bsub\b|sub_bass/i.test(a.name || '') ? 1 : 0;
      const bSub = /\bsub\b|sub_bass/i.test(b.name || '') ? 1 : 0;
      return aSub - bSub;
    });
    return sorted.slice(0, 4);
  }
  function busTrack(busId) {
    return busTracks(busId)[0] || null;
  }

  function effectiveApplyToIdx(targetTrack) {
    const tr = targetTrack || busTrack(state.bus);
    // On an isolated Bass track, apply to the full bass band (drums & vocals are on other tracks).
    // On Master (including when all bass tracks are muted and we fell back to Master), keep Bass Only (<260Hz) or Bass+Drums so vocals stay clean!
    if (tr && !tr.isMaster && state.bus === 'bass' && (state.apply_to === 'bass_drums' || state.apply_to === 'bass_only')) {
      return 0; // full band on the isolated Bass track!
    }
    if (tr && tr.isMaster && state.bus === 'bass') {
      return 2; // Bass Only (<260 Hz) when Bass mode falls back to Master!
    }
    return (APPLY_TARGETS.find(x => x.id === state.apply_to) || APPLY_TARGETS[0]).idx;
  }

  function effectiveVal(id) {
    if (!isKnobEnabled(id)) return 0;
    const wet = state.knobWet[id] != null ? state.knobWet[id] : 1.0;
    return clamp((+state[id] || 0) * wet, 0, 1);
  }

  function buildPortValues(targetTrack) {
    const applyIdx = effectiveApplyToIdx(targetTrack);
    const shapeIdx = (WOBBLE_SHAPES.find(x => x.id === state.wobble_shape) || WOBBLE_SHAPES[1]).idx;
    const gritIdx = (GRIT_MODES.find(x => x.id === state.grit_mode) || GRIT_MODES[0]).idx;
    return [
      effectiveVal('wobble'),
      Math.max(0, WOBBLE_DIVS.indexOf(state.wobble_div)),
      effectiveVal('wobble_res'),
      effectiveVal('formant'),
      effectiveVal('vowel'),
      effectiveVal('grit'),
      effectiveVal('comb'),
      effectiveVal('disperser'),
      effectiveVal('ott'),
      effectiveVal('pump'),
      effectiveVal('chop'),
      effectiveVal('dub_delay'),
      effectiveVal('cavern'),
      clamp(+state.width || 0, 0, 1),
      clamp(+state.sub_weight || 0, 0, 1),
      clamp(+state.mix || 0, 0, 1),
      clamp(+state.sub_split_hz || 125, 70, 200),
      applyIdx,
      shapeIdx,
      gritIdx,
      clamp(+state.comb_hz || 130, 45, 420),
      Math.max(0, PUMP_RATES.indexOf(state.pump_rate)),
      Math.max(0, CHOP_DIVS.indexOf(state.chop_div)),
      Math.max(0, DELAY_DIVS.indexOf(state.delay_div)),
      clamp(+state.delay_fb || 0.44, 0, 0.88),
      clamp(+(sess() && sess().bpm) || state.bpm || 140, 60, 220),
      state.auto_pump ? 1 : 0,
      clamp(+state.auto_last_upbeat || 0.9, 0, 1),
      clamp(+state.auto_rest || 0.60, 0, 1),
      state.auto_return === '1' ? 1 : 0,
    ];
  }

  async function pushState() {
    const targets = (link.targets && link.targets.length)
      ? link.targets
      : (link.trackId != null && link.pluginIndex != null ? [{ trackId: link.trackId, pluginIndex: link.pluginIndex, track: busTrack(state.bus), sent: link.sent || (link.sent = {}) }] : []);
    if (!state.connected || !mcpAlive() || !targets.length) return;
    for (const tgt of targets) {
      const vals = buildPortValues(tgt.track);
      if (!tgt.sent) tgt.sent = {};
      for (let i = 0; i < vals.length; i++) {
        if (tgt.sent[i] === vals[i]) continue;
        tgt.sent[i] = vals[i];
        try {
          await HX.mcp.call('plugin_set_parameter_by_index_value', {
            id: tgt.trackId,
            pluginIndex: tgt.pluginIndex,
            parameterIndex: i,
            value: vals[i],
          });
        } catch (_) {}
      }
    }
  }

  async function attachToEngine() {
    if (!state.enabled) {
      render();
      return;
    }
    if (link.syncing || !mcpAlive()) {
      state.connected = false;
      render();
      return;
    }
    link.syncing = true;
    try {
      const targetsList = busTracks(state.bus);
      if (!targetsList.length) { state.connected = false; return; }
      const avail = await HX.mcp.call('plugin_list_available', {});
      const list = (avail && avail.plugins) || (Array.isArray(avail) ? avail : []);
      const found = list.find(p => p && (p.name === PLUGIN_NAME || p.displayName === PLUGIN_NAME));
      if (!found) {
        state.connected = false;
        if (HX.toast) HX.toast('HypnoMix Dubstep Lua script not found in engine — restart engine to scan scripts.', 3200);
        return;
      }
      // First disable any stale Dubstep instances on tracks we are no longer targeting (e.g. muted bass track!)
      await disableAllDubstepPlugins();
      link.bypassedOthers = link.bypassedOthers || [];
      const attached = [];
      for (const tr of targetsList) {
        const info = await HX.mcp.call('track_get_info', { id: tr.id });
        const chain = (info && info.plugins) || [];
        /* Auto-bypass HypnoMix Entrancer & Turnaround on the same bus while Dubstep Mode is active */
        for (const other of chain) {
          if (!other || !other.active) continue;
          const oname = String(other.displayName || other.name || '');
          if (/hypnomix\s+(entrancer|turnaround)/i.test(oname)) {
            try {
              await HX.mcp.call('plugin_set_enabled', { id: tr.id, pluginIndex: other.index, enabled: false });
              link.bypassedOthers.push({ trackId: tr.id, pluginIndex: other.index, name: oname });
            } catch (_) {}
          }
        }
        let here = chain.find(x => x && ((x.displayName || x.name) === PLUGIN_NAME || x.name === PLUGIN_NAME));
        let pIdx = here && typeof here.index === 'number' ? here.index : null;
        if (pIdx != null && (!link._freshIds || !link._freshIds[tr.id])) {
          try {
            await HX.mcp.call('plugin_remove', { id: tr.id, pluginIndex: pIdx });
            pIdx = null;
            here = null;
          } catch (_) {}
        }
        if (pIdx == null) {
          let a;
          try {
            a = await HX.mcp.call('plugin_add_by_plugin_id', { id: tr.id, pluginId: found.pluginId || found.id });
          } catch (_) {
            a = await HX.mcp.call('plugin_add_by_unique_id', { id: tr.id, uniqueId: found.uniqueId, type: 'lua' });
          }
          pIdx = a && typeof a.pluginIndex === 'number' ? a.pluginIndex : null;
          if (pIdx == null) {
            const info2 = await HX.mcp.call('track_get_info', { id: tr.id });
            const here2 = ((info2 && info2.plugins) || []).filter(x => x && ((x.displayName || x.name) === PLUGIN_NAME || x.name === PLUGIN_NAME)).pop();
            if (here2 && typeof here2.index === 'number') pIdx = here2.index;
          }
          if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(tr.id, 0);
          if (HX.emit) { HX.emit('devices', tr.id); HX.emit('session-light'); }
        }
        if (pIdx != null) {
          // Ensure HypnoMix Dubstep ALWAYS sits BEFORE any end-of-chain mastering plugin (a mastering suite, a limiter, etc.) on Master!
          if (tr.isMaster) {
            try {
              const info3 = await HX.mcp.call('track_get_info', { id: tr.id });
              const c3 = (info3 && info3.plugins) || [];
              const lim = c3.find(x => x && typeof x.index === 'number' && x.index < pIdx && /\b(pro-?l|limiter|maximizer|l[123]\b|weiss|fg-?x|invisible|loudmax|tr5\s+one|master\s*plan)\b/i.test(String(x.displayName || x.name || '')) || (HX.lowLatency && HX.lowLatency.isMasterSuite && HX.lowLatency.isMasterSuite(x.displayName || x.name)));
              if (lim) {
                await HX.mcp.call('plugin_reorder', { id: tr.id, fromIndex: pIdx, toIndex: lim.index });
                pIdx = lim.index;
                if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(tr.id, 0);
                if (HX.emit) { HX.emit('devices', tr.id); HX.emit('session-light'); }
              }
            } catch (_) {}
          }
          try { await HX.mcp.call('plugin_set_enabled', { id: tr.id, pluginIndex: pIdx, enabled: true }); } catch (_) {}
          link._freshIds = link._freshIds || {};
          link._freshIds[tr.id] = true;
          attached.push({ trackId: tr.id, trackName: tr.name || state.bus, pluginIndex: pIdx, track: tr, sent: {} });
        }
      }
      if (attached.length) {
        link.targets = attached;
        link.trackId = attached[0].trackId;
        link.trackName = attached.length > 1
          ? `${attached.length} Bass tracks`
          : (attached[0].track && attached[0].track.isMaster && state.bus === 'bass' ? 'Master (Bass <260Hz)' : attached[0].trackName);
        link.pluginIndex = attached[0].pluginIndex;
        link.sent = attached[0].sent;
        state.connected = true;
        if (HX.toast) HX.toast(`Dubstep Mode ON → ${link.trackName}`, 2400);
        await pushState();
      } else {
        link.targets = [];
        state.connected = false;
      }
    } catch (e) {
      state.connected = false;
      if (HX.log) HX.log('err', 'Dubstep Mode engine · ' + (e && e.message || e));
    } finally {
      link.syncing = false;
      render();
    }
  }

  async function disableAllDubstepPlugins() {
    if (!mcpAlive()) return;
    const s = sess();
    const all = [];
    if (s && s.master) all.push(s.master);
    if (s && Array.isArray(s.tracks)) s.tracks.forEach(t => { if (t) all.push(t); });
    for (const tr of all) {
      const hasCached = Array.isArray(tr.devices) && tr.devices.some(d => d && /hypnomix\s+dubstep/i.test(String(d.name || '')));
      if (!hasCached && !tr.isMaster && tr.id !== link.trackId) continue;
      try {
        const info = await HX.mcp.call('track_get_info', { id: tr.id });
        for (const p of ((info && info.plugins) || [])) {
          if (p && p.active && /hypnomix\s+dubstep/i.test(String(p.displayName || p.name || ''))) {
            await HX.mcp.call('plugin_set_enabled', { id: tr.id, pluginIndex: p.index, enabled: false }).catch(() => {});
          }
        }
      } catch (_) {}
    }
  }

  async function restoreBypassedOthers() {
    if (!mcpAlive()) return;
    await disableAllDubstepPlugins();
    const list = (link.bypassedOthers || []).slice();
    link.bypassedOthers = [];
    const djIsOn = !!(HX.djState && HX.djState.djEnabled);
    for (const o of list) {
      if (/entrancer/i.test(o.name || '') && !djIsOn) continue;
      try { await HX.mcp.call('plugin_set_enabled', { id: o.trackId, pluginIndex: o.pluginIndex, enabled: true }); } catch (_) {}
    }
  }

  /* ── Preset & Pad Actions ── */
  function snapshotAutoBase() {
    state._autoBase = {};
    KNOBS.forEach(k => { state._autoBase[k.id] = +state[k.id] || 0; });
    state._autoStartedAt = performance.now();
  }

  function applyPreset(presetId) {
    const p = PRESETS.find(x => x.id === presetId);
    if (!p) return;
    state.preset = p.id;
    Object.assign(state, p.cfg);
    state.autoBars = p.autoBars || 4;
    state.autoKnobs = Object.assign({}, p.autoKnobs || {});
    snapshotAutoBase();
    pushState();
    render();
    if (HX.toast) HX.toast(`Dubstep Automation Preset: ${p.label}`, 1600);
  }

  function engagePad(pad, down) {
    if (down) {
      if (!state._padSnap) {
        state._padSnap = {};
        Object.keys(PRESETS[0].cfg).forEach(k => { state._padSnap[k] = state[k]; });
      }
      state.activePads[pad.id] = true;
      Object.assign(state, pad.patch);
    } else {
      delete state.activePads[pad.id];
      if (!Object.keys(state.activePads).length && state._padSnap) {
        Object.assign(state, state._padSnap);
        state._padSnap = null;
      }
    }
    pushState();
    render();
  }

  /* ── Per-Knob Advanced Pop-out Menu (Right-click or top-right ⚙ button) ── */
  function closeAdvPop() {
    if (_closeAdvPop) { _closeAdvPop(); _closeAdvPop = null; }
    if (advPop) { advPop.remove(); advPop = null; }
  }

  function openKnobAdv(k, anchor) {
    closeAdvPop();
    const h = HX.h;
    const lim = getKnobLimits(k);
    const kPresets = KNOB_PRESETS[k.id] || [];
    const wet = state.knobWet[k.id] != null ? state.knobWet[k.id] : 1.0;
    const spd = state.knobSpeeds[k.id] || 1.0;

    const sections = [];

    // 1. Per-knob Presets
    if (kPresets.length) {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Knob Presets'),
        h('div.dub-adv-pills', null, kPresets.map(pr =>
          h('button.dub-pill', {
            type: 'button',
            onclick: () => { Object.assign(state, pr.set); pushState(); render(); openKnobAdv(k, anchor); },
          }, pr.label)))));
    }

    // 2. Per-knob Wet/Dry
    sections.push(h('div.dub-adv-sec', null,
      h('div.dub-adv-row', null,
        h('span.dub-adv-lbl', null, 'Wet / Dry'),
        h('span.mono', { id: 'dubAdvWetVal' }, `${Math.round(wet * 100)}%`)),
      h('input.dub-adv-rng', {
        type: 'range', min: '0', max: '1', step: '0.01', value: String(wet),
        oninput: (e) => {
          state.knobWet[k.id] = +e.target.value;
          const v = document.getElementById('dubAdvWetVal');
          if (v) v.textContent = `${Math.round(state.knobWet[k.id] * 100)}%`;
          pushState();
        },
      })));

    // 3. Time Sync / Division Pills
    if (k.hasSync && k.syncOpts) {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Tempo Division'),
        h('div.dub-adv-pills', null, k.syncOpts.map(d =>
          h('button', {
            type: 'button',
            class: 'dub-pill' + (state[k.syncKey] === d ? ' on' : ''),
            onclick: () => { state[k.syncKey] = d; pushState(); render(); openKnobAdv(k, anchor); },
          }, d)))));
    }

    // 4. Knob-specific DSP character options
    if (k.id === 'wobble') {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Wobble LFO Shape'),
        h('div.dub-adv-pills', null, WOBBLE_SHAPES.map(sh =>
          h('button', {
            type: 'button',
            class: 'dub-pill' + (state.wobble_shape === sh.id ? ' on' : ''),
            onclick: () => { state.wobble_shape = sh.id; pushState(); render(); openKnobAdv(k, anchor); },
          }, sh.label)))));
    }
    if (k.id === 'grit') {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Grit Character'),
        h('div.dub-adv-pills', null, GRIT_MODES.map(gm =>
          h('button', {
            type: 'button',
            class: 'dub-pill' + (state.grit_mode === gm.id ? ' on' : ''),
            onclick: () => { state.grit_mode = gm.id; pushState(); render(); openKnobAdv(k, anchor); },
          }, gm.label)))));
    }
    if (k.id === 'comb') {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-row', null,
          h('span.dub-adv-lbl', null, 'Comb Pitch (Hz)'),
          h('span.mono', { id: 'dubAdvCombHz' }, `${Math.round(state.comb_hz)} Hz`)),
        h('input.dub-adv-rng', {
          type: 'range', min: '45', max: '420', step: '1', value: String(state.comb_hz),
          oninput: (e) => {
            state.comb_hz = +e.target.value;
            const v = document.getElementById('dubAdvCombHz');
            if (v) v.textContent = `${Math.round(state.comb_hz)} Hz`;
            pushState();
          },
        })));
    }
    if (k.id === 'dub_delay') {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-row', null,
          h('span.dub-adv-lbl', null, 'Delay Feedback'),
          h('span.mono', { id: 'dubAdvFbVal' }, `${Math.round(state.delay_fb * 100)}%`)),
        h('input.dub-adv-rng', {
          type: 'range', min: '0', max: '0.88', step: '0.01', value: String(state.delay_fb),
          oninput: (e) => {
            state.delay_fb = +e.target.value;
            const v = document.getElementById('dubAdvFbVal');
            if (v) v.textContent = `${Math.round(state.delay_fb * 100)}%`;
            pushState();
          },
        })));
    }

    // 5. Rhythmic Auto Pump Settings (Downbeat 1/1 -> Last Upbeat Surge)
    if (k.hasAutoCurve) {
      sections.push(h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Rhythmic Auto Pump (1/1 Downbeat → Upbeat Surge)'),
        h('div.dub-adv-row', null,
          h('span', null, 'Last Upbeat Push'),
          h('span.mono', { id: 'dubAdvPush' }, `${Math.round(state.auto_last_upbeat * 100)}%`)),
        h('input.dub-adv-rng', {
          type: 'range', min: '0', max: '1', step: '0.01', value: String(state.auto_last_upbeat),
          oninput: (e) => {
            state.auto_last_upbeat = +e.target.value;
            const v = document.getElementById('dubAdvPush');
            if (v) v.textContent = `${Math.round(state.auto_last_upbeat * 100)}%`;
            pushState();
          },
        }),
        h('div.dub-adv-row', null,
          h('span', null, '1/1 Rest Amount'),
          h('span.mono', { id: 'dubAdvRest' }, `${Math.round(state.auto_rest * 100)}%`)),
        h('input.dub-adv-rng', {
          type: 'range', min: '0', max: '0.85', step: '0.01', value: String(state.auto_rest),
          oninput: (e) => {
            state.auto_rest = +e.target.value;
            const v = document.getElementById('dubAdvRest');
            if (v) v.textContent = `${Math.round(state.auto_rest * 100)}%`;
            pushState();
          },
        }),
        h('div.dub-adv-pills', { style: { marginTop: '6px' } },
          h('button', {
            type: 'button',
            class: 'dub-pill' + (state.auto_return === '1&3' ? ' on' : ''),
            onclick: () => { state.auto_return = '1&3'; pushState(); openKnobAdv(k, anchor); },
          }, 'Return 1/1: Beats 1 & 3'),
          h('button', {
            type: 'button',
            class: 'dub-pill' + (state.auto_return === '1' ? ' on' : ''),
            onclick: () => { state.auto_return = '1'; pushState(); openKnobAdv(k, anchor); },
          }, 'Return 1/1: Beat 1'))));
    }

    // 6. Min/Max Arc Limits & Auto Speed
    sections.push(h('div.dub-adv-sec', null,
      h('div.dub-adv-row', null,
        h('span.dub-adv-lbl', null, 'Arc Limits (Min – Max)'),
        h('button.dub-pill', { type: 'button', onclick: () => { setKnobLimits(k.id, k.min, k.max); openKnobAdv(k, anchor); } }, 'Reset')),
      h('div.dub-adv-row', { style: { gap: '8px' } },
        h('input.dub-adv-num', {
          type: 'number', min: '0', max: '96', value: String(Math.round(lim.min * 100)),
          onchange: (e) => setKnobLimits(k.id, (+e.target.value || 0) / 100, lim.max),
        }),
        h('span', null, 'to'),
        h('input.dub-adv-num', {
          type: 'number', min: '4', max: '100', value: String(Math.round(lim.max * 100)),
          onchange: (e) => setKnobLimits(k.id, lim.min, (+e.target.value || 100) / 100),
        }),
        h('span', null, '%')),
      h('div.dub-adv-row', { style: { marginTop: '6px' } },
        h('span.dub-adv-lbl', null, 'Auto Speed'),
        h('span.mono', { id: 'dubAdvSpd' }, `${spd.toFixed(2).replace(/\.00$/, '')}×`)),
      h('input.dub-adv-rng', {
        type: 'range', min: '0.25', max: '4', step: '0.05', value: String(spd),
        oninput: (e) => {
          state.knobSpeeds[k.id] = +e.target.value;
          const v = document.getElementById('dubAdvSpd');
          if (v) v.textContent = `${state.knobSpeeds[k.id].toFixed(2).replace(/\.00$/, '')}×`;
        },
      })));

    const pop = h('div.dj-edit-pop.dub-adv-pop', { role: 'dialog', 'aria-label': `${k.label} Advanced Settings` },
      h('div.dj-edit-head', null,
        h('b', null, `${k.label} · Advanced & Presets`),
        h('button.dj-edit-close', { type: 'button', 'aria-label': 'Close', onclick: closeAdvPop }, '×')),
      ...sections);
    pop.addEventListener('pointerdown', e => e.stopPropagation());
    document.body.appendChild(pop);
    advPop = pop;

    if (anchor && anchor.getBoundingClientRect) {
      const r = anchor.getBoundingClientRect();
      const pw = 310, ph = pop.offsetHeight || 320;
      const left = clamp(r.left, 10, Math.max(10, window.innerWidth - pw - 10));
      const top = (r.bottom + ph + 10 <= window.innerHeight) ? r.bottom + 6 : Math.max(10, r.top - ph - 6);
      pop.style.left = left + 'px';
      pop.style.top = top + 'px';
    }
    const onOut = (ev) => { if (advPop && !advPop.contains(ev.target)) closeAdvPop(); };
    const onEsc = (ev) => { if (ev.key === 'Escape' && advPop) { ev.preventDefault(); closeAdvPop(); } };
    _closeAdvPop = () => { document.removeEventListener('pointerdown', onOut); document.removeEventListener('keydown', onEsc, true); };
    document.addEventListener('keydown', onEsc, true);
    setTimeout(() => { if (advPop) document.addEventListener('pointerdown', onOut); }, 0);
  }

  /* ── SVG Rotary Knob with Draggable Min/Max Arc Limits ── */
  function makeKnobDial(k) {
    const h = HX.h;
    const lim = getKnobLimits(k);
    const val = clamp(+state[k.id] || 0, lim.min, lim.max);
    const norm = (val - k.min) / (k.max - k.min);
    const deg = -135 + norm * 270;
    const dial = h('div.dub-dial', {
      title: `${k.label}: ${k.fmt(val)} · Drag vertically · Double-click to reset · Right-click for Advanced & Presets`,
      onpointerdown: (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        const startY = e.clientY;
        const startVal = +state[k.id] || 0;
        const move = (ev) => {
          const sens = ev.shiftKey ? 0.0018 : 0.0055;
          const next = clamp(startVal + (startY - ev.clientY) * sens, lim.min, lim.max);
          state[k.id] = +next.toFixed(2);
          if (state._autoBase) state._autoBase[k.id] = state[k.id];
          pushState();
          render();
        };
        const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
      },
      ondblclick: (e) => {
        e.stopPropagation();
        const def = PRESETS[0].cfg[k.id] ?? 0;
        state[k.id] = clamp(def, lim.min, lim.max);
        pushState();
        render();
      },
    },
      h('div.dub-dial-ring', { style: { '--deg': deg + 'deg', '--norm': String(norm), '--min-n': String(lim.min), '--max-n': String(lim.max) } },
        h('div.dub-dial-needle', null)));
    return dial;
  }

  async function setEnabled(on) {
    const next = on == null ? !state.enabled : !!on;
    state.enabled = next;
    if (next) {
      await disableAllDubstepPlugins();
      await attachToEngine();
      if (state.connected && mcpAlive() && link.trackId != null && link.pluginIndex != null) {
        try { await HX.mcp.call('plugin_set_enabled', { id: link.trackId, pluginIndex: link.pluginIndex, enabled: true }); } catch (_) {}
        await pushState();
      }
      const tr = busTrack(state.bus);
      if (HX.toast) HX.toast(`Dubstep Mode ON (${tr ? tr.name : state.bus})`, 2000);
    } else {
      await restoreBypassedOthers();
      if (HX.toast) HX.toast('Dubstep Mode OFF (all instances bypassed)', 1600);
    }
    render();
  }

  /* ── Live Beat / Division Ticker & Preset-Driven Knob Automation Loop ── */
  function startBeatLoop() {
    if (rafId) return;
    let lastTs = performance.now();
    let lastPushMs = 0;
    const tick = (ts) => {
      rafId = requestAnimationFrame(tick);
      if (!(HX.S && HX.S.ui && HX.S.ui.view === 'dj' && HX.djRackMode === 'dubstep')) return;
      const dt = Math.min(0.1, (ts - lastTs) / 1000);
      lastTs = ts;
      const bpm = (sess() && sess().bpm) || state.bpm || 140;
      const playing = !!(HX.S && HX.S.transport && HX.S.transport.playing);
      if (playing && HX.S.transport && Number.isFinite(HX.S.transport.beat)) {
        state._liveBeat = HX.S.transport.beat;
      } else {
        state._liveBeat = (state._liveBeat + dt * (bpm / 60)) % 64;
      }
      const divIdx = state.auto_pump ? autoWobbleDivIndex(state._liveBeat) : Math.max(0, WOBBLE_DIVS.indexOf(state.wobble_div));
      const divLabel = WOBBLE_DIVS[divIdx];
      state._liveDiv = divLabel;
      const badge = document.getElementById('dubLiveDiv');
      if (badge) badge.textContent = divLabel;
      const beatNum = Math.floor(((state._liveBeat % 4) + 4) % 4) + 1;
      for (let b = 1; b <= 4; b++) {
        const el = document.getElementById('dubBeat_' + b);
        if (el) el.classList.toggle('active', b === beatNum);
      }

      /* Preset-Driven Knob Automation: moves Auto-enabled knobs smoothly in 4/8-bar dubstep phrases! */
      if (state.auto_pump && !Object.keys(state.activePads).length) {
        if (!state._autoBase) snapshotAutoBase();
        const elapsed = Math.max(0, ts - (state._autoStartedAt || ts));
        const env = Math.min(1, elapsed / 1500);
        const smoothEnv = env * env * (3 - 2 * env);
        const cycleBeats = Math.max(4, (state.autoBars || 4) * 4);
        const barBeat = ((state._liveBeat % 4) + 4) % 4;
        const beat4Surge = barBeat >= 3.0 ? Math.sin(((barBeat - 3.0) / 1.0) * Math.PI) : 0;
        let moved = false;
        KNOBS.forEach((k, idx) => {
          if (!state.autoKnobs[k.id] || !isKnobEnabled(k.id)) return;
          const lim = getKnobLimits(k);
          const spd = state.knobSpeeds[k.id] || 1.0;
          const effCycle = Math.max(2, cycleBeats / spd);
          const ph = (2 * Math.PI * (state._liveBeat / effCycle)) + idx * 1.1;
          const wave = 0.5 - 0.5 * Math.cos(ph);
          const base = (state._autoBase && typeof state._autoBase[k.id] === 'number') ? state._autoBase[k.id] : (+state[k.id] || 0);
          const span = Math.max(0.14, Math.min(0.32, base * 0.45 + 0.12));
          const lo = lim.isCustom ? lim.min : clamp(base - span * 0.65, 0.04, 0.92);
          const hi = lim.isCustom ? lim.max : clamp(base + span * 0.65, lo + 0.08, 0.96);
          const target = clamp(lo + (hi - lo) * wave + beat4Surge * 0.12, lim.min, lim.max);
          const nextVal = +(clamp(base + (target - base) * smoothEnv, lim.min, lim.max)).toFixed(2);
          if (Math.abs((+state[k.id] || 0) - nextVal) >= 0.01) {
            state[k.id] = nextVal;
            moved = true;
            const card = document.querySelector(`[data-dub-knob="${k.id}"]`);
            if (card) {
              const vEl = card.querySelector('.dj-knob-val');
              if (vEl) vEl.textContent = k.fmt(nextVal);
              const ring = card.querySelector('.dub-dial-ring');
              if (ring) ring.style.setProperty('--deg', (-135 + nextVal * 270) + 'deg');
            }
          }
        });
        if (moved && state.enabled && ts - lastPushMs >= 90) {
          lastPushMs = ts;
          pushState();
        }
      }
    };
    rafId = requestAnimationFrame(tick);
  }

  let _hostRoot = null;
  let _onSwitchToDj = null;

  /* ── Main Render ── */
  function render() {
    const root = _hostRoot || document.getElementById('viewDj');
    if (!root || !HX.h || HX.djRackMode !== 'dubstep') return;
    const h = HX.h;

    const modeSeg = h('div.dj-mode-seg', { role: 'group', 'aria-label': 'DJ Rack Mode' },
      h('button#djModeBtnDj', {
        type: 'button',
        onclick: () => { restoreBypassedOthers(); if (_onSwitchToDj) _onSwitchToDj('dj'); },
      }, 'DJ'),
      h('button#djModeBtnDubstep', {
        type: 'button',
        class: 'active',
        'aria-pressed': 'true',
      }, '⚡ Dubstep'));

    const topBar = h('div.dj-top.dub-top', null,
      h('div.dj-top-left', null,
        modeSeg,
        h('button', {
          id: 'dubPowerToggle',
          type: 'button',
          class: 'dj-power-btn' + (state.enabled ? ' on' : ''),
          'aria-pressed': String(!!state.enabled),
          title: state.enabled ? 'Dubstep Mode is ON — click to bypass and save CPU' : 'Dubstep Mode is OFF by default — click to enable Dubstep FX',
          onclick: () => setEnabled(!state.enabled),
        }, h('span.dj-power-dot', { 'aria-hidden': 'true' }), state.enabled ? 'Dubstep: ON' : 'Dubstep: OFF'),
        h('span.dj-title.dub-title', null, 'Dubstep Mode'),
        h('span', {
          class: 'dub-status ' + (state.enabled && state.connected ? 'on' : ''),
          style: { cursor: state.connected ? 'default' : 'pointer' },
          title: !state.enabled ? 'Turn Dubstep ON to link HypnoMix Dubstep to the live engine' : (state.connected ? `Connected to ${PLUGIN_NAME}` : 'Click to link HypnoMix Dubstep to the live engine'),
          onclick: () => { if (!state.enabled) setEnabled(true); else if (!state.connected) attachToEngine(); },
        }, !state.enabled ? 'Bypassed (OFF)' : (state.connected ? `Linked · ${link.trackName || state.bus}` : 'Click to Link Engine')),
        h('select.dj-preset-sel', {
          id: 'dubPresetSel',
          'aria-label': 'Dubstep Preset',
          onchange: (e) => applyPreset(e.target.value),
        }, PRESETS.map(p => h('option', { value: p.id, selected: state.preset === p.id }, p.label))),
        h('select.dj-bus-sel', {
          id: 'dubBusSel',
          'aria-label': 'Target Bus',
          onchange: async (e) => {
            state.bus = e.target.value;
            await disableAllDubstepPlugins();
            if (state.enabled) await attachToEngine();
            render();
          },
        }, [
          h('option', { value: 'master', selected: state.bus === 'master' }, 'Bus: Master'),
          h('option', { value: 'bass',   selected: state.bus === 'bass' },   'Bus: Bass'),
          h('option', { value: 'drums',  selected: state.bus === 'drums' },  'Bus: Drums'),
          h('option', { value: 'music',  selected: state.bus === 'music' },  'Bus: Music'),
        ])),
      h('div.dj-top-right', null,
        h('button', {
          id: 'dubAutoToggle',
          type: 'button',
          class: 'dj-keeplows' + (state.auto_pump ? ' on' : ''),
          'aria-pressed': String(!!state.auto_pump),
          title: 'Rhythmic Auto Wobble Pump: locks downbeats to 1/1 and surges upbeats (max on last upbeat)',
          onclick: () => { state.auto_pump = !state.auto_pump; pushState(); render(); },
        }, state.auto_pump ? 'Auto Pump: ON' : 'Auto Pump: OFF'),
        h('div.dub-beat-strip', { title: 'Live bar beat & active rhythmic wobble division' },
          h('span.dub-beat-dot#dubBeat_1', null, '1'),
          h('span.dub-beat-dot#dubBeat_2', null, '2'),
          h('span.dub-beat-dot#dubBeat_3', null, '3'),
          h('span.dub-beat-dot.last#dubBeat_4', null, '4'),
          h('span.dub-live-div.mono#dubLiveDiv', null, state._liveDiv || '1/1')),
        h('button.dj-keeplows', {
          type: 'button',
          onclick: () => applyPreset('instant_dubstep'),
          title: 'Reset to Instant Dubstep default settings',
        }, 'Instant Dubstep'),
        h('button.dj-keeplows', {
          type: 'button',
          onclick: () => { applyPreset('clean_flat'); setEnabled(false); },
          title: 'Bypass all Dubstep FX',
        }, 'Bypass')));

    const applyBar = h('div.dub-subbar', null,
      h('div.dub-subbar-grp', null,
        h('span.dub-subbar-lbl', null, 'Apply To:'),
        ...APPLY_TARGETS.map(t => h('button', {
          type: 'button',
          class: 'dub-pill' + (state.apply_to === t.id ? ' on' : ''),
          onclick: () => { state.apply_to = t.id; pushState(); render(); },
        }, t.label))),
      h('div.dub-subbar-grp', null,
        h('span.dub-subbar-lbl', {
          title: 'Morphs any preset between Steady Bounce (0%), Call & Response (50%), and Long Drawn-Out Sweeps with sparse fast ending upbeats (100%)',
        }, `Phrase Morph: ${state.auto_rest < 0.25 ? 'Steady' : state.auto_rest >= 0.65 ? 'Drawn Sweeps' : 'Call & Resp'} (${Math.round((+state.auto_rest || 0) * 100)}%)`),
        h('input.dub-sub-rng', {
          id: 'dubPhraseMorph',
          type: 'range', min: '0', max: '1', step: '0.02', value: String(+state.auto_rest || 0),
          title: '0% = Steady Bounce · 50% = Call & Response · 100% = Long Drawn Sweeps',
          oninput: (e) => {
            state.auto_rest = +e.target.value;
            if (state.auto_rest >= 0.25 && !state.auto_pump) state.auto_pump = true;
            pushState();
            render();
          },
        })),
      h('div.dub-subbar-grp', null,
        h('span.dub-subbar-lbl', null, `Mono Sub Split: ${Math.round(state.sub_split_hz)} Hz`),
        h('input.dub-sub-rng', {
          type: 'range', min: '70', max: '200', step: '5', value: String(state.sub_split_hz),
          oninput: (e) => { state.sub_split_hz = +e.target.value; pushState(); render(); },
        })),
      h('div.dub-subbar-grp', null,
        h('span.dub-subbar-lbl', null, 'Master:'),
        h('label.dub-mini-fader', null,
          h('span', null, `Sub ${Math.round(state.sub_weight * 100)}%`),
          h('input', { type: 'range', min: '0', max: '1', step: '0.01', value: String(state.sub_weight), oninput: (e) => { state.sub_weight = +e.target.value; pushState(); render(); } })),
        h('label.dub-mini-fader', null,
          h('span', null, `Width ${Math.round(state.width * 100)}%`),
          h('input', { type: 'range', min: '0', max: '1', step: '0.01', value: String(state.width), oninput: (e) => { state.width = +e.target.value; pushState(); render(); } })),
        h('label.dub-mini-fader', null,
          h('span', null, `Mix ${Math.round(state.mix * 100)}%`),
          h('input', { type: 'range', min: '0', max: '1', step: '0.01', value: String(state.mix), oninput: (e) => { state.mix = +e.target.value; pushState(); render(); } }))));

    const knobsPanel = h('div.dj-panel.dub-knobs-panel', null,
      h('h3', null,
        h('span', null, 'Dubstep Effects Chain (Sub-Split → Grit → Wobble → Formant → Comb/Disperser → OTT → Half-Time)'),
        h('span.dj-hint', null, 'Click ⚙ or right-click any knob for Advanced Settings & Presets')),
      h('div.dub-knobs-grid', null, KNOBS.map(k => {
        const on = isKnobEnabled(k.id);
        const auto = !!state.autoKnobs[k.id];
        const gearBtn = h('button.dj-knob-edit.dub-knob-gear', {
          type: 'button',
          title: `${k.label} Advanced Settings & Presets`,
          'aria-label': `${k.label} Advanced Settings`,
          onclick: (e) => { e.stopPropagation(); openKnobAdv(k, gearBtn); },
        }, '⚙');
        return h('div', {
          class: 'dj-knob dub-knob' + (!on ? ' knob-off' : '') + (state.auto_pump && auto && on ? ' auto-evolving' : ''),
          'data-dub-knob': k.id,
          oncontextmenu: (e) => { e.preventDefault(); openKnobAdv(k, e.currentTarget); },
        },
          h('div.dj-knob-head', null,
            h('span.dj-knob-name', null, k.label),
            h('span.dj-knob-val', null, k.fmt(state[k.id])),
            gearBtn),
          h('div.dj-knob-toggles', null,
            h('button', {
              type: 'button',
              class: 'dj-knob-onoff' + (on ? ' on' : ''),
              onclick: () => { state.enabledKnobs[k.id] = !on; pushState(); render(); },
            }, on ? 'On' : 'Off'),
            h('button', {
              type: 'button',
              class: 'dj-knob-auto' + (state.auto_pump && auto ? ' on' : ''),
              onclick: () => { state.autoKnobs[k.id] = !auto; if (state.autoKnobs[k.id] && !state.auto_pump) state.auto_pump = true; pushState(); render(); },
            }, 'Auto')),
          makeKnobDial(k),
          k.hasSync ? h('div.dub-sync-badge', null, state[k.syncKey]) : null);
      })));

    const padsPanel = h('div.dj-panel.dub-pads-panel', null,
      h('h3', null,
        h('span', null, 'Dubstep Drop & Fill Pads (Hold or Keys 1–8)'),
        h('span.dj-hint', null, 'Momentary performance FX — snaps cleanly back on release')),
      h('div.dj-pads', null, PADS.map(p =>
        h('button', {
          type: 'button',
          class: 'dj-pad dub-pad' + (state.activePads[p.id] ? ' held' : ''),
          onpointerdown: (e) => { e.preventDefault(); engagePad(p, true); },
          onpointerup: () => engagePad(p, false),
          onpointerleave: () => { if (state.activePads[p.id]) engagePad(p, false); },
        },
          h('span.dub-pad-key', null, p.key),
          h('span.dub-pad-lbl', null, p.label)))));

    root.replaceChildren(h('div.dub-wrap', null, topBar, applyBar, knobsPanel, padsPanel));
  }

  // Keyboard 1-8 momentary pads when in Dubstep Mode inside DJ Mode
  window.addEventListener('keydown', (e) => {
    if (!(HX.S && HX.S.ui && HX.S.ui.view === 'dj' && HX.djRackMode === 'dubstep')) return;
    if (e.repeat || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    const p = PADS.find(x => x.key === e.key);
    if (p) { e.preventDefault(); engagePad(p, true); }
  });
  window.addEventListener('keyup', (e) => {
    if (!(HX.S && HX.S.ui && HX.S.ui.view === 'dj' && HX.djRackMode === 'dubstep')) return;
    const p = PADS.find(x => x.key === e.key);
    if (p && state.activePads[p.id]) engagePad(p, false);
  });

  let _lastSessionId = null;

  function renderInto(rootEl, onSwitchToDj) {
    _hostRoot = rootEl;
    _onSwitchToDj = onSwitchToDj || null;
    startBeatLoop();
    render();
    if (state.enabled && !state.connected && mcpAlive()) attachToEngine();
  }

  if (typeof HX.on === 'function') {
    HX.on('live', () => { if (HX.djRackMode === 'dubstep' && state.enabled && mcpAlive() && !state.connected) attachToEngine(); });
    HX.on('session', () => {
      const s = sess();
      const sid = s && (s.id || s.name || s.path || null);
      if (sid && _lastSessionId && sid !== _lastSessionId) {
        state.enabled = false;
        state.connected = false;
        link.trackId = null;
        link.pluginIndex = null;
      }
      if (sid) _lastSessionId = sid;
      if (HX.djRackMode === 'dubstep' && state.enabled && mcpAlive()) attachToEngine();
    });
  }

  HX.dubstep = {
    state,
    presets: PRESETS,
    knobs: KNOBS,
    render,
    renderInto,
    applyPreset,
    attachToEngine,
    setEnabled,
    autoWobbleDivIndex,
    openKnobAdv,
    closeAdvPop,
    setKnobLimits,
  };
  HX.renderDubstep = render;
})();
