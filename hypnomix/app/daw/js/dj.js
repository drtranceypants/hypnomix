/* HypnoMix Studio — DJ Mode (The Entrancer live performance rack)
 * Full-screen performance surface: 3-Band DJ Isolator EQ + Sub Protect,
 * 11 Entrancer Performance Knobs/Faders, 3 Master Faders (Warmth, Dry/Wet, Trance),
 * 8 Momentary/Latching Release FX pads, narrow Arrange/Session peek strip, and Web MIDI Learn on every control.
 */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};

  const PRESET_GROUPS = HX.DJ_PRESET_GROUPS = [
    {
      genre: 'Trance & Hypnotic',
      items: [
        { id: 'trance_drift',    label: 'Trance Drift',         cfg: { filter_pos: 0.0,   filter_res: 0.25, filter_drift: 0.20, drift_bars: 16, washout: 0.0,  reverb_mix: 0.25, reverb_size: 0.70, reverb_mode: 'hall',    delay_mix: 0.20, delay_fb: 0.45, delay_mode: 'pingpong', delay_div: '3/16', phaser_mix: 0.18, phaser_stages: 4, width_mod: 0.28, pump_depth: 0.20, pump_rate: '1/4', saturation: 0.15, sat_mode: 'tape', distortion: 0.0,  dist_mode: 'soft', warmth: 0.10, mix: 1.0, trance: 0.60 } },
        { id: 'acid_tunnel',     label: 'Acid Tunnel',          cfg: { filter_pos: -0.25, filter_res: 0.68, filter_drift: 0.55, drift_bars: 8,  washout: 0.10, reverb_mix: 0.22, reverb_size: 0.65, reverb_mode: 'plate',   delay_mix: 0.30, delay_fb: 0.58, delay_mode: 'pingpong', delay_div: '1/8',  phaser_mix: 0.35, phaser_stages: 8, width_mod: 0.32, pump_depth: 0.45, pump_rate: '1/4', saturation: 0.38, sat_mode: 'tube', distortion: 0.24, dist_mode: 'hard', warmth: 0.22, mix: 1.0, trance: 0.78 } },
        { id: 'euphoric_riser',  label: 'Euphoric Riser',       cfg: { filter_pos: 0.38,  filter_res: 0.42, filter_drift: 0.40, drift_bars: 4,  washout: 0.48, reverb_mix: 0.58, reverb_size: 0.92, reverb_mode: 'shimmer', delay_mix: 0.36, delay_fb: 0.62, delay_mode: 'shimmer',  delay_div: '3/16', phaser_mix: 0.25, phaser_stages: 4, width_mod: 0.65, pump_depth: 0.55, pump_rate: '1/4', saturation: 0.20, sat_mode: 'warm', distortion: 0.05, dist_mode: 'soft', warmth: 0.15, mix: 1.0, trance: 0.88 } },
        { id: 'hypnotic_dub',    label: 'Hypnotic Dub',         cfg: { filter_pos: -0.18, filter_res: 0.35, filter_drift: 0.35, drift_bars: 32, washout: 0.18, reverb_mix: 0.42, reverb_size: 0.82, reverb_mode: 'hall',    delay_mix: 0.45, delay_fb: 0.68, delay_mode: 'dub',      delay_div: '3/16', phaser_mix: 0.28, phaser_stages: 4, width_mod: 0.40, pump_depth: 0.25, pump_rate: '1/4', saturation: 0.28, sat_mode: 'tape', distortion: 0.06, dist_mode: 'soft', warmth: 0.28, mix: 1.0, trance: 0.72 } },
      ],
    },
    {
      genre: 'House & Techno',
      items: [
        { id: 'deep_house_warm',   label: 'Deep House Warm',      cfg: { filter_pos: -0.12, filter_res: 0.20, filter_drift: 0.15, drift_bars: 16, washout: 0.05, reverb_mix: 0.22, reverb_size: 0.55, reverb_mode: 'plate',   delay_mix: 0.18, delay_fb: 0.38, delay_mode: 'tape',     delay_div: '3/16', phaser_mix: 0.12, phaser_stages: 2, width_mod: 0.24, pump_depth: 0.38, pump_rate: '1/4', saturation: 0.32, sat_mode: 'warm', distortion: 0.0,  dist_mode: 'soft', warmth: 0.35, mix: 1.0, trance: 0.48 } },
        { id: 'berlin_warehouse',  label: 'Berlin Warehouse',     cfg: { filter_pos: 0.12,  filter_res: 0.48, filter_drift: 0.25, drift_bars: 8,  washout: 0.15, reverb_mix: 0.34, reverb_size: 0.88, reverb_mode: 'hall',    delay_mix: 0.26, delay_fb: 0.52, delay_mode: 'dub',      delay_div: '1/8',  phaser_mix: 0.15, phaser_stages: 8, width_mod: 0.20, pump_depth: 0.65, pump_rate: '1/4', saturation: 0.45, sat_mode: 'tube', distortion: 0.32, dist_mode: 'hard', warmth: 0.30, mix: 1.0, trance: 0.62 } },
        { id: 'tech_house_pump',   label: 'Tech House Pump',      cfg: { filter_pos: 0.0,   filter_res: 0.30, filter_drift: 0.12, drift_bars: 4,  washout: 0.0,  reverb_mix: 0.14, reverb_size: 0.45, reverb_mode: 'plate',   delay_mix: 0.16, delay_fb: 0.32, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.08, phaser_stages: 2, width_mod: 0.30, pump_depth: 0.72, pump_rate: '1/4', saturation: 0.28, sat_mode: 'tape', distortion: 0.10, dist_mode: 'soft', warmth: 0.22, mix: 1.0, trance: 0.45 } },
        { id: 'minimal_filter',    label: 'Minimal Filter Sweep', cfg: { filter_pos: -0.40, filter_res: 0.52, filter_drift: 0.48, drift_bars: 16, washout: 0.08, reverb_mix: 0.18, reverb_size: 0.60, reverb_mode: 'plate',   delay_mix: 0.24, delay_fb: 0.48, delay_mode: 'pingpong', delay_div: '1/8T', phaser_mix: 0.20, phaser_stages: 4, width_mod: 0.35, pump_depth: 0.30, pump_rate: '1/4', saturation: 0.18, sat_mode: 'tape', distortion: 0.04, dist_mode: 'soft', warmth: 0.12, mix: 1.0, trance: 0.55 } },
      ],
    },
    {
      genre: 'Drum & Bass / Jungle',
      items: [
        { id: 'liquid_roller',   label: 'Liquid Roller',        cfg: { filter_pos: 0.0,   filter_res: 0.22, filter_drift: 0.24, drift_bars: 16, washout: 0.12, reverb_mix: 0.36, reverb_size: 0.80, reverb_mode: 'shimmer', delay_mix: 0.25, delay_fb: 0.46, delay_mode: 'stereo',   delay_div: '1/4',  phaser_mix: 0.16, phaser_stages: 4, width_mod: 0.52, pump_depth: 0.18, pump_rate: '1/8', saturation: 0.22, sat_mode: 'warm', distortion: 0.05, dist_mode: 'soft', warmth: 0.24, mix: 1.0, trance: 0.64 } },
        { id: 'neuro_grit',      label: 'Neuro Grit',           cfg: { filter_pos: 0.15,  filter_res: 0.62, filter_drift: 0.35, drift_bars: 4,  washout: 0.05, reverb_mix: 0.14, reverb_size: 0.42, reverb_mode: 'plate',   delay_mix: 0.15, delay_fb: 0.35, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.42, phaser_stages: 8, width_mod: 0.45, pump_depth: 0.35, pump_rate: '1/8', saturation: 0.58, sat_mode: 'tube', distortion: 0.46, dist_mode: 'hard', warmth: 0.32, mix: 1.0, trance: 0.50 } },
        { id: 'jungle_dub_echo', label: 'Jungle Dub Echo',      cfg: { filter_pos: -0.22, filter_res: 0.38, filter_drift: 0.18, drift_bars: 8,  washout: 0.20, reverb_mix: 0.32, reverb_size: 0.72, reverb_mode: 'hall',    delay_mix: 0.44, delay_fb: 0.70, delay_mode: 'dub',      delay_div: '3/16', phaser_mix: 0.22, phaser_stages: 4, width_mod: 0.30, pump_depth: 0.12, pump_rate: '1/4', saturation: 0.40, sat_mode: 'tape', distortion: 0.18, dist_mode: 'soft', warmth: 0.36, mix: 1.0, trance: 0.58 } },
      ],
    },
    {
      genre: 'Hip-Hop & Trap',
      items: [
        { id: 'lofi_tape_haze',  label: 'Lo-Fi Tape Haze',      cfg: { filter_pos: -0.35, filter_res: 0.18, filter_drift: 0.28, drift_bars: 8,  washout: 0.12, reverb_mix: 0.28, reverb_size: 0.58, reverb_mode: 'plate',   delay_mix: 0.22, delay_fb: 0.42, delay_mode: 'tape',     delay_div: '1/4',  phaser_mix: 0.14, phaser_stages: 2, width_mod: 0.38, pump_depth: 0.22, pump_rate: '1/4', saturation: 0.52, sat_mode: 'tape', distortion: 0.14, dist_mode: 'soft', warmth: 0.55, mix: 1.0, trance: 0.42 } },
        { id: 'trap_dark_wash',  label: 'Trap Dark Wash',       cfg: { filter_pos: -0.45, filter_res: 0.28, filter_drift: 0.20, drift_bars: 16, washout: 0.32, reverb_mix: 0.45, reverb_size: 0.86, reverb_mode: 'hall',    delay_mix: 0.28, delay_fb: 0.50, delay_mode: 'pingpong', delay_div: '1/8T', phaser_mix: 0.18, phaser_stages: 4, width_mod: 0.48, pump_depth: 0.15, pump_rate: '1/2', saturation: 0.35, sat_mode: 'tube', distortion: 0.22, dist_mode: 'soft', warmth: 0.28, mix: 1.0, trance: 0.68 } },
        { id: 'boom_bap_crunch', label: 'Boom Bap Crunch',      cfg: { filter_pos: -0.15, filter_res: 0.15, filter_drift: 0.08, drift_bars: 16, washout: 0.0,  reverb_mix: 0.12, reverb_size: 0.36, reverb_mode: 'plate',   delay_mix: 0.12, delay_fb: 0.25, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.05, phaser_stages: 2, width_mod: 0.15, pump_depth: 0.10, pump_rate: '1/4', saturation: 0.62, sat_mode: 'tape', distortion: 0.28, dist_mode: 'hard', warmth: 0.48, mix: 1.0, trance: 0.25 } },
      ],
    },
    {
      genre: 'Dubstep & Bass',
      items: [
        { id: 'sub_cavern',      label: 'Sub Cavern',           cfg: { filter_pos: -0.30, filter_res: 0.45, filter_drift: 0.30, drift_bars: 8,  washout: 0.25, reverb_mix: 0.48, reverb_size: 0.90, reverb_mode: 'hall',    delay_mix: 0.34, delay_fb: 0.60, delay_mode: 'dub',      delay_div: '3/16', phaser_mix: 0.24, phaser_stages: 4, width_mod: 0.42, pump_depth: 0.30, pump_rate: '1/2', saturation: 0.42, sat_mode: 'warm', distortion: 0.25, dist_mode: 'soft', warmth: 0.38, mix: 1.0, trance: 0.65 } },
        { id: 'wobble_phaser',   label: 'Wobble Phaser',        cfg: { filter_pos: 0.08,  filter_res: 0.72, filter_drift: 0.65, drift_bars: 4,  washout: 0.08, reverb_mix: 0.18, reverb_size: 0.50, reverb_mode: 'plate',   delay_mix: 0.20, delay_fb: 0.40, delay_mode: 'pingpong', delay_div: '1/8T', phaser_mix: 0.68, phaser_stages: 8, width_mod: 0.58, pump_depth: 0.45, pump_rate: '1/8', saturation: 0.50, sat_mode: 'tube', distortion: 0.38, dist_mode: 'hard', warmth: 0.25, mix: 1.0, trance: 0.58 } },
        { id: 'riddim_crush',    label: 'Riddim Crush',         cfg: { filter_pos: 0.22,  filter_res: 0.60, filter_drift: 0.25, drift_bars: 4,  washout: 0.0,  reverb_mix: 0.16, reverb_size: 0.38, reverb_mode: 'plate',   delay_mix: 0.18, delay_fb: 0.45, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.48, phaser_stages: 8, width_mod: 0.50, pump_depth: 0.60, pump_rate: '1/4', saturation: 0.65, sat_mode: 'tube', distortion: 0.62, dist_mode: 'fuzz', warmth: 0.35, mix: 1.0, trance: 0.48 } },
      ],
    },
    {
      genre: 'Ambient & Indie / Shoegaze',
      items: [
        { id: 'shoegaze_wall',   label: 'Shoegaze Wall',        cfg: { filter_pos: -0.08, filter_res: 0.28, filter_drift: 0.32, drift_bars: 16, washout: 0.42, reverb_mix: 0.68, reverb_size: 0.94, reverb_mode: 'shimmer', delay_mix: 0.40, delay_fb: 0.64, delay_mode: 'stereo',   delay_div: '1/4',  phaser_mix: 0.36, phaser_stages: 4, width_mod: 0.72, pump_depth: 0.0,  pump_rate: '1/4', saturation: 0.48, sat_mode: 'warm', distortion: 0.34, dist_mode: 'fuzz', warmth: 0.42, mix: 1.0, trance: 0.82 } },
        { id: 'ambient_shimmer', label: 'Ambient Shimmer',      cfg: { filter_pos: 0.05,  filter_res: 0.18, filter_drift: 0.45, drift_bars: 32, washout: 0.62, reverb_mix: 0.78, reverb_size: 0.98, reverb_mode: 'shimmer', delay_mix: 0.48, delay_fb: 0.72, delay_mode: 'shimmer',  delay_div: '1/2',  phaser_mix: 0.26, phaser_stages: 4, width_mod: 0.82, pump_depth: 0.0,  pump_rate: '1/2', saturation: 0.16, sat_mode: 'tape', distortion: 0.0,  dist_mode: 'soft', warmth: 0.24, mix: 1.0, trance: 0.92 } },
        { id: 'dream_pop_drift', label: 'Dream Pop Drift',      cfg: { filter_pos: -0.10, filter_res: 0.22, filter_drift: 0.30, drift_bars: 16, washout: 0.22, reverb_mix: 0.48, reverb_size: 0.80, reverb_mode: 'hall',    delay_mix: 0.32, delay_fb: 0.50, delay_mode: 'tape',     delay_div: '3/16', phaser_mix: 0.32, phaser_stages: 4, width_mod: 0.58, pump_depth: 0.08, pump_rate: '1/4', saturation: 0.26, sat_mode: 'tape', distortion: 0.04, dist_mode: 'soft', warmth: 0.30, mix: 1.0, trance: 0.70 } },
      ],
    },
    {
      genre: 'Song Sections',
      items: [
        { id: 'intro',  label: 'Intro',  cfg: { filter_pos: -0.65, filter_res: 0.25, filter_drift: 0.15, washout: 0.15, reverb_mix: 0.40, reverb_size: 0.75, delay_mix: 0.15, delay_fb: 0.40, phaser_mix: 0.08, width_mod: 0.12, pump_depth: 0.0,  warmth: 0.05, mix: 1.0, trance: 0.70 } },
        { id: 'verse',  label: 'Verse',  cfg: { filter_pos: -0.05, filter_res: 0.20, filter_drift: 0.20, washout: 0.0,  reverb_mix: 0.12, reverb_size: 0.60, delay_mix: 0.10, delay_fb: 0.35, phaser_mix: 0.12, width_mod: 0.18, pump_depth: 0.0,  warmth: 0.05, mix: 1.0, trance: 0.45 } },
        { id: 'chorus', label: 'Chorus', cfg: { filter_pos: 0.0,   filter_res: 0.25, filter_drift: 0.15, washout: 0.0,  reverb_mix: 0.20, reverb_size: 0.70, delay_mix: 0.22, delay_fb: 0.45, phaser_mix: 0.10, width_mod: 0.35, pump_depth: 0.25, warmth: 0.18, mix: 1.0, trance: 0.65 } },
        { id: 'bridge', label: 'Bridge', cfg: { filter_pos: 0.45,  filter_res: 0.35, filter_drift: 0.30, washout: 0.35, reverb_mix: 0.50, reverb_size: 0.85, delay_mix: 0.32, delay_fb: 0.55, phaser_mix: 0.22, width_mod: 0.30, pump_depth: 0.15, warmth: 0.05, mix: 1.0, trance: 0.80 } },
        { id: 'outro',  label: 'Outro',  cfg: { filter_pos: -0.75, filter_res: 0.30, filter_drift: 0.25, washout: 0.55, reverb_mix: 0.60, reverb_size: 0.90, delay_mix: 0.30, delay_fb: 0.60, phaser_mix: 0.15, width_mod: 0.20, pump_depth: 0.0,  warmth: 0.10, mix: 1.0, trance: 0.85 } },
      ],
    },
  ];
  const PRESETS = HX.DJ_PRESETS = {};
  PRESET_GROUPS.forEach((g) => g.items.forEach((it) => { PRESETS[it.id] = it.cfg; }));

  const KNOBS = [
    { id: 'filter_pos',   label: 'DJ Filter',    min: -1,  max: 1,   step: 0.01, def: 0.0,  fmt: v => v === 0 ? 'Flat' : (v < 0 ? `LP ${Math.round(-v * 100)}%` : `HP ${Math.round(v * 100)}%`) },
    { id: 'filter_res',   label: 'Resonance',    min: 0,   max: 0.85, step: 0.01, def: 0.25, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'filter_drift', label: 'LFO Drift',    min: 0,   max: 1,   step: 0.01, def: 0.20, fmt: v => `${Math.round(v * 100)}%`, hasDriftOpts: true },
    { id: 'washout',      label: 'Washout',      min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'reverb_mix',   label: 'Reverb Mix',   min: 0,   max: 1,   step: 0.01, def: 0.20, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'reverb_size',  label: 'Reverb Size',  min: 0.1, max: 1,   step: 0.01, def: 0.70, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'delay_mix',    label: 'Delay Mix',    min: 0,   max: 1,   step: 0.01, def: 0.15, fmt: v => `${Math.round(v * 100)}%`, hasDelayOpts: true },
    { id: 'delay_fb',     label: 'Delay FB',     min: 0,   max: 0.85, step: 0.01, def: 0.45, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'phaser_mix',   label: 'Phaser',       min: 0,   max: 1,   step: 0.01, def: 0.10, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'width_mod',    label: 'Width',        min: 0,   max: 1,   step: 0.01, def: 0.15, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'pump_depth',   label: 'Pump 1/4',     min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'saturation',   label: 'Saturation',   min: 0,   max: 1,   step: 0.01, def: 0.15, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'distortion',   label: 'Distortion',   min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'macro_1',      label: 'Custom',       min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%`, isCustom: true },
    { id: 'macro_2',      label: 'Custom',       min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%`, isCustom: true },
    { id: 'macro_3',      label: 'Custom',       min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%`, isCustom: true },
    { id: 'macro_4',      label: 'Custom',       min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%`, isCustom: true },
    { id: 'macro_5',      label: 'Custom',       min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%`, isCustom: true, extraFill: true },
    { id: 'macro_6',      label: 'Custom',       min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%`, isCustom: true, extraFill: true },
  ];

  const MASTER_FADERS = [
    { id: 'warmth', label: 'Warmth',  min: 0, max: 1, step: 0.01, def: 0.0, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'mix',    label: 'Dry/Wet', min: 0, max: 1, step: 0.01, def: 1.0, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'trance', label: 'Trance',  min: 0, max: 1, step: 0.01, def: 0.5, fmt: v => `${Math.round(v * 100)}%` },
  ];

  const ISO_FADERS = [
    { id: 'iso_low',      label: 'Low',     min: 0,  max: 2,   step: 0.01, def: 1.0,   kill: 'low',  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'iso_mid',      label: 'Mid',     min: 0,  max: 2,   step: 0.01, def: 1.0,   kill: 'mid',  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'iso_high',     label: 'High',    min: 0,  max: 2,   step: 0.01, def: 1.0,   kill: 'high', fmt: v => `${Math.round(v * 100)}%` },
    { id: 'keep_lows_hz', label: 'Sub Hz',  min: 60, max: 300, step: 1,    def: 120,   kill: null,   fmt: v => `${Math.round(v)}Hz` },
  ];

  const ALL_PARAMS = [...KNOBS, ...MASTER_FADERS, ...ISO_FADERS];

  const PADS = [
    { id: 'roll_4',    label: 'Roll 1/4',    key: '1' },
    { id: 'roll_8',    label: 'Roll 1/8',    key: '2' },
    { id: 'roll_16',   label: 'Roll 1/16',   key: '3' },
    { id: 'roll_32',   label: 'Roll 1/32',   key: '4' },
    { id: 'brake',     label: 'Vinyl Brake', key: '5' },
    { id: 'backspin',  label: 'Backspin',    key: '6' },
    { id: 'echo_out',  label: 'Echo Out',    key: '7' },
    { id: 'riser',     label: 'Riser',       key: '8' },
  ];

  function loadMidiMap() {
    try { const raw = localStorage.getItem('hx_dj_midimap'); return raw ? JSON.parse(raw) : {}; } catch (e) { return {}; }
  }
  function saveMidiMap() {
    try { localStorage.setItem('hx_dj_midimap', JSON.stringify(state.midiMap)); } catch (e) {}
  }
  function loadMacroMap() {
    try { const raw = localStorage.getItem('hx_dj_macromap'); return raw ? JSON.parse(raw) : {}; } catch (e) { return {}; }
  }
  function saveMacroMap() {
    try { localStorage.setItem('hx_dj_macromap', JSON.stringify(state.macroMap)); } catch (e) {}
  }
  function loadCustomLabels() {
    try { const raw = localStorage.getItem('hx_dj_knob_labels'); return raw ? JSON.parse(raw) : {}; } catch (e) { return {}; }
  }
  function saveCustomLabels() {
    try { localStorage.setItem('hx_dj_knob_labels', JSON.stringify(state.customLabels)); } catch (e) {}
  }

  const state = HX.djState = {
    bus: 'master',
    preset: 'trance_drift',
    theme: 'studio', // 'studio' | 'club' | 'analog' | 'neon' | 'retro'
    peek: 'arrange', // 'arrange' | 'session' | 'off'
    trance: 0.5,
    mix: 1.0,
    iso_low: 1.0, iso_mid: 1.0, iso_high: 1.0,
    keep_lows_hz: 120,
    keep_lows: true, // the engine's fixed 120 Hz Keep Lows (Lua index 16); keep_lows_hz is the offline isolator's variable crossover
    kill_low: false, kill_mid: false, kill_high: false,
    filter_pos: 0.0, filter_res: 0.25, filter_drift: 0.20, drift_bars: 16,
    washout: 0.0, reverb_mix: 0.2, reverb_size: 0.7,
    delay_mix: 0.15, delay_fb: 0.45, delay_mode: 'pingpong', delay_div: '3/16',
    reverb_mode: 'hall', phaser_stages: 4, pump_rate: '1/4', sat_mode: 'tape', dist_mode: 'soft',
    phaser_mix: 0.1, width_mod: 0.15, pump_depth: 0.0, warmth: 0.0,
    saturation: 0.15, distortion: 0.0,
    macro_1: 0.0, macro_2: 0.0, macro_3: 0.0, macro_4: 0.0, macro_5: 0.0, macro_6: 0.0,
    latch: false,
    activePads: {},
    midiLearn: false,
    learningParam: null,
    midiMap: loadMidiMap(), // "ch:cc" -> paramId (persisted in localStorage)
    mapMode: false,         // Ableton-style Device Parameter Macro Mapping mode
    mappingKnob: null,      // knobId currently armed for clicking a parameter in Device View
    macroMap: loadMacroMap(), // knobId -> [{ trackId, devIdx, devName, paramIdx, paramName, minPct, maxPct }]
    customLabels: loadCustomLabels(), // knobId -> custom display name
    dropArmed: false,
    connected: false, // true while a real HypnoMix Entrancer plug-in on the bus takes the knobs (see attach)
  };
  const knobLabel = (k) => (state.customLabels && state.customLabels[k.id]) || k.label;

  function ccFor(paramId) {
    for (const [k, v] of Object.entries(state.midiMap)) {
      if (v === paramId) return 'CC' + k.split(':')[1];
    }
    return null;
  }

  /* ── the engine link: DJ Mode drives the real HypnoMix Entrancer Lua plug-in (hypnomix/ardour/lua/hypnomix_entrancer.lua)
     on the chosen bus. The plug-in is found by name + type in plugin_list_available (its uniqueId is the SHA-1 of the
     script, so it changes with every script edit and is never hard-coded), inserted on the bus when missing, and then
     every knob goes to plugin_set_parameter_by_index_value. One owner: while linked, the engine plug-in holds the live
     values (they are read back from it on attach); /api/daw/entrancer only mirrors them for the offline render.
     The 3-band isolator, its kills, the variable Sub Hz and the Release FX pads are not in the Lua DSP: they stay on
     the app's offline isolator path (POST /api/daw/entrancer with samples) and the UI says so. */
  const ENTRANCER_NAME = 'HypnoMix Entrancer';
  const DELAY_MODES = ['pingpong', 'tape', 'dub', 'stereo', 'slap', 'shimmer'];
  const DELAY_DIVS = ['1/8', '1/8T', '3/16', '1/4', '1/2', '1 bar'];
  const ENGINE_DELAY_MODES = ['pingpong', 'tape', 'dub'];
  const ENGINE_DELAY_DIVS = ['1/8', '3/16', '1/4'];
  /* djState key → [Lua parameter index, to engine value, from engine value] (the table in neon-studio-lua-dsp-report.md) */
  const ENGINE_MAP = [
    ['trance', 0], ['filter_pos', 1], ['filter_res', 2], ['filter_drift', 3],
    ['drift_bars', 4, (v) => Math.round(v), (v) => Math.round(v)],
    ['reverb_mix', 5], ['reverb_size', 6], ['delay_mix', 7],
    ['delay_mode', 8, (v) => { const i = ENGINE_DELAY_MODES.indexOf(v); return i >= 0 ? i : (v === 'stereo' ? 0 : v === 'slap' ? 1 : 2); }, (v) => ENGINE_DELAY_MODES[Math.round(v)] || 'pingpong'],
    ['delay_div', 9, (v) => { const i = ENGINE_DELAY_DIVS.indexOf(v); return i >= 0 ? i : (v === '1/8T' ? 0 : 2); }, (v) => ENGINE_DELAY_DIVS[Math.round(v)] || '3/16'],
    ['delay_fb', 10], ['phaser_mix', 11], ['width_mod', 12], ['pump_depth', 13], ['warmth', 14], ['washout', 15],
    ['keep_lows', 16, (v) => (v ? 1 : 0), (v) => v >= 0.5],
    ['mix', 17],
  ];
  const BUS_NAMES = { master: 'Master', drums: 'Drums Group', music: 'Music Group', vocals: 'Vocals Group' };
  const BUS_MATCH = { drums: /drum|perc|beat|kit/i, music: /music|inst|band|keys|synth|guitar/i, vocals: /vox|vocal|voice/i };
  const link = HX.djEngine = { trackId: null, pluginIndex: null, pluginId: null, uniqueId: null, sent: {}, busy: null, reason: '' };

  const mcpOn = () => !!(HX.mcp && HX.mcp.connected);
  /* the app's real globals: HX.S (store.js: session, ui) and HX.T (transport.js: playing) */
  const sess = () => (HX.S && HX.S.session) || null;
  const tempo = () => (sess() && sess().tempo) || 124;
  /* HX.pos() counts quarter notes: one bar is num × 4/den of them (6/8 → 3) */
  const barBeats = () => { const g = sess() && sess().sig; return g && g[0] && g[1] ? g[0] * (4 / g[1]) : 4; };
  const mcpHas = (n) => mcpOn() && HX.mcp.has(n);

  /* Live Release FX pad DSP macros — modulates the real HypnoMix Entrancer Lua plug-in parameters
     while held/latched without overwriting the user's knob positions, snapping cleanly back on release. */
  const PAD_ENGAGE_AT = {};
  let _padAnimTimer = null;
  const PAD_OVERRIDES = {
    roll_4:   () => ({ delay_mix: 0.78, delay_div: '1/4', delay_fb: 0.78, delay_mode: 'pingpong', pump_depth: 0.55 }),
    roll_8:   () => ({ delay_mix: 0.84, delay_div: '1/8', delay_fb: 0.82, delay_mode: 'pingpong', pump_depth: 0.65 }),
    roll_16:  () => ({ delay_mix: 0.90, delay_div: '1/8', delay_fb: 0.85, delay_mode: 'tape', filter_pos: 0.28, pump_depth: 0.78 }),
    roll_32:  () => ({ delay_mix: 0.94, delay_div: '1/8', delay_fb: 0.85, delay_mode: 'tape', filter_pos: 0.48, filter_res: 0.55, phaser_mix: 0.45, pump_depth: 0.90 }),
    brake:    (t) => ({ filter_pos: -0.20 - 0.78 * t, filter_res: 0.42, warmth: 0.72, trance: Math.max(0.05, 0.55 * (1 - t)) }),
    backspin: (t) => ({ filter_pos: 0.35 + 0.42 * t, filter_res: 0.72, phaser_mix: 0.88, delay_mix: 0.76, delay_fb: 0.78, delay_mode: 'dub', width_mod: 0.90 }),
    echo_out: () => ({ delay_mix: 0.92, delay_fb: 0.84, delay_mode: 'dub', delay_div: '3/16', reverb_mix: 0.72, reverb_size: 0.95, washout: 0.76, filter_pos: 0.52 }),
    riser:    (t) => ({ washout: 0.25 + 0.70 * t, filter_pos: 0.15 + 0.68 * t, filter_res: 0.35 + 0.30 * t, reverb_mix: 0.45 + 0.40 * t, reverb_size: 0.96, width_mod: 0.40 + 0.55 * t, trance: 0.70 + 0.30 * t }),
  };
  function activePadOverrides() {
    const out = {};
    const now = Date.now();
    let animated = false;
    Object.keys(state.activePads || {}).forEach((id) => {
      if (!state.activePads[id]) { delete PAD_ENGAGE_AT[id]; return; }
      const fn = PAD_OVERRIDES[id];
      if (!fn) return;
      if (!PAD_ENGAGE_AT[id]) PAD_ENGAGE_AT[id] = now;
      const elapsed = (now - PAD_ENGAGE_AT[id]) / 1000;
      const dur = id === 'brake' ? 1.2 : id === 'backspin' ? 0.65 : 2.5;
      const prog = Math.min(1, Math.max(0, elapsed / dur));
      if ((id === 'brake' || id === 'backspin' || id === 'riser') && prog < 1) animated = true;
      Object.assign(out, fn(prog));
    });
    if (animated && !_padAnimTimer) {
      _padAnimTimer = setInterval(() => {
        const still = ['brake', 'backspin', 'riser'].some((id) => state.activePads && state.activePads[id]);
        if (!still) { clearInterval(_padAnimTimer); _padAnimTimer = null; return; }
        syncEngine();
      }, 65);
    } else if (!animated && _padAnimTimer) {
      clearInterval(_padAnimTimer);
      _padAnimTimer = null;
    }
    return out;
  }
  const toEngine = (key) => {
    const ov = activePadOverrides();
    const raw = Object.prototype.hasOwnProperty.call(ov, key) ? ov[key] : state[key];
    const m = ENGINE_MAP.find((x) => x[0] === key);
    return m && m[2] ? m[2](raw) : +raw;
  };

  /* the track a bus name means: the session's master, or a group track (its bus) whose name says drums / music / vocals */
  function busTrack(bus) {
    const s = sess();
    if (!s) return null;
    if (bus === 'master' || !BUS_MATCH[bus]) return s.master && s.master.real ? s.master : null;   // never the stand-in master before a load
    const all = (HX.allTracks ? HX.allTracks() : []).filter((t) => t && t.real && !t.isMaster && BUS_MATCH[bus].test(t.name || ''));
    /* a group's bus first; a plain bus of that name (made with + Bus, or before groups.js has read the groups) next */
    return all.find((t) => t.isGroup) || all.find((t) => t.kind === 'bus') || null;
  }
  HX.djBusTrack = busTrack;

  function unlink(reason) {
    link.trackId = null; link.pluginIndex = null; link.sent = {};
    link.reason = reason || '';
    link.noBus = false;
    state.connected = false;
  }

  /* find the plug-in, put it on the bus when it is not there yet, read its values back (the engine owns them) */
  async function attach() {
    if (!mcpHas('plugin_list_available') || !mcpHas('plugin_set_parameter_by_index_value')) { unlink('Start the Studio engine to hear DJ Mode'); return false; }
    const t = busTrack(state.bus);
    if (!t) { unlink('No ' + (BUS_NAMES[state.bus] || state.bus) + ' in this session: make a group named ' + state.bus); link.noBus = true; return false; }
    const r = await HX.mcp.call('plugin_list_available', {});
    const p = ((r && r.plugins) || []).find((x) => x.name === ENTRANCER_NAME && String(x.type).toLowerCase() === 'lua');
    if (!p) { unlink('The engine has no ' + ENTRANCER_NAME + ' plug-in: restart Studio so it copies the HypnoMix scripts'); return false; }
    link.pluginId = p.pluginId || ('lua:' + p.uniqueId); link.uniqueId = p.uniqueId;
    const info = await HX.mcp.call('track_get_info', { id: t.id });
    let here = ((info && info.plugins) || []).find((x) => (x.displayName || x.name) === ENTRANCER_NAME || x.name === ENTRANCER_NAME);
    let ix = here ? here.index : null;
    let fresh = false;
    if (ix == null) {
      if (HX.editBlocked && HX.editBlocked()) { unlink(HX.editBlocked()); return false; }
      let a;
      try { a = await HX.mcp.call('plugin_add_by_plugin_id', { id: t.id, pluginId: link.pluginId }); }
      catch (e) { a = await HX.mcp.call('plugin_add_by_unique_id', { id: t.id, uniqueId: p.uniqueId, type: 'lua' }); }
      ix = a && typeof a.pluginIndex === 'number' ? a.pluginIndex : null;
      if (ix == null) {
        const again = await HX.mcp.call('track_get_info', { id: t.id });
        here = ((again && again.plugins) || []).filter((x) => (x.displayName || x.name) === ENTRANCER_NAME).pop();
        ix = here ? here.index : null;
      }
      if (ix == null) { unlink('The engine did not add ' + ENTRANCER_NAME + ' to ' + t.name); return false; }
      fresh = true;
      if (HX.toast) HX.toast('DJ Mode: added ' + ENTRANCER_NAME + ' to ' + t.name, 2600);
      if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(t.id, 0);   // Device Chain shows it now, not on the next poll
      if (HX.emit) { HX.emit('devices', t.id); HX.emit('session-light'); }
    }
    link.trackId = t.id; link.pluginIndex = ix; link.sent = {}; link.reason = '';
    state.connected = true;
    if (!fresh && mcpHas('plugin_get_description')) {
      /* already on the bus (a saved session, or DJ Mode was open before): its values win, the knobs follow them */
      try {
        const desc = await HX.mcp.call('plugin_get_description', { id: t.id, pluginIndex: ix });
        const byIx = new Map(((desc && desc.parameters) || []).map((q) => [q.index, q.currentValue]));
        ENGINE_MAP.forEach(([key, pi, , from]) => {
          if (!byIx.has(pi) || byIx.get(pi) == null) return;
          const v = +byIx.get(pi);
          state[key] = from ? from(v) : v;
          link.sent[pi] = toEngine(key);   // what the knob now sends: a non-integer float on an enum index is not written back
        });
      } catch (e) {
        /* engine values win: without them the knobs would overwrite the plug-in with DJ Mode's defaults, so no link */
        if (HX.log) HX.log('err', 'DJ Mode read-back · ' + e.message);
        unlink('Could not read ' + ENTRANCER_NAME + ' on ' + t.name + ': ' + (e.message || e));
        return false;
      }
    }
    return true;
  }

  /* send every engine value that differs from what the engine last got (all of them on a fresh link) */
  async function sendEngine() {
    if (!state.connected || link.trackId == null) return;
    for (const [key, pi] of ENGINE_MAP) {
      const v = toEngine(key);
      if (link.sent[pi] !== undefined && Math.abs(link.sent[pi] - v) < 1e-6) continue;
      try {
        await HX.mcp.call('plugin_set_parameter_by_index_value', { id: link.trackId, pluginIndex: link.pluginIndex, parameterIndex: pi, value: v });
        link.sent[pi] = v;
      } catch (e) {
        /* the plug-in moved or went (removed, chain reordered): find it again once, then give up quietly */
        if (HX.log) HX.log('err', 'DJ Mode → ' + ENTRANCER_NAME + ' #' + pi + ' · ' + e.message);
        unlink('Lost ' + ENTRANCER_NAME + ' on the bus');
        render();
        return;
      }
    }
  }

  /* one queue: attach, then the sends, never two at once (a fast knob turn coalesces into the latest values) */
  let _engineQueued = false, lastTry = 0;   // a failed attach is tried again at most every 4 s, not on every knob move
  function syncEngine(reattach) {
    if (reattach) { unlink(''); lastTry = 0; }
    if (link.busy) { _engineQueued = true; return link.busy; }
    link.busy = (async () => {
      try {
        do {
          _engineQueued = false;
          if (!state.connected && Date.now() - lastTry > 4000) {
            lastTry = Date.now();
            const before = link.reason;
            await attach();
            if (state.connected || link.reason !== before) render();
          }
          await sendEngine();
        } while (_engineQueued);
      } catch (e) {
        unlink(e.message || String(e));
        if (HX.log) HX.log('err', 'DJ Mode engine · ' + (e.message || e));
        render();
      } finally { link.busy = null; }
    })();
    return link.busy;
  }
  HX.djSyncEngine = syncEngine;

  let _pushTimer = null;
  function pushState(immediate) {
    const send = () => {
      _pushTimer = null;
      const bpm = tempo();
      syncEngine();
      const payload = {
        /* one owner: 'engine' while the Lua plug-in takes the knobs, so the app's copy is a mirror for the offline render */
        owner: state.connected ? 'engine' : 'app',
        engine_track: state.connected ? link.trackId : null,
        engine_plugin_index: state.connected ? link.pluginIndex : null,
        keep_lows: state.keep_lows,
        bus: state.bus,
        bpm,
        preset: state.preset,
        trance: state.trance,
        mix: state.mix,
        iso_low: state.iso_low,
        iso_mid: state.iso_mid,
        iso_high: state.iso_high,
        keep_lows_hz: state.keep_lows_hz,
        kill_low: state.kill_low,
        kill_mid: state.kill_mid,
        kill_high: state.kill_high,
        filter_pos: state.filter_pos,
        filter_res: state.filter_res,
        filter_drift: state.filter_drift,
        drift_bars: state.drift_bars,
        washout: state.washout,
        reverb_mix: state.reverb_mix,
        reverb_size: state.reverb_size,
        delay_mix: state.delay_mix,
        delay_fb: state.delay_fb,
        delay_mode: state.delay_mode,
        delay_div: state.delay_div,
        phaser_mix: state.phaser_mix,
        width_mod: state.width_mod,
        pump_depth: state.pump_depth,
        warmth: state.warmth,
        drop_armed: state.dropArmed,
      };
      if (!HX.api || !HX.api.post) return;
      /* the app never decides whether the engine is connected (that would fight the link): it only mirrors */
      HX.api.post('/api/daw/entrancer', payload).catch(() => {});
    };
    if (immediate) {
      if (_pushTimer) clearTimeout(_pushTimer);
      send();
    } else {
      if (_pushTimer) clearTimeout(_pushTimer);
      _pushTimer = setTimeout(send, 50);
    }
  }

  /* Drop: Washout (engine index 15) jumps to full now and falls back to 0 on the next downbeat (stopped: back to 0 at once) */
  let _dropTimer = null;
  function cancelDrop() {
    if (_dropTimer) { clearTimeout(_dropTimer); _dropTimer = null; }
    state.dropArmed = false;
  }
  function armDrop() {
    if (_dropTimer) { clearTimeout(_dropTimer); _dropTimer = null; }
    const playing = !!(HX.T && HX.T.playing);
    if (!playing) {
      state.washout = 0;
      state.dropArmed = false;
      render();
      pushState(true);
      return;
    }
    state.washout = 1;
    state.dropArmed = true;
    render();
    pushState(true);
    const bpm = tempo();
    const beatsPerBar = barBeats();
    const pos = typeof HX.pos === 'function' ? HX.pos() : 0;
    let remBeats = beatsPerBar - (pos % beatsPerBar);
    if (remBeats < 0.05) remBeats += beatsPerBar;   // pressed right on a downbeat: the wash gets the next one, not 0 ms
    const ms = Math.max(20, Math.round((remBeats * 60 / bpm) * 1000));
    _dropTimer = setTimeout(() => {
      _dropTimer = null;
      state.washout = 0;
      state.dropArmed = false;
      render();
      pushState(true);
    }, ms);
  }
  HX.djArmDrop = armDrop;

  function initMidi() {
    if (!navigator.requestMIDIAccess) return;
    navigator.requestMIDIAccess().then(access => {
      const bind = () => {
        for (const input of access.inputs.values()) {
          input.onmidimessage = ev => {
            const [status, cc, val] = ev.data;
            if ((status & 0xf0) !== 0xb0) return;
            const key = `${status & 0x0f}:${cc}`;
            if (state.midiLearn && state.learningParam) {
              state.midiMap[key] = state.learningParam;
              state.learningParam = null;
              saveMidiMap();
              render();
              return;
            }
            const param = state.midiMap[key];
            if (!param) return;
            const norm = val / 127;
            if (param.startsWith('pad:')) {
              state.activePads[param.slice(4)] = val >= 64;
            } else {
              const spec = ALL_PARAMS.find(x => x.id === param);
              if (spec) state[param] = +(spec.min + norm * (spec.max - spec.min)).toFixed(spec.step >= 1 ? 0 : 2);
            }
            render();
            pushState();
          };
        }
      };
      bind();
      access.onstatechange = bind;
    }).catch(() => {});
  }

  function arrangePeekMinH() {
    const arr = document.getElementById('viewArrange');
    const topH = arr && arr.querySelector && arr.querySelector('.arr-top') ? arr.querySelector('.arr-top').offsetHeight : 53;
    const mEl = arr && arr.querySelector ? arr.querySelector('.th.master') : null;
    const mH = mEl && mEl.offsetHeight ? mEl.offsetHeight : Math.round(56 * (HX.getUiScaleValue ? HX.getUiScaleValue() : 1));
    return Math.max(108, (topH || 53) + mH);
  }

  function ensurePeekResizer() {
    const main = document.getElementById('main');
    const root = document.getElementById('viewDj');
    if (!main || !root) return null;
    let bar = document.getElementById('djPeekResize');
    if (!bar) {
      bar = HX.h('div#djPeekResize.dj-peek-resize', {
        role: 'separator',
        'aria-orientation': 'horizontal',
        'aria-label': 'Resize top arrangement or session strip',
        title: 'Drag to show more tracks or song sections · Double-click to snap to Master / default',
        'data-info': 'Drag up or down to resize the top Arrange / Session strip · double-click to snap back',
      });
      if (main.insertBefore) main.insertBefore(bar, root);
      const savedArr = HX.prefs && HX.prefs.get('djPeekArrH', null);
      const savedSes = HX.prefs && HX.prefs.get('djPeekSesH', null);
      if (savedArr && savedArr >= 108 && savedArr <= 640 && main.style && main.style.setProperty) {
        main.style.setProperty('--dj-peek-arr-h', savedArr + 'px');
      }
      if (savedSes && savedSes >= 176 && savedSes <= 640 && main.style && main.style.setProperty) {
        main.style.setProperty('--dj-peek-ses-h', savedSes + 'px');
      }
      bar.addEventListener('pointerdown', (e) => {
        if (e.button !== 0 || state.peek === 'off') return;
        e.preventDefault();
        const isArr = state.peek === 'arrange';
        const target = document.getElementById(isArr ? 'viewArrange' : 'viewSession');
        if (!target) return;
        const startY = e.clientY;
        const startH = target.getBoundingClientRect().height;
        const minH = isArr ? arrangePeekMinH() : 176;
        const maxH = Math.max(minH + 80, Math.round(main.getBoundingClientRect().height * 0.65));
        const cssVar = isArr ? '--dj-peek-arr-h' : '--dj-peek-ses-h';
        bar.classList.add('dragging');
        const mv = (ev) => {
          const next = Math.round(Math.max(minH, Math.min(maxH, startH + (ev.clientY - startY))));
          if (main.style && main.style.setProperty) main.style.setProperty(cssVar, next + 'px');
          if (isArr) {
            if (HX.scrollArrangeToMaster) HX.scrollArrangeToMaster();
            if (HX.arrange) HX.arrange.dirty = true;
          }
        };
        const up = () => {
          bar.classList.remove('dragging');
          window.removeEventListener('pointermove', mv);
          window.removeEventListener('pointerup', up);
          const finalH = Math.round(target.getBoundingClientRect().height);
          if (HX.prefs) HX.prefs.set(isArr ? 'djPeekArrH' : 'djPeekSesH', finalH);
          if (isArr) {
            if (HX.scrollArrangeToMaster) HX.scrollArrangeToMaster();
            if (HX.arrange) HX.arrange.dirty = true;
          }
        };
        window.addEventListener('pointermove', mv);
        window.addEventListener('pointerup', up);
      });
      bar.addEventListener('dblclick', () => {
        if (state.peek === 'off') return;
        const isArr = state.peek === 'arrange';
        if (main.style && main.style.removeProperty) main.style.removeProperty(isArr ? '--dj-peek-arr-h' : '--dj-peek-ses-h');
        if (HX.prefs) HX.prefs.set(isArr ? 'djPeekArrH' : 'djPeekSesH', null);
        if (isArr) focusMasterInArrangePeek();
      });
    }
    return bar;
  }

  function focusMasterInArrangePeek() {
    if (state.peek !== 'arrange') return;
    const rafFn = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
    rafFn(() => {
      const main = document.getElementById('main');
      const minH = arrangePeekMinH();
      if (main && main.style && main.style.setProperty) {
        main.style.setProperty('--dj-peek-arr-min', minH + 'px');
        const saved = HX.prefs && HX.prefs.get('djPeekArrH', null);
        if (!saved || saved < minH) main.style.setProperty('--dj-peek-arr-h', minH + 'px');
      }
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.scrollArrangeToMaster) HX.scrollArrangeToMaster();
    });
  }

  function setPeek(mode) {
    state.peek = mode;
    const app = document.getElementById('app');
    if (app) app.dataset.djPeek = mode;
    if (HX.arrange) HX.arrange.dirty = true;
    render();
    if (mode === 'arrange') focusMasterInArrangePeek();
  }

  /* ── Ableton Live–style Macro Mapping: map any DJ knob to one or more Device View parameters ── */
  function setMapMode(on, armedKnobId) {
    state.mapMode = !!on;
    state.mappingKnob = state.mapMode ? (armedKnobId || state.mappingKnob || 'macro_1') : null;
    const app = document.getElementById('app');
    if (app) {
      app.classList.toggle('dj-map-mode', state.mapMode);
      if (state.mapMode && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
    }
    if (state.mapMode && HX.S && HX.S.ui) {
      HX.S.ui.bottom = 'devices';
      if (HX.emit) HX.emit('bottom');
    }
    render();
    if (HX.renderDevices) HX.renderDevices();
  }

  let _syncingDjToDevice = false;

  /* Map built-in DJ controls directly to matching device parameters in the bottom Device Chain
     so moving any DJ knob/fader visibly turns its linked device knob(s) live (both on Entrancer and stock devices). */
  const BUILTIN_DEV_PARAM_RULES = {
    reverb_mix:   [{ dev: /entrancer/i, param: /reverb.*mix|rev.*mix/i }, { dev: /reverb/i, param: /mix|wet|level/i }],
    reverb_size:  [{ dev: /entrancer/i, param: /reverb.*size|rev.*size/i }, { dev: /reverb/i, param: /decay|size|room|time/i }],
    washout:      [{ dev: /entrancer/i, param: /washout/i }, { dev: /reverb/i, param: /mix|wet/i }, { dev: /reverb/i, param: /decay|size/i }],
    delay_mix:    [{ dev: /entrancer/i, param: /delay.*mix/i }, { dev: /delay/i, param: /mix|wet|level/i }],
    delay_fb:     [{ dev: /entrancer/i, param: /delay.*fb|feedback/i }, { dev: /delay/i, param: /fb|feedback|regen/i }],
    filter_pos:   [{ dev: /entrancer/i, param: /filter.*pos|filter/i }, { dev: /eq|filter/i, param: /high|hi|freq|cutoff|low|lo/i }],
    filter_res:   [{ dev: /entrancer/i, param: /res/i }, { dev: /eq|filter/i, param: /\bq\b|res|peak/i }],
    filter_drift: [{ dev: /entrancer/i, param: /drift/i }, { dev: /eq|filter/i, param: /mid|freq|mod/i }],
    phaser_mix:   [{ dev: /entrancer/i, param: /phaser/i }, { dev: /phaser|chorus|flang|mod/i, param: /mix|depth|wet/i }],
    width_mod:    [{ dev: /entrancer/i, param: /width/i }, { dev: /utility|stereo|chorus|entrancer/i, param: /width|spread|stereo/i }],
    pump_depth:   [{ dev: /entrancer/i, param: /pump/i }, { dev: /sidechain|comp|dyn/i, param: /depth|ratio|thresh|duck|mix/i }],
    saturation:   [{ dev: /entrancer/i, param: /warmth|sat/i }, { dev: /sat|drive|tape|dist|warm|comp/i, param: /drive|sat|warm|gain|makeup/i }],
    distortion:   [{ dev: /entrancer/i, param: /warmth|dist/i }, { dev: /dist|sat|drive|tape/i, param: /drive|dist|amount|gain/i }],
    warmth:       [{ dev: /entrancer/i, param: /warmth/i }, { dev: /sat|tape|warm|comp|limiter/i, param: /drive|warm|makeup|ceiling|gain/i }],
    mix:          [{ dev: /entrancer/i, param: /^mix$|dry.*wet/i }, { dev: /limiter|comp|eq/i, param: /mix|wet|ceiling|out/i }],
    trance:       [{ dev: /entrancer/i, param: /trance/i }, { dev: /limiter|comp|reverb|eq/i, param: /ceiling|thresh|mix|gain/i }],
    iso_low:      [{ dev: /eq/i, param: /low|lo|bass|sub/i }],
    iso_mid:      [{ dev: /eq/i, param: /mid/i }],
    iso_high:     [{ dev: /eq/i, param: /high|hi|air|treble/i }],
    keep_lows_hz: [{ dev: /eq|filter/i, param: /low.*cut|hpf|hp|sub|freq/i }],
  };

  function resolveDefaultTarget(paramId) {
    const s = sess();
    if (!s) return { targetTrack: null, matchRe: null };
    const all = HX.allTracks ? HX.allTracks() : [];
    let targetTrack = null, matchRe = null;
    if (state.connected && link.trackId != null) {
      targetTrack = HX.track ? HX.track(link.trackId) : all.find(t => t && t.id === link.trackId);
      matchRe = /entrancer/i;
    }
    if (!targetTrack) {
      if (/^(reverb_mix|reverb_size|washout)$/.test(paramId)) {
        targetTrack = (s.returns || []).find(t => /reverb/i.test(t.name)) || s.master;
        matchRe = /reverb|entrancer/i;
      } else if (/^(delay_mix|delay_fb)$/.test(paramId)) {
        targetTrack = (s.returns || []).find(t => /delay/i.test(t.name)) || all.find(t => (t.devices || []).some(d => /delay/i.test(d.name))) || s.master;
        matchRe = /delay|entrancer/i;
      } else if (/^(warmth|saturation|distortion)$/.test(paramId)) {
        targetTrack = all.find(t => (t.devices || []).some(d => /dist|sat|warm|drive|tape/i.test(d.name))) || s.master;
        matchRe = /dist|sat|warm|drive|tape|comp|entrancer/i;
      } else if (paramId === 'pump_depth') {
        targetTrack = all.find(t => (t.devices || []).some(d => /sidechain/i.test(d.name))) || s.master;
        matchRe = /sidechain|comp|entrancer/i;
      } else if (/^(filter_pos|filter_res|filter_drift|iso_low|iso_mid|iso_high|keep_lows_hz)$/.test(paramId)) {
        targetTrack = busTrack(state.bus) || (state.bus === 'master' ? s.master : all.find(t => BUS_MATCH[state.bus] && BUS_MATCH[state.bus].test(t.name || ''))) || s.master;
        matchRe = /entrancer|eq|filter|limiter/i;
      } else {
        targetTrack = busTrack(state.bus) || s.master;
        matchRe = /entrancer|phaser|chorus|limiter|comp|eq/i;
      }
    }
    return { targetTrack, matchRe };
  }

  function setDeviceParamNorm(tr, dev, devIdx, p, paramIdx, pNorm, skipEngineIfEntrancer) {
    if (!tr || !dev || !p) return;
    const clampedN = Math.max(0, Math.min(1, pNorm));
    let targetVal;
    if (p.log && p.min > 0 && p.max > p.min) {
      targetVal = p.min * Math.pow(p.max / p.min, clampedN);
    } else {
      targetVal = p.min + clampedN * (p.max - p.min);
    }
    targetVal = p.labels || p.step ? Math.round(targetVal) : Math.round(targetVal * 1000) / 1000;
    const op = Object.assign(
      { trackId: tr.id, param: 'devParam', key: [devIdx, paramIdx], realIndex: p.realIndex },
      dev.real ? { pluginIndex: dev.index } : null
    );
    _syncingDjToDevice = true;
    try {
      if (skipEngineIfEntrancer && dev.real && /entrancer/i.test(dev.name || '')) {
        /* Entrancer already receives its live MCP call via syncEngine(); mirror immediately to UI device knobs */
        p.v = targetVal;
        if (HX.emit) HX.emit('param', op);
      } else if (HX.live) {
        HX.live(op, targetVal);
      } else {
        p.v = targetVal;
        if (HX.emit) HX.emit('param', op);
      }
    } finally {
      _syncingDjToDevice = false;
    }
  }

  function applyMacroMappings(knobSpec, val) {
    if (!knobSpec) return;
    const span = knobSpec.max - knobSpec.min || 1;
    const norm = Math.max(0, Math.min(1, (val - knobSpec.min) / span));
    const list = state.macroMap && state.macroMap[knobSpec.id];
    let updatedAny = false;
    if (list && list.length) {
      list.forEach((m) => {
        const tr = HX.track ? HX.track(m.trackId) : null;
        const dev = tr && tr.devices && tr.devices[m.devIdx];
        const p = dev && dev.params && dev.params[m.paramIdx];
        if (!p) return;
        const lo = (Number.isFinite(m.minPct) ? m.minPct : 0) / 100;
        const hi = (Number.isFinite(m.maxPct) ? m.maxPct : 100) / 100;
        setDeviceParamNorm(tr, dev, m.devIdx, p, m.paramIdx, lo + norm * (hi - lo), false);
        updatedAny = true;
      });
    }
    /* Also mirror built-in DJ controls directly to their linked device parameters (Entrancer or matched stock device) */
    const { targetTrack, matchRe } = resolveDefaultTarget(knobSpec.id);
    const rules = BUILTIN_DEV_PARAM_RULES[knobSpec.id];
    if (targetTrack && targetTrack.devices && targetTrack.devices.length) {
      /* 1. Exact Entrancer engine param mirror if Entrancer is on the track */
      const entIdx = targetTrack.devices.findIndex((d) => /entrancer/i.test(d.name || ''));
      const engEntry = ENGINE_MAP.find((x) => x[0] === knobSpec.id);
      if (entIdx >= 0 && engEntry) {
        const entDev = targetTrack.devices[entIdx];
        const pi = (entDev.params || []).findIndex((pp, idx) => (pp.realIndex != null ? pp.realIndex : idx) === engEntry[1]);
        if (pi >= 0) {
          const p = entDev.params[pi];
          const rawV = engEntry[2] ? engEntry[2](val) : val;
          const pSpan = (p.max - p.min) || 1;
          setDeviceParamNorm(targetTrack, entDev, entIdx, p, pi, (rawV - p.min) / pSpan, true);
          updatedAny = true;
        }
      }
      /* 2. Stock / demo device parameter link (e.g. Reverb, Delay, EQ, Compressor, Saturator) */
      if (rules && !updatedAny) {
        for (const rule of rules) {
          const di = targetTrack.devices.findIndex((d) => rule.dev.test(d.name || '') || (matchRe && matchRe.test(d.name || '')));
          if (di < 0) continue;
          const dev = targetTrack.devices[di];
          const pi = (dev.params || []).findIndex((pp) => rule.param.test(pp.n || pp.l || pp.k || ''));
          if (pi >= 0) {
            setDeviceParamNorm(targetTrack, dev, di, dev.params[pi], pi, norm, true);
            updatedAny = true;
          }
        }
      }
      /* 3. Fallback: if the currently selected track in Device View is targetTrack and still no param matched, link first param of matched device */
      if (!updatedAny && matchRe) {
        const di = targetTrack.devices.findIndex((d) => matchRe.test(d.name || ''));
        if (di >= 0 && targetTrack.devices[di].params && targetTrack.devices[di].params[0]) {
          setDeviceParamNorm(targetTrack, targetTrack.devices[di], di, targetTrack.devices[di].params[0], 0, norm, true);
        }
      }
    }
  }

  HX.djMacroMap = {
    isArmed() { return !!(state.mapMode && state.mappingKnob); },
    mappedLabel(trackId, devIdx, paramIdx) {
      for (const k of KNOBS) {
        const list = state.macroMap[k.id] || [];
        if (list.some((m) => m.trackId === trackId && m.devIdx === devIdx && m.paramIdx === paramIdx)) {
          return knobLabel(k);
        }
      }
      return null;
    },
    bind(t, d, di, p, pi) {
      const kid = state.mappingKnob;
      if (!kid || !t || !d || !p) return;
      const k = KNOBS.find((x) => x.id === kid);
      const list = state.macroMap[kid] = state.macroMap[kid] || [];
      const exists = list.find((m) => m.trackId === t.id && m.devIdx === di && m.paramIdx === pi);
      if (!exists) {
        list.push({
          trackId: t.id, trackName: t.name, devIdx: di, devName: d.name,
          paramIdx: pi, paramName: p.n, minPct: 0, maxPct: 100,
        });
        saveMacroMap();
      }
      if (k) applyMacroMappings(k, state[kid]);
      if (HX.toast) HX.toast(`Mapped "${k ? knobLabel(k) : kid}" → ${t.name} · ${d.name} · ${p.n}`, 2600);
      render();
      if (HX.renderDevices) HX.renderDevices();
    },
  };

  let editPop = null;
  function closeKnobEditor() {
    if (editPop) { editPop.remove(); editPop = null; }
  }
  function openKnobEditor(k, anchor) {
    closeKnobEditor();
    const h = HX.h;
    const maps = state.macroMap[k.id] = state.macroMap[k.id] || [];
    const nameInp = h('input.dj-edit-inp', {
      type: 'text', value: knobLabel(k), placeholder: k.label, 'aria-label': 'Knob name',
      oninput: (e) => {
        const v = e.target.value.trim();
        if (v && v !== k.label) state.customLabels[k.id] = v;
        else delete state.customLabels[k.id];
        saveCustomLabels();
        const lblEl = document.querySelector(`[data-learn="${k.id}"] .dj-knob-name`);
        if (lblEl) lblEl.textContent = knobLabel(k);
      },
    });
    const listEl = h('div.dj-edit-list');
    const renderMaps = () => {
      listEl.replaceChildren();
      if (!maps.length) {
        listEl.append(h('div.dj-edit-empty', null, 'Not mapped to a custom device parameter yet. Click "Pick in Device View" or choose one below.'));
        return;
      }
      maps.forEach((m, mi) => {
        const minIn = h('input.dj-edit-pct', {
          type: 'number', min: '0', max: '100', value: String(m.minPct ?? 0), 'aria-label': 'Min %',
          onchange: (e) => { m.minPct = Math.max(0, Math.min(100, parseInt(e.target.value, 10) || 0)); saveMacroMap(); applyMacroMappings(k, state[k.id]); },
        });
        const maxIn = h('input.dj-edit-pct', {
          type: 'number', min: '0', max: '100', value: String(m.maxPct ?? 100), 'aria-label': 'Max %',
          onchange: (e) => { m.maxPct = Math.max(0, Math.min(100, parseInt(e.target.value, 10) || 100)); saveMacroMap(); applyMacroMappings(k, state[k.id]); },
        });
        listEl.append(h('div.dj-edit-map-row', null,
          h('span.dj-edit-map-name', { title: `${m.trackName || m.trackId} · ${m.devName} · ${m.paramName}` }, `${m.devName} · ${m.paramName}`),
          h('span.dj-edit-range', null, minIn, '–', maxIn, '%'),
          h('button.dj-edit-rm', {
            type: 'button', title: 'Remove mapping', 'aria-label': 'Remove mapping',
            onclick: () => { maps.splice(mi, 1); saveMacroMap(); renderMaps(); render(); if (HX.renderDevices) HX.renderDevices(); },
          }, '×')));
      });
    };
    renderMaps();

    /* Quick dropdown of all devices/parameters across session tracks */
    const sel = h('select.dj-edit-sel', { 'aria-label': 'Quick map to device parameter' }, h('option', { value: '' }, '+ Map to device parameter…'));
    const allTrks = HX.allTracks ? HX.allTracks() : [];
    allTrks.forEach((tr) => {
      (tr.devices || []).forEach((dev, di) => {
        (dev.params || []).forEach((p, pi) => {
          sel.append(h('option', { value: JSON.stringify([tr.id, di, pi]) }, `${tr.name} · ${dev.name} · ${p.n}`));
        });
      });
    });
    sel.onchange = () => {
      if (!sel.value) return;
      try {
        const [tid, di, pi] = JSON.parse(sel.value);
        const tr = HX.track ? HX.track(tid) : null;
        const dev = tr && tr.devices && tr.devices[di];
        const p = dev && dev.params && dev.params[pi];
        if (tr && dev && p) {
          state.mappingKnob = k.id;
          HX.djMacroMap.bind(tr, dev, di, p, pi);
          renderMaps();
        }
      } catch (e) {}
      sel.value = '';
    };

    const pickBtn = h('button.dj-edit-btn.primary', {
      type: 'button',
      onclick: () => { closeKnobEditor(); setMapMode(true, k.id); if (HX.toast) HX.toast(`Click any parameter in Device View below to map "${knobLabel(k)}"`, 3000); },
    }, 'Pick in Device View');
    const addFxBtn = h('button.dj-edit-btn', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        const tr = busTrack(state.bus) || (sess() && sess().master) || (HX.track && HX.track(HX.S && HX.S.ui && HX.S.ui.trackId));
        const app = document.getElementById('app');
        if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
        if (tr && HX.select) HX.select(tr.id);
        if (HX.openDevicePicker) HX.openDevicePicker(tr, addFxBtn);
      },
    }, '+ Add Device');

    const pop = h('div.dj-edit-pop', { role: 'dialog', 'aria-label': `Edit ${knobLabel(k)} macro` },
      h('div.dj-edit-head', null,
        h('b', null, 'Edit Macro Knob'),
        h('button.dj-edit-close', { type: 'button', 'aria-label': 'Close', onclick: closeKnobEditor }, '×')),
      h('label.dj-edit-field', null, h('span', null, 'Label'), nameInp),
      h('div.dj-edit-actions', null, pickBtn, addFxBtn),
      h('div.dj-edit-sub', null, 'Mapped Device Parameters'),
      listEl,
      sel);
    pop.addEventListener('pointerdown', (e) => e.stopPropagation());
    document.body.appendChild(pop);
    editPop = pop;
    if (anchor && anchor.getBoundingClientRect) {
      const r = anchor.getBoundingClientRect();
      const pw = 290, ph = pop.offsetHeight || 240;
      const left = Math.max(10, Math.min(window.innerWidth - pw - 10, r.left));
      const top = (r.bottom + ph + 10 <= window.innerHeight) ? r.bottom + 6 : Math.max(10, r.top - ph - 6);
      pop.style.left = left + 'px';
      pop.style.top = top + 'px';
    }
    const onOutside = (ev) => {
      if (editPop && !editPop.contains(ev.target) && !ev.target.closest('.hx-pick')) {
        closeKnobEditor();
        document.removeEventListener('pointerdown', onOutside);
      }
    };
    setTimeout(() => document.addEventListener('pointerdown', onOutside), 0);
  }

  /* Open the bottom Device view for the track & device that a DJ / Mini-FX control drives */
  let lastOpenedControl = null;
  function openDeviceForControl(paramId, opts) {
    const s = sess();
    if (!s) return;
    const app = document.getElementById('app');
    const isBottomOpen = !!(app && !app.classList.contains('bottom-min'));
    if (opts && opts.allowToggle === true && isBottomOpen && lastOpenedControl === paramId && HX.S && HX.S.ui && HX.S.ui.bottom === 'devices') {
      lastOpenedControl = null;
      if (HX.toggleBottom) HX.toggleBottom();
      const djChainBtn = document.getElementById('djChain');
      if (djChainBtn) djChainBtn.classList.remove('active');
      return;
    }
    const all = HX.allTracks ? HX.allTracks() : [];
    let targetTrack = null;
    let targetDevIdx = null;
    let matchRe = null;
    const customMaps = state.macroMap && state.macroMap[paramId];
    if (customMaps && customMaps.length) {
      const first = customMaps[0];
      targetTrack = HX.track ? HX.track(first.trackId) : all.find(t => t && t.id === first.trackId);
      targetDevIdx = first.devIdx;
    }
    if (!targetTrack && state.connected && link.trackId != null) {
      targetTrack = HX.track ? HX.track(link.trackId) : all.find(t => t && t.id === link.trackId);
      matchRe = /entrancer/i;
    }
    if (!targetTrack) {
      if (/^(reverb_mix|reverb_size|washout)$/.test(paramId)) {
        targetTrack = (s.returns || []).find(t => /reverb/i.test(t.name)) || s.master;
        matchRe = /reverb|entrancer/i;
      } else if (/^(delay_mix|delay_fb)$/.test(paramId)) {
        targetTrack = (s.returns || []).find(t => /delay/i.test(t.name)) || all.find(t => (t.devices || []).some(d => /delay/i.test(d.name))) || s.master;
        matchRe = /delay|entrancer/i;
      } else if (/^(warmth|saturation|distortion)$/.test(paramId)) {
        targetTrack = all.find(t => (t.devices || []).some(d => /dist|sat|warm|drive|tape/i.test(d.name))) || s.master;
        matchRe = /dist|sat|warm|drive|tape|comp|entrancer/i;
      } else if (paramId === 'pump_depth') {
        targetTrack = all.find(t => (t.devices || []).some(d => /sidechain/i.test(d.name))) || s.master;
        matchRe = /sidechain|comp|entrancer/i;
      } else if (/^(filter_pos|filter_res|filter_drift|iso_low|iso_mid|iso_high|keep_lows_hz)$/.test(paramId)) {
        targetTrack = busTrack(state.bus) || (state.bus === 'master' ? s.master : all.find(t => BUS_MATCH[state.bus] && BUS_MATCH[state.bus].test(t.name || ''))) || s.master;
        matchRe = /entrancer|eq|filter|limiter/i;
      } else {
        targetTrack = busTrack(state.bus) || s.master;
        matchRe = /entrancer|phaser|chorus|limiter|comp|eq/i;
      }
    }
    if (!targetTrack) return;
    lastOpenedControl = paramId;
    if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
    if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
    if (HX.select) HX.select(targetTrack.id);
    if (HX.emit) HX.emit('bottom');
    if (HX.renderDevices) HX.renderDevices();
    const djChainBtn = document.getElementById('djChain');
    if (djChainBtn) djChainBtn.classList.add('active');
    const rafFn = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
    rafFn(() => {
      const chain = document.querySelector('.dev-chain');
      if (!chain) return;
      const devs = Array.from(chain.querySelectorAll('.dev'));
      let hit = (targetDevIdx != null && devs[targetDevIdx]) || (state.connected && link.pluginIndex != null && devs[link.pluginIndex]) || null;
      if (!hit && matchRe) hit = devs.find(d => matchRe.test(d.querySelector('.dev-t b')?.textContent || ''));
      if (!hit) hit = devs[0];
      if (hit) {
        devs.forEach(d => d.classList.remove('dj-focus'));
        hit.classList.add('dj-focus');
        if (hit.scrollIntoView) hit.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
        const devName = hit.querySelector('.dev-t b')?.textContent || 'Device';
        if (HX.toast) HX.toast(`Opened ${targetTrack.name} · ${devName}`, 1800);
        setTimeout(() => hit.classList.remove('dj-focus'), 1800);
      }
    });
  }
  HX.openDeviceForDjControl = openDeviceForControl;

  const _svgNS = 'http://www.w3.org/2000/svg';
  const _polar = (cx, cy, r, deg) => {
    const rad = (deg - 90) * Math.PI / 180;
    return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
  };
  const _arcPath = (cx, cy, r, a0, a1) => {
    if (Math.abs(a1 - a0) < 0.5) return '';
    const s = a0 < a1 ? a0 : a1, e = a0 < a1 ? a1 : a0;
    const [x0, y0] = _polar(cx, cy, r, s), [x1, y1] = _polar(cx, cy, r, e);
    return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${r} ${r} 0 ${(e - s) > 180 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  };
  function makeDjKnobEl(k, idx, root) {
    const h = HX.h;
    const gid = 'djPrismG' + idx;
    const bi = k.min < 0 && k.max > 0;
    const mkSvg = (tag, attrs) => {
      const el = document.createElementNS ? document.createElementNS(_svgNS, tag) : document.createElement(tag);
      if (attrs) Object.keys(attrs).forEach((ak) => el.setAttribute(ak, attrs[ak]));
      return el;
    };
    const svg = mkSvg('svg', { viewBox: '0 0 80 80', class: 'fx-knob-svg', 'aria-hidden': 'true' });
    const defs = mkSvg('defs');
    const grad = mkSvg('linearGradient', { id: gid, x1: '0%', y1: '0%', x2: '100%', y2: '100%' });
    [['0%', '#b098f0'], ['25%', '#d9967a'], ['50%', '#c8b37c'], ['75%', '#93b39a'], ['100%', '#8eaab8']].forEach(([off, col]) => {
      grad.appendChild(mkSvg('stop', { offset: off, 'stop-color': col }));
    });
    defs.appendChild(grad);
    svg.appendChild(defs);
    for (let i = 0; i <= 10; i++) {
      const a = -135 + i * 27;
      const [x0, y0] = _polar(40, 40, 35.5, a), [x1, y1] = _polar(40, 40, i % 5 === 0 ? 39 : 37.8, a);
      svg.appendChild(mkSvg('line', {
        x1: x0.toFixed(1), y1: y0.toFixed(1), x2: x1.toFixed(1), y2: y1.toFixed(1),
        class: 'fx-tick' + (i % 5 === 0 ? ' maj' : ''),
      }));
    }
    svg.appendChild(mkSvg('path', { class: 'fx-arc-bg', d: _arcPath(40, 40, 31, -135, 135) }));
    const fgPath = mkSvg('path', { class: 'fx-arc-fg', stroke: 'url(#' + gid + ')', d: '' });
    svg.appendChild(fgPath);
    const cap = h('div.fx-cap', null, h('div.fx-cap-inner', null, h('span.fx-needle')));
    const dial = h('div.fx-knob.dj-rotary', {
      role: 'slider', tabindex: '0', 'data-rotary': k.id,
      'aria-label': k.label, 'aria-valuemin': String(k.min), 'aria-valuemax': String(k.max),
      title: 'Drag to turn · Double-click to open device · ⌥-click to reset',
      'data-info': `${k.label} · drag up/down (Shift = fine) · double-click to open device · ⌥-click to reset`,
      style: { '--prism-delay': (-idx * 1.1) + 's' },
    }, svg, cap);

    const syncDial = (v) => {
      const span = k.max - k.min;
      const norm = Math.max(0, Math.min(1, (v - k.min) / span));
      const deg = -135 + norm * 270;
      if (dial.style && dial.style.setProperty) dial.style.setProperty('--norm', norm.toFixed(3));
      if (cap.style && cap.style.setProperty) cap.style.setProperty('--deg', deg.toFixed(1) + 'deg');
      dial.classList.toggle('active', bi ? Math.abs(v) >= 0.015 : norm > 0.005);
      if (fgPath) fgPath.setAttribute('d', bi ? _arcPath(40, 40, 31, 0, deg) : _arcPath(40, 40, 31, -135, deg));
      dial.setAttribute('aria-valuenow', String(v));
      dial.setAttribute('aria-valuetext', k.fmt(v));
      const vEl = root.querySelector ? root.querySelector('#val_' + k.id) : null;
      if (vEl) vEl.textContent = k.fmt(v);
    };
    const commitVal = (nv) => {
      const clamped = Math.max(k.min, Math.min(k.max, +(nv).toFixed(k.step >= 1 ? 0 : 2)));
      state[k.id] = clamped;
      if (k.id === 'saturation' && !(state.macroMap.saturation && state.macroMap.saturation.length)) {
        state.warmth = clamped;
      }
      syncDial(clamped);
      applyMacroMappings(k, clamped);
      if (HX.recordAutomationPoint) HX.recordAutomationPoint(k.id, clamped);
      pushState();
    };
    syncDial(state[k.id]);

    dial.onpointerdown = (e) => {
      if (state.midiLearn || e.button !== 0) return;
      if (e.altKey) { e.preventDefault(); e.stopPropagation(); commitVal(k.def); return; }
      if (state.mapMode) {
        e.preventDefault(); e.stopPropagation();
        state.mappingKnob = k.id;
        if (HX.toast) HX.toast(`Click any parameter in Device View below to map "${knobLabel(k)}"`, 2600);
        render();
        return;
      }
      e.preventDefault();
      dial.focus();
      const startY = e.clientY, startX = e.clientX, startV = state[k.id], span = k.max - k.min;
      let moved = false;
      dial.classList.add('dragging');
      const move = (ev) => {
        if (!moved && Math.hypot(ev.clientX - startX, ev.clientY - startY) >= 6) moved = true;
        if (!moved) return;
        const sens = ev.shiftKey ? 480 : 140;
        commitVal(startV + ((startY - ev.clientY) / sens) * span);
      };
      const up = () => {
        dial.classList.remove('dragging');
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    };
    dial.ondblclick = (e) => {
      if (state.midiLearn) return;
      e.stopPropagation();
      openDeviceForControl(k.id);
    };
    dial.addEventListener('wheel', (e) => {
      e.preventDefault(); e.stopPropagation();
      commitVal(state[k.id] + (e.deltaY < 0 ? 1 : -1) * (e.shiftKey ? 0.01 : 0.04) * (k.max - k.min));
    }, { passive: false });
    dial.addEventListener('keydown', (e) => {
      const step = (e.shiftKey ? 0.01 : 0.05) * (k.max - k.min);
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); commitVal(state[k.id] + step); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); commitVal(state[k.id] - step); }
      else if (e.key === 'Backspace' || e.key === 'Delete') { e.preventDefault(); commitVal(k.def); }
      else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openDeviceForControl(k.id); }
    });
    return dial;
  }

  function makeDjFaderEl(f, idx, root) {
    const h = HX.h;
    const fill = h('div.fx-fader-fill');
    const thumb = h('div.fx-fader-cap');
    const track = h('div.fx-fader-track.dj-fader-track', {
      role: 'slider', tabindex: '0', 'data-param': f.id,
      'aria-label': f.label, 'aria-valuemin': String(f.min), 'aria-valuemax': String(f.max),
      title: 'Drag to adjust · Double-click to open device · ⌥-click to reset',
      'data-info': `${f.label} · drag (Shift = fine) · double-click to open device · ⌥-click to reset`,
      style: { '--prism-delay': (-idx * 1.8) + 's' },
    }, h('div.fx-fader-ticks', { 'aria-hidden': 'true' }), fill, thumb);

    const syncFader = (v) => {
      const pct = Math.max(0, Math.min(100, ((v - f.min) / (f.max - f.min)) * 100));
      fill.style.height = pct.toFixed(1) + '%';
      thumb.style.bottom = `calc(${pct.toFixed(1)}% - 9px)`;
      track.classList.toggle('active', pct > 0.5);
      track.setAttribute('aria-valuenow', String(v));
      track.setAttribute('aria-valuetext', f.fmt(v));
      const vEl = root.querySelector('#val_' + f.id);
      if (vEl) vEl.textContent = f.fmt(v);
    };
    const commitVal = (nv) => {
      const clamped = Math.max(f.min, Math.min(f.max, +(nv).toFixed(f.step >= 1 ? 0 : 2)));
      state[f.id] = clamped;
      syncFader(clamped);
      applyMacroMappings(f, clamped);
      if (HX.recordAutomationPoint) HX.recordAutomationPoint(f.id, clamped);
      pushState();
    };
    syncFader(state[f.id]);

    track.onpointerdown = (e) => {
      if (state.midiLearn || e.button !== 0) return;
      if (e.altKey) { e.preventDefault(); e.stopPropagation(); commitVal(f.def); return; }
      e.preventDefault();
      track.focus();
      const startY = e.clientY, startX = e.clientX, startV = state[f.id], span = f.max - f.min;
      const onCap = !!e.target.closest('.fx-fader-cap');
      let moved = false;
      track.classList.add('dragging');
      const setFromY = (cy) => {
        const r = track.getBoundingClientRect();
        const norm = Math.max(0, Math.min(1, (r.bottom - cy) / Math.max(1, r.height)));
        commitVal(f.min + norm * span);
      };
      const move = (ev) => {
        if (!moved && Math.hypot(ev.clientX - startX, ev.clientY - startY) >= 4) moved = true;
        if (!moved) return;
        if (ev.shiftKey) commitVal(startV + ((startY - ev.clientY) / 420) * span);
        else setFromY(ev.clientY);
      };
      const up = (ev) => {
        track.classList.remove('dragging');
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        if (!moved && !onCap) setFromY(ev.clientY);
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    };
    track.ondblclick = (e) => {
      if (state.midiLearn) return;
      e.stopPropagation();
      openDeviceForControl(f.id);
    };
    track.addEventListener('wheel', (e) => {
      e.preventDefault(); e.stopPropagation();
      commitVal(state[f.id] + (e.deltaY < 0 ? 1 : -1) * (e.shiftKey ? 0.01 : 0.04) * (f.max - f.min));
    }, { passive: false });
    track.addEventListener('keydown', (e) => {
      const step = (e.shiftKey ? 0.01 : 0.05) * (f.max - f.min);
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); commitVal(state[f.id] + step); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); commitVal(state[f.id] - step); }
      else if (e.key === 'Backspace' || e.key === 'Delete') { e.preventDefault(); commitVal(f.def); }
      else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openDeviceForControl(f.id); }
    });
    return track;
  }

  function render() {
    const root = document.getElementById('viewDj');
    if (!root) return;
    root.dataset.djTheme = state.theme;
    const app = document.getElementById('app');
    if (app && !app.dataset.djPeek) app.dataset.djPeek = state.peek;
    ensurePeekResizer();
    const h = HX.h;
    const opt = (v, label, cur) => h('option', { value: v, selected: cur === v }, label);
    const cls = (...c) => c.filter(Boolean).join(' ') || null;
    const ccBadge = id => {
      const c = ccFor(id);
      if (!c) return null;
      const busName = { master: 'Master', drums: 'Drums', music: 'Music', vocals: 'Vocals' }[state.bus] || 'Master';
      const spec = ALL_PARAMS.find(x => x.id === id);
      const pName = spec ? spec.label : id.replace(/^pad:/, '');
      return h('span.dj-cc', { title: `${c} → ${busName} · ${pName}` }, `${c} · ${busName}: ${pName}`);
    };
    const midiLabel = state.midiLearn
      ? (state.learningParam ? `Twist MIDI CC for ${state.learningParam}…` : 'MIDI Learn: click any fader/knob/pad')
      : 'MIDI Learn';
    const mappedCount = Object.keys(state.midiMap).length;

    root.replaceChildren(
      h('div.dj-bar', null,
        h('span.dj-title', null, 'DJ Mode'),
        state.connected
          ? h('span.dj-live-badge', { 'data-info': 'The 11 Performance Macros, the 3 Master Faders, Drift bars, Delay mode/division, Keep Lows and Drop drive the HypnoMix Entrancer plug-in on ' + (BUS_NAMES[state.bus] || state.bus) + '. The Isolator, its kills, Sub Hz and the Release FX pads are not in the plug-in yet' }, 'Engine: Entrancer on ' + (BUS_NAMES[state.bus] || state.bus))
          : h('span.dj-preview-badge', { 'data-info': 'Preview only: ' + (link.reason || 'the Studio engine is not running') + '. The knobs do not change the sound until the HypnoMix Entrancer plug-in is on the bus' }, 'Preview only: ' + (link.reason ? 'not connected' : 'engine not running')),
        h('div.dj-peek-seg', { role: 'group', 'aria-label': 'Top strip view' },
          ['arrange', 'session', 'off'].map(m => h('button', {
            type: 'button',
            class: cls(state.peek === m && 'active'),
            'data-peek': m,
          }, m === 'off' ? 'Hide Strip' : m[0].toUpperCase() + m.slice(1)))),
        h('label', null, 'Bus: ', h('select#djBus', null,
          opt('master', 'Master', state.bus), opt('drums', 'Drums Group', state.bus),
          opt('music', 'Music Group', state.bus), opt('vocals', 'Vocals Group', state.bus))),
        h('label', null, 'Preset: ', h('select#djPreset', null,
          PRESET_GROUPS.map(g => h('optgroup', { label: g.genre },
            g.items.map(it => opt(it.id, it.label, state.preset)))))),
        h('label', null, 'Gear Theme: ', h('select#djTheme', null,
          opt('analog', 'Classic Analog', state.theme), opt('retro', 'Retro Console', state.theme),
          opt('club', 'Modern Club', state.theme), opt('neon', 'Neon Rack', state.theme),
          opt('studio', 'System Default', state.theme))),
        h('button#djLatch', { class: cls(state.latch && 'active'), type: 'button' }, 'Latch Pads'),
        h('button#djChain', { class: cls(app && !app.classList.contains('bottom-min') && 'active'), type: 'button', title: 'Show or hide the Device Chain bar below DJ Mode' }, 'Device Chain'),
        h('button#djMapMode', { class: cls('dj-map-btn', state.mapMode && 'active'), type: 'button', title: 'Ableton-style Macro Map: click a DJ knob, then click any parameter in Device View to link them' }, state.mapMode ? 'Done Mapping' : 'Map'),
        h('button#djAddFx', { type: 'button', title: 'Add a plug-in / device to this bus so you can map DJ knobs to it' }, '+ Add FX'),
        h('button#djMidi', { class: cls(state.midiLearn && 'active'), type: 'button' }, midiLabel),
        mappedCount ? h('button#djClearMidi', { type: 'button' }, `Clear MIDI (${mappedCount})`) : null,
        h('button#djReset', { type: 'button' }, 'Reset')),

      h('div.dj-grid', null,
        h('div.dj-panel', null,
          h('h3', { 'data-info': 'Isolator, kills and Sub Hz are not in the HypnoMix Entrancer engine plug-in: they shape the offline render (Bounce) only, not what you hear live' }, '3-Band Isolator & Sub', h('span.dj-hint', null, 'offline only')),
          h('div.dj-fader-bank', null, ISO_FADERS.map((f, idx) =>
            h('div', {
              class: cls('dj-fader-col', state.learningParam === f.id && 'learning'),
              'data-learn': f.id,
              title: `${f.label} · double-click card or fader to open device`,
              style: { '--prism-delay': (-idx * 1.8) + 's' },
              ondblclick: (e) => {
                if (state.midiLearn) return;
                if (e.target && e.target.closest && e.target.closest('button')) return;
                e.stopPropagation();
                openDeviceForControl(f.id);
              },
            },
              h('span.dj-fader-lbl', null, f.label),
              ccBadge(f.id),
              makeDjFaderEl(f, idx, root),
              h('span.dj-knob-val', { id: 'val_' + f.id }, f.fmt(state[f.id])),
              f.kill ? h('button', { class: cls('dj-kill', state['kill_' + f.kill] && 'killed'), 'data-kill': f.kill, type: 'button' }, 'KILL') : null)))),

        h('div.dj-panel', null,
          h('h3', { 'data-info': state.connected ? 'These drive the HypnoMix Entrancer plug-in and any custom-mapped device parameters' : 'Double-click any knob or card to open its device · ✎ to map/rename · ⌥-click to reset' },
            h('span#djMacrosCount', null, `Performance Macros (${KNOBS.filter(k => !k.extraFill).length})`),
            h('span.dj-hint', null, state.mapMode ? `Mapping "${knobLabel(KNOBS.find(x => x.id === state.mappingKnob) || KNOBS[0])}" → click any parameter in Device View` : 'Double-click knob/card → open device · ✎ → map/rename · ⌥-click → reset')),
          h('div.dj-knobs#djKnobsGrid', null, KNOBS.map((k, idx) => {
            const maps = state.macroMap[k.id] || [];
            const mapSummary = maps.length === 1 ? `${maps[0].devName} · ${maps[0].paramName}` : maps.length > 1 ? `${maps.length} params mapped` : null;
            const editBtn = h('button.dj-knob-edit', {
              type: 'button', title: 'Edit / Map knob to a Device parameter', 'aria-label': `Edit ${knobLabel(k)}`,
              onclick: (e) => { e.stopPropagation(); openKnobEditor(k, editBtn); },
            }, '✎');
            return h('div', {
              class: cls('dj-knob', k.hasDelayOpts && 'wide', k.isCustom && 'custom-slot', state.learningParam === k.id && 'learning', state.mapMode && state.mappingKnob === k.id && 'mapping', maps.length && 'mapped'),
              'data-learn': k.id,
              'data-extra-fill': k.extraFill ? '1' : null,
              hidden: !!(k.extraFill && !maps.length && !(state.customLabels && state.customLabels[k.id])),
              title: `${knobLabel(k)} · double-click knob or card to open device`,
              style: { '--prism-delay': (-idx * 1.1) + 's' },
              ondblclick: (e) => {
                if (state.midiLearn) return;
                if (e.target && e.target.closest && e.target.closest('button')) return;
                e.stopPropagation();
                openDeviceForControl(k.id);
              },
              oncontextmenu: (e) => { e.preventDefault(); openKnobEditor(k, e.currentTarget); },
            },
              h('div.dj-knob-head', {
                title: 'Double-click to open this effect in Device View',
                onclick: (e) => {
                  if (state.midiLearn) return;
                  if (e.target && e.target.closest && e.target.closest('.dj-knob-edit')) return;
                  if (state.mapMode) { e.stopPropagation(); state.mappingKnob = k.id; render(); }
                },
              },
                h('span.dj-knob-name', null, knobLabel(k)),
                ccBadge(k.id),
                h('span.dj-knob-val', { id: 'val_' + k.id }, k.fmt(state[k.id])),
                editBtn),
              k.hasDelayOpts
                ? h('div.dj-delay-body', null,
                    h('div.dj-knob-sub.delay-side', { role: 'group', 'aria-label': 'Delay mode' },
                      DELAY_MODES.map(m => h('button', { type: 'button', class: cls(state.delay_mode === m && 'on'), 'data-dmode': m, title: `Delay type: ${m}` }, m === 'pingpong' ? 'ping' : m === 'shimmer' ? 'shim' : m))),
                    makeDjKnobEl(k, idx, root),
                    h('div.dj-knob-sub.delay-side', { role: 'group', 'aria-label': 'Delay time' },
                      DELAY_DIVS.map(d => h('button', { type: 'button', class: cls(state.delay_div === d && 'on'), 'data-ddiv': d, title: d === '1/8T' ? '1/8 Triplet delay' : `Delay time: ${d}` }, d))))
                : makeDjKnobEl(k, idx, root),
              mapSummary ? h('span.dj-map-chip', { title: 'Custom macro mapping · click to edit, × to unmap', onclick: (e) => { e.stopPropagation(); openKnobEditor(k, e.currentTarget); } },
                h('span.dj-map-chip-txt', null, mapSummary),
                h('button.dj-map-chip-x', {
                  type: 'button', title: 'Remove mapping', 'aria-label': `Unmap ${knobLabel(k)}`,
                  onclick: (e) => { e.stopPropagation(); delete state.macroMap[k.id]; saveMacroMap(); render(); if (HX.renderDevices) HX.renderDevices(); },
                }, '×')) : null,
              k.id === 'washout' ? h('div.dj-knob-sub.drop-row', null,
                h('button#djDrop.dj-drop-btn', { type: 'button', class: cls('dj-drop-btn', state.dropArmed && 'on'), 'data-action': 'drop', title: 'Return Washout to 0 on the next downbeat' }, state.dropArmed ? 'Drop Armed…' : 'Drop on Beat')) : null,
              k.hasDriftOpts ? h('div.dj-knob-sub.drift-grid', null,
                [4, 8, 16, 32].map(b => h('button', { type: 'button', class: cls(state.drift_bars === b && 'on'), 'data-dbars': String(b), title: `LFO Drift cycle: ${b} bars` }, `${b}b`))) : null,
              (() => {
                const Q = {
                  filter_pos:  [{ l: 'LP', v: -0.45 }, { l: 'Flat', v: 0 }, { l: 'HP', v: 0.45 }],
                  filter_res:  [{ l: 'Soft', v: 0.15 }, { l: 'Acid', v: 0.45 }, { l: 'Peak', v: 0.78 }],
                  reverb_mix:  [{ l: 'Hall', k: 'reverb_mode', v: 'hall' }, { l: 'Plate', k: 'reverb_mode', v: 'plate' }, { l: 'Shim', k: 'reverb_mode', v: 'shimmer' }],
                  reverb_size: [{ l: 'Room', v: 0.30 }, { l: 'Med', v: 0.65 }, { l: 'Huge', v: 0.95 }],
                  delay_fb:    [{ l: 'Slap', v: 0.20 }, { l: 'Dub', v: 0.55 }, { l: 'Inf', v: 0.82 }],
                  phaser_mix:  [{ l: '2s', k: 'phaser_stages', v: 2 }, { l: '4s', k: 'phaser_stages', v: 4 }, { l: '8s', k: 'phaser_stages', v: 8 }],
                  width_mod:   [{ l: 'Mono', v: 0 }, { l: 'Wide', v: 0.45 }, { l: 'Max', v: 0.90 }],
                  pump_depth:  [{ l: '1/4', k: 'pump_rate', v: '1/4' }, { l: '1/8', k: 'pump_rate', v: '1/8' }, { l: '1/2', k: 'pump_rate', v: '1/2' }],
                  saturation:  [{ l: 'Tape', k: 'sat_mode', v: 'tape' }, { l: 'Tube', k: 'sat_mode', v: 'tube' }, { l: 'Warm', k: 'sat_mode', v: 'warm' }],
                  distortion:  [{ l: 'Soft', k: 'dist_mode', v: 'soft' }, { l: 'Hard', k: 'dist_mode', v: 'hard' }, { l: 'Fuzz', k: 'dist_mode', v: 'fuzz' }],
                }[k.id];
                if (Q) {
                  return h('div.dj-knob-sub.quick-row', null, Q.map(opt => {
                    const isMode = !!opt.k;
                    const active = isMode ? state[opt.k] === opt.v : Math.abs((state[k.id] || 0) - opt.v) < 0.04;
                    return h('button', {
                      type: 'button',
                      class: cls(active && 'on'),
                      'data-qparam': isMode ? opt.k : k.id,
                      'data-qval': String(opt.v),
                      'data-qmode': isMode ? '1' : '0',
                      title: isMode ? `${k.label} mode: ${opt.l}` : `Set ${k.label} to ${opt.l}`,
                    }, opt.l);
                  }));
                }
                if (k.isCustom) {
                  return h('div.dj-knob-sub.quick-row', null,
                    h('button', { type: 'button', class: cls(state.mapMode && state.mappingKnob === k.id && 'on'), title: 'Map Custom macro to any Device parameter', onclick: (e) => { e.stopPropagation(); setMapMode(!(state.mapMode && state.mappingKnob === k.id), k.id); } }, 'Map'),
                    h('button', { type: 'button', title: 'Edit macro mappings & range', onclick: (e) => { e.stopPropagation(); openKnobEditor(k, e.currentTarget); } }, 'Edit'),
                    h('button', { type: 'button', title: 'Reset Custom macro to 0%', onclick: (e) => { e.stopPropagation(); state[k.id] = 0; applyMacroMappings(k, 0); render(); pushState(); } }, '0%'));
                }
                return null;
              })());
          }))),

        h('div.dj-panel', null,
          h('h3', { 'data-info': 'Warmth, Dry/Wet, Trance and Keep Lows drive the HypnoMix Entrancer plug-in' }, 'Master Faders',
            h('button#djKeepLows', { type: 'button', class: cls('dj-keeplows', state.keep_lows && 'on'), 'aria-pressed': String(!!state.keep_lows), 'data-info': 'Keep Lows: the engine plug-in keeps everything under 120 Hz dry (fixed crossover). Sub Hz in the Isolator only moves the offline render' }, 'Keep Lows')),
          h('div.dj-master-bank', null, MASTER_FADERS.map((f, idx) =>
            h('div', {
              class: cls('dj-fader-col', state.learningParam === f.id && 'learning'),
              'data-learn': f.id,
              title: `${f.label} · double-click card or fader to open device`,
              style: { '--prism-delay': (-(idx + 4) * 1.8) + 's' },
              ondblclick: (e) => {
                if (state.midiLearn) return;
                if (e.target && e.target.closest && e.target.closest('button')) return;
                e.stopPropagation();
                openDeviceForControl(f.id);
              },
            },
              h('span.dj-fader-lbl', null, f.label),
              ccBadge(f.id),
              makeDjFaderEl(f, idx + 4, root),
              h('span.dj-knob-val', { id: 'val_' + f.id }, f.fmt(state[f.id]))))))),

      h('div.dj-panel', null,
        h('h3', { 'data-info': 'Live Release FX Pads: hold (or Latch) to drive real-time beat rolls, vinyl brake, backspin, dub echo-out, and riser sweeps through the HypnoMix Entrancer DSP. Releasing snaps back to your knob values.' }, h('span', null, `Release FX Pads (${state.latch ? 'Latch' : 'Hold to Engage'})`),
          h('button#djFill.dj-keeplows', { type: 'button', 'data-info': 'Fill Now: fire a HypnoMix Turnaround fill on the next beat (needs Turnaround on this bus; add it from Browser → HypnoMix)' }, 'Turnaround Fill')),
        h('div.dj-pads', null, PADS.map(p =>
          h('button', { class: cls('dj-pad', state.activePads[p.id] && 'held', state.learningParam === 'pad:' + p.id && 'learning'), 'data-pad': p.id, 'data-learn': 'pad:' + p.id, type: 'button' },
            p.label, ccBadge('pad:' + p.id), h('small', null, `Key ${p.key}`))))));

    root.querySelectorAll('[data-peek]').forEach(btn => {
      btn.onclick = () => setPeek(btn.dataset.peek);
    });
    const dropBtn = root.querySelector('#djDrop');
    if (dropBtn) dropBtn.onclick = () => armDrop();
    root.querySelector('#djBus').onchange = e => { state.bus = e.target.value; render(); syncEngine(true).then(() => { render(); pushState(true); }); };
    root.querySelector('#djFill').onclick = async e => {
      e.stopPropagation();
      const t = busTrack(state.bus);
      if (!t || !mcpOn() || !HX.turnaround) return HX.toast && HX.toast('Turnaround Fill needs the Studio engine and a bus', 3200);
      try { if (!(await HX.turnaround.fillNow(t))) HX.toast && HX.toast('No HypnoMix Turnaround on ' + t.name + ': add it from Browser → HypnoMix', 3600); }
      catch (err) { HX.toast && HX.toast('Fill not sent: ' + err.message, 3600); }
    };
    root.querySelector('#djKeepLows').onclick = e => { e.stopPropagation(); state.keep_lows = !state.keep_lows; render(); pushState(); };
    root.querySelector('#djPreset').onchange = e => {
      cancelDrop();
      state.preset = e.target.value;
      Object.assign(state, PRESETS[state.preset]);
      render(); pushState();
    };
    root.querySelector('#djTheme').onchange = e => {
      state.theme = e.target.value;
      root.dataset.djTheme = state.theme;
      if (HX.prefs) HX.prefs.set('djTheme', state.theme);
    };
    root.querySelector('#djLatch').onclick = () => { state.latch = !state.latch; render(); };
    root.querySelector('#djChain').onclick = () => { if (HX.toggleBottom) HX.toggleBottom(); render(); };
    const mapBtn = root.querySelector('#djMapMode');
    if (mapBtn) mapBtn.onclick = () => setMapMode(!state.mapMode);
    const addFxBtn = root.querySelector('#djAddFx');
    if (addFxBtn) addFxBtn.onclick = (e) => {
      e.stopPropagation();
      const tr = busTrack(state.bus) || (sess() && sess().master);
      if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
      if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
      if (tr && HX.select) HX.select(tr.id);
      if (HX.emit) HX.emit('bottom');
      if (HX.openDevicePicker) HX.openDevicePicker(tr, addFxBtn);
    };
    root.querySelector('#djMidi').onclick = () => {
      state.midiLearn = !state.midiLearn;
      state.learningParam = null;
      if (state.midiLearn) initMidi();
      render();
    };
    const clearBtn = root.querySelector('#djClearMidi');
    if (clearBtn) clearBtn.onclick = () => { state.midiMap = {}; state.learningParam = null; saveMidiMap(); render(); };
    root.querySelector('#djReset').onclick = () => {
      cancelDrop();
      Object.assign(state, PRESETS.trance_drift, {
        preset: 'trance_drift',
        iso_low: 1, iso_mid: 1, iso_high: 1, keep_lows_hz: 120, keep_lows: true,
        kill_low: false, kill_mid: false, kill_high: false,
        delay_mode: 'pingpong', delay_div: '3/16', drift_bars: 16,
        activePads: {},
      });
      render(); pushState();
    };
    const djBarEl = root.querySelector('.dj-bar');
    if (djBarEl && HX.bindToolbarOverflow) HX.bindToolbarOverflow(djBarEl, { keepFirst: 2, label: 'More' });
    const rafFn = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
    rafFn(syncMacroGridFill);

    root.querySelectorAll('[data-learn]').forEach(el => {
      el.onclick = e => {
        if (!state.midiLearn) return;
        e.stopPropagation();
        state.learningParam = el.dataset.learn;
        render();
      };
    });

    root.querySelectorAll('[data-kill]').forEach(btn => {
      btn.onclick = e => {
        e.stopPropagation();
        const k = 'kill_' + btn.dataset.kill;
        state[k] = !state[k];
        render(); pushState();
      };
    });

    root.querySelectorAll('[data-dmode]').forEach(btn => {
      btn.onclick = e => { e.stopPropagation(); state.delay_mode = btn.dataset.dmode; render(); pushState(); };
    });
    root.querySelectorAll('[data-ddiv]').forEach(btn => {
      btn.onclick = e => { e.stopPropagation(); state.delay_div = btn.dataset.ddiv; render(); pushState(); };
    });
    root.querySelectorAll('[data-dbars]').forEach(btn => {
      btn.onclick = e => { e.stopPropagation(); state.drift_bars = parseInt(btn.dataset.dbars, 10); render(); pushState(); };
    });
    root.querySelectorAll('[data-qparam]').forEach(btn => {
      btn.onclick = e => {
        e.stopPropagation();
        const key = btn.dataset.qparam;
        const isMode = btn.dataset.qmode === '1';
        const raw = btn.dataset.qval;
        const val = isMode ? (/^\d+$/.test(raw) ? parseInt(raw, 10) : raw) : parseFloat(raw);
        state[key] = val;
        if (!isMode) {
          const kSpec = KNOBS.find(x => x.id === key);
          if (kSpec) applyMacroMappings(kSpec, val);
        }
        render(); pushState();
      };
    });

    root.querySelectorAll('[data-pad]').forEach(btn => {
      const id = btn.dataset.pad;
      if (state.latch) {
        btn.onclick = e => {
          if (state.midiLearn) return;
          e.stopPropagation();
          state.activePads[id] = !state.activePads[id];
          render(); pushState();
        };
      } else {
        const set = on => { state.activePads[id] = on; btn.classList.toggle('held', on); pushState(); };
        btn.onpointerdown = e => {
          if (state.midiLearn) return;
          e.preventDefault();
          try { if (btn.setPointerCapture) btn.setPointerCapture(e.pointerId); } catch (_) {}
          set(true);
        };
        btn.onpointerup = () => { if (!state.midiLearn) set(false); };
        btn.onpointercancel = () => { if (!state.midiLearn) set(false); };
        btn.onlostpointercapture = () => { if (!state.midiLearn && state.activePads[id]) set(false); };
        btn.onpointerleave = () => { if (!state.midiLearn && state.activePads[id]) set(false); };
      }
    });
  }

  let djScaleObs = null;
  function syncMacroGridFill() {
    const grid = document.getElementById('djKnobsGrid');
    if (!grid || !grid.isConnected || !grid.clientWidth || typeof getComputedStyle !== 'function') return;
    const tpl = getComputedStyle(grid).gridTemplateColumns || '';
    const cols = tpl.split(/\s+/).filter(Boolean).length;
    if (cols < 2) return;
    const extras = Array.from(grid.querySelectorAll('[data-extra-fill="1"]'));
    /* Base cards (13 regular + 1 wide Delay Mix = 15 cells + 4 base Custom = 19? Wait: Delay Mix is ONE of the 13, so 12 regular + 2-col Delay Mix + 4 base Custom = 18 cells) */
    const baseCells = 18;
    const rem = baseCells % cols;
    const needExtra = rem === 0 ? 0 : (cols - rem);
    let shownExtras = 0;
    extras.forEach((el, idx) => {
      const id = el.dataset.learn;
      const locked = !!((state.macroMap && state.macroMap[id] && state.macroMap[id].length) || (state.customLabels && state.customLabels[id]));
      const show = locked || idx < needExtra;
      el.hidden = !show;
      if (show) shownExtras++;
    });
    const cnt = document.getElementById('djMacrosCount');
    if (cnt) cnt.textContent = `Performance Macros (${17 + shownExtras})`;
  }
  function syncDjScale() {
    const root = document.getElementById('viewDj');
    if (!root || !root.clientHeight) return;
    const sc = Math.max(0.76, Math.min(1.18, root.clientHeight / 580));
    if (root.style && root.style.setProperty) root.style.setProperty('--dj-scale', sc.toFixed(3));
    syncMacroGridFill();
  }
  HX.renderDj = render;
  HX.djPushState = pushState;
  document.addEventListener('DOMContentLoaded', () => {
    render();
    const root = document.getElementById('viewDj');
    if (root && typeof ResizeObserver === 'function' && !djScaleObs) {
      djScaleObs = new ResizeObserver(syncDjScale);
      djScaleObs.observe(root);
      syncDjScale();
    }
  });
  /* "on enable": opening DJ Mode links the bus (adding the plug-in when it is missing); a new session or engine re-links */
  const inDj = () => !!(HX.S && HX.S.ui && HX.S.ui.view === 'dj');
  if (HX.on) {
    HX.on('view', (v) => {
      if (v === 'dj') {
        ensurePeekResizer();
        focusMasterInArrangePeek();
        syncEngine(true).then(() => { render(); pushState(true); });
      }
    });
    /* Bidirectional link: turning a mapped or Entrancer knob in Device View updates DJ Mode live */
    HX.on('param', (op) => {
      if (_syncingDjToDevice || !op || op.param !== 'devParam' || !Array.isArray(op.key)) return;
      const [di, pi] = op.key;
      const tr = HX.track ? HX.track(op.trackId) : null;
      const dev = tr && tr.devices && tr.devices[di];
      const p = dev && dev.params && dev.params[pi];
      if (!p) return;
      let changed = false;
      /* Check custom macro maps */
      for (const spec of ALL_PARAMS) {
        const list = state.macroMap && state.macroMap[spec.id];
        if (!list || !list.length) continue;
        const m = list.find((x) => x.trackId === op.trackId && x.devIdx === di && x.paramIdx === pi);
        if (!m) continue;
        const pNorm = (p.log && p.min > 0 && p.max > p.min)
          ? Math.log(Math.max(p.min, p.v) / p.min) / Math.log(p.max / p.min)
          : (p.v - p.min) / ((p.max - p.min) || 1);
        const lo = (Number.isFinite(m.minPct) ? m.minPct : 0) / 100;
        const hi = (Number.isFinite(m.maxPct) ? m.maxPct : 100) / 100;
        const kNorm = Math.abs(hi - lo) > 1e-6 ? Math.max(0, Math.min(1, (pNorm - lo) / (hi - lo))) : pNorm;
        const nextV = +(spec.min + kNorm * (spec.max - spec.min)).toFixed(spec.step >= 1 ? 0 : 2);
        if (Math.abs(state[spec.id] - nextV) > 1e-4) { state[spec.id] = nextV; changed = true; }
      }
      /* Check Entrancer direct params */
      if (/entrancer/i.test((dev && dev.name) || '')) {
        const realIx = p.realIndex != null ? p.realIndex : pi;
        const entry = ENGINE_MAP.find((x) => x[1] === realIx);
        if (entry) {
          const nextV = entry[3] ? entry[3](p.v) : +p.v;
          if (state[entry[0]] !== nextV) { state[entry[0]] = nextV; changed = true; }
        }
      }
      if (changed && inDj()) render();
    });
    HX.on('scale', () => { if (inDj() && state.peek === 'arrange') focusMasterInArrangePeek(); });
    /* 'session' also comes with refreshes: re-link only when the linked bus is gone or the bus name now means another track */
    HX.on('session', () => {
      if (!inDj()) { if (state.connected) unlink(''); return; }
      const t = busTrack(state.bus);
      if (state.connected && t && t.id === link.trackId) return;
      syncEngine(true).then(() => { render(); pushState(true); });
    });
    /* groups.js marks group buses a moment after a load ('session-light'): try the link again then */
    HX.on('session-light', () => {
      /* only after a "no such bus" miss: any other failure keeps the 4 s retry limit ('session-light' comes often) */
      if (!inDj() || state.connected || link.busy || state.bus === 'master' || !link.noBus || !busTrack(state.bus)) return;
      syncEngine(true).then(() => { render(); pushState(true); });
    });
    /* the engine stopped or went away: the badge and the server's owner go back to the app at once */
    HX.on('live', () => {
      if (mcpOn() || !state.connected) return;
      unlink('Start the Studio engine to hear DJ Mode');
      render(); pushState(true);
    });
  }
})();
