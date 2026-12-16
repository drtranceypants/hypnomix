/* HypnoMix Studio · Full-Screen Master Control Surface Companion & Hardware Popover Menu
 * Exposes: window.HX.controllerCompanion
 *
 * Features:
 *   - Extensible multi-controller registry (CONTROLLERS):
 *       * push3         : Ableton Push 3 full-screen companion (Top bar, 11 Mode Pills,
 *                         Touch Strip Ribbon, 8 Touch-Sensitive Encoders, 960x160 Live LCD,
 *                         Pedalboard Subbar, 64-Pad Vivid RGB Matrix w/ 650ms Looper hold-delete,
 *                         Physical Button Mirrors, Quick Looper Controls, External MIDI Learn)
 *       * push2         : Ableton Push 2 compatible full-screen layout with 960x160 LCD,
 *                         64-pad matrix, Touch Strip, and Push 2 pressure / aftertouch notes
 *       * external_midi : Full-screen 8-Knob Bank (3 banks = 24 assignable rotary SVG dials)
 *                         for Akai LPD8, Korg nanoKONTROL2, X-Touch Mini, MIDI Fighter
 *                         Twister, Arturia BeatStep, Novation Launch Control, or any USB/TRS
 *                         controller via Mac USB or Push 3 Port 3, with per-knob Learn CC,
 *                         live incoming MIDI CC monitor, and active plugin target selector
 *   - Single clean status-bar hardware menu (mountMenu(btnEl)):
 *       * Shows neutral "Controllers ▾" when idle, lights up with green dot "● Push 3 ▾"
 *         automatically when Push 3/2 hardware is detected
 *       * Crisp upward role="menu" popover with controllers, live external ports, and shortcuts
 *
 * Strict CSP safe: DOM nodes built solely via createElement / createElementNS / addEventListener.
 */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const LS_CONTROLLER = 'hx.companion.controller';
  const LS_EXT_PROFILE = 'hx.companion.extProfile';
  const LS_EXT_MAPS = 'hx.companion.extMaps';
  const LS_EXT_BANK = 'hx.companion.extBank';
  const LS_PUSH2_CURVE = 'hx.companion.push2Curve';
  const LS_LAYOUT = 'hx.companion.layout';
  const LS_LOOPER_TOUR_PREFIX = 'hx.looper.padTourSeen.';
  const PAD_CONTROLLER_RE = /\b(push\s*[23]?|launchpad|launchkey|launch\s*control|apc|maschine|mpc|mpd|lpd8|mpk|beatstep|padkontrol|nanopad|atom|quneo|linnstrument|drum\s*pad|midi\s*pad|pad\b)/i;

  const LOOPER_HOLD_DELETE_MS = 650;
  const LOOPER_DOUBLE_TAP_MS = 320;
  const DRUM_HOLD_EDIT_MS = 1200;
  const MENU_POLL_MS = 4000;
  const SURFACE_POLL_MS = 300;
  const SVG_NS = 'http://www.w3.org/2000/svg';

  /* ── Extensible Multi-Controller Registry ── */
  const CONTROLLERS = {
    push3: {
      id: 'push3',
      name: 'Ableton Push 3',
      menuName: 'Ableton Push 3',
      shortName: 'Push 3',
      kind: 'push',
      layout: 'push',
      hasLcd: true,
      hasPads: true,
      hasTouchStrip: true,
      hasMpeSlide: true,
      hasAudioInterface: true,
      defaultStatus: 'Virtual Preview',
      subtitle: '960×160 LCD · 8 Touch Encoders · 64 MPE Pads · Port 3 MIDI',
    },
    push2: {
      id: 'push2',
      name: 'Ableton Push 2',
      menuName: 'Ableton Push 2',
      shortName: 'Push 2',
      kind: 'push',
      layout: 'push',
      hasLcd: true,
      hasPads: true,
      hasTouchStrip: true,
      hasMpeSlide: false,
      hasAudioInterface: false,
      defaultStatus: 'Compatible',
      subtitle: '960×160 USB LCD · 8 Encoders · 64 Poly/Channel Pressure Pads',
      pressureNote:
        'Push 2 Pressure Mode: Supports 960×160 USB LCD, 8 capacitive encoders, Touch Strip, and 64-pad Polyphonic / Channel Aftertouch. Per-pad MPE X/Y slide and standalone Port 3 TRS MIDI are Push 3 exclusives.',
    },
    external_midi: {
      id: 'external_midi',
      name: 'External Knob Box',
      menuName: 'External Knob / Pad Controller',
      shortName: 'External MIDI',
      kind: 'external',
      layout: 'external_midi',
      hasLcd: false,
      hasPads: false,
      hasTouchStrip: false,
      defaultStatus: 'USB / Push 3 Port 3',
      subtitle: 'Akai LPD8 · nanoKONTROL2 · X-Touch Mini · Twister · BeatStep · Launch Control',
    },
  };

  /* ── 10 Push 3 / Push 2 Pad & Performance Layouts (Top-Bar Layout ▾ Switcher) ── */
  const PUSH_LAYOUTS = [
    {
      id: 'looper_drums',
      label: 'Looper + 24-Pad MPE Drums',
      short: 'Looper + MPE Drums',
      mode: 'looper',
      subtitle: 'Rows 7..4 Looper · Row 3 Live Input Bar · Rows 2..0 = 24-Pad MPE Drum Kit',
      legend: 'Row 8: Tap/2×Stop/Hold Clear · Row 4: Live Source · Rows 1–3: 24-Pad MPE Drums (Hold 1.2s → LCD Sound Editor · Drag = MPE X/Y)',
    },
    {
      id: 'looper_synth',
      label: 'Looper + 24-Pad MPE Synth',
      short: 'Looper + MPE Synth',
      mode: 'looper',
      subtitle: 'Rows 7..4 Looper · Row 3 Live Input Bar · Rows 2..0 = 24-Pad Scale-Locked MPE Synth',
      legend: 'Row 8: Tap/2×Stop/Hold Clear · Row 4: Live Source · Rows 1–3: 24-Pad Scale-Locked MPE Synth (Drag = X/Y/Z Expression)',
    },
    {
      id: 'looper_pure',
      label: 'Looper (Pure 8-Slot)',
      short: 'Looper Pure',
      mode: 'looper',
      subtitle: 'Full 8-slot looper matrix + per-slot source lock & FX controls',
      legend: 'Row 8: Tap Rec/Play/Dub · 2×Tap Stop · Hold 650ms Delete · Row 7: Arm · Row 6: Mute · Row 5: Clear · Row 4: Bars/Undo/Stop',
    },
    {
      id: 'session',
      label: 'Session Clip View',
      short: 'Session Clips',
      mode: 'session',
      subtitle: '8×8 Clip & Scene Launcher synced to bar grid',
      legend: '8×8 Clip Launch Matrix · Tap any slot to launch or stop clips synced to bar grid',
    },
    {
      id: 'mpe_synth',
      label: 'MPE Synth (64-Pad Scale)',
      short: 'MPE Synth 64-Pad',
      mode: 'mpe',
      subtitle: 'Full 64-pad Isomorphic Scale-Locked MPE Synth',
      legend: 'Full 64-Pad Scale-Locked MPE Synth · Highlighted Roots · Drag X = Pitch Bend · Drag Y = Timbre Slide',
    },
    {
      id: 'pedalboard',
      label: 'Pedalboard / Device Stompbox',
      short: 'Pedalboard FX',
      mode: 'pedalboard',
      subtitle: '960×160 Stompbox LCD · FX Slot Select, Bypass & Expressive Pads',
      legend: 'Row 8: Select FX Slot · Row 7: Bypass Active FX · Rows 1–4: Expressive Trigger Pads',
    },
    {
      id: 'dj',
      label: 'DJ Performance Touch FX',
      short: 'DJ Touch FX',
      mode: 'dj',
      subtitle: 'Beat Rolls, Filters, Hot Cues, 3-Band Kills & Deck Triggers',
      legend: 'Row 8: Beat Rolls / Brake / Riser · Row 7: Filter & Gate FX · Row 6: Hot Cues · Row 4: EQ Kills',
    },
    {
      id: 'modular',
      label: 'Modular Rack + SEQ-8',
      short: 'Modular + SEQ-8',
      mode: 'modular',
      subtitle: 'Eurorack Drum Triggers + Chromatic CV/Gate Synth Matrix',
      legend: 'Row 6: Kick/Snare/Hat/Perc Triggers · Rows 1–4: Chromatic Modular Synth Keyboard',
    },
    {
      id: 'mixer',
      label: '8-Channel Mixer VU',
      short: '8-Ch Mixer VU',
      mode: 'mixer',
      subtitle: 'Track Select, Mute/Solo & 8-Channel Level Control',
      legend: 'Rows 7–8: Track Select & Mute/Solo · Lower Rows: Fader Jump & Send Levels',
    },
    {
      id: 'visualizer',
      label: 'Rainbow Audio Visualizer',
      short: 'Rainbow Viz',
      mode: 'visualizer',
      subtitle: '8-Band Audio-Reactive Spectrum & Interactive Pad Ripples',
      legend: 'Audio-Reactive 8-Band Rainbow Spectrum — Tap any pad to spawn glowing RGB ripples!',
    },
  ];

  const PUSH_LAYOUT_BY_ID = {};
  for (let _li = 0; _li < PUSH_LAYOUTS.length; _li++) {
    PUSH_LAYOUT_BY_ID[PUSH_LAYOUTS[_li].id] = PUSH_LAYOUTS[_li];
  }

  /* ── Row 3 / Right-Deck 1-Tap Live Input & Instrument Switcher (1:1 Push 3 LED_PALETTE_RGB) ── */
  const LIVE_SOURCES = [
    { id: 'drums',        padLabel: 'DRUMS',   label: 'Drums',   kind: 'drum',  looperInput: 'drums',      rgb: [238, 58, 68],  category: null },
    { id: 'bass',         padLabel: 'BASS',    label: 'Bass',    kind: 'synth', looperInput: 'synth',      rgb: [146, 98, 240], category: 'Bass' },
    { id: 'lead',         padLabel: 'LEAD',    label: 'Lead',    kind: 'synth', looperInput: 'synth',      rgb: [46, 212, 232], category: 'Lead' },
    { id: 'pad',          padLabel: 'PAD',     label: 'Pad',     kind: 'synth', looperInput: 'synth',      rgb: [52, 138, 245], category: 'Pad' },
    { id: 'strings_keys', padLabel: 'STR/KEY', label: 'Str/Key', kind: 'synth', looperInput: 'synth',      rgb: [54, 216, 118], category: 'Keys' },
    { id: 'input_1',      padLabel: 'IN 1',    label: 'IN 1',    kind: 'audio', looperInput: 'input_1',    rgb: [54, 216, 118], category: null },
    { id: 'input_2',      padLabel: 'IN 2',    label: 'IN 2',    kind: 'audio', looperInput: 'input_2',    rgb: [246, 148, 42], category: null },
    { id: 'stereo_1_2',   padLabel: 'ST 1+2',  label: 'ST 1+2',  kind: 'audio', looperInput: 'stereo_1_2', rgb: [36, 184, 178], category: null },
  ];

  // Exact match to push3_midi.py LED_PALETTE_RGB so Companion pads match Push 3 hardware LEDs 1:1
  const MPE_DRUM_COLOR_RGB = {
    crimson: [238, 58, 68],
    red:     [238, 58, 68],
    orange:  [246, 148, 42],
    amber:   [246, 148, 42],
    yellow:  [246, 212, 58],
    brass:   [218, 172, 68],
    magenta: [224, 64, 196],
    pink:    [236, 98, 168],
    cyan:    [46, 212, 232],
    teal:    [36, 184, 178],
    white:   [242, 244, 248],
    emerald: [54, 216, 118],
    green:   [54, 216, 118],
    lime:    [152, 232, 74],
    cobalt:  [52, 138, 245],
    blue:    [52, 138, 245],
    indigo:  [98, 114, 238],
    violet:  [146, 98, 240],
    slate:   [116, 132, 152],
    dim_white: [48, 54, 64],
  };

  /* Exact fallback 24-pad Push 3 lower-3-row layout matching HX.mpeDrums.PADS */
  const FALLBACK_MPE_DRUM_PADS = [
    // Row 0: 8 Kicks (crimson / red / orange)
    { id: 'kick_808',      row: 0, col: 0, label: '808 SUB',  category: 'kick',  color: 'crimson', note: 36 },
    { id: 'kick_punch',    row: 0, col: 1, label: 'PUNCH BD', category: 'kick',  color: 'crimson', note: 37 },
    { id: 'kick_909',      row: 0, col: 2, label: '909 KICK', category: 'kick',  color: 'red',     note: 38 },
    { id: 'kick_acoustic', row: 0, col: 3, label: 'ACOUSTIC', category: 'kick',  color: 'orange',  note: 39 },
    { id: 'kick_dist',     row: 0, col: 4, label: 'DIST BD',  category: 'kick',  color: 'crimson', note: 40 },
    { id: 'kick_sub',      row: 0, col: 5, label: 'SUB THMP', category: 'kick',  color: 'red',     note: 41 },
    { id: 'kick_lofi',     row: 0, col: 6, label: 'LOFI BD',  category: 'kick',  color: 'amber',   note: 42 },
    { id: 'kick_tech',     row: 0, col: 7, label: 'TECH BD',  category: 'kick',  color: 'orange',  note: 43 },
    // Row 1: 8 Snares / Claps / Rims (amber / orange / yellow / magenta)
    { id: 'snare_crisp',   row: 1, col: 0, label: 'CRISP SN', category: 'snare', color: 'amber',   note: 44 },
    { id: 'snare_909',     row: 1, col: 1, label: '909 SN',   category: 'snare', color: 'amber',   note: 45 },
    { id: 'clap_fat',      row: 1, col: 2, label: 'FAT CLAP', category: 'snare', color: 'orange',  note: 46 },
    { id: 'rimshot',       row: 1, col: 3, label: 'RIMSHOT',  category: 'snare', color: 'yellow',  note: 47 },
    { id: 'sidestick',     row: 1, col: 4, label: 'SIDESTK',  category: 'snare', color: 'brass',   note: 48 },
    { id: 'snare_trap',    row: 1, col: 5, label: 'TRAP SN',  category: 'snare', color: 'magenta', note: 49 },
    { id: 'snare_lofi',    row: 1, col: 6, label: 'LOFI SN',  category: 'snare', color: 'amber',   note: 50 },
    { id: 'snap_noise',    row: 1, col: 7, label: 'SNAP',     category: 'snare', color: 'pink',    note: 51 },
    // Row 2: 8 Clicks / Hats / Accessories (cyan / teal / emerald / violet)
    { id: 'hat_closed',    row: 2, col: 0, label: 'CH HAT',   category: 'acc',   color: 'cyan',    note: 52 },
    { id: 'hat_open',      row: 2, col: 1, label: 'OP HAT',   category: 'acc',   color: 'teal',    note: 53 },
    { id: 'micro_click',   row: 2, col: 2, label: 'CLICK',    category: 'acc',   color: 'white',   note: 54 },
    { id: 'shaker',        row: 2, col: 3, label: 'SHAKER',   category: 'acc',   color: 'emerald', note: 55 },
    { id: 'tambourine',    row: 2, col: 4, label: 'TAMB',     category: 'acc',   color: 'lime',    note: 56 },
    { id: 'woodblock',     row: 2, col: 5, label: 'WOODBLK',  category: 'acc',   color: 'cobalt',  note: 57 },
    { id: 'cowbell',       row: 2, col: 6, label: 'COWBELL',  category: 'acc',   color: 'violet',  note: 58 },
    { id: 'crash_ride',    row: 2, col: 7, label: 'CRASH',    category: 'acc',   color: 'yellow',  note: 59 },
  ];

  const MPE_DRUM_KITS = [
    { id: 'modern_club',        label: 'Modern Club (MPE)' },
    { id: 'trap_808',           label: 'Trap 808 (MPE)' },
    { id: 'organic_lofi',       label: 'Organic Lo-Fi (MPE)' },
    { id: 'industrial_tech',    label: 'Industrial Tech (MPE)' },
    { id: 'classic_909_trance', label: 'Classic 909 Trance [Classic]' },
    { id: 'classic_808_electro',label: 'Classic 808 Electro [Classic]' },
    { id: 'deep_house_groove',  label: 'Deep House Groove [Classic]' },
    { id: 'liquid_dnb_break',   label: 'Liquid DnB Break (MPE)' },
    { id: 'psytrance_punch',    label: 'Psytrance Punch [Classic]' },
    { id: 'synthwave_linn',     label: 'Synthwave Linn [Classic]' },
  ];

  const DRUM_EDITOR_PAGES = [
    { index: 0, label: 'Tone & Env' },
    { index: 1, label: 'Drum Buss' },
    { index: 2, label: 'MPE & FX' },
  ];

  const SCALE_ROOTS = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const SCALE_INTERVALS = {
    'Minor':            [0, 2, 3, 5, 7, 8, 10],
    'Major':            [0, 2, 4, 5, 7, 9, 11],
    'Dorian':           [0, 2, 3, 5, 7, 9, 10],
    'Phrygian':         [0, 1, 3, 5, 7, 8, 10],
    'Lydian':           [0, 2, 4, 6, 7, 9, 11],
    'Mixolydian':       [0, 2, 4, 5, 7, 9, 10],
    'Harmonic Minor':   [0, 2, 3, 5, 7, 8, 11],
    'Pentatonic':       [0, 3, 5, 7, 10],
    'Pentatonic Major': [0, 2, 4, 7, 9],
    'Blues':            [0, 3, 5, 6, 7, 10],
    'Hirajoshi':        [0, 2, 3, 7, 8],
    'Chromatic':        [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
    'Whole Tone':       [0, 2, 4, 6, 8, 10],
  };

  function normalizeScaleDisplayName(raw) {
    const k = String(raw || 'minor').trim().toLowerCase().replace(/[\s-]+/g, '_');
    const map = {
      minor: 'Minor',
      major: 'Major',
      dorian: 'Dorian',
      phrygian: 'Phrygian',
      lydian: 'Lydian',
      mixolydian: 'Mixolydian',
      harmonic_minor: 'Harmonic Minor',
      pentatonic_minor: 'Pentatonic',
      pentatonic: 'Pentatonic',
      pentatonic_major: 'Pentatonic Major',
      blues: 'Blues',
      hirajoshi: 'Hirajoshi',
      chromatic: 'Chromatic',
      whole_tone: 'Whole Tone',
    };
    if (map[k]) return map[k];
    if (SCALE_INTERVALS[raw]) return raw;
    return 'Minor';
  }

  function normalizeScaleId(raw) {
    const k = String(raw || 'minor').trim().toLowerCase().replace(/[\s-]+/g, '_');
    if (k === 'pentatonic') return 'pentatonic_minor';
    return k || 'minor';
  }

  const FALLBACK_MPE_SYNTH_PATCHES = [
    // Bass (4)
    { id: 'sub_808_glide',     name: '808 Glide Sub',       category: 'Bass' },
    { id: 'reese_mpe_bass',    name: 'MPE Reese Bass',      category: 'Bass' },
    { id: 'acid_303_squelch',  name: '303 Slide Acid',      category: 'Bass' },
    { id: 'moog_velvet_bass',  name: 'Analog Moog Sub',     category: 'Bass' },
    // Lead (4)
    { id: 'supersaw_lead',     name: 'Supersaw Anthem',     category: 'Lead' },
    { id: 'fm_glass_lead',     name: 'FM Glass Pluck',      category: 'Lead' },
    { id: 'mono_silk_lead',    name: 'Mono Silk Glide',     category: 'Lead' },
    { id: 'cyber_arp_lead',    name: 'Cyber Express Lead',  category: 'Lead' },
    // Pad (4)
    { id: 'warm_analog_pad',   name: 'Warm Juno Pad',       category: 'Pad' },
    { id: 'shimmer_drift_pad', name: 'Shimmer Drift Pad',   category: 'Pad' },
    { id: 'vocal_choir_pad',   name: 'Formant Choir Pad',   category: 'Pad' },
    { id: 'deep_space_drone',  name: 'Deep Space Nebula',   category: 'Pad' },
    // Keys (4)
    { id: 'rhodes_electric',   name: 'Tine Electric Piano', category: 'Keys' },
    { id: 'wurlitzer_warm',    name: 'Warm Reed Keys',      category: 'Keys' },
    { id: 'felt_grand_piano',  name: 'Intimate Felt Piano', category: 'Keys' },
    { id: 'clavinet_funk',     name: 'Expressive Clav',     category: 'Keys' },
    // Strings (4)
    { id: 'bowed_cello_mpe',   name: 'Bowed Solo Cello',    category: 'Strings' },
    { id: 'cinema_strings',    name: 'Cinema Ensemble',     category: 'Strings' },
    { id: 'violin_vibrato',    name: 'MPE Solo Violin',     category: 'Strings' },
    { id: 'harp_plucked',      name: 'Celtic Harp Pluck',   category: 'Strings' },
  ];

  /* ── 11 Push Control Modes (exact parity with HX.push3.MODES) ── */
  const DEFAULT_MODES = [
    { id: 'pedalboard', label: 'Pedalboard', icon: '🎸' },
    { id: 'dj',         label: 'DJ FX',      icon: '🎛' },
    { id: 'morph',      label: 'X/Y Morph',  icon: '✦' },
    { id: 'looper',     label: 'Looper',     icon: '🔁' },
    { id: 'modular',    label: 'Modular',    icon: '⚡' },
    { id: 'drummer',    label: 'Drummer',    icon: '🥁' },
    { id: 'mpe',        label: 'MPE',        icon: '🎹' },
    { id: 'review',     label: 'Review',     icon: '✓' },
    { id: 'mixer',      label: 'Mixer',      icon: '🎚' },
    { id: 'session',    label: 'Session',    icon: '▦' },
    { id: 'visualizer', label: 'Rainbow',    icon: '🌈' },
  ];

  const TOUCH_STRIP_ROLES = {
    pedalboard: { role: 'master_filter', label: 'FILTER',  bipolar: true },
    dj:         { role: 'crossfader',    label: 'XFADE',   bipolar: true },
    morph:      { role: 'fx_morph_z',    label: 'MORPH Z', bipolar: false },
    looper:     { role: 'tape_speed',    label: 'SPEED',   bipolar: true },
    modular:    { role: 'mod_wheel',     label: 'CV MOD',  bipolar: false },
    drummer:    { role: 'repeat_swing',  label: 'SWING',   bipolar: false },
    mpe:        { role: 'pitch_bend',    label: 'GLIDE',   bipolar: true },
    review:     { role: 'review_amount', label: 'AMT %',   bipolar: false },
    mixer:      { role: 'master_vol',    label: 'TRIM',    bipolar: true },
    session:    { role: 'scene_xfade',   label: 'SCENE',   bipolar: true },
    visualizer: { role: 'viz_hue',       label: 'RAINBOW', bipolar: false },
  };

  const MODE_PAD_LEGENDS = {
    pedalboard: 'Row 8: Select FX Slot · Row 7: Bypass Active FX · Rows 1–4: Expressive Trigger Pads',
    dj:         'Row 8: Beat Rolls / Brake / Riser · Row 7: Filter & Gate FX · Row 6: Hot Cues · Row 4: EQ Kills',
    morph:      '8×8 Continuous X/Y FX Morph Pad — Press or drag anywhere to sculpt Filter × Washout × Resonance',
    looper:     'Row 8: Tap Rec/Play/Dub · 2×Tap (≤320ms) Stop · Hold (650ms) Delete · Row 7: Arm · Row 6: Mute · Row 5: Clear',
    modular:    'Row 6: Kick/Snare/Hat/Perc Triggers · Rows 1–4: Chromatic Modular Synth Keyboard',
    drummer:    'Rows 7–8: 16-Step Sequencer · Bottom-Left 4×4: Drum Pads · Bottom-Right 4×4: Chord Pack',
    mpe:        'Isomorphic In-Key 64-Pad Surface · Pressure & Per-Pad Slide Mapped to Active Instrument',
    review:     'Top-Left: A/B Bypass · Top-Mid: Approve · Top-Right: Decline · Row 4: Select Finding',
    mixer:      'Rows 7–8: Track Select & Mute/Solo · Lower Rows: Fader Jump & Send Levels',
    session:    '8×8 Clip Launch Matrix · Tap any slot to launch or stop clips synced to bar grid',
    visualizer: 'Audio-Reactive 8-Band Rainbow Spectrum — Tap any pad to spawn glowing RGB ripples!',
  };

  const PHYSICAL_BUTTONS = [
    { id: 'play',        label: 'Play',          cc: 85,  glyph: '▶', accent: 'green' },
    { id: 'record',      label: 'Rec',           cc: 86,  glyph: '●', accent: 'red' },
    { id: 'metronome',   label: 'Metronome',     cc: 9,   glyph: '◷', accent: 'amber' },
    { id: 'tap_tempo',   label: 'Tap BPM',       cc: 3,   glyph: 'TAP', accent: 'cyan' },
    { id: 'undo',        label: 'Undo',          cc: 119, glyph: '↶', accent: 'neutral' },
    { id: 'quantize',    label: 'Quantize',      cc: 116, glyph: '⊞', accent: 'cyan' },
    { id: 'double_loop', label: 'Double Loop',   cc: 117, glyph: '×2', accent: 'amber' },
    { id: 'capture',     label: 'Capture MIDI',  cc: 68,  glyph: '◎', accent: 'violet' },
    { id: 'setup',       label: 'Setup/Options', cc: 30,  glyph: '⚙', accent: 'amber' },
    { id: 'automation',  label: 'Auto Arm',      cc: 89,  glyph: 'A', accent: 'red' },
  ];

  const LOOPER_INPUTS = [
    { id: 'drums',      label: 'Drums' },
    { id: 'synth',      label: 'Synth' },
    { id: 'input_1',    label: 'Input 1' },
    { id: 'input_2',    label: 'Input 2' },
    { id: 'stereo_1_2', label: 'Stereo 1+2' },
  ];

  const EXTERNAL_LEARN_TARGETS = [
    { value: 'encoder_0',   label: 'Encoder 1' },
    { value: 'encoder_1',   label: 'Encoder 2' },
    { value: 'encoder_2',   label: 'Encoder 3' },
    { value: 'encoder_3',   label: 'Encoder 4' },
    { value: 'encoder_4',   label: 'Encoder 5' },
    { value: 'encoder_5',   label: 'Encoder 6' },
    { value: 'encoder_6',   label: 'Encoder 7' },
    { value: 'encoder_7',   label: 'Encoder 8' },
    { value: 'looper_slot', label: 'Looper Slot' },
    { value: 'dj_filter',   label: 'DJ Filter' },
    { value: 'crossfader',  label: 'Crossfader' },
  ];

  const EXTERNAL_PROFILES = {
    generic: {
      id: 'generic',
      label: 'Generic CC',
      banks: [
        [1, 2, 3, 4, 5, 6, 7, 8],
        [9, 10, 11, 12, 13, 14, 15, 16],
        [17, 18, 19, 20, 21, 22, 23, 24],
      ],
    },
    lpd8: {
      id: 'lpd8',
      label: 'Akai LPD8',
      banks: [
        [1, 2, 3, 4, 5, 6, 7, 8],
        [14, 15, 16, 17, 18, 19, 20, 21],
        [22, 23, 24, 25, 26, 27, 28, 29],
      ],
    },
    nanokontrol2: {
      id: 'nanokontrol2',
      label: 'Korg nanoKONTROL2',
      banks: [
        [16, 17, 18, 19, 20, 21, 22, 23],
        [0, 1, 2, 3, 4, 5, 6, 7],
        [32, 33, 34, 35, 36, 37, 38, 39],
      ],
    },
    xtouch_mini: {
      id: 'xtouch_mini',
      label: 'X-Touch Mini',
      banks: [
        [1, 2, 3, 4, 5, 6, 7, 8],
        [11, 12, 13, 14, 15, 16, 17, 18],
        [21, 22, 23, 24, 25, 26, 27, 28],
      ],
    },
    twister: {
      id: 'twister',
      label: 'MIDI Fighter Twister',
      banks: [
        [0, 1, 2, 3, 4, 5, 6, 7],
        [16, 17, 18, 19, 20, 21, 22, 23],
        [32, 33, 34, 35, 36, 37, 38, 39],
      ],
    },
    beatstep: {
      id: 'beatstep',
      label: 'Arturia BeatStep',
      banks: [
        [10, 74, 71, 76, 77, 93, 73, 75],
        [114, 18, 19, 16, 17, 91, 79, 72],
        [20, 21, 22, 23, 24, 25, 26, 27],
      ],
    },
    launch_control: {
      id: 'launch_control',
      label: 'Novation Launch Control',
      banks: [
        [21, 22, 23, 24, 25, 26, 27, 28],
        [41, 42, 43, 44, 45, 46, 47, 48],
        [51, 52, 53, 54, 55, 56, 57, 58],
      ],
    },
  };

  const KNOB_COLORS = [
    '#58b6ff', '#4dff88', '#f4a82e', '#ff6470',
    '#40e8e0', '#bc84ff', '#fcce58', '#68a4ff',
  ];

  const DJ_FALLBACK_PARAMS = [
    { id: 'filter_pos', n: 'Master Filter', v: 0, min: -1, max: 1, unit: '' },
    { id: 'filter_res', n: 'Resonance',     v: 0.25, min: 0, max: 1, unit: '%' },
    { id: 'washout',    n: 'Washout',       v: 0, min: 0, max: 1, unit: '%' },
    { id: 'reverb_mix', n: 'Reverb Mix',    v: 0.2, min: 0, max: 1, unit: '%' },
    { id: 'delay_mix',  n: 'Delay Mix',     v: 0.15, min: 0, max: 1, unit: '%' },
    { id: 'pump_depth', n: 'Pump Depth',    v: 0.3, min: 0, max: 1, unit: '%' },
    { id: 'warmth',     n: 'Warmth',        v: 0.35, min: 0, max: 1, unit: '%' },
    { id: 'trance',     n: 'Trance Gate',   v: 0, min: 0, max: 1, unit: '%' },
  ];

  /* ── Safe CSP DOM & Math Helpers ── */
  function el(tag, attrs, ...kids) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k === 'className' || k === 'class') {
          node.className = String(v);
        } else if (k === 'text') {
          node.textContent = String(v);
        } else if (k.startsWith('on') && typeof v === 'function') {
          node.addEventListener(k.slice(2).toLowerCase(), v);
        } else if (k === 'style' && typeof v === 'object') {
          for (const sk in v) {
            if (v[sk] == null) continue;
            if (sk.startsWith('--')) node.style.setProperty(sk, String(v[sk]));
            else node.style[sk] = String(v[sk]);
          }
        } else if (k === 'disabled') {
          node.disabled = !!v;
        } else if (k === 'hidden') {
          node.hidden = !!v;
        } else if (k === 'value') {
          node.value = String(v);
        } else {
          node.setAttribute(k, v === true ? '' : String(v));
        }
      }
    }
    for (const kid of kids.flat()) {
      if (kid != null && kid !== false) {
        node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
      }
    }
    return node;
  }

  function svgEl(tag, attrs, ...kids) {
    const node = (typeof document !== 'undefined' && typeof document.createElementNS === 'function')
      ? document.createElementNS(SVG_NS, tag)
      : document.createElement(tag);
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k === 'className' || k === 'class') node.setAttribute('class', String(v));
        else node.setAttribute(k, String(v));
      }
    }
    for (const kid of kids.flat()) {
      if (kid != null && kid !== false) {
        node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
      }
    }
    return node;
  }

  function clearNode(node) {
    if (!node) return;
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function clamp(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return n < lo ? lo : n > hi ? hi : n;
  }

  function hslToRgb(hDeg, sat, lit) {
    const h = (((Number(hDeg) || 0) % 360) + 360) % 360;
    const s = clamp(sat, 0, 1);
    const l = clamp(lit, 0, 1);
    const c = (1 - Math.abs(2 * l - 1)) * s;
    const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
    const m = l - c * 0.5;
    let r = 0, g = 0, b = 0;
    if (h < 60) { r = c; g = x; }
    else if (h < 120) { r = x; g = c; }
    else if (h < 180) { g = c; b = x; }
    else if (h < 240) { g = x; b = c; }
    else if (h < 300) { r = x; b = c; }
    else { r = c; b = x; }
    return [
      Math.round((r + m) * 255),
      Math.round((g + m) * 255),
      Math.round((b + m) * 255),
    ];
  }

  function readLS(key, fallback) {
    try {
      if (typeof localStorage === 'undefined') return fallback;
      const v = localStorage.getItem(key);
      return v == null ? fallback : v;
    } catch (_) {
      return fallback;
    }
  }

  function writeLS(key, val) {
    try {
      if (typeof localStorage !== 'undefined') localStorage.setItem(key, String(val));
    } catch (_) {}
  }

  function readJsonLS(key, fallback) {
    try {
      const raw = readLS(key, null);
      if (!raw) return fallback;
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' ? parsed : fallback;
    } catch (_) {
      return fallback;
    }
  }

  function apiHeaders(isPost) {
    const h = {};
    if (isPost) h['Content-Type'] = 'application/json';
    if (root.HX_TOKEN && !/^__/.test(root.HX_TOKEN)) {
      h['X-Hypnomix'] = root.HX_TOKEN;
    }
    return h;
  }

  async function apiGet(path) {
    if (typeof fetch !== 'function') return null;
    try {
      const r = await fetch(path, { credentials: 'same-origin', headers: apiHeaders(false) });
      if (!r.ok) return null;
      return await r.json();
    } catch (_) {
      return null;
    }
  }

  async function apiPost(path, body) {
    if (typeof fetch !== 'function') return null;
    try {
      const r = await fetch(path, {
        method: 'POST',
        credentials: 'same-origin',
        headers: apiHeaders(true),
        body: JSON.stringify(body || {}),
      });
      if (!r.ok) return null;
      return await r.json();
    } catch (_) {
      return null;
    }
  }

  function bytesToBase64(u8) {
    if (typeof btoa !== 'function') return '';
    let bin = '';
    const chunk = 0x8000;
    for (let i = 0; i < u8.length; i += chunk) {
      bin += String.fromCharCode.apply(null, u8.subarray(i, i + chunk));
    }
    return btoa(bin);
  }

  function formatParamValue(p) {
    if (HX.pushPedalboard && typeof HX.pushPedalboard.formatParamValue === 'function') {
      return HX.pushPedalboard.formatParamValue(p);
    }
    if (!p) return '—';
    const val = p.v !== undefined ? p.v : p.value;
    const unit = String(p.unit || '').trim();
    if (typeof val === 'boolean') return val ? 'ON' : 'OFF';
    if (typeof val === 'number' && Number.isFinite(val)) {
      let s;
      if (Math.abs(val) >= 100) s = String(Math.round(val));
      else if (Math.abs(val) >= 10) s = val.toFixed(1);
      else s = val.toFixed(2).replace(/\.?0+$/, '');
      if (s === '-0') s = '0';
      return unit ? s + unit : s;
    }
    return String(val != null ? val : '—').slice(0, 10);
  }

  function paramNorm(p) {
    if (!p) return 0.5;
    const val = Number(p.v !== undefined ? p.v : p.value);
    const lo = Number(p.min != null ? p.min : 0);
    const hi = Number(p.max != null ? p.max : 1);
    if (!Number.isFinite(val) || !Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) return 0.5;
    return clamp((val - lo) / (hi - lo), 0, 1);
  }

  /* ── Shared Companion State ── */
  const savedCtrl = readLS(LS_CONTROLLER, 'push3');
  const savedProfile = readLS(LS_EXT_PROFILE, 'generic');
  const savedBank = clamp(parseInt(readLS(LS_EXT_BANK, '0'), 10) || 0, 0, 2);
  const savedLayoutRaw = readLS(LS_LAYOUT, 'looper_drums');
  const savedLayout = PUSH_LAYOUT_BY_ID[savedLayoutRaw] ? savedLayoutRaw : 'looper_drums';

  function buildDefaultExternalBanks(profileId) {
    const prof = EXTERNAL_PROFILES[profileId] || EXTERNAL_PROFILES.generic;
    return prof.banks.map((ccs, bIdx) =>
      ccs.map((cc, kIdx) => ({
        bank: bIdx,
        index: kIdx,
        cc,
        channel: 0,
        value: 0.5,
        learned: false,
      }))
    );
  }

  const st = {
    selectedController: CONTROLLERS[savedCtrl] ? savedCtrl : 'push3',
    mounted: false,
    previousView: 'arrange',
    hostEl: null,
    rootEl: null,
    rafId: null,
    pollTimer: null,
    menuPollTimer: null,
    phase: 0,
    eventSeq: 0,
    lastFramePushMs: 0,
    frameInFlight: false,
    frameSeq: 0,
    clientId: 'cc-' + Math.random().toString(36).slice(2, 10),

    // Hardware & Push bridge mirrored state
    hardwareConnected: false,
    hardwareModel: '',
    hardwareKind: null, // 'push3' | 'push2' | null
    measuredFps: 0,
    controllers: [],
    mode: 'pedalboard',
    layout: savedLayout,
    lastLooperLayout: savedLayout.startsWith('looper_') ? savedLayout : 'looper_drums',
    autoSwitch: true,
    pedalboardView: 'single',
    optionsOpen: false,
    parallelSplit: false,
    showLooperLcd: false,
    touchedEncoders: [false, false, false, false, false, false, false, false],
    touchStripValue: 0,
    touchStripTouched: false,
    ledGrid: null,
    encoderSensitivity: 1.0,
    push2Curve: readLS(LS_PUSH2_CURVE, 'medium'),
    attachedCanvas: null,

    // Live Instrument, MPE Synth Scale/Patch & 450ms Drum Pad Sound Editor state
    liveSource: 'drums',
    drumKit: 'modern_club',
    drumEditor: { active: false, padId: '', padLabel: '', row: 0, col: 0, page: 0 },
    drumHold: { active: false, padId: '', row: -1, col: -1, startMs: 0, timer: null, triggered: false },
    mpeScale: { root: 'A', scale: 'Minor', inKey: true, octave: 3 },
    mpeSynthCategory: 'All',
    mpeSynthPatch: FALLBACK_MPE_SYNTH_PATCHES[0].id,
    activeMpeDrags: new Map(),

    // Looper hold-delete visual tracking (for row 7 pads)
    padHoldStart: [0, 0, 0, 0, 0, 0, 0, 0],
    padHoldTimers: [null, null, null, null, null, null, null, null],
    padLastTapTs: [0, 0, 0, 0, 0, 0, 0, 0],
    padClearedFlash: [0, 0, 0, 0, 0, 0, 0, 0],

    // External Knob Box state (3 banks x 8 knobs)
    extProfile: EXTERNAL_PROFILES[savedProfile] ? savedProfile : 'generic',
    extBank: savedBank,
    extTarget: 'active_device',
    extPadMode: 'looper', // 'looper' | 'drummer' | 'bypass'
    extBanks: buildDefaultExternalBanks(EXTERNAL_PROFILES[savedProfile] ? savedProfile : 'generic'),
    extLearnActive: false,
    extLearnTarget: 'encoder_0',
    extLearnKnob: null, // { bank, index } when learning a specific knob in external_midi view
    extLastEvent: null,
    extLastFlashMs: 0,
    webMidiBound: false,
    webMidiPorts: [],
  };

  // Restore persisted custom external CC mappings if valid
  (function hydrateExtMaps() {
    const saved = readJsonLS(LS_EXT_MAPS, null);
    if (!saved || !Array.isArray(saved.banks)) return;
    for (let b = 0; b < 3; b++) {
      if (!Array.isArray(saved.banks[b])) continue;
      for (let k = 0; k < 8; k++) {
        const s = saved.banks[b][k];
        if (!s || typeof s !== 'object') continue;
        if (s.cc == null || Number.isFinite(Number(s.cc))) {
          st.extBanks[b][k].cc = s.cc == null ? null : clamp(Math.round(Number(s.cc)), 0, 127);
        }
        if (Number.isFinite(Number(s.channel))) {
          st.extBanks[b][k].channel = clamp(Math.round(Number(s.channel)), 0, 15);
        }
        st.extBanks[b][k].learned = !!s.learned;
      }
    }
  })();

  function saveExtMaps() {
    writeLS(LS_EXT_PROFILE, st.extProfile);
    writeLS(LS_EXT_BANK, String(st.extBank));
    try {
      const compact = {
        profile: st.extProfile,
        banks: st.extBanks.map((bank) =>
          bank.map((k) => ({ cc: k.cc, channel: k.channel, learned: !!k.learned }))
        ),
      };
      writeLS(LS_EXT_MAPS, JSON.stringify(compact));
    } catch (_) {}
  }

  /* ── UI Element Refs (Surface + Popover Menu) ── */
  const ui = {
    ctrlBtns: {},
    hwBadge: null,
    layoutBtn: null,
    layoutPop: null,
    layoutMenuOpen: false,
    layoutDocPointer: null,
    layoutDocKey: null,
    modeBtns: {},
    autoBtn: null,
    scanBtn: null,
    pbSubbar: null,
    pbGroup: null,
    looperTopBar: null,
    looperBar: null,
    looperArmBtn: null,
    looperArrRecBtn: null,
    looperLayoutBtns: {},
    looperPadGuide: null,
    encStrip: null,
    lcdCol: null,
    pbViewBtns: {},
    pbOptionsBtn: null,
    pbParallelBtn: null,
    looperHint: null,
    stripLbl: null,
    stripFill: null,
    stripVal: null,
    encEls: [],
    canvasEl: null,
    padLegend: null,
    padEls: null,
    physBtns: {},
    // Live Instrument, Scale & Drum Editor Card refs
    drumEditBanner: null,
    drumEditTitle: null,
    drumEditPageBtns: [],
    liveSourceBtns: {},
    liveRigBtn: null,
    synthCatBtns: {},
    synthPatchSelect: null,
    scaleRootSelect: null,
    scaleNameSelect: null,
    scaleInKeyBtn: null,
    scaleOctVal: null,
    drumKitSection: null,
    drumKitBtns: {},
    looperInBtns: {},
    looperTimingBtns: {},
    looperCountPill: null,
    extChipsHost: null,
    extTargetSelect: null,
    extLearnBtn: null,
    extCcBadge: null,
    sensRange: null,
    sensVal: null,
    push2CurveBtns: {},

    // External Knob Box refs
    extBoxTargetSelect: null,
    extBoxBankBtns: [],
    extBoxProfileBtns: {},
    extBoxCcBadge: null,
    extBoxKnobs: [],
    extBoxPortsHost: null,
    extBoxPadModeBtns: {},
    extBoxPads: [],
  };

  const menu = {
    btnEl: null,
    popEl: null,
    open: false,
    onBtnClick: null,
    onDocPointer: null,
    onDocKey: null,
    onResize: null,
    unsubPushStatus: null,
  };

  const mountUnsubs = [];

  /* ── Active Track / Mode / Controller Helpers ── */
  function getModes() {
    if (HX.push3 && Array.isArray(HX.push3.MODES) && HX.push3.MODES.length) {
      return HX.push3.MODES;
    }
    return DEFAULT_MODES;
  }

  function getActiveTrack() {
    const S = HX.S;
    if (!S || !S.session) return null;
    if (typeof HX.track === 'function' && S.ui && S.ui.trackId) {
      const t = HX.track(S.ui.trackId);
      if (t) return t;
    }
    return (S.session.tracks && S.session.tracks[0]) || S.session.master || null;
  }

  function getActiveDevices() {
    const track = getActiveTrack();
    if (track && Array.isArray(track.devices) && track.devices.length) {
      return track.devices;
    }
    return [
      {
        id: 'demo-eq',
        name: 'ACE EQ',
        kind: 'eq',
        on: true,
        params: [
          { n: 'Low',  v: 1.8,  min: -15, max: 15,  unit: 'dB' },
          { n: 'Mid',  v: -1.2, min: -15, max: 15,  unit: 'dB' },
          { n: 'High', v: 2.6,  min: -15, max: 15,  unit: 'dB' },
          { n: 'HPF',  v: 65,   min: 20,  max: 500, unit: 'Hz' },
          { n: 'Q',    v: 1.4,  min: 0.2, max: 8,   unit: '' },
          { n: 'Gain', v: 0.4,  min: -12, max: 12,  unit: 'dB' },
          { n: 'Width', v: 100, min: 0,   max: 200, unit: '%' },
          { n: 'Mix',  v: 100,  min: 0,   max: 100, unit: '%' },
        ],
      },
    ];
  }

  function normalizeControllers(data) {
    const out = [];
    const seen = new Set();
    const pushItem = (name, connected, kind) => {
      const clean = String(name || '').trim();
      if (!clean) return;
      const key = clean.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      out.push({ name: clean, connected: connected !== false, kind: kind || 'midi' });
    };

    if (data && typeof data === 'object') {
      const rawList = Array.isArray(data.controllers)
        ? data.controllers
        : (data.external && Array.isArray(data.external.controllers) ? data.external.controllers : null);
      if (rawList) {
        for (let i = 0; i < rawList.length; i++) {
          const item = rawList[i];
          if (typeof item === 'string') {
            const low = item.toLowerCase();
            const kind = low.includes('port 3') ? 'ext_port' : (low.includes('push') ? 'push' : 'external');
            pushItem(item, true, kind);
          } else if (item && typeof item === 'object') {
            pushItem(item.name || item.label || item.port, item.connected !== false, item.kind || item.type || 'midi');
          }
        }
      } else {
        if (data.display && data.display.connected) {
          pushItem(data.display.model || 'Ableton Push 3', true, 'push');
        }
        if (data.midi) {
          if (data.midi.input) pushItem(data.midi.input, true, 'push');
          if (Array.isArray(data.midi.all_inputs)) {
            for (let i = 0; i < data.midi.all_inputs.length; i++) {
              const pn = String(data.midi.all_inputs[i] || '');
              const low = pn.toLowerCase();
              const kind = low.includes('port 3') ? 'ext_port' : (low.includes('push') ? 'push' : 'external');
              pushItem(pn, true, kind);
            }
          }
          if (Array.isArray(data.midi.external_inputs)) {
            for (let i = 0; i < data.midi.external_inputs.length; i++) {
              pushItem(data.midi.external_inputs[i], true, 'external');
            }
          }
        }
      }
    }

    // Merge Web MIDI ports from HX.midiMap if present
    if (HX.midiMap && typeof HX.midiMap.getPorts === 'function') {
      try {
        const ports = HX.midiMap.getPorts();
        const ins = (ports && Array.isArray(ports.inputs)) ? ports.inputs : (Array.isArray(ports) ? ports : []);
        for (let i = 0; i < ins.length; i++) {
          const p = ins[i];
          const name = typeof p === 'string' ? p : (p && (p.name || p.id));
          if (!name) continue;
          const low = String(name).toLowerCase();
          const kind = low.includes('port 3') ? 'ext_port' : (low.includes('push') ? 'push' : 'external');
          pushItem(name, !p || p.state !== 'disconnected', kind);
        }
      } catch (_) {}
    }

    for (let i = 0; i < st.webMidiPorts.length; i++) {
      const wp = st.webMidiPorts[i];
      pushItem(wp.name, wp.connected, wp.kind);
    }

    return out;
  }

  function getExternalOnlyControllers() {
    return st.controllers.filter((c) => {
      if (!c) return false;
      const low = String(c.name || '').toLowerCase();
      if (low.includes('port 3') || c.kind === 'ext_port' || c.kind === 'external') return true;
      return !low.includes('push 3') && !low.includes('push 2') && c.kind !== 'push';
    });
  }

  function detectPushKind(modelStr, controllers) {
    const m = String(modelStr || '').toLowerCase();
    if (m.includes('push 2')) return 'push2';
    if (m.includes('push 3') || m.includes('push')) return 'push3';
    for (let i = 0; i < controllers.length; i++) {
      const c = controllers[i];
      if (!c || !c.connected) continue;
      const n = String(c.name || '').toLowerCase();
      if (n.includes('push 2')) return 'push2';
      if (n.includes('push 3')) return 'push3';
    }
    return null;
  }

  /* ── Sync Status From HX.push3 & Backend ── */
  function syncFromPush3Bridge() {
    if (!HX.push3 || typeof HX.push3.getState !== 'function') return;
    try {
      const p3 = HX.push3.getState();
      if (!p3 || typeof p3 !== 'object') return;
      if (p3.mode) {
        st.mode = p3.mode;
        if (!p3.layout) {
          if (p3.mode === 'looper' && !st.layout.startsWith('looper_')) st.layout = st.lastLooperLayout || 'looper_drums';
          else if (p3.mode === 'mpe') st.layout = 'mpe_synth';
          else if (PUSH_LAYOUT_BY_ID[p3.mode]) st.layout = p3.mode;
        }
      }
      if (p3.layout && PUSH_LAYOUT_BY_ID[p3.layout]) {
        st.layout = p3.layout;
        if (p3.layout.startsWith('looper_')) st.lastLooperLayout = p3.layout;
      }
      if (p3.liveSource) st.liveSource = p3.liveSource;
      if (p3.drumEditor && typeof p3.drumEditor === 'object') {
        st.drumEditor.active = !!p3.drumEditor.active;
        if (p3.drumEditor.padId || p3.drumEditor.pad_id) st.drumEditor.padId = p3.drumEditor.padId || p3.drumEditor.pad_id;
        if (p3.drumEditor.padLabel || p3.drumEditor.label) st.drumEditor.padLabel = p3.drumEditor.padLabel || p3.drumEditor.label;
        if (p3.drumEditor.row != null) st.drumEditor.row = Number(p3.drumEditor.row);
        if (p3.drumEditor.col != null) st.drumEditor.col = Number(p3.drumEditor.col);
        if (p3.drumEditor.page != null) st.drumEditor.page = clamp(Number(p3.drumEditor.page), 0, 2);
      }
      if (p3.mpe && typeof p3.mpe === 'object') {
        if (p3.mpe.scale_root && SCALE_ROOTS.includes(p3.mpe.scale_root)) st.mpeScale.root = p3.mpe.scale_root;
        if (p3.mpe.scale_name && SCALE_INTERVALS[p3.mpe.scale_name]) st.mpeScale.scale = p3.mpe.scale_name;
        if (p3.mpe.octave != null) st.mpeScale.octave = clamp(Number(p3.mpe.octave), 0, 7);
      }
      if (HX.mpeDrums && typeof HX.mpeDrums.getKit === 'function') {
        const k = HX.mpeDrums.getKit();
        if (k && k.id) st.drumKit = k.id;
      }
      if (HX.mpeSynth && typeof HX.mpeSynth.getState === 'function') {
        const ms = HX.mpeSynth.getState();
        if (ms && typeof ms === 'object') {
          if (ms.patchId || ms.patch) st.mpeSynthPatch = ms.patchId || ms.patch;
          if (ms.root && SCALE_ROOTS.includes(ms.root)) st.mpeScale.root = ms.root;
          if (ms.scale && SCALE_INTERVALS[ms.scale]) st.mpeScale.scale = ms.scale;
          if (typeof ms.inKey === 'boolean') st.mpeScale.inKey = ms.inKey;
          if (ms.octave != null) st.mpeScale.octave = clamp(Number(ms.octave), 0, 7);
        }
      }
      if (typeof p3.autoSwitch === 'boolean') st.autoSwitch = p3.autoSwitch;
      if (typeof p3.hardwareConnected === 'boolean') st.hardwareConnected = p3.hardwareConnected;
      if (p3.hardwareModel) st.hardwareModel = p3.hardwareModel;
      if (typeof p3.measuredFps === 'number') st.measuredFps = p3.measuredFps;
      if (p3.pedalboard) {
        if (p3.pedalboard.view) st.pedalboardView = p3.pedalboard.view;
        st.optionsOpen = !!p3.pedalboard.options_open;
        st.parallelSplit = !!p3.pedalboard.parallel_split;
      }
      if (Array.isArray(p3.touchedEncoders)) {
        for (let i = 0; i < 8; i++) st.touchedEncoders[i] = !!p3.touchedEncoders[i];
      }
      if (p3.touchStrip && typeof p3.touchStrip.value === 'number') {
        st.touchStripValue = p3.touchStrip.value;
        st.touchStripTouched = !!p3.touchStrip.touched;
      }
      if (p3.ledGrid) st.ledGrid = p3.ledGrid;
      if (p3.mappings && typeof p3.mappings.encoder_sensitivity === 'number') {
        st.encoderSensitivity = p3.mappings.encoder_sensitivity;
      }
      if (p3.externalMidi) {
        if (typeof p3.externalMidi.learn_active === 'boolean' && !st.extLearnKnob) {
          st.extLearnActive = p3.externalMidi.learn_active;
        }
        if (p3.externalMidi.learn_target) st.extLearnTarget = p3.externalMidi.learn_target;
        if (p3.externalMidi.lastEvent) st.extLastEvent = p3.externalMidi.lastEvent;
      }
      if (Array.isArray(p3.controllers) && p3.controllers.length) {
        st.controllers = normalizeControllers({ controllers: p3.controllers });
      }
      st.hardwareKind = st.hardwareConnected
        ? (detectPushKind(st.hardwareModel, st.controllers) || 'push3')
        : detectPushKind('', st.controllers);
    } catch (_) {}
  }

  function ingestStatus(data) {
    if (!data || typeof data !== 'object') return;
    if (data.display) {
      st.hardwareConnected = !!data.display.connected;
      st.hardwareModel = data.display.model || '';
      st.measuredFps = Number(data.display.measured_fps || 0);
    }
    const mergedCtrls = normalizeControllers(data);
    if (mergedCtrls.length || Array.isArray(data.controllers) || data.midi) {
      st.controllers = mergedCtrls;
    }
    const pushMidiConnected = !!(data.midi && data.midi.connected);
    if (pushMidiConnected && !st.hardwareConnected) {
      st.hardwareConnected = true;
      if (!st.hardwareModel) st.hardwareModel = data.midi.input || 'Ableton Push 3';
    }
    st.hardwareKind = st.hardwareConnected
      ? (detectPushKind(st.hardwareModel, st.controllers) || 'push3')
      : detectPushKind('', st.controllers);

    if (typeof data.mode === 'string' && data.mode) {
      st.mode = data.mode;
      if (!data.layout) {
        if (data.mode === 'looper' && !st.layout.startsWith('looper_')) st.layout = st.lastLooperLayout || 'looper_drums';
        else if (data.mode === 'mpe') st.layout = 'mpe_synth';
        else if (PUSH_LAYOUT_BY_ID[data.mode]) st.layout = data.mode;
      }
    }
    if (typeof data.layout === 'string' && PUSH_LAYOUT_BY_ID[data.layout]) {
      st.layout = data.layout;
      if (data.layout.startsWith('looper_')) st.lastLooperLayout = data.layout;
    }
    const de = data.drum_editor || data.drumEditor;
    if (de && typeof de === 'object') {
      st.drumEditor.active = !!de.active;
      if (de.pad_id || de.padId) st.drumEditor.padId = de.pad_id || de.padId;
      if (de.pad_label || de.label) st.drumEditor.padLabel = de.pad_label || de.label;
      if (de.row != null) st.drumEditor.row = Number(de.row);
      if (de.col != null) st.drumEditor.col = Number(de.col);
      if (de.page != null) st.drumEditor.page = clamp(Number(de.page), 0, 2);
    }
    if (typeof data.live_source === 'string' && data.live_source) st.liveSource = data.live_source;
    if (typeof data.auto_switch === 'boolean') st.autoSwitch = data.auto_switch;
    if (data.pedalboard) {
      if (data.pedalboard.view) st.pedalboardView = data.pedalboard.view;
      if (typeof data.pedalboard.options_open === 'boolean') st.optionsOpen = data.pedalboard.options_open;
      if (typeof data.pedalboard.parallel_split === 'boolean') st.parallelSplit = data.pedalboard.parallel_split;
    }
    if (data.touch_strip && typeof data.touch_strip.value === 'number') {
      st.touchStripValue = data.touch_strip.value;
    }
    if (data.led_grid) st.ledGrid = data.led_grid;
    if (data.mappings && typeof data.mappings.encoder_sensitivity === 'number') {
      st.encoderSensitivity = data.mappings.encoder_sensitivity;
    }
    if (typeof data.event_seq === 'number' && data.event_seq > st.eventSeq) {
      st.eventSeq = data.event_seq;
    }

    const ext = data.external || data.external_midi;
    if (ext && typeof ext === 'object') {
      if (typeof ext.learn_active === 'boolean' && !st.extLearnKnob) {
        st.extLearnActive = ext.learn_active;
      }
      if (typeof ext.learn_target === 'string' && ext.learn_target) {
        st.extLearnTarget = ext.learn_target;
      }
      const lastEv = ext.last_event || ext.last_cc;
      if (lastEv && typeof lastEv === 'object') {
        st.extLastEvent = Object.assign({ ts: Date.now() }, lastEv, {
          controller: lastEv.controller || lastEv.source || lastEv.port || 'External MIDI',
          raw: lastEv.raw_value != null ? lastEv.raw_value : lastEv.raw,
        });
      }
    }

    if (Array.isArray(data.events) && data.events.length) {
      for (let i = 0; i < data.events.length; i++) {
        const ev = data.events[i];
        if (!ev || typeof ev !== 'object') continue;
        if (ev.kind === 'external_cc' || ev.kind === 'external_knob' || ev.kind === 'external_learn') {
          const cc = ev.cc != null ? Number(ev.cc) : null;
          const ch = ev.channel != null ? Number(ev.channel) : 0;
          const rawVal = ev.raw_value != null
            ? Number(ev.raw_value)
            : (ev.raw != null ? Number(ev.raw) : (ev.value != null ? Math.round(clamp(Number(ev.value), 0, 1) * 127) : 64));
          const src = String(ev.source || ev.controller || ev.port || 'External MIDI');
          if (cc != null) handleIncomingExternalCc(cc, ch, rawVal, src);
          if (ev.kind === 'external_learn') {
            st.extLearnActive = false;
            st.extLearnKnob = null;
          }
        }
      }
    }

    syncMenuButtonUI();
    if (menu.open) renderMenuPopoverContents();
    syncLooperTourConnectionState();
    if (st.mounted) {
      syncSurfaceUI();
      if (st.mode === 'looper') maybePromptLooperTour();
    }
  }

  /* ── Incoming External MIDI CC Routing (Backend + Web MIDI) ── */
  function handleIncomingExternalCc(cc, channel, rawVal, sourceName) {
    const cleanCc = clamp(Math.round(Number(cc)), 0, 127);
    const cleanCh = clamp(Math.round(Number(channel) || 0), 0, 15);
    const cleanRaw = clamp(Math.round(Number(rawVal) || 0), 0, 127);
    const norm = cleanRaw / 127;

    st.extLastEvent = {
      cc: cleanCc,
      channel: cleanCh,
      raw: cleanRaw,
      value: norm,
      controller: sourceName || 'External MIDI',
      ts: Date.now(),
    };
    st.extLastFlashMs = Date.now();

    // If learning a specific knob in the External Knob Box view, assign immediately!
    if (st.extLearnKnob) {
      const { bank, index } = st.extLearnKnob;
      const slot = st.extBanks[bank] && st.extBanks[bank][index];
      if (slot) {
        slot.cc = cleanCc;
        slot.channel = cleanCh;
        slot.learned = true;
        slot.value = norm;
        saveExtMaps();
        applyExternalKnobValue(bank, index, norm);
        if (typeof HX.toast === 'function') {
          HX.toast('Mapped CC ' + cleanCc + ' (Ch ' + (cleanCh + 1) + ') → Bank ' + (bank + 1) + ' Knob ' + (index + 1), 1800);
        }
      }
      st.extLearnKnob = null;
      st.extLearnActive = false;
      apiPost('/api/daw/push/external', { learn_active: false });
      if (st.mounted) syncExternalBoxUI();
      syncExternalLearnPanelUI();
      return;
    }

    // Route matching CC in current bank (or any bank) to target parameter
    const activeBank = st.extBanks[st.extBank];
    if (activeBank) {
      for (let i = 0; i < 8; i++) {
        const k = activeBank[i];
        if (k && k.cc === cleanCc) {
          k.value = norm;
          applyExternalKnobValue(st.extBank, i, norm);
        }
      }
    }

    if (st.mounted) {
      syncExternalLearnPanelUI();
      if (st.selectedController === 'external_midi') syncExternalBoxUI();
    }
  }

  /* MIDI inputs that already have our listener. The browser reports every plug, unplug and port open as a
     "state change", and the input objects stay the same ones: without this, each report added one more
     listener to every input, so one knob turn was handled many times over (values jumped, toggles flipped back). */
  const webMidiBoundInputs = (typeof WeakSet === 'function') ? new WeakSet() : null;
  let webMidiRefusedAt = 0;

  function attachWebMidiListener() {
    if (st.webMidiBound) return;
    /* no Web MIDI here (Safari, the Mac app's window): hardware is reached through the app instead */
    if (typeof navigator === 'undefined' || typeof navigator.requestMIDIAccess !== 'function') return;
    /* access was refused a moment ago: do not ask again on every redraw, but allow another try later */
    if (webMidiRefusedAt && (Date.now() - webMidiRefusedAt) < 60000) return;
    st.webMidiBound = true;
    const refused = () => { st.webMidiBound = false; webMidiRefusedAt = Date.now(); };
    try {
      navigator.requestMIDIAccess({ sysex: false }).then((access) => {
        webMidiRefusedAt = 0;
        const bindInputs = () => {
          const found = [];
          access.inputs.forEach((input) => {
            const name = String(input.name || 'USB MIDI Input');
            const low = name.toLowerCase();
            const kind = low.includes('port 3') ? 'ext_port' : (low.includes('push') ? 'push' : 'external');
            found.push({ name, connected: input.state !== 'disconnected', kind });
            if (kind === 'external' || kind === 'ext_port') {
              if (webMidiBoundInputs) {
                if (webMidiBoundInputs.has(input)) return;
                webMidiBoundInputs.add(input);
              } else {
                if (input.__hxCcBound) return;
                try { input.__hxCcBound = true; } catch (_) {}
              }
              input.addEventListener('midimessage', (evt) => {
                const d = evt && evt.data;
                if (!d || d.length < 3) return;
                const status = d[0] & 0xf0;
                const ch = d[0] & 0x0f;
                if (status === 0xb0) {
                  try { handleIncomingExternalCc(d[1], ch, d[2], name); } catch (_) {}
                }
              });
            }
          });
          st.webMidiPorts = found;
          st.controllers = normalizeControllers({});
          syncMenuButtonUI();
          if (menu.open) renderMenuPopoverContents();
          if (st.mounted) {
            syncExternalLearnPanelUI();
            if (st.selectedController === 'external_midi') renderExternalPortsList();
          }
        };
        bindInputs();
        access.onstatechange = () => {
          try { bindInputs(); } catch (_) {}
          /* something was plugged in or unplugged: look for a controller now instead of at the next check */
          checkHardwarePresence(true);
        };
      }).catch(refused);
    } catch (_) {
      refused();
    }
  }

  /* ── Hardware presence check (the Controllers button, with no control surface on screen) ──
     With a controller connected the app is asked every few seconds, to notice an unplug. With none, the
     checks spread out (and stop altogether outside the desktop app, where no hardware can be reached), so an
     idle song sends next to nothing. Coming back to the window, opening the menu or a MIDI plug/unplug
     checks at once. */
  let presenceInFlight = false;
  let presenceSkip = 0;
  let presenceMisses = 0;

  function inDesktopApp() {
    return !!(root.HX_TOKEN && !/^__/.test(root.HX_TOKEN));
  }

  function checkHardwarePresence(now) {
    if (now) { presenceSkip = 0; }
    if (presenceInFlight) return;
    presenceInFlight = true;
    apiGet('/api/daw/push/status?since=0').then((res) => {
      presenceInFlight = false;
      if (res) { try { ingestStatus(res); } catch (_) {} }
      /* a controller has (re)appeared: wake the display bridge, which stops all its timers while none is connected */
      if (res && res.display && res.display.connected && HX.push3 && typeof HX.push3.ingestStatus === 'function'
        && typeof HX.push3.isLoopRunning === 'function' && !HX.push3.isLoopRunning()) {
        try { HX.push3.ingestStatus(res); } catch (_) {}
      }
      if (res && st.hardwareConnected) {
        presenceMisses = 0;
        presenceSkip = 0;
      } else {
        /* nothing connected: every 8 s, then every 16 s; the app did not answer: out to about a minute */
        presenceMisses = Math.min(presenceMisses + 1, res ? 2 : 4);
        presenceSkip = (1 << presenceMisses) - 1;
      }
    }, () => { presenceInFlight = false; });
  }

  function presencePollTick() {
    if (st.mounted) return;
    if (HX.push3 && typeof HX.push3.isOpen === 'function' && HX.push3.isOpen()) return;
    if (typeof document !== 'undefined' && document.hidden) return;
    if (!inDesktopApp()) return;
    if (presenceSkip > 0) { presenceSkip--; return; }
    checkHardwarePresence(false);
  }

  /* ── External Knob Box Target Resolution & Parameter Editing ── */
  function getExternalTargetOptions() {
    const opts = [{ value: 'active_device', label: 'Active Track Device (Auto-Follow)' }];
    const track = getActiveTrack();
    const tName = (track && track.name) || 'Track';
    const devs = getActiveDevices();
    for (let i = 0; i < devs.length; i++) {
      opts.push({
        value: 'device:' + i,
        label: tName + ' · ' + (devs[i].name || ('Device ' + (i + 1))),
      });
    }
    opts.push({ value: 'dj_rack', label: 'DJ Performance FX Rack' });
    opts.push({ value: 'looper_levels', label: 'Looper Station Slot Levels (1–8)' });
    opts.push({ value: 'mixer_vols', label: 'Mixer Track Levels (1–8)' });
    return opts;
  }

  function resolveExternalBankParams(bankIdx) {
    const b = clamp(bankIdx, 0, 2);
    const offset = b * 8;
    const target = st.extTarget || 'active_device';

    if (target === 'dj_rack') {
      const djs = HX.djState || {};
      return DJ_FALLBACK_PARAMS.map((def, i) => {
        const liveVal = djs[def.id] != null ? Number(djs[def.id]) : def.v;
        return Object.assign({}, def, {
          v: liveVal,
          n: b === 0 ? def.n : ('DJ B' + (b + 1) + ' · ' + def.n),
          slotIndex: i,
        });
      });
    }

    if (target === 'looper_levels') {
      const ls = (HX.looperAudio && typeof HX.looperAudio.getState === 'function')
        ? HX.looperAudio.getState()
        : null;
      const slots = (ls && Array.isArray(ls.slots)) ? ls.slots : [];
      return Array.from({ length: 8 }, (_, i) => {
        const s = slots[i];
        return {
          id: 'loop_lvl_' + i,
          n: (s && s.name) || ('Loop ' + (i + 1)),
          v: s && s.level != null ? Math.round(s.level * 100) : 85,
          min: 0,
          max: 100,
          unit: '%',
          slotIndex: i,
        };
      });
    }

    if (target === 'mixer_vols') {
      const tracks = typeof HX.allTracks === 'function'
        ? HX.allTracks()
        : ((HX.S && HX.S.session && HX.S.session.tracks) || []);
      return Array.from({ length: 8 }, (_, i) => {
        const tr = tracks[offset + i];
        return {
          id: tr ? tr.id : ('trk_' + (offset + i)),
          n: (tr && tr.name) || ('Track ' + (offset + i + 1)),
          v: tr && tr.vol != null ? Number(tr.vol) : -6,
          min: -60,
          max: 6,
          unit: 'dB',
          track: tr || null,
        };
      });
    }

    // Active device or specific device index
    const devs = getActiveDevices();
    let devIdx = 0;
    if (target.startsWith('device:')) {
      devIdx = clamp(parseInt(target.slice(7), 10) || 0, 0, Math.max(0, devs.length - 1));
    } else if (HX.push3 && typeof HX.push3.getState === 'function') {
      const p3 = HX.push3.getState();
      devIdx = clamp(Number((p3 && p3.selectedDeviceIdx) || 0), 0, Math.max(0, devs.length - 1));
    }
    const dev = devs[devIdx] || devs[0];
    const params = (dev && Array.isArray(dev.params)) ? dev.params : [];

    return Array.from({ length: 8 }, (_, i) => {
      const pIdx = offset + i;
      const p = params[pIdx];
      if (p) {
        return {
          n: p.n || p.name || ('Param ' + (pIdx + 1)),
          v: p.v !== undefined ? p.v : (p.value !== undefined ? p.value : 0.5),
          min: p.min != null ? Number(p.min) : 0,
          max: p.max != null ? Number(p.max) : 1,
          unit: p.unit || '',
          ref: p,
          devIdx,
          paramIdx: pIdx,
          device: dev,
        };
      }
      const bankSlot = st.extBanks[b][i];
      return {
        n: 'Macro ' + (pIdx + 1),
        v: Math.round((bankSlot ? bankSlot.value : 0.5) * 100),
        min: 0,
        max: 100,
        unit: '%',
        macro: true,
      };
    });
  }

  function applyExternalKnobValue(bankIdx, knobIdx, normVal) {
    const b = clamp(bankIdx, 0, 2);
    const i = clamp(knobIdx, 0, 7);
    const n = clamp(normVal, 0, 1);
    if (st.extBanks[b] && st.extBanks[b][i]) {
      st.extBanks[b][i].value = n;
    }

    const params = resolveExternalBankParams(b);
    const p = params[i];
    if (!p) return;

    const target = st.extTarget || 'active_device';
    if (target === 'dj_rack') {
      const val = p.min + n * (p.max - p.min);
      if (HX.djState) {
        HX.djState[p.id] = Math.round(val * 100) / 100;
        if (typeof HX.renderDj === 'function') HX.renderDj();
      }
      if (HX.push3 && typeof HX.push3.applyEncoderAbsolute === 'function') {
        HX.push3.applyEncoderAbsolute(i, n);
      }
      return;
    }

    if (target === 'looper_levels') {
      if (HX.looperAudio && typeof HX.looperAudio.setLevel === 'function') {
        HX.looperAudio.setLevel(i, n);
      }
      apiPost('/api/daw/push/looper', { action: 'level', slot: i, level: n });
      return;
    }

    if (target === 'mixer_vols') {
      const db = Math.round((-60 + n * 66) * 10) / 10;
      if (p.track) {
        if (typeof HX.edit === 'function') {
          HX.edit({ trackId: p.track.id, param: 'fader' }, db, p.track.name + ' Volume');
        } else {
          p.track.faderDb = db;
        }
      }
      return;
    }

    if (p.ref && p.device) {
      const lo = p.min;
      const hi = p.max;
      const nextVal = Math.round((lo + n * (hi - lo)) * 1000) / 1000;
      const track = getActiveTrack();
      if (track && typeof HX.edit === 'function' && p.paramIdx != null) {
        const op = Object.assign(
          { trackId: track.id, param: 'devParam', key: p.devIdx, paramIndex: p.paramIdx },
          p.device.real ? { pluginIndex: p.device.index } : null
        );
        try {
          HX.edit(op, nextVal, (p.device.name || 'Device') + ' ' + p.n);
        } catch (_) {
          p.ref.v = nextVal;
        }
      } else {
        p.ref.v = nextVal;
      }
      if (b === 0 && HX.push3 && typeof HX.push3.applyEncoderAbsolute === 'function') {
        HX.push3.applyEncoderAbsolute(i, n);
      }
    } else if (b === 0 && HX.push3 && typeof HX.push3.applyEncoderAbsolute === 'function') {
      HX.push3.applyEncoderAbsolute(i, n);
    }
  }

  /* ── Fallback Render State & 64-Pad Matrix Colors ── */
  function getLiveRenderState() {
    if (HX.push3 && typeof HX.push3.buildRenderState === 'function') {
      try {
        const rs = HX.push3.buildRenderState();
        if (rs && typeof rs === 'object') return rs;
      } catch (_) {}
    }
    const devs = getActiveDevices();
    return {
      view: 'controller',
      mode: st.mode,
      bank: 0,
      tempo: Number((HX.S && HX.S.session && HX.S.session.tempo) || 120),
      track_name: (getActiveTrack() && getActiveTrack().name) || 'Master',
      selected_device_idx: 0,
      device: devs[0],
      devices: devs,
      pedalboard: {
        view: st.pedalboardView,
        parallel_split: st.parallelSplit,
        options_open: st.optionsOpen,
        device_enabled: devs[0] ? devs[0].on !== false : true,
      },
      touched_encoders: st.touchedEncoders.slice(0, 8),
      touch_strip: { value: st.touchStripValue, touched: st.touchStripTouched },
      looper: (HX.looperAudio && typeof HX.looperAudio.getState === 'function')
        ? HX.looperAudio.getState()
        : { slots: Array.from({ length: 8 }, (_, i) => ({ slot: i, name: 'LOOP ' + (i + 1), state: 'empty', level: 0.85, phase: 0 })) },
      visualizer: { style: 'spectrum', hue_shift: 0, saturation: 1, pad_bright: 1, bands: [0.5, 0.7, 0.85, 0.65, 0.75, 0.6, 0.45, 0.35] },
      phase: st.phase,
    };
  }

  /* ── MPE Drums, MPE Synth, Scale, Drum Editor & Layout Helpers ── */
  function getDrumPads() {
    if (HX.mpeDrums && Array.isArray(HX.mpeDrums.PADS) && HX.mpeDrums.PADS.length === 24) {
      return HX.mpeDrums.PADS;
    }
    return FALLBACK_MPE_DRUM_PADS;
  }

  function getDrumPadAt(r, c) {
    if (r < 0 || r > 2 || c < 0 || c > 7) return null;
    if (HX.mpeDrums && typeof HX.mpeDrums.getPadByCoords === 'function') {
      const p = HX.mpeDrums.getPadByCoords(r, c);
      if (p) return p;
    }
    const list = getDrumPads();
    for (let i = 0; i < list.length; i++) {
      if (list[i].row === r && list[i].col === c) return list[i];
    }
    return null;
  }

  function getDrumPadRgb(pad) {
    if (!pad) return [180, 72, 72];
    if (Array.isArray(pad.rgb) && pad.rgb.length >= 3) return pad.rgb;
    if (pad.color && MPE_DRUM_COLOR_RGB[pad.color]) return MPE_DRUM_COLOR_RGB[pad.color];
    if (pad.row === 0) return [236, 48, 66];
    if (pad.row === 1) return [246, 158, 44];
    return [52, 214, 242];
  }

  function getMpeSynthPatches() {
    if (HX.mpeSynth && typeof HX.mpeSynth.getPatchList === 'function') {
      try {
        const raw = HX.mpeSynth.getPatchList();
        if (Array.isArray(raw) && raw.length) {
          return raw.map((p, idx) => ({
            id: String((p && p.id) || ('patch_' + idx)),
            name: String((p && (p.name || p.label || p.id)) || ('Patch ' + (idx + 1))),
            category: String((p && (p.category || p.cat || p.group)) || 'Synth'),
          }));
        }
      } catch (_) {}
    }
    return FALLBACK_MPE_SYNTH_PATCHES;
  }

  function getMpeSynthCategories(patches) {
    const cats = ['All'];
    const seen = new Set(cats);
    for (let i = 0; i < patches.length; i++) {
      const cat = patches[i].category || 'Synth';
      if (!seen.has(cat)) {
        seen.add(cat);
        cats.push(cat);
      }
    }
    return cats;
  }

  function midiNoteName(midi) {
    const n = clamp(Math.round(Number(midi) || 60), 0, 127);
    const pc = ((n % 12) + 12) % 12;
    const oct = Math.floor(n / 12) - 1;
    return SCALE_ROOTS[pc] + oct;
  }

  function buildFallbackSynthPadGrid(rowCount) {
    const rows = clamp(rowCount, 1, 8);
    const rootIdx = Math.max(0, SCALE_ROOTS.indexOf(st.mpeScale.root));
    const intervals = SCALE_INTERVALS[st.mpeScale.scale] || SCALE_INTERVALS.Minor;
    const baseOct = clamp(st.mpeScale.octave, 0, 7);
    const baseMidi = (baseOct + 1) * 12 + rootIdx;
    const grid = Array.from({ length: rows }, () => new Array(8));

    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < 8; c++) {
        let note;
        let isRoot = false;
        let inScale = true;
        if (st.mpeScale.inKey) {
          const deg = r * 3 + c;
          const octShift = Math.floor(deg / intervals.length);
          const idx = ((deg % intervals.length) + intervals.length) % intervals.length;
          note = clamp(baseMidi + octShift * 12 + intervals[idx], 24, 108);
          isRoot = idx === 0;
        } else {
          const semis = r * 5 + c;
          note = clamp(baseMidi + semis, 24, 108);
          const pc = ((note - rootIdx) % 12 + 12) % 12;
          isRoot = pc === 0;
          inScale = intervals.includes(pc);
        }
        grid[r][c] = {
          row: r,
          col: c,
          note,
          name: midiNoteName(note),
          isRoot,
          inScale,
        };
      }
    }
    return grid;
  }

  function resolveSynthPadGrid(rowCount) {
    const rows = clamp(rowCount, 1, 8);
    if (HX.mpeSynth && typeof HX.mpeSynth.getPadGrid === 'function') {
      try {
        const res = HX.mpeSynth.getPadGrid(rows, 8);
        if (Array.isArray(res) && res.length) {
          const grid = Array.from({ length: rows }, () => new Array(8));
          if (Array.isArray(res[0])) {
            for (let r = 0; r < Math.min(rows, res.length); r++) {
              for (let c = 0; c < Math.min(8, res[r].length); c++) {
                const cell = res[r][c];
                if (!cell) continue;
                const note = Number(cell.note != null ? cell.note : (cell.midi != null ? cell.midi : 60));
                grid[r][c] = {
                  row: r,
                  col: c,
                  note,
                  name: String(cell.name || cell.label || cell.noteName || midiNoteName(note)),
                  isRoot: !!(cell.isRoot || cell.root || cell.is_root),
                  inScale: cell.inScale !== false && cell.in_scale !== false,
                  rgb: Array.isArray(cell.rgb) ? cell.rgb : null,
                };
              }
            }
            return grid;
          }
          // Flat array of pad descriptors
          let filled = 0;
          for (let i = 0; i < res.length; i++) {
            const cell = res[i];
            if (!cell || typeof cell !== 'object') continue;
            const r = cell.row != null ? Number(cell.row) : Math.floor(i / 8);
            const c = cell.col != null ? Number(cell.col) : (i % 8);
            if (r >= 0 && r < rows && c >= 0 && c < 8) {
              const note = Number(cell.midiNote != null ? cell.midiNote : (cell.note != null ? cell.note : (cell.midi != null ? cell.midi : 60)));
              grid[r][c] = {
                row: r,
                col: c,
                note,
                name: String(cell.noteName || cell.name || cell.label || midiNoteName(note)),
                isRoot: !!(cell.isRoot || cell.root || cell.is_root),
                inScale: cell.inScale !== false && cell.in_scale !== false,
                rgb: Array.isArray(cell.rgb) ? cell.rgb : null,
              };
              filled += 1;
            }
          }
          if (filled > 0) return grid;
        }
      } catch (_) {}
    }
    return buildFallbackSynthPadGrid(rows);
  }

  function syncScaleToEngines() {
    const ms = HX.mpeSynth;
    const scaleId = normalizeScaleId(st.mpeScale.scale);
    if (ms) {
      try {
        if (typeof ms.setScaleConfig === 'function') {
          ms.setScaleConfig({
            root: st.mpeScale.root,
            scale: scaleId,
            inKey: st.mpeScale.inKey,
            octave: st.mpeScale.octave,
          });
        } else {
          if (typeof ms.setRoot === 'function') ms.setRoot(st.mpeScale.root);
          if (typeof ms.setInKey === 'function') ms.setInKey(st.mpeScale.inKey);
          if (typeof ms.setOctave === 'function') ms.setOctave(st.mpeScale.octave);
          if (typeof ms.setScale === 'function') {
            if (ms.setScale.length >= 2) {
              ms.setScale(st.mpeScale.root, scaleId, st.mpeScale.inKey);
            } else {
              ms.setScale(typeof ms.setRoot === 'function' ? scaleId : {
                root: st.mpeScale.root,
                scale: scaleId,
                inKey: st.mpeScale.inKey,
                octave: st.mpeScale.octave,
              });
            }
          }
        }
      } catch (_) {}
    }
    if (HX.push3 && typeof HX.push3.setSynthScale === 'function') {
      try { HX.push3.setSynthScale(st.mpeScale.root, scaleId, st.mpeScale.inKey); } catch (_) {}
    } else {
      apiPost('/api/daw/push/synth', {
        action: 'scale',
        root: st.mpeScale.root,
        scale: scaleId,
        in_key: st.mpeScale.inKey,
      });
    }
    if (HX.push3 && typeof HX.push3.setSynthOctave === 'function') {
      try { HX.push3.setSynthOctave(st.mpeScale.octave); } catch (_) {}
    } else {
      apiPost('/api/daw/push/synth', {
        action: 'octave',
        octave: st.mpeScale.octave,
      });
    }
    renderPadMatrix();
    syncInstrumentDeckUI();
    renderCanvasNow();
  }

  function selectMpeSynthPatch(patchId) {
    if (!patchId) return;
    st.mpeSynthPatch = String(patchId);
    if (ui.looperSynthSelect) ui.looperSynthSelect.value = st.mpeSynthPatch;
    if (HX.mpeSynth) {
      try {
        if (typeof HX.mpeSynth.selectPatch === 'function') HX.mpeSynth.selectPatch(st.mpeSynthPatch);
        else if (typeof HX.mpeSynth.setPatch === 'function') HX.mpeSynth.setPatch(st.mpeSynthPatch);
      } catch (_) {}
    }
    if (HX.push3 && typeof HX.push3.setSynthPatch === 'function') {
      try { HX.push3.setSynthPatch(st.mpeSynthPatch); } catch (_) {}
    } else {
      apiPost('/api/daw/push/synth', { action: 'patch', patch_id: st.mpeSynthPatch });
    }
    syncInstrumentDeckUI();
  }

  function selectDrumKit(kitId) {
    if (!kitId) return;
    st.drumKit = String(kitId);
    if (ui.looperKitSelect) ui.looperKitSelect.value = st.drumKit;
    if (HX.mpeDrums && typeof HX.mpeDrums.setKit === 'function') {
      try { HX.mpeDrums.setKit(st.drumKit); } catch (_) {}
    }
    apiPost('/api/daw/push/drum_editor', { action: 'set_kit', kit: st.drumKit });
    syncInstrumentDeckUI();
    renderCanvasNow();
  }

  function openDrumEditor(padId, r, c) {
    const padDef = getDrumPadAt(r, c) || getDrumPads().find((p) => p.id === padId) || { id: padId || 'kick_808', label: String(padId || 'DRUM').toUpperCase(), row: r || 0, col: c || 0 };
    st.drumEditor = {
      active: true,
      padId: padDef.id,
      padLabel: padDef.label || padDef.id,
      row: r != null ? r : padDef.row,
      col: c != null ? c : padDef.col,
      page: st.drumEditor.page || 0,
    };
    if (HX.push3 && typeof HX.push3.openDrumEditor === 'function') {
      try {
        HX.push3.openDrumEditor(st.drumEditor.padId, st.drumEditor.padLabel, {
          row: st.drumEditor.row,
          col: st.drumEditor.col,
          kit: st.drumKit,
          page: st.drumEditor.page,
        });
      } catch (_) {}
    } else {
      apiPost('/api/daw/push/drum_editor', {
        action: 'open',
        pad_id: st.drumEditor.padId,
        row: st.drumEditor.row,
        col: st.drumEditor.col,
        page: st.drumEditor.page,
      });
    }
    syncInstrumentDeckUI();
    renderPadMatrix();
    renderCanvasNow();
    return Object.assign({}, st.drumEditor);
  }

  function setDrumEditorPage(pageIdx) {
    const p = clamp(Math.round(Number(pageIdx) || 0), 0, 2);
    st.drumEditor.page = p;
    if (HX.push3 && typeof HX.push3.setDrumEditorPage === 'function') {
      try { HX.push3.setDrumEditorPage(p); } catch (_) {}
    } else {
      apiPost('/api/daw/push/drum_editor', {
        action: 'page',
        pad_id: st.drumEditor.padId,
        page: p,
      });
    }
    syncInstrumentDeckUI();
    renderCanvasNow();
  }

  function closeDrumEditor() {
    st.drumEditor.active = false;
    if (HX.push3 && typeof HX.push3.closeDrumEditor === 'function') {
      try { HX.push3.closeDrumEditor(); } catch (_) {}
    } else {
      apiPost('/api/daw/push/drum_editor', { action: 'close' });
    }
    syncInstrumentDeckUI();
    renderPadMatrix();
    renderCanvasNow();
  }

  function cancelDrumHoldTimer() {
    if (st.drumHold.timer) {
      clearTimeout(st.drumHold.timer);
      st.drumHold.timer = null;
    }
    st.drumHold.active = false;
    st.drumHold.startMs = 0;
    st.drumHold.row = -1;
    st.drumHold.col = -1;
  }

  function selectLiveSource(srcId) {
    const spec = LIVE_SOURCES.find((s) => s.id === srcId) || LIVE_SOURCES[0];
    st.liveSource = spec.id;

    if (HX.looperAudio && typeof HX.looperAudio.setGlobalInput === 'function') {
      HX.looperAudio.setGlobalInput(spec.looperInput);
    }
    if (HX.push3 && typeof HX.push3.setLiveSource === 'function') {
      try { HX.push3.setLiveSource(spec.id); } catch (_) {}
    } else {
      apiPost('/api/daw/push/options', { looper_input: spec.looperInput, live_source: spec.id });
    }

    if (spec.kind === 'drum') {
      if (st.mode === 'looper' && st.layout !== 'looper_drums') {
        setPushLayout('looper_drums');
      }
    } else if (spec.kind === 'synth') {
      if (spec.category) {
        st.mpeSynthCategory = spec.category;
        const catLow = spec.category.toLowerCase();
        if (catLow === 'bass' && st.mpeScale.octave > 1) {
          st.mpeScale.octave = 1;
          syncScaleToEngines();
        } else if (catLow !== 'bass' && st.mpeScale.octave < 2) {
          st.mpeScale.octave = 3;
          syncScaleToEngines();
        }
        const patches = getMpeSynthPatches();
        const match = patches.find((p) => p.category.toLowerCase().includes(catLow));
        if (match) selectMpeSynthPatch(match.id);
      }
      if (st.mode === 'looper' && st.layout !== 'looper_synth') {
        setPushLayout('looper_synth');
      }
    }

    syncInstrumentDeckUI();
    syncQuickLooperUI();
    renderPadMatrix();
    renderCanvasNow();
    return spec.id;
  }

  function applyLiveRig() {
    st.liveSource = 'drums';
    st.drumKit = 'modern_club';
    st.mpeScale = { root: 'A', scale: 'Minor', inKey: true, octave: 3 };
    if (HX.push3 && typeof HX.push3.applyLiveRig === 'function') {
      try { HX.push3.applyLiveRig(); } catch (_) {}
    }
    if (HX.mpeDrums && typeof HX.mpeDrums.setKit === 'function') {
      try { HX.mpeDrums.setKit('modern_club'); } catch (_) {}
    }
    if (HX.looperAudio && typeof HX.looperAudio.applyLiveRigPreset === 'function') {
      HX.looperAudio.applyLiveRigPreset();
    }
    if (HX.looperAudio && typeof HX.looperAudio.setGlobalInput === 'function') {
      HX.looperAudio.setGlobalInput('drums');
    }
    syncScaleToEngines();
    setPushLayout('looper_drums');
    if (typeof HX.toast === 'function') {
      HX.toast('Live Rig Armed · Looper + 24-Pad MPE Drums & Scale-Locked Synth', 2200);
    }
  }

  function isDrumPadMatrixActive() {
    return st.layout === 'looper_drums' && st.mode === 'looper';
  }

  function isSynthPadMatrixActive() {
    if (st.layout === 'looper_synth' && st.mode === 'looper') return 3;
    if (st.layout === 'mpe_synth' || st.mode === 'mpe') return 8;
    return 0;
  }

  /* ── Top-Bar Push 3 Layout ▾ Switcher ── */
  function setPushLayout(layoutId) {
    const spec = PUSH_LAYOUT_BY_ID[layoutId];
    if (!spec) return st.layout;
    st.layout = spec.id;
    if (spec.id.startsWith('looper_')) st.lastLooperLayout = spec.id;
    st.mode = spec.mode;
    writeLS(LS_LAYOUT, spec.id);
    closeLayoutMenu();

    if (HX.push3 && typeof HX.push3.setPushLayout === 'function') {
      try { HX.push3.setPushLayout(spec.id); } catch (_) {}
    } else {
      if (HX.push3 && typeof HX.push3.setMode === 'function') {
        HX.push3.setMode(spec.mode, true);
      }
      apiPost('/api/daw/push/layout', { layout: spec.id, mode: spec.mode });
    }

    syncLayoutButtonUI();
    syncModeButtonsUI();
    syncPedalboardSubbarUI();
    syncTouchStripUI();
    syncInstrumentDeckUI();
    renderPadMatrix();
    renderCanvasNow();
    return spec.id;
  }

  function syncLayoutButtonUI() {
    if (!ui.layoutBtn) return;
    const spec = PUSH_LAYOUT_BY_ID[st.layout] || PUSH_LAYOUTS[0];
    ui.layoutBtn.textContent = 'Layout: ' + spec.short + ' ▾';
    ui.layoutBtn.setAttribute('aria-expanded', String(!!ui.layoutMenuOpen));
    ui.layoutBtn.classList.toggle('is-active', !!ui.layoutMenuOpen);
  }

  function renderLayoutMenuContents() {
    if (!ui.layoutPop) return;
    clearNode(ui.layoutPop);
    ui.layoutPop.appendChild(el('div', { className: 'cc-menu-sec-hdr', text: 'PUSH 3 / 2 PAD LAYOUTS' }));
    for (let i = 0; i < PUSH_LAYOUTS.length; i++) {
      const ly = PUSH_LAYOUTS[i];
      const active = ly.id === st.layout;
      ui.layoutPop.appendChild(
        el('button', {
          type: 'button',
          className: 'cc-menu-item' + (active ? ' is-current' : ''),
          role: 'menuitem',
          'data-cc-layout': ly.id,
          onclick: () => setPushLayout(ly.id),
        },
          el('div', { className: 'cc-menu-item-main' },
            el('span', { className: 'cc-menu-item-title', text: (active ? '✓ ' : '') + ly.label }),
            el('span', { className: 'cc-menu-item-sub', text: ly.subtitle })
          ),
          el('span', { className: 'cc-menu-pill' + (active ? ' is-live' : ''), text: ly.mode.toUpperCase() })
        )
      );
    }
  }

  function openLayoutMenu() {
    if (!ui.layoutBtn || !ui.layoutPop) return;
    ui.layoutMenuOpen = true;
    renderLayoutMenuContents();
    const rect = typeof ui.layoutBtn.getBoundingClientRect === 'function'
      ? ui.layoutBtn.getBoundingClientRect()
      : { left: 260, bottom: 52, top: 24, height: 28 };
    const vw = typeof root.innerWidth === 'number' ? root.innerWidth : 1280;
    const popW = 360;
    const left = Math.max(8, Math.min(rect.left, vw - popW - 10));
    const top = Math.max(44, (rect.bottom != null ? rect.bottom : (rect.top + (rect.height || 28))) + 6);
    ui.layoutPop.style.left = Math.round(left) + 'px';
    ui.layoutPop.style.top = Math.round(top) + 'px';
    ui.layoutPop.hidden = false;
    syncLayoutButtonUI();
  }

  function closeLayoutMenu() {
    ui.layoutMenuOpen = false;
    if (ui.layoutPop) ui.layoutPop.hidden = true;
    syncLayoutButtonUI();
  }

  function toggleLayoutMenu() {
    if (ui.layoutMenuOpen) closeLayoutMenu();
    else openLayoutMenu();
    return ui.layoutMenuOpen;
  }

  function teardownLayoutMenu() {
    closeLayoutMenu();
    if (typeof document !== 'undefined') {
      if (ui.layoutDocPointer) document.removeEventListener('pointerdown', ui.layoutDocPointer);
      if (ui.layoutDocKey) document.removeEventListener('keydown', ui.layoutDocKey);
    }
    ui.layoutDocPointer = null;
    ui.layoutDocKey = null;
    if (ui.layoutPop && ui.layoutPop.parentNode) {
      ui.layoutPop.parentNode.removeChild(ui.layoutPop);
    }
    ui.layoutPop = null;
    ui.layoutBtn = null;
  }

  /* ── Single-Flight USB Frame Coordination (attachCanvas / detachCanvas) ── */
  function attachLcdCanvas(canvasEl) {
    if (!canvasEl) return;
    if (st.attachedCanvas && st.attachedCanvas !== canvasEl) detachLcdCanvas();
    if (HX.push3 && typeof HX.push3.attachCanvas === 'function') {
      try {
        HX.push3.attachCanvas(canvasEl);
        st.attachedCanvas = canvasEl;
      } catch (_) {
        st.attachedCanvas = null;
      }
    }
  }

  function detachLcdCanvas() {
    if (!st.attachedCanvas) return;
    const prev = st.attachedCanvas;
    st.attachedCanvas = null;
    if (HX.push3 && typeof HX.push3.detachCanvas === 'function') {
      try { HX.push3.detachCanvas(prev); } catch (_) {}
    }
  }

  function getLooperSlotOffset(rs) {
    if (rs && rs.looper && typeof rs.looper.slot_offset === 'number') {
      return Math.max(0, Math.round(rs.looper.slot_offset));
    }
    if (HX.looperAudio && typeof HX.looperAudio.getState === 'function') {
      const ls = HX.looperAudio.getState();
      if (ls && typeof ls.slotOffset === 'number') return Math.max(0, Math.round(ls.slotOffset));
    }
    return 0;
  }

  function pageLooperTracks(dir) {
    if (HX.push3 && typeof HX.push3.pageLooper === 'function') {
      HX.push3.pageLooper(dir);
    } else if (dir > 0) {
      if (HX.looperAudio && typeof HX.looperAudio.pageRight === 'function') HX.looperAudio.pageRight();
      apiPost('/api/daw/push/looper', { action: 'page_right' });
    } else {
      if (HX.looperAudio && typeof HX.looperAudio.pageLeft === 'function') HX.looperAudio.pageLeft();
      apiPost('/api/daw/push/looper', { action: 'page_left' });
    }
    syncQuickLooperUI();
    renderPadMatrix();
    renderCanvasNow();
  }

  function toggleLooperLcd(force) {
    st.showLooperLcd = typeof force === 'boolean' ? force : !st.showLooperLcd;
    syncPedalboardSubbarUI();
    syncQuickLooperUI();
    renderCanvasNow();
    return st.showLooperLcd;
  }

  function setLooperFxModeUI(mode, toggle, slotIdx) {
    if (HX.push3 && typeof HX.push3.setLooperFxMode === 'function') {
      HX.push3.setLooperFxMode(mode, !!toggle, slotIdx);
    } else if (HX.looperAudio && typeof HX.looperAudio.setFxMode === 'function') {
      HX.looperAudio.setFxMode(mode, !!toggle);
      if (slotIdx != null && typeof HX.looperAudio.setSelectedSlot === 'function') {
        HX.looperAudio.setSelectedSlot(slotIdx);
      }
      apiPost('/api/daw/push/looper', { action: 'set_fx_mode', fx_mode: mode, toggle: !!toggle, slot: slotIdx });
    }
    syncQuickLooperUI();
    renderLooperFxPanel();
    renderCanvasNow();
  }

  function formatSmartFxVal(spec, rawVal) {
    const v = clamp(Number(rawVal != null ? rawVal : spec.def), spec.min, spec.max);
    if (spec.bipolar) {
      if (Math.abs(v) < 0.025) return 'FLAT';
      if (spec.id === 'filter') return (v < 0 ? 'LP ' : 'HP ') + Math.round(Math.abs(v) * 100) + '%';
      return (v > 0 ? '+' : '') + Math.round(v * 100) + '%';
    }
    return Math.round(v * 100) + '%';
  }

  function renderLooperFxPanel() {
    if (!ui.looperFxPanel) return;
    const ls = (HX.looperAudio && typeof HX.looperAudio.getState === 'function') ? HX.looperAudio.getState() : null;
    const fxMode = (st.mode === 'looper' && ls && ls.fxMode) ? ls.fxMode : 'none';
    const show = st.mode === 'looper' && (fxMode === 'track' || fxMode === 'master');
    ui.looperFxPanel.hidden = !show;
    if (!show) return;

    const isMaster = fxMode === 'master';
    const slots = (ls && Array.isArray(ls.slots)) ? ls.slots : [];
    const slotOff = (ls && typeof ls.slotOffset === 'number') ? Math.max(0, ls.slotOffset) : 0;
    const selSlot = clamp((ls && ls.selectedSlot != null) ? ls.selectedSlot : 0, 0, Math.max(0, slots.length - 1));
    const curSlotObj = slots[selSlot] || { slot: selSlot, fx: {}, fx_bypass: false };
    const trackSpecs = (HX.pushPedalboard && HX.pushPedalboard.LOOPER_TRACK_FX_SPECS)
      || (HX.looperAudio && HX.looperAudio.TRACK_FX_SPECS) || [];
    const masterSpecs = (HX.pushPedalboard && HX.pushPedalboard.LOOPER_MASTER_FX_SPECS)
      || (HX.looperAudio && HX.looperAudio.MASTER_FX_SPECS) || [];
    const specs = isMaster ? masterSpecs : trackSpecs;
    const vals = isMaster ? ((ls && ls.masterFx) || {}) : (curSlotObj.fx || {});
    const isByp = isMaster ? !!(ls && ls.masterFxBypass) : !!curSlotObj.fx_bypass;

    clearNode(ui.looperFxPanel);
    ui.looperFxPanel.className = 'cc-looper-fx-panel ' + (isMaster ? 'is-master' : 'is-track');

    const titleEl = el('span', {
      className: 'cc-looper-fx-title',
      text: isMaster ? '◆ MASTER SESSION DJ FX (Push 3: Master)' : ('✦ TRACK L' + (selSlot + 1) + ' SMART FX (Push 3: Add Device)'),
    });

    const trackTabs = !isMaster ? el('div', { className: 'cc-looper-fx-tracks', role: 'group', 'aria-label': 'Select Loop Track for Smart FX' }) : null;
    if (trackTabs) {
      const visEnd = Math.min(slots.length || 8, slotOff + 8);
      for (let idx = slotOff; idx < visEnd; idx++) {
        const s = slots[idx];
        const hasFx = s && !s.fx_bypass && s.fx && Object.keys(s.fx).some((k) => Math.abs(Number(s.fx[k] || 0)) > 0.02);
        trackTabs.appendChild(el('button', {
          type: 'button',
          className: 'cc-btn cc-fx-trk-pill' + (idx === selSlot ? ' is-active' : '') + (hasFx ? ' has-fx' : ''),
          text: 'L' + (idx + 1),
          onclick: () => setLooperFxModeUI('track', false, idx),
        }));
      }
    }

    const bypBtn = el('button', {
      type: 'button',
      className: 'cc-btn' + (isByp ? ' is-bypassed' : ' is-active'),
      text: isByp ? 'Bypassed' : 'Active',
      onclick: () => {
        if (HX.push3 && typeof HX.push3.toggleLooperFxBypass === 'function') HX.push3.toggleLooperFxBypass(fxMode, selSlot);
        else if (isMaster && HX.looperAudio) HX.looperAudio.toggleMasterFxBypass();
        else if (HX.looperAudio) HX.looperAudio.toggleTrackFxBypass(selSlot);
        renderLooperFxPanel();
        renderCanvasNow();
      },
    });
    const resetBtn = el('button', {
      type: 'button',
      className: 'cc-btn',
      text: 'Reset',
      onclick: () => {
        if (HX.push3 && typeof HX.push3.resetLooperFx === 'function') HX.push3.resetLooperFx(fxMode, { slot: selSlot });
        else if (isMaster && HX.looperAudio) HX.looperAudio.resetMasterFx(false);
        else if (HX.looperAudio) HX.looperAudio.resetTrackFx(selSlot);
        renderLooperFxPanel();
        renderCanvasNow();
      },
    });
    const dropBtn = isMaster ? el('button', {
      type: 'button',
      className: 'cc-btn cc-fx-drop-btn',
      title: 'Instant Drop Reset — clears Filter, Reverb, Delay & Trance Gate right on the drop',
      text: 'DROP!',
      onclick: () => {
        if (HX.push3 && typeof HX.push3.resetLooperFx === 'function') HX.push3.resetLooperFx('master', { dropOnly: true });
        else if (HX.looperAudio) HX.looperAudio.resetMasterFx(true);
        renderLooperFxPanel();
        renderCanvasNow();
      },
    }) : null;
    const switchBtn = el('button', {
      type: 'button',
      className: 'cc-btn',
      text: isMaster ? '→ Track FX' : '→ Master DJ FX',
      onclick: () => setLooperFxModeUI(isMaster ? 'track' : 'master', false),
    });
    const closeBtn = el('button', {
      type: 'button',
      className: 'cc-btn',
      text: '✕',
      title: 'Close FX Chain',
      onclick: () => setLooperFxModeUI('none', false),
    });

    const head = el('div', { className: 'cc-looper-fx-head' },
      el('div', { className: 'cc-looper-fx-head-left' }, titleEl, trackTabs),
      el('div', { className: 'cc-looper-fx-head-right' }, bypBtn, resetBtn, dropBtn, switchBtn, closeBtn)
    );

    const grid = el('div', { className: 'cc-looper-fx-grid' });
    for (let i = 0; i < specs.length; i++) {
      const sp = specs[i];
      const v = vals[sp.id] != null ? Number(vals[sp.id]) : sp.def;
      const engaged = !isByp && (sp.bipolar ? Math.abs(v) > 0.025 : v > 0.02);
      const col = sp.accent || (isMaster ? '#ff64d8' : '#3ad8ff');
      const valEl = el('span', { className: 'cc-fx-knob-val', text: isByp ? 'BYP' : formatSmartFxVal(sp, v) });
      const range = el('input', {
        type: 'range',
        min: String(sp.min),
        max: String(sp.max),
        step: '0.01',
        value: String(v),
        className: 'cc-fx-range',
        'aria-label': (isMaster ? 'Master DJ ' : ('Track L' + (selSlot + 1) + ' ')) + (sp.n || sp.label),
      });
      range.addEventListener('input', () => {
        const nv = parseFloat(range.value);
        if (isMaster) {
          if (HX.push3 && typeof HX.push3.setLooperMasterFx === 'function') HX.push3.setLooperMasterFx(sp.id, nv, false);
          else if (HX.looperAudio && HX.looperAudio.setMasterFx) HX.looperAudio.setMasterFx(sp.id, nv, false);
        } else {
          if (HX.push3 && typeof HX.push3.setLooperTrackFx === 'function') HX.push3.setLooperTrackFx(selSlot, sp.id, nv, false);
          else if (HX.looperAudio && HX.looperAudio.setTrackFx) HX.looperAudio.setTrackFx(selSlot, sp.id, nv, false);
        }
        const curLs = (HX.looperAudio && typeof HX.looperAudio.getState === 'function') ? HX.looperAudio.getState() : null;
        const curSlot = curLs && Array.isArray(curLs.slots) ? curLs.slots[selSlot] : null;
        const curByp = isMaster ? !!(curLs && curLs.masterFxBypass) : !!(curSlot && curSlot.fx_bypass);
        valEl.textContent = curByp ? 'BYP' : formatSmartFxVal(sp, nv);
        card.classList.toggle('is-engaged', !curByp && (sp.bipolar ? Math.abs(nv) > 0.025 : nv > 0.02));
        renderCanvasNow();
      });
      range.addEventListener('dblclick', () => {
        range.value = String(sp.def);
        range.dispatchEvent(new Event('input'));
      });
      const card = el('div', {
        className: 'cc-fx-pedal-card' + (engaged ? ' is-engaged' : ''),
        style: { '--fx-accent': col },
        title: 'Drag or double-click to reset · Push 3 Encoder ' + (i + 1),
      },
        el('div', { className: 'cc-fx-card-top' },
          el('span', { className: 'cc-fx-led' }),
          el('span', { className: 'cc-fx-knob-name', text: sp.n || sp.label }),
          valEl
        ),
        range,
        el('div', { className: 'cc-fx-knob-sub', text: sp.sub || ('ENC ' + (i + 1)) })
      );
      grid.appendChild(card);
    }

    ui.looperFxPanel.appendChild(head);
    ui.looperFxPanel.appendChild(grid);
  }

  function fallbackPadVisual(r, c, mode, rs) {
    // 1. Looper + MPE Drums / Looper + MPE Synth / Pure Looper layouts
    if (mode === 'looper') {
      const slots = (rs && rs.looper && Array.isArray(rs.looper.slots)) ? rs.looper.slots : [];
      const off = getLooperSlotOffset(rs);
      const slotIdx = off + c;
      const sl = slots[slotIdx] || { state: 'empty' };
      const stateRgb = {
        empty: [48, 54, 64],
        armed: [246, 148, 42],
        recording: [238, 58, 68],
        playing: [54, 216, 118],
        overdubbing: [246, 148, 42],
        stopped: [52, 138, 245],
        muted: [116, 132, 152],
      };
      if (r === 7) {
        return {
          rgb: stateRgb[sl.state] || [48, 56, 72],
          label: 'L' + (slotIdx + 1) + ' ' + String(sl.state || 'EMP').slice(0, 3).toUpperCase(),
        };
      }
      if (r === 6) return { rgb: [186, 46, 56], label: 'ARM ' + (slotIdx + 1) };
      if (r === 5) return { rgb: sl.muted ? [72, 136, 246] : [50, 74, 118], label: sl.muted ? ('UNMT ' + (slotIdx + 1)) : ('MUTE ' + (slotIdx + 1)) };
      if (r === 4) {
        const r4Lbls = ['1B', '2B', '4B', '8B', 'CLR SEL', 'UNDO', 'METRO', 'STOP ALL'];
        const r4Cols = [[48, 54, 64], [48, 54, 64], [246, 148, 42], [48, 54, 64], [48, 54, 64], [246, 212, 58], [48, 54, 64], [238, 58, 68]];
        return { rgb: r4Cols[c], label: r4Lbls[c] };
      }

      // Row 3: 1-Tap Live Input & Instrument Switcher in looper_drums / looper_synth
      if (r === 3 && (st.layout === 'looper_drums' || st.layout === 'looper_synth')) {
        // Row 3 inactive pads match Push 3 hardware dim_white (48, 54, 64)
        const src = LIVE_SOURCES[c];
        if (src) {
          const active = st.liveSource === src.id;
          return {
            rgb: active ? src.rgb : [48, 54, 64],
            label: src.padLabel,
            activeSource: active,
          };
        }
      }

      if (r === 3) {
        const labels = ['1B', '2B', '4B', '8B', '16B', 'FREE', 'UNDO', 'STOP'];
        const cols = [[66, 136, 210], [66, 136, 210], [72, 174, 246], [66, 136, 210], [66, 136, 210], [160, 96, 230], [238, 160, 44], [240, 62, 72]];
        return { rgb: cols[c], label: labels[c] };
      }

      // Rows 0..2: 24-Pad MPE Drum Kit when in looper_drums
      if (r <= 2 && st.layout === 'looper_drums') {
        const dPad = getDrumPadAt(r, c);
        return {
          rgb: getDrumPadRgb(dPad),
          label: dPad ? dPad.label : ('DRUM ' + (r * 8 + c + 1)),
          drumPad: dPad,
        };
      }

      // Rows 0..2: 24-Pad Scale-Locked MPE Synth when in looper_synth
      if (r <= 2 && st.layout === 'looper_synth') {
        const sg = resolveSynthPadGrid(3);
        const cell = sg && sg[r] && sg[r][c];
        if (cell) {
          return {
            rgb: cell.rgb || (cell.isRoot ? [77, 255, 136] : (cell.inScale ? [74, 148, 246] : [36, 42, 54])),
            label: cell.name,
            isRoot: cell.isRoot,
            synthCell: cell,
          };
        }
      }

      // Pure looper lower rows: per-slot speed / reverse / fx helpers
      if (r === 2) return { rgb: [56, 152, 224], label: '½×/1×' };
      if (r === 1) return { rgb: [148, 86, 232], label: 'REV ' + (c + 1) };
      return { rgb: [44, 62, 92], label: 'LOCK ' + (c + 1) };
    }

    // Full 64-Pad Scale-Locked MPE Synth layout
    if (st.layout === 'mpe_synth' || mode === 'mpe') {
      const sg = resolveSynthPadGrid(8);
      const cell = sg && sg[r] && sg[r][c];
      if (cell) {
        return {
          rgb: cell.rgb || (cell.isRoot ? [77, 255, 136] : (cell.inScale ? [76, 150, 248] : [34, 40, 52])),
          label: cell.name,
          isRoot: cell.isRoot,
          synthCell: cell,
        };
      }
    }

    if (mode === 'visualizer') {
      const v = (rs && rs.visualizer) || {};
      const bands = Array.isArray(v.bands) ? v.bands : [0.5, 0.7, 0.85, 0.65, 0.75, 0.6, 0.45, 0.35];
      const baseHue = Math.abs(v.hue_shift || 0) <= 1 ? ((v.hue_shift || 0) * 360) : (v.hue_shift || 0);
      const hue = (baseHue + c * 42 + r * 14 + st.phase * 18) % 360;
      const bandLvl = bands[c] != null ? bands[c] : 0.5;
      const lit = (r / 7) <= bandLvl ? 0.54 : 0.16;
      return {
        rgb: hslToRgb(hue, v.saturation != null ? v.saturation : 1.0, lit),
        label: r === 7 ? ('B' + (c + 1)) : '',
      };
    }

    if (mode === 'dj') {
      const r7 = ['1/4', '1/8', '1/16', '1/32', 'BRAKE', 'SPIN', 'ECHO', 'RISER'];
      const r6 = ['LPF', 'HPF', 'TAPE', 'STUT', 'DUB', 'WASH', 'JET', 'GATE'];
      if (r === 7) return { rgb: c < 4 ? [56, 188, 255] : [255, 136, 48], label: r7[c] };
      if (r === 6) return { rgb: c < 4 ? [168, 92, 255] : [64, 224, 184], label: r6[c] };
      if (r === 5) return { rgb: c < 4 ? [52, 168, 244] : [244, 122, 54], label: (c < 4 ? 'A' : 'B') + ((c % 4) + 1) };
      if (r === 3 && c < 4) return { rgb: [232, 62, 76], label: ['LO', 'MID', 'HI', 'KEEP'][c] };
      if (r === 0 && (c === 0 || c === 4)) return { rgb: [56, 226, 118], label: c === 0 ? 'A ▶' : 'B ▶' };
      return { rgb: [34, 40, 52], label: '' };
    }

    if (mode === 'morph') {
      const m = (rs && rs.morph) || { x: 0.5, y: 0.25 };
      const dist = Math.hypot(c / 7 - m.x, r / 7 - m.y);
      const glow = clamp(1 - dist * 2.1, 0, 1);
      const hue = 195 + (c / 7) * 115;
      return {
        rgb: hslToRgb(hue, 0.85, 0.16 + glow * 0.45),
        label: glow > 0.72 ? '✦' : '',
      };
    }

    if (mode === 'pedalboard') {
      const devs = (rs && Array.isArray(rs.devices)) ? rs.devices : getActiveDevices();
      const sel = (rs && rs.selected_device_idx) || 0;
      const palette = [[248, 84, 92], [88, 182, 255], [244, 168, 46], [64, 232, 224], [72, 236, 152], [252, 206, 88], [188, 132, 255], [132, 152, 255]];
      if (r === 7 && c < devs.length) {
        const col = palette[c % palette.length];
        return { rgb: c === sel ? col : [Math.round(col[0] * 0.48), Math.round(col[1] * 0.48), Math.round(col[2] * 0.48)], label: String(devs[c].name || ('FX' + (c + 1))).slice(0, 6) };
      }
      if (r === 6 && c < devs.length) {
        const on = devs[c].on !== false;
        return { rgb: on ? [58, 228, 122] : [90, 48, 52], label: on ? 'ON' : 'BYP' };
      }
      const isRoot = (r * 5 + c) % 12 === 0;
      return { rgb: isRoot ? [88, 182, 255] : [38, 46, 62], label: '' };
    }

    if (mode === 'drummer') {
      const dr = (rs && rs.drummer) || { steps: [], active_step: 0 };
      if (r === 7 || r === 6) {
        const si = (r === 7 ? 0 : 8) + c;
        const val = (dr.steps && dr.steps[si]) || 0;
        const isPlay = dr.active_step === si;
        const rgb = isPlay ? [255, 255, 255] : (val === 2 ? [255, 112, 56] : (val === 1 ? [244, 178, 48] : [36, 42, 54]));
        return { rgb, label: String(si + 1) };
      }
      if (r < 4 && c < 4) return { rgb: [244, 146, 44], label: r === 0 ? ['KCK', 'SNR', 'HAT', 'PRC'][c] : '' };
      if (r < 4 && c >= 4) return { rgb: [152, 102, 255], label: r === 0 ? ['i', 'III', 'iv', 'v'][c - 4] : '' };
      return { rgb: [34, 40, 52], label: '' };
    }

    if (mode === 'review') {
      if (r >= 5 && c <= 1) return { rgb: [88, 182, 255], label: r === 7 && c === 0 ? 'A/B' : '' };
      if (r >= 5 && c >= 2 && c <= 4) return { rgb: [58, 228, 122], label: r === 7 && c === 3 ? 'YES' : '' };
      if (r >= 5 && c >= 5) return { rgb: [244, 68, 76], label: r === 7 && c === 6 ? 'NO' : '' };
      if (r === 3) return { rgb: [244, 168, 46], label: 'F' + (c + 1) };
      return { rgb: [34, 40, 52], label: '' };
    }

    // MPE / Modular / Mixer / Session default isomorphic palette
    const isRoot = (r * 5 + c) % 12 === 0;
    if (mode === 'modular' && r === 5 && c < 4) {
      return { rgb: [77, 255, 136], label: ['KCK', 'SNR', 'HAT', 'PRC'][c] };
    }
    return {
      rgb: isRoot ? [77, 255, 136] : [48, 66, 98],
      label: isRoot ? 'C' : '',
    };
  }

  /* ── Physical Button Dispatch (Zero Double-Fire) ── */
  function dispatchLocalHardwareButton(btnId) {
    if (btnId === 'play') {
      if (st.mode === 'looper' && HX.looperAudio && typeof HX.looperAudio.getState === 'function') {
        const ls = HX.looperAudio.getState();
        const recIdx = ls && Array.isArray(ls.slots)
          ? ls.slots.findIndex((sl) => sl && (sl.state === 'recording' || sl.state === 'overdubbing'))
          : -1;
        if (recIdx >= 0 && typeof HX.looperAudio.tap === 'function') {
          HX.looperAudio.tap(recIdx);
          syncQuickLooperUI();
          syncPhysicalButtonLeds();
          renderPadMatrix();
          renderCanvasNow();
          if (typeof HX.toast === 'function') HX.toast('Loop L' + (recIdx + 1) + ' playing', 1400);
          return;
        }
        const hasPlaying = ls && Array.isArray(ls.slots) && ls.slots.some((sl) => sl && sl.state === 'playing');
        const hasStopped = ls && Array.isArray(ls.slots) && ls.slots.some((sl) => sl && sl.has_audio && sl.state === 'stopped');
        if (hasPlaying && typeof HX.looperAudio.stopAll === 'function') {
          HX.looperAudio.stopAll();
          syncQuickLooperUI();
          renderPadMatrix();
          renderCanvasNow();
          return;
        }
        if (hasStopped && typeof HX.looperAudio.tap === 'function') {
          ls.slots.forEach((sl) => { if (sl && sl.has_audio && sl.state === 'stopped') HX.looperAudio.tap(sl.slot); });
          syncQuickLooperUI();
          renderPadMatrix();
          renderCanvasNow();
          return;
        }
      }
      if (typeof HX.toggle === 'function') HX.toggle();
      else if (HX.T && typeof HX.T.toggle === 'function') HX.T.toggle();
      return;
    }
    if (btnId === 'record') {
      if (st.mode === 'looper' && HX.looperAudio && typeof HX.looperAudio.toggleRecord === 'function') {
        const res = HX.looperAudio.toggleRecord();
        syncQuickLooperUI();
        syncPhysicalButtonLeds();
        renderPadMatrix();
        renderCanvasNow();
        if (typeof HX.toast === 'function') {
          if (res.action === 'armed') HX.toast('Loop L' + (res.slot + 1) + ' ARMED — hit any Drum or Synth pad to start recording', 2400);
          else if (res.action === 'disarmed') HX.toast('Loop L' + (res.slot + 1) + ' disarmed', 1400);
          else HX.toast('Loop L' + (res.slot + 1) + ' playing', 1400);
        }
        return;
      }
      if (typeof HX.toggleRec === 'function') HX.toggleRec();
      return;
    }
    if (btnId === 'metronome') {
      if (typeof HX.toggleMetro === 'function') HX.toggleMetro();
      else if (HX.looperAudio && typeof HX.looperAudio.toggleMetronome === 'function') HX.looperAudio.toggleMetronome();
      return;
    }
    if (btnId === 'tap_tempo') {
      const tapEl = typeof document !== 'undefined' && document.getElementById('btnTap');
      if (tapEl && typeof tapEl.click === 'function') tapEl.click();
      else if (typeof HX.toast === 'function') HX.toast('Tap Tempo', 900);
      return;
    }
    if (btnId === 'undo') {
      if (st.mode === 'looper' && HX.looperAudio && typeof HX.looperAudio.undo === 'function') {
        HX.looperAudio.undo();
      } else if (typeof HX.undo === 'function') {
        HX.undo();
      }
      return;
    }
    if (btnId === 'quantize') {
      if (st.mode === 'looper' && HX.looperAudio && typeof HX.looperAudio.getState === 'function') {
        const cur = HX.looperAudio.getState().quantize || '1 Bar';
        const cycle = ['Off', '1 Beat', '1 Bar'];
        const next = cycle[(cycle.indexOf(cur) + 1) % cycle.length];
        if (typeof HX.looperAudio.setQuantize === 'function') HX.looperAudio.setQuantize(next);
        if (typeof HX.toast === 'function') HX.toast('Looper Quantize: ' + next, 1200);
      } else if (typeof HX.quantizeSelected === 'function') {
        HX.quantizeSelected();
      } else if (typeof HX.toast === 'function') {
        HX.toast('Quantize triggered', 1000);
      }
      return;
    }
    if (btnId === 'double_loop') {
      if (HX.looperAudio && typeof HX.looperAudio.getState === 'function' && typeof HX.looperAudio.setBars === 'function') {
        const curBars = Number(HX.looperAudio.getState().defaultBars || 4);
        const nextBars = curBars >= 16 ? 1 : curBars * 2;
        HX.looperAudio.setBars(nextBars);
        if (typeof HX.toast === 'function') HX.toast('Loop Length ×2 → ' + nextBars + ' Bars', 1200);
      } else if (typeof HX.doubleLoop === 'function') {
        HX.doubleLoop();
      } else if (typeof HX.toast === 'function') {
        HX.toast('Double Loop', 1000);
      }
      return;
    }
    if (btnId === 'capture') {
      if (HX.captureMidi && typeof HX.captureMidi.capture === 'function') {
        HX.captureMidi.capture({ autoCreateMidiTrack: true });
        return;
      }
      const capEl = typeof document !== 'undefined' && document.getElementById('btnCaptureMidi');
      if (capEl && typeof capEl.click === 'function') capEl.click();
      else if (typeof HX.toast === 'function') HX.toast('Capture MIDI', 1100);
      return;
    }
    if (btnId === 'setup') {
      const next = !st.optionsOpen;
      st.optionsOpen = next;
      if (HX.push3 && typeof HX.push3.setOptionsOpen === 'function') {
        HX.push3.setOptionsOpen(next);
      } else {
        apiPost('/api/daw/push/options', { open: next, options_open: next });
      }
      syncPedalboardSubbarUI();
      return;
    }
    if (btnId === 'automation') {
      if (typeof HX.toggleAutoArm === 'function') HX.toggleAutoArm();
      else if (HX.S && HX.S.ui) HX.S.ui.autoArm = !HX.S.ui.autoArm;
    }
  }

  function triggerPhysicalButton(spec) {
    if (!spec) return;
    if (spec.id === 'setup') {
      dispatchLocalHardwareButton('setup');
      syncPhysicalButtonLeds();
      return;
    }

    const dockOpen = !!(HX.push3 && typeof HX.push3.isOpen === 'function' && HX.push3.isOpen());
    const alwaysLocal = spec.id === 'quantize' || spec.id === 'double_loop';
    if (!dockOpen || alwaysLocal) {
      dispatchLocalHardwareButton(spec.id);
    }

    apiPost('/api/daw/push/input', {
      kind: 'button',
      cc: spec.cc,
      button: spec.id,
      pressed: true,
    }).then((res) => {
      if (res && res.status) {
        if (typeof res.status.event_seq === 'number' && res.status.event_seq > st.eventSeq) {
          st.eventSeq = res.status.event_seq;
        }
        ingestStatus(res.status);
      } else if (dockOpen && !alwaysLocal) {
        // Offline fallback when dock is open but backend is unreachable
        dispatchLocalHardwareButton(spec.id);
      }
    });

    syncPhysicalButtonLeds();
    renderCanvasNow();
  }

  /* ── Actions Shared by Push 3 & Push 2 Surfaces ── */
  function setMode(modeId) {
    st.mode = modeId;
    if (modeId === 'looper') {
      if (!st.layout.startsWith('looper_')) st.layout = st.lastLooperLayout || 'looper_drums';
    } else if (modeId === 'mpe') {
      st.layout = 'mpe_synth';
    } else if (PUSH_LAYOUT_BY_ID[modeId]) {
      st.layout = modeId;
    }
    writeLS(LS_LAYOUT, st.layout);
    if (HX.push3 && typeof HX.push3.setMode === 'function') {
      HX.push3.setMode(modeId, true);
    } else {
      apiPost('/api/daw/push/mode', { mode: modeId, layout: st.layout, auto_switch: st.autoSwitch, bank: 0 });
    }
    syncLayoutButtonUI();
    syncModeButtonsUI();
    syncPedalboardSubbarUI();
    syncTouchStripUI();
    syncInstrumentDeckUI();
    renderPadMatrix();
    renderCanvasNow();
    if (modeId === 'looper') maybePromptLooperTour();
  }

  function setPedalboardView(view) {
    st.pedalboardView = view;
    if (HX.push3 && typeof HX.push3.setPedalboardView === 'function') {
      HX.push3.setPedalboardView(view);
    } else {
      apiPost('/api/daw/push/pedalboard', { view });
    }
    syncPedalboardSubbarUI();
    renderCanvasNow();
  }

  function toggleParallelSplit() {
    st.parallelSplit = !st.parallelSplit;
    apiPost('/api/daw/push/pedalboard', { parallel_split: st.parallelSplit });
    syncPedalboardSubbarUI();
    renderCanvasNow();
  }

  function reorderActiveDevice(dir) {
    const track = getActiveTrack();
    if (!track || !Array.isArray(track.devices) || track.devices.length < 2) {
      if (typeof HX.toast === 'function') HX.toast('Add 2+ devices on the active track to reorder FX', 1300);
      return;
    }
    const p3State = HX.push3 && typeof HX.push3.getState === 'function' ? HX.push3.getState() : null;
    const curIdx = clamp(Number((p3State && p3State.selectedDeviceIdx) || 0), 0, track.devices.length - 1);
    const nextIdx = clamp(curIdx + (dir > 0 ? 1 : -1), 0, track.devices.length - 1);
    if (curIdx === nextIdx) return;
    const item = track.devices.splice(curIdx, 1)[0];
    track.devices.splice(nextIdx, 0, item);
    apiPost('/api/daw/push/mode', { selected_device_idx: nextIdx });
    if (typeof HX.emit === 'function') HX.emit('devices', track.id);
    if (typeof HX.toast === 'function') HX.toast('Moved ' + (item.name || 'FX') + ' → Slot ' + (nextIdx + 1), 1200);
    renderCanvasNow();
  }

  function touchEncoder(idx, touched) {
    const i = clamp(idx, 0, 7);
    st.touchedEncoders[i] = !!touched;
    if (HX.push3 && typeof HX.push3.touchEncoder === 'function') {
      HX.push3.touchEncoder(i, !!touched);
    } else {
      apiPost('/api/daw/push/input', { kind: 'encoder_touch', encoder: i, touched: !!touched });
    }
    syncEncoderUI();
    renderCanvasNow();
  }

  function turnEncoder(idx, delta) {
    const i = clamp(idx, 0, 7);
    const scaled = Number(delta || 0) * clamp(st.encoderSensitivity || 1, 0.25, 3);
    if (HX.push3 && typeof HX.push3.applyEncoderDelta === 'function') {
      HX.push3.applyEncoderDelta(i, scaled);
    } else {
      const steps = scaled >= 0 ? Math.max(1, Math.round(scaled * 24)) : Math.min(-1, Math.round(scaled * 24));
      apiPost('/api/daw/push/input', { kind: 'encoder_turn', encoder: i, steps });
    }
    renderCanvasNow();
  }

  function setTouchStrip(normVal, touched) {
    const cfg = TOUCH_STRIP_ROLES[st.mode] || TOUCH_STRIP_ROLES.pedalboard;
    st.touchStripValue = cfg.bipolar ? clamp(normVal, -1, 1) : clamp(normVal, 0, 1);
    if (typeof touched === 'boolean') st.touchStripTouched = touched;

    if (cfg.role === 'crossfader' && HX.djHardware && typeof HX.djHardware.setState === 'function') {
      HX.djHardware.setState({ crossfader: st.touchStripValue });
    } else if (cfg.role === 'master_filter' && HX.djState) {
      if (!HX.djState.djEnabled && typeof HX.setDjEnabled === 'function') {
        try { HX.setDjEnabled(true); } catch (_) { HX.djState.djEnabled = true; }
      }
      HX.djState.filter_pos = st.touchStripValue;
      if (typeof HX.djPushState === 'function') HX.djPushState(true);
      if (typeof HX.renderDj === 'function') HX.renderDj();
    }
    apiPost('/api/daw/push/touchstrip', { value: st.touchStripValue, touched: st.touchStripTouched });
    syncTouchStripUI();
    renderCanvasNow();
  }

  function handlePadPress(r, c, pressed) {
    const isLooperRow7 = st.mode === 'looper' && r === 7;
    if (isLooperRow7) {
      if (pressed) {
        st.padHoldStart[c] = Date.now();
        if (st.padHoldTimers[c]) clearTimeout(st.padHoldTimers[c]);
        st.padHoldTimers[c] = setTimeout(() => {
          st.padHoldTimers[c] = null;
          st.padHoldStart[c] = 0;
          st.padClearedFlash[c] = Date.now() + 300;
          // If push3 is absent, clear looper directly as fallback
          if (!(HX.push3 && typeof HX.push3.handlePadInteraction === 'function')) {
            const actualSlot = getLooperSlotOffset() + c;
            if (HX.looperAudio && typeof HX.looperAudio.clear === 'function') HX.looperAudio.clear(actualSlot);
            apiPost('/api/daw/push/looper', { action: 'clear', slot: actualSlot });
          }
          renderPadMatrix();
        }, LOOPER_HOLD_DELETE_MS);
      } else {
        const heldMs = st.padHoldStart[c] ? (Date.now() - st.padHoldStart[c]) : 0;
        st.padHoldStart[c] = 0;
        if (st.padHoldTimers[c]) {
          clearTimeout(st.padHoldTimers[c]);
          st.padHoldTimers[c] = null;
        }
        if (ui.padEls && ui.padEls[7] && ui.padEls[7][c]) {
          ui.padEls[7][c].classList.remove('is-holding');
          ui.padEls[7][c].style.setProperty('--hold-pct', '0%');
        }
        // Standalone fallback tap / double-tap when push_bridge is not loaded
        if (!(HX.push3 && typeof HX.push3.handlePadInteraction === 'function') && heldMs < LOOPER_HOLD_DELETE_MS) {
          const actualSlot = getLooperSlotOffset() + c;
          const now = Date.now();
          if (st.padLastTapTs[c] && (now - st.padLastTapTs[c]) <= LOOPER_DOUBLE_TAP_MS) {
            st.padLastTapTs[c] = 0;
            if (HX.looperAudio && typeof HX.looperAudio.doubleTap === 'function') HX.looperAudio.doubleTap(actualSlot);
            apiPost('/api/daw/push/looper', { action: 'set_state', slot: actualSlot, state: 'stopped' });
          } else {
            st.padLastTapTs[c] = now;
            if (HX.looperAudio && typeof HX.looperAudio.tap === 'function') HX.looperAudio.tap(actualSlot);
            apiPost('/api/daw/push/looper', { action: 'trigger', slot: actualSlot });
          }
        }
      }
    }

    if (HX.push3 && typeof HX.push3.handlePadInteraction === 'function') {
      HX.push3.handlePadInteraction(r, c, pressed);
    } else if (!isLooperRow7) {
      apiPost('/api/daw/push/input', { kind: 'pad', row: r, col: c, pressed: !!pressed, velocity: pressed ? 110 : 0 });
    }
    renderPadMatrix();
    renderCanvasNow();
  }

  async function scanUsb() {
    let res = null;
    if (HX.push3 && typeof HX.push3.probe === 'function') {
      res = await HX.push3.probe(true);
    } else {
      res = await apiPost('/api/daw/push/probe', { smoke_test: true });
    }
    attachWebMidiListener();
    if (res) ingestStatus(res);
    if (typeof HX.toast === 'function') {
      const msg = st.hardwareConnected
        ? ('Connected to ' + (st.hardwareModel || 'Ableton Push 3'))
        : 'Scan complete · Virtual Preview active (plug in Push 3/2 or USB MIDI controller)';
      HX.toast(msg, 2200);
    }
    return res;
  }

  /* ── Live LCD Rendering + Single-Flight USB Frame Coordination ── */
  function renderCanvasNow() {
    if (!ui.canvasEl) return;

    // When push_bridge.js owns this canvas via attachCanvas(), it is the SOLE single-flight
    // /api/daw/push/frame-raw poster so two competing USB frame loops never fight over hardware!
    if (st.attachedCanvas && st.attachedCanvas === ui.canvasEl) {
      if (HX.push3 && typeof HX.push3.renderNow === 'function') {
        try { HX.push3.renderNow(true); } catch (_) {}
      }
      return;
    }

    // Fallback local renderer ONLY when HX.push3.attachCanvas is absent
    const rs = getLiveRenderState();
    if (HX.pushPedalboard && typeof HX.pushPedalboard.render === 'function') {
      try {
        HX.pushPedalboard.render(ui.canvasEl, rs);
      } catch (_) {}
    }

    const dockStreaming = !!(HX.push3 && typeof HX.push3.isOpen === 'function' && HX.push3.isOpen());
    if (
      st.hardwareConnected &&
      !dockStreaming &&
      !st.frameInFlight &&
      !(typeof document !== 'undefined' && document.hidden) &&
      HX.pushPedalboard &&
      typeof HX.pushPedalboard.packCanvasToBgr565 === 'function'
    ) {
      const now = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
      if (now - st.lastFramePushMs >= 40) {
        st.lastFramePushMs = now;
        try {
          const bgr565 = HX.pushPedalboard.packCanvasToBgr565(ui.canvasEl);
          if (bgr565) {
            st.frameInFlight = true;
            st.frameSeq += 1;
            apiPost('/api/daw/push/frame', {
              format: 'bgr565',
              data_b64: bytesToBase64(bgr565),
              client_id: st.clientId,
              seq: st.frameSeq,
              force: false,
            }).finally(() => { st.frameInFlight = false; });
          }
        } catch (_) {
          st.frameInFlight = false;
        }
      }
    }
  }

  /* ── UI Synchronization Helpers ── */
  function syncConnectionBadgeUI() {
    if (!ui.hwBadge) return;
    const ctrl = CONTROLLERS[st.selectedController] || CONTROLLERS.push3;
    if (ctrl.layout === 'external_midi') {
      const extPorts = getExternalOnlyControllers().filter((c) => c.connected);
      const hasExt = extPorts.length > 0;
      ui.hwBadge.className = 'cc-hw-badge' + (hasExt ? ' is-live' : '');
      ui.hwBadge.textContent = hasExt
        ? ('● ' + extPorts[0].name + (extPorts.length > 1 ? (' +' + (extPorts.length - 1)) : ''))
        : '○ Virtual Knob Bank · Ready for USB / Push 3 Port 3';
      return;
    }

    const isLive = !!st.hardwareConnected;
    const model = st.hardwareModel || ctrl.name;
    const fps = isLive && st.measuredFps > 0 ? (' · ' + Math.round(st.measuredFps) + ' FPS') : '';
    ui.hwBadge.className = 'cc-hw-badge' + (isLive ? ' is-live' : '');
    ui.hwBadge.textContent = isLive ? ('● ' + model + fps) : '○ Virtual Preview';
  }

  function syncControllerSwitcherUI() {
    for (const id in ui.ctrlBtns) {
      const btn = ui.ctrlBtns[id];
      const on = id === st.selectedController;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-pressed', String(on));
    }
  }

  function syncModeButtonsUI() {
    for (const id in ui.modeBtns) {
      const btn = ui.modeBtns[id];
      const on = id === st.mode;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-pressed', String(on));
    }
    if (ui.autoBtn) {
      ui.autoBtn.classList.toggle('is-active', !!st.autoSwitch);
      ui.autoBtn.setAttribute('aria-pressed', String(!!st.autoSwitch));
    }
    syncLayoutButtonUI();
    if (ui.padLegend) {
      const ly = PUSH_LAYOUT_BY_ID[st.layout];
      ui.padLegend.textContent = (ly && ly.mode === st.mode && ly.legend)
        ? ly.legend
        : (MODE_PAD_LEGENDS[st.mode] || MODE_PAD_LEGENDS.pedalboard);
    }
  }

  function syncInstrumentDeckUI() {
    // 1. Active Drum Editor banner
    if (ui.drumEditBanner) {
      ui.drumEditBanner.hidden = !st.drumEditor.active;
      if (ui.drumEditTitle) {
        ui.drumEditTitle.textContent = 'Drum Edit: ' + (st.drumEditor.padLabel || st.drumEditor.padId || 'PAD');
      }
      for (let i = 0; i < ui.drumEditPageBtns.length; i++) {
        const b = ui.drumEditPageBtns[i];
        const on = i === st.drumEditor.page;
        b.classList.toggle('is-active', on);
        b.setAttribute('aria-pressed', String(on));
      }
    }

    // 2. 1-Tap Live Source buttons
    for (const sid in ui.liveSourceBtns) {
      const b = ui.liveSourceBtns[sid];
      const on = sid === st.liveSource;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', String(on));
    }

    // 3. MPE Synth Category tabs & Patch dropdown
    const patches = getMpeSynthPatches();
    for (const cat in ui.synthCatBtns) {
      const b = ui.synthCatBtns[cat];
      const on = cat === st.mpeSynthCategory;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', String(on));
    }
    if (ui.synthPatchSelect) {
      const filtered = st.mpeSynthCategory === 'All'
        ? patches
        : patches.filter((p) => p.category.toLowerCase() === st.mpeSynthCategory.toLowerCase());
      const list = filtered.length ? filtered : patches;
      clearNode(ui.synthPatchSelect);
      let hasCurrent = false;
      for (let i = 0; i < list.length; i++) {
        const p = list[i];
        const opt = el('option', { value: p.id, text: p.name + ' (' + p.category + ')' });
        if (p.id === st.mpeSynthPatch) {
          opt.selected = true;
          hasCurrent = true;
        }
        ui.synthPatchSelect.appendChild(opt);
      }
      if (!hasCurrent && list[0]) {
        st.mpeSynthPatch = list[0].id;
        ui.synthPatchSelect.value = list[0].id;
      }
    }

    // 4. Scale / Root / In-Key / Octave controls
    if (ui.scaleRootSelect) ui.scaleRootSelect.value = st.mpeScale.root;
    if (ui.scaleNameSelect) ui.scaleNameSelect.value = st.mpeScale.scale;
    if (ui.scaleInKeyBtn) {
      ui.scaleInKeyBtn.textContent = st.mpeScale.inKey ? 'In-Key' : 'Chromatic';
      ui.scaleInKeyBtn.classList.toggle('is-active', !!st.mpeScale.inKey);
      ui.scaleInKeyBtn.setAttribute('aria-pressed', String(!!st.mpeScale.inKey));
    }
    if (ui.scaleOctVal) ui.scaleOctVal.textContent = 'Oct ' + st.mpeScale.octave;

    // 5. Drum Kit Selector (10 kits)
    for (const kid in ui.drumKitBtns) {
      const b = ui.drumKitBtns[kid];
      const on = kid === st.drumKit;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', String(on));
    }
    if (ui.drumKitSection) {
      const highlightDrums = isDrumPadMatrixActive() || st.liveSource === 'drums' || st.drumEditor.active;
      ui.drumKitSection.classList.toggle('is-emphasized', highlightDrums);
    }
  }

  function syncPedalboardSubbarUI() {
    const isLooper = st.mode === 'looper';
    if (st.rootEl) {
      st.rootEl.classList.toggle('cc-mode-looper', isLooper);
    }
    if (ui.pbSubbar) {
      ui.pbSubbar.hidden = isLooper;
    }
    if (ui.looperTopBar) {
      ui.looperTopBar.hidden = !isLooper;
    }
    if (ui.looperPadGuide) {
      ui.looperPadGuide.hidden = !isLooper;
    }
    // In Looper mode, hide the top 8 encoders above the LCD and collapse the LCD recreation
    // by default (toggleable via Show LCD button while keeping the canvas alive & streaming 60fps to Push 3!)
    if (ui.encStrip) {
      ui.encStrip.hidden = isLooper;
    }
    if (ui.heroDeck) {
      ui.heroDeck.classList.toggle('cc-lcd-collapsed', isLooper && !st.showLooperLcd);
    }
    if (ui.looperLcdToggleBtn) {
      ui.looperLcdToggleBtn.classList.toggle('is-active', !!st.showLooperLcd);
      ui.looperLcdToggleBtn.setAttribute('aria-pressed', String(!!st.showLooperLcd));
      ui.looperLcdToggleBtn.textContent = st.showLooperLcd ? 'Hide LCD' : 'Show LCD';
    }
    for (const v in ui.pbViewBtns) {
      const b = ui.pbViewBtns[v];
      const on = st.pedalboardView === v;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', String(on));
    }
    if (ui.pbOptionsBtn) {
      ui.pbOptionsBtn.classList.toggle('is-active', !!st.optionsOpen);
      ui.pbOptionsBtn.setAttribute('aria-pressed', String(!!st.optionsOpen));
    }
    if (ui.pbParallelBtn) {
      ui.pbParallelBtn.classList.toggle('is-active', !!st.parallelSplit);
      ui.pbParallelBtn.setAttribute('aria-pressed', String(!!st.parallelSplit));
    }
    if (ui.looperHint) {
      ui.looperHint.hidden = !isLooper;
    }
  }

  function syncTouchStripUI() {
    const cfg = TOUCH_STRIP_ROLES[st.mode] || TOUCH_STRIP_ROLES.pedalboard;
    if (ui.stripLbl) ui.stripLbl.textContent = cfg.label;
    const pct = cfg.bipolar ? ((st.touchStripValue + 1) * 50) : (st.touchStripValue * 100);
    if (ui.stripFill) ui.stripFill.style.height = clamp(pct, 2, 100).toFixed(1) + '%';
    if (ui.stripVal) {
      ui.stripVal.textContent = cfg.bipolar
        ? (st.touchStripValue >= 0 ? '+' : '') + Math.round(st.touchStripValue * 100) + '%'
        : Math.round(st.touchStripValue * 100) + '%';
    }
  }

  function syncEncoderUI() {
    for (let i = 0; i < ui.encEls.length; i++) {
      ui.encEls[i].classList.toggle('is-touched', !!st.touchedEncoders[i]);
    }
  }

  function syncPhysicalButtonLeds() {
    const S = HX.S || {};
    const T = HX.T || {};
    const playing = !!(T.playing || S.playing);
    const ls = (HX.looperAudio && typeof HX.looperAudio.getState === 'function') ? HX.looperAudio.getState() : null;
    const looperRecOrArmed = !!(st.mode === 'looper' && ls && (
      ls.armedSlot >= 0
      || (Array.isArray(ls.slots) && ls.slots.some((sl) => sl && (sl.state === 'recording' || sl.state === 'overdubbing')))
      || ls.arrangeRecActive
    ));
    const recording = st.mode === 'looper' ? looperRecOrArmed : !!(T.recording || S.recording);
    const metro = !!(S.metronome || (HX.looperAudio && HX.looperAudio.getState && HX.looperAudio.getState().metronome));
    const autoArm = !!(S.ui && S.ui.autoArm);

    const activeMap = {
      play: playing,
      record: recording,
      metronome: metro,
      setup: !!st.optionsOpen,
      automation: autoArm,
    };
    for (const id in ui.physBtns) {
      const btn = ui.physBtns[id];
      const on = !!activeMap[id];
      btn.classList.toggle('is-lit', on);
      btn.setAttribute('aria-pressed', String(on));
    }
  }

  function syncQuickLooperUI() {
    const ls = (HX.looperAudio && typeof HX.looperAudio.getState === 'function')
      ? HX.looperAudio.getState()
      : null;
    const curInput = (ls && ls.globalInput) || 'synth';
    const curTiming = (ls && ls.timingMode) || 'grid';
    let activeLoops = 0;
    if (ls && Array.isArray(ls.slots)) {
      for (let i = 0; i < ls.slots.length; i++) {
        if (ls.slots[i] && ls.slots[i].has_audio) activeLoops += 1;
      }
    }
    for (const id in ui.looperInBtns) {
      const b = ui.looperInBtns[id];
      const on = id === curInput;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', String(on));
    }
    for (const id in ui.looperTimingBtns) {
      const b = ui.looperTimingBtns[id];
      const on = id === curTiming;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', String(on));
    }
    const totalSlots = (ls && Array.isArray(ls.slots) && ls.slots.length) ? ls.slots.length : 8;
    const slotOff = (ls && typeof ls.slotOffset === 'number') ? Math.max(0, ls.slotOffset) : 0;
    if (ui.looperCountPill) {
      ui.looperCountPill.textContent = activeLoops + '/' + totalSlots + ' Loops';
    }
    if (ui.looperPagePill) {
      const startN = slotOff + 1;
      const endN = Math.min(totalSlots, slotOff + 8);
      ui.looperPagePill.textContent = totalSlots > 8
        ? ('L' + startN + '–L' + endN + ' / ' + totalSlots)
        : ('L1–L8');
    }
    if (ui.looperPageLeftBtn) {
      ui.looperPageLeftBtn.disabled = slotOff <= 0;
    }
    if (ui.looperPageRightBtn) {
      const atMax = totalSlots >= 32 && (slotOff + 8 >= totalSlots);
      ui.looperPageRightBtn.disabled = atMax;
      ui.looperPageRightBtn.textContent = (slotOff + 8 >= totalSlots && totalSlots < 32) ? '▶ +Track' : '▶';
    }
    if (ui.looperAutosavePill) {
      const savedTs = ls && ls.lastAutosaveTs ? ls.lastAutosaveTs : 0;
      ui.looperAutosavePill.textContent = savedTs > 0
        ? ('Autosaved · ' + activeLoops + ' loop' + (activeLoops === 1 ? '' : 's'))
        : 'Crash-Safe Autosave ON';
      ui.looperAutosavePill.classList.toggle('is-saved', savedTs > 0);
    }
    const curFxMode = (ls && ls.fxMode) || 'none';
    if (ui.looperTrackFxBtn) {
      const on = curFxMode === 'track';
      ui.looperTrackFxBtn.classList.toggle('is-active', on);
      ui.looperTrackFxBtn.setAttribute('aria-pressed', String(on));
    }
    if (ui.looperMasterFxBtn) {
      const on = curFxMode === 'master';
      ui.looperMasterFxBtn.classList.toggle('is-active', on);
      ui.looperMasterFxBtn.setAttribute('aria-pressed', String(on));
    }
    renderLooperFxPanel();
    if (ui.looperTimingToggleBtn) {
      const isFree = curTiming === 'freeform';
      ui.looperTimingToggleBtn.classList.toggle('is-active', isFree);
      ui.looperTimingToggleBtn.setAttribute('aria-pressed', String(isFree));
      ui.looperTimingToggleBtn.textContent = isFree ? 'Freeform' : ('Grid ' + (ls && ls.defaultBars ? ls.defaultBars : 4) + 'B');
    }
    // Sync top Looper Action Bar buttons (Arm Loop + Rec → Arrange + Layout Pills)
    const armedSlot = ls && typeof ls.armedSlot === 'number' ? ls.armedSlot : -1;
    const recSlot = (ls && Array.isArray(ls.slots))
      ? ls.slots.findIndex((sl) => sl && (sl.state === 'recording' || sl.state === 'overdubbing'))
      : -1;
    if (ui.looperArmBtn) {
      const isRec = recSlot >= 0;
      const isArmed = armedSlot >= 0;
      ui.looperArmBtn.classList.toggle('is-recording', isRec);
      ui.looperArmBtn.classList.toggle('is-armed', !isRec && isArmed);
      ui.looperArmBtn.setAttribute('aria-pressed', String(isRec || isArmed));
      const recBars = isRec && ls && ls.slots && ls.slots[recSlot] ? (ls.slots[recSlot].bars || 4) : 4;
      ui.looperArmBtn.textContent = isRec
        ? ('■ Loop L' + (recSlot + 1) + ' (' + recBars + 'B)')
        : (isArmed ? ('● L' + (armedSlot + 1) + ' Armed · Hit Pad') : '● Arm Loop (1st Hit)');
    }
    if (ui.looperArrRecBtn) {
      const arrOn = !!(ls && ls.arrangeRecEnabled);
      const arrLive = !!(ls && ls.arrangeRecActive);
      const arrBusy = !!(ls && ls.arrangeRecBusy);
      const arrSec = ls && typeof ls.arrangeRecSec === 'number' ? ls.arrangeRecSec : 0;
      const mm = Math.floor(arrSec / 60);
      const ss = String(Math.floor(arrSec % 60)).padStart(2, '0');
      ui.looperArrRecBtn.classList.toggle('is-recording', arrLive);
      ui.looperArrRecBtn.classList.toggle('is-armed', arrOn && !arrLive);
      ui.looperArrRecBtn.disabled = arrBusy;
      ui.looperArrRecBtn.setAttribute('aria-pressed', String(arrOn || arrLive));
      ui.looperArrRecBtn.textContent = arrBusy
        ? 'Saving to Arrange…'
        : (arrLive ? ('■ Save Arrange (' + mm + ':' + ss + ')') : (arrOn ? '● Rec → Arrange (Armed)' : '● Rec → Arrange'));
    }
    for (const lid in ui.looperLayoutBtns) {
      const lb = ui.looperLayoutBtns[lid];
      const on = st.layout === lid;
      lb.classList.toggle('is-active', on);
      lb.setAttribute('aria-pressed', String(on));
    }
    if (ui.looperKitSelect) {
      ui.looperKitSelect.hidden = st.layout !== 'looper_drums';
      if (st.drumKit) ui.looperKitSelect.value = st.drumKit;
    }
    if (ui.looperSynthSelect) {
      ui.looperSynthSelect.hidden = st.layout !== 'looper_synth';
      if (st.mpeSynthPatch) ui.looperSynthSelect.value = st.mpeSynthPatch;
    }
  }

  function renderDetectedChipsInto(host) {
    if (!host) return;
    clearNode(host);
    if (!st.controllers.length) {
      host.appendChild(
        el('span', {
          className: 'cc-chip is-virtual',
          text: '○ Virtual Surface · Plug Push 3, Port 3 Ext, or any USB MIDI Knob Box',
        })
      );
      return;
    }
    for (let i = 0; i < st.controllers.length; i++) {
      const c = st.controllers[i];
      host.appendChild(
        el('span', {
          className: 'cc-chip' + (c.connected ? ' is-connected' : ''),
          'data-ctrl-kind': c.kind || 'midi',
          text: (c.connected ? '● ' : '○ ') + c.name,
        })
      );
    }
  }

  function syncExternalLearnPanelUI() {
    renderDetectedChipsInto(ui.extChipsHost);
    if (ui.extTargetSelect && st.extLearnTarget) {
      ui.extTargetSelect.value = st.extLearnTarget;
    }
    if (ui.extLearnBtn) {
      const on = !!st.extLearnActive;
      ui.extLearnBtn.classList.toggle('is-learning', on);
      ui.extLearnBtn.setAttribute('aria-pressed', String(on));
      ui.extLearnBtn.textContent = on ? '● Learning… Turn Knob' : 'Learn External Knob';
    }
    if (ui.sensRange) ui.sensRange.value = String(st.encoderSensitivity);
    if (ui.sensVal) ui.sensVal.textContent = Number(st.encoderSensitivity || 1).toFixed(2) + 'x';

    const ev = st.extLastEvent;
    const badgeText = (!ev || (ev.cc == null && ev.value == null))
      ? 'Last Ext CC: —'
      : ('CC ' + (ev.cc != null ? ev.cc : '?') +
          ' · Ch ' + (Number(ev.channel || 0) + 1) +
          ' · Val ' + (ev.raw != null ? ev.raw : Math.round(clamp(Number(ev.value || 0), 0, 1) * 127)) +
          (ev.controller ? (' · ' + ev.controller) : ''));
    const isLive = !!(ev && (ev.cc != null || ev.value != null));
    const isFlash = isLive && (Date.now() - st.extLastFlashMs) < 900;

    if (ui.extCcBadge) {
      ui.extCcBadge.className = 'cc-ext-cc-badge' + (isLive ? ' is-live' : '') + (isFlash ? ' is-flash' : '');
      ui.extCcBadge.textContent = badgeText;
    }
    if (ui.extBoxCcBadge) {
      ui.extBoxCcBadge.className = 'cc-ext-cc-badge cc-ext-cc-hero' + (isLive ? ' is-live' : '') + (isFlash ? ' is-flash' : '');
      ui.extBoxCcBadge.textContent = isLive ? ('● ' + badgeText) : '○ Waiting for External MIDI CC…';
    }
  }

  function renderPadMatrix() {
    if (!ui.padEls) return;
    const rs = getLiveRenderState();
    const grid = st.ledGrid;
    const now = Date.now();
    const drumsActive = isDrumPadMatrixActive();
    const synthRows = isSynthPadMatrixActive();
    const row3IsLiveSource = st.mode === 'looper' && (st.layout === 'looper_drums' || st.layout === 'looper_synth');

    for (let r = 7; r >= 0; r--) {
      for (let c = 0; c < 8; c++) {
        const pad = ui.padEls[r][c];
        if (!pad) continue;
        const cell = grid && grid[r] && grid[r][c] ? grid[r][c] : null;
        const fb = fallbackPadVisual(r, c, st.mode, rs);

        // In looper_drums (rows 0..2), looper_synth (rows 0..2), mpe_synth (rows 0..7), and row 3 live source bar,
        // always prefer our vivid client-authoritative pad labels & colorways so pads match MPE Drums/Synth 1:1!
        const clientAuthoritative =
          (drumsActive && r <= 2) ||
          (synthRows > 0 && r < synthRows) ||
          (row3IsLiveSource && r === 3);

        // For RGB color: ALWAYS mirror Push 3 hardware's exact st.ledGrid RGB when present
        // (except Row 7 looper slots where client HX.looperAudio is live-authoritative for instant armed/rec/play flash).
        // Keep clientAuthoritative for crisp MPE Drum/Synth pad labels!
        const isLiveLooperSlotRow = (st.mode === 'looper' && r === 7);
        const hasHwRgb = cell && Array.isArray(cell.rgb) && cell.rgb.length >= 3;
        let rgb = (!isLiveLooperSlotRow && hasHwRgb) ? cell.rgb : fb.rgb;
        const label = (!clientAuthoritative && cell && cell.label) ? cell.label : fb.label;

        pad.style.setProperty('--pad-rgb', rgb[0] + ',' + rgb[1] + ',' + rgb[2]);
        pad.textContent = label;
        const cleanPadLabel = label ? String(label).replace(/\s+/g, ' ').trim() : '';
        pad.setAttribute(
          'aria-label',
          cleanPadLabel ? (cleanPadLabel + ' (Row ' + (r + 1) + ' Col ' + (c + 1) + ')') : ('Pad Row ' + (r + 1) + ' Col ' + (c + 1))
        );
        pad.classList.toggle('is-root-pad', !!fb.isRoot);
        pad.classList.toggle('is-src-active', !!fb.activeSource);

        // Drum pad 450ms hold-to-edit glow ring & active editing state
        const isDrumCell = drumsActive && r <= 2;
        const isDrumHoldHere = isDrumCell && st.drumHold.active && st.drumHold.row === r && st.drumHold.col === c;
        const isDrumEdited = isDrumCell && st.drumEditor.active && st.drumEditor.row === r && st.drumEditor.col === c;
        pad.classList.toggle('is-drum-editing', isDrumEdited);

        if (st.mode === 'looper' && r === 7) {
          // Looper Row 7 650ms hold-to-delete crimson bar
          const looperOff = getLooperSlotOffset(rs);
          const rsSlot = rs && rs.looper && rs.looper.slots && rs.looper.slots[looperOff + c];
          const remoteHold = rsSlot && typeof rsSlot.hold_progress === 'number' ? rsSlot.hold_progress : 0;
          const localHold = st.padHoldStart[c] ? clamp((now - st.padHoldStart[c]) / LOOPER_HOLD_DELETE_MS, 0, 1) : 0;
          const holdPct = Math.max(remoteHold, localHold);
          pad.classList.toggle('is-holding', holdPct > 0.02);
          pad.classList.remove('is-drum-holding');
          pad.style.setProperty('--hold-pct', Math.round(holdPct * 100) + '%');
          pad.classList.toggle('is-cleared', now < st.padClearedFlash[c]);
        } else if (isDrumHoldHere) {
          const pct = clamp((now - st.drumHold.startMs) / DRUM_HOLD_EDIT_MS, 0, 1);
          pad.classList.toggle('is-drum-holding', pct > 0.02);
          pad.classList.remove('is-holding', 'is-cleared');
          pad.style.setProperty('--hold-pct', Math.round(pct * 100) + '%');
        } else {
          pad.classList.remove('is-holding', 'is-drum-holding', 'is-cleared');
          pad.style.setProperty('--hold-pct', '0%');
        }
      }
    }
  }

  function syncSurfaceUI() {
    syncControllerSwitcherUI();
    syncConnectionBadgeUI();
    const ctrl = CONTROLLERS[st.selectedController] || CONTROLLERS.push3;
    if (ctrl.layout === 'external_midi') {
      syncExternalBoxUI();
      syncExternalLearnPanelUI();
    } else {
      syncModeButtonsUI();
      syncPedalboardSubbarUI();
      syncTouchStripUI();
      syncEncoderUI();
      syncPhysicalButtonLeds();
      syncInstrumentDeckUI();
      syncQuickLooperUI();
      syncExternalLearnPanelUI();
      renderPadMatrix();
      renderCanvasNow();
    }
  }

  /* ── Build Top Hardware Bar (Shared across Push 3, Push 2 & External Knob Box) ── */
  function buildTopBar(ctrl) {
    ui.ctrlBtns = {};
    const switcher = el('div', { className: 'cc-ctrl-switcher', role: 'group', 'aria-label': 'Controller Surface Selector' });
    const regKeys = Object.keys(CONTROLLERS);
    for (let i = 0; i < regKeys.length; i++) {
      const id = regKeys[i];
      const spec = CONTROLLERS[id];
      const b = el('button', {
        type: 'button',
        className: 'cc-switch-pill' + (id === st.selectedController ? ' is-active' : ''),
        'data-controller-id': id,
        'aria-pressed': String(id === st.selectedController),
        text: spec.name,
        onclick: () => selectController(id),
      });
      ui.ctrlBtns[id] = b;
      switcher.appendChild(b);
    }

    ui.hwBadge = el('span', { className: 'cc-hw-badge', text: '○ Virtual Preview' });

    // Prominent Push 3 / Push 2 Layout ▾ Dropdown Selector in Top Hardware Bar
    teardownLayoutMenu();
    let layoutBtnEl = null;
    if (ctrl.layout === 'push') {
      const curLy = PUSH_LAYOUT_BY_ID[st.layout] || PUSH_LAYOUTS[0];
      layoutBtnEl = el('button', {
        type: 'button',
        className: 'cc-btn cc-layout-btn',
        'data-cc-layout-btn': 'true',
        'aria-haspopup': 'menu',
        'aria-expanded': 'false',
        text: 'Layout: ' + curLy.short + ' ▾',
        title: 'Switch Push 3 / Push 2 64-Pad Performance Layout (10 Layouts)',
        onclick: (e) => {
          if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
          toggleLayoutMenu();
        },
      });
      ui.layoutBtn = layoutBtnEl;
      ui.layoutPop = el('div', {
        id: 'pushLayoutMenuPop',
        className: 'cc-menu-pop cc-layout-pop',
        role: 'menu',
        'aria-label': 'Push 3 Pad Layout Selector',
        hidden: true,
      });
      if (typeof document !== 'undefined' && document.body) {
        document.body.appendChild(ui.layoutPop);
      }
      ui.layoutDocPointer = (e) => {
        if (!ui.layoutMenuOpen) return;
        const t = e && e.target;
        if (ui.layoutPop && typeof ui.layoutPop.contains === 'function' && ui.layoutPop.contains(t)) return;
        if (ui.layoutBtn && (t === ui.layoutBtn || (typeof ui.layoutBtn.contains === 'function' && ui.layoutBtn.contains(t)))) return;
        closeLayoutMenu();
      };
      ui.layoutDocKey = (e) => {
        if (ui.layoutMenuOpen && e && e.key === 'Escape' && !e.shiftKey) {
          if (typeof e.preventDefault === 'function') e.preventDefault();
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
          closeLayoutMenu();
        }
      };
      if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
        document.addEventListener('pointerdown', ui.layoutDocPointer);
        document.addEventListener('keydown', ui.layoutDocKey);
      }
    }

    const leftGroup = el('div', { className: 'cc-top-left' },
      el('span', { className: 'cc-brand-tag', text: 'SURFACE' }),
      switcher,
      layoutBtnEl,
      ui.hwBadge
    );

    ui.autoBtn = el('button', {
      type: 'button',
      className: 'cc-btn' + (st.autoSwitch ? ' is-active' : ''),
      'aria-pressed': String(!!st.autoSwitch),
      text: 'Auto-Mode',
      title: 'Automatically switch controller mode when changing HypnoMix Studio views',
      onclick: () => {
        st.autoSwitch = !st.autoSwitch;
        if (ui.autoBtn) {
          ui.autoBtn.classList.toggle('is-active', st.autoSwitch);
          ui.autoBtn.setAttribute('aria-pressed', String(st.autoSwitch));
        }
        apiPost('/api/daw/push/mode', { auto_switch: st.autoSwitch });
      },
    });

    ui.scanBtn = el('button', {
      type: 'button',
      className: 'cc-btn',
      text: 'Scan USB',
      title: 'Scan USB display & CoreMIDI / Web MIDI ports',
      onclick: () => scanUsb(),
    });

    const exitBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-btn-exit',
      text: 'Exit Surface',
      title: 'Return to Arrange view',
      onclick: () => {
        if (typeof HX.setView === 'function') HX.setView('arrange');
      },
    });

    const rightGroup = el('div', { className: 'cc-top-right' },
      ctrl.layout === 'push' ? ui.autoBtn : null,
      el('button', {
        type: 'button',
        className: 'cc-btn cc-panic-btn',
        text: 'PANIC',
        title: 'MIDI Panic — All Notes Off (Shift+Esc)',
        style: 'background:rgba(255,65,85,0.2);border-color:rgba(255,85,105,0.65);color:#ffd5da;font-weight:700;',
        onclick: () => { if (HX.midiPanic) HX.midiPanic(); else if (HX.mpeSynth && HX.mpeSynth.panic) HX.mpeSynth.panic(); },
      }),
      ui.scanBtn,
      exitBtn
    );

    const row1 = el('div', { className: 'cc-top-row' }, leftGroup, rightGroup);

    if (ctrl.layout !== 'push') {
      return el('header', { className: 'cc-topbar' }, row1);
    }

    // 11 Mode Pills row for Push 3 & Push 2
    const modes = getModes();
    ui.modeBtns = {};
    const modeStrip = el('div', { className: 'cc-mode-strip', role: 'tablist', 'aria-label': 'Push 3 Performance Modes' });
    for (let i = 0; i < modes.length; i++) {
      const m = modes[i];
      const mb = el('button', {
        type: 'button',
        className: 'cc-mode-pill' + (m.id === st.mode ? ' is-active' : ''),
        'data-push-mode': m.id,
        'aria-pressed': String(m.id === st.mode),
        text: m.id === 'visualizer' ? (m.icon + ' ' + m.label) : m.label,
        onclick: () => setMode(m.id),
      });
      ui.modeBtns[m.id] = mb;
      modeStrip.appendChild(mb);
    }

    return el('header', { className: 'cc-topbar' }, row1, modeStrip);
  }

  /* ── Build Push 3 / Push 2 Center-Top Hero Deck ── */
  function buildHeroDeck(ctrl) {
    // Pedalboard Subbar
    ui.pbViewBtns = {};
    const viewSpecs = [
      { id: 'single',  label: 'Single' },
      { id: 'board',   label: 'Board View' },
      { id: 'closeup', label: 'Close-Up' },
    ];
    const pbBtns = [];
    for (let i = 0; i < viewSpecs.length; i++) {
      const vs = viewSpecs[i];
      const b = el('button', {
        type: 'button',
        className: 'cc-btn' + (st.pedalboardView === vs.id ? ' is-active' : ''),
        'aria-pressed': String(st.pedalboardView === vs.id),
        text: vs.label,
        onclick: () => setPedalboardView(vs.id),
      });
      ui.pbViewBtns[vs.id] = b;
      pbBtns.push(b);
    }

    ui.pbOptionsBtn = el('button', {
      type: 'button',
      className: 'cc-btn' + (st.optionsOpen ? ' is-active' : ''),
      'aria-pressed': String(!!st.optionsOpen),
      text: 'Options',
      onclick: () => dispatchLocalHardwareButton('setup'),
    });

    ui.pbParallelBtn = el('button', {
      type: 'button',
      className: 'cc-btn' + (st.parallelSplit ? ' is-active' : ''),
      'aria-pressed': String(!!st.parallelSplit),
      text: 'Parallel Split',
      onclick: () => toggleParallelSplit(),
    });

    const moveL = el('button', {
      type: 'button',
      className: 'cc-btn',
      text: '◀ Move FX',
      onclick: () => reorderActiveDevice(-1),
    });
    const moveR = el('button', {
      type: 'button',
      className: 'cc-btn',
      text: 'Move FX ▶',
      onclick: () => reorderActiveDevice(1),
    });

    ui.looperHint = el('span', {
      className: 'cc-looper-hint',
      hidden: st.mode !== 'looper',
      text: 'Arm → hit any Drum or Synth pad to start loop · Row 8 taps Rec/Play/Overdub',
    });

    ui.looperArmBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-looper-rec-btn',
      'aria-pressed': 'false',
      title: 'Arm loop slot so recording starts cleanly on your first Drum or Synth pad hit (without starting Arrangement playback)',
      text: '● Arm Loop (1st Hit)',
      onclick: () => dispatchLocalHardwareButton('record'),
    });

    ui.looperArrRecBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-looper-arr-btn',
      'aria-pressed': 'false',
      title: 'Record your entire live Looper performance stereo output straight into Arrangement View as an audio clip',
      text: '● Rec → Arrange',
      onclick: () => {
        if (HX.looperAudio && typeof HX.looperAudio.toggleArrangeRecord === 'function') {
          Promise.resolve(HX.looperAudio.toggleArrangeRecord()).finally(() => {
            syncQuickLooperUI();
            syncPhysicalButtonLeds();
            renderPadMatrix();
            renderCanvasNow();
          });
        }
      },
    });

    ui.looperLayoutBtns = {};
    const looperLayoutSpecs = [
      { id: 'looper_drums', label: 'Drums + Loop' },
      { id: 'looper_synth', label: 'Synth + Loop' },
      { id: 'looper_pure',  label: '8-Slot Pure' },
    ];
    const looperLayoutGroup = el('div', { className: 'cc-looper-layout-pills', role: 'group', 'aria-label': 'Looper Pad Layout' });
    for (let i = 0; i < looperLayoutSpecs.length; i++) {
      const ls = looperLayoutSpecs[i];
      const lb = el('button', {
        type: 'button',
        className: 'cc-btn' + (st.layout === ls.id ? ' is-active' : ''),
        'aria-pressed': String(st.layout === ls.id),
        text: ls.label,
        onclick: () => setPushLayout(ls.id),
      });
      ui.looperLayoutBtns[ls.id] = lb;
      looperLayoutGroup.appendChild(lb);
    }

    // Quick Drum Kit & Synth Patch preset selectors right inside the top Looper Action Bar
    ui.looperKitSelect = el('select', {
      className: 'cc-select cc-looper-preset-sel',
      'aria-label': 'Drum Kit Preset',
      title: 'Switch 24-Pad MPE Drum Kit Preset',
      hidden: st.layout !== 'looper_drums',
      onchange: (e) => selectDrumKit(e.target.value),
    });
    for (let i = 0; i < MPE_DRUM_KITS.length; i++) {
      const k = MPE_DRUM_KITS[i];
      const opt = el('option', { value: k.id, text: 'Drum Kit: ' + k.label });
      if (k.id === st.drumKit) opt.selected = true;
      ui.looperKitSelect.appendChild(opt);
    }

    ui.looperSynthSelect = el('select', {
      className: 'cc-select cc-looper-preset-sel',
      'aria-label': 'MPE Synth Patch Preset',
      title: 'Switch MPE Synth Patch Preset',
      hidden: st.layout !== 'looper_synth',
      onchange: (e) => selectMpeSynthPatch(e.target.value),
    });
    const quickPatches = getMpeSynthPatches();
    for (let i = 0; i < quickPatches.length; i++) {
      const sp = quickPatches[i];
      const opt = el('option', { value: sp.id, text: 'Synth: ' + sp.name + ' (' + sp.category + ')' });
      if (sp.id === st.mpeSynthPatch) opt.selected = true;
      ui.looperSynthSelect.appendChild(opt);
    }

    ui.looperTimingToggleBtn = el('button', {
      type: 'button',
      className: 'cc-btn',
      'aria-pressed': 'false',
      title: 'Toggle Grid (fixed bars at session BPM) vs Freeform (1st loop length sets the groove — tap Rec, Play, or L1 to loop immediately)',
      text: 'Grid 4B',
      onclick: () => {
        const cur = (HX.looperAudio && HX.looperAudio.getState) ? HX.looperAudio.getState().timingMode : 'grid';
        const next = cur === 'freeform' ? 'grid' : 'freeform';
        if (HX.looperAudio && typeof HX.looperAudio.setTimingMode === 'function') {
          HX.looperAudio.setTimingMode(next);
        }
        apiPost('/api/daw/push/looper', { action: 'timing_mode', timing_mode: next });
        syncQuickLooperUI();
        renderPadMatrix();
        renderCanvasNow();
      },
    });

    ui.looperPageLeftBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-looper-page-btn',
      title: 'Page Left (Push 3 Page Left CC 62) — slide visible 8 loop tracks left',
      text: '◀',
      disabled: true,
      onclick: () => pageLooperTracks(-1),
    });

    ui.looperPagePill = el('span', {
      className: 'cc-looper-page-pill',
      text: 'L1–L8',
    });

    ui.looperPageRightBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-looper-page-btn',
      title: 'Page Right (Push 3 Page Right CC 63) — reveal one more live audio-input track at a time (up to 32)',
      text: '▶ +Track',
      onclick: () => pageLooperTracks(1),
    });

    const looperPageGroup = el('div', { className: 'cc-looper-page-group', role: 'group', 'aria-label': 'Looper Track Window' },
      ui.looperPageLeftBtn,
      ui.looperPagePill,
      ui.looperPageRightBtn
    );

    const looperUndoBtn = el('button', {
      type: 'button',
      className: 'cc-btn',
      title: 'Undo last loop overdub, deletion, or Clear All (also Push 3 Undo button)',
      text: '↶ Undo',
      onclick: () => {
        if (HX.looperAudio && typeof HX.looperAudio.undo === 'function') {
          const ok = HX.looperAudio.undo();
          if (ok && typeof HX.toast === 'function') HX.toast('Restored previous loop state', 1400);
          syncQuickLooperUI();
          renderPadMatrix();
          renderCanvasNow();
        }
        apiPost('/api/daw/push/looper', { action: 'undo' });
      },
    });

    ui.looperTrackFxBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-looper-fx-btn',
      'data-looper-fx-btn': 'track',
      'aria-pressed': 'false',
      title: 'Per-Track Smart FX Chain — Smart EQ, Smart Comp, Drive, Filter, Width, Delay, Reverb & Pump (Push 3: Add Device CC 52)',
      text: '✦ Track FX',
      onclick: () => setLooperFxModeUI('track', true),
    });

    ui.looperMasterFxBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-looper-master-fx-btn',
      'data-looper-fx-btn': 'master',
      'aria-pressed': 'false',
      title: 'Master Session DJ FX — Filter, Reverb Wash, Dub Delay, Pump, Trance Gate, Drive, Lo-Fi & Width across all loops (Push 3: Master CC 28)',
      text: '◆ Master DJ FX',
      onclick: () => setLooperFxModeUI('master', true),
    });

    ui.looperLcdToggleBtn = el('button', {
      type: 'button',
      className: 'cc-btn' + (st.showLooperLcd ? ' is-active' : ''),
      'data-looper-lcd-toggle': 'true',
      'aria-pressed': String(!!st.showLooperLcd),
      title: 'Toggle on-screen Push LCD preview (physical hardware screen always stays live)',
      text: st.showLooperLcd ? 'Hide LCD' : 'Show LCD',
      onclick: () => toggleLooperLcd(),
    });

    ui.looperTourBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-looper-tour-btn',
      'data-looper-tour-trigger': 'true',
      title: 'Start a guided Looper Mode tour tailored to your controller',
      text: '? Tour',
      onclick: () => startLooperTour(),
    });

    ui.looperBar = el('div', { className: 'cc-looper-bar' },
      ui.looperArmBtn,
      ui.looperArrRecBtn,
      ui.looperTimingToggleBtn,
      looperUndoBtn,
      ui.looperTrackFxBtn,
      ui.looperMasterFxBtn,
      looperPageGroup,
      looperLayoutGroup,
      ui.looperKitSelect,
      ui.looperSynthSelect,
      ui.looperLcdToggleBtn,
      ui.looperTourBtn
    );

    ui.looperFxPanel = el('section', {
      className: 'cc-looper-fx-panel',
      'aria-label': 'Looper Smart FX & Master Session DJ FX',
      hidden: true,
    });

    ui.looperTopBar = el('div', { className: 'cc-looper-top-bar', hidden: st.mode !== 'looper' },
      ui.looperBar,
      ui.looperHint
    );

    const hwModelStamp = el('span', {
      className: 'cc-deck-stamp',
      text: ctrl.id === 'push2' ? 'PUSH 2 · 960×160 USB LCD' : 'PUSH 3 · 960×160 LIVE LCD',
    });

    ui.pbGroup = el('div', { className: 'cc-pb-group' },
      pbBtns, ui.pbOptionsBtn, ui.pbParallelBtn, moveL, moveR
    );

    ui.pbSubbar = el('div', { className: 'cc-pb-subbar', hidden: st.mode === 'looper' },
      ui.pbGroup,
      hwModelStamp
    );

    // Left Vertical Touch Strip Ribbon
    ui.stripLbl = el('span', { className: 'cc-strip-lbl', text: 'FILTER' });
    ui.stripFill = el('div', { className: 'cc-strip-fill' });
    ui.stripVal = el('span', { className: 'cc-strip-val', text: '0%' });

    const stripTrack = el('div', {
      className: 'cc-strip-track',
      role: 'slider',
      tabindex: '0',
      'aria-label': ctrl.name + ' Touch Strip Ribbon',
      title: 'Drag vertically to control Touch Strip (Filter / Crossfader / Morph Z / Tape Speed / Rainbow Hue)',
    },
      el('div', { className: 'cc-strip-center-tick', 'aria-hidden': 'true' }),
      ui.stripFill
    );

    stripTrack.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      const applyEv = (ev, touched) => {
        const r = stripTrack.getBoundingClientRect ? stripTrack.getBoundingClientRect() : { top: 0, height: 140 };
        const u = clamp(1 - (ev.clientY - r.top) / Math.max(1, r.height), 0, 1);
        const cfg = TOUCH_STRIP_ROLES[st.mode] || TOUCH_STRIP_ROLES.pedalboard;
        setTouchStrip(cfg.bipolar ? (u * 2 - 1) : u, touched);
      };
      applyEv(e, true);
      const onMove = (me) => applyEv(me, true);
      const onUp = (ue) => {
        if (typeof root.removeEventListener === 'function') {
          root.removeEventListener('pointermove', onMove);
          root.removeEventListener('pointerup', onUp);
        }
        applyEv(ue, false);
      };
      if (typeof root.addEventListener === 'function') {
        root.addEventListener('pointermove', onMove);
        root.addEventListener('pointerup', onUp);
      }
    });

    const stripCol = el('div', { className: 'cc-strip-col' }, ui.stripLbl, stripTrack, ui.stripVal);

    // 8 Touch-Sensitive Encoders aligned 1:1 above the 960x160 LCD
    const encStrip = el('div', { className: 'cc-encoders', 'aria-label': '8 Touch-Sensitive Capacitive Encoders' });
    ui.encEls = [];
    for (let i = 0; i < 8; i++) {
      const cap = el('div', { className: 'cc-enc-cap' },
        el('span', { className: 'cc-enc-notch', 'aria-hidden': 'true' }),
        el('span', { className: 'cc-enc-idx', text: String(i + 1) })
      );
      const enc = el('button', {
        type: 'button',
        className: 'cc-enc',
        'data-enc': String(i),
        title: 'Encoder ' + (i + 1) + ': hover/hold for capacitive touch halo, drag vertically or scroll to adjust (Shift = fine)',
      }, cap);

      enc.addEventListener('pointerenter', () => touchEncoder(i, true));
      enc.addEventListener('pointerleave', () => touchEncoder(i, false));
      enc.addEventListener('wheel', (e) => {
        e.preventDefault();
        turnEncoder(i, e.deltaY < 0 ? 0.015 : -0.015);
      }, { passive: false });
      enc.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        touchEncoder(i, true);
        let lastY = e.clientY;
        let movedPx = 0;
        const onMove = (me) => {
          const dy = lastY - me.clientY;
          lastY = me.clientY;
          movedPx += Math.abs(dy);
          if (Math.abs(dy) > 0) {
            turnEncoder(i, dy * (me.shiftKey ? 0.001 : 0.0032));
          }
        };
        const onUp = () => {
          if (typeof root.removeEventListener === 'function') {
            root.removeEventListener('pointermove', onMove);
            root.removeEventListener('pointerup', onUp);
          }
          touchEncoder(i, false);
          if (movedPx < 4 && st.mode === 'dj' && HX.push3 && typeof HX.push3.setDjDetail === 'function') {
            const p3st = HX.push3.getState ? HX.push3.getState() : {};
            HX.push3.setDjDetail(p3st.djDetailIdx === i ? -1 : i);
            renderCanvasNow();
          }
        };
        if (typeof root.addEventListener === 'function') {
          root.addEventListener('pointermove', onMove);
          root.addEventListener('pointerup', onUp);
        }
      });

      ui.encEls.push(enc);
      encStrip.appendChild(enc);
    }

    // 960x160 Live LCD Canvas with click/drag hit-testing & capacitive hover highlight
    ui.canvasEl = el('canvas', {
      className: 'cc-lcd-canvas',
      width: '960',
      height: '160',
      role: 'img',
      'aria-label': ctrl.name + ' 960×160 Live LCD Display',
    });

    let hoveredEnc = -1;
    let draggingCanvasEnc = -1;

    const canvasCoords = (ev) => {
      const rect = ui.canvasEl.getBoundingClientRect ? ui.canvasEl.getBoundingClientRect() : { left: 0, top: 0, width: 960, height: 160 };
      return {
        x: ((ev.clientX - rect.left) / Math.max(1, rect.width)) * 960,
        y: ((ev.clientY - rect.top) / Math.max(1, rect.height)) * 160,
      };
    };

    ui.canvasEl.addEventListener('pointermove', (e) => {
      if (draggingCanvasEnc >= 0) return;
      if (!HX.pushPedalboard || typeof HX.pushPedalboard.hitTest !== 'function') return;
      const pt = canvasCoords(e);
      const p3State = HX.push3 && typeof HX.push3.getState === 'function' ? HX.push3.getState() : {};
      const hit = HX.pushPedalboard.hitTest(pt.x, pt.y, {
        mode: st.mode,
        pedalboard: { view: st.pedalboardView, options_open: st.optionsOpen },
        dj_detail_idx: p3State.djDetailIdx != null ? p3State.djDetailIdx : -1,
      });
      const nextEnc = (hit && hit.kind === 'encoder') ? clamp(hit.index, 0, 7) : -1;
      if (nextEnc !== hoveredEnc) {
        if (hoveredEnc >= 0) touchEncoder(hoveredEnc, false);
        hoveredEnc = nextEnc;
        if (hoveredEnc >= 0) touchEncoder(hoveredEnc, true);
      }
    });

    ui.canvasEl.addEventListener('pointerleave', () => {
      if (hoveredEnc >= 0 && draggingCanvasEnc < 0) {
        touchEncoder(hoveredEnc, false);
        hoveredEnc = -1;
      }
    });

    ui.canvasEl.addEventListener('click', (e) => {
      const pt = canvasCoords(e);
      if (st.mode === 'visualizer') {
        const col = clamp(Math.floor(pt.x / 120), 0, 7);
        const row = clamp(7 - Math.floor((pt.y / 160) * 8), 0, 7);
        if (HX.push3 && typeof HX.push3.spawnVisualizerRipple === 'function') {
          HX.push3.spawnVisualizerRipple(row, col);
        }
        renderCanvasNow();
        return;
      }
      if (!HX.pushPedalboard || typeof HX.pushPedalboard.hitTest !== 'function') return;
      const p3State = HX.push3 && typeof HX.push3.getState === 'function' ? HX.push3.getState() : {};
      const hit = HX.pushPedalboard.hitTest(pt.x, pt.y, {
        mode: st.mode,
        pedalboard: { view: st.pedalboardView, options_open: st.optionsOpen },
        dj_detail_idx: p3State.djDetailIdx != null ? p3State.djDetailIdx : -1,
        synth: p3State.synth || null,
        looper: p3State.looper || null,
      });
      if (!hit) return;

      if (hit.kind === 'looper_fx_bypass') {
        if (HX.push3 && typeof HX.push3.toggleLooperFxBypass === 'function') HX.push3.toggleLooperFxBypass();
        renderLooperFxPanel();
      } else if (hit.kind === 'looper_fx_reset') {
        if (HX.push3 && typeof HX.push3.resetLooperFx === 'function') HX.push3.resetLooperFx();
        renderLooperFxPanel();
      } else if (hit.kind === 'looper_fx_switch' && hit.fx_mode) {
        setLooperFxModeUI(hit.fx_mode, false);
      } else if (hit.kind === 'looper_fx_drop') {
        if (HX.push3 && typeof HX.push3.resetLooperFx === 'function') HX.push3.resetLooperFx('master', { dropOnly: true });
        renderLooperFxPanel();
      } else if (hit.kind === 'looper_fx_close') {
        setLooperFxModeUI('none', false);
      } else if (hit.kind === 'scale_close') {
        if (HX.push3 && typeof HX.push3.setScaleMenuOpen === 'function') HX.push3.setScaleMenuOpen(false);
      } else if (hit.kind === 'scale_root' && hit.root) {
        st.mpeScale.root = hit.root;
        syncScaleToEngines();
      } else if (hit.kind === 'scale_select' && hit.scale) {
        st.mpeScale.scale = normalizeScaleDisplayName(hit.scale);
        syncScaleToEngines();
      } else if (hit.kind === 'scale_in_key_toggle') {
        st.mpeScale.inKey = !st.mpeScale.inKey;
        syncScaleToEngines();
      } else if (hit.kind === 'scale_next') {
        const order = ['Minor', 'Major', 'Dorian', 'Phrygian', 'Lydian', 'Mixolydian', 'Harmonic Minor', 'Pentatonic', 'Pentatonic Major', 'Blues', 'Hirajoshi', 'Chromatic'];
        const ci = order.indexOf(st.mpeScale.scale);
        st.mpeScale.scale = order[((ci >= 0 ? ci : 0) + 1) % order.length];
        syncScaleToEngines();
      } else if (hit.kind === 'dj_pedal_open') {
        if (HX.push3 && typeof HX.push3.setDjDetail === 'function') HX.push3.setDjDetail(hit.index);
      } else if (hit.kind === 'dj_pedal_back') {
        if (HX.push3 && typeof HX.push3.setDjDetail === 'function') HX.push3.setDjDetail(-1);
      } else if (hit.kind === 'dj_pedal_toggle') {
        if (HX.push3 && typeof HX.push3.toggleDjPedal === 'function') HX.push3.toggleDjPedal(hit.index);
      } else if (hit.kind === 'dj_pedal_reset') {
        if (HX.push3 && typeof HX.push3.resetDjPedal === 'function') HX.push3.resetDjPedal(hit.index);
      } else if (hit.kind === 'bypass') {
        if (HX.push3 && typeof HX.push3.toggleSelectedDeviceBypass === 'function') HX.push3.toggleSelectedDeviceBypass();
      } else if (hit.kind === 'board_bypass') {
        if (HX.push3 && typeof HX.push3.toggleSelectedDeviceBypass === 'function') HX.push3.toggleSelectedDeviceBypass(hit.index);
      } else if (hit.kind === 'board_select' || hit.kind === 'device_tab') {
        apiPost('/api/daw/push/mode', { selected_device_idx: hit.index });
        if (hit.kind === 'board_select') setPedalboardView(hit.view || 'single');
      } else if (hit.kind === 'options_toggle' || hit.kind === 'options_close') {
        dispatchLocalHardwareButton('setup');
      } else if (hit.kind === 'closeup_toggle') {
        setPedalboardView(st.pedalboardView === 'closeup' ? 'single' : 'closeup');
      } else if (hit.kind === 'view_change' && hit.view) {
        setPedalboardView(hit.view);
      } else if (hit.kind === 'review_ab') {
        const curAb = (HX.push3 && typeof HX.push3.getState === 'function' && HX.push3.getState().review)
          ? !!HX.push3.getState().review.ab_bypass
          : !!st.reviewAbBypass;
        st.reviewAbBypass = !curAb;
        apiPost('/api/daw/push/review', { ab_bypass: st.reviewAbBypass });
      } else if (hit.kind === 'review_approve') {
        apiPost('/api/daw/push/review', { decision: 'approved' });
      } else if (hit.kind === 'review_decline') {
        apiPost('/api/daw/push/review', { decision: 'declined' });
      }
      renderCanvasNow();
    });

    ui.canvasEl.addEventListener('pointerdown', (e) => {
      if (!HX.pushPedalboard || typeof HX.pushPedalboard.hitTest !== 'function') return;
      const pt = canvasCoords(e);
      const p3State = HX.push3 && typeof HX.push3.getState === 'function' ? HX.push3.getState() : {};
      const hit = HX.pushPedalboard.hitTest(pt.x, pt.y, {
        mode: st.mode,
        pedalboard: { view: st.pedalboardView, options_open: st.optionsOpen },
        dj_detail_idx: p3State.djDetailIdx != null ? p3State.djDetailIdx : -1,
        synth: p3State.synth || null,
        looper: p3State.looper || null,
      });
      if (!hit) return;

      if (st.mode === 'looper' && hit.kind === 'looper_slot') {
        e.preventDefault();
        const slotIdx = clamp(hit.slot, 0, 7);
        handlePadPress(7, slotIdx, true);
        const onUp = () => {
          if (typeof root.removeEventListener === 'function') {
            root.removeEventListener('pointerup', onUp);
            root.removeEventListener('pointercancel', onUp);
          }
          handlePadPress(7, slotIdx, false);
        };
        if (typeof root.addEventListener === 'function') {
          root.addEventListener('pointerup', onUp);
          root.addEventListener('pointercancel', onUp);
        }
        return;
      }

      if (st.mode === 'morph' && hit.kind === 'morph_xy') {
        e.preventDefault();
        const pushMorph = (ev, active) => {
          const p2 = canvasCoords(ev);
          const h2 = HX.pushPedalboard.hitTest(p2.x, p2.y, { mode: 'morph' });
          if (!h2 || h2.kind !== 'morph_xy') return;
          apiPost('/api/daw/push/morph', { x: h2.x, y: h2.y, z: active ? 0.88 : 0, active: !!active });
          if (HX.djState) {
            HX.djState.filter_pos = Math.round((h2.x * 2 - 1) * 100) / 100;
            HX.djState.washout = Math.round(h2.y * 100) / 100;
            if (typeof HX.renderDj === 'function') HX.renderDj();
          }
          renderCanvasNow();
        };
        pushMorph(e, true);
        const onMove = (me) => pushMorph(me, true);
        const onUp = (ue) => {
          if (typeof root.removeEventListener === 'function') {
            root.removeEventListener('pointermove', onMove);
            root.removeEventListener('pointerup', onUp);
          }
          pushMorph(ue, false);
        };
        if (typeof root.addEventListener === 'function') {
          root.addEventListener('pointermove', onMove);
          root.addEventListener('pointerup', onUp);
        }
        return;
      }

      if (hit.kind === 'encoder') {
        e.preventDefault();
        const encIdx = clamp(hit.index, 0, 7);
        draggingCanvasEnc = encIdx;
        touchEncoder(encIdx, true);
        let lastY = e.clientY;
        const onMove = (me) => {
          const dy = lastY - me.clientY;
          lastY = me.clientY;
          if (Math.abs(dy) > 0) turnEncoder(encIdx, dy * (me.shiftKey ? 0.0018 : 0.0055));
        };
        const onUp = () => {
          if (typeof root.removeEventListener === 'function') {
            root.removeEventListener('pointermove', onMove);
            root.removeEventListener('pointerup', onUp);
          }
          draggingCanvasEnc = -1;
          touchEncoder(encIdx, false);
        };
        if (typeof root.addEventListener === 'function') {
          root.addEventListener('pointermove', onMove);
          root.addEventListener('pointerup', onUp);
        }
      }
    });

    ui.encStrip = encStrip;
    const lcdCol = el('div', { className: 'cc-lcd-col' },
      encStrip,
      el('div', { className: 'cc-lcd-frame' }, ui.canvasEl)
    );
    ui.lcdCol = lcdCol;

    const stage = el('div', { className: 'cc-hero-stage' }, stripCol, lcdCol);
    ui.heroDeck = el('section', {
      className: 'cc-hero-deck' + (st.mode === 'looper' && !st.showLooperLcd ? ' cc-lcd-collapsed' : ''),
      'aria-label': 'Hardware LCD & Touch Encoders',
    }, ui.pbSubbar, stage);
    return ui.heroDeck;
  }

  /* ── Build 8x8 (64-Pad) Vivid RGB Backlit Matrix ── */
  function buildPadMatrixPanel(ctrl) {
    ui.padLegend = el('span', { className: 'cc-pad-legend', text: MODE_PAD_LEGENDS[st.mode] || MODE_PAD_LEGENDS.pedalboard });
    const header = el('div', { className: 'cc-panel-head' },
      el('span', { className: 'cc-panel-title', text: ctrl.id === 'push2' ? '64-PAD RGB MATRIX (PRESSURE)' : '64-PAD VIVID RGB MATRIX (MPE)' }),
      ui.padLegend
    );

    ui.looperPadGuide = el('div', { className: 'cc-looper-pad-guide', hidden: st.mode !== 'looper' },
      el('span', { className: 'cc-guide-pill cc-guide-loops', text: 'Row 8 · Loop Slots 1–8 (Tap Rec/Play · 2×Tap Stop · Hold Clear)' }),
      el('span', { className: 'cc-guide-pill cc-guide-src', text: 'Row 4 · Input Source' }),
      el('span', { className: 'cc-guide-pill cc-guide-play', text: 'Rows 1–3 · Hit Drums / Synth Pads (Starts Armed Loop)' })
    );

    const grid = el('div', { className: 'cc-pads-grid', role: 'group', 'aria-label': '8x8 RGB Pad Matrix' });
    ui.padEls = Array.from({ length: 8 }, () => new Array(8));

    // Rows 7 down to 0 (matching physical Push 3 / Push 2 hardware orientation)
    for (let r = 7; r >= 0; r--) {
      for (let c = 0; c < 8; c++) {
        const pad = el('button', {
          type: 'button',
          className: 'cc-pad',
          'data-row': String(r),
          'data-col': String(c),
          'aria-label': 'Pad Row ' + (r + 1) + ' Col ' + (c + 1),
        });
        pad.style.setProperty('--pad-rgb', '48,58,76');
        pad.style.setProperty('--hold-pct', '0%');

        pad.addEventListener('pointerdown', (e) => {
          e.preventDefault();
          pad.classList.add('is-pressed');

          // 1. Row 3 in looper_drums / looper_synth = 1-Tap Live Input & Instrument Switcher
          if (st.mode === 'looper' && r === 3 && (st.layout === 'looper_drums' || st.layout === 'looper_synth')) {
            const src = LIVE_SOURCES[c];
            if (src) selectLiveSource(src.id);
            return;
          }

          // 2. Rows 0..2 in looper_drums = 24-Pad MPE Drum Kit (Immediate hit + 450ms hold → LCD Drum Editor + MPE X/Y/Z drag)
          if (isDrumPadMatrixActive() && r <= 2) {
            const dPad = getDrumPadAt(r, c);
            if (dPad) {
              const rect = typeof pad.getBoundingClientRect === 'function'
                ? pad.getBoundingClientRect()
                : { left: 0, top: 0, width: 64, height: 64 };
              const startX = e.clientX != null ? e.clientX : (rect.left + rect.width * 0.5);
              const startY = e.clientY != null ? e.clientY : (rect.top + rect.height * 0.5);
              const initY = clamp(1 - (startY - rect.top) / Math.max(1, rect.height), 0, 1);

              // Ensure shared Looper AudioContext + drumBus are connected BEFORE first drum hit!
              if (HX.looperAudio && typeof HX.looperAudio.getAudioContext === 'function') {
                HX.looperAudio.getAudioContext();
              }
              // Start any armed loop slot on the very first drum pad hit (sample 0!)
              if (st.mode === 'looper' && HX.looperAudio && typeof HX.looperAudio.triggerArmedOnFirstHit === 'function') {
                HX.looperAudio.triggerArmedOnFirstHit('drums');
              }
              if (HX.captureMidi && typeof HX.captureMidi.recordNote === 'function') {
                HX.captureMidi.recordNote({ pitch: dPad.note != null ? dPad.note : (36 + r * 8 + c), vel: 112 });
              }

              // Fire drum hit immediately via MPE Drums engine (and capture bus / fallback)
              if (HX.mpeDrums && typeof HX.mpeDrums.trigger === 'function') {
                try {
                  HX.mpeDrums.trigger(dPad.id, { velocity: 0.9, pitchBend: 0, slideY: initY, pressureZ: 0.35 });
                } catch (_) {}
              } else if (HX.looperAudio && typeof HX.looperAudio.triggerDrum === 'function') {
                HX.looperAudio.triggerDrum(dPad.category === 'acc' ? 'hat' : dPad.category, 0.9);
              }

              // Start 450ms hold timer to open 960x160 LCD Drum Pad Sound Editor
              cancelDrumHoldTimer();
              st.drumHold.active = true;
              st.drumHold.padId = dPad.id;
              st.drumHold.row = r;
              st.drumHold.col = c;
              st.drumHold.startMs = Date.now();
              st.drumHold.triggered = false;
              st.drumHold.timer = setTimeout(() => {
                st.drumHold.timer = null;
                if (!st.drumHold.active || st.drumHold.row !== r || st.drumHold.col !== c) return;
                st.drumHold.triggered = true;
                st.drumHold.active = false;
                openDrumEditor(dPad.id, r, c);
              }, DRUM_HOLD_EDIT_MS);

              // Track continuous pointer drag for MPE X/Y/Z expression
              const onMove = (me) => {
                const dx = (me.clientX || startX) - startX;
                const dy = (me.clientY || startY) - startY;
                const x = clamp(dx / 56, -1, 1);
                const y = clamp(initY - dy / 56, 0, 1);
                const z = clamp(0.35 + Math.hypot(dx, dy) / 76, 0.35, 1);
                if (HX.mpeDrums && typeof HX.mpeDrums.modulate === 'function') {
                  try { HX.mpeDrums.modulate(dPad.id, { x, y, z, pitchBend: x, slideY: y, pressureZ: z }); } catch (_) {}
                }
              };
              const onUp = () => {
                if (typeof root.removeEventListener === 'function') {
                  root.removeEventListener('pointermove', onMove);
                  root.removeEventListener('pointerup', onUp);
                  root.removeEventListener('pointercancel', onUp);
                }
                pad.classList.remove('is-pressed');
                if (st.drumHold.row === r && st.drumHold.col === c) cancelDrumHoldTimer();
                if (HX.mpeDrums && typeof HX.mpeDrums.release === 'function') {
                  try { HX.mpeDrums.release(dPad.id); } catch (_) {}
                }
                st.activeMpeDrags.delete(r + ':' + c);
                renderPadMatrix();
              };
              st.activeMpeDrags.set(r + ':' + c, onUp);
              if (typeof root.addEventListener === 'function') {
                root.addEventListener('pointermove', onMove);
                root.addEventListener('pointerup', onUp);
                root.addEventListener('pointercancel', onUp);
              }
              renderPadMatrix();
              return;
            }
          }

          // 3. MPE Scale-Locked Synth Pads (looper_synth rows 0..2 OR mpe_synth / mpe rows 0..7)
          const synthRows = isSynthPadMatrixActive();
          if (synthRows > 0 && r < synthRows) {
            const sg = resolveSynthPadGrid(synthRows);
            const cell = sg && sg[r] && sg[r][c];
            if (cell) {
              const rect = typeof pad.getBoundingClientRect === 'function'
                ? pad.getBoundingClientRect()
                : { left: 0, top: 0, width: 64, height: 64 };
              const startX = e.clientX != null ? e.clientX : (rect.left + rect.width * 0.5);
              const startY = e.clientY != null ? e.clientY : (rect.top + rect.height * 0.5);
              const initY = clamp(1 - (startY - rect.top) / Math.max(1, rect.height), 0, 1);

              let voiceHandle = 'cc_pad_' + r + '_' + c;
              if (HX.mpeSynth && typeof HX.mpeSynth.noteOn === 'function') {
                try {
                  // Ensure shared Looper AudioContext + synthBus are connected BEFORE first synth note!
                  if (HX.looperAudio && typeof HX.looperAudio.getAudioContext === 'function') {
                    HX.looperAudio.getAudioContext();
                  }
                  // Start any armed loop slot on the very first synth pad hit (sample 0!)
                  if (st.mode === 'looper' && HX.looperAudio && typeof HX.looperAudio.triggerArmedOnFirstHit === 'function') {
                    HX.looperAudio.triggerArmedOnFirstHit('synth');
                  }
                  if (HX.captureMidi && typeof HX.captureMidi.recordNoteOn === 'function' && cell.note != null) {
                    HX.captureMidi.recordNoteOn(cell.note, 110, { key: 'cc:' + r + ':' + c });
                  }
                  const mpeOpts = { x: 0, y: initY, z: 0.4, pitchBend: 0, slideY: initY, pressureZ: 0.4, row: r, col: c, routeToLooper: st.mode === 'looper' };
                  // HX.mpeSynth.noteOn(voiceId, midiNote, velocity, mpe) vs 2-arg mock(note, opts)
                  if (HX.mpeSynth.noteOn.length >= 3) {
                    const res = HX.mpeSynth.noteOn(voiceHandle, cell.note, 0.86, mpeOpts);
                    if (res && res.voiceId != null) voiceHandle = res.voiceId;
                  } else {
                    const res = HX.mpeSynth.noteOn(cell.note, Object.assign({ velocity: 0.86 }, mpeOpts));
                    if (res != null && (typeof res === 'string' || typeof res === 'number')) voiceHandle = res;
                    else if (res && res.id != null) voiceHandle = res.id;
                    else voiceHandle = cell.note;
                  }
                } catch (_) {}
              } else if (HX.looperAudio && typeof HX.looperAudio.playTestNote === 'function') {
                HX.looperAudio.playTestNote(cell.note);
              }

              const onMove = (me) => {
                const dx = (me.clientX || startX) - startX;
                const dy = (me.clientY || startY) - startY;
                const x = clamp(dx / 56, -1, 1);
                const y = clamp(initY - dy / 56, 0, 1);
                const z = clamp(0.4 + Math.hypot(dx, dy) / 76, 0.4, 1);
                if (HX.mpeSynth && typeof HX.mpeSynth.modulate === 'function') {
                  try {
                    HX.mpeSynth.modulate(voiceHandle, { x, y, z, pitchBend: x, slideY: y, pressureZ: z, note: cell.note });
                  } catch (_) {}
                }
              };
              const onUp = () => {
                if (typeof root.removeEventListener === 'function') {
                  root.removeEventListener('pointermove', onMove);
                  root.removeEventListener('pointerup', onUp);
                  root.removeEventListener('pointercancel', onUp);
                }
                pad.classList.remove('is-pressed');
                if (HX.captureMidi && typeof HX.captureMidi.recordNoteOff === 'function' && cell.note != null) {
                  HX.captureMidi.recordNoteOff(cell.note, { key: 'cc:' + r + ':' + c });
                }
                if (HX.mpeSynth && typeof HX.mpeSynth.noteOff === 'function') {
                  try { HX.mpeSynth.noteOff(voiceHandle); } catch (_) {}
                }
                st.activeMpeDrags.delete(r + ':' + c);
              };
              st.activeMpeDrags.set(r + ':' + c, onUp);
              if (typeof root.addEventListener === 'function') {
                root.addEventListener('pointermove', onMove);
                root.addEventListener('pointerup', onUp);
                root.addEventListener('pointercancel', onUp);
              }
              return;
            }
          }

          // 4. Default Push 3 / Looper / DJ / Pedalboard pad interaction
          handlePadPress(r, c, true);
        });
        const release = () => {
          const mpeCleanup = st.activeMpeDrags.get(r + ':' + c);
          if (mpeCleanup) {
            mpeCleanup();
            return;
          }
          if (pad.classList.contains('is-pressed')) {
            pad.classList.remove('is-pressed');
            if (!(st.mode === 'looper' && r === 3 && (st.layout === 'looper_drums' || st.layout === 'looper_synth'))) {
              handlePadPress(r, c, false);
            }
          }
        };
        pad.addEventListener('pointerup', release);
        pad.addEventListener('pointerleave', () => {
          // Only auto-release non-MPE pads on pointerleave so MPE X/Y drags smoothly extend past pad edges!
          if (!st.activeMpeDrags.has(r + ':' + c)) release();
        });
        pad.addEventListener('pointercancel', release);

        ui.padEls[r][c] = pad;
        grid.appendChild(pad);
      }
    }

    return el('section', { className: 'cc-panel cc-pads-panel' }, header, ui.looperPadGuide, grid);
  }

  /* ── Build Right (~34%) Push Hardware Controls & Settings Deck ── */
  function buildControlsDeck(ctrl) {
    const cards = [];

    // Push 2 Pressure & Compatibility Note card when in Push 2 mode
    if (ctrl.id === 'push2') {
      ui.push2CurveBtns = {};
      const curves = ['soft', 'medium', 'firm'];
      const curveRow = el('div', { className: 'cc-pill-row' },
        el('span', { className: 'cc-sub-lbl', text: 'Pressure Curve' })
      );
      for (let i = 0; i < curves.length; i++) {
        const cv = curves[i];
        const b = el('button', {
          type: 'button',
          className: 'cc-btn' + (st.push2Curve === cv ? ' is-active' : ''),
          'aria-pressed': String(st.push2Curve === cv),
          text: cv.charAt(0).toUpperCase() + cv.slice(1),
          onclick: () => {
            st.push2Curve = cv;
            writeLS(LS_PUSH2_CURVE, cv);
            for (const k in ui.push2CurveBtns) {
              ui.push2CurveBtns[k].classList.toggle('is-active', k === cv);
              ui.push2CurveBtns[k].setAttribute('aria-pressed', String(k === cv));
            }
            apiPost('/api/daw/push/mappings', { push2_pressure_curve: cv });
          },
        });
        ui.push2CurveBtns[cv] = b;
        curveRow.appendChild(b);
      }
      cards.push(
        el('div', { className: 'cc-card cc-push2-note' },
          el('div', { className: 'cc-card-head' },
            el('span', { className: 'cc-card-title', text: 'PUSH 2 AFTERTOUCH & HARDWARE NOTE' })
          ),
          el('p', { className: 'cc-note-copy', text: ctrl.pressureNote }),
          curveRow
        )
      );
    }

    // 0. Live Instrument, Scale & Drum Editor Card
    ui.drumEditTitle = el('span', { className: 'cc-drum-edit-title', text: 'Drum Edit: PAD' });
    ui.drumEditPageBtns = [];
    const pageRow = el('div', { className: 'cc-drum-page-row', role: 'group', 'aria-label': 'Drum Editor LCD Pages' });
    for (let i = 0; i < DRUM_EDITOR_PAGES.length; i++) {
      const pg = DRUM_EDITOR_PAGES[i];
      const pb = el('button', {
        type: 'button',
        className: 'cc-btn cc-drum-page-btn' + (pg.index === st.drumEditor.page ? ' is-active' : ''),
        'data-drum-page': String(pg.index),
        'aria-pressed': String(pg.index === st.drumEditor.page),
        text: pg.label,
        onclick: () => setDrumEditorPage(pg.index),
      });
      ui.drumEditPageBtns.push(pb);
      pageRow.appendChild(pb);
    }
    const drumDoneBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-drum-done-btn',
      text: 'Done',
      onclick: () => closeDrumEditor(),
    });
    ui.drumEditBanner = el('div', {
      className: 'cc-drum-edit-banner',
      hidden: !st.drumEditor.active,
    },
      el('div', { className: 'cc-drum-edit-top' }, ui.drumEditTitle, drumDoneBtn),
      pageRow
    );

    // 1-Tap Live Source Strip + Live Rig Preset Button
    ui.liveSourceBtns = {};
    const liveSourceGrid = el('div', { className: 'cc-live-src-grid', role: 'group', 'aria-label': '1-Tap Live Sources' });
    for (let i = 0; i < LIVE_SOURCES.length; i++) {
      const src = LIVE_SOURCES[i];
      const sb = el('button', {
        type: 'button',
        className: 'cc-seg-btn cc-live-src-btn' + (src.id === st.liveSource ? ' is-active' : ''),
        'data-live-source': src.id,
        'aria-pressed': String(src.id === st.liveSource),
        text: src.label,
        onclick: () => selectLiveSource(src.id),
      });
      ui.liveSourceBtns[src.id] = sb;
      liveSourceGrid.appendChild(sb);
    }

    ui.liveRigBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-live-rig-btn',
      text: '✦ Live Rig',
      title: 'Arm Push 3 Live Rig (Looper + 24-Pad MPE Drums & Scale-Locked Synth)',
      onclick: () => applyLiveRig(),
    });

    // MPE Synth Category Tabs + 20-Patch Dropdown
    const allPatches = getMpeSynthPatches();
    const synthCats = getMpeSynthCategories(allPatches);
    ui.synthCatBtns = {};
    const catRow = el('div', { className: 'cc-cat-tabs', role: 'tablist', 'aria-label': 'MPE Synth Categories' });
    for (let i = 0; i < synthCats.length; i++) {
      const cat = synthCats[i];
      const cb = el('button', {
        type: 'button',
        className: 'cc-cat-tab' + (cat === st.mpeSynthCategory ? ' is-active' : ''),
        'data-synth-cat': cat,
        'aria-pressed': String(cat === st.mpeSynthCategory),
        text: cat,
        onclick: () => {
          st.mpeSynthCategory = cat;
          syncInstrumentDeckUI();
        },
      });
      ui.synthCatBtns[cat] = cb;
      catRow.appendChild(cb);
    }

    ui.synthPatchSelect = el('select', {
      className: 'cc-select cc-patch-select',
      'aria-label': 'MPE Synth Patch',
    });
    ui.synthPatchSelect.addEventListener('change', () => {
      selectMpeSynthPatch(ui.synthPatchSelect.value);
    });

    // Scale Controls (Root C..B, Scale, In-Key/Chromatic, Octave - / +)
    ui.scaleRootSelect = el('select', { className: 'cc-select cc-scale-root', 'aria-label': 'Scale Root' });
    for (let i = 0; i < SCALE_ROOTS.length; i++) {
      const rt = SCALE_ROOTS[i];
      const opt = el('option', { value: rt, text: rt });
      if (rt === st.mpeScale.root) opt.selected = true;
      ui.scaleRootSelect.appendChild(opt);
    }
    ui.scaleRootSelect.addEventListener('change', () => {
      st.mpeScale.root = ui.scaleRootSelect.value;
      syncScaleToEngines();
    });

    ui.scaleNameSelect = el('select', { className: 'cc-select cc-scale-name', 'aria-label': 'Musical Scale' });
    const scaleNames = Object.keys(SCALE_INTERVALS);
    for (let i = 0; i < scaleNames.length; i++) {
      const sn = scaleNames[i];
      const opt = el('option', { value: sn, text: sn });
      if (sn === st.mpeScale.scale) opt.selected = true;
      ui.scaleNameSelect.appendChild(opt);
    }
    ui.scaleNameSelect.addEventListener('change', () => {
      st.mpeScale.scale = ui.scaleNameSelect.value;
      syncScaleToEngines();
    });

    ui.scaleInKeyBtn = el('button', {
      type: 'button',
      className: 'cc-btn' + (st.mpeScale.inKey ? ' is-active' : ''),
      'aria-pressed': String(!!st.mpeScale.inKey),
      text: st.mpeScale.inKey ? 'In-Key' : 'Chromatic',
      onclick: () => {
        st.mpeScale.inKey = !st.mpeScale.inKey;
        syncScaleToEngines();
      },
    });

    ui.scaleOctVal = el('span', { className: 'cc-oct-val', text: 'Oct ' + st.mpeScale.octave });
    const octDownBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-oct-btn',
      'aria-label': 'Octave Down',
      text: '−',
      onclick: () => {
        st.mpeScale.octave = clamp(st.mpeScale.octave - 1, 0, 7);
        syncScaleToEngines();
      },
    });
    const octUpBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-oct-btn',
      'aria-label': 'Octave Up',
      text: '+',
      onclick: () => {
        st.mpeScale.octave = clamp(st.mpeScale.octave + 1, 0, 7);
        syncScaleToEngines();
      },
    });

    // 4-Kit MPE Drum Kit Selector
    ui.drumKitBtns = {};
    const kitGrid = el('div', { className: 'cc-kit-grid', role: 'group', 'aria-label': 'MPE Drum Kit Selector' });
    for (let i = 0; i < MPE_DRUM_KITS.length; i++) {
      const k = MPE_DRUM_KITS[i];
      const kb = el('button', {
        type: 'button',
        className: 'cc-seg-btn' + (k.id === st.drumKit ? ' is-active' : ''),
        'data-drum-kit': k.id,
        'aria-pressed': String(k.id === st.drumKit),
        text: k.label,
        onclick: () => selectDrumKit(k.id),
      });
      ui.drumKitBtns[k.id] = kb;
      kitGrid.appendChild(kb);
    }
    ui.drumKitSection = el('div', { className: 'cc-drum-kit-sec' },
      el('div', { className: 'cc-field-lbl', text: 'MPE Drum Kit (Hold Pad 1.2s → LCD Editor)' }),
      kitGrid
    );

    cards.push(
      el('div', { className: 'cc-card cc-inst-card' },
        el('div', { className: 'cc-card-head' },
          el('span', { className: 'cc-card-title', text: 'LIVE INSTRUMENT, SCALE & DRUM EDITOR' }),
          ui.liveRigBtn
        ),
        ui.drumEditBanner,
        el('div', { className: 'cc-field-lbl', text: '1-Tap Live Source' }),
        liveSourceGrid,
        el('div', { className: 'cc-field-lbl', text: 'MPE Synth Patch & Scale' }),
        catRow,
        ui.synthPatchSelect,
        el('div', { className: 'cc-scale-row' },
          ui.scaleRootSelect,
          ui.scaleNameSelect,
          ui.scaleInKeyBtn,
          el('div', { className: 'cc-oct-stepper' }, octDownBtn, ui.scaleOctVal, octUpBtn)
        ),
        ui.drumKitSection
      )
    );

    // 1. Physical Button Mirrors
    ui.physBtns = {};
    const physGrid = el('div', { className: 'cc-phys-grid' });
    for (let i = 0; i < PHYSICAL_BUTTONS.length; i++) {
      const spec = PHYSICAL_BUTTONS[i];
      const b = el('button', {
        type: 'button',
        className: 'cc-phys-btn cc-accent-' + spec.accent,
        'data-phys-btn': spec.id,
        'aria-pressed': 'false',
        title: spec.label + ' (Push CC ' + spec.cc + ')',
        onclick: () => triggerPhysicalButton(spec),
      },
        el('span', { className: 'cc-phys-led', 'aria-hidden': 'true' }),
        el('span', { className: 'cc-phys-glyph', text: spec.glyph }),
        el('span', { className: 'cc-phys-label', text: spec.label })
      );
      ui.physBtns[spec.id] = b;
      physGrid.appendChild(b);
    }
    cards.push(
      el('div', { className: 'cc-card' },
        el('div', { className: 'cc-card-head' },
          el('span', { className: 'cc-card-title', text: 'PHYSICAL BUTTON MIRRORS' }),
          el('span', { className: 'cc-card-meta', text: 'Ableton Parity' })
        ),
        physGrid
      )
    );

    // 2. Quick Looper Controls
    ui.looperInBtns = {};
    const inRow = el('div', { className: 'cc-seg-row', role: 'group', 'aria-label': 'Looper Audio Input' });
    for (let i = 0; i < LOOPER_INPUTS.length; i++) {
      const inp = LOOPER_INPUTS[i];
      const b = el('button', {
        type: 'button',
        className: 'cc-seg-btn',
        'data-looper-input': inp.id,
        'aria-pressed': 'false',
        text: inp.label,
        onclick: () => {
          if (HX.looperAudio && typeof HX.looperAudio.setGlobalInput === 'function') {
            HX.looperAudio.setGlobalInput(inp.id);
          }
          apiPost('/api/daw/push/options', { looper_input: inp.id });
          syncQuickLooperUI();
        },
      });
      ui.looperInBtns[inp.id] = b;
      inRow.appendChild(b);
    }

    ui.looperTimingBtns = {};
    const timingSpecs = [
      { id: 'grid',     label: 'Grid' },
      { id: 'freeform', label: 'Freeform' },
    ];
    const timingRow = el('div', { className: 'cc-seg-row cc-seg-half', role: 'group', 'aria-label': 'Looper Timing Mode' });
    for (let i = 0; i < timingSpecs.length; i++) {
      const ts = timingSpecs[i];
      const b = el('button', {
        type: 'button',
        className: 'cc-seg-btn',
        'data-looper-timing': ts.id,
        'aria-pressed': 'false',
        text: ts.label,
        onclick: () => {
          if (HX.looperAudio && typeof HX.looperAudio.setTimingMode === 'function') {
            HX.looperAudio.setTimingMode(ts.id);
          }
          apiPost('/api/daw/push/looper', { action: 'timing_mode', timing_mode: ts.id });
          syncQuickLooperUI();
          renderPadMatrix();
          renderCanvasNow();
        },
      });
      ui.looperTimingBtns[ts.id] = b;
      timingRow.appendChild(b);
    }

    ui.looperCountPill = el('span', { className: 'cc-card-meta', text: '0/8 Loops' });
    ui.looperAutosavePill = el('span', { className: 'cc-autosave-pill', text: 'Crash-Safe Autosave ON' });

    cards.push(
      el('div', { className: 'cc-card' },
        el('div', { className: 'cc-card-head' },
          el('span', { className: 'cc-card-title', text: 'QUICK LOOPER CONTROLS' }),
          ui.looperCountPill
        ),
        el('div', { className: 'cc-field-lbl', text: 'Audio Source' }),
        inRow,
        el('div', { className: 'cc-field-lbl', text: 'Sync Mode' }),
        timingRow,
        el('div', { className: 'cc-looper-safety-row' }, ui.looperAutosavePill)
      )
    );

    // 3. External Knob Controller + Quick MIDI Learn Strip
    ui.extChipsHost = el('div', { className: 'cc-chip-list' });
    ui.extTargetSelect = el('select', { className: 'cc-select', 'aria-label': 'External Knob Learn Target' });
    for (let i = 0; i < EXTERNAL_LEARN_TARGETS.length; i++) {
      const t = EXTERNAL_LEARN_TARGETS[i];
      const opt = el('option', { value: t.value, text: t.label });
      if (t.value === st.extLearnTarget) opt.selected = true;
      ui.extTargetSelect.appendChild(opt);
    }
    ui.extTargetSelect.addEventListener('change', () => {
      st.extLearnTarget = ui.extTargetSelect.value;
      if (st.extLearnActive) {
        apiPost('/api/daw/push/external', { learn_active: true, learn_target: st.extLearnTarget });
      }
    });

    ui.extLearnBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-learn-btn',
      'aria-pressed': String(!!st.extLearnActive),
      text: 'Learn External Knob',
      onclick: () => {
        st.extLearnKnob = null;
        st.extLearnActive = !st.extLearnActive;
        apiPost('/api/daw/push/external', { learn_active: st.extLearnActive, learn_target: st.extLearnTarget });
        syncExternalLearnPanelUI();
      },
    });

    ui.extCcBadge = el('span', { className: 'cc-ext-cc-badge', text: 'Last Ext CC: —' });

    ui.sensRange = el('input', {
      type: 'range',
      min: '0.25',
      max: '3.0',
      step: '0.05',
      value: String(st.encoderSensitivity),
      className: 'cc-range',
      'aria-label': 'Encoder Sensitivity',
    });
    ui.sensVal = el('span', { className: 'cc-range-val', text: Number(st.encoderSensitivity || 1).toFixed(2) + 'x' });
    ui.sensRange.addEventListener('input', () => {
      const nv = parseFloat(ui.sensRange.value) || 1.0;
      st.encoderSensitivity = nv;
      ui.sensVal.textContent = nv.toFixed(2) + 'x';
      apiPost('/api/daw/push/mappings', { encoder_sensitivity: nv });
    });

    const resetBtn = el('button', {
      type: 'button',
      className: 'cc-btn',
      text: 'Reset Defaults',
      onclick: () => {
        st.encoderSensitivity = 1.0;
        st.extLearnActive = false;
        st.extLearnKnob = null;
        apiPost('/api/daw/push/mappings', { reset: true });
        syncExternalLearnPanelUI();
        if (typeof HX.toast === 'function') HX.toast('Controller mappings reset to defaults', 1400);
      },
    });

    const openExtBoxBtn = el('button', {
      type: 'button',
      className: 'cc-btn cc-btn-link',
      text: '8-Knob Bank →',
      onclick: () => selectController('external_midi'),
    });

    cards.push(
      el('div', { className: 'cc-card' },
        el('div', { className: 'cc-card-head' },
          el('span', { className: 'cc-card-title', text: 'EXTERNAL KNOB & MIDI LEARN' }),
          openExtBoxBtn
        ),
        ui.extChipsHost,
        el('div', { className: 'cc-inline-row' }, ui.extTargetSelect, ui.extLearnBtn),
        ui.extCcBadge,
        el('div', { className: 'cc-sens-row' },
          el('span', { className: 'cc-sub-lbl', text: 'Sensitivity' }),
          ui.sensRange,
          ui.sensVal,
          resetBtn
        )
      )
    );

    return el('aside', { className: 'cc-controls-deck', 'aria-label': 'Hardware Controls and Settings Deck' }, cards);
  }

  /* ── Build External Cheap Knob / Pad Controller Companion (8-Knob Bank) ── */
  function buildRotarySvgDial(color, normVal) {
    // 270-degree arc centered at (44,44), radius 34 (circumference ~213.63, 270deg = 160.22)
    const r = 34;
    const circ = 2 * Math.PI * r;
    const arcLen = circ * 0.75;
    const fillLen = arcLen * clamp(normVal, 0, 1);

    const bgArc = svgEl('circle', {
      cx: '44',
      cy: '44',
      r: String(r),
      fill: 'none',
      stroke: 'rgba(255,255,255,0.10)',
      'stroke-width': '5',
      'stroke-linecap': 'round',
      'stroke-dasharray': arcLen.toFixed(2) + ' ' + circ.toFixed(2),
      transform: 'rotate(135 44 44)',
    });

    const valArc = svgEl('circle', {
      cx: '44',
      cy: '44',
      r: String(r),
      fill: 'none',
      stroke: color,
      'stroke-width': '5',
      'stroke-linecap': 'round',
      'stroke-dasharray': fillLen.toFixed(2) + ' ' + circ.toFixed(2),
      transform: 'rotate(135 44 44)',
      className: 'cc-dial-val-arc',
    });

    const deg = -135 + clamp(normVal, 0, 1) * 270;
    const needle = svgEl('line', {
      x1: '44',
      y1: '44',
      x2: '44',
      y2: '18',
      stroke: '#ffffff',
      'stroke-width': '2.6',
      'stroke-linecap': 'round',
      transform: 'rotate(' + deg.toFixed(1) + ' 44 44)',
      className: 'cc-dial-needle',
    });

    const svg = svgEl('svg', {
      viewBox: '0 0 88 88',
      className: 'cc-dial-svg',
      'aria-hidden': 'true',
    },
      bgArc,
      valArc,
      svgEl('circle', { cx: '44', cy: '44', r: '25', fill: '#181c24', stroke: 'rgba(255,255,255,0.2)', 'stroke-width': '1.5' }),
      svgEl('circle', { cx: '44', cy: '44', r: '18', fill: '#10131a' }),
      needle
    );

    return { svg, valArc, needle, arcLen, circ };
  }

  function updateRotaryDialVisual(dialObj, normVal) {
    if (!dialObj) return;
    const n = clamp(normVal, 0, 1);
    const fillLen = dialObj.arcLen * n;
    dialObj.valArc.setAttribute('stroke-dasharray', fillLen.toFixed(2) + ' ' + dialObj.circ.toFixed(2));
    const deg = -135 + n * 270;
    dialObj.needle.setAttribute('transform', 'rotate(' + deg.toFixed(1) + ' 44 44)');
  }

  function applyExternalProfile(profileId) {
    const prof = EXTERNAL_PROFILES[profileId];
    if (!prof) return;
    st.extProfile = profileId;
    for (let b = 0; b < 3; b++) {
      for (let k = 0; k < 8; k++) {
        st.extBanks[b][k].cc = prof.banks[b][k];
        st.extBanks[b][k].learned = false;
      }
    }
    saveExtMaps();
    syncExternalBoxUI();
    if (typeof HX.toast === 'function') HX.toast('Loaded ' + prof.label + ' CC mapping preset', 1500);
  }

  function renderExternalPortsList() {
    if (!ui.extBoxPortsHost) return;
    clearNode(ui.extBoxPortsHost);
    const all = st.controllers;
    if (!all.length) {
      ui.extBoxPortsHost.appendChild(
        el('span', {
          className: 'cc-chip is-virtual',
          text: '○ No USB/TRS MIDI port detected yet — plug into Mac USB or Push 3 Port 3 and click Scan USB',
        })
      );
      return;
    }
    for (let i = 0; i < all.length; i++) {
      const c = all[i];
      ui.extBoxPortsHost.appendChild(
        el('span', {
          className: 'cc-chip' + (c.connected ? ' is-connected' : ''),
          text: (c.connected ? '● ' : '○ ') + c.name + (c.kind === 'ext_port' ? ' (Push 3 Port 3)' : ''),
        })
      );
    }
  }

  function syncExternalBoxUI() {
    // Bank switcher pills
    for (let b = 0; b < ui.extBoxBankBtns.length; b++) {
      const btn = ui.extBoxBankBtns[b];
      const on = b === st.extBank;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-pressed', String(on));
    }

    // Profile buttons
    for (const pid in ui.extBoxProfileBtns) {
      const btn = ui.extBoxProfileBtns[pid];
      const on = pid === st.extProfile;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-pressed', String(on));
    }

    // Refresh target dropdown options cleanly
    if (ui.extBoxTargetSelect) {
      const opts = getExternalTargetOptions();
      clearNode(ui.extBoxTargetSelect);
      let matched = false;
      for (let i = 0; i < opts.length; i++) {
        const o = el('option', { value: opts[i].value, text: opts[i].label });
        if (opts[i].value === st.extTarget) {
          o.selected = true;
          matched = true;
        }
        ui.extBoxTargetSelect.appendChild(o);
      }
      if (!matched) {
        st.extTarget = 'active_device';
        ui.extBoxTargetSelect.value = 'active_device';
      }
    }

    // Update all 8 rotary knob cards for current bank
    const params = resolveExternalBankParams(st.extBank);
    const bankSlots = st.extBanks[st.extBank] || [];
    for (let i = 0; i < ui.extBoxKnobs.length; i++) {
      const uiK = ui.extBoxKnobs[i];
      const p = params[i];
      const slot = bankSlots[i] || { cc: i + 1, channel: 0, value: 0.5, learned: false };
      const norm = p && !p.macro ? paramNorm(p) : clamp(slot.value, 0, 1);
      const isLearning = !!(st.extLearnKnob && st.extLearnKnob.bank === st.extBank && st.extLearnKnob.index === i);

      uiK.slotTag.textContent = 'B' + (st.extBank + 1) + '·K' + (i + 1);
      uiK.ccTag.textContent = slot.cc != null ? ('CC ' + slot.cc + (slot.learned ? ' ✓' : '')) : 'No CC';
      uiK.ccTag.classList.toggle('is-learned', !!slot.learned);
      uiK.nameEl.textContent = (p && p.n) || ('Knob ' + (i + 1));
      uiK.valEl.textContent = p ? formatParamValue(p) : (Math.round(norm * 100) + '%');
      uiK.card.classList.toggle('is-learning', isLearning);
      uiK.learnBtn.classList.toggle('is-learning', isLearning);
      uiK.learnBtn.setAttribute('aria-pressed', String(isLearning));
      uiK.learnBtn.textContent = isLearning ? '● Turn Knob…' : 'Learn CC';
      uiK.clearBtn.hidden = slot.cc == null;
      updateRotaryDialVisual(uiK.dial, norm);
    }

    // Pad mode buttons
    for (const pm in ui.extBoxPadModeBtns) {
      const btn = ui.extBoxPadModeBtns[pm];
      const on = pm === st.extPadMode;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-pressed', String(on));
    }

    // Quick 8-Pad row labels
    const devs = getActiveDevices();
    const drumNames = ['Kick', 'Snare', 'Clap', 'Closed Hat', 'Open Hat', 'Tom', 'Perc', 'Crash'];
    for (let i = 0; i < ui.extBoxPads.length; i++) {
      const pBtn = ui.extBoxPads[i];
      if (st.extPadMode === 'looper') {
        pBtn.textContent = 'Loop ' + (i + 1);
      } else if (st.extPadMode === 'drummer') {
        pBtn.textContent = drumNames[i];
      } else {
        const d = devs[i];
        pBtn.textContent = d ? ((d.on === false ? '○ ' : '● ') + String(d.name || ('FX ' + (i + 1))).slice(0, 10)) : ('Slot ' + (i + 1));
      }
    }

    renderExternalPortsList();
  }

  function buildExternalMidiSurface(ctrl) {
    // Control Strip: Target Selector, Bank 1/2/3 Switcher, Live Incoming CC Monitor
    ui.extBoxTargetSelect = el('select', {
      className: 'cc-select cc-ext-target-select',
      'aria-label': 'Active Plugin Target',
    });
    ui.extBoxTargetSelect.addEventListener('change', () => {
      st.extTarget = ui.extBoxTargetSelect.value;
      syncExternalBoxUI();
    });

    ui.extBoxBankBtns = [];
    const bankSwitcher = el('div', { className: 'cc-bank-switcher', role: 'tablist', 'aria-label': 'Knob Bank Switcher' });
    for (let b = 0; b < 3; b++) {
      const btn = el('button', {
        type: 'button',
        className: 'cc-bank-btn' + (b === st.extBank ? ' is-active' : ''),
        'aria-pressed': String(b === st.extBank),
        text: 'Bank ' + (b + 1),
        onclick: () => {
          st.extBank = b;
          st.extLearnKnob = null;
          saveExtMaps();
          syncExternalBoxUI();
        },
      });
      ui.extBoxBankBtns.push(btn);
      bankSwitcher.appendChild(btn);
    }

    ui.extBoxCcBadge = el('span', {
      className: 'cc-ext-cc-badge cc-ext-cc-hero',
      text: '○ Waiting for External MIDI CC…',
    });

    const toolbar = el('div', { className: 'cc-ext-toolbar' },
      el('div', { className: 'cc-ext-tool-group' },
        el('span', { className: 'cc-sub-lbl', text: 'Active Target' }),
        ui.extBoxTargetSelect
      ),
      bankSwitcher,
      ui.extBoxCcBadge
    );

    // Hardware Profile Quick-Templates Row
    ui.extBoxProfileBtns = {};
    const profileBar = el('div', { className: 'cc-profile-bar' },
      el('span', { className: 'cc-sub-lbl', text: 'Controller Preset' })
    );
    const profKeys = Object.keys(EXTERNAL_PROFILES);
    for (let i = 0; i < profKeys.length; i++) {
      const p = EXTERNAL_PROFILES[profKeys[i]];
      const pb = el('button', {
        type: 'button',
        className: 'cc-btn' + (p.id === st.extProfile ? ' is-active' : ''),
        'aria-pressed': String(p.id === st.extProfile),
        text: p.label,
        onclick: () => applyExternalProfile(p.id),
      });
      ui.extBoxProfileBtns[p.id] = pb;
      profileBar.appendChild(pb);
    }

    // Hero 8-Knob Bank Grid
    ui.extBoxKnobs = [];
    const knobGrid = el('div', { className: 'cc-ext-knob-grid', role: 'group', 'aria-label': '8-Knob External MIDI Bank' });
    for (let i = 0; i < 8; i++) {
      const color = KNOB_COLORS[i % KNOB_COLORS.length];
      const slotTag = el('span', { className: 'cc-knob-slot-tag', text: 'B1·K' + (i + 1) });
      const ccTag = el('span', { className: 'cc-knob-cc-tag', text: 'CC ' + (i + 1) });
      const clearBtn = el('button', {
        type: 'button',
        className: 'cc-knob-clear',
        title: 'Unassign CC',
        text: '×',
        onclick: () => {
          const s = st.extBanks[st.extBank][i];
          if (s) {
            s.cc = null;
            s.learned = false;
            saveExtMaps();
            syncExternalBoxUI();
          }
        },
      });

      const dial = buildRotarySvgDial(color, 0.5);
      const dialBtn = el('div', {
        className: 'cc-dial-hit',
        role: 'slider',
        tabindex: '0',
        'aria-label': 'External Bank Knob ' + (i + 1),
        title: 'Drag up/down or scroll to adjust · Double-click to center',
      }, dial.svg);

      dialBtn.addEventListener('wheel', (e) => {
        e.preventDefault();
        const params = resolveExternalBankParams(st.extBank);
        const cur = params[i] && !params[i].macro ? paramNorm(params[i]) : st.extBanks[st.extBank][i].value;
        const next = clamp(cur + (e.deltaY < 0 ? 0.015 : -0.015), 0, 1);
        applyExternalKnobValue(st.extBank, i, next);
        syncExternalBoxUI();
      }, { passive: false });

      dialBtn.addEventListener('dblclick', () => {
        applyExternalKnobValue(st.extBank, i, 0.5);
        syncExternalBoxUI();
      });

      dialBtn.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        const params = resolveExternalBankParams(st.extBank);
        let curVal = params[i] && !params[i].macro ? paramNorm(params[i]) : st.extBanks[st.extBank][i].value;
        let lastY = e.clientY;
        dialBtn.classList.add('is-dragging');
        const onMove = (me) => {
          const dy = lastY - me.clientY;
          lastY = me.clientY;
          if (Math.abs(dy) > 0) {
            curVal = clamp(curVal + dy * (me.shiftKey ? 0.002 : 0.0065), 0, 1);
            applyExternalKnobValue(st.extBank, i, curVal);
            syncExternalBoxUI();
          }
        };
        const onUp = () => {
          dialBtn.classList.remove('is-dragging');
          if (typeof root.removeEventListener === 'function') {
            root.removeEventListener('pointermove', onMove);
            root.removeEventListener('pointerup', onUp);
          }
        };
        if (typeof root.addEventListener === 'function') {
          root.addEventListener('pointermove', onMove);
          root.addEventListener('pointerup', onUp);
        }
      });

      const nameEl = el('div', { className: 'cc-knob-name', text: 'Param ' + (i + 1) });
      const valEl = el('div', { className: 'cc-knob-val', text: '50%' });

      const learnBtn = el('button', {
        type: 'button',
        className: 'cc-btn cc-learn-btn cc-knob-learn-btn',
        'aria-pressed': 'false',
        text: 'Learn CC',
        onclick: () => {
          const already = st.extLearnKnob && st.extLearnKnob.bank === st.extBank && st.extLearnKnob.index === i;
          if (already) {
            st.extLearnKnob = null;
            st.extLearnActive = false;
            apiPost('/api/daw/push/external', { learn_active: false });
          } else {
            st.extLearnKnob = { bank: st.extBank, index: i };
            st.extLearnActive = true;
            st.extLearnTarget = 'encoder_' + i;
            attachWebMidiListener();
            apiPost('/api/daw/push/external', { learn_active: true, learn_target: 'encoder_' + i });
          }
          syncExternalBoxUI();
        },
      });

      const card = el('div', { className: 'cc-knob-card' },
        el('div', { className: 'cc-knob-top' },
          slotTag,
          el('div', { className: 'cc-knob-cc-wrap' }, ccTag, clearBtn)
        ),
        dialBtn,
        nameEl,
        valEl,
        learnBtn
      );

      ui.extBoxKnobs.push({ card, slotTag, ccTag, clearBtn, dial, nameEl, valEl, learnBtn });
      knobGrid.appendChild(card);
    }

    // Lower Companion Row: Quick 8-Pad Strip + Connected External Ports
    ui.extBoxPadModeBtns = {};
    const padModes = [
      { id: 'looper',  label: 'Looper 1–8' },
      { id: 'drummer', label: 'Drum Pads' },
      { id: 'bypass',  label: 'FX Bypass' },
    ];
    const padModeGroup = el('div', { className: 'cc-seg-row' });
    for (let i = 0; i < padModes.length; i++) {
      const pm = padModes[i];
      const b = el('button', {
        type: 'button',
        className: 'cc-seg-btn' + (pm.id === st.extPadMode ? ' is-active' : ''),
        'aria-pressed': String(pm.id === st.extPadMode),
        text: pm.label,
        onclick: () => {
          st.extPadMode = pm.id;
          syncExternalBoxUI();
        },
      });
      ui.extBoxPadModeBtns[pm.id] = b;
      padModeGroup.appendChild(b);
    }

    ui.extBoxPads = [];
    const padRow = el('div', { className: 'cc-ext-pad-row' });
    for (let i = 0; i < 8; i++) {
      const pBtn = el('button', {
        type: 'button',
        className: 'cc-ext-pad',
        text: 'Pad ' + (i + 1),
        onclick: () => {
          if (st.extPadMode === 'looper') {
            if (HX.looperAudio && typeof HX.looperAudio.tap === 'function') HX.looperAudio.tap(i);
            else apiPost('/api/daw/push/looper', { action: 'trigger', slot: i });
          } else if (st.extPadMode === 'drummer') {
            const drums = ['kick', 'snare', 'clap', 'hat', 'openhat', 'tom', 'perc', 'crash'];
            if (HX.looperAudio && typeof HX.looperAudio.triggerDrum === 'function') HX.looperAudio.triggerDrum(drums[i % 4], 0.9);
            else if (HX.modularAudio && typeof HX.modularAudio.triggerDrum === 'function') HX.modularAudio.triggerDrum(drums[i % 4], 0.9);
          } else if (HX.push3 && typeof HX.push3.toggleSelectedDeviceBypass === 'function') {
            HX.push3.toggleSelectedDeviceBypass(i);
          }
          syncExternalBoxUI();
        },
      });
      ui.extBoxPads.push(pBtn);
      padRow.appendChild(pBtn);
    }

    ui.extBoxPortsHost = el('div', { className: 'cc-chip-list' });
    const midiMapBtn = el('button', {
      type: 'button',
      className: 'cc-btn',
      text: 'MIDI Map Mode (⌘M)',
      onclick: () => triggerMidiMapMode(),
    });
    const resetExtBtn = el('button', {
      type: 'button',
      className: 'cc-btn',
      text: 'Reset Bank CCs',
      onclick: () => applyExternalProfile(st.extProfile),
    });

    const footerRow = el('div', { className: 'cc-ext-footer' },
      el('div', { className: 'cc-card cc-ext-pads-card' },
        el('div', { className: 'cc-card-head' },
          el('span', { className: 'cc-card-title', text: '8-PAD PERFORMANCE STRIP (LPD8 / BEATSTEP / LAUNCH CONTROL)' }),
          padModeGroup
        ),
        padRow
      ),
      el('div', { className: 'cc-card cc-ext-ports-card' },
        el('div', { className: 'cc-card-head' },
          el('span', { className: 'cc-card-title', text: 'DETECTED USB & PUSH 3 PORT 3 MIDI PORTS' }),
          el('div', { className: 'cc-inline-btns' }, midiMapBtn, resetExtBtn)
        ),
        ui.extBoxPortsHost,
        el('p', { className: 'cc-note-copy', text: ctrl.subtitle })
      )
    );

    return el('div', { className: 'cc-ext-body' }, toolbar, profileBar, knobGrid, footerRow);
  }

  /* ── Full-Screen Surface Mount / Switch / Unmount ── */
  function rebuildSurfaceDom() {
    if (!st.hostEl) return;
    detachLcdCanvas();
    teardownLayoutMenu();
    cancelDrumHoldTimer();
    clearNode(st.hostEl);
    ui.canvasEl = null;
    ui.padEls = null;
    ui.encEls = [];
    ui.extBoxKnobs = [];

    const ctrl = CONTROLLERS[st.selectedController] || CONTROLLERS.push3;
    const topBar = buildTopBar(ctrl);

    let bodyNode;
    if (ctrl.layout === 'external_midi') {
      bodyNode = buildExternalMidiSurface(ctrl);
    } else {
      const heroDeck = buildHeroDeck(ctrl);
      const splitStage = el('div', { className: 'cc-split-stage' },
        buildPadMatrixPanel(ctrl),
        buildControlsDeck(ctrl)
      );
      bodyNode = el('div', { className: 'cc-push-body' }, ui.looperTopBar, ui.looperFxPanel, heroDeck, splitStage);
    }

    st.rootEl = el('div', {
      className: 'cc-console cc-layout-' + ctrl.layout + ' cc-ctrl-' + ctrl.id,
      'data-controller': ctrl.id,
    }, topBar, bodyNode);

    st.hostEl.appendChild(st.rootEl);
    if (ui.canvasEl) attachLcdCanvas(ui.canvasEl);
    syncSurfaceUI();
  }

  let lastSurfaceDomTickMs = 0;
  function animationTick() {
    if (!st.mounted) {
      st.rafId = null;
      return;
    }
    if (typeof document !== 'undefined' && document.hidden) {
      if (typeof root.requestAnimationFrame === 'function') {
        st.rafId = root.requestAnimationFrame(animationTick);
      }
      return;
    }
    const now = typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
    st.phase += 0.075;

    // Only throttle DOM pad/LED updates (~8 Hz during idle) and NEVER duplicate-render
    // the 960x160 canvas when push_bridge.js owns it via attachCanvas() — eliminates main-thread lag!
    const domIntervalMs = (st.mode === 'visualizer' || st.mode === 'looper') ? 66 : 140;
    if (now - lastSurfaceDomTickMs >= domIntervalMs) {
      lastSurfaceDomTickMs = now;
      /* one failed redraw must not stop the surface for good: skip this frame and draw the next one */
      try {
        syncFromPush3Bridge();
        const ctrl = CONTROLLERS[st.selectedController] || CONTROLLERS.push3;
        if (ctrl.layout === 'push') {
          if (!st.attachedCanvas || st.attachedCanvas !== ui.canvasEl) {
            renderCanvasNow();
          }
          renderPadMatrix();
          syncPhysicalButtonLeds();
          if (st.mode === 'looper') syncQuickLooperUI();
        } else if (st.extLastFlashMs && (Date.now() - st.extLastFlashMs) > 950) {
          st.extLastFlashMs = 0;
          syncExternalLearnPanelUI();
        }
      } catch (_) {}
    }

    if (typeof root.requestAnimationFrame === 'function') {
      st.rafId = root.requestAnimationFrame(animationTick);
    }
  }

  let surfacePollInFlight = false;
  function startSurfaceLoops() {
    if (st.rafId == null && typeof root.requestAnimationFrame === 'function') {
      st.rafId = root.requestAnimationFrame(animationTick);
    }
    if (!st.pollTimer) {
      st.pollTimer = setInterval(() => {
        if (!st.mounted) return;
        if (typeof document !== 'undefined' && document.hidden) return;
        const bridgeStreaming = !!(
          st.attachedCanvas
          || (HX.push3 && typeof HX.push3.isStreaming === 'function' && HX.push3.isStreaming())
          || (HX.push3 && typeof HX.push3.isOpen === 'function' && HX.push3.isOpen())
        );
        if (bridgeStreaming) {
          syncFromPush3Bridge();
          syncConnectionBadgeUI();
          return;
        }
        /* a slow answer must not pile up requests: wait for the last one before asking again */
        if (surfacePollInFlight) return;
        surfacePollInFlight = true;
        apiGet('/api/daw/push/status?since=' + st.eventSeq).then((res) => {
          surfacePollInFlight = false;
          if (res) ingestStatus(res);
        }, () => { surfacePollInFlight = false; });
      }, SURFACE_POLL_MS);
    }
  }

  function stopSurfaceLoops() {
    if (st.rafId != null && typeof root.cancelAnimationFrame === 'function') {
      root.cancelAnimationFrame(st.rafId);
      st.rafId = null;
    }
    if (st.pollTimer) {
      clearInterval(st.pollTimer);
      st.pollTimer = null;
    }
  }

  function clearAllPadHoldTimers() {
    for (let i = 0; i < 8; i++) {
      st.padHoldStart[i] = 0;
      if (st.padHoldTimers[i]) {
        clearTimeout(st.padHoldTimers[i]);
        st.padHoldTimers[i] = null;
      }
    }
  }

  function subscribeSurfaceEvents() {
    unsubscribeSurfaceEvents();
    if (typeof HX.on === 'function') {
      mountUnsubs.push(HX.on('push3_status', (data) => ingestStatus(data)));
      mountUnsubs.push(HX.on('push3_looper_source', (ev) => {
        if (!ev || typeof ev !== 'object') return;
        const src = String(ev.source || ev.input_source || 'drums');
        if (src === 'synth' && ev.category) {
          const catMap = { bass: 'bass', lead: 'lead', pad: 'pad', strings_keys: 'strings_keys' };
          st.liveSource = catMap[String(ev.category).toLowerCase()] || 'bass';
          st.mpeSynthCategory = st.liveSource;
          if (ev.patch_id) st.mpeSynthPatch = String(ev.patch_id);
          if (ev.octave != null) st.mpeScale.octave = clamp(Number(ev.octave), 0, 7);
        } else {
          st.liveSource = src;
        }
        if (ev.layout && PUSH_LAYOUT_BY_ID[ev.layout]) {
          st.layout = ev.layout;
          if (ev.layout.startsWith('looper_')) st.lastLooperLayout = ev.layout;
        }
        if (st.mounted) {
          syncInstrumentDeckUI();
          syncQuickLooperUI();
          syncSurfaceUI();
        }
      }));
      mountUnsubs.push(HX.on('push3_preset_change', (ev) => {
        if (!ev || typeof ev !== 'object') return;
        if (ev.kind === 'drums' && ev.kit) {
          st.drumKit = String(ev.kit);
        } else if (ev.kind === 'synth' && ev.patch_id) {
          st.mpeSynthPatch = String(ev.patch_id);
          if (ev.category) st.mpeSynthCategory = String(ev.category);
          if (ev.octave != null) st.mpeScale.octave = clamp(Number(ev.octave), 0, 7);
        }
        if (st.mounted) {
          syncInstrumentDeckUI();
          syncQuickLooperUI();
          renderPadMatrix();
          renderCanvasNow();
        }
      }));
      mountUnsubs.push(HX.on('push3_layout', (info) => {
        if (info && info.layout && PUSH_LAYOUT_BY_ID[info.layout]) {
          st.layout = info.layout;
          if (info.layout.startsWith('looper_')) st.lastLooperLayout = info.layout;
          if (info.mode) st.mode = info.mode;
          if (st.mounted) {
      syncSurfaceUI();
      if (st.mode === 'looper') maybePromptLooperTour();
    }
        }
      }));
      mountUnsubs.push(HX.on('push3_looper_fx', () => {
        if (st.mounted) {
          syncQuickLooperUI();
          renderLooperFxPanel();
          renderCanvasNow();
        }
      }));
      mountUnsubs.push(HX.on('push3_looper_page', () => {
        if (st.mounted) {
          syncQuickLooperUI();
          renderPadMatrix();
          renderCanvasNow();
        }
      }));
      mountUnsubs.push(HX.on('push3_scale_change', (sc) => {
        if (sc && typeof sc === 'object') {
          if (sc.root) st.mpeScale.root = String(sc.root);
          if (sc.scale) st.mpeScale.scale = normalizeScaleDisplayName(sc.scale);
          if (typeof sc.in_key === 'boolean') st.mpeScale.inKey = sc.in_key;
          if (sc.octave != null) st.mpeScale.octave = clamp(Number(sc.octave), 0, 7);
          if (st.mounted) {
            syncInstrumentDeckUI();
            renderPadMatrix();
            renderCanvasNow();
          }
        }
      }));
      mountUnsubs.push(HX.on('push3_drum_editor', (de) => {
        if (de && typeof de === 'object') {
          st.drumEditor.active = !!de.active;
          if (de.pad_id != null) st.drumEditor.padId = de.pad_id;
          if (de.pad_label) st.drumEditor.padLabel = de.pad_label;
          if (de.page != null) st.drumEditor.page = clamp(Number(de.page), 0, 2);
          if (st.mounted) {
            syncInstrumentDeckUI();
            renderPadMatrix();
          }
        }
      }));
      mountUnsubs.push(HX.on('select', () => { if (st.mounted) syncSurfaceUI(); }));
      mountUnsubs.push(HX.on('devices', () => { if (st.mounted) syncSurfaceUI(); }));
    }
    if (HX.looperAudio && typeof HX.looperAudio.on === 'function') {
      mountUnsubs.push(HX.looperAudio.on('state', () => {
        if (st.mounted) {
          syncQuickLooperUI();
          if (st.selectedController === 'external_midi' && st.extTarget === 'looper_levels') {
            syncExternalBoxUI();
          }
          if (st.mode === 'looper') {
            renderPadMatrix();
            renderCanvasNow();
          }
        }
      }));
    }
    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      const onSurfaceKeyDown = (e) => {
        if (!e || e.defaultPrevented) return;
        if (e.key !== 'Escape' || e.shiftKey || e.metaKey || e.ctrlKey || e.altKey) return;
        if (!st.mounted) return;
        const curView = HX.S && HX.S.ui && HX.S.ui.view;
        if (curView && curView !== 'controller') return;
        if (HX.modalOpen && HX.modalOpen()) return;
        const t = e.target;
        const tag = t && t.tagName ? String(t.tagName).toUpperCase() : '';
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (t && t.isContentEditable)) return;
        if (looperTour.open || ui.layoutMenuOpen || menu.open) return;
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        close();
      };
      document.addEventListener('keydown', onSurfaceKeyDown);
      mountUnsubs.push(() => document.removeEventListener('keydown', onSurfaceKeyDown));
    }
  }

  function unsubscribeSurfaceEvents() {
    while (mountUnsubs.length) {
      const fn = mountUnsubs.pop();
      try { if (typeof fn === 'function') fn(); } catch (_) {}
    }
  }

  function selectController(controllerId) {
    const id = CONTROLLERS[controllerId] ? controllerId : 'push3';
    st.selectedController = id;
    st.extLearnKnob = null;
    writeLS(LS_CONTROLLER, id);
    if (id === 'external_midi') attachWebMidiListener();
    if (st.mounted && st.hostEl) {
      rebuildSurfaceDom();
    }
    return id;
  }

  function mount(hostEl, controllerId) {
    if (!hostEl) return null;
    const curView = HX.S && HX.S.ui && HX.S.ui.view;
    if (curView && curView !== 'controller') {
      st.previousView = curView;
    }
    // Sync initial scale (root + scale + inKey + octave) to HX.mpeSynth so pad note labels match the dropdown from frame 0
    if (HX.mpeSynth && typeof HX.mpeSynth.setScaleConfig === 'function') {
      try {
        HX.mpeSynth.setScaleConfig({
          root: st.mpeScale.root,
          scale: String(st.mpeScale.scale || 'minor').toLowerCase().replace(/\s+/g, '_'),
          inKey: !!st.mpeScale.inKey,
          octave: st.mpeScale.octave,
        });
      } catch (_) {}
    }
    if (st.mounted && st.hostEl === hostEl && st.rootEl) {
      const targetCtrl = (controllerId && CONTROLLERS[controllerId]) ? controllerId : st.selectedController;
      if (targetCtrl !== st.selectedController) {
        st.selectedController = targetCtrl;
        writeLS(LS_CONTROLLER, targetCtrl);
        rebuildSurfaceDom();
      } else {
        syncFromPush3Bridge();
        syncSurfaceUI();
      }
      startSurfaceLoops();
      return st.rootEl;
    }
    if (controllerId && CONTROLLERS[controllerId]) {
      st.selectedController = controllerId;
      writeLS(LS_CONTROLLER, controllerId);
    }
    if (st.mounted && st.hostEl && st.hostEl !== hostEl) {
      unmount();
    }
    st.hostEl = hostEl;
    st.mounted = true;

    syncFromPush3Bridge();
    attachWebMidiListener();
    subscribeSurfaceEvents();
    rebuildSurfaceDom();
    startSurfaceLoops();

    apiGet('/api/daw/push/status?since=0').then((res) => {
      if (res) ingestStatus(res);
    });

    if (st.mode === 'looper') maybePromptLooperTour();

    return st.rootEl;
  }

  function unmount() {
    closeLooperTour(false);
    st.mounted = false;
    stopSurfaceLoops();
    detachLcdCanvas();
    teardownLayoutMenu();
    cancelDrumHoldTimer();
    st.activeMpeDrags.forEach((fn) => { try { fn(); } catch (_) {} });
    st.activeMpeDrags.clear();
    clearAllPadHoldTimers();
    unsubscribeSurfaceEvents();
    st.extLearnKnob = null;
    if (st.hostEl) clearNode(st.hostEl);
    st.rootEl = null;
    st.hostEl = null;
    ui.canvasEl = null;
    ui.padEls = null;
    ui.encEls = [];
    ui.extBoxKnobs = [];
  }

  function open(controllerId, initialMode) {
    const curView = HX.S && HX.S.ui && HX.S.ui.view;
    if (curView && curView !== 'controller') {
      st.previousView = curView;
    }
    if (controllerId && CONTROLLERS[controllerId]) {
      selectController(controllerId);
    }
    if (typeof HX.setView === 'function') {
      HX.setView('controller');
    }
    if (initialMode && typeof initialMode === 'string') {
      setMode(initialMode);
    }
  }

  function close() {
    const target = (st.previousView && st.previousView !== 'controller') ? st.previousView : 'arrange';
    if (typeof HX.setView === 'function') {
      HX.setView(target);
      return true;
    }
    if (st.mounted) {
      unmount();
      return true;
    }
    return false;
  }

  function registerController(spec) {
    if (!spec || typeof spec !== 'object' || !spec.id || !spec.name) return null;
    const id = String(spec.id).trim();
    CONTROLLERS[id] = Object.assign({
      id,
      name: String(spec.name),
      menuName: String(spec.menuName || spec.name),
      shortName: String(spec.shortName || spec.name),
      kind: 'external',
      layout: 'external_midi',
      defaultStatus: 'Ready',
      subtitle: '',
    }, spec, { id });
    if (st.mounted && st.hostEl) rebuildSurfaceDom();
    if (menu.open) renderMenuPopoverContents();
    return CONTROLLERS[id];
  }

  /* ── Single Clean Status-Bar "Controllers ▾" Popover Menu (mountMenu) ── */
  function triggerMidiMapMode() {
    if (HX.midiMap && typeof HX.midiMap.toggleMapMode === 'function') {
      const on = HX.midiMap.toggleMapMode();
      if (HX.S && HX.S.ui) HX.S.ui.midiMap = !!on;
      const btn = typeof document !== 'undefined' && document.getElementById('btnMidiMap');
      if (btn) {
        btn.classList.toggle('on', !!on);
        btn.setAttribute('aria-pressed', String(!!on));
      }
      return !!on;
    }
    const btn = typeof document !== 'undefined' && document.getElementById('btnMidiMap');
    if (btn && typeof btn.click === 'function') {
      btn.click();
      return true;
    }
    return false;
  }

  function getConnectedControllerId() {
    if (st.hardwareConnected) {
      return st.hardwareKind === 'push2' ? 'push2' : 'push3';
    }
    const extPorts = getExternalOnlyControllers();
    if (extPorts.some((p) => p && p.connected)) {
      return 'external_midi';
    }
    return null;
  }

  function syncMenuButtonUI() {
    const btn = menu.btnEl;
    if (!btn) return;
    clearNode(btn);

    const connId = getConnectedControllerId();
    const hwLive = !!connId;
    const detectedLabel = connId === 'push2'
      ? 'Push 2'
      : (connId === 'push3' ? 'Push 3' : 'Controller');

    btn.classList.toggle('is-hw-live', hwLive);
    btn.classList.toggle('on', menu.open || hwLive || !!st.mounted);
    btn.setAttribute('aria-haspopup', 'menu');
    btn.setAttribute('aria-expanded', String(!!menu.open));

    if (hwLive) {
      btn.appendChild(el('span', { className: 'cc-menu-live-dot', 'aria-hidden': 'true', text: '●' }));
      btn.appendChild(document.createTextNode(' ' + detectedLabel));
      const tip = 'Click to open ' + detectedLabel + ' Companion · Right-click for Controllers menu';
      btn.title = tip;
      btn.setAttribute('data-info', tip);
    } else {
      btn.appendChild(document.createTextNode('Controllers ▾'));
      const tip = 'Hardware control surfaces & MIDI controllers';
      btn.title = tip;
      btn.setAttribute('data-info', tip);
    }
  }

  function positionMenuPopover() {
    if (!menu.btnEl || !menu.popEl) return;
    const rect = typeof menu.btnEl.getBoundingClientRect === 'function'
      ? menu.btnEl.getBoundingClientRect()
      : { left: 16, top: 680, width: 110, height: 24 };
    const vw = typeof root.innerWidth === 'number' ? root.innerWidth : 1280;
    const vh = typeof root.innerHeight === 'number' ? root.innerHeight : 720;
    const popW = 310;
    const left = Math.max(8, Math.min(rect.left, vw - popW - 10));
    const bottom = Math.max(34, vh - rect.top + 8);
    menu.popEl.style.left = Math.round(left) + 'px';
    menu.popEl.style.bottom = Math.round(bottom) + 'px';
  }

  function renderMenuPopoverContents() {
    if (!menu.popEl) return;
    clearNode(menu.popEl);

    const extPorts = getExternalOnlyControllers();
    const push3Connected = st.hardwareConnected && st.hardwareKind !== 'push2';
    const push2Connected = st.hardwareConnected && st.hardwareKind === 'push2';
    const fpsTag = st.measuredFps > 0 ? (' · ' + Math.round(st.measuredFps) + ' FPS') : '';

    menu.popEl.appendChild(el('div', { className: 'cc-menu-sec-hdr', text: 'CONTROL SURFACES' }));

    // 1. Ableton Push 3
    menu.popEl.appendChild(
      el('button', {
        type: 'button',
        className: 'cc-menu-item' + (st.selectedController === 'push3' && st.mounted ? ' is-current' : ''),
        role: 'menuitem',
        'data-cc-action': 'open-push3',
        onclick: () => {
          closeMenu();
          open('push3');
        },
      },
        el('div', { className: 'cc-menu-item-main' },
          el('span', { className: 'cc-menu-item-title', text: 'Ableton Push 3' }),
          el('span', { className: 'cc-menu-item-sub', text: '960×160 LCD · 8 Touch Encoders · 64 MPE Pads' })
        ),
        el('span', {
          className: 'cc-menu-pill' + (push3Connected ? ' is-live' : ''),
          text: push3Connected ? ('● Connected' + fpsTag) : 'Virtual Preview',
        })
      )
    );

    // 2. Ableton Push 2
    menu.popEl.appendChild(
      el('button', {
        type: 'button',
        className: 'cc-menu-item' + (st.selectedController === 'push2' && st.mounted ? ' is-current' : ''),
        role: 'menuitem',
        'data-cc-action': 'open-push2',
        onclick: () => {
          closeMenu();
          open('push2');
        },
      },
        el('div', { className: 'cc-menu-item-main' },
          el('span', { className: 'cc-menu-item-title', text: 'Ableton Push 2' }),
          el('span', { className: 'cc-menu-item-sub', text: '960×160 USB LCD · 64 Pressure Pads · Touch Strip' })
        ),
        el('span', {
          className: 'cc-menu-pill' + (push2Connected ? ' is-live' : ''),
          text: push2Connected ? ('● Connected' + fpsTag) : 'Compatible',
        })
      )
    );

    // 3. External Knob / Pad Controller (USB / Push 3 Port 3)
    const extPortSummary = extPorts.length
      ? extPorts.slice(0, 2).map((p) => (p.connected ? '● ' : '○ ') + p.name).join(' · ')
      : 'LPD8 · nanoKONTROL2 · X-Touch Mini · Twister · Push 3 Port 3';

    menu.popEl.appendChild(
      el('button', {
        type: 'button',
        className: 'cc-menu-item' + (st.selectedController === 'external_midi' && st.mounted ? ' is-current' : ''),
        role: 'menuitem',
        'data-cc-action': 'open-external',
        onclick: () => {
          closeMenu();
          open('external_midi');
        },
      },
        el('div', { className: 'cc-menu-item-main' },
          el('span', { className: 'cc-menu-item-title', text: 'External Knob / Pad Controller' }),
          el('span', { className: 'cc-menu-item-sub', text: extPortSummary })
        ),
        el('span', {
          className: 'cc-menu-pill' + (extPorts.some((p) => p.connected) ? ' is-live' : ''),
          text: extPorts.length ? ('● ' + extPorts.length + ' Port' + (extPorts.length === 1 ? '' : 's')) : 'USB / Port 3',
        })
      )
    );

    // Any extra custom controllers registered via registerController()
    const extraKeys = Object.keys(CONTROLLERS).filter((k) => k !== 'push3' && k !== 'push2' && k !== 'external_midi');
    for (let i = 0; i < extraKeys.length; i++) {
      const cSpec = CONTROLLERS[extraKeys[i]];
      menu.popEl.appendChild(
        el('button', {
          type: 'button',
          className: 'cc-menu-item',
          role: 'menuitem',
          onclick: () => {
            closeMenu();
            open(cSpec.id);
          },
        },
          el('div', { className: 'cc-menu-item-main' },
            el('span', { className: 'cc-menu-item-title', text: cSpec.menuName || cSpec.name }),
            cSpec.subtitle ? el('span', { className: 'cc-menu-item-sub', text: cSpec.subtitle }) : null
          ),
          el('span', { className: 'cc-menu-pill', text: cSpec.defaultStatus || 'Ready' })
        )
      );
    }

    menu.popEl.appendChild(el('div', { className: 'cc-menu-sep', role: 'separator' }));
    menu.popEl.appendChild(el('div', { className: 'cc-menu-sec-hdr', text: 'QUICK SHORTCUTS' }));

    // Shortcut 1: Open Looper Station (opens Push 3 Looper when Push is connected!)
    menu.popEl.appendChild(
      el('button', {
        type: 'button',
        className: 'cc-menu-item cc-menu-shortcut',
        role: 'menuitem',
        'data-cc-action': 'looper',
        onclick: () => {
          closeMenu();
          const connId = getConnectedControllerId();
          if (connId === 'push3' || connId === 'push2') {
            open(connId, 'looper');
          } else if (typeof HX.setView === 'function') {
            HX.setView('looper');
          }
        },
      },
        el('span', { className: 'cc-menu-item-title', text: 'Open Looper Station' }),
        el('kbd', { className: 'cc-menu-kbd', text: 'Loop' })
      )
    );

    // Shortcut 2: Compact Floating LCD Peek (⌥⇧P)
    const peekOn = !!(HX.push3 && typeof HX.push3.isOpen === 'function' && HX.push3.isOpen());
    menu.popEl.appendChild(
      el('button', {
        type: 'button',
        className: 'cc-menu-item cc-menu-shortcut' + (peekOn ? ' is-current' : ''),
        role: 'menuitem',
        'data-cc-action': 'floating-lcd',
        onclick: () => {
          closeMenu();
          if (HX.push3 && typeof HX.push3.toggle === 'function') HX.push3.toggle();
        },
      },
        el('span', { className: 'cc-menu-item-title', text: (peekOn ? '✓ ' : '') + 'Compact Floating LCD Peek' }),
        el('kbd', { className: 'cc-menu-kbd', text: '⌥⇧P' })
      )
    );

    // Shortcut 3: MIDI Map Mode (⌘M)
    const midiMapOn = !!(HX.midiMap && typeof HX.midiMap.isMapMode === 'function' && HX.midiMap.isMapMode());
    menu.popEl.appendChild(
      el('button', {
        type: 'button',
        className: 'cc-menu-item cc-menu-shortcut' + (midiMapOn ? ' is-current' : ''),
        role: 'menuitem',
        'data-cc-action': 'midi-map',
        onclick: () => {
          closeMenu();
          triggerMidiMapMode();
        },
      },
        el('span', { className: 'cc-menu-item-title', text: (midiMapOn ? '✓ ' : '') + 'MIDI Map Mode' }),
        el('kbd', { className: 'cc-menu-kbd', text: '⌘M' })
      )
    );

    // Shortcut 4: Scan USB / MIDI
    menu.popEl.appendChild(
      el('button', {
        type: 'button',
        className: 'cc-menu-item cc-menu-shortcut',
        role: 'menuitem',
        'data-cc-action': 'scan-usb',
        onclick: async () => {
          await scanUsb();
          if (menu.open) renderMenuPopoverContents();
        },
      },
        el('span', { className: 'cc-menu-item-title', text: 'Scan USB / MIDI' }),
        el('kbd', { className: 'cc-menu-kbd', text: '↻' })
      )
    );
  }

  function openMenu() {
    if (!menu.btnEl || !menu.popEl) return;
    syncFromPush3Bridge();
    menu.open = true;
    renderMenuPopoverContents();
    positionMenuPopover();
    menu.popEl.hidden = false;
    syncMenuButtonUI();
    apiGet('/api/daw/push/status?since=0').then((res) => {
      if (res) ingestStatus(res);
    });
  }

  function closeMenu() {
    if (!menu.open && (!menu.popEl || menu.popEl.hidden)) return;
    menu.open = false;
    if (menu.popEl) menu.popEl.hidden = true;
    syncMenuButtonUI();
  }

  function toggleMenu() {
    if (menu.open) closeMenu();
    else openMenu();
    return menu.open;
  }

  function unmountMenu() {
    closeMenu();
    if (menu.btnEl && menu.onBtnClick) {
      menu.btnEl.removeEventListener('click', menu.onBtnClick);
    }
    if (menu.btnEl && menu.onBtnContextMenu) {
      menu.btnEl.removeEventListener('contextmenu', menu.onBtnContextMenu);
    }
    if (typeof document !== 'undefined') {
      if (menu.onDocPointer) document.removeEventListener('pointerdown', menu.onDocPointer);
      if (menu.onDocKey) document.removeEventListener('keydown', menu.onDocKey);
    }
    if (typeof root.removeEventListener === 'function' && menu.onResize) {
      root.removeEventListener('resize', menu.onResize);
    }
    if (typeof root.removeEventListener === 'function' && menu.onWinFocus) {
      root.removeEventListener('focus', menu.onWinFocus);
    }
    menu.onWinFocus = null;
    if (menu.unsubPushStatus) {
      try { menu.unsubPushStatus(); } catch (_) {}
      menu.unsubPushStatus = null;
    }
    if (st.menuPollTimer) {
      clearInterval(st.menuPollTimer);
      st.menuPollTimer = null;
    }
    if (menu.popEl && menu.popEl.parentNode) {
      menu.popEl.parentNode.removeChild(menu.popEl);
    }
    menu.btnEl = null;
    menu.popEl = null;
    menu.onBtnClick = null;
    menu.onBtnContextMenu = null;
    menu.onDocPointer = null;
    menu.onDocKey = null;
    menu.onResize = null;
  }

  function mountMenu(btnEl) {
    if (!btnEl) return null;
    if (menu.btnEl) unmountMenu();

    menu.btnEl = btnEl;
    btnEl.classList.add('cc-menu-btn');

    menu.popEl = el('div', {
      id: 'controllersMenuPop',
      className: 'cc-menu-pop',
      role: 'menu',
      'aria-label': 'Hardware Controllers Menu',
      hidden: true,
    });
    if (typeof document !== 'undefined' && document.body) {
      document.body.appendChild(menu.popEl);
    }

    menu.onBtnClick = (e) => {
      if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
      const connId = getConnectedControllerId();
      if (connId) {
        closeMenu();
        if (st.mounted && HX.S && HX.S.ui && HX.S.ui.view === 'controller') {
          close();
        } else {
          open(connId);
        }
        syncMenuButtonUI();
      } else {
        toggleMenu();
      }
    };
    menu.onBtnContextMenu = (e) => {
      if (e) {
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
      }
      toggleMenu();
    };
    btnEl.addEventListener('click', menu.onBtnClick);
    btnEl.addEventListener('contextmenu', menu.onBtnContextMenu);

    menu.onDocPointer = (e) => {
      if (!menu.open) return;
      const t = e && e.target;
      if (menu.popEl && typeof menu.popEl.contains === 'function' && menu.popEl.contains(t)) return;
      if (menu.btnEl && (t === menu.btnEl || (typeof menu.btnEl.contains === 'function' && menu.btnEl.contains(t)))) return;
      closeMenu();
    };
    menu.onDocKey = (e) => {
      if (menu.open && e && e.key === 'Escape' && !e.shiftKey) {
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
        closeMenu();
      }
    };
    menu.onResize = () => {
      if (menu.open) positionMenuPopover();
    };

    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      document.addEventListener('pointerdown', menu.onDocPointer);
      document.addEventListener('keydown', menu.onDocKey);
    }
    if (typeof root.addEventListener === 'function') {
      root.addEventListener('resize', menu.onResize);
    }

    if (typeof HX.on === 'function') {
      menu.unsubPushStatus = HX.on('push3_status', (data) => ingestStatus(data));
    }

    syncFromPush3Bridge();
    syncMenuButtonUI();

    // Initial passive hardware status check & gentle background presence monitor
    apiGet('/api/daw/push/status?since=0').then((res) => {
      if (res) ingestStatus(res);
    });
    if (!st.menuPollTimer) {
      st.menuPollTimer = setInterval(presencePollTick, MENU_POLL_MS);
    }
    /* back at the window (a controller may have been plugged in meanwhile): look right away */
    menu.onWinFocus = () => {
      if (st.mounted || !inDesktopApp()) return;
      if (typeof document !== 'undefined' && document.hidden) return;
      checkHardwarePresence(true);
    };
    if (typeof root.addEventListener === 'function') root.addEventListener('focus', menu.onWinFocus);

    return {
      open: openMenu,
      close: closeMenu,
      toggle: toggleMenu,
      unmount: unmountMenu,
      popoverEl: menu.popEl,
    };
  }

  /* ── First-Time Pad-Controller Looper Guided Tour ── */
  const _seenLooperToursMem = new Set();
  const looperTour = {
    open: false,
    phase: 'closed', // 'closed' | 'prompt' | 'steps'
    stepIdx: 0,
    controller: null,
    openedWhileConnected: false,
    overlayEl: null,
    highlightedEl: null,
    keyHandler: null,
  };

  function slugControllerKey(name) {
    return String(name || 'pad_controller')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^_+|_+$/g, '') || 'pad_controller';
  }

  function detectConnectedPadController() {
    if (st.hardwareConnected) {
      const kind = st.hardwareKind || detectPushKind(st.hardwareModel, st.controllers) || 'push3';
      if (kind === 'push2') {
        return { key: 'push2', family: 'push2', name: 'Ableton Push 2', padCount: 64 };
      }
      return { key: 'push3', family: 'push3', name: 'Ableton Push 3', padCount: 64 };
    }
    for (let i = 0; i < st.controllers.length; i++) {
      const c = st.controllers[i];
      if (!c || !c.connected) continue;
      const nm = String(c.name || '').trim();
      const low = nm.toLowerCase();
      if (low.includes('push 3')) return { key: 'push3', family: 'push3', name: 'Ableton Push 3', padCount: 64 };
      if (low.includes('push 2')) return { key: 'push2', family: 'push2', name: 'Ableton Push 2', padCount: 64 };
      if (c.hasPads || PAD_CONTROLLER_RE.test(nm)) {
        return { key: slugControllerKey(nm), family: 'pad_midi', name: nm || 'MIDI Pad Controller', padCount: Number(c.padCount || 16) };
      }
    }
    return null;
  }

  function hasSeenLooperTour(ctrlKey) {
    if (!ctrlKey) return false;
    if (_seenLooperToursMem.has(ctrlKey)) return true;
    return readLS(LS_LOOPER_TOUR_PREFIX + ctrlKey, '') === '1';
  }

  function markLooperTourSeen(ctrlKey) {
    if (!ctrlKey) return;
    _seenLooperToursMem.add(ctrlKey);
    writeLS(LS_LOOPER_TOUR_PREFIX + ctrlKey, '1');
  }

  function syncLooperTourConnectionState() {
    if (!looperTour.open) return;
    const liveCtrl = detectConnectedPadController();
    const tourKey = looperTour.controller && looperTour.controller.key;
    const tourFamily = looperTour.controller && looperTour.controller.family;
    const pushDisconnected = !st.hardwareConnected && (tourFamily === 'push3' || tourFamily === 'push2');
    const controllerGone = !liveCtrl || (tourKey && liveCtrl.key !== tourKey);
    if ((looperTour.openedWhileConnected || looperTour.phase === 'prompt') && (pushDisconnected || controllerGone)) {
      closeLooperTour(false);
    }
  }

  function buildLooperTourSteps(ctrl) {
    const c = ctrl || { family: 'push3', name: 'Ableton Push 3' };
    if (c.family === 'push3') {
      return [
        {
          title: 'Loop Slots on Row 8 (L1–L8)',
          target: '.cc-pad-grid',
          badge: 'Step 1 of 5 · Loop Controls',
          body: 'Tap any top-row pad on Push 3 to Record, Play, or Overdub. Double-tap to Stop, or hold briefly to Clear. Row 7 arms loops, Row 6 mutes tracks, and Row 5 picks loop length (1B–8B).',
        },
        {
          title: 'First-Hit Armed Recording & Playable Pads',
          target: '.cc-pad-grid',
          badge: 'Step 2 of 5 · Drums, Synths & Inputs',
          body: 'Choose Drums, Bass, Lead, Pad, or Audio Inputs (IN 1 / IN 2) on Row 4. When a loop is armed, recording begins automatically the moment you hit your first pad and locks straight into smooth, click-free looping.',
        },
        {
          title: 'Scroll Wheel Presets, Scale & Up to 32 Tracks',
          target: '.cc-looper-bar',
          badge: 'Step 3 of 5 · Sounds & Expansion',
          body: 'Twist Push 3’s left scroll wheel to browse 40 synth patches and 10 MPE drum kits on the fly. Press Scale to choose your key right on Push 3’s screen, and press Page Right to expand up to 32 live audio tracks.',
        },
        {
          title: 'Per-Track Smart FX & Master Session DJ FX',
          target: '[data-looper-track-fx], .cc-looper-bar',
          badge: 'Step 4 of 5 · Live FX',
          body: 'Press Add Device on Push 3 (or click Track FX) for 8 one-knob Smart FX on the selected loop. Press Master (or click Master DJ FX) for full-session club Filter, Reverb, Delay, Pump, Trance Gate, and instant DROP!.',
        },
        {
          title: 'Instant Undo, Rec → Arrange & Autosave',
          target: '.cc-looper-bar',
          badge: 'Step 5 of 5 · Stage Safety',
          body: 'Tap Undo on Push 3 or Row 5 anytime to restore a cleared loop or Clear All. Enable Rec → Arrange to record your whole live loop set to the timeline — your session autosaves continuously.',
        },
      ];
    }
    if (c.family === 'push2') {
      return [
        {
          title: 'Loop Slots on Row 8 (L1–L8)',
          target: '.cc-pad-grid',
          badge: 'Step 1 of 5 · Loop Controls',
          body: 'Tap top-row pads on Push 2 to Record, Play, or Overdub, double-tap to Stop, and hold briefly to Clear. Row 7 arms slots, Row 6 mutes, and Row 5 picks your bar length.',
        },
        {
          title: 'Drums, Synths & First-Hit Recording',
          target: '.cc-pad-grid',
          badge: 'Step 2 of 5 · Playable Pads',
          body: 'Pick Drums, Bass, Lead, Pad, or live Audio Inputs on Row 4. With Arm Loop enabled, hit any velocity/aftertouch pad on Push 2 to start recording right on your first strike.',
        },
        {
          title: 'Presets, Scale & Multi-Track Expansion',
          target: '.cc-looper-bar',
          badge: 'Step 3 of 5 · Sounds & Tracks',
          body: 'Pick from 10 drum kits and 40 synth patches from the Looper bar or encoders, press Scale to lock pads into key, and press Page Right to unlock up to 32 tracks.',
        },
        {
          title: 'Per-Track Smart FX & Master DJ FX',
          target: '[data-looper-track-fx], .cc-looper-bar',
          badge: 'Step 4 of 5 · Live FX',
          body: 'Press Add Device for 8 Smart FX knobs per loop track, or Master for full-session DJ FX sweeps and instant DROP! — all displayed live on Push 2’s screen.',
        },
        {
          title: 'Undo, Record to Arrangement & Autosave',
          target: '.cc-looper-bar',
          badge: 'Step 5 of 5 · Stage Safety',
          body: 'Every loop clear is protected by instant Undo, Rec → Arrange captures your live performance to the timeline, and your loops autosave automatically.',
        },
      ];
    }
    return [
      {
        title: 'Using Your ' + c.name + ' Pads in Looper Mode',
        target: '.cc-pad-grid, .lp-grid',
        badge: 'Step 1 of 5 · Loop Triggers',
        body: 'Trigger loop slots directly from your ' + c.name + ' pads (or click L1–L8): tap to Record, Play, or Overdub, double-tap to Stop, and hold briefly to Clear.',
      },
      {
        title: 'Switch Instruments & Audio Inputs',
        target: '.cc-looper-bar, .lp-console',
        badge: 'Step 2 of 5 · Live Sources',
        body: 'Switch between built-in Drum Kits, 40 Synth patches, and external Audio Inputs (IN 1 / IN 2). With First-Hit Arm on, striking your first pad starts recording cleanly on the beat.',
      },
      {
        title: 'Add Tracks & Pick Sounds',
        target: '.cc-looper-bar, .lp-console',
        badge: 'Step 3 of 5 · Expansion',
        body: 'Choose kits and synth patches from the Looper bar, set your key and scale, and click +Track anytime to expand up to 32 synchronized loop tracks.',
      },
      {
        title: 'Per-Track Smart FX & Master Session DJ FX',
        target: '[data-looper-track-fx], .cc-looper-bar, .lp-console',
        badge: 'Step 4 of 5 · Live FX',
        body: 'Open Track FX for 8 one-knob Smart FX on any loop, or Master DJ FX for full-session Filter, Reverb, Delay, Pump, Trance Gate, and DROP! — and map any hardware knob with MIDI Learn.',
      },
      {
        title: 'Undo Protection & Crash-Safe Autosave',
        target: '.cc-looper-bar, .lp-console',
        badge: 'Step 5 of 5 · Stage Safety',
        body: 'Click Undo anytime to restore an accidentally deleted loop, toggle Rec → Arrange to print your set straight to Arrangement view, and count on automatic session autosave.',
      },
    ];
  }

  function clearLooperTourHighlight() {
    if (looperTour.highlightedEl && looperTour.highlightedEl.classList) {
      looperTour.highlightedEl.classList.remove('cc-tour-highlight');
    }
    looperTour.highlightedEl = null;
  }

  function applyLooperTourHighlight(selector) {
    clearLooperTourHighlight();
    if (!selector || typeof document === 'undefined') return;
    const scope = st.rootEl || document;
    const target = typeof scope.querySelector === 'function' ? scope.querySelector(selector) : null;
    if (target && target.classList) {
      target.classList.add('cc-tour-highlight');
      looperTour.highlightedEl = target;
    }
  }

  function closeLooperTour(markSeen) {
    if (markSeen && looperTour.controller && looperTour.controller.key) {
      markLooperTourSeen(looperTour.controller.key);
    }
    clearLooperTourHighlight();
    if (looperTour.keyHandler && typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
      document.removeEventListener('keydown', looperTour.keyHandler);
    }
    looperTour.keyHandler = null;
    if (looperTour.overlayEl && looperTour.overlayEl.parentNode) {
      looperTour.overlayEl.parentNode.removeChild(looperTour.overlayEl);
    }
    looperTour.overlayEl = null;
    looperTour.open = false;
    looperTour.openedWhileConnected = false;
    looperTour.phase = 'closed';
  }

  function renderLooperTourCard() {
    if (typeof document === 'undefined' || !document.body) return null;
    if (looperTour.overlayEl && looperTour.overlayEl.parentNode) {
      looperTour.overlayEl.parentNode.removeChild(looperTour.overlayEl);
    }
    const ctrl = looperTour.controller || { key: 'push3', family: 'push3', name: 'Ableton Push 3' };
    const steps = buildLooperTourSteps(ctrl);

    let card;
    if (looperTour.phase === 'prompt') {
      clearLooperTourHighlight();
      card = el('div', {
        className: 'cc-tour-card',
        role: 'dialog',
        'aria-modal': 'false',
        'aria-label': 'Looper Mode Guided Tour for ' + ctrl.name,
        'data-looper-tour-phase': 'prompt',
        'data-looper-tour-controller': ctrl.key,
      },
        el('div', { className: 'cc-tour-head' },
          el('span', { className: 'cc-tour-badge', text: '● CONNECTED · ' + ctrl.name }),
          el('button', {
            type: 'button',
            className: 'cc-tour-close',
            'aria-label': 'Dismiss guided tour prompt',
            text: '×',
            onclick: () => closeLooperTour(true),
          })
        ),
        el('h3', { className: 'cc-tour-title', text: 'Welcome to Looper Mode on ' + ctrl.name }),
        el('p', {
          className: 'cc-tour-body',
          text: 'First time looping with your ' + ctrl.name + '? Take a quick 5-step guided tour showing how your controller’s pads, knobs, and buttons work in Looper Mode.',
        }),
        el('div', { className: 'cc-tour-actions' },
          el('button', {
            type: 'button',
            className: 'cc-btn',
            'data-looper-tour-dismiss': 'true',
            text: 'Not Now',
            onclick: () => closeLooperTour(true),
          }),
          el('button', {
            type: 'button',
            className: 'cc-btn is-active',
            'data-looper-tour-start': 'true',
            text: 'Start Guided Tour',
            onclick: () => {
              looperTour.phase = 'steps';
              looperTour.stepIdx = 0;
              renderLooperTourCard();
            },
          })
        )
      );
    } else {
      const idx = clamp(looperTour.stepIdx, 0, steps.length - 1);
      looperTour.stepIdx = idx;
      const step = steps[idx];
      applyLooperTourHighlight(step.target);
      const isLast = idx >= steps.length - 1;
      card = el('div', {
        className: 'cc-tour-card is-stepping',
        role: 'dialog',
        'aria-modal': 'false',
        'aria-label': ctrl.name + ' Looper Tour — ' + step.title,
        'data-looper-tour-phase': 'steps',
        'data-looper-tour-step': String(idx + 1),
        'data-looper-tour-controller': ctrl.key,
      },
        el('div', { className: 'cc-tour-head' },
          el('span', { className: 'cc-tour-badge', text: ctrl.name + ' · ' + step.badge }),
          el('button', {
            type: 'button',
            className: 'cc-tour-close',
            'aria-label': 'Close guided tour',
            text: '×',
            onclick: () => closeLooperTour(true),
          })
        ),
        el('h3', { className: 'cc-tour-title', text: step.title }),
        el('p', { className: 'cc-tour-body', text: step.body }),
        el('div', { className: 'cc-tour-actions' },
          el('span', { className: 'cc-tour-progress', text: (idx + 1) + ' / ' + steps.length }),
          el('div', { className: 'cc-tour-nav' },
            el('button', {
              type: 'button',
              className: 'cc-btn',
              'data-looper-tour-prev': 'true',
              disabled: idx === 0,
              text: 'Back',
              onclick: () => {
                if (looperTour.stepIdx > 0) {
                  looperTour.stepIdx -= 1;
                  renderLooperTourCard();
                }
              },
            }),
            el('button', {
              type: 'button',
              className: 'cc-btn is-active',
              'data-looper-tour-next': 'true',
              text: isLast ? 'Done' : 'Next',
              onclick: () => {
                if (isLast) {
                  closeLooperTour(true);
                } else {
                  looperTour.stepIdx += 1;
                  renderLooperTourCard();
                }
              },
            })
          )
        )
      );
    }

    const wrap = el('div', { className: 'cc-tour-layer', 'data-looper-tour-layer': 'true' }, card);
    document.body.appendChild(wrap);
    looperTour.overlayEl = wrap;
    looperTour.open = true;

    if (!looperTour.keyHandler && typeof document.addEventListener === 'function') {
      looperTour.keyHandler = (e) => {
        if (!e || e.defaultPrevented) return;
        if (e.key === 'Escape' && !e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey && looperTour.open) {
          if (typeof e.preventDefault === 'function') e.preventDefault();
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
          closeLooperTour(true);
        }
      };
      document.addEventListener('keydown', looperTour.keyHandler);
    }
    return wrap;
  }

  function maybePromptLooperTour(force) {
    if (looperTour.open) return false;
    const ctrl = detectConnectedPadController();
    if (!ctrl) return false;
    if (!force && hasSeenLooperTour(ctrl.key)) return false;
    looperTour.controller = ctrl;
    looperTour.openedWhileConnected = true;
    looperTour.phase = 'prompt';
    looperTour.stepIdx = 0;
    renderLooperTourCard();
    return true;
  }

  function startLooperTour(controllerOverride) {
    const detected = detectConnectedPadController();
    let ctrl = controllerOverride || detected;
    if (!ctrl) {
      const sel = CONTROLLERS[st.selectedController] || CONTROLLERS.push3;
      ctrl = {
        key: sel.id || 'push3',
        family: sel.id === 'push2' ? 'push2' : (sel.id === 'push3' ? 'push3' : 'pad_midi'),
        name: sel.name || 'Ableton Push 3',
        padCount: sel.hasPads ? 64 : 16,
      };
    }
    looperTour.controller = ctrl;
    looperTour.openedWhileConnected = !!(detected && (!controllerOverride || detected.key === ctrl.key));
    looperTour.phase = 'steps';
    looperTour.stepIdx = 0;
    renderLooperTourCard();
    return true;
  }

  function getLooperTourState() {
    return {
      open: !!looperTour.open,
      phase: looperTour.phase,
      stepIdx: looperTour.stepIdx,
      controller: looperTour.controller ? Object.assign({}, looperTour.controller) : null,
    };
  }

  /* ── Public API: window.HX.controllerCompanion ── */
  HX.controllerCompanion = {
    CONTROLLERS,
    PUSH_LAYOUTS,
    LIVE_SOURCES,
    MPE_DRUM_KITS,
    EXTERNAL_PROFILES,
    PHYSICAL_BUTTONS,
    mount,
    unmount,
    isMounted: () => st.mounted,
    selectController,
    getSelectedController: () => st.selectedController,
    setPushLayout,
    getLayout: () => st.layout,
    openLayoutMenu,
    closeLayoutMenu,
    toggleLayoutMenu,
    selectLiveSource,
    applyLiveRig,
    selectDrumKit,
    selectMpeSynthPatch,
    openDrumEditor,
    setDrumEditorPage,
    closeDrumEditor,
    registerController,
    open,
    close,
    setMode,
    toggleLooperLcd,
    pageLooperTracks,
    getConnectedControllerId,
    detectConnectedPadController,
    maybePromptLooperTour,
    startLooperTour,
    closeLooperTour,
    getLooperTourState,
    mountMenu,
    unmountMenu,
    openMenu,
    closeMenu,
    toggleMenu,
    scanUsb,
    syncStatus: ingestStatus,
    refresh: () => {
      syncFromPush3Bridge();
      syncMenuButtonUI();
      syncLooperTourConnectionState();
      if (st.mounted) {
        syncSurfaceUI();
        if (st.mode === 'looper') maybePromptLooperTour();
      }
    },
    getState: () => ({
      selectedController: st.selectedController,
      mounted: st.mounted,
      hardwareConnected: st.hardwareConnected,
      hardwareModel: st.hardwareModel,
      hardwareKind: st.hardwareKind,
      measuredFps: st.measuredFps,
      mode: st.mode,
      layout: st.layout,
      liveSource: st.liveSource,
      drumKit: st.drumKit,
      drumEditor: Object.assign({}, st.drumEditor),
      mpeScale: Object.assign({}, st.mpeScale),
      mpeSynthPatch: st.mpeSynthPatch,
      mpeSynthCategory: st.mpeSynthCategory,
      attachedCanvas: !!st.attachedCanvas,
      autoSwitch: st.autoSwitch,
      pedalboardView: st.pedalboardView,
      optionsOpen: st.optionsOpen,
      parallelSplit: st.parallelSplit,
      showLooperLcd: !!st.showLooperLcd,
      extBank: st.extBank,
      extProfile: st.extProfile,
      extTarget: st.extTarget,
      menuOpen: menu.open,
      controllers: st.controllers.map((c) => Object.assign({}, c)),
    }),
  };
})();
