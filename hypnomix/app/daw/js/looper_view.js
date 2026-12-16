/* HypnoMix Studio · Hardware Loop Station Console UI (window.HX.looperView)
 * Boss RC-505 × TC Ditto ergonomics: 8 tactile circular loop wheels (2×4),
 * live 64-bin circular waveforms, spinning bar-phase progress rings,
 * 650ms hold-to-delete crimson countdown ring, <=320ms double-tap stop,
 * Grid vs Freeform master-cycle timing engine + non-bleeding metronome,
 * Per-Slot Zero-Bleed Source Badges & 1-Click Live Rig Preset,
 * 1-Tap Live Performance Switcher Bar ([DRUMS][BASS][LEAD][PAD][STR/KEY][IN 1][IN 2][ST 1+2]),
 * 24-Pad 3D MPE Drum Kit & Scale-Locked 20-Patch MPE Synth Keyboard,
 * and 450ms Click-and-Hold Inline Drum Pad Sound Editor mirrored to Push 3 LCD.
 * Strict CSP safe: createElement + addEventListener DOM construction only.
 */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const HOLD_DELETE_MS = 650;
  const HOLD_GRACE_MS = 120;
  const HOLD_EDIT_DRUM_MS = 450;
  const MPE_DRAG_CANCEL_PX = 14;
  const DOUBLE_TAP_MS = 320;
  const STATUS_POLL_MS = 900;
  const LOCAL_SYNC_GUARD_MS = 650;

  const STATE_COLORS = {
    empty:       { ring: '#3a4458', glow: 'rgba(120, 140, 175, 0.16)', text: '#8d99ae', label: 'EMPTY',   hub: 'TAP TO REC' },
    armed:       { ring: '#f43a44', glow: 'rgba(244, 58, 68, 0.42)',   text: '#ff8088', label: 'ARMED',   hub: 'ARMED' },
    recording:   { ring: '#f43a44', glow: 'rgba(244, 58, 68, 0.56)',   text: '#ff6c75', label: 'REC',     hub: 'REC' },
    playing:     { ring: '#3ae47a', glow: 'rgba(58, 228, 122, 0.46)',  text: '#67f29d', label: 'PLAY',    hub: 'PLAY' },
    overdubbing: { ring: '#f8a22a', glow: 'rgba(248, 162, 42, 0.52)',  text: '#ffc266', label: 'OVERDUB', hub: 'OVERDUB' },
    stopped:     { ring: '#4888f6', glow: 'rgba(72, 136, 246, 0.34)',  text: '#82b4ff', label: 'STOPPED', hub: 'STOPPED' },
    muted:       { ring: '#4888f6', glow: 'rgba(72, 136, 246, 0.28)',  text: '#7aa9f5', label: 'MUTED',   hub: 'MUTED' },
  };

  const HEADER_INPUT_ITEMS = [
    { id: 'drums',      label: 'Drums',      tip: '24-Pad MPE Drum Kit bus (zero bleed)' },
    { id: 'synth',      label: 'MPE Synth',  tip: '40-Patch MPE & Classic Synth bus (zero bleed)' },
    { id: 'input_1',    label: 'Input 1',    tip: 'Mono Channel 0 from audio interface' },
    { id: 'input_2',    label: 'Input 2',    tip: 'Mono Channel 1 (Push 3 Audio Input 2)' },
    { id: 'stereo_1_2', label: 'Stereo 1+2', tip: 'Stereo Channels 0 + 1' },
    { id: 'all',        label: 'All Mix',    tip: 'Sum Drums + Synth + Audio Input' },
  ];

  const SLOT_SOURCE_ITEMS = [
    { id: 'follow',     short: 'Flw', badge: 'FOLLOW' },
    { id: 'drums',      short: 'Drm', badge: 'DRUMS' },
    { id: 'synth',      short: 'Syn', badge: 'SYNTH' },
    { id: 'input_1',    short: 'In1', badge: 'IN 1' },
    { id: 'input_2',    short: 'In2', badge: 'IN 2' },
    { id: 'stereo_1_2', short: 'St',  badge: 'ST 1+2' },
    { id: 'all',        short: 'All', badge: 'ALL' },
  ];

  const PERF_SWITCHER_TABS = [
    { id: 'drums',        label: 'DRUMS',   kind: 'drums', src: 'drums',      badge: 'DRUMS' },
    { id: 'bass',         label: 'BASS',    kind: 'synth', src: 'synth',      badge: 'BASS',    category: 'bass' },
    { id: 'lead',         label: 'LEAD',    kind: 'synth', src: 'synth',      badge: 'LEAD',    category: 'lead' },
    { id: 'pad',          label: 'PAD',     kind: 'synth', src: 'synth',      badge: 'PAD',     category: 'pad' },
    { id: 'strings_keys', label: 'STR/KEY', kind: 'synth', src: 'synth',      badge: 'STR/KEY', category: 'strings_keys' },
    { id: 'input_1',      label: 'IN 1',    kind: 'audio', src: 'input_1',    badge: 'IN 1' },
    { id: 'input_2',      label: 'IN 2',    kind: 'audio', src: 'input_2',    badge: 'IN 2' },
    { id: 'stereo_1_2',   label: 'ST 1+2',  kind: 'audio', src: 'stereo_1_2', badge: 'ST 1+2' },
  ];

  const KIT_PRESETS = [
    { id: 'modern_club',         label: 'Modern Club' },
    { id: 'trap_808',            label: 'Trap 808' },
    { id: 'organic_lofi',        label: 'Organic Lo-Fi' },
    { id: 'industrial_tech',     label: 'Industrial Tech' },
    { id: 'classic_909_trance',  label: 'Classic 909 Trance [Classic]' },
    { id: 'classic_808_electro', label: 'Classic 808 Electro [Classic]' },
    { id: 'deep_house_groove',   label: 'Deep House Groove [Classic]' },
    { id: 'liquid_dnb_break',    label: 'Liquid DnB Break' },
    { id: 'psytrance_punch',     label: 'Psytrance Punch [Classic]' },
    { id: 'synthwave_linn',      label: 'Synthwave Linn [Classic]' },
  ];

  const BAR_OPTIONS = [
    { value: 1, label: '1B' },
    { value: 2, label: '2B' },
    { value: 4, label: '4B' },
    { value: 8, label: '8B' },
  ];

  const QUANTIZE_OPTIONS = ['Off', '1 Beat', '1 Bar'];
  const SPEED_CYCLE = [0.5, 1, 2];

  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const SCALE_DEFS = {
    minor:      { label: 'Minor',      intervals: [0, 2, 3, 5, 7, 8, 10] },
    major:      { label: 'Major',      intervals: [0, 2, 4, 5, 7, 9, 11] },
    dorian:     { label: 'Dorian',     intervals: [0, 2, 3, 5, 7, 9, 10] },
    phrygian:   { label: 'Phrygian',   intervals: [0, 1, 3, 5, 7, 8, 10] },
    pentatonic_minor: { label: 'Pent Minor', intervals: [0, 3, 5, 7, 10] },
    blues:            { label: 'Blues',      intervals: [0, 3, 5, 6, 7, 10] },
    harmonic_minor:   { label: 'Harm Minor', intervals: [0, 2, 3, 5, 7, 8, 11] },
  };

  /* ── Fallback 20-Patch MPE Synth Catalog (5 patches × 4 categories, mirrors HX.mpeSynth) ── */
  const FALLBACK_SYNTH_PATCHES = {
    bass: [
      { id: 'bass_sub808',  name: '808 Glide Sub',    category: 'bass' },
      { id: 'bass_reese',   name: 'Hypno Reese',      category: 'bass' },
      { id: 'bass_acid',    name: '303 Acid Squelch', category: 'bass' },
      { id: 'bass_moog',    name: 'Analog Punch Bass',category: 'bass' },
      { id: 'bass_fm_donk', name: 'FM Deep House',    category: 'bass' },
    ],
    lead: [
      { id: 'lead_supersaw',name: 'Trance Supersaw',  category: 'lead' },
      { id: 'lead_mono',    name: 'Warm Mono Glide',  category: 'lead' },
      { id: 'lead_pluck',   name: 'Crystal MPE Pluck',category: 'lead' },
      { id: 'lead_brass',   name: 'Cyber Brass Lead', category: 'lead' },
      { id: 'lead_bell',    name: 'Glass FM Bell',    category: 'lead' },
    ],
    pad: [
      { id: 'pad_warm',     name: 'Velvet Analog Pad',category: 'pad' },
      { id: 'pad_shimmer',  name: 'Nebula Shimmer',   category: 'pad' },
      { id: 'pad_choir',    name: 'Ethereal Choir',   category: 'pad' },
      { id: 'pad_tape',     name: 'Lo-Fi Tape Swell', category: 'pad' },
      { id: 'pad_drone',    name: 'Hypnotic Drone',   category: 'pad' },
    ],
    strings_keys: [
      { id: 'sk_rhodes',    name: 'Warm Suitcase EP', category: 'strings_keys' },
      { id: 'sk_wurlitzer', name: 'Vintage Reed Keys',category: 'strings_keys' },
      { id: 'sk_strings',   name: 'Solina Ensemble',  category: 'strings_keys' },
      { id: 'sk_organ',     name: 'Soul Drawbar Org', category: 'strings_keys' },
      { id: 'sk_piano',     name: 'Felt Studio Grand',category: 'strings_keys' },
    ],
  };

  /* ── Fallback 24-Pad MPE Drum Kit (matches HX.mpeDrums.PADS 1:1) ── */
  const FALLBACK_DRUM_PADS = [
    { id: 'hat_closed',    row: 2, col: 0, label: 'CH HAT',   category: 'acc',   color: 'cyan' },
    { id: 'hat_open',      row: 2, col: 1, label: 'OP HAT',   category: 'acc',   color: 'teal' },
    { id: 'micro_click',   row: 2, col: 2, label: 'CLICK',    category: 'acc',   color: 'white' },
    { id: 'shaker',        row: 2, col: 3, label: 'SHAKER',   category: 'acc',   color: 'emerald' },
    { id: 'tambourine',    row: 2, col: 4, label: 'TAMB',     category: 'acc',   color: 'lime' },
    { id: 'woodblock',     row: 2, col: 5, label: 'WOODBLK',  category: 'acc',   color: 'cobalt' },
    { id: 'cowbell',       row: 2, col: 6, label: 'COWBELL',  category: 'acc',   color: 'violet' },
    { id: 'crash_ride',    row: 2, col: 7, label: 'CRASH',    category: 'acc',   color: 'yellow' },
    { id: 'snare_crisp',   row: 1, col: 0, label: 'CRISP SN', category: 'snare', color: 'amber' },
    { id: 'snare_909',     row: 1, col: 1, label: '909 SN',   category: 'snare', color: 'amber' },
    { id: 'clap_fat',      row: 1, col: 2, label: 'FAT CLAP', category: 'snare', color: 'orange' },
    { id: 'rimshot',       row: 1, col: 3, label: 'RIMSHOT',  category: 'snare', color: 'yellow' },
    { id: 'sidestick',     row: 1, col: 4, label: 'SIDESTK',  category: 'snare', color: 'brass' },
    { id: 'snare_trap',    row: 1, col: 5, label: 'TRAP SN',  category: 'snare', color: 'magenta' },
    { id: 'snare_lofi',    row: 1, col: 6, label: 'LOFI SN',  category: 'snare', color: 'amber' },
    { id: 'snap_noise',    row: 1, col: 7, label: 'SNAP',     category: 'snare', color: 'pink' },
    { id: 'kick_808',      row: 0, col: 0, label: '808 SUB',  category: 'kick',  color: 'crimson' },
    { id: 'kick_punch',    row: 0, col: 1, label: 'PUNCH BD', category: 'kick',  color: 'crimson' },
    { id: 'kick_909',      row: 0, col: 2, label: '909 KICK', category: 'kick',  color: 'red' },
    { id: 'kick_acoustic', row: 0, col: 3, label: 'ACOUSTIC', category: 'kick',  color: 'orange' },
    { id: 'kick_dist',     row: 0, col: 4, label: 'DIST BD',  category: 'kick',  color: 'crimson' },
    { id: 'kick_sub',      row: 0, col: 5, label: 'SUB THMP', category: 'kick',  color: 'red' },
    { id: 'kick_lofi',     row: 0, col: 6, label: 'LOFI BD',  category: 'kick',  color: 'amber' },
    { id: 'kick_tech',     row: 0, col: 7, label: 'TECH BD',  category: 'kick',  color: 'orange' },
  ];

  /* ── 3-Page Drum Pad Sound Editor Specification (8 real-time params per page, physical units matching mpe_drums.js & push3_midi.py) ── */
  const DRUM_EDITOR_PAGES = [
    {
      id: 0,
      label: '1: Tone & Env',
      params: [
        { key: 'tune',        label: 'Tune',        min: -24,  max: 24,    step: 0.5, def: 0,    unit: 'st' },
        { key: 'decay',       label: 'Decay',       min: 20,   max: 2000,  step: 5,   def: 420,  unit: 'ms' },
        { key: 'punch',       label: 'Punch',       min: 0,    max: 100,   step: 1,   def: 50,   unit: '%' },
        { key: 'filter_freq', label: 'Filter Freq', min: 80,   max: 18000, step: 10,  def: 12000,unit: 'Hz' },
        { key: 'filter_res',  label: 'Filter Res',  min: 0,    max: 100,   step: 1,   def: 18,   unit: '%' },
        { key: 'drive',       label: 'Drive',       min: 0,    max: 100,   step: 1,   def: 20,   unit: '%' },
        { key: 'tone',        label: 'Tone',        min: -100, max: 100,   step: 1,   def: 0,    unit: '%' },
        { key: 'level',       label: 'Level',       min: 0,    max: 125,   step: 1,   def: 100,  unit: '%' },
      ],
    },
    {
      id: 1,
      label: '2: Drum Buss & FX',
      params: [
        { key: 'boom',        label: 'Boom',        min: 0,    max: 100, step: 1, def: 0,   unit: '%' },
        { key: 'damp',        label: 'Damp',        min: 0,    max: 100, step: 1, def: 15,  unit: '%' },
        { key: 'snap',        label: 'Snap',        min: 0,    max: 100, step: 1, def: 25,  unit: '%' },
        { key: 'pitch_env',   label: 'Pitch Env',   min: 0,    max: 100, step: 1, def: 40,  unit: '%' },
        { key: 'crush',       label: 'Crush',       min: 0,    max: 100, step: 1, def: 0,   unit: '%' },
        { key: 'reverb_send', label: 'Reverb',      min: 0,    max: 100, step: 1, def: 10,  unit: '%' },
        { key: 'delay_send',  label: 'Delay',       min: 0,    max: 100, step: 1, def: 0,   unit: '%' },
        { key: 'pan',         label: 'Pan',         min: -100, max: 100, step: 1, def: 0,   unit: 'pan' },
      ],
    },
    {
      id: 2,
      label: '3: MPE & Morph',
      params: [
        { key: 'mpe_pitch',   label: 'MPE Pitch',   min: 0, max: 24,  step: 1, def: 12, unit: 'st' },
        { key: 'mpe_timbre',  label: 'MPE Timbre',  min: 0, max: 100, step: 1, def: 80, unit: '%' },
        { key: 'mpe_press',   label: 'MPE Press',   min: 0, max: 100, step: 1, def: 80, unit: '%' },
        { key: 'vel_sens',    label: 'Vel Sens',    min: 0, max: 100, step: 1, def: 85, unit: '%' },
        { key: 'choke',       label: 'Choke',       min: 0, max: 3,   step: 1, def: 0,  unit: 'choke' },
        { key: 'width',       label: 'Width',       min: 0, max: 100, step: 1, def: 30, unit: '%' },
        { key: 'hypno_morph', label: 'Hypno Morph', min: 0, max: 100, step: 1, def: 0,  unit: '%' },
        { key: 'reset',       label: 'Reset Pad',   action: true },
      ],
    },
  ];

  const CHOKE_LABELS = ['Off', 'Hats', 'Kit A', 'Kit B'];

  function formatParamVal(spec, val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return '—';
    if (spec.unit === 'st') return (spec.min < 0 && n > 0 ? '+' : '') + (Math.abs(n % 1) < 0.05 ? Math.round(n) : n.toFixed(1)) + ' st';
    if (spec.unit === 'ms') return Math.round(n) + ' ms';
    if (spec.unit === 'Hz') return n >= 1000 ? (n / 1000).toFixed(1) + ' kHz' : Math.round(n) + ' Hz';
    if (spec.unit === 'choke') return CHOKE_LABELS[Math.max(0, Math.min(3, Math.round(n)))] || 'Off';
    if (spec.unit === 'pan') {
      if (Math.abs(n) < 2) return 'C';
      return (n < 0 ? 'L' : 'R') + Math.round(Math.abs(n));
    }
    return Math.round(n) + '%';
  }

  /* ── Safe CSP DOM Builder ── */
  function el(tag, attrs, ...kids) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false || k === 'html') continue;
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
        } else if (k === 'value') {
          node.value = String(v);
        } else {
          node.setAttribute(k, v === true ? '' : String(v));
        }
      }
    }
    for (const k of kids.flat()) {
      if (k != null && k !== false) {
        node.append(k.nodeType ? k : document.createTextNode(String(k)));
      }
    }
    return node;
  }

  function clamp(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return n < lo ? lo : n > hi ? hi : n;
  }

  function nowMs() {
    if (typeof performance !== 'undefined' && typeof performance.now === 'function') return performance.now();
    return Date.now();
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

  function formatSpeed(sp) {
    if (sp === 0.5) return '½×';
    if (sp === 2) return '2×';
    return '1×';
  }

  function createLooperView() {
    let host = null;
    let rootEl = null;
    let mounted = false;
    let rafId = null;
    let pollTimer = null;
    let deckFitObserver = null;
    let unsubAudio = null;
    let unsubInput = null;
    let unsubDrum = null;
    let unsubSynth = null;
    let unsubApp = [];
    let visibilityHandler = null;
    let keyHandler = null;
    let lastEventSeq = 0;
    let dockOpen = true;

    // Performance dock & synth keyboard state
    const perf = {
      activeTab: 'drums', // 'drums' | 'bass' | 'lead' | 'pad' | 'strings_keys' | 'input_1' | 'input_2' | 'stereo_1_2'
      padMode: 'drums',   // 'drums' | 'synth'
      kitId: 'modern_club',
      synthCategory: 'bass',
      categoryPatchIdx: { bass: 0, lead: 0, pad: 0, strings_keys: 0 },
      patchId: 'bass_sub808',
      patchName: '808 Glide Sub',
      rootNote: 9, // A
      scaleKey: 'minor',
      inKey: true,
      octave: 3,
      liveRigFlashUntil: 0,
    };

    // Inline Drum Pad Sound Editor state
    const editor = {
      open: false,
      padId: 'kick_808',
      padLabel: '808 SUB',
      row: 0,
      col: 0,
      page: 0,
      localParams: {},
    };

    // Hardware auto-detection state
    const hw = {
      pushConnected: false,
      pushModel: '',
      pushFps: 0,
      externalController: false,
      externalControllerName: '',
      webMidiChecked: false,
    };

    // UI references
    const ui = {
      hwPillsWrap: null,
      globalInputBtns: {},
      deviceSelect: null,
      monitorBtn: null,
      inputStatusBadge: null,
      vuCanvas: null,
      timingGridBtn: null,
      timingFreeBtn: null,
      timingBadge: null,
      metronomeBtn: null,
      cycleRecPlayBtn: null,
      cycleRecDubBtn: null,
      barGroup: null,
      barBtns: {},
      quantGroup: null,
      quantBtns: {},
      auditionBtn: null,
      stopAllBtn: null,
      clearAllBtn: null,
      activeBadge: null,
      slotCards: [],
      // Performance dock & switcher
      perfDock: null,
      dockToggleBtn: null,
      dockBody: null,
      switcherBtns: {},
      liveRigBtn: null,
      kitToolbar: null,
      kitSelect: null,
      editPadBtn: null,
      synthToolbar: null,
      patchSelect: null,
      rootSelect: null,
      scaleSelect: null,
      inKeyBtn: null,
      octMinusBtn: null,
      octValSpan: null,
      octPlusBtn: null,
      audioInBanner: null,
      drumLastBadge: null,
      padGridEl: null,
      drumPadEls: {},
      // Inline Drum Editor Drawer
      editorDrawer: null,
      editorTitle: null,
      editorPageBtns: [],
      editorParamsGrid: null,
    };

    const drumFlashTimers = {};
    const activeDrumPointers = new Map();
    const activeSynthPointers = new Map();

    // Per-slot gesture + Push sync tracking
    const slotRuntime = Array.from({ length: 8 }, () => ({
      holding: false,
      holdStartMs: 0,
      holdProgress: 0,
      holdTimer: null,
      holdTriggered: false,
      clearFlashUntil: 0,
      lastTapMs: 0,
      pointerId: null,
      lastLocalSyncMs: 0,
      lastPushedLevel: 0.85,
      levelSyncTimer: null,
    }));

    let vuPeakHoldL = 0;
    let vuPeakHoldR = 0;

    function engine() {
      return HX.looperAudio;
    }

    function getDrumPadsSpec() {
      if (HX.mpeDrums && Array.isArray(HX.mpeDrums.PADS) && HX.mpeDrums.PADS.length === 24) {
        return HX.mpeDrums.PADS;
      }
      const a = engine();
      if (a && Array.isArray(a.DRUM_KIT_PADS) && a.DRUM_KIT_PADS.length === 24) {
        return a.DRUM_KIT_PADS;
      }
      return FALLBACK_DRUM_PADS;
    }

    function getCategoryPatches(cat) {
      const c = String(cat || 'bass');
      if (HX.mpeSynth) {
        if (typeof HX.mpeSynth.getPatchList === 'function') {
          const list = HX.mpeSynth.getPatchList(c);
          if (Array.isArray(list) && list.length) return list;
        }
        if (typeof HX.mpeSynth.getPatchesByCategory === 'function') {
          const list = HX.mpeSynth.getPatchesByCategory(c);
          if (Array.isArray(list) && list.length) return list;
        }
        if (Array.isArray(HX.mpeSynth.PATCHES)) {
          const filtered = HX.mpeSynth.PATCHES.filter((p) => p && String(p.category || '').toLowerCase() === c);
          if (filtered.length) return filtered;
        }
      }
      return FALLBACK_SYNTH_PATCHES[c] || FALLBACK_SYNTH_PATCHES.bass;
    }

    function buildScalePadGrid(rows, cols) {
      if (HX.mpeSynth && typeof HX.mpeSynth.getPadGrid === 'function') {
        try {
          const g = HX.mpeSynth.getPadGrid(rows, cols);
          if (Array.isArray(g) && g.length) {
            return g.map((cell) => {
              const midi = cell.midi != null ? cell.midi : (cell.midiNote != null ? cell.midiNote : 60);
              return {
                row: cell.row || 0,
                col: cell.col || 0,
                midi,
                label: cell.label || cell.noteName || (NOTE_NAMES[midi % 12] + (Math.floor(midi / 12) - 1)),
                inScale: cell.inScale !== false && cell.in_scale !== false,
                isRoot: !!(cell.isRoot || cell.is_root),
              };
            });
          }
        } catch (_) {}
      }
      // Clean-room 3×8 scale-locked Push 3 pad grid fallback (4th-interval rows like Push)
      const def = SCALE_DEFS[perf.scaleKey] || SCALE_DEFS.minor;
      const intervals = def.intervals;
      const baseMidi = (perf.octave + 1) * 12 + perf.rootNote;
      const pads = [];
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          let midi;
          let inScale = true;
          let isRoot = false;
          if (perf.inKey) {
            const deg = r * 3 + c;
            const octOff = Math.floor(deg / intervals.length);
            const idx = ((deg % intervals.length) + intervals.length) % intervals.length;
            midi = clamp(baseMidi + octOff * 12 + intervals[idx], 24, 108);
            isRoot = idx === 0;
          } else {
            midi = clamp(baseMidi + r * 5 + c, 24, 108);
            const rel = ((midi - perf.rootNote) % 12 + 12) % 12;
            inScale = intervals.includes(rel);
            isRoot = rel === 0;
          }
          const noteName = NOTE_NAMES[midi % 12] + (Math.floor(midi / 12) - 1);
          pads.push({ row: r, col: c, midi, label: noteName, inScale, isRoot });
        }
      }
      return pads;
    }

    function syncSynthScaleToEngines() {
      const rootName = NOTE_NAMES[perf.rootNote] || 'A';
      if (HX.mpeSynth) {
        try {
          if (typeof HX.mpeSynth.setScaleConfig === 'function') {
            HX.mpeSynth.setScaleConfig({
              root: rootName,
              scale: perf.scaleKey,
              inKey: perf.inKey,
              octave: perf.octave,
            });
          } else {
            if (typeof HX.mpeSynth.setScale === 'function') HX.mpeSynth.setScale(rootName, perf.scaleKey, perf.inKey);
            if (typeof HX.mpeSynth.setInKey === 'function') HX.mpeSynth.setInKey(perf.inKey);
            if (typeof HX.mpeSynth.setOctave === 'function') HX.mpeSynth.setOctave(perf.octave);
          }
        } catch (_) {}
      }
      if (HX.push3 && typeof HX.push3.setSynthScale === 'function') {
        try { HX.push3.setSynthScale(rootName, perf.scaleKey, perf.inKey); } catch (_) {}
      }
    }

    function applySynthPatch(patch) {
      if (!patch) return;
      perf.patchId = String(patch.id || '');
      perf.patchName = String(patch.name || patch.label || patch.id || 'Synth');
      if (HX.mpeSynth) {
        try {
          if (typeof HX.mpeSynth.setPatch === 'function') HX.mpeSynth.setPatch(perf.patchId);
          else if (typeof HX.mpeSynth.selectPatch === 'function') HX.mpeSynth.selectPatch(perf.patchId);
        } catch (_) {}
      }
      if (HX.push3 && typeof HX.push3.setSynthPatch === 'function') {
        try { HX.push3.setSynthPatch(perf.patchId, perf.patchName, perf.synthCategory); } catch (_) {}
      }
    }

    /* ── 1-Tap Live Performance Switcher Logic ── */
    function selectPerfTab(tabId) {
      const spec = PERF_SWITCHER_TABS.find((t) => t.id === tabId);
      if (!spec) return;
      const wasSameTab = perf.activeTab === spec.id;
      perf.activeTab = spec.id;

      const audio = engine();
      if (spec.kind === 'drums') {
        perf.padMode = 'drums';
        if (audio && typeof audio.setActiveInstrumentSource === 'function') {
          audio.setActiveInstrumentSource('drums', 'DRUMS');
        }
      } else if (spec.kind === 'synth') {
        perf.padMode = 'synth';
        const cat = spec.category || 'bass';
        perf.synthCategory = cat;
        const patches = getCategoryPatches(cat);
        if (wasSameTab && patches.length > 1) {
          perf.categoryPatchIdx[cat] = ((perf.categoryPatchIdx[cat] || 0) + 1) % patches.length;
        }
        const chosen = patches[perf.categoryPatchIdx[cat] || 0] || patches[0];
        if (HX.mpeSynth && typeof HX.mpeSynth.selectCategory === 'function') {
          try { HX.mpeSynth.selectCategory(cat, false); } catch (_) {}
        }
        if (HX.push3 && typeof HX.push3.selectSynthCategory === 'function') {
          try { HX.push3.selectSynthCategory(cat); } catch (_) {}
        }
        applySynthPatch(chosen);
        if (audio && typeof audio.setActiveInstrumentSource === 'function') {
          audio.setActiveInstrumentSource('synth', spec.badge);
        }
        if (editor.open) closeDrumEditor();
      } else {
        // Hardware audio interface input (IN 1 / IN 2 / ST 1+2)
        if (audio && typeof audio.setActiveInstrumentSource === 'function') {
          audio.setActiveInstrumentSource(spec.src, spec.badge);
        }
      }

      renderPerfDockContents();
      refresh();
    }

    /* ── Inline Drum Pad Sound Editor (>= 450ms Hold) ── */
    function getDrumPadParamValue(padId, paramSpec) {
      if (HX.mpeDrums && typeof HX.mpeDrums.getPadParams === 'function') {
        try {
          const map = HX.mpeDrums.getPadParams(padId);
          if (map && map[paramSpec.key] != null) return Number(map[paramSpec.key]);
        } catch (_) {}
      }
      const loc = editor.localParams[padId];
      if (loc && loc[paramSpec.key] != null) return Number(loc[paramSpec.key]);
      return paramSpec.def;
    }

    function setDrumPadParamValue(padId, key, val) {
      if (!editor.localParams[padId]) editor.localParams[padId] = {};
      editor.localParams[padId][key] = val;

      if (HX.mpeDrums && typeof HX.mpeDrums.setPadParam === 'function') {
        try { HX.mpeDrums.setPadParam(padId, key, val); } catch (_) {}
      }
      if (HX.push3 && typeof HX.push3.setDrumEditorParam === 'function') {
        try {
          if (HX.push3.setDrumEditorParam.length >= 3) {
            HX.push3.setDrumEditorParam(padId, key, val);
          } else {
            HX.push3.setDrumEditorParam(key, val);
          }
        } catch (_) {}
      }
    }

    function resetDrumEditorPad(padId) {
      delete editor.localParams[padId];
      if (HX.mpeDrums && typeof HX.mpeDrums.resetPadParams === 'function') {
        try { HX.mpeDrums.resetPadParams(padId); } catch (_) {}
      } else if (HX.mpeDrums && typeof HX.mpeDrums.resetPad === 'function') {
        try { HX.mpeDrums.resetPad(padId); } catch (_) {}
      }
      if (HX.push3 && typeof HX.push3.resetDrumPad === 'function') {
        try { HX.push3.resetDrumPad(padId); } catch (_) {}
      }
      renderDrumEditorDrawer();
    }

    function openDrumEditor(padId, row, col) {
      const pads = getDrumPadsSpec();
      const found = pads.find((p) => p.id === padId) || pads[0];
      if (!found) return;
      editor.open = true;
      editor.padId = found.id;
      editor.padLabel = found.label || found.id;
      editor.row = row != null ? row : found.row;
      editor.col = col != null ? col : found.col;

      if (HX.push3 && typeof HX.push3.openDrumEditor === 'function') {
        try {
          HX.push3.openDrumEditor(editor.padId, editor.padLabel, {
            row: editor.row,
            col: editor.col,
            page: editor.page,
            kit: perf.kitId,
            params: Object.assign({}, editor.localParams[editor.padId] || {}),
          });
        } catch (_) {}
      }

      renderDrumEditorDrawer();
      refresh();
    }

    function closeDrumEditor() {
      if (!editor.open) return;
      editor.open = false;
      if (HX.push3 && typeof HX.push3.closeDrumEditor === 'function') {
        try { HX.push3.closeDrumEditor(); } catch (_) {}
      }
      renderDrumEditorDrawer();
    }

    function renderDrumEditorDrawer() {
      if (!ui.editorDrawer) return;
      ui.editorDrawer.hidden = !editor.open;
      if (!editor.open) return;

      if (ui.editorTitle) {
        ui.editorTitle.textContent = 'DRUM SOUND EDITOR · ' + editor.padLabel + ' (R' + (editor.row + 1) + '·' + (editor.col + 1) + ')';
      }

      ui.editorPageBtns.forEach((btn, idx) => {
        btn.classList.toggle('is-active', editor.page === idx);
      });

      if (!ui.editorParamsGrid) return;
      ui.editorParamsGrid.replaceChildren();

      const pageSpec = DRUM_EDITOR_PAGES[editor.page] || DRUM_EDITOR_PAGES[0];
      pageSpec.params.forEach((spec) => {
        if (spec.action && spec.key === 'reset') {
          const rstBtn = el('button', {
            type: 'button',
            className: 'lp-ed-reset-cell',
            text: '↺ Reset Pad Defaults',
            onClick: () => resetDrumEditorPad(editor.padId),
          });
          ui.editorParamsGrid.append(el('div', { className: 'lp-ed-param lp-ed-param-action' },
            el('span', { className: 'lp-ed-lbl', text: spec.label }),
            rstBtn
          ));
          return;
        }

        const curVal = getDrumPadParamValue(editor.padId, spec);
        const valSpan = el('span', { className: 'lp-ed-val', text: formatParamVal(spec, curVal) });
        const slider = el('input', {
          type: 'range',
          className: 'lp-ed-slider',
          min: String(spec.min),
          max: String(spec.max),
          step: String(spec.step),
          value: String(curVal),
          'aria-label': editor.padLabel + ' ' + spec.label,
          onInput: (e) => {
            const v = Number(e.target.value);
            valSpan.textContent = formatParamVal(spec, v);
            setDrumPadParamValue(editor.padId, spec.key, v);
          },
        });

        ui.editorParamsGrid.append(el('div', { className: 'lp-ed-param' },
          el('div', { className: 'lp-ed-param-top' },
            el('span', { className: 'lp-ed-lbl', text: spec.label }),
            valSpan
          ),
          slider
        ));
      });
    }

    /* ── Push 3 Backend Sync ── */
    function pushSync(payload, slotIdx) {
      const t = nowMs();
      if (typeof slotIdx === 'number' && slotRuntime[slotIdx]) {
        slotRuntime[slotIdx].lastLocalSyncMs = t;
      } else {
        for (let i = 0; i < 8; i++) slotRuntime[i].lastLocalSyncMs = t;
      }

      if (HX.push3 && typeof HX.push3.renderNow === 'function') {
        try { HX.push3.renderNow(true); } catch (_) {}
      }

      apiPost('/api/daw/push/looper', payload).then((res) => {
        if (res && res.ok && HX.push3 && typeof HX.push3.renderNow === 'function') {
          try { HX.push3.renderNow(true); } catch (_) {}
        }
      });
    }

    function syncSlotLevelToPush(slotIdx, newLevel) {
      const rt = slotRuntime[slotIdx];
      if (!rt) return;
      rt.lastLocalSyncMs = nowMs();
      if (rt.levelSyncTimer) clearTimeout(rt.levelSyncTimer);
      rt.levelSyncTimer = setTimeout(() => {
        rt.levelSyncTimer = null;
        const delta = Number((newLevel - rt.lastPushedLevel).toFixed(4));
        if (Math.abs(delta) >= 0.005) {
          rt.lastPushedLevel = newLevel;
          pushSync({ action: 'level', slot: slotIdx, delta }, slotIdx);
        }
      }, 65);
    }

    function flashDrumPad(drumId, label) {
      const padEl = ui.drumPadEls[drumId];
      if (padEl) {
        padEl.classList.add('is-hit');
        if (drumFlashTimers[drumId]) clearTimeout(drumFlashTimers[drumId]);
        drumFlashTimers[drumId] = setTimeout(() => {
          padEl.classList.remove('is-hit');
          delete drumFlashTimers[drumId];
        }, 145);
      }
      if (ui.drumLastBadge && label) {
        ui.drumLastBadge.textContent = 'LAST: ' + label;
      }
    }

    /* ── Auto-Detected Hardware Pills ── */
    function probeWebMidiOnce() {
      if (hw.webMidiChecked) return;
      hw.webMidiChecked = true;
      if (typeof navigator === 'undefined' || typeof navigator.requestMIDIAccess !== 'function') return;
      try {
        navigator.requestMIDIAccess({ sysex: false }).then((access) => {
          if (!access) return;
          const scan = () => {
            let foundPush = false;
            let foundExt = '';
            access.inputs.forEach((inp) => {
              const name = String(inp && inp.name || '');
              const low = name.toLowerCase();
              if (!name) return;
              if (low.includes('push 3') || low.includes('push 2') || low.includes('ableton push')) {
                foundPush = true;
              } else if (!low.includes('iac') && !low.includes('network')) {
                if (!foundExt) foundExt = name;
              }
            });
            if (foundPush && !hw.pushConnected) {
              hw.pushConnected = true;
              if (!hw.pushModel) hw.pushModel = 'Ableton Push 3';
            }
            hw.externalController = !!foundExt;
            hw.externalControllerName = foundExt;
            renderHardwarePills();
          };
          scan();
          access.onstatechange = scan;
        }).catch(() => {});
      } catch (_) {}
    }

    function renderHardwarePills() {
      if (!ui.hwPillsWrap) return;
      ui.hwPillsWrap.replaceChildren();

      if (hw.pushConnected) {
        const label = hw.pushFps > 0
          ? '● Ableton Push 3 · ' + Math.round(hw.pushFps) + ' fps'
          : '● Ableton Push 3';
        const pill = el('button', {
          type: 'button',
          className: 'lp-hw-pill is-push',
          title: (hw.pushModel || 'Ableton Push 3') + ' connected — click to toggle 960×160 LCD mirror',
          text: label,
          onClick: () => {
            if (HX.push3 && typeof HX.push3.toggle === 'function') HX.push3.toggle();
          },
        });
        ui.hwPillsWrap.append(pill);
      }

      if (hw.externalController) {
        const pill = el('span', {
          className: 'lp-hw-pill is-ext',
          title: hw.externalControllerName || 'External MIDI Knob Controller detected',
          text: '● External Knob Controller' + (hw.externalControllerName ? ' (' + hw.externalControllerName.slice(0, 18) + ')' : ''),
        });
        ui.hwPillsWrap.append(pill);
      }

      if (!hw.pushConnected && !hw.externalController) {
        const pill = el('button', {
          type: 'button',
          className: 'lp-hw-pill is-virtual',
          title: 'No physical controller detected — click to open Virtual Push 3 Pad & LCD Mirror',
          text: '● Virtual Touch Pads',
          onClick: () => {
            if (HX.push3 && typeof HX.push3.toggle === 'function') HX.push3.toggle();
          },
        });
        ui.hwPillsWrap.append(pill);
      }
    }

    function syncFromPush(pushStatus) {
      if (!pushStatus || typeof pushStatus !== 'object') return;

      const disp = pushStatus.display || {};
      const midi = pushStatus.midi || {};
      const midiIn = String(midi.input || '');
      const midiOut = String(midi.output || '');
      const midiLow = (midiIn + ' ' + midiOut).toLowerCase();
      const pushLive = !!(pushStatus.hardware_connected || disp.connected || midiLow.includes('push'));
      hw.pushConnected = pushLive;
      hw.pushModel = disp.model || (pushLive ? 'Ableton Push 3' : '');
      hw.pushFps = Number(disp.measured_fps || 0);

      const extInputs = Array.isArray(midi.external_inputs) ? midi.external_inputs.filter(Boolean) : [];
      if (pushStatus.external_controller && pushStatus.external_controller.connected) {
        hw.externalController = true;
        hw.externalControllerName = String(pushStatus.external_controller.name || '');
      } else if (extInputs.length > 0) {
        hw.externalController = true;
        hw.externalControllerName = String(extInputs[0]);
      } else if (midi.connected && !midiLow.includes('push') && midiIn) {
        hw.externalController = true;
        hw.externalControllerName = midiIn;
      }

      if (!hw.pushConnected && HX.push3 && typeof HX.push3.getState === 'function') {
        const p3 = HX.push3.getState();
        if (p3 && p3.hardwareConnected) {
          hw.pushConnected = true;
          hw.pushModel = p3.hardwareModel || 'Ableton Push 3';
          hw.pushFps = Number(p3.measuredFps || 0);
        }
      }

      renderHardwarePills();

      const audio = engine();

      if (typeof pushStatus.event_seq === 'number' && pushStatus.event_seq > lastEventSeq) {
        lastEventSeq = pushStatus.event_seq;
      }
      if (audio && Array.isArray(pushStatus.events) && pushStatus.events.length) {
        for (let i = 0; i < pushStatus.events.length; i++) {
          const ev = pushStatus.events[i];
          if (!ev) continue;
          if ((ev.kind === 'looper_drum' || ev.kind === 'drum_hit' || ev.kind === 'drummer_hit') && ev.drum) {
            if (ev.pressed === false) {
              if (typeof audio.releaseDrum === 'function') audio.releaseDrum(String(ev.drum));
              continue;
            }
            // push_bridge.js already fires HX.mpeDrums.trigger for live Push 3 looper_drum events;
            // avoid double-triggering audio here and just flash the pad UI.
            if (ev.kind === 'looper_drum' && HX.push3 && typeof HX.push3.getState === 'function') {
              flashDrumPad(String(ev.drum), ev.label || String(ev.drum));
              continue;
            }
            const vel = ev.velocity != null ? clamp(Number(ev.velocity) > 1 ? Number(ev.velocity) / 127 : Number(ev.velocity), 0.1, 1) : 0.88;
            audio.triggerDrum(String(ev.drum), vel, ev.mpe);
          } else if (ev.kind === 'drum_editor_open' && ev.pad_id) {
            openDrumEditor(String(ev.pad_id), ev.row, ev.col);
          }
        }
      }

      if (audio && pushStatus.looper && Array.isArray(pushStatus.looper.slots)) {
        const now = nowMs();
        const filteredSlots = pushStatus.looper.slots.map((rs, idx) => {
          const rt = slotRuntime[idx];
          if (rt && (now - rt.lastLocalSyncMs) < LOCAL_SYNC_GUARD_MS) {
            return null;
          }
          if (rt && typeof rs.level === 'number') rt.lastPushedLevel = rs.level;
          return rs;
        });
        const anyRemote = filteredSlots.some(Boolean);
        if (anyRemote) {
          audio.syncFromExternalState({
            timing_mode: pushStatus.looper.timing_mode,
            selected_slot: pushStatus.looper.selected_slot,
            default_bars: pushStatus.looper.default_bars,
            slots: filteredSlots,
          });
        }
      }
    }

    function pollPushStatus() {
      if (!mounted) return;
      if (typeof document !== 'undefined' && document.hidden) return;
      if (!isViewActive()) return;
      if (rafId === null && deckNeedsFrame()) wakeDeck(false);   // a loop changed without a message: draw it
      apiGet('/api/daw/push/status?since=' + lastEventSeq).then((res) => {
        if (mounted && res) syncFromPush(res);
      });
    }

    /* ── Slot Gesture Actions (Tap / Double-Tap / 650ms Hold-to-Delete) ── */
    function handleSingleTap(slotIdx) {
      const audio = engine();
      if (!audio) return;
      const before = audio.getState().slots[slotIdx];
      const after = audio.tap(slotIdx);
      if (after.state === 'overdubbing' && before.state === 'recording') {
        pushSync({ action: 'set_state', slot: slotIdx, state: 'overdubbing' }, slotIdx);
      } else {
        pushSync({ action: 'trigger', slot: slotIdx }, slotIdx);
      }
      refresh();
    }

    function handleDoubleTap(slotIdx) {
      const audio = engine();
      if (!audio) return;
      audio.doubleTap(slotIdx);
      pushSync({ action: 'set_state', slot: slotIdx, state: 'stopped' }, slotIdx);
      refresh();
    }

    function handleClearSlot(slotIdx) {
      const audio = engine();
      if (!audio) return;
      audio.clear(slotIdx);
      slotRuntime[slotIdx].clearFlashUntil = nowMs() + 340;
      pushSync({ action: 'clear', slot: slotIdx }, slotIdx);
      refresh();
    }

    function cancelHold(slotIdx) {
      const rt = slotRuntime[slotIdx];
      if (!rt) return;
      rt.holding = false;
      rt.holdProgress = 0;
      rt.pointerId = null;
      if (rt.holdTimer) {
        clearTimeout(rt.holdTimer);
        rt.holdTimer = null;
      }
    }

    function bindWheelPointerEvents(btn, slotIdx) {
      btn.addEventListener('pointerdown', (e) => {
        if (e.button !== 0 && e.pointerType === 'mouse') return;
        e.preventDefault();
        const rt = slotRuntime[slotIdx];
        cancelHold(slotIdx);
        rt.holding = true;
        rt.holdTriggered = false;
        rt.holdStartMs = nowMs();
        rt.pointerId = e.pointerId;
        if (typeof btn.setPointerCapture === 'function') {
          try { btn.setPointerCapture(e.pointerId); } catch (_) {}
        }
        btn.classList.add('is-pressed');

        rt.holdTimer = setTimeout(() => {
          rt.holdTimer = null;
          if (!rt.holding) return;
          rt.holding = false;
          rt.holdTriggered = true;
          rt.holdProgress = 0;
          rt.lastTapMs = 0;
          btn.classList.remove('is-pressed');
          handleClearSlot(slotIdx);
        }, HOLD_DELETE_MS);
      });

      const release = (e, cancelled) => {
        const rt = slotRuntime[slotIdx];
        if (rt.pointerId !== null && e.pointerId !== undefined && rt.pointerId !== e.pointerId) return;
        btn.classList.remove('is-pressed');
        const wasHolding = rt.holding;
        const alreadyCleared = rt.holdTriggered;
        cancelHold(slotIdx);

        if (cancelled || alreadyCleared || !wasHolding) {
          rt.holdTriggered = false;
          return;
        }

        const t = nowMs();
        if (rt.lastTapMs > 0 && (t - rt.lastTapMs) <= DOUBLE_TAP_MS) {
          rt.lastTapMs = 0;
          handleDoubleTap(slotIdx);
        } else {
          rt.lastTapMs = t;
          handleSingleTap(slotIdx);
        }
      };

      btn.addEventListener('pointerup', (e) => release(e, false));
      btn.addEventListener('pointercancel', (e) => release(e, true));

      btn.addEventListener('keydown', (e) => {
        if (e.repeat) return;
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          const rt = slotRuntime[slotIdx];
          const t = nowMs();
          if (rt.lastTapMs > 0 && (t - rt.lastTapMs) <= DOUBLE_TAP_MS) {
            rt.lastTapMs = 0;
            handleDoubleTap(slotIdx);
          } else {
            rt.lastTapMs = t;
            handleSingleTap(slotIdx);
          }
        } else if (e.key === 'Backspace' || e.key === 'Delete') {
          e.preventDefault();
          handleClearSlot(slotIdx);
        }
      });
    }

    /* ── Canvas Drawing: Circular Boss Wheel + Waveform + Hold Countdown ── */
    function drawSlotWheel(slotIdx, slotData, frameNow, timingMode) {
      const card = ui.slotCards[slotIdx];
      if (!card || !card.canvas) return;
      const canvas = card.canvas;
      const dpr = Math.min(2, root.devicePixelRatio || 1);
      const cssW = canvas.clientWidth || 136;
      const cssH = canvas.clientHeight || 136;
      const targetW = Math.round(cssW * dpr);
      const targetH = Math.round(cssH * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }

      const g = canvas.getContext('2d');
      if (!g) return;
      g.save();
      g.scale(dpr, dpr);
      g.clearRect(0, 0, cssW, cssH);

      const cx = cssW / 2;
      const cy = cssH / 2;
      const rOuter = Math.min(cx, cy) - 5;
      const rTrack = rOuter - 7;
      const rWaveInner = rTrack - 19;
      const rHub = Math.max(24, rWaveInner - 4);

      const audio = engine();
      const rt = slotRuntime[slotIdx];
      const stName = slotData.state || 'empty';
      const theme = STATE_COLORS[stName] || STATE_COLORS.empty;
      const phase = audio ? audio.getSlotPhase(slotIdx) : (slotData.phase || 0);
      const peaks = audio ? audio.getSlotPeaks(slotIdx) : [];

      const pulse = 0.5 + 0.5 * Math.sin(frameNow * 0.009);
      const armedPulse = stName === 'armed' ? (0.35 + 0.65 * pulse) : 1.0;

      const wellGrad = g.createRadialGradient(cx, cy - rOuter * 0.28, rHub * 0.3, cx, cy, rOuter);
      wellGrad.addColorStop(0, '#181d27');
      wellGrad.addColorStop(0.75, '#0e1118');
      wellGrad.addColorStop(1, '#080a0f');
      g.beginPath();
      g.arc(cx, cy, rOuter, 0, Math.PI * 2);
      g.fillStyle = wellGrad;
      g.fill();

      g.beginPath();
      g.arc(cx, cy, rOuter - 0.5, 0, Math.PI * 2);
      g.strokeStyle = 'rgba(255, 255, 255, 0.11)';
      g.lineWidth = 1.25;
      g.stroke();

      const divs = timingMode === 'freeform' ? clamp(slotData.multiplier || 1, 1, 8) : clamp(slotData.bars || 4, 1, 8);
      const tickCount = Math.max(4, divs * 2);
      for (let t = 0; t < tickCount; t++) {
        const ang = -Math.PI / 2 + (t / tickCount) * Math.PI * 2;
        const major = (t % 2) === 0;
        const r0 = rOuter - (major ? 4.5 : 3);
        const r1 = rOuter - 1;
        g.beginPath();
        g.moveTo(cx + Math.cos(ang) * r0, cy + Math.sin(ang) * r0);
        g.lineTo(cx + Math.cos(ang) * r1, cy + Math.sin(ang) * r1);
        g.strokeStyle = major ? 'rgba(255, 255, 255, 0.28)' : 'rgba(255, 255, 255, 0.12)';
        g.lineWidth = major ? 1.4 : 1;
        g.stroke();
      }

      g.beginPath();
      g.arc(cx, cy, rTrack, 0, Math.PI * 2);
      g.strokeStyle = 'rgba(255, 255, 255, 0.08)';
      g.lineWidth = 5.5;
      g.stroke();

      const bins = peaks.length || 64;
      const activePlay = stName === 'playing' || stName === 'overdubbing' || stName === 'recording';
      for (let b = 0; b < bins; b++) {
        const ang = -Math.PI / 2 + (b / bins) * Math.PI * 2;
        const amp = clamp(peaks[b] || 0, 0, 1);
        const barLen = slotData.has_audio ? (2.5 + amp * Math.max(8, rTrack - rWaveInner - 4)) : 2;
        const rIn = rWaveInner + (rTrack - rWaveInner - 3 - barLen) * 0.5;
        const rOut = rIn + barLen;

        const binPhase = b / bins;
        const dist = Math.abs(((binPhase - phase + 1.5) % 1) - 0.5);
        const nearHead = activePlay && dist < 0.045;

        g.beginPath();
        g.moveTo(cx + Math.cos(ang) * rIn, cy + Math.sin(ang) * rIn);
        g.lineTo(cx + Math.cos(ang) * rOut, cy + Math.sin(ang) * rOut);

        if (!slotData.has_audio) {
          g.strokeStyle = 'rgba(150, 165, 195, 0.14)';
          g.lineWidth = 1.4;
        } else if (nearHead) {
          g.strokeStyle = '#ffffff';
          g.lineWidth = 2.2;
        } else if (stName === 'muted' || stName === 'stopped') {
          g.strokeStyle = 'rgba(72, 136, 246, 0.55)';
          g.lineWidth = 1.8;
        } else {
          g.strokeStyle = theme.ring;
          g.lineWidth = 1.85;
        }
        g.lineCap = 'round';
        g.stroke();
      }

      if (stName === 'armed') {
        g.save();
        g.globalAlpha = armedPulse;
        g.beginPath();
        g.arc(cx, cy, rTrack, 0, Math.PI * 2);
        g.strokeStyle = '#f43a44';
        g.lineWidth = 5.5;
        g.stroke();
        g.restore();
      } else if (stName === 'recording' || stName === 'playing' || stName === 'overdubbing') {
        const startAng = -Math.PI / 2;
        const sweep = Math.max(0.03, phase) * Math.PI * 2;
        const endAng = startAng + (slotData.reverse ? -sweep : sweep);

        g.beginPath();
        g.arc(cx, cy, rTrack, startAng, endAng, !!slotData.reverse);
        g.strokeStyle = theme.glow;
        g.lineWidth = 10;
        g.lineCap = 'round';
        g.stroke();

        g.beginPath();
        g.arc(cx, cy, rTrack, startAng, endAng, !!slotData.reverse);
        g.strokeStyle = theme.ring;
        g.lineWidth = 5.2;
        g.lineCap = 'round';
        g.stroke();

        const hx = cx + Math.cos(endAng) * rTrack;
        const hy = cy + Math.sin(endAng) * rTrack;
        g.beginPath();
        g.arc(hx, hy, 4.2, 0, Math.PI * 2);
        g.fillStyle = '#ffffff';
        g.fill();
        g.beginPath();
        g.arc(hx, hy, 6.2, 0, Math.PI * 2);
        g.strokeStyle = theme.ring;
        g.lineWidth = 1.6;
        g.stroke();
      } else if (stName === 'stopped' || stName === 'muted') {
        g.save();
        g.globalAlpha = stName === 'muted' ? (0.45 + 0.4 * pulse) : 0.78;
        g.beginPath();
        g.arc(cx, cy, rTrack, 0, Math.PI * 2);
        g.strokeStyle = '#4888f6';
        g.lineWidth = 4.2;
        g.stroke();
        g.restore();
      }

      const hubGrad = g.createLinearGradient(cx, cy - rHub, cx, cy + rHub);
      hubGrad.addColorStop(0, '#232936');
      hubGrad.addColorStop(1, '#12161e');
      g.beginPath();
      g.arc(cx, cy, rHub, 0, Math.PI * 2);
      g.fillStyle = hubGrad;
      g.fill();
      g.strokeStyle = stName === 'empty' ? 'rgba(255, 255, 255, 0.1)' : theme.ring;
      g.lineWidth = stName === 'empty' ? 1.2 : 1.75;
      g.stroke();

      let holdRatio = 0;
      if (rt.holding) {
        const elapsed = frameNow - rt.holdStartMs;
        if (elapsed > HOLD_GRACE_MS) {
          holdRatio = clamp((elapsed - HOLD_GRACE_MS) / (HOLD_DELETE_MS - HOLD_GRACE_MS), 0, 1);
          rt.holdProgress = holdRatio;
        }
      }

      if (holdRatio > 0) {
        const startAng = -Math.PI / 2;
        const endAng = startAng + holdRatio * Math.PI * 2;
        g.beginPath();
        g.arc(cx, cy, rOuter - 2.5, startAng, endAng);
        g.strokeStyle = 'rgba(244, 58, 68, 0.35)';
        g.lineWidth = 9;
        g.lineCap = 'round';
        g.stroke();

        g.beginPath();
        g.arc(cx, cy, rOuter - 2.5, startAng, endAng);
        g.strokeStyle = '#ff2a3c';
        g.lineWidth = 4.5;
        g.lineCap = 'round';
        g.stroke();
      } else if (rt.clearFlashUntil > frameNow) {
        const a = clamp((rt.clearFlashUntil - frameNow) / 340, 0, 1);
        g.beginPath();
        g.arc(cx, cy, rOuter - 2.5, 0, Math.PI * 2);
        g.strokeStyle = 'rgba(255, 56, 72, ' + a.toFixed(2) + ')';
        g.lineWidth = 6;
        g.stroke();
      }

      if (card.hubPrimary) {
        const desired = holdRatio > 0 ? 'DELETE...' : theme.hub;
        if (card.hubPrimary.textContent !== desired) {
          card.hubPrimary.textContent = desired;
        }
        card.hubPrimary.style.color = holdRatio > 0 ? '#ff4f5e' : theme.text;
      }

      g.restore();
    }

    /* Draws the input meter. `rest` draws it empty (the picture it keeps while the deck sleeps).
       Returns true while a level or a held peak is still showing, so the caller knows to keep drawing. */
    function drawStereoVu(rest) {
      const canvas = ui.vuCanvas;
      if (!canvas) return false;
      const audio = engine();
      const lv = !rest && audio && typeof audio.getInputLevels === 'function'
        ? audio.getInputLevels()
        : { left: 0, right: 0, peak: 0 };

      vuPeakHoldL = rest ? 0 : Math.max(lv.left, vuPeakHoldL * 0.965);
      vuPeakHoldR = rest ? 0 : Math.max(lv.right, vuPeakHoldR * 0.965);
      const showing = lv.left > VU_QUIET_LEVEL || lv.right > VU_QUIET_LEVEL || vuPeakHoldL > 0.04 || vuPeakHoldR > 0.04;

      const dpr = Math.min(2, root.devicePixelRatio || 1);
      const cssW = canvas.clientWidth || 126;
      const cssH = canvas.clientHeight || 24;
      const targetW = Math.round(cssW * dpr);
      const targetH = Math.round(cssH * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }

      const g = canvas.getContext('2d');
      if (!g) return showing;
      g.save();
      g.scale(dpr, dpr);
      g.clearRect(0, 0, cssW, cssH);

      const segs = 16;
      const labelW = 12;
      const meterW = Math.max(40, cssW - labelW - 4);
      const segGap = 1.8;
      const segW = (meterW - segGap * (segs - 1)) / segs;
      const barH = 7;

      const channels = [
        { label: 'L', val: lv.left, hold: vuPeakHoldL, y: 3 },
        { label: 'R', val: lv.right, hold: vuPeakHoldR, y: 13.5 },
      ];

      g.font = '700 8px ui-monospace, SFMono-Regular, Menlo, monospace';
      g.textBaseline = 'middle';

      for (let c = 0; c < channels.length; c++) {
        const ch = channels[c];
        g.fillStyle = '#8b97ad';
        g.fillText(ch.label, 2, ch.y + barH * 0.5);

        const activeCount = Math.round(clamp(ch.val, 0, 1) * segs);
        const holdIdx = Math.min(segs - 1, Math.floor(clamp(ch.hold, 0, 1) * segs));

        for (let s = 0; s < segs; s++) {
          const x = labelW + s * (segW + segGap);
          const lit = s < activeCount;
          const isHold = ch.hold > 0.04 && s === holdIdx;
          let colorOn = '#3ae47a';
          let colorOff = 'rgba(58, 228, 122, 0.14)';
          if (s >= 13) {
            colorOn = '#f43a44';
            colorOff = 'rgba(244, 58, 68, 0.16)';
          } else if (s >= 10) {
            colorOn = '#f8a22a';
            colorOff = 'rgba(248, 162, 42, 0.15)';
          }
          g.fillStyle = (lit || isHold) ? colorOn : colorOff;
          g.fillRect(x, ch.y, segW, barH);
        }
      }

      g.restore();
      return showing;
    }

    /* ── The deck's drawing loop: it runs only while something on the deck moves ──
       A loop that is playing, recording, overdubbing, armed, counting in, muted or waiting for its bar, a wheel
       being held to delete, a delete flash, or the input meter falling back after a hit. Otherwise it asks for
       no animation frames at all. It is woken by: the looper engine's state, input, drum and synth messages, a
       click, touch or key on the deck, a new deck size, the view, the browser tab or the engine screen coming
       back, and a check every STATUS_POLL_MS for a change that arrived without a message. */
    const lastSlotWheelSig = new Array(8).fill('');
    const VU_SETTLE_FRAMES = 20;        // frames the input meter keeps drawing after the last loop goes quiet
    const VU_SETTLE_MAX_FRAMES = 180;   // a steady input cannot keep an idle deck drawing for longer than this
    const VU_QUIET_LEVEL = 0.02;        // an input level under this lights no meter segment
    let vuIdleTicks = 0;
    let vuAtRest = false;

    function slotIsDynamic(sl, rt, frameNow) {
      return !!(sl && (sl.state === 'playing' || sl.state === 'recording' || sl.state === 'overdubbing' || sl.state === 'armed' || sl.state === 'countin' || sl.state === 'muted' || sl.pending || (rt && (rt.holding || rt.clearFlashUntil > frameNow))));
    }

    function slotWheelSig(sl, st) {
      return sl
        ? [sl.state, sl.has_audio ? 1 : 0, sl.muted ? 1 : 0, sl.solo ? 1 : 0, sl.level != null ? sl.level : sl.volume, sl.fxEnabled ? 1 : 0, st.timingMode, ui.pageOffset || 0].join('|')
        : 'null';
    }

    /* the deck can be seen: the Looper is the open view, the browser tab is in front and the start screen is not over it */
    function canAnimate() {
      if (!mounted || !isViewActive()) return false;
      if (typeof document !== 'undefined' && document.hidden) return false;
      return HX.mode !== 'noengine';
    }

    /* something on the deck has changed, or is moving, since the last frame that was drawn (no drawing here) */
    function deckNeedsFrame() {
      const audio = engine();
      if (!audio) return false;
      const st = audio.getState();
      const frameNow = nowMs();
      for (let i = 0; i < 8; i++) {
        const sl = st.slots[i];
        if (slotIsDynamic(sl, slotRuntime[i], frameNow) || lastSlotWheelSig[i] !== slotWheelSig(sl, st)) return true;
      }
      return false;
    }

    /* Start the drawing loop if it is asleep and the deck can be seen. `meter`: the input meter draws again too
       (a pad was hit, a key was pressed), until it has fallen back. */
    function wakeDeck(meter) {
      if (meter) { vuIdleTicks = 0; vuAtRest = false; }
      if (rafId !== null || typeof root.requestAnimationFrame !== 'function' || !canAnimate()) return false;
      rafId = root.requestAnimationFrame(animationFrame);
      return true;
    }

    /* every wheel is drawn again on the next frame (the deck was resized, so each canvas has a new size) */
    function redrawDeck() {
      lastSlotWheelSig.fill('');
      wakeDeck(true);
    }

    function animationFrame() {
      rafId = null;
      if (!canAnimate()) return;         // asleep: the view, the browser tab or the engine screen coming back wakes it
      const audio = engine();
      const frameNow = nowMs();
      let anySlotActive = false;
      if (audio) {
        const st = audio.getState();
        for (let i = 0; i < 8; i++) {
          const sl = st.slots[i];
          const isDynamic = slotIsDynamic(sl, slotRuntime[i], frameNow);
          if (isDynamic) anySlotActive = true;
          const sig = slotWheelSig(sl, st);
          if (isDynamic || lastSlotWheelSig[i] !== sig) {
            lastSlotWheelSig[i] = sig;
            drawSlotWheel(i, sl, frameNow, st.timingMode);
          }
        }
      }
      let meterMoving = false;
      if (anySlotActive) {
        vuIdleTicks = 0;
        vuAtRest = false;
        drawStereoVu(false);
      } else if (!vuAtRest) {
        vuIdleTicks++;
        const showing = drawStereoVu(false);
        if (vuIdleTicks >= VU_SETTLE_FRAMES && (!showing || vuIdleTicks >= VU_SETTLE_MAX_FRAMES)) {
          drawStereoVu(true);            // the settling frame: the meter rests empty, not frozen at its last level
          vuAtRest = true;
        } else {
          meterMoving = true;
        }
      }
      if (anySlotActive || meterMoving) rafId = root.requestAnimationFrame(animationFrame);
    }

    /* ── Build Header ── */
    function buildHeader() {
      ui.hwPillsWrap = el('div', { className: 'lp-hw-pills' });
      const brandGroup = el('div', { className: 'lp-brand-group' },
        el('div', { className: 'lp-title-plate' },
          el('span', { className: 'lp-badge-model', text: 'RC-8' }),
          el('span', { className: 'lp-title-text', text: 'LOOP STATION' })
        ),
        ui.hwPillsWrap
      );

      const inputSeg = el('div', { className: 'lp-seg-group lp-input-seg', role: 'group', 'aria-label': 'Global Capture Bus' });
      HEADER_INPUT_ITEMS.forEach((item) => {
        const btn = el('button', {
          type: 'button',
          className: 'lp-seg-btn',
          title: item.tip,
          text: item.label,
          onClick: () => {
            const audio = engine();
            if (!audio) return;
            audio.setGlobalInput(item.id);
            if (item.id === 'drums') { perf.activeTab = 'drums'; perf.padMode = 'drums'; renderPerfDockContents(); }
            else if (item.id === 'synth') { perf.activeTab = perf.synthCategory; perf.padMode = 'synth'; renderPerfDockContents(); }
            else if (item.id === 'input_1' || item.id === 'input_2' || item.id === 'stereo_1_2') { perf.activeTab = item.id; renderPerfDockContents(); }
            refresh();
          },
        });
        ui.globalInputBtns[item.id] = btn;
        inputSeg.append(btn);
      });

      ui.monitorBtn = el('button', {
        type: 'button',
        className: 'lp-toggle-btn lp-monitor-btn',
        title: 'Monitor external audio interface input through speakers',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          audio.setMonitor(!audio.getState().monitor);
          refresh();
        },
      },
        el('span', { className: 'lp-led' }),
        el('span', { text: 'Monitor In' })
      );

      ui.vuCanvas = el('canvas', {
        className: 'lp-vu-canvas',
        width: 126,
        height: 24,
        'aria-label': 'Live Stereo Input VU Meter',
      });

      ui.inputStatusBadge = el('span', { className: 'lp-input-status is-ok', text: 'DRUMS BUS' });

      ui.deviceSelect = el('select', {
        className: 'lp-device-select',
        title: 'Select hardware audio interface input device',
        'aria-label': 'Audio Input Interface',
        onChange: (e) => {
          const audio = engine();
          if (audio) audio.setAudioInputDevice(e.target.value);
        },
      }, el('option', { value: '', text: 'Default Interface' }));

      const inputStrip = el('div', { className: 'lp-input-strip' },
        el('span', { className: 'lp-strip-lbl', text: 'BUS' }),
        inputSeg,
        ui.monitorBtn,
        el('div', { className: 'lp-vu-well' }, ui.vuCanvas),
        ui.inputStatusBadge,
        ui.deviceSelect
      );

      ui.timingGridBtn = el('button', {
        type: 'button',
        className: 'lp-seg-btn lp-timing-btn',
        title: 'Grid Mode: follow DAW BPM grid & fixed bar length with optional click track',
        text: 'Grid',
        onClick: () => {
          const audio = engine();
          if (audio) { audio.setTimingMode('grid'); refresh(); }
        },
      });
      ui.timingFreeBtn = el('button', {
        type: 'button',
        className: 'lp-seg-btn lp-timing-btn',
        title: 'Freeform Mode: no BPM grid — 1st loop sets exact master duration; later loops lock to 1×/2×/3× multiples',
        text: 'Freeform',
        onClick: () => {
          const audio = engine();
          if (audio) { audio.setTimingMode('freeform'); refresh(); }
        },
      });
      const timingGroup = el('div', { className: 'lp-ctrl-block' },
        el('span', { className: 'lp-strip-lbl', text: 'TIMING' }),
        el('div', { className: 'lp-seg-group lp-timing-seg', role: 'group', 'aria-label': 'Loop Timing Mode' },
          ui.timingGridBtn,
          ui.timingFreeBtn
        )
      );

      ui.metronomeBtn = el('button', {
        type: 'button',
        className: 'lp-toggle-btn lp-met-btn',
        title: 'Grid Mode Metronome Click Track (monitors only, zero bleed)',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          audio.toggleMetronome();
          refresh();
        },
      },
        el('span', { className: 'lp-led' }),
        el('span', { text: '♩ Click' })
      );

      ui.cycleRecPlayBtn = el('button', {
        type: 'button',
        className: 'lp-seg-btn',
        title: 'Ditto / Boss default: Record → Play → Overdub',
        text: 'Rec→Play→Dub',
        onClick: () => {
          const audio = engine();
          if (audio) { audio.setCycleOrder('rec_play_overdub'); refresh(); }
        },
      });
      ui.cycleRecDubBtn = el('button', {
        type: 'button',
        className: 'lp-seg-btn',
        title: 'Alternate cycle: Record → Overdub → Play',
        text: 'Rec→Dub→Play',
        onClick: () => {
          const audio = engine();
          if (audio) { audio.setCycleOrder('rec_overdub_play'); refresh(); }
        },
      });
      const cycleGroup = el('div', { className: 'lp-ctrl-block' },
        el('span', { className: 'lp-strip-lbl', text: 'CYCLE' }),
        el('div', { className: 'lp-seg-group' }, ui.cycleRecPlayBtn, ui.cycleRecDubBtn)
      );

      const barSeg = el('div', { className: 'lp-seg-group' });
      BAR_OPTIONS.forEach((opt) => {
        const b = el('button', {
          type: 'button',
          className: 'lp-seg-btn',
          text: opt.label,
          onClick: () => {
            const audio = engine();
            if (!audio) return;
            audio.setTimingMode('grid');
            audio.setBars(opt.value);
            pushSync({ action: 'set_bars', bars: opt.value });
            refresh();
          },
        });
        ui.barBtns[opt.value] = b;
        barSeg.append(b);
      });
      ui.barGroup = el('div', { className: 'lp-ctrl-block lp-bar-block' },
        el('span', { className: 'lp-strip-lbl', text: 'BARS' }),
        barSeg
      );

      const quantSeg = el('div', { className: 'lp-seg-group' });
      QUANTIZE_OPTIONS.forEach((q) => {
        const b = el('button', {
          type: 'button',
          className: 'lp-seg-btn',
          text: q,
          onClick: () => {
            const audio = engine();
            if (audio) { audio.setQuantize(q); refresh(); }
          },
        });
        ui.quantBtns[q] = b;
        quantSeg.append(b);
      });
      ui.quantGroup = el('div', { className: 'lp-ctrl-block lp-quant-block' },
        el('span', { className: 'lp-strip-lbl', text: 'QUANT' }),
        quantSeg
      );

      ui.auditionBtn = el('button', {
        type: 'button',
        className: 'lp-act-btn is-synth',
        title: 'Audition a warm polyphonic synth chord',
        text: '♫ Play Chord',
        onClick: () => {
          const audio = engine();
          if (audio) audio.playTestChord();
        },
      });

      ui.stopAllBtn = el('button', {
        type: 'button',
        className: 'lp-act-btn is-stop',
        title: 'Stop all playing/recording loops without erasing audio',
        text: '■ Stop All',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          audio.stopAll();
          pushSync({ action: 'stop_all' });
          refresh();
        },
      });

      ui.clearAllBtn = el('button', {
        type: 'button',
        className: 'lp-act-btn is-clear',
        title: 'Clear all 8 loop tracks (also resets Freeform master cycle)',
        text: '✕ Clear All',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          const totalSlots = (audio.getState && audio.getState().slots) ? audio.getState().slots.length : 8;
          audio.clearAll();
          for (let i = 0; i < Math.max(8, totalSlots); i++) pushSync({ action: 'clear', slot: i }, i);
          refresh();
        },
      });

      async function loadNativeLooperOnTrack() {
        const sess = HX.S && HX.S.session;
        const tracks = (sess && sess.tracks) || [];
        let t = (HX.track && HX.S && HX.S.ui && HX.track(HX.S.ui.trackId)) || null;
        if (!t || t.isMaster || t.isReturn) {
          t = tracks.find((tr) => tr && tr.kind === 'audio' && !tr.isMaster && !tr.isReturn) || tracks[0] || null;
        }
        if (!t && typeof HX.addTrack === 'function') {
          await Promise.resolve(HX.addTrack('audio')).catch(() => {});
          const updated = (HX.S && HX.S.session && HX.S.session.tracks) || [];
          t = updated.slice().reverse().find((tr) => tr && !tr.isMaster && !tr.isReturn) || null;
        }
        if (!t) {
          if (HX.toast) HX.toast('Add or select a track first to load native hx-looper');
          return false;
        }
        const desc = { name: 'hx-looper', pluginId: 'hx-looper', uniqueId: 'hx-looper', type: 'CLAP', format: 'CLAP', isEffect: true };
        if (typeof HX.insertPlugin === 'function') await HX.insertPlugin(t, desc);
        else if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
          await HX.mcp.call('plugin_add', { id: t.id, pluginId: 'hx-looper', uniqueId: 'hx-looper', type: 'CLAP' });
        }
        if (HX.toast) HX.toast('Loaded Native Engine hx-looper on ' + t.name);
        return true;
      }

      const engineOn = !!(HX.mcp && HX.mcp.connected);
      ui.audioModeBadge = el('span', {
        className: 'hx-engine-badge ' + (engineOn ? 'is-bridge' : 'is-webaudio'),
        title: engineOn ? 'WebAudio Looper Console — Engine connected (load native hx-looper for zero-latency engine audio)' : 'WebAudio Looper Console — runs in browser AudioWorklet',
        text: engineOn ? 'WebAudio · Engine Ready' : 'WebAudio Looper',
      });
      ui.loadNativeLooperBtn = el('button', {
        type: 'button',
        className: 'lp-act-btn hx-load-native-btn',
        'aria-label': 'Load Native Engine hx-looper on Track',
        title: 'Insert the native engine looper plugin (hx-looper) onto the selected track',
        text: '+ Native hx-looper',
        onClick: () => { loadNativeLooperOnTrack(); },
      });
      ui.loadNativeSynthBtn = el('button', {
        type: 'button',
        className: 'lp-act-btn hx-load-native-btn',
        'aria-label': 'Load Native Engine hx-synth on Track',
        title: 'Insert native engine synth (hx-synth) on a MIDI track and bridge MPE Synth playback to the engine',
        text: '+ Native hx-synth',
        onClick: () => {
          if (HX.mpeSynth && typeof HX.mpeSynth.loadNativeEngineOnTrack === 'function') HX.mpeSynth.loadNativeEngineOnTrack();
        },
      });

      const padFlavors = (HX.sliceMidi && Array.isArray(HX.sliceMidi.PAD_FLAVORS) && HX.sliceMidi.PAD_FLAVORS.length)
        ? HX.sliceMidi.PAD_FLAVORS
        : [
            { id: 'op1-varispeed',   short: 'OP-1 Varispeed' },
            { id: 'messina-harmony', short: 'Messina Pads' },
            { id: 'cavern-delay',    short: 'Cavern Delay' },
            { id: 'broken-tape',     short: 'Broken Tape' },
            { id: 'micro-stutter',   short: 'Micro-Stutter' },
            { id: 'clean-chops',     short: 'Clean Chops' },
          ];
      ui.padFlavorSel = el('select', {
        className: 'lp-act-btn lp-pad-flavor-sel',
        'aria-label': 'Bon Iver Pad Instrument Flavor',
        title: 'Choose Bon Iver sampler flavor when slicing a loop or clip to Push 3 pads',
      }, ...padFlavors.map((f) => el('option', { value: f.id, text: f.short || f.name })));

      function encodeAudioBufferInt16B64(buf) {
        const rawSr = Number(buf.sampleRate) || 48000;
        const nCh = Math.min(2, Math.max(1, Number(buf.numberOfChannels) || 1));
        const ch0 = buf.getChannelData ? buf.getChannelData(0) : buf;
        const ch1 = nCh > 1 && buf.getChannelData ? buf.getChannelData(1) : null;
        const rawLen = ch0.length;
        // Keep base64 payload comfortably under the 1 MB server JSON limit (~260k int16 samples max -> ~700 KB b64)
        const maxFrames = Math.floor(260000 / nCh);
        const stride = rawLen > maxFrames ? Math.ceil(rawLen / maxFrames) : 1;
        const outFrames = Math.floor(rawLen / stride);
        const pcm = new Int16Array(outFrames * nCh);
        for (let i = 0; i < outFrames; i++) {
          const srcIdx = i * stride;
          const v0 = Math.max(-1, Math.min(1, ch0[srcIdx] || 0));
          pcm[i * nCh] = v0 < 0 ? Math.round(v0 * 32768) : Math.round(v0 * 32767);
          if (nCh === 2) {
            const v1 = Math.max(-1, Math.min(1, (ch1 ? ch1[srcIdx] : ch0[srcIdx]) || 0));
            pcm[i * nCh + 1] = v1 < 0 ? Math.round(v1 * 32768) : Math.round(v1 * 32767);
          }
        }
        const bytes = new Uint8Array(pcm.buffer);
        let bin = '';
        const chunk = 0x8000;
        for (let off = 0; off < bytes.length; off += chunk) {
          bin += String.fromCharCode.apply(null, bytes.subarray(off, Math.min(bytes.length, off + chunk)));
        }
        return { samples_b64: btoa(bin), channels: nCh, sr: Math.max(8000, Math.round(rawSr / stride)) };
      }

      async function sliceActiveLoopToBonIverPads() {
        if (!HX.sliceMidi || typeof HX.sliceMidi.sliceToPadInstrument !== 'function') {
          if (HX.toast) HX.toast('Pad sampler module is not loaded yet');
          return null;
        }
        const flavor = (ui.padFlavorSel && ui.padFlavorSel.value) || 'op1-varispeed';
        const audio = engine();
        const st = audio && typeof audio.getState === 'function' ? audio.getState() : null;
        const selIdx = Number(st && st.selectedSlot) || 0;
        let encoded = null;
        let clipName = 'Loop ' + (selIdx + 1);
        if (audio && typeof audio.getSlotBuffer === 'function') {
          const buf = audio.getSlotBuffer(selIdx);
          if (buf && buf.length >= 64) {
            encoded = encodeAudioBufferInt16B64(buf);
          }
        }
        // Fallback: use the currently selected track's audio clip if no live WebAudio loop buffer is recorded yet
        const tracks = (HX.S && HX.S.session && HX.S.session.tracks) || [];
        const uiSel = HX.S && HX.S.ui;
        const selTrackId = uiSel && uiSel.trackId;
        const selClipId = uiSel && uiSel.clipId;
        const srcTrack = tracks.find((tr) => tr && tr.id === selTrackId && Array.isArray(tr.clips) && tr.clips.some((c) => c && c.kind === 'audio'))
          || tracks.find((tr) => tr && Array.isArray(tr.clips) && tr.clips.some((c) => c && c.kind === 'audio'))
          || null;
        const srcClip = srcTrack && Array.isArray(srcTrack.clips)
          ? (srcTrack.clips.find((c) => c && c.id === selClipId && c.kind === 'audio') || srcTrack.clips.find((c) => c && c.kind === 'audio') || null)
          : null;
        if (!encoded && !srcClip) {
          if (HX.toast) HX.toast('Record a loop or select an audio clip first, then slice to Bon Iver Pads');
          return null;
        }
        return HX.sliceMidi.sliceToPadInstrument(srcTrack, srcClip, flavor, {
          samples_b64: encoded ? encoded.samples_b64 : null,
          channels: encoded ? encoded.channels : 1,
          sr: encoded ? encoded.sr : 48000,
          clipName: encoded ? clipName : ((srcClip && srcClip.name) || (srcTrack && srcTrack.name) || clipName),
        });
      }

      ui.sliceLooperToPadsBtn = el('button', {
        type: 'button',
        id: 'lpSliceBonIverPadsBtn',
        className: 'lp-act-btn hx-load-native-btn',
        'aria-label': 'Slice Loop or Track to Bon Iver Pad Instrument',
        title: 'Slice the active loop or selected track clip into a 16-pad Bon Iver Sampler Instrument armed for Push 3',
        text: 'Slice → Pads',
        onClick: () => { sliceActiveLoopToBonIverPads().catch((e) => HX.toast && HX.toast(e.message)); },
      });

      const actionGroup = el('div', { className: 'lp-actions-group' },
        ui.auditionBtn,
        ui.stopAllBtn,
        ui.clearAllBtn,
        ui.audioModeBadge,
        ui.loadNativeLooperBtn,
        ui.loadNativeSynthBtn,
        ui.padFlavorSel,
        ui.sliceLooperToPadsBtn
      );

      const topRow = el('div', { className: 'lp-header-row lp-header-top' }, brandGroup, inputStrip);
      const workflowRow = el('div', { className: 'lp-header-row lp-header-workflow' },
        timingGroup,
        ui.metronomeBtn,
        ui.barGroup,
        ui.quantGroup,
        cycleGroup,
        actionGroup
      );

      ui.timingBadge = el('span', { className: 'lp-timing-pill is-grid', text: 'GRID · 120 BPM' });
      ui.activeBadge = el('span', { className: 'lp-meta-pill', text: '0 / 8 ACTIVE' });

      const legendBar = el('div', { className: 'lp-legend-bar' },
        el('div', { className: 'lp-legend-text', title: 'Wheel: Tap Rec/Play/Dub · Double-Tap Stop · Hold 0.65s Delete · Drum Pad: Hold 0.45s Sound Editor · Drag X/Y MPE · Keys 1–8 loops' },
          el('strong', { text: 'Wheel:' }), ' Tap Rec/Play/Dub · Double-Tap Stop · Hold 0.65s Delete',
          el('span', { className: 'lp-dot', text: '·' }),
          el('strong', { text: 'Drum Pad:' }), ' Hold 0.45s Sound Editor · Drag X/Y MPE',
          el('span', { className: 'lp-dot', text: '·' }),
          el('span', { className: 'lp-kbd-hint', text: 'Keys 1–8 loops' })
        ),
        el('div', { className: 'lp-legend-meta' }, ui.timingBadge, ui.activeBadge)
      );

      return el('header', { className: 'lp-header' }, topRow, workflowRow, legendBar);
    }

    /* ── Build 8 Loop Channel Cards (with Per-Slot Color-Coded Source Pill + Mini Selector) ── */
    function buildSlotCard(idx) {
      const titleEl = el('span', { className: 'lp-slot-name', text: 'LOOP ' + (idx + 1) });
      const padHintEl = el('span', { className: 'lp-pad-badge', text: 'PAD ' + (idx + 1) });

      // Clickable Color-Coded Source Badge Pill (cycles Follow -> Drums -> Synth -> IN 1 -> IN 2 -> ST 1+2 -> ALL)
      const sourcePillEl = el('button', {
        type: 'button',
        className: 'lp-src-pill',
        'data-src': 'follow',
        title: 'Click to cycle locked source (Follow / Drums / Synth / IN 1 / IN 2 / ST 1+2 / ALL)',
        text: 'Follow',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          const cur = audio.getState().slots[idx].assignedSource || 'follow';
          const order = SLOT_SOURCE_ITEMS.map((x) => x.id);
          const next = order[(order.indexOf(cur) + 1) % order.length];
          audio.setSlotSource(idx, next);
          refresh();
        },
      });

      const multBadgeEl = el('span', { className: 'lp-mult-badge', text: '1×', hidden: true });
      const layerBadgeEl = el('span', { className: 'lp-layer-badge', text: 'L0' });
      const statePillEl = el('span', { className: 'lp-state-pill', text: 'EMPTY' });

      const cardHead = el('div', { className: 'lp-card-head' },
        el('div', { className: 'lp-card-id' }, titleEl, padHintEl, sourcePillEl),
        el('div', { className: 'lp-card-badges' }, multBadgeEl, layerBadgeEl, statePillEl)
      );

      const wheelCanvas = el('canvas', {
        className: 'lp-wheel-canvas',
        width: 148,
        height: 148,
        'aria-hidden': 'true',
      });
      const hubPrimary = el('span', { className: 'lp-hub-primary', text: 'TAP TO REC' });
      const hubSub = el('span', { className: 'lp-hub-sub', text: '4B · L0' });
      const wheelBtn = el('button', {
        type: 'button',
        className: 'lp-wheel-btn',
        'aria-label': 'Loop ' + (idx + 1) + ' wheel: Tap to Record/Play/Overdub, Double-tap to Stop, Hold 0.65s to Delete',
        title: 'Tap: Rec/Play/Overdub · Double-Tap: Stop · Hold 0.65s: Delete',
      },
        wheelCanvas,
        el('span', { className: 'lp-wheel-hub' }, hubPrimary, hubSub)
      );
      bindWheelPointerEvents(wheelBtn, idx);

      // 1-Click Per-Slot Source Routing Strip (Flw | Drm | Syn | In1 | In2 | St | All)
      const slotInBtns = {};
      const slotInRow = el('div', { className: 'lp-slot-inputs lp-slot-src-7', role: 'group', 'aria-label': 'Loop ' + (idx + 1) + ' Capture Source' });
      SLOT_SOURCE_ITEMS.forEach((item) => {
        const b = el('button', {
          type: 'button',
          className: 'lp-mini-in-btn',
          'data-src': item.id,
          title: item.id === 'follow' ? 'Follow active live instrument / input' : ('Lock Loop ' + (idx + 1) + ' strictly to ' + item.badge),
          text: item.short,
          onClick: () => {
            const audio = engine();
            if (!audio) return;
            audio.setSlotSource(idx, item.id);
            refresh();
          },
        });
        slotInBtns[item.id] = b;
        slotInRow.append(b);
      });

      const undoBtn = el('button', {
        type: 'button',
        className: 'lp-ctl-btn',
        title: 'Undo last overdub layer or restore cleared loop',
        text: 'Undo',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          audio.undo(idx);
          pushSync({ action: 'undo', slot: idx }, idx);
          refresh();
        },
      });

      const muteBtn = el('button', {
        type: 'button',
        className: 'lp-ctl-btn',
        title: 'Mute / Unmute loop track',
        text: 'Mute',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          audio.toggleMute(idx);
          pushSync({ action: 'mute', slot: idx }, idx);
          refresh();
        },
      });

      const soloBtn = el('button', {
        type: 'button',
        className: 'lp-ctl-btn',
        title: 'Solo loop track',
        text: 'Solo',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          audio.toggleSolo(idx);
          refresh();
        },
      });

      const revBtn = el('button', {
        type: 'button',
        className: 'lp-ctl-btn',
        title: 'Reverse playback direction',
        text: 'Rev',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          audio.toggleReverse(idx);
          refresh();
        },
      });

      const speedBtn = el('button', {
        type: 'button',
        className: 'lp-ctl-btn lp-speed-btn',
        title: 'Cycle loop playback speed (½× / 1× / 2×)',
        text: '1×',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          const cur = audio.getState().slots[idx].speed;
          const next = SPEED_CYCLE[(SPEED_CYCLE.indexOf(cur) + 1) % SPEED_CYCLE.length];
          audio.setSpeed(idx, next);
          refresh();
        },
      });

      const clearBtn = el('button', {
        type: 'button',
        className: 'lp-ctl-btn lp-clr-btn',
        title: 'Clear track immediately (or hold wheel for 0.65s)',
        text: 'Clr',
        onClick: () => handleClearSlot(idx),
      });

      const ctlRow = el('div', { className: 'lp-ctl-row' },
        undoBtn, muteBtn, soloBtn, revBtn, speedBtn, clearBtn
      );

      const levelVal = el('span', { className: 'lp-level-val', text: '85%' });
      const levelInput = el('input', {
        type: 'range',
        className: 'lp-level-slider',
        min: '0',
        max: '100',
        step: '1',
        value: '85',
        'aria-label': 'Loop ' + (idx + 1) + ' Level',
        onInput: (e) => {
          const audio = engine();
          if (!audio) return;
          const v = clamp(Number(e.target.value) / 100, 0, 1);
          audio.setLevel(idx, v);
          levelVal.textContent = Math.round(v * 100) + '%';
          levelInput.style.setProperty('--lp-pct', Math.round(v * 100) + '%');
          syncSlotLevelToPush(idx, v);
        },
      });
      levelInput.style.setProperty('--lp-pct', '85%');

      const levelRow = el('div', { className: 'lp-level-row' },
        el('span', { className: 'lp-level-lbl', text: 'LVL' }),
        levelInput,
        levelVal
      );

      const cardEl = el('article', { className: 'lp-card', 'data-slot': String(idx), 'data-state': 'empty' },
        cardHead,
        el('div', { className: 'lp-wheel-wrap' }, wheelBtn),
        slotInRow,
        ctlRow,
        levelRow
      );

      ui.slotCards[idx] = {
        cardEl,
        padHintEl,
        sourcePillEl,
        multBadgeEl,
        layerBadgeEl,
        statePillEl,
        canvas: wheelCanvas,
        wheelBtn,
        hubPrimary,
        hubSub,
        slotInBtns,
        undoBtn,
        muteBtn,
        soloBtn,
        revBtn,
        speedBtn,
        clearBtn,
        levelInput,
        levelVal,
      };

      return cardEl;
    }

    /* ── Build 1-Tap Live Performance Switcher Bar + Inline Drum Editor + 3×8 MPE Pad Dock ── */
    function bindMpeDrumPadEvents(btn, pad) {
      btn.addEventListener('pointerdown', (e) => {
        if (e.button !== 0 && e.pointerType === 'mouse') return;
        e.preventDefault();
        if (typeof btn.setPointerCapture === 'function' && e.pointerId != null) {
          try { btn.setPointerCapture(e.pointerId); } catch (_) {}
        }

        const rect = typeof btn.getBoundingClientRect === 'function'
          ? btn.getBoundingClientRect()
          : { left: 0, top: 0, width: 90, height: 48 };
        const x = rect.width > 0 ? clamp(((e.clientX - rect.left) / rect.width) * 2 - 1, -1, 1) : 0;
        const y = rect.height > 0 ? clamp(1 - (e.clientY - rect.top) / rect.height, 0, 1) : 0.5;
        const z = e.pressure > 0 ? clamp(e.pressure, 0, 1) : 0.35;

        const audio = engine();
        if (audio && typeof audio.triggerDrum === 'function') {
          audio.triggerDrum(pad.id, 0.9, { x, y, z, pitchBend: x, slideY: y, pressureZ: z });
        } else {
          flashDrumPad(pad.id, pad.label);
        }

        // Shift+Click opens Drum Sound Editor immediately
        if (e.shiftKey) {
          openDrumEditor(pad.id, pad.row, pad.col);
          return;
        }

        const pidKey = e.pointerId != null ? e.pointerId : ('mouse-' + pad.id);
        const holdTimer = setTimeout(() => {
          const rec = activeDrumPointers.get(pidKey);
          if (!rec || rec.moved) return;
          rec.editorOpened = true;
          btn.classList.remove('is-holding-edit');
          openDrumEditor(pad.id, pad.row, pad.col);
        }, HOLD_EDIT_DRUM_MS);

        btn.classList.add('is-holding-edit');
        activeDrumPointers.set(pidKey, {
          pad,
          btn,
          startX: e.clientX || 0,
          startY: e.clientY || 0,
          rect,
          moved: false,
          editorOpened: false,
          holdTimer,
        });
      });

      btn.addEventListener('pointermove', (e) => {
        const pidKey = e.pointerId != null ? e.pointerId : ('mouse-' + pad.id);
        const rec = activeDrumPointers.get(pidKey);
        if (!rec) return;
        const dx = (e.clientX || 0) - rec.startX;
        const dy = (e.clientY || 0) - rec.startY;
        if (!rec.moved && Math.hypot(dx, dy) >= MPE_DRAG_CANCEL_PX) {
          rec.moved = true;
          if (rec.holdTimer) { clearTimeout(rec.holdTimer); rec.holdTimer = null; }
          btn.classList.remove('is-holding-edit');
          btn.classList.add('is-mpe-drag');
        }
        const x = clamp(dx / Math.max(40, rec.rect.width || 90), -1, 1);
        const y = rec.rect.height > 0 ? clamp(1 - ((e.clientY || 0) - rec.rect.top) / rec.rect.height, 0, 1) : 0.5;
        const z = e.pressure > 0 ? clamp(e.pressure, 0, 1) : (rec.moved ? 0.65 : 0.4);
        const audio = engine();
        if (audio && typeof audio.modulateDrum === 'function') {
          audio.modulateDrum(pad.id, { x, y, z, pitchBend: x, slideY: y, pressureZ: z });
        }
      });

      const endDrag = (e) => {
        const pidKey = e.pointerId != null ? e.pointerId : ('mouse-' + pad.id);
        const rec = activeDrumPointers.get(pidKey);
        if (!rec) return;
        if (rec.holdTimer) clearTimeout(rec.holdTimer);
        activeDrumPointers.delete(pidKey);
        btn.classList.remove('is-holding-edit', 'is-mpe-drag');
        const audio = engine();
        if (audio && typeof audio.releaseDrum === 'function') {
          audio.releaseDrum(pad.id);
        }
      };

      btn.addEventListener('pointerup', endDrag);
      btn.addEventListener('pointercancel', endDrag);
      btn.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        openDrumEditor(pad.id, pad.row, pad.col);
      });
      btn.addEventListener('keydown', (e) => {
        if (e.repeat) return;
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          const audio = engine();
          if (audio && typeof audio.triggerDrum === 'function') audio.triggerDrum(pad.id, 0.9);
        } else if (e.key === 'e' || e.key === 'E') {
          e.preventDefault();
          openDrumEditor(pad.id, pad.row, pad.col);
        }
      });
    }

    function bindMpeSynthPadEvents(btn, pad) {
      btn.addEventListener('pointerdown', (e) => {
        if (e.button !== 0 && e.pointerType === 'mouse') return;
        e.preventDefault();
        if (typeof btn.setPointerCapture === 'function' && e.pointerId != null) {
          try { btn.setPointerCapture(e.pointerId); } catch (_) {}
        }

        const rect = typeof btn.getBoundingClientRect === 'function'
          ? btn.getBoundingClientRect()
          : { left: 0, top: 0, width: 90, height: 48 };
        const y = rect.height > 0 ? clamp(1 - (e.clientY - rect.top) / rect.height, 0, 1) : 0.5;
        const z = e.pressure > 0 ? clamp(e.pressure, 0, 1) : 0.45;
        const pidKey = e.pointerId != null ? e.pointerId : ('mouse-' + pad.midi);
        const voiceId = 'spad-' + pidKey + '-' + pad.midi;

        btn.classList.add('is-hit');
        if (ui.drumLastBadge) ui.drumLastBadge.textContent = perf.patchName.toUpperCase() + ' · ' + pad.label;

        const audio = engine();
        if (audio && typeof audio.noteOnSynth === 'function') {
          audio.noteOnSynth(voiceId, pad.midi, 0.85, { x: 0, y, z, pitchBend: 0, slideY: y, pressureZ: z });
        }

        activeSynthPointers.set(pidKey, {
          voiceId,
          pad,
          btn,
          startX: e.clientX || 0,
          rect,
        });
      });

      btn.addEventListener('pointermove', (e) => {
        const pidKey = e.pointerId != null ? e.pointerId : ('mouse-' + pad.midi);
        const rec = activeSynthPointers.get(pidKey);
        if (!rec) return;
        const dx = (e.clientX || 0) - rec.startX;
        const x = clamp(dx / Math.max(45, rec.rect.width || 90), -1, 1);
        const y = rec.rect.height > 0 ? clamp(1 - ((e.clientY || 0) - rec.rect.top) / rec.rect.height, 0, 1) : 0.5;
        const z = e.pressure > 0 ? clamp(e.pressure, 0, 1) : 0.6;
        const audio = engine();
        if (audio && typeof audio.modulateSynth === 'function') {
          audio.modulateSynth(rec.voiceId, { x, y, z, pitchBend: x, slideY: y, pressureZ: z });
        }
      });

      const endNote = (e) => {
        const pidKey = e.pointerId != null ? e.pointerId : ('mouse-' + pad.midi);
        const rec = activeSynthPointers.get(pidKey);
        if (!rec) return;
        activeSynthPointers.delete(pidKey);
        btn.classList.remove('is-hit');
        const audio = engine();
        if (audio && typeof audio.noteOffSynth === 'function') {
          audio.noteOffSynth(rec.voiceId);
        }
      };

      btn.addEventListener('pointerup', endNote);
      btn.addEventListener('pointercancel', endNote);
      btn.addEventListener('keydown', (e) => {
        if (e.repeat) return;
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          const audio = engine();
          if (audio && typeof audio.playTestNote === 'function') audio.playTestNote(pad.midi, 0.82, 0.55);
        }
      });
    }

    function renderPerfDockContents() {
      if (!ui.padGridEl) return;

      // Update Switcher Buttons active states
      PERF_SWITCHER_TABS.forEach((t) => {
        const b = ui.switcherBtns[t.id];
        if (!b) return;
        b.classList.toggle('is-active', perf.activeTab === t.id);
      });

      const isAudioTab = perf.activeTab === 'input_1' || perf.activeTab === 'input_2' || perf.activeTab === 'stereo_1_2';
      if (ui.kitToolbar) ui.kitToolbar.hidden = perf.padMode !== 'drums';
      if (ui.synthToolbar) ui.synthToolbar.hidden = perf.padMode !== 'synth';
      if (ui.audioInBanner) {
        ui.audioInBanner.hidden = !isAudioTab;
        if (isAudioTab) {
          const lbl = perf.activeTab === 'input_1' ? 'AUDIO INPUT 1 (CH 0)' : (perf.activeTab === 'input_2' ? 'AUDIO INPUT 2 (CH 1 / PUSH 3 IN 2)' : 'STEREO AUDIO INPUT 1+2');
          ui.audioInBanner.textContent = 'LIVE CAPTURE ARMED: ' + lbl + ' — Drums & Synth remain audible on monitors with zero capture bleed';
        }
      }

      // Update Synth Toolbar Patch Picker & Scale Controls
      if (perf.padMode === 'synth' && ui.patchSelect) {
        const patches = getCategoryPatches(perf.synthCategory);
        ui.patchSelect.replaceChildren();
        patches.forEach((p, i) => {
          ui.patchSelect.append(el('option', { value: p.id, text: (i + 1) + '. ' + (p.name || p.label || p.id) }));
        });
        if (!patches.some((p) => p.id === perf.patchId) && patches[0]) {
          perf.patchId = patches[0].id;
          perf.patchName = patches[0].name || patches[0].label || patches[0].id;
        }
        ui.patchSelect.value = perf.patchId;
      }
      if (ui.inKeyBtn) {
        ui.inKeyBtn.textContent = perf.inKey ? 'In-Key' : 'Chromatic';
        ui.inKeyBtn.classList.toggle('is-active', perf.inKey);
      }
      if (ui.octValSpan) ui.octValSpan.textContent = 'Oct ' + perf.octave;

      // Rebuild 3×8 Pad Grid (24 MPE Drum Pads OR 24 Scale-Locked MPE Synth Pads)
      ui.padGridEl.replaceChildren();
      ui.drumPadEls = {};
      ui.padGridEl.setAttribute('data-pad-mode', perf.padMode);

      if (perf.padMode === 'drums') {
        const pads = getDrumPadsSpec();
        const ordered = pads.slice().sort((a, b) => (b.row - a.row) || (a.col - b.col));
        ordered.forEach((pad) => {
          const isEditing = editor.open && editor.padId === pad.id;
          const btn = el('button', {
            type: 'button',
            className: 'lp-drum-pad' + (isEditing ? ' is-editing' : ''),
            'data-drum': pad.id,
            'data-color': pad.color || 'amber',
            'data-cat': pad.category || 'drum',
            title: pad.label + ' · Drag X/Y for 3D MPE · Hold 0.45s or Right-Click for Sound Editor',
          },
            el('span', { className: 'lp-drum-pad-row', text: 'R' + (pad.row + 1) + '·' + (pad.col + 1) }),
            el('span', { className: 'lp-drum-pad-lbl', text: pad.label }),
            el('span', { className: 'lp-pad-hold-bar' })
          );
          bindMpeDrumPadEvents(btn, pad);
          ui.drumPadEls[pad.id] = btn;
          ui.padGridEl.append(btn);
        });
      } else {
        const grid = buildScalePadGrid(3, 8);
        const ordered = grid.slice().sort((a, b) => (b.row - a.row) || (a.col - b.col));
        const catColor = perf.synthCategory === 'bass' ? 'cobalt'
          : (perf.synthCategory === 'lead' ? 'amber'
            : (perf.synthCategory === 'pad' ? 'violet' : 'teal'));

        ordered.forEach((pad) => {
          const isRoot = !!(pad.isRoot || pad.is_root);
          const inScale = pad.inScale !== false && pad.in_scale !== false;
          const color = isRoot ? 'magenta' : (inScale ? catColor : 'slate');
          const btn = el('button', {
            type: 'button',
            className: 'lp-drum-pad lp-synth-pad' + (isRoot ? ' is-root' : '') + (!inScale ? ' is-out-scale' : ''),
            'data-midi': String(pad.midi),
            'data-color': color,
            title: (pad.label || ('MIDI ' + pad.midi)) + ' · ' + perf.patchName + ' · Drag X Pitch / Y Filter',
          },
            el('span', { className: 'lp-drum-pad-row', text: isRoot ? 'ROOT' : ('M' + pad.midi) }),
            el('span', { className: 'lp-drum-pad-lbl', text: pad.label || NOTE_NAMES[pad.midi % 12] })
          );
          bindMpeSynthPadEvents(btn, pad);
          ui.padGridEl.append(btn);
        });
      }
    }

    function buildPerfDock() {
      // 1-Tap Live Performance Switcher Bar
      const switcherSeg = el('div', { className: 'lp-switcher-seg', role: 'tablist', 'aria-label': 'Live Instrument & Audio Input Switcher' });
      PERF_SWITCHER_TABS.forEach((tab) => {
        const b = el('button', {
          type: 'button',
          className: 'lp-sw-btn' + (tab.kind === 'audio' ? ' is-audio-tab' : ''),
          'data-tab': tab.id,
          title: tab.kind === 'synth'
            ? ('Activate ' + tab.label + ' MPE Synth (tap again to cycle 5 patches live!)')
            : ('Switch live capture to ' + tab.label),
          text: tab.label,
          onClick: () => selectPerfTab(tab.id),
        });
        ui.switcherBtns[tab.id] = b;
        switcherSeg.append(b);
      });

      ui.liveRigBtn = el('button', {
        type: 'button',
        className: 'lp-liverig-btn',
        title: 'Assign L1-L2 Drums, L3-L4 Synth, L5 Input 1, L6 Input 2, L7 Stereo 1+2, L8 All Mix',
        text: '⚡ Live Rig',
        onClick: () => {
          const audio = engine();
          if (!audio) return;
          audio.applyLiveRigPreset();
          perf.liveRigFlashUntil = nowMs() + 900;
          if (ui.drumLastBadge) ui.drumLastBadge.textContent = 'LIVE RIG ASSIGNED (L1-8)';
          refresh();
        },
      });

      // Kit Preset Toolbar (shown in DRUMS mode)
      ui.kitSelect = el('select', {
        className: 'lp-compact-select',
        'aria-label': 'MPE Drum Kit Preset',
        onChange: (e) => {
          perf.kitId = e.target.value;
          if (HX.mpeDrums && typeof HX.mpeDrums.setKit === 'function') {
            try { HX.mpeDrums.setKit(perf.kitId); } catch (_) {}
          }
          if (ui.drumLastBadge) ui.drumLastBadge.textContent = 'KIT: ' + perf.kitId.replace(/_/g, ' ').toUpperCase();
        },
      });
      const availableKits = (HX.mpeDrums && Array.isArray(HX.mpeDrums.KITS) && HX.mpeDrums.KITS.length)
        ? HX.mpeDrums.KITS
        : KIT_PRESETS;
      availableKits.forEach((k) => {
        ui.kitSelect.append(el('option', { value: k.id, text: k.label || k.name || k.id }));
      });
      ui.kitSelect.value = perf.kitId;

      ui.editPadBtn = el('button', {
        type: 'button',
        className: 'lp-mini-tool-btn',
        title: 'Open / Close Inline Drum Pad Sound Editor (or hold any drum pad 0.45s)',
        text: '✎ Sound Editor',
        onClick: () => {
          if (editor.open) closeDrumEditor();
          else openDrumEditor(editor.padId, editor.row, editor.col);
        },
      });

      ui.kitToolbar = el('div', { className: 'lp-context-tools' },
        el('span', { className: 'lp-strip-lbl', text: 'KIT' }),
        ui.kitSelect,
        ui.editPadBtn
      );

      // Synth Patch + Scale + Octave Toolbar (shown in BASS / LEAD / PAD / STR/KEY modes)
      ui.patchSelect = el('select', {
        className: 'lp-compact-select lp-patch-select',
        'aria-label': 'MPE Synth Patch',
        onChange: (e) => {
          const patches = getCategoryPatches(perf.synthCategory);
          const idx = patches.findIndex((p) => p.id === e.target.value);
          if (idx >= 0) {
            perf.categoryPatchIdx[perf.synthCategory] = idx;
            applySynthPatch(patches[idx]);
            if (ui.drumLastBadge) ui.drumLastBadge.textContent = 'PATCH: ' + perf.patchName.toUpperCase();
          }
        },
      });

      ui.rootSelect = el('select', {
        className: 'lp-compact-select lp-root-select',
        'aria-label': 'Scale Root Note',
        onChange: (e) => {
          perf.rootNote = clamp(Number(e.target.value), 0, 11);
          syncSynthScaleToEngines();
          renderPerfDockContents();
        },
      });
      NOTE_NAMES.forEach((n, idx) => {
        ui.rootSelect.append(el('option', { value: String(idx), text: n }));
      });
      ui.rootSelect.value = String(perf.rootNote);

      ui.scaleSelect = el('select', {
        className: 'lp-compact-select lp-scale-select',
        'aria-label': 'Scale Mode',
        onChange: (e) => {
          perf.scaleKey = e.target.value;
          syncSynthScaleToEngines();
          renderPerfDockContents();
        },
      });
      Object.keys(SCALE_DEFS).forEach((k) => {
        ui.scaleSelect.append(el('option', { value: k, text: SCALE_DEFS[k].label }));
      });
      ui.scaleSelect.value = perf.scaleKey;

      ui.inKeyBtn = el('button', {
        type: 'button',
        className: 'lp-mini-tool-btn is-active',
        text: 'In-Key',
        onClick: () => {
          perf.inKey = !perf.inKey;
          syncSynthScaleToEngines();
          renderPerfDockContents();
        },
      });

      ui.octValSpan = el('span', { className: 'lp-oct-val', text: 'Oct ' + perf.octave });
      ui.octMinusBtn = el('button', {
        type: 'button',
        className: 'lp-mini-tool-btn lp-oct-btn',
        text: '−',
        'aria-label': 'Octave Down',
        onClick: () => {
          perf.octave = clamp(perf.octave - 1, 1, 6);
          syncSynthScaleToEngines();
          renderPerfDockContents();
        },
      });
      ui.octPlusBtn = el('button', {
        type: 'button',
        className: 'lp-mini-tool-btn lp-oct-btn',
        text: '+',
        'aria-label': 'Octave Up',
        onClick: () => {
          perf.octave = clamp(perf.octave + 1, 1, 6);
          syncSynthScaleToEngines();
          renderPerfDockContents();
        },
      });

      ui.synthToolbar = el('div', { className: 'lp-context-tools', hidden: true },
        ui.patchSelect,
        ui.rootSelect,
        ui.scaleSelect,
        ui.inKeyBtn,
        el('div', { className: 'lp-oct-group' }, ui.octMinusBtn, ui.octValSpan, ui.octPlusBtn)
      );

      ui.dockToggleBtn = el('button', {
        type: 'button',
        className: 'lp-drum-toggle',
        'aria-expanded': String(dockOpen),
        text: dockOpen ? '▾ 24-Pad MPE Deck' : '▸ 24-Pad MPE Deck',
        onClick: () => {
          dockOpen = !dockOpen;
          if (ui.dockBody) ui.dockBody.hidden = !dockOpen;
          if (ui.perfDock) ui.perfDock.classList.toggle('is-collapsed', !dockOpen);
          ui.dockToggleBtn.setAttribute('aria-expanded', String(dockOpen));
          ui.dockToggleBtn.textContent = (dockOpen ? '▾ ' : '▸ ') + '24-Pad MPE Deck';
        },
      });

      ui.drumLastBadge = el('span', { className: 'lp-drum-last', text: 'DRUMS · ZERO-BLEED BUS' });

      const switcherRow = el('div', { className: 'lp-switcher-bar' },
        ui.dockToggleBtn,
        switcherSeg,
        ui.liveRigBtn,
        ui.kitToolbar,
        ui.synthToolbar,
        ui.drumLastBadge
      );

      ui.audioInBanner = el('div', { className: 'lp-audio-banner', hidden: true });

      // Inline Drum Sound Editor Drawer (3 pages × 8 parameters)
      ui.editorTitle = el('span', { className: 'lp-ed-title', text: 'DRUM SOUND EDITOR' });
      ui.editorPageBtns = DRUM_EDITOR_PAGES.map((pg, idx) =>
        el('button', {
          type: 'button',
          className: 'lp-ed-page-btn' + (idx === 0 ? ' is-active' : ''),
          text: pg.label,
          onClick: () => {
            editor.page = idx;
            if (HX.push3 && typeof HX.push3.setDrumEditorPage === 'function') {
              try { HX.push3.setDrumEditorPage(idx); } catch (_) {}
            }
            renderDrumEditorDrawer();
          },
        })
      );

      const edAuditionBtn = el('button', {
        type: 'button',
        className: 'lp-mini-tool-btn',
        text: '▶ Hit',
        onClick: () => {
          const audio = engine();
          if (audio && typeof audio.triggerDrum === 'function') audio.triggerDrum(editor.padId, 0.92);
        },
      });
      const edCloseBtn = el('button', {
        type: 'button',
        className: 'lp-mini-tool-btn lp-ed-close',
        text: '✕',
        'aria-label': 'Close Drum Sound Editor',
        onClick: () => closeDrumEditor(),
      });

      ui.editorParamsGrid = el('div', { className: 'lp-ed-grid' });
      ui.editorDrawer = el('div', { className: 'lp-editor-drawer', hidden: true, role: 'region', 'aria-label': 'Live Drum Pad Sound Editor' },
        el('div', { className: 'lp-ed-head' },
          ui.editorTitle,
          el('div', { className: 'lp-ed-pages' }, ui.editorPageBtns),
          el('div', { className: 'lp-ed-actions' }, edAuditionBtn, edCloseBtn)
        ),
        ui.editorParamsGrid
      );

      ui.padGridEl = el('div', { className: 'lp-drum-grid', role: 'group', 'aria-label': '24-Pad Push 3 MPE Drum & Synth Matrix' });
      ui.dockBody = el('div', { className: 'lp-drum-body' },
        ui.audioInBanner,
        ui.editorDrawer,
        ui.padGridEl
      );
      ui.dockBody.hidden = !dockOpen;

      ui.perfDock = el('section', {
        className: 'lp-drum-dock' + (dockOpen ? '' : ' is-collapsed'),
        'aria-label': 'Live Performance Switcher & 24-Pad MPE Deck',
      }, switcherRow, ui.dockBody);

      renderPerfDockContents();
      return ui.perfDock;
    }

    /* ── Sync DOM Controls from Engine State ── */
    function refresh() {
      if (!mounted) return;
      wakeDeck(false);
      const audio = engine();
      if (!audio) return;
      const st = audio.getState();
      const isFree = st.timingMode === 'freeform';

      HEADER_INPUT_ITEMS.forEach((item) => {
        const b = ui.globalInputBtns[item.id];
        if (b) b.classList.toggle('is-active', st.globalInput === item.id);
      });

      if (ui.monitorBtn) ui.monitorBtn.classList.toggle('is-active', !!st.monitor);

      if (ui.inputStatusBadge) {
        let txt = 'DRUMS BUS';
        let cls = 'lp-input-status';
        if (st.globalInput === 'drums') {
          txt = 'DRUMS BUS';
          cls += ' is-ok';
        } else if (st.globalInput === 'synth') {
          txt = (st.activeSourceLabel || 'SYNTH') + ' BUS';
          cls += ' is-ok';
        } else if (st.globalInput === 'all') {
          txt = 'ALL MIX BUS';
          cls += ' is-live';
        } else if (st.inputStatus === 'ready') {
          txt = st.globalInput === 'input_1' ? 'LIVE CH 1' : (st.globalInput === 'input_2' ? 'LIVE CH 2' : 'LIVE CH 1+2');
          cls += ' is-live';
        } else if (st.inputStatus === 'requesting') {
          txt = 'CONNECTING...';
          cls += ' is-warn';
        } else if (st.inputStatus === 'denied') {
          txt = 'MIC DENIED';
          cls += ' is-err';
        } else if (st.inputStatus === 'unavailable') {
          txt = 'NO AUDIO IN';
          cls += ' is-warn';
        } else {
          txt = 'ARM INPUT';
        }
        ui.inputStatusBadge.textContent = txt;
        ui.inputStatusBadge.className = cls;
      }

      if (ui.deviceSelect && Array.isArray(st.availableInputs)) {
        const wantCount = st.availableInputs.length + 1;
        if (ui.deviceSelect.options.length !== wantCount) {
          ui.deviceSelect.replaceChildren(el('option', { value: '', text: 'Default Interface' }));
          st.availableInputs.forEach((d) => {
            ui.deviceSelect.append(el('option', { value: d.deviceId, text: d.label.slice(0, 32) }));
          });
        }
        if (ui.deviceSelect.value !== (st.inputDeviceId || '')) {
          ui.deviceSelect.value = st.inputDeviceId || '';
        }
        ui.deviceSelect.hidden = st.availableInputs.length === 0;
      }

      if (ui.timingGridBtn) ui.timingGridBtn.classList.toggle('is-active', !isFree);
      if (ui.timingFreeBtn) ui.timingFreeBtn.classList.toggle('is-active', isFree);
      if (ui.metronomeBtn) {
        ui.metronomeBtn.disabled = isFree;
        ui.metronomeBtn.classList.toggle('is-active', !isFree && !!st.metronome);
      }
      if (ui.barGroup) ui.barGroup.classList.toggle('is-dimmed', isFree);
      if (ui.quantGroup) ui.quantGroup.classList.toggle('is-dimmed', isFree);

      if (ui.timingBadge) {
        if (!isFree) {
          ui.timingBadge.textContent = 'GRID · ' + Math.round(st.tempo) + ' BPM' + (st.metronome ? ' · CLICK ON' : '');
          ui.timingBadge.className = 'lp-timing-pill is-grid';
        } else if (st.masterDurationSec !== null && st.masterDurationSec > 0) {
          const durTxt = Number(st.masterDurationSec).toFixed(2) + 's';
          const bpmTxt = st.impliedBpm ? ' (' + Math.round(st.impliedBpm) + ' BPM)' : '';
          ui.timingBadge.textContent = 'FREEFORM · MASTER ' + durTxt + bpmTxt;
          ui.timingBadge.className = 'lp-timing-pill is-freeform is-locked';
        } else {
          ui.timingBadge.textContent = 'FREEFORM · TAP 1ST LOOP TO SET MASTER';
          ui.timingBadge.className = 'lp-timing-pill is-freeform';
        }
      }

      if (ui.cycleRecPlayBtn) ui.cycleRecPlayBtn.classList.toggle('is-active', st.cycleOrder === 'rec_play_overdub');
      if (ui.cycleRecDubBtn) ui.cycleRecDubBtn.classList.toggle('is-active', st.cycleOrder === 'rec_overdub_play');

      BAR_OPTIONS.forEach((opt) => {
        const b = ui.barBtns[opt.value];
        if (b) b.classList.toggle('is-active', !isFree && st.defaultBars === opt.value);
      });
      QUANTIZE_OPTIONS.forEach((q) => {
        const b = ui.quantBtns[q];
        if (b) b.classList.toggle('is-active', !isFree && st.quantize === q);
      });

      const activeCount = st.slots.filter((s) => s.has_audio).length;
      const totalSlots = Math.max(8, st.slots.length || 8);
      if (ui.activeBadge) ui.activeBadge.textContent = activeCount + ' / ' + totalSlots + ' ACTIVE';

      if (ui.liveRigBtn) {
        ui.liveRigBtn.classList.toggle('is-flash', perf.liveRigFlashUntil > nowMs());
      }

      for (let i = 0; i < 8; i++) {
        const s = st.slots[i];
        const card = ui.slotCards[i];
        if (!s || !card) continue;
        const theme = STATE_COLORS[s.state] || STATE_COLORS.empty;

        card.cardEl.setAttribute('data-state', s.state);
        card.cardEl.classList.toggle('is-selected', st.selectedSlot === i);
        card.cardEl.classList.toggle('has-audio', !!s.has_audio);

        // Per-slot Color-Coded Source Badge Pill
        const assigned = s.assignedSource || 'follow';
        const pillSrcAttr = assigned === 'follow'
          ? (s.sourceBadge ? (s.effectiveInput || 'follow') : 'follow')
          : assigned;
        const pillText = assigned === 'follow'
          ? (s.sourceBadge ? s.sourceBadge : 'Follow')
          : (s.sourceBadge || assigned.toUpperCase());
        card.sourcePillEl.textContent = pillText;
        card.sourcePillEl.setAttribute('data-src', pillSrcAttr);
        card.sourcePillEl.classList.toggle('is-locked', assigned !== 'follow');

        card.statePillEl.textContent = theme.label;
        card.statePillEl.style.color = theme.text;
        card.layerBadgeEl.textContent = 'L' + (s.layers || 0);
        card.layerBadgeEl.classList.toggle('has-layers', (s.layers || 0) > 0);

        const showMult = isFree && s.has_audio;
        card.multBadgeEl.hidden = !showMult;
        if (showMult) card.multBadgeEl.textContent = (s.multiplier || 1) + '×';

        let lenPart;
        if (isFree) {
          if (s.has_audio) {
            lenPart = (s.multiplier || 1) + '×' + (s.durationSec ? ' · ' + Number(s.durationSec).toFixed(2) + 's' : '');
          } else {
            lenPart = st.masterDurationSec ? 'SYNC ×N' : 'MASTER';
          }
        } else {
          lenPart = s.bars + 'B';
        }
        card.hubSub.textContent = lenPart + ' · L' + (s.layers || 0) + (s.reverse ? ' · REV' : '') + (s.speed !== 1 ? ' · ' + formatSpeed(s.speed) : '');

        SLOT_SOURCE_ITEMS.forEach((item) => {
          const b = card.slotInBtns[item.id];
          if (!b) return;
          const isAssigned = assigned === item.id;
          const isEffectiveFollow = assigned === 'follow' && item.id === s.effectiveInput;
          b.classList.toggle('is-active', isAssigned || isEffectiveFollow);
          b.classList.toggle('is-override', isAssigned && item.id !== 'follow');
        });

        card.undoBtn.disabled = !s.can_undo;
        card.muteBtn.classList.toggle('is-active', !!s.muted || s.state === 'muted');
        card.soloBtn.classList.toggle('is-active', !!s.solo);
        card.revBtn.classList.toggle('is-active', !!s.reverse);
        card.speedBtn.textContent = formatSpeed(s.speed);
        card.speedBtn.classList.toggle('is-active', s.speed !== 1);
        card.clearBtn.disabled = !s.has_audio && s.state === 'empty';

        const pct = Math.round(clamp(s.level, 0, 1) * 100);
        if (document.activeElement !== card.levelInput) {
          card.levelInput.value = String(pct);
        }
        card.levelInput.style.setProperty('--lp-pct', pct + '%');
        card.levelVal.textContent = pct + '%';
      }
    }

    /* ── Mount / Unmount Lifecycle ── */
    function isViewActive() {
      if (!host) return false;
      const appEl = document.getElementById('app');
      if (appEl && appEl.dataset && appEl.dataset.view) {
        return appEl.dataset.view === 'looper';
      }
      return host.offsetParent !== null;
    }

    /* Wave 42: shrink the loop wheels just enough that both rows of loops (1-4 and 5-8) fit the visible
       deck on laptop-height screens; the drum dock below stays a scroll away. Two-row (4-column) layout only. */
    function fitDeck() {
      if (!rootEl || !rootEl.isConnected) return;
      const grid = rootEl.querySelector('.lp-grid');
      const card = grid && grid.querySelector('.lp-card');
      const wrap = card && card.querySelector('.lp-wheel-wrap');
      if (!grid || !card || !wrap || !rootEl.clientHeight) return;
      const cols = getComputedStyle(grid).gridTemplateColumns.split(' ').filter(Boolean).length;
      const natural = Math.min(164, Math.max(124, (root.innerWidth || 1440) * 0.122));
      const clear = () => { grid.classList.remove('lp-fit'); grid.style.removeProperty('--lp-wheel'); };
      if (cols < 4) { clear(); return; }
      grid.classList.add('lp-fit');
      const rc = rootEl.getBoundingClientRect();
      const gridTop = grid.getBoundingClientRect().top - rc.top + rootEl.scrollTop;
      const padB = parseFloat(getComputedStyle(rootEl).paddingBottom) || 0;
      const gap = parseFloat(getComputedStyle(grid).rowGap) || 10;
      const rowH = (rootEl.clientHeight - gridTop - padB - gap) / 2;
      const wrapPad = (parseFloat(getComputedStyle(wrap).paddingTop) || 0) + (parseFloat(getComputedStyle(wrap).paddingBottom) || 0);
      const fixed = card.getBoundingClientRect().height - wrap.getBoundingClientRect().height + wrapPad;
      const wheel = Math.floor(rowH - fixed - 1);
      if (wheel >= natural) { clear(); return; }
      grid.style.setProperty('--lp-wheel', Math.max(84, wheel) + 'px');
    }

    function mount(hostEl) {
      const target = hostEl || (typeof document !== 'undefined' ? document.getElementById('viewLooper') : null);
      if (!target) throw new Error('HX.looperView.mount requires a host element');
      if (mounted) unmount();

      host = target;
      host.classList.add('view-looper');
      host.replaceChildren();

      const header = buildHeader();
      const grid = el('div', { className: 'lp-grid', role: 'region', 'aria-label': '8-Slot Loop Station Deck' });
      for (let i = 0; i < 8; i++) {
        grid.append(buildSlotCard(i));
      }
      const perfDock = buildPerfDock();

      rootEl = el('div', { className: 'lp-console' }, header, grid, perfDock);
      host.append(rootEl);
      mounted = true;

      renderHardwarePills();
      probeWebMidiOnce();
      if (HX.controllerCompanion && typeof HX.controllerCompanion.maybePromptLooperTour === 'function') {
        HX.controllerCompanion.maybePromptLooperTour();
      }

      const audio = engine();
      if (audio) {
        unsubAudio = audio.on('state', () => refresh());
        unsubInput = audio.on('input', () => refresh());
        unsubDrum = audio.on('drum', (hit) => {
          if (hit && hit.drumId) flashDrumPad(hit.drumId, hit.label);
          wakeDeck(true);                 // the input meter shows the hit
        });
        unsubSynth = audio.on('synth', () => wakeDeck(true));
        if (typeof audio.listAudioInputs === 'function') {
          audio.listAudioInputs();
        }
      }

      keyHandler = (e) => {
        if (!e || e.defaultPrevented) return;
        if (!mounted || !isViewActive()) return;
        if (HX.modalOpen && HX.modalOpen()) return;
        const tag = e.target && e.target.tagName ? e.target.tagName.toLowerCase() : '';
        if (tag === 'input' || tag === 'textarea' || tag === 'select' || (e.target && e.target.isContentEditable)) return;
        if (e.metaKey || e.ctrlKey || e.altKey) return;
        if (e.code && /^Digit[1-8]$/.test(e.code)) {
          e.preventDefault();
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const slotIdx = Number(e.code.slice(5)) - 1;
          if (e.shiftKey) handleDoubleTap(slotIdx);
          else handleSingleTap(slotIdx);
        }
      };
      if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
        window.addEventListener('keydown', keyHandler);
      }

      if (HX.push3 && typeof HX.push3.getState === 'function') {
        const p3 = HX.push3.getState();
        if (p3) {
          hw.pushConnected = !!p3.hardwareConnected;
          hw.pushModel = p3.hardwareModel || '';
          hw.pushFps = Number(p3.measuredFps || 0);
          renderHardwarePills();
        }
      }
      pollPushStatus();
      pollTimer = setInterval(pollPushStatus, STATUS_POLL_MS);

      /* The drawing loop sleeps while nothing on the deck moves (see animationFrame). What wakes it, besides
         refresh() and the engine messages above: a press or key on the deck, the Looper view, the browser tab
         or the engine screen coming back, and a new deck size. */
      const press = () => wakeDeck(true);
      const letGo = () => wakeDeck(false);
      if (typeof rootEl.addEventListener === 'function') {
        ['pointerdown', 'keydown'].forEach((ev) => rootEl.addEventListener(ev, press, true));
        ['pointerup', 'pointercancel', 'keyup', 'input', 'change'].forEach((ev) => rootEl.addEventListener(ev, letGo, true));
      }
      if (typeof HX.on === 'function') {
        unsubApp = ['view', 'mode'].map((ev) => HX.on(ev, () => wakeDeck(true)));
      }
      if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
        visibilityHandler = () => { if (!document.hidden) wakeDeck(true); };
        document.addEventListener('visibilitychange', visibilityHandler);
      }

      /* a new deck: every wheel and the meter are drawn once, then the loop sleeps until something moves.
         The first frame is asked for here whatever the view is: the app opens the view right after mounting. */
      lastSlotWheelSig.fill('');
      vuIdleTicks = 0;
      vuAtRest = false;
      refresh();
      if (rafId === null && typeof root.requestAnimationFrame === 'function') {
        rafId = root.requestAnimationFrame(animationFrame);
      }
      fitDeck();
      if (typeof root.ResizeObserver === 'function') {
        deckFitObserver = new root.ResizeObserver(() => { fitDeck(); redrawDeck(); });
        deckFitObserver.observe(rootEl);
        deckFitObserver.observe(header);
      }
      return rootEl;
    }

    function unmount() {
      mounted = false;
      if (deckFitObserver) { deckFitObserver.disconnect(); deckFitObserver = null; }
      if (rafId !== null && typeof root.cancelAnimationFrame === 'function') {
        root.cancelAnimationFrame(rafId);
        rafId = null;
      }
      if (pollTimer !== null) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
      if (unsubAudio) { unsubAudio(); unsubAudio = null; }
      if (unsubInput) { unsubInput(); unsubInput = null; }
      if (unsubDrum) { unsubDrum(); unsubDrum = null; }
      if (unsubSynth) { unsubSynth(); unsubSynth = null; }
      unsubApp.forEach((off) => { if (typeof off === 'function') off(); });
      unsubApp = [];
      if (visibilityHandler && typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
        document.removeEventListener('visibilitychange', visibilityHandler);
      }
      visibilityHandler = null;
      if (keyHandler && typeof window !== 'undefined' && typeof window.removeEventListener === 'function') {
        window.removeEventListener('keydown', keyHandler);
        keyHandler = null;
      }
      for (const k in drumFlashTimers) {
        clearTimeout(drumFlashTimers[k]);
        delete drumFlashTimers[k];
      }
      activeDrumPointers.forEach((rec) => {
        if (rec && rec.holdTimer) clearTimeout(rec.holdTimer);
      });
      activeDrumPointers.clear();
      activeSynthPointers.clear();
      for (let i = 0; i < 8; i++) {
        cancelHold(i);
        if (slotRuntime[i].levelSyncTimer) {
          clearTimeout(slotRuntime[i].levelSyncTimer);
          slotRuntime[i].levelSyncTimer = null;
        }
      }
      if (host) host.replaceChildren();
      rootEl = null;
      host = null;
    }

    function getUiState() {
      return {
        mounted,
        activeTab: perf.activeTab,
        padMode: perf.padMode,
        kitId: perf.kitId,
        synthCategory: perf.synthCategory,
        patchId: perf.patchId,
        patchName: perf.patchName,
        rootNote: NOTE_NAMES[perf.rootNote],
        scaleKey: perf.scaleKey,
        inKey: perf.inKey,
        octave: perf.octave,
        editorOpen: editor.open,
        editorPadId: editor.padId,
        editorPage: editor.page,
      };
    }

    return {
      mount,
      unmount,
      isMounted: () => mounted,
      refresh,
      syncFromPush,
      selectPerfTab,
      openDrumEditor,
      closeDrumEditor,
      getUiState,
      loadNativeLooperOnTrack: async () => {
        const sess = HX.S && HX.S.session;
        const tracks = (sess && sess.tracks) || [];
        let t = (HX.track && HX.S && HX.S.ui && HX.track(HX.S.ui.trackId)) || tracks[0] || null;
        if (!t) return false;
        const desc = { name: 'hx-looper', pluginId: 'hx-looper', uniqueId: 'hx-looper', type: 'CLAP', format: 'CLAP', isEffect: true };
        if (typeof HX.insertPlugin === 'function') await HX.insertPlugin(t, desc);
        else if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
          await HX.mcp.call('plugin_add', { id: t.id, pluginId: 'hx-looper', uniqueId: 'hx-looper', type: 'CLAP' });
        }
        return true;
      },
    };
  }

  HX.looperView = createLooperView();
})();
