/* HypnoDAW · Global MIDI, Control Surface & Key Map (Ableton Live-style).
 *
 * Exposes:
 *   - HX.midiMap : Shared Web MIDI manager, 6-slot Control Surface registry,
 *                  Takeover Modes ('none' | 'pickup' | 'scale'),
 *                  All Ableton MIDI CC / Encoder Mapping Modes (Absolute 7-bit & 14-bit,
 *                  Relative 2's Comp / Bin Offset / Signed Bit / Signed Bit 2, Toggle, Momentary),
 *                  Per-Mapping Min/Max & Inverted Range, Multi-Target Macro Mapping,
 *                  Global MIDI Map Mode (⌘M) & Live Mapping Browser Panel
 *   - HX.keyMap  : Global Key Map Mode (⌥⌘K), Live Mapping Browser & keystroke dispatcher
 *
 * Persistence (localStorage, safely guarded when unavailable):
 *   - hx.midi.ports    : { [portId]: { name, track: true, sync: false, remote: true } }
 *   - hx.midi.surfaces : 6 slots [{ slot, surface, inputId, outputId }]
 *   - hx.midi.takeover : 'none' | 'pickup' | 'scale'
 *   - hx.midi.bindings : [{ id, type: 'cc'|'note', ch, num, targetKind, trackId, param, label,
 *                           min, max, mode, rangeMin, rangeMax, sensitivity, velThreshold, key? }]
 *   - hx.key.bindings  : [{ id, key, targetKind, trackId, param, label, paramKey? }]
 */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});

  /* ── Constants & Storage Keys ── */
  const STORAGE_PORTS = 'hx.midi.ports';
  const STORAGE_SURFACES = 'hx.midi.surfaces';
  const STORAGE_TAKEOVER = 'hx.midi.takeover';
  const STORAGE_MIDI_BINDINGS = 'hx.midi.bindings';
  const STORAGE_KEY_BINDINGS = 'hx.key.bindings';

  const SURFACE_SLOT_COUNT = 6;
  const LED_THROTTLE_MS = 80;
  const LED_HOLD_MS = 100;
  const PICKUP_TOLERANCE = 0.025;
  const EXTERNAL_MOVE_EPS = 0.02;
  const ENCODER_DETECT_WINDOW_MS = 1500;
  const MIN_SENSITIVITY = 0.25;
  const MAX_SENSITIVITY = 4.0;

  const CONTROL_SURFACES = [
    'None',
    'Ableton Push 2 / 3',
    'Novation Launchpad Pro / X',
    'Akai APC40 mkII',
    'Mackie Control Universal (MCU)',
    'Akai MPK Mini / 249',
    'Arturia KeyLab',
    'Novation Launchkey',
    'Studio Keyboard Controller',
    'Generic MIDI Controller',
  ];

  const TAKEOVER_MODES = ['none', 'pickup', 'scale'];
  const TAKEOVER_LABELS = {
    none: 'None',
    pickup: 'Pick-Up',
    scale: 'Value Scaling',
  };

  const MAPPING_MODES = [
    { id: 'abs', label: 'Absolute (7-bit)' },
    { id: 'abs14', label: 'Absolute (14-bit)' },
    { id: 'rel_twos', label: "Relative (2's Comp)" },
    { id: 'rel_binoffset', label: 'Relative (Bin Offset)' },
    { id: 'rel_signed', label: 'Relative (Signed Bit)' },
    { id: 'rel_signed2', label: 'Relative (Signed Bit 2)' },
    { id: 'toggle', label: 'Toggle' },
    { id: 'momentary', label: 'Momentary' },
  ];
  const VALID_MAPPING_MODES = new Set(MAPPING_MODES.map((m) => m.id));
  const RELATIVE_MODES = new Set(['rel_twos', 'rel_binoffset', 'rel_signed', 'rel_signed2']);

  const VALID_PORT_FLAGS = ['track', 'sync', 'remote'];

  const MODIFIER_KEYS = new Set([
    'shift', 'control', 'alt', 'meta', 'capslock', 'numlock', 'scrolllock',
    'fn', 'fnlock', 'symbol', 'symbollock', 'hyper', 'super', 'os', 'altgraph',
  ]);

  const MAPPABLE_SELECTORS = [
    '[data-midi-target]',
    '.strip .fader',
    '.strip .tog.m',
    '.strip .tog.s',
    '.strip .tog.r',
    '.strip .knob',
    '.strip .xf-slider',
    '.strip .xf-ab',
    '.strip .xf-btn',
    '[data-xf-assign]',
    '#xfSlider',
    '#btnPlay',
    '#btnStop',
    '#btnRec',
    '#btnSessionRec',
    '#btnBackToArr',
    '#btnGlobalFollow',
    '#btnLoop',
    '#btnTap',
    '#btnMetro',
    '#btnStart',
    '#btnLowLatency',
    '#btnSceneUp',
    '#btnSceneDown',
    '#tempoVal',
    '#tempoBox',
    '[data-tempo]',
    '.loc-flag',
    '[data-locator-id]',
    '[data-locator]',
    '.dev-on',
    '.rack-macro',
    '.macro-knob',
    '[data-macro-idx]',
    '.dj-knob',
    '[data-learn]',
    '.knob',
    '.slot.clip',
    '.slot.empty',
    '.stoprow',
    '.scene',
    '[data-scene]',
    '.scene-btn',
    '.sc-launch',
  ].join(', ');

  /* ── Utilities ── */
  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const getS = () => HX.S || HX.state || null;
  let nowFn = () => Date.now();
  let idSeq = 0;

  function genId(prefix) {
    idSeq += 1;
    return prefix + '-' + nowFn().toString(36) + '-' + idSeq.toString(36);
  }

  function dbToGain(db) {
    if (typeof HX.dbToGain === 'function') return HX.dbToGain(db);
    return db <= -192 ? 0 : Math.pow(10, db / 20);
  }

  function gainToDb(g) {
    if (typeof HX.gainToDb === 'function') return HX.gainToDb(g);
    return g <= 0.0000001 ? -193 : 20 * Math.log10(g);
  }

  function dbToPos(db) {
    if (typeof HX.dbToPos === 'function') return HX.dbToPos(db);
    const g = dbToGain(db);
    if (g === 0) return 0;
    return clamp(Math.pow((6 * Math.log2(g) + 192) / 198, 8), 0, 1);
  }

  function posToDb(pos) {
    if (typeof HX.posToDb === 'function') return HX.posToDb(pos);
    if (pos <= 0) return -193;
    const g = Math.pow(2, (Math.pow(clamp(pos, 0, 1), 1 / 8) * 198 - 192) / 6);
    return clamp(gainToDb(g), -193, 6);
  }

  function readStorage(key, fallback) {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return fallback;
      const raw = localStorage.getItem(key);
      if (raw == null) return fallback;
      return JSON.parse(raw);
    } catch (_) {
      return fallback;
    }
  }

  function writeStorage(key, val) {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return;
      localStorage.setItem(key, JSON.stringify(val));
    } catch (_) {}
  }

  function readRawStorage(key, fallback) {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return fallback;
      const raw = localStorage.getItem(key);
      return raw == null ? fallback : raw;
    } catch (_) {
      return fallback;
    }
  }

  function writeRawStorage(key, val) {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return;
      localStorage.setItem(key, String(val));
    } catch (_) {}
  }

  function emit(ev, data) {
    if (typeof HX.emit === 'function') HX.emit(ev, data);
  }

  function toast(msg, ms) {
    if (typeof HX.toast === 'function') HX.toast(msg, ms);
  }

  function info(msg) {
    if (typeof HX.info === 'function') HX.info(msg);
  }

  function isTypingTarget(el) {
    if (!el) return false;
    const tag = el.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
    if (el.isContentEditable) return true;
    return false;
  }

  function isUiBlockedForKeys(target) {
    if (HX.noEngineScreen && HX.noEngineScreen()) return true;
    if (HX.modalOpen && HX.modalOpen()) return true;
    if (isTypingTarget(target)) return true;
    if (typeof document !== 'undefined' && document && isTypingTarget(document.activeElement)) return true;
    return false;
  }

  function allTracks() {
    if (typeof HX.allTracks === 'function') return HX.allTracks();
    const st = getS();
    if (!st) return [];
    if (st.session) {
      return [
        ...(st.session.tracks || []),
        ...(st.session.returns || []),
        st.session.master,
      ].filter(Boolean);
    }
    return Array.isArray(st.tracks) ? st.tracks : [];
  }

  function findTrack(trackId) {
    if (!trackId) return null;
    if (typeof HX.track === 'function') {
      const t = HX.track(trackId);
      if (t) return t;
    }
    return allTracks().find((t) => t && t.id === trackId) || null;
  }

  function findTrackByName(name) {
    if (!name) return null;
    if (typeof HX.trackByName === 'function') {
      const t = HX.trackByName(name);
      if (t) return t;
    }
    const low = String(name).trim().toLowerCase();
    return allTracks().find((t) => t && String(t.name || '').trim().toLowerCase() === low) || null;
  }

  function isContinuousTarget(b) {
    if (!b) return false;
    if (b.targetKind === 'devParam') return true;
    if (b.targetKind === 'send') return true;
    if (b.targetKind === 'macro') return true;
    if (b.targetKind === 'dj') return !String(b.param || '').startsWith('pad:');
    if (b.targetKind === 'transport' && b.param === 'tempo') return true;
    if (b.targetKind === 'track') {
      return b.param === 'fader' || b.param === 'pan' || b.param === 'crossfader';
    }
    return false;
  }

  function targetSignature(b) {
    if (!b) return '';
    return [
      b.targetKind || '',
      b.trackId != null ? String(b.trackId) : '',
      b.param || '',
      b.key !== undefined && b.key !== null ? JSON.stringify(b.key) : '',
    ].join('|');
  }

  /* ── Relative Encoder Decoding & Auto-Detection ── */
  function decodeRelativeDelta(mode, rawVal) {
    const v = Math.round(Number(rawVal) || 0) & 0x7f;
    switch (mode) {
      case 'rel_twos':
        /* 1..63 = +v, 127..65 = -(128 - v) */
        if (v >= 1 && v <= 63) return v;
        if (v >= 65 && v <= 127) return -(128 - v);
        return 0;
      case 'rel_binoffset':
        /* 65..127 = +(v - 64), 63..0 = -(64 - v), 64 = 0 */
        return v - 64;
      case 'rel_signed':
        /* 1..63 = +v, 65..127 = -(v - 64) */
        if (v >= 1 && v <= 63) return v;
        if (v >= 65 && v <= 127) return -(v - 64);
        return 0;
      case 'rel_signed2':
        /* 65..127 = +(v - 64), 1..63 = -v */
        if (v >= 65 && v <= 127) return v - 64;
        if (v >= 1 && v <= 63) return -v;
        return 0;
      default:
        return 0;
    }
  }

  function detectEncoderMode(samples) {
    if (!Array.isArray(samples) || samples.length < 2) return null;
    const vals = samples.map((x) => (typeof x === 'object' && x !== null ? x.val : x) & 0x7f);
    const smallPos = vals.filter((v) => v >= 1 && v <= 6);
    const twosNeg = vals.filter((v) => v >= 122 && v <= 127);
    const binNeg = vals.filter((v) => v >= 58 && v <= 63);
    const binPos = vals.filter((v) => v >= 65 && v <= 70);

    /* 2's Complement: repeated small positive (1..6) and/or high negative (122..127) */
    if (
      (smallPos.length > 0 && twosNeg.length > 0 && smallPos.length + twosNeg.length === vals.length) ||
      (twosNeg.length >= 2 && twosNeg.every((v) => v === 127)) ||
      (smallPos.length >= 2 && smallPos.every((v) => v === 1))
    ) {
      return 'rel_twos';
    }

    /* Binary Offset: values clustered tightly around 64 (58..63 and/or 65..70) */
    if (
      (binNeg.length > 0 && binPos.length > 0 && binNeg.length + binPos.length === vals.length) ||
      (binPos.length >= 2 && binPos.every((v) => v === 65)) ||
      (binNeg.length >= 2 && binNeg.every((v) => v === 63))
    ) {
      return 'rel_binoffset';
    }

    /* Signed Bit: small positive (1..6) mixed with 65..70 */
    if (smallPos.length > 0 && binPos.length > 0 && smallPos.length + binPos.length === vals.length) {
      return 'rel_signed';
    }

    return null;
  }

  function applyRange(normIn, b) {
    const rMin = typeof b.rangeMin === 'number' && isFinite(b.rangeMin) ? clamp(b.rangeMin, 0, 1) : 0;
    const rMax = typeof b.rangeMax === 'number' && isFinite(b.rangeMax) ? clamp(b.rangeMax, 0, 1) : 1;
    return clamp(rMin + clamp(normIn, 0, 1) * (rMax - rMin), 0, 1);
  }

  function defaultPortEntry(name) {
    return {
      name: String(name || ''),
      track: true,
      sync: false,
      remote: true,
    };
  }

  function normalizePortCfgMap(raw) {
    const out = {};
    if (!raw || typeof raw !== 'object') return out;
    for (const pid of Object.keys(raw)) {
      const item = raw[pid];
      if (!item || typeof item !== 'object') continue;
      out[pid] = {
        name: String(item.name || pid),
        track: item.track !== undefined ? !!item.track : true,
        sync: item.sync !== undefined ? !!item.sync : false,
        remote: item.remote !== undefined ? !!item.remote : true,
      };
    }
    return out;
  }

  function defaultSurfaces() {
    const list = [];
    for (let i = 0; i < SURFACE_SLOT_COUNT; i++) {
      list.push({ slot: i + 1, surface: 'None', inputId: '', outputId: '' });
    }
    return list;
  }

  function normalizeSurfaces(raw) {
    const base = defaultSurfaces();
    if (!Array.isArray(raw)) return base;
    for (let i = 0; i < SURFACE_SLOT_COUNT; i++) {
      const item = raw[i];
      if (!item || typeof item !== 'object') continue;
      const surf = CONTROL_SURFACES.includes(item.surface) ? item.surface : 'None';
      base[i] = {
        slot: i + 1,
        surface: surf,
        inputId: item.inputId != null ? String(item.inputId) : '',
        outputId: item.outputId != null ? String(item.outputId) : '',
      };
    }
    return base;
  }

  function normalizeTakeover(raw) {
    if (typeof raw !== 'string') return 'none';
    const cleaned = raw.replace(/^"|"$/g, '').trim().toLowerCase();
    return TAKEOVER_MODES.includes(cleaned) ? cleaned : 'none';
  }

  function defaultModeForBinding(type, target) {
    if (target && target.targetKind === 'clip') return 'momentary';
    if (type === 'note') return 'toggle';
    return isContinuousTarget(target) ? 'abs' : 'toggle';
  }

  function normalizeMidiBinding(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const type = raw.type === 'note' ? 'note' : 'cc';
    const ch = clamp(Math.round(Number(raw.ch) || 0), 0, 15);
    const num = clamp(Math.round(Number(raw.num) || 0), 0, 127);
    const min = typeof raw.min === 'number' && isFinite(raw.min) ? raw.min : 0;
    const max = typeof raw.max === 'number' && isFinite(raw.max) ? raw.max : 1;
    const targetKind = String(raw.targetKind || 'track');
    const param = String(raw.param || '');
    const stub = { targetKind, param };
    const mode = VALID_MAPPING_MODES.has(raw.mode) ? raw.mode : defaultModeForBinding(type, stub);
    const rangeMin = typeof raw.rangeMin === 'number' && isFinite(raw.rangeMin) ? clamp(raw.rangeMin, 0, 1) : 0;
    const rangeMax = typeof raw.rangeMax === 'number' && isFinite(raw.rangeMax) ? clamp(raw.rangeMax, 0, 1) : 1;
    const sensitivity = typeof raw.sensitivity === 'number' && isFinite(raw.sensitivity)
      ? clamp(raw.sensitivity, MIN_SENSITIVITY, MAX_SENSITIVITY)
      : 1;
    const velThreshold = typeof raw.velThreshold === 'number' && isFinite(raw.velThreshold)
      ? clamp(Math.round(raw.velThreshold), 1, 127)
      : 1;
    const out = {
      id: raw.id ? String(raw.id) : genId('mb'),
      type,
      ch,
      num,
      targetKind,
      trackId: raw.trackId != null ? String(raw.trackId) : null,
      param,
      label: String(raw.label || param || 'Control'),
      min,
      max,
      mode,
      rangeMin,
      rangeMax,
      sensitivity,
      velThreshold,
    };
    if (raw.key !== undefined && raw.key !== null) out.key = raw.key;
    if (raw.engineId) out.engineId = String(raw.engineId);
    if (raw.source) out.source = String(raw.source);
    return out;
  }

  function normalizeKeyName(rawKey) {
    if (rawKey == null) return '';
    const s = String(rawKey);
    if (s === ' ') return 'space';
    return s.toLowerCase();
  }

  function normalizeKeyBinding(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const key = normalizeKeyName(raw.key);
    if (!key || MODIFIER_KEYS.has(key)) return null;
    const out = {
      id: raw.id ? String(raw.id) : genId('kb'),
      key,
      targetKind: String(raw.targetKind || 'transport'),
      trackId: raw.trackId != null ? String(raw.trackId) : null,
      param: String(raw.param || ''),
      label: String(raw.label || raw.param || 'Control'),
    };
    if (raw.paramKey !== undefined && raw.paramKey !== null) out.paramKey = raw.paramKey;
    else if (raw.keyIdx !== undefined && raw.keyIdx !== null) out.paramKey = raw.keyIdx;
    return out;
  }

  /* ── Module State ── */
  let midiAccess = null;
  let midiSupported = typeof navigator !== 'undefined' && !!navigator && typeof navigator.requestMIDIAccess === 'function';
  let midiReady = false;
  let portConfigs = normalizePortCfgMap(readStorage(STORAGE_PORTS, {}));
  let surfaces = normalizeSurfaces(readStorage(STORAGE_SURFACES, null));
  let takeoverMode = normalizeTakeover(readRawStorage(STORAGE_TAKEOVER, 'none'));
  let defaultCcMode = 'abs';
  let midiBindings = (readStorage(STORAGE_MIDI_BINDINGS, []) || []).map(normalizeMidiBinding).filter(Boolean);
  let keyBindings = (readStorage(STORAGE_KEY_BINDINGS, []) || []).map(normalizeKeyBinding).filter(Boolean);

  let midiMapMode = false;
  let pendingMidiTarget = null;
  let pendingMidiEl = null;
  let engineLearnActive = false;
  let engineLearnPollTimer = null;

  function mcpHasTool(name) {
    if (!HX.mcp || !HX.mcp.connected) return false;
    const alt = name.includes('/') ? name.replace(/\//g, '_') : name.replace(/_/, '/');
    if (typeof HX.mcp.has === 'function') return !!(HX.mcp.has(name) || HX.mcp.has(alt));
    return Array.isArray(HX.mcp.tools) && (HX.mcp.tools.includes(name) || HX.mcp.tools.includes(alt));
  }

  function engineMidiMapAvailable() {
    return mcpHasTool('midi_map_learn_start') && mcpHasTool('midi_map_list');
  }

  function engineTargetFromUiTarget(target) {
    if (!target || typeof target !== 'object') return null;
    if (target.targetKind === 'transport') {
      const actionMap = { play: 'play', stop: 'stop', rec: 'rec', loop: 'loop', start: 'goto_start', metro: 'click' };
      const act = actionMap[target.param];
      if (!act) return null;
      return { kind: 'transport', action: act };
    }
    if (!target.trackId) return null;
    const tid = String(target.trackId);
    if (target.targetKind === 'track') {
      if (target.param === 'fader' || target.param === 'vol') return { kind: 'gain', track_id: tid };
      if (target.param === 'pan') return { kind: 'pan', track_id: tid };
      if (target.param === 'mute') return { kind: 'mute', track_id: tid };
      if (target.param === 'solo') return { kind: 'solo', track_id: tid };
      if (target.param === 'arm') return { kind: 'rec_arm', track_id: tid };
    }
    if (target.targetKind === 'send') {
      const si = Number(target.key);
      if (Number.isInteger(si) && si >= 0) return { kind: 'send', track_id: tid, send_index: si };
    }
    if (target.targetKind === 'devParam' && Array.isArray(target.key) && target.key.length >= 2) {
      const t = findTrack(tid);
      const d = t && Array.isArray(t.devices) ? t.devices[target.key[0]] : null;
      const p = d && Array.isArray(d.params) ? d.params[target.key[1]] : null;
      const pluginIdx = d && typeof d.index === 'number' ? d.index : Number(target.key[0]);
      const paramIdx = p && typeof p.realIndex === 'number' ? p.realIndex : Number(target.key[1]);
      if (Number.isInteger(pluginIdx) && pluginIdx >= 0 && Number.isInteger(paramIdx) && paramIdx >= 0) {
        return { kind: 'plugin', track_id: tid, plugin_index: pluginIdx, param_index: paramIdx };
      }
    }
    return null;
  }

  function parseEngineEntryToBinding(e) {
    if (!e || typeof e !== 'object') return null;
    const desc = String(e.target || '');
    const ch = clamp(Math.round(Number(e.channel || 1)) - 1, 0, 15);
    const num = clamp(Math.round(Number(e.number || 0)), 0, 127);
    const msgKind = String(e.kind || 'cc').toLowerCase();
    const type = msgKind === 'note' ? 'note' : 'cc';
    let targetKind = 'track';
    let trackId = null;
    let param = 'fader';
    let key;
    let label = desc || 'Engine Control';
    let min = 0;
    let max = 1;

    if (desc.startsWith('transport:')) {
      targetKind = 'transport';
      param = desc.slice('transport:'.length);
      label = 'Transport ' + param;
    } else if (desc.startsWith('track:')) {
      const parts = desc.split(':');
      trackId = parts[1] || null;
      const t = trackId ? findTrack(trackId) : null;
      const tName = t ? t.name : (trackId || 'Track');
      const sub = parts[2] || 'gain';
      if (sub === 'gain' || sub === 'fader') {
        param = 'fader';
        label = tName + ' Volume';
      } else if (sub === 'pan') {
        param = 'pan';
        min = -1;
        max = 1;
        label = tName + ' Pan';
      } else if (sub === 'mute' || sub === 'solo') {
        param = sub;
        label = tName + ' ' + sub[0].toUpperCase() + sub.slice(1);
      } else if (sub === 'rec_arm') {
        param = 'arm';
        label = tName + ' Arm';
      } else if (sub === 'send') {
        targetKind = 'send';
        param = 'send';
        key = Number(parts[3] || 0);
        label = tName + ' Send ' + (key + 1);
      } else if (sub === 'plugin') {
        targetKind = 'devParam';
        param = 'devParam';
        const pi = Number(parts[3] || 0);
        const pmi = Number(parts[5] || 0);
        key = [pi, pmi];
        label = tName + ' Plugin ' + (pi + 1) + ' · P' + (pmi + 1);
      }
    }

    const rawMode = String(e.mode || '');
    const modeMap = { absolute: 'abs', abs: 'abs', toggle: 'toggle', momentary: 'momentary', relative: 'rel_twos', rel_twos: 'rel_twos', rel_binoffset: 'rel_binoffset', rel_signed: 'rel_signed', rel_signed2: 'rel_signed2', abs14: 'abs14' };
    return normalizeMidiBinding({
      id: 'eng:' + String(e.id || genId('mb')),
      engineId: String(e.id || ''),
      source: 'engine',
      type,
      ch,
      num,
      targetKind,
      trackId,
      param,
      key,
      label,
      min,
      max,
      mode: modeMap[rawMode] || undefined,
      rangeMin: typeof e.min === 'number' ? clamp(e.min, 0, 1) : 0,
      rangeMax: typeof e.max === 'number' ? clamp(e.max, 0, 1) : 1,
    });
  }

  /* Bumped whenever the learn poll stops or restarts, so an answer that was still on its way for an
     earlier learn can tell it is out of date and leave the current one alone. */
  let engineLearnGen = 0;
  let engineLearnPollBusy = false;

  function stopEngineLearnPoll() {
    if (engineLearnPollTimer) {
      clearInterval(engineLearnPollTimer);
      engineLearnPollTimer = null;
    }
    engineLearnActive = false;
    engineLearnGen += 1;
  }

  async function syncEngineMidiMappings() {
    if (!engineMidiMapAvailable()) return listMidiBindings();
    try {
      const res = await HX.mcp.call('midi_map_list', {}, { quiet: true });
      const entries = (res && Array.isArray(res.mappings)) ? res.mappings : [];
      const localOnly = midiBindings.filter((b) => b.source !== 'engine');
      const fromEngine = entries.map(parseEngineEntryToBinding).filter(Boolean);
      const prevIds = new Set(midiBindings.filter((b) => b.source === 'engine').map((b) => b.engineId));
      midiBindings = localOnly.concat(fromEngine);
      const newlyLearned = fromEngine.find((b) => b.engineId && !prevIds.has(b.engineId)) || null;
      if (midiMapMode) {
        renderMappingPanel('midi');
        syncMappedBadges();
      }
      emit('midi-bindings', listMidiBindings());
      return { learning: !!(res && res.learning), mappings: listMidiBindings(), newlyLearned };
    } catch (_) {
      return { learning: false, mappings: listMidiBindings(), newlyLearned: null };
    }
  }

  function startEngineLearnPoll(expectedLabel) {
    stopEngineLearnPoll();
    engineLearnActive = true;
    if (typeof setInterval !== 'function') return;
    engineLearnPollTimer = setInterval(async () => {
      if (!engineLearnActive || !midiMapMode) {
        stopEngineLearnPoll();
        return;
      }
      /* the engine can take longer than one 250 ms tick to answer: never stack a second request on it */
      if (engineLearnPollBusy) return;
      const gen = engineLearnGen;
      engineLearnPollBusy = true;
      let snap;
      try {
        snap = await syncEngineMidiMappings();
      } finally {
        engineLearnPollBusy = false;
      }
      if (gen !== engineLearnGen || !snap) return;   /* cancelled or re-armed while the engine was answering */
      if (!snap.learning) {
        stopEngineLearnPoll();
        if (snap.newlyLearned) {
          if (pendingMidiEl && pendingMidiEl.classList) pendingMidiEl.classList.add('midi-mapped');
          clearPendingMidiTarget({ skipEngineCancel: true });
          const created = snap.newlyLearned;
          toast('Mapped ' + (created.type === 'cc' ? 'CC ' : 'Note ') + created.num + ' (Ch ' + (created.ch + 1) + ') → ' + (expectedLabel || created.label) + ' (saved in session)', 2600);
          emit('midi-learned', created);
        } else if (pendingMidiTarget) {
          clearPendingMidiTarget({ skipEngineCancel: true });
          if (midiMapMode) renderMappingPanel('midi');
        }
      }
    }, 250);
    if (engineLearnPollTimer && typeof engineLearnPollTimer.unref === 'function') engineLearnPollTimer.unref();
  }

  let keyMapMode = false;
  let pendingKeyTarget = null;
  let pendingKeyEl = null;

  /* Per-binding takeover state: bindingId -> { lastCcNorm, lastAppliedNorm, pickedUp } */
  const takeoverState = new Map();
  /* 14-bit CC MSB/LSB accumulator: `${ch}:${msbNum}` -> { msb, lsb } */
  const cc14State = new Map();
  /* Button CC press edge state for 'toggle' mode: bindingId -> boolean */
  const ccButtonPressed = new Map();
  /* Recent CC samples for endless-encoder auto-detection: `${ch}:${num}` -> [{ val, t }] */
  const recentCcHistory = new Map();
  /* Hardware notes currently down on a Track port: `${portId}|${ch}:${note}` -> { portId, pitch, vel, ch, startMs }.
     Kept for every note (not only the captureMidi.recordNote fallback) so each one can be given its
     note-off when its port goes away or stops feeding tracks. */
  const heldMidiNotes = new Map();
  /* Momentary and clip-launch controls currently held down on a Remote port:
     `${portId}|${type}|${ch}:${num}` -> { portId, type, ch, num } */
  const heldRemoteControls = new Map();
  const MAX_HELD_MIDI_NOTES = 256;

  let lastLedFlashAt = -Infinity;
  let ledTimer = null;

  function savePortConfigs() { writeStorage(STORAGE_PORTS, portConfigs); }
  function saveSurfaces() { writeStorage(STORAGE_SURFACES, surfaces); }
  function saveTakeoverMode() { writeRawStorage(STORAGE_TAKEOVER, takeoverMode); }
  function saveMidiBindings() { writeStorage(STORAGE_MIDI_BINDINGS, midiBindings); }
  function saveKeyBindings() { writeStorage(STORAGE_KEY_BINDINGS, keyBindings); }

  function reloadFromStorage() {
    portConfigs = normalizePortCfgMap(readStorage(STORAGE_PORTS, {}));
    surfaces = normalizeSurfaces(readStorage(STORAGE_SURFACES, null));
    takeoverMode = normalizeTakeover(readRawStorage(STORAGE_TAKEOVER, 'none'));
    midiBindings = (readStorage(STORAGE_MIDI_BINDINGS, []) || []).map(normalizeMidiBinding).filter(Boolean);
    keyBindings = (readStorage(STORAGE_KEY_BINDINGS, []) || []).map(normalizeKeyBinding).filter(Boolean);
    takeoverState.clear();
    cc14State.clear();
    ccButtonPressed.clear();
  }

  /* ── Shared Web MIDI Port Manager ── */
  function ensurePortConfig(portId, name) {
    const pid = String(portId);
    if (!portConfigs[pid]) {
      portConfigs[pid] = defaultPortEntry(name || pid);
    } else if (name && !portConfigs[pid].name) {
      portConfigs[pid].name = String(name);
    }
    return portConfigs[pid];
  }

  function isInputEnabled(portId) {
    const cfg = portConfigs[String(portId)];
    if (!cfg) return true;
    return !!(cfg.track || cfg.sync || cfg.remote);
  }

  function serializePort(port) {
    const cfg = ensurePortConfig(port.id, port.name);
    return {
      id: String(port.id),
      name: String(port.name || cfg.name || port.id),
      manufacturer: String(port.manufacturer || ''),
      state: String(port.state || 'connected'),
      connection: String(port.connection || 'open'),
      track: !!cfg.track,
      sync: !!cfg.sync,
      remote: !!cfg.remote,
    };
  }

  function attachInputs() {
    if (!midiAccess || !midiAccess.inputs) return;
    let dirty = false;
    for (const input of midiAccess.inputs.values()) {
      const had = !!portConfigs[String(input.id)];
      ensurePortConfig(input.id, input.name);
      if (!had) dirty = true;
      if (isInputEnabled(input.id)) {
        input.onmidimessage = (ev) => handleMidiMessage(ev, input);
      } else {
        input.onmidimessage = null;
      }
    }
    if (midiAccess.outputs) {
      for (const output of midiAccess.outputs.values()) {
        const had = !!portConfigs[String(output.id)];
        ensurePortConfig(output.id, output.name);
        if (!had) dirty = true;
      }
    }
    if (dirty) savePortConfigs();
  }

  function getPorts() {
    const inputs = [];
    const outputs = [];
    if (midiAccess) {
      if (midiAccess.inputs) {
        for (const p of midiAccess.inputs.values()) inputs.push(serializePort(p));
      }
      if (midiAccess.outputs) {
        for (const p of midiAccess.outputs.values()) outputs.push(serializePort(p));
      }
    }
    return {
      supported: midiSupported,
      ready: midiReady,
      inputs,
      outputs,
    };
  }

  function setPortFlag(direction, portId, flag, value) {
    if (!VALID_PORT_FLAGS.includes(flag)) {
      throw new Error('Invalid MIDI port flag: ' + flag);
    }
    const pid = String(portId);
    let portName = portConfigs[pid] ? portConfigs[pid].name : pid;
    if (midiAccess) {
      const col = (direction === 'output' || direction === 'out' || direction === 'outputs')
        ? midiAccess.outputs
        : midiAccess.inputs;
      if (col && typeof col.get === 'function') {
        const found = col.get(pid);
        if (found && found.name) portName = found.name;
      }
    }
    const cfg = ensurePortConfig(pid, portName);
    cfg[flag] = !!value;
    savePortConfigs();
    if (!direction || direction === 'input' || direction === 'in' || direction === 'inputs') {
      attachInputs();
      /* switching Remote off under a held momentary / clip control must not leave it hanging either */
      if (!value) releaseLostPorts();
    }
    const snapshot = getPorts();
    emit('midi-ports', snapshot);
    return Object.assign({ id: pid }, cfg);
  }

  function init(opts) {
    const force = !!(opts && opts.force);
    midiSupported = typeof navigator !== 'undefined' && !!navigator && typeof navigator.requestMIDIAccess === 'function';
    if (!midiSupported) {
      midiReady = false;
      return Promise.resolve(getPorts());
    }
    if (midiAccess && midiReady && !force) {
      attachInputs();
      return Promise.resolve(getPorts());
    }
    try {
      return Promise.resolve(navigator.requestMIDIAccess({ sysex: false }))
        .then((access) => {
          midiAccess = access;
          midiReady = true;
          attachInputs();
          midiAccess.onstatechange = () => {
            attachInputs();
            /* a controller unplugged with keys or pads down never sends their note-offs */
            releaseLostPorts();
            emit('midi-ports', getPorts());
          };
          const snapshot = getPorts();
          emit('midi-ports', snapshot);
          return snapshot;
        })
        .catch(() => {
          midiReady = false;
          const snapshot = getPorts();
          emit('midi-ports', snapshot);
          return snapshot;
        });
    } catch (_) {
      midiReady = false;
      return Promise.resolve(getPorts());
    }
  }

  /* ── MIDI Activity LED (throttled ~80ms) ── */
  function flashMidiLed() {
    if (typeof document === 'undefined' || !document || typeof document.getElementById !== 'function') return;
    const now = nowFn();
    if (now - lastLedFlashAt < LED_THROTTLE_MS) return;
    lastLedFlashAt = now;
    const led = document.getElementById('midiLed');
    if (!led || !led.classList) return;
    led.classList.add('on');
    if (ledTimer) clearTimeout(ledTimer);
    ledTimer = setTimeout(() => {
      ledTimer = null;
      if (led && led.classList) led.classList.remove('on');
    }, LED_HOLD_MS);
    if (ledTimer && typeof ledTimer.unref === 'function') ledTimer.unref();
  }

  /* ── Control Surfaces (6 slots) & Takeover Mode ── */
  function getSurfaces() {
    return surfaces.map((s) => Object.assign({}, s));
  }

  function setSurface(slot, patch) {
    const idx = Math.round(Number(slot)) - 1;
    if (idx < 0 || idx >= SURFACE_SLOT_COUNT) {
      throw new Error('Control surface slot must be between 1 and ' + SURFACE_SLOT_COUNT);
    }
    const cur = surfaces[idx];
    const p = patch && typeof patch === 'object' ? patch : {};
    const nextSurface = p.surface !== undefined
      ? (CONTROL_SURFACES.includes(p.surface) ? p.surface : 'None')
      : cur.surface;
    surfaces[idx] = {
      slot: idx + 1,
      surface: nextSurface,
      inputId: p.inputId !== undefined ? String(p.inputId || '') : cur.inputId,
      outputId: p.outputId !== undefined ? String(p.outputId || '') : cur.outputId,
    };
    saveSurfaces();
    const list = getSurfaces();
    emit('midi-surfaces', list);
    return Object.assign({}, surfaces[idx]);
  }

  function getTakeoverMode() {
    return takeoverMode;
  }

  function setTakeoverMode(mode) {
    const m = String(mode || '').trim().toLowerCase();
    if (!TAKEOVER_MODES.includes(m)) {
      throw new Error('Invalid takeover mode: ' + mode);
    }
    takeoverMode = m;
    takeoverState.clear();
    saveTakeoverMode();
    if (midiMapMode) renderMappingPanel('midi');
    emit('midi-takeover', takeoverMode);
    return takeoverMode;
  }

  function getDefaultMode() {
    return defaultCcMode;
  }

  function setDefaultMode(mode) {
    if (!VALID_MAPPING_MODES.has(mode)) {
      throw new Error('Invalid mapping mode: ' + mode);
    }
    defaultCcMode = mode;
    return defaultCcMode;
  }

  /* ── Reading / Writing Mapped Targets ── */
  function readTargetNorm(b) {
    const t = b.trackId ? findTrack(b.trackId) : null;
    const min = typeof b.min === 'number' ? b.min : 0;
    const max = typeof b.max === 'number' ? b.max : 1;
    const span = max - min || 1;
    if (b.targetKind === 'track' || b.targetKind === 'send') {
      if (b.param === 'fader') {
        const db = t && typeof t.faderDb === 'number' ? t.faderDb : 0;
        return clamp(dbToPos(db), 0, 1);
      }
      if (b.param === 'pan') {
        const pan = t && typeof t.pan === 'number' ? t.pan : 0;
        return clamp((pan - min) / span, 0, 1);
      }
      if (b.param === 'send') {
        const s = t && Array.isArray(t.sends) ? t.sends.find((x) => x.index === b.key) : null;
        const db = s && typeof s.db === 'number' ? s.db : -193;
        return clamp(dbToPos(db), 0, 1);
      }
      if (b.param === 'crossfader') {
        const st = getS();
        const xf = st && st.session && typeof st.session.crossfader === 'number' ? st.session.crossfader : 0;
        return clamp((xf - min) / span, 0, 1);
      }
      if (b.param === 'mute') return t && t.mute ? 1 : 0;
      if (b.param === 'solo') return t && t.solo ? 1 : 0;
      if (b.param === 'arm') return t && t.arm ? 1 : 0;
    }
    if (b.targetKind === 'devParam' && t && Array.isArray(t.devices) && Array.isArray(b.key)) {
      const d = t.devices[b.key[0]];
      const p = d && Array.isArray(d.params) ? d.params[b.key[1]] : null;
      if (p && typeof p.v === 'number') {
        const pMin = typeof p.min === 'number' ? p.min : min;
        const pMax = typeof p.max === 'number' ? p.max : max;
        const pSpan = pMax - pMin || 1;
        return clamp((p.v - pMin) / pSpan, 0, 1);
      }
    }
    if (b.targetKind === 'transport' && b.param === 'tempo') {
      const st = getS();
      const bpm = st && st.session && typeof st.session.tempo === 'number' ? st.session.tempo : 120;
      const tMin = typeof b.min === 'number' && b.min > 0 ? b.min : 40;
      const tMax = typeof b.max === 'number' && b.max > tMin ? b.max : 240;
      return clamp((bpm - tMin) / (tMax - tMin), 0, 1);
    }
    if (b.targetKind === 'macro') {
      const t = b.trackId ? findTrack(b.trackId) : null;
      const mIdx = Array.isArray(b.key) ? Number(b.key[1]) : Number(b.key || 0);
      if (HX.racks && typeof HX.racks.getMacro === 'function') {
        const v = HX.racks.getMacro(b.trackId, Array.isArray(b.key) ? b.key[0] : 0, mIdx);
        if (typeof v === 'number' && isFinite(v)) return clamp(v, 0, 1);
      }
      const rackDev = t && Array.isArray(t.devices) ? t.devices[Array.isArray(b.key) ? Number(b.key[0]) : 0] : null;
      const mac = rackDev && Array.isArray(rackDev.macros) ? rackDev.macros[mIdx] : null;
      if (mac && typeof mac.v === 'number') return clamp(mac.v, 0, 1);
    }
    if (b.targetKind === 'dj' && HX.djState && b.param in HX.djState) {
      const cur = Number(HX.djState[b.param]);
      if (isFinite(cur)) return clamp((cur - min) / span, 0, 1);
    }
    return 0;
  }

  function writeContinuousNorm(b, outNorm) {
    const norm = clamp(outNorm, 0, 1);
    const min = typeof b.min === 'number' ? b.min : 0;
    const max = typeof b.max === 'number' ? b.max : 1;

    if (b.targetKind === 'track') {
      if (b.param === 'fader') {
        const db = Math.round(posToDb(norm) * 10) / 10;
        if (typeof HX.live === 'function') HX.live({ trackId: b.trackId, param: 'fader' }, db);
        return { applied: true, value: db, norm };
      }
      if (b.param === 'pan') {
        const pan = Math.round((min + norm * (max - min)) * 10000) / 10000;
        if (typeof HX.live === 'function') HX.live({ trackId: b.trackId, param: 'pan' }, pan);
        return { applied: true, value: pan, norm };
      }
      if (b.param === 'crossfader') {
        const xf = Math.round((min + norm * (max - min)) * 10000) / 10000;
        if (typeof HX.live === 'function') HX.live({ trackId: b.trackId || 'master', param: 'crossfader' }, xf);
        return { applied: true, value: xf, norm };
      }
    }

    if (b.targetKind === 'send') {
      const db = Math.round(posToDb(norm) * 10) / 10;
      if (typeof HX.live === 'function') HX.live({ trackId: b.trackId, param: 'send', key: b.key }, db);
      return { applied: true, value: db, norm };
    }

    if (b.targetKind === 'devParam') {
      const t = findTrack(b.trackId);
      const d = t && Array.isArray(t.devices) && Array.isArray(b.key) ? t.devices[b.key[0]] : null;
      const p = d && Array.isArray(d.params) ? d.params[b.key[1]] : null;
      const pMin = p && typeof p.min === 'number' ? p.min : min;
      const pMax = p && typeof p.max === 'number' ? p.max : max;
      const val = Math.round((pMin + norm * (pMax - pMin)) * 100000) / 100000;
      const op = Object.assign(
        { trackId: b.trackId, param: 'devParam', key: b.key },
        p && p.realIndex != null ? { realIndex: p.realIndex } : null,
        d && d.real ? { pluginIndex: d.index } : null
      );
      if (typeof HX.live === 'function') HX.live(op, val);
      return { applied: true, value: val, norm };
    }

    if (b.targetKind === 'transport' && b.param === 'tempo') {
      const tMin = typeof b.min === 'number' && b.min > 0 ? b.min : 40;
      const tMax = typeof b.max === 'number' && b.max > tMin ? b.max : 240;
      const bpm = Math.round((tMin + norm * (tMax - tMin)) * 10) / 10;
      if (HX.tempo && typeof HX.tempo.setBpm === 'function') {
        HX.tempo.setBpm(bpm);
      } else if (HX.tempo && typeof HX.tempo.set === 'function') {
        HX.tempo.set(bpm);
      } else {
        const st = getS();
        if (st && st.session) { st.session.tempo = bpm; st.session._userSetTempo = true; }
        if (HX.mcp && HX.mcp.connected && (!HX.mcp.has || HX.mcp.has('tempo_set_points'))) {
          HX.mcp.call('tempo_set_points', { points: [{ bar: 1, beat: 1, bpm }], mode: 'replace-all' }, { quiet: true }).catch(() => {});
        }
        emit('tempo', bpm);
      }
      return { applied: true, value: bpm, norm };
    }

    if (b.targetKind === 'macro') {
      const devIdx = Array.isArray(b.key) ? Number(b.key[0]) : 0;
      const mIdx = Array.isArray(b.key) ? Number(b.key[1]) : Number(b.key || 0);
      const val = Math.round((min + norm * (max - min)) * 10000) / 10000;
      if (HX.racks && typeof HX.racks.setMacro === 'function') {
        HX.racks.setMacro(b.trackId, devIdx, mIdx, val);
      } else {
        const t = findTrack(b.trackId);
        const rackDev = t && Array.isArray(t.devices) ? t.devices[devIdx] : null;
        if (rackDev && Array.isArray(rackDev.macros) && rackDev.macros[mIdx]) {
          rackDev.macros[mIdx].v = val;
          emit('devices');
        }
      }
      return { applied: true, value: val, norm };
    }

    if (b.targetKind === 'dj' && HX.djState) {
      const val = Math.round((min + norm * (max - min)) * 10000) / 10000;
      HX.djState[b.param] = val;
      if (typeof HX.renderDj === 'function') HX.renderDj();
      if (typeof HX.djPushState === 'function') HX.djPushState();
      return { applied: true, value: val, norm };
    }

    return { applied: false };
  }

  function applyTakeover(b, targetNorm, curNorm) {
    const mode = takeoverMode;
    let st = takeoverState.get(b.id);
    if (!st) {
      st = { lastCcNorm: null, lastAppliedNorm: null, pickedUp: false };
      takeoverState.set(b.id, st);
    }

    /* Detect external parameter edits (mouse/UI/automation) and re-arm takeover */
    if (st.lastAppliedNorm !== null && Math.abs(curNorm - st.lastAppliedNorm) > EXTERNAL_MOVE_EPS) {
      st.pickedUp = false;
    }

    if (mode === 'none') {
      const out = clamp(targetNorm, 0, 1);
      st.lastCcNorm = targetNorm;
      st.lastAppliedNorm = out;
      st.pickedUp = true;
      return { applied: true, norm: out };
    }

    if (mode === 'pickup') {
      if (st.pickedUp) {
        const out = clamp(targetNorm, 0, 1);
        st.lastCcNorm = targetNorm;
        st.lastAppliedNorm = out;
        return { applied: true, norm: out };
      }
      const near = Math.abs(targetNorm - curNorm) <= PICKUP_TOLERANCE;
      const crossed = st.lastCcNorm !== null && (
        (st.lastCcNorm < curNorm && targetNorm >= curNorm) ||
        (st.lastCcNorm > curNorm && targetNorm <= curNorm)
      );
      st.lastCcNorm = targetNorm;
      if (near || crossed) {
        const out = clamp(targetNorm, 0, 1);
        st.pickedUp = true;
        st.lastAppliedNorm = out;
        return { applied: true, norm: out };
      }
      emit('midi-takeover-wait', { binding: b, ccNorm: targetNorm, curNorm, mode: 'pickup' });
      return { applied: false, norm: curNorm, blocked: 'pickup' };
    }

    /* mode === 'scale' (Ableton Value Scaling) */
    if (st.pickedUp) {
      const out = clamp(targetNorm, 0, 1);
      st.lastCcNorm = targetNorm;
      st.lastAppliedNorm = out;
      return { applied: true, norm: out };
    }

    if (Math.abs(targetNorm - curNorm) <= 0.015) {
      const out = clamp(targetNorm, 0, 1);
      st.pickedUp = true;
      st.lastCcNorm = targetNorm;
      st.lastAppliedNorm = out;
      return { applied: true, norm: out };
    }

    if (st.lastCcNorm === null) {
      /* Anchor hardware position on first touch without jumping */
      st.lastCcNorm = targetNorm;
      st.lastAppliedNorm = curNorm;
      return { applied: false, norm: curNorm, blocked: 'scale-anchor' };
    }

    const prevCc = st.lastCcNorm;
    const deltaCc = targetNorm - prevCc;
    st.lastCcNorm = targetNorm;

    if (Math.abs(deltaCc) < 1e-9) {
      return { applied: false, norm: curNorm, blocked: 'scale-zero' };
    }

    let out = curNorm;
    if (deltaCc > 0) {
      const remCc = 1 - prevCc;
      const remVal = 1 - curNorm;
      out = remCc <= 1e-6 ? 1 : curNorm + (deltaCc / remCc) * remVal;
    } else {
      const remCc = prevCc;
      const remVal = curNorm;
      out = remCc <= 1e-6 ? 0 : curNorm + (deltaCc / remCc) * remVal;
    }

    out = clamp(out, 0, 1);
    if (Math.abs(out - targetNorm) <= 0.01) {
      st.pickedUp = true;
    }
    st.lastAppliedNorm = out;
    return { applied: true, norm: out };
  }

  function dispatchTransportAction(param) {
    switch (param) {
      case 'play':
        if (typeof HX.toggle === 'function') return HX.toggle();
        if (typeof HX.play === 'function') return HX.play();
        return null;
      case 'stop':
        return typeof HX.stop === 'function' ? HX.stop() : null;
      case 'stopAll':
        return typeof HX.stopAllClips === 'function' ? HX.stopAllClips() : (typeof HX.stop === 'function' ? HX.stop() : null);
      case 'rec':
        return typeof HX.toggleRec === 'function' ? HX.toggleRec() : null;
      case 'sessionRec':
        return HX.launch && typeof HX.launch.toggleSessionRecord === 'function' ? HX.launch.toggleSessionRecord() : null;
      case 'globalFollow':
        return HX.launch && typeof HX.launch.toggleGlobalFollowEnabled === 'function' ? HX.launch.toggleGlobalFollowEnabled() : null;
      case 'backToArr': {
        const b = typeof document !== 'undefined' && document && document.getElementById ? document.getElementById('btnBackToArr') : null;
        if (b && typeof b.click === 'function') b.click();
        return null;
      }
      case 'loop':
        return typeof HX.toggleLoop === 'function' ? HX.toggleLoop() : null;
      case 'tap':
        return HX.tempo && typeof HX.tempo.tap === 'function' ? HX.tempo.tap() : null;
      case 'metro':
        return typeof HX.toggleMetro === 'function' ? HX.toggleMetro() : null;
      case 'start':
        return typeof HX.locate === 'function' ? HX.locate(0) : null;
      default:
        return null;
    }
  }

  function dispatchLowLatencyToggle(explicitVal) {
    const LL = HX.lowLatency;                 // the same switch as the button in the top bar (js/low_latency.js)
    if (LL && LL.state && LL.setEnabled) {
      const on = explicitVal !== undefined ? !!explicitVal : !LL.state.enabled;
      Promise.resolve(explicitVal !== undefined ? LL.setEnabled(on) : LL.toggle())
        .catch((e) => { if (HX.toast) HX.toast('Low-Latency Mode: ' + (e && e.message ? e.message : e), 3600); });
      return on;
    }
    const st = getS();
    let next = explicitVal !== undefined ? !!explicitVal : true;
    if (st) {
      st.ui = st.ui || {};
      next = explicitVal !== undefined ? !!explicitVal : !st.ui.lowLatency;
      st.ui.lowLatency = next;
    }
    if (typeof document !== 'undefined' && document && typeof document.getElementById === 'function') {
      const btn = document.getElementById('btnLowLatency');
      if (btn && btn.classList) {
        btn.classList.toggle('on', next);
        btn.setAttribute('aria-pressed', String(next));
      }
    }
    emit('low-latency', next);
    info(next ? 'Low Latency Monitoring ON' : 'Low Latency Monitoring OFF');
    return next;
  }

  function dispatchSceneNav(param) {
    if (param === 'up') {
      return HX.launch && typeof HX.launch.moveSelectedScene === 'function' ? HX.launch.moveSelectedScene(-1) : null;
    }
    if (param === 'down') {
      return HX.launch && typeof HX.launch.moveSelectedScene === 'function' ? HX.launch.moveSelectedScene(1) : null;
    }
    if (param === 'launch') {
      return HX.launch && typeof HX.launch.launchSelectedScene === 'function' ? HX.launch.launchSelectedScene() : null;
    }
    return null;
  }

  function applyDiscreteAction(b, isPress, isToggleMode, extra) {
    if (b.targetKind === 'clip') {
      const slotIdx = b.key != null ? Number(b.key) : Number(b.paramKey);
      if (!isFinite(slotIdx)) return { applied: false };
      if (isPress) {
        if (HX.launch && typeof HX.launch.triggerSlotDown === 'function') {
          HX.launch.triggerSlotDown(b.trackId, slotIdx, {
            source: 'midi:' + b.id,
            velocity: extra && typeof extra.velocity === 'number' ? extra.velocity : 1,
          });
        } else if (typeof HX.launch === 'function') {
          HX.launch(b.trackId, slotIdx);
        }
        return { applied: true, clip: [b.trackId, slotIdx], pressed: true };
      }
      if (HX.launch && typeof HX.launch.triggerSlotUp === 'function') {
        HX.launch.triggerSlotUp(b.trackId, slotIdx, { source: 'midi:' + b.id });
      }
      return { applied: true, clip: [b.trackId, slotIdx], pressed: false };
    }

    if (isToggleMode && !isPress) return { applied: false };

    /* Button/Note mapped to a continuous target -> flip or hold between rangeMin and rangeMax */
    if (isContinuousTarget(b)) {
      const rMin = typeof b.rangeMin === 'number' ? b.rangeMin : 0;
      const rMax = typeof b.rangeMax === 'number' ? b.rangeMax : 1;
      if (isToggleMode) {
        const cur = readTargetNorm(b);
        const mid = (rMin + rMax) / 2;
        const nextNorm = Math.abs(cur - rMax) < Math.abs(cur - rMin) ? rMin : (cur >= mid && rMax >= rMin ? rMin : rMax);
        return writeContinuousNorm(b, nextNorm);
      }
      return writeContinuousNorm(b, isPress ? rMax : rMin);
    }

    if (b.targetKind === 'track' && b.param === 'crossfadeAssign') {
      if (!isPress) return { applied: false };
      const t = findTrack(b.trackId);
      const cur = t ? (t.crossfadeAssign || null) : null;
      let next = null;
      if (b.key === 'A' || b.key === 'B') {
        next = cur === b.key ? null : b.key;
      } else {
        next = cur === null ? 'A' : (cur === 'A' ? 'B' : null);
      }
      if (typeof HX.edit === 'function') {
        HX.edit({ trackId: b.trackId, param: 'crossfadeAssign' }, next, (t ? t.name : b.trackId) + ' Crossfade ' + (next || 'Off'));
      }
      return { applied: true, value: next };
    }

    if (b.targetKind === 'devOn') {
      if (isToggleMode && !isPress) return { applied: false };
      const devIdx = b.key != null ? Number(b.key) : Number(b.paramKey || 0);
      const t = findTrack(b.trackId);
      const d = t && Array.isArray(t.devices) ? t.devices[devIdx] : null;
      const cur = d ? !!d.on : true;
      const next = isToggleMode ? !cur : !!isPress;
      if (typeof HX.edit === 'function') {
        HX.edit({ trackId: b.trackId, param: 'devOn', key: devIdx }, next, (next ? 'Enable ' : 'Bypass ') + (d ? d.name : 'Device'));
      }
      return { applied: true, value: next };
    }

    if (b.targetKind === 'locator') {
      if (!isPress) return { applied: false };
      const locKey = b.key != null ? b.key : b.paramKey;
      const st = getS();
      const locs = (st && st.session && Array.isArray(st.session.locators)) ? st.session.locators : [];
      const found = locs.find((l, i) => String(l.id) === String(locKey) || String(i) === String(locKey)) || null;
      if (HX.locators && typeof HX.locators.jump === 'function') {
        HX.locators.jump(found ? found.id : locKey);
      } else if (found && typeof HX.locate === 'function') {
        HX.locate(found.beat);
      }
      return { applied: true, locator: found ? found.id : locKey };
    }

    if (b.targetKind === 'track' && (b.param === 'mute' || b.param === 'solo' || b.param === 'arm')) {
      const t = findTrack(b.trackId);
      const cur = t ? !!t[b.param] : false;
      const next = isToggleMode ? !cur : !!isPress;
      if (typeof HX.edit === 'function') {
        const verb = b.param === 'mute' ? (next ? 'Mute ' : 'Unmute ')
          : b.param === 'solo' ? (next ? 'Solo ' : 'Unsolo ')
            : (next ? 'Arm ' : 'Disarm ');
        HX.edit({ trackId: b.trackId, param: b.param }, next, verb + (t && t.name ? t.name : b.trackId));
      }
      return { applied: true, value: next };
    }

    if (b.targetKind === 'locator') {
      const locKey = b.paramKey != null ? b.paramKey : b.param;
      const st = getS();
      const locs = (st && st.session && Array.isArray(st.session.locators)) ? st.session.locators : [];
      const found = locs.find((l, i) => String(l.id) === String(locKey) || String(i) === String(locKey)) || null;
      if (HX.locators && typeof HX.locators.jump === 'function') {
        HX.locators.jump(found ? found.id : locKey);
      } else if (found && typeof HX.locate === 'function') {
        HX.locate(found.beat);
      }
      return true;
    }
    if (b.targetKind === 'devOn') {
      const devIdx = b.paramKey != null ? Number(b.paramKey) : Number(b.param || 0);
      const t = findTrack(b.trackId);
      const d = t && Array.isArray(t.devices) ? t.devices[devIdx] : null;
      const next = !(d ? !!d.on : true);
      if (typeof HX.edit === 'function') {
        HX.edit({ trackId: b.trackId, param: 'devOn', key: devIdx }, next, (next ? 'Enable ' : 'Bypass ') + (d ? d.name : 'Device'));
      }
      return true;
    }
    if (b.targetKind === 'macro') {
      const devIdx = Array.isArray(b.paramKey) ? Number(b.paramKey[0]) : 0;
      const mIdx = Array.isArray(b.paramKey) ? Number(b.paramKey[1]) : Number(b.paramKey || 0);
      const cur = readTargetNorm({ targetKind: 'macro', trackId: b.trackId, key: [devIdx, mIdx] });
      writeContinuousNorm({ targetKind: 'macro', trackId: b.trackId, key: [devIdx, mIdx], min: 0, max: 1 }, cur >= 0.5 ? 0 : 1);
      return true;
    }
    if (b.targetKind === 'track' && b.param === 'crossfadeAssign') {
      const t = findTrack(b.trackId);
      const cur = t ? (t.crossfadeAssign || null) : null;
      const side = b.paramKey;
      const next = (side === 'A' || side === 'B') ? (cur === side ? null : side) : (cur === null ? 'A' : (cur === 'A' ? 'B' : null));
      if (typeof HX.edit === 'function') {
        HX.edit({ trackId: b.trackId, param: 'crossfadeAssign' }, next, (t ? t.name : b.trackId) + ' Crossfade ' + (next || 'Off'));
      }
      return true;
    }
    if (b.targetKind === 'transport' && b.param === 'tempo') {
      if (HX.tempo && typeof HX.tempo.tap === 'function') HX.tempo.tap();
      return true;
    }
    if (b.targetKind === 'transport') {
      if (!isPress) {
        if (!isToggleMode && b.param === 'play' && typeof HX.stop === 'function') {
          HX.stop();
          return { applied: true, triggered: 'stop' };
        }
        return { applied: false };
      }
      dispatchTransportAction(b.param);
      return { applied: true, triggered: b.param };
    }

    if (b.targetKind === 'track' && b.param === 'stopClip') {
      if (!isPress) return { applied: false };
      if (typeof HX.stopTrackClip === 'function') HX.stopTrackClip(b.trackId);
      return { applied: true, stoppedTrack: b.trackId };
    }

    if (b.targetKind === 'scene') {
      if (!isPress) return { applied: false };
      const idx = b.key != null ? Number(b.key) : Number(b.param);
      if (typeof HX.launchScene === 'function' && isFinite(idx)) HX.launchScene(idx);
      else if (HX.launch && typeof HX.launch.onSceneLaunched === 'function' && isFinite(idx)) HX.launch.onSceneLaunched(idx);
      return { applied: true, scene: idx };
    }

    if (b.targetKind === 'sceneNav') {
      if (!isPress) return { applied: false };
      const nextScene = dispatchSceneNav(b.param);
      return { applied: true, sceneNav: b.param, selectedScene: nextScene };
    }

    if (b.targetKind === 'action' && b.param === 'lowLatency') {
      const val = isToggleMode ? dispatchLowLatencyToggle() : dispatchLowLatencyToggle(isPress);
      return { applied: true, value: val };
    }

    if (b.targetKind === 'dj' && String(b.param || '').startsWith('pad:') && HX.djState) {
      const padId = b.param.slice(4);
      HX.djState.activePads = HX.djState.activePads || {};
      const next = isToggleMode ? !HX.djState.activePads[padId] : !!isPress;
      HX.djState.activePads[padId] = next;
      if (typeof HX.renderDj === 'function') HX.renderDj();
      if (typeof HX.djPushState === 'function') HX.djPushState();
      return { applied: true, value: next };
    }

    if (b.targetKind === 'element') {
      if (!isPress) return { applied: false };
      if (typeof document !== 'undefined' && document && typeof document.querySelector === 'function') {
        const el = document.querySelector(b.param);
        if (el && typeof el.click === 'function') el.click();
      }
      return { applied: true };
    }

    return { applied: false };
  }

  function dispatchBindingValue(b, msgType, rawVal, opts) {
    const mode = VALID_MAPPING_MODES.has(b.mode) ? b.mode : defaultModeForBinding(b.type, b);
    const continuous = isContinuousTarget(b);
    const isNoteOff = !!(opts && opts.isNoteOff);

    /* 1. Toggle / Momentary modes (or Note bindings, or discrete targets on CC) */
    if (mode === 'toggle' || mode === 'momentary' || msgType === 'note' || !continuous) {
      if (b.targetKind === 'clip') {
        if (msgType === 'note') {
          const threshold = typeof b.velThreshold === 'number' ? b.velThreshold : 1;
          const pressed = !isNoteOff && rawVal >= threshold;
          return applyDiscreteAction(b, pressed, false, { velocity: rawVal / 127 });
        }
        const high = rawVal >= 64;
        const wasHigh = !!ccButtonPressed.get(b.id);
        ccButtonPressed.set(b.id, high);
        if (high === wasHigh) return { applied: false };
        return applyDiscreteAction(b, high, false, { velocity: rawVal / 127 });
      }
      const isToggleMode = mode === 'toggle' || (mode !== 'momentary' && msgType === 'note');
      if (msgType === 'note') {
        const threshold = typeof b.velThreshold === 'number' ? b.velThreshold : 1;
        const pressed = !isNoteOff && rawVal >= threshold;
        if (isToggleMode) {
          if (!pressed) return { applied: false };
          return applyDiscreteAction(b, true, true);
        }
        return applyDiscreteAction(b, pressed, false);
      }

      /* CC button handling */
      const high = rawVal >= 64;
      const wasHigh = !!ccButtonPressed.get(b.id);
      ccButtonPressed.set(b.id, high);
      if (mode === 'momentary') {
        return applyDiscreteAction(b, high, false);
      }
      /* Toggle mode on CC: rising edge >= 64 triggers toggle */
      if (high && !wasHigh) {
        return applyDiscreteAction(b, true, true);
      }
      return { applied: false };
    }

    /* 2. Relative Encoder Modes (2's Comp, Bin Offset, Signed Bit, Signed Bit 2) */
    if (RELATIVE_MODES.has(mode)) {
      const delta = decodeRelativeDelta(mode, rawVal);
      if (delta === 0) return { applied: false, delta: 0 };
      const sens = typeof b.sensitivity === 'number' && isFinite(b.sensitivity)
        ? clamp(b.sensitivity, MIN_SENSITIVITY, MAX_SENSITIVITY)
        : 1;
      const rMin = typeof b.rangeMin === 'number' && isFinite(b.rangeMin) ? clamp(b.rangeMin, 0, 1) : 0;
      const rMax = typeof b.rangeMax === 'number' && isFinite(b.rangeMax) ? clamp(b.rangeMax, 0, 1) : 1;
      const span = rMax - rMin;
      const curNorm = readTargetNorm(b);
      const curIn = Math.abs(span) > 1e-6 ? clamp((curNorm - rMin) / span, 0, 1) : 0;
      const step = (delta / 127) * sens;
      const nextIn = clamp(curIn + step, 0, 1);
      const outNorm = clamp(rMin + nextIn * span, 0, 1);
      const res = writeContinuousNorm(b, outNorm);
      res.delta = delta;
      return res;
    }

    /* 3. Absolute 14-bit or Absolute 7-bit */
    const normIn = opts && typeof opts.normInOverride === 'number'
      ? clamp(opts.normInOverride, 0, 1)
      : clamp(rawVal / 127, 0, 1);
    const mappedNorm = applyRange(normIn, b);
    const curNorm = readTargetNorm(b);
    const res = applyTakeover(b, mappedNorm, curNorm);
    if (!res.applied) return res;
    return writeContinuousNorm(b, res.norm);
  }

  /* ── Incoming MIDI Message Pipeline ── */
  function recordRecentCc(ch, num, val) {
    const key = ch + ':' + num;
    const now = nowFn();
    const list = (recentCcHistory.get(key) || []).filter((e) => now - e.t <= ENCODER_DETECT_WINDOW_MS);
    list.push({ val: val & 0x7f, t: now });
    if (list.length > 8) list.shift();
    recentCcHistory.set(key, list);
    return list;
  }

  function routeTrackNote(note, velocity, ch, on, portId) {
    const cap = HX.captureMidi;
    const now = nowFn();
    const pid = portId != null ? String(portId) : null;
    const noteKey = (pid != null ? pid : '') + '|' + ch + ':' + note;
    if (on) {
      heldMidiNotes.delete(noteKey);   /* re-inserting keeps the map in oldest-first order */
      heldMidiNotes.set(noteKey, { portId: pid, pitch: note, vel: velocity, ch, startMs: now });
      if (cap && typeof cap.noteOn === 'function') cap.noteOn(note, velocity, ch);
      if (heldMidiNotes.size > MAX_HELD_MIDI_NOTES) {
        /* far more keys "down" than any player has fingers: the oldest lost its note-off somewhere */
        const oldest = heldMidiNotes.values().next().value;
        if (oldest) routeTrackNote(oldest.pitch, 0, oldest.ch, false, oldest.portId);
      }
    } else {
      const held = heldMidiNotes.get(noteKey);
      heldMidiNotes.delete(noteKey);
      if (cap && typeof cap.noteOff === 'function') {
        cap.noteOff(note, ch);
      } else if (held && cap && typeof cap.recordNote === 'function') {
        cap.recordNote({
          pitch: held.pitch,
          vel: held.vel,
          ch: held.ch,
          startMs: held.startMs,
          endMs: Math.max(now, held.startMs + 30),
        });
      }
    }
    emit('midi-note', { note, velocity, ch, on });
  }

  function holdsWhilePressed(b) {
    return !!b && (b.mode === 'momentary' || b.targetKind === 'clip');
  }

  /* Let go of every held note / held control the callback claims: (portId, 'track' | 'remote') -> boolean */
  function releaseHeldInputs(shouldRelease) {
    let released = 0;
    for (const [key, held] of Array.from(heldMidiNotes.entries())) {
      if (!shouldRelease(held.portId, 'track')) continue;
      try {
        routeTrackNote(held.pitch, 0, held.ch, false, held.portId);
      } catch (_) {
        heldMidiNotes.delete(key);
      }
      released += 1;
    }
    for (const [key, held] of Array.from(heldRemoteControls.entries())) {
      if (!shouldRelease(held.portId, 'remote')) continue;
      heldRemoteControls.delete(key);
      const matches = midiBindings.filter((b) => b.type === held.type && b.ch === held.ch && b.num === held.num && holdsWhilePressed(b));
      for (let i = 0; i < matches.length; i++) {
        try {
          dispatchBindingValue(matches[i], held.type, 0, held.type === 'note' ? { isNoteOff: true } : undefined);
        } catch (_) {}
      }
      released += 1;
    }
    return released;
  }

  /* Give back what is held on ports that were unplugged, and the momentary / clip controls of a port
     that no longer does remote control. (Notes of a port whose Track switch is turned off while it is
     still plugged in keep their state: its listener can come back and deliver the real note-off.) */
  function releaseLostPorts() {
    if (!heldMidiNotes.size && !heldRemoteControls.size) return 0;
    const portsKnown = !!(midiAccess && midiAccess.inputs);
    const live = new Set();
    if (portsKnown) {
      for (const input of midiAccess.inputs.values()) {
        if (input && input.state !== 'disconnected') live.add(String(input.id));
      }
    }
    return releaseHeldInputs((portId, role) => {
      if (portId == null) return false;   /* fed in without a port: nothing to lose */
      if (portsKnown && !live.has(portId)) return true;
      if (role !== 'remote') return false;
      const cfg = portConfigs[portId];
      return !!cfg && !cfg.remote;
    });
  }

  function handleMidiMessage(ev, portInfo) {
    if (!ev || !ev.data || ev.data.length < 1) return null;
    const data = ev.data;
    const status = data[0] & 0xff;
    const d1 = data.length > 1 ? (data[1] & 0x7f) : 0;
    const d2 = data.length > 2 ? (data[2] & 0x7f) : 0;
    const cmd = status & 0xf0;
    const ch = status & 0x0f;

    const port = portInfo || ev.target || ev.currentTarget || null;
    const portId = port && port.id != null ? String(port.id) : null;
    const portName = port && port.name ? String(port.name) : (portId && portConfigs[portId] ? portConfigs[portId].name : 'MIDI In');
    const cfg = portId ? ensurePortConfig(portId, portName) : defaultPortEntry(portName);

    flashMidiLed();
    emit('midi-activity', { status, ch, d1, d2, portName });

    const isCC = cmd === 0xb0;
    const isNoteOn = cmd === 0x90 && d2 > 0;
    const isNoteOff = cmd === 0x80 || (cmd === 0x90 && d2 === 0);

    if (isCC) recordRecentCc(ch, d1, d2);

    /* Track note routing (Note On / Note Off on ports with track: true) */
    if (cfg.track && (isNoteOn || isNoteOff)) {
      routeTrackNote(d1, d2, ch, isNoteOn, portId);
    }

    /* Remote mapping learn & dispatch (only on ports with remote: true) */
    if (!cfg.remote) return { routed: true, remote: false };

    /* MIDI Learn capture */
    if (midiMapMode && pendingMidiTarget && (isCC || isNoteOn)) {
      const msgType = isCC ? 'cc' : 'note';
      let learnedMode = pendingMidiTarget.mode;
      if (!learnedMode && isCC && isContinuousTarget(pendingMidiTarget)) {
        const samples = recentCcHistory.get(ch + ':' + d1) || [];
        learnedMode = detectEncoderMode(samples) || defaultCcMode;
      }
      const created = bindMidiTarget(
        Object.assign({}, pendingMidiTarget, learnedMode ? { mode: learnedMode } : null),
        msgType,
        ch,
        d1
      );
      if (pendingMidiEl && pendingMidiEl.classList) pendingMidiEl.classList.add('midi-mapped');
      clearPendingMidiTarget();
      renderMappingPanel('midi');
      syncMappedBadges();
      toast('Mapped ' + (msgType === 'cc' ? 'CC ' : 'Note ') + d1 + ' (Ch ' + (ch + 1) + ') → ' + created.label, 2400);
      info('Mapped ' + (msgType === 'cc' ? 'CC ' : 'Note ') + d1 + ' (Ch ' + (ch + 1) + ') → ' + created.label);
      emit('midi-learned', created);
      return { learned: created };
    }

    /* Dispatch to bound targets (including Multi-Target & 14-bit MSB/LSB pairs) */
    if (isCC) {
      const results = [];

      /* Direct CC matches (7-bit, relative, toggle/momentary, and 14-bit MSB 0..31) */
      const directMatches = midiBindings.filter((b) => b.type === 'cc' && b.ch === ch && b.num === d1);
      if (directMatches.length) {
        if (portId != null && directMatches.some(holdsWhilePressed)) {
          const holdKey = portId + '|cc|' + ch + ':' + d1;
          if (d2 >= 64) heldRemoteControls.set(holdKey, { portId, type: 'cc', ch, num: d1 });
          else heldRemoteControls.delete(holdKey);
        }
        if (d1 >= 0 && d1 <= 31) {
          const k14 = ch + ':' + d1;
          /* MIDI 1.0 14-bit: receiving MSB resets LSB to 0 until paired LSB arrives */
          cc14State.set(k14, { msb: d2, lsb: 0 });
        }
        for (let i = 0; i < directMatches.length; i++) {
          const b = directMatches[i];
          if (b.mode === 'abs14' && d1 >= 0 && d1 <= 31) {
            const st14 = cc14State.get(ch + ':' + d1) || { msb: d2, lsb: 0 };
            const val14 = ((st14.msb & 0x7f) << 7) | (st14.lsb & 0x7f);
            results.push(dispatchBindingValue(b, 'cc', d2, { normInOverride: val14 / 16383 }));
          } else {
            results.push(dispatchBindingValue(b, 'cc', d2));
          }
        }
      }

      /* 14-bit LSB companion CC (CC 32..63 pairs with MSB CC 0..31) */
      if (d1 >= 32 && d1 <= 63) {
        const msbNum = d1 - 32;
        const lsbMatches = midiBindings.filter(
          (b) => b.type === 'cc' && b.ch === ch && b.num === msbNum && b.mode === 'abs14'
        );
        if (lsbMatches.length) {
          const k14 = ch + ':' + msbNum;
          const prev = cc14State.get(k14) || { msb: 0, lsb: 0 };
          const next14 = { msb: prev.msb, lsb: d2 };
          cc14State.set(k14, next14);
          const val14 = ((next14.msb & 0x7f) << 7) | (next14.lsb & 0x7f);
          for (let i = 0; i < lsbMatches.length; i++) {
            results.push(dispatchBindingValue(lsbMatches[i], 'cc', d2, { normInOverride: val14 / 16383 }));
          }
        }
      }

      if (results.length) return { dispatched: results };
    } else if (isNoteOn || isNoteOff) {
      const matches = midiBindings.filter((b) => b.type === 'note' && b.ch === ch && b.num === d1);
      if (matches.length) {
        if (portId != null) {
          const holdKey = portId + '|note|' + ch + ':' + d1;
          if (isNoteOn && matches.some(holdsWhilePressed)) heldRemoteControls.set(holdKey, { portId, type: 'note', ch, num: d1 });
          else if (isNoteOff) heldRemoteControls.delete(holdKey);
        }
        const results = [];
        for (let i = 0; i < matches.length; i++) {
          const b = matches[i];
          if (isNoteOff && b.mode !== 'momentary' && b.targetKind !== 'clip') continue;
          results.push(dispatchBindingValue(b, 'note', d2, { isNoteOff }));
        }
        if (results.length) return { dispatched: results };
      }
    }

    return { routed: true };
  }

  /* ── DOM Target Resolution (shared by MIDI Map & Key Map) ── */
  function resolveTrackIdForEl(el) {
    if (!el) return null;
    if (typeof el.getAttribute === 'function') {
      const direct = el.getAttribute('data-track-id');
      if (direct) return direct;
    }
    if (typeof el.closest === 'function') {
      const withId = el.closest('[data-track-id]');
      if (withId && typeof withId.getAttribute === 'function') {
        const tid = withId.getAttribute('data-track-id');
        if (tid) return tid;
      }
      const strip = el.closest('.strip');
      if (strip) {
        if (strip.classList && strip.classList.contains('master')) {
          const st = getS();
          return (st && st.session && st.session.master && st.session.master.id) || 'master';
        }
        const aria = typeof strip.getAttribute === 'function' ? strip.getAttribute('aria-label') : null;
        const byAria = findTrackByName(aria);
        if (byAria) return byAria.id;
        if (typeof strip.querySelector === 'function') {
          const nameEl = strip.querySelector('.s-name span');
          const bySpan = nameEl && findTrackByName((nameEl.dataset && nameEl.dataset.full) || nameEl.textContent);   // the full name: the shown one may be shortened
          if (bySpan) return bySpan.id;
        }
      }
    }
    const st = getS();
    return (st && st.ui && st.ui.trackId) || null;
  }

  function resolveTargetElement(rawEl) {
    if (!rawEl || typeof rawEl !== 'object') return null;
    const closest = (sel) => (typeof rawEl.closest === 'function' ? rawEl.closest(sel) : null);

    /* Ignore MIDI/Key map toggle buttons, banners, and the Mapping Browser panel itself */
    if (closest('#btnMidiMap, #btnKeyMap, #hxMappingPanel, .hx-map-panel, .midi-map-banner, .key-map-banner, [data-midi-ignore]')) {
      return null;
    }

    /* 1. Explicit [data-midi-target] */
    const explicit = closest('[data-midi-target]');
    if (explicit) {
      const spec = String(explicit.getAttribute('data-midi-target') || '').trim();
      const attrTrack = explicit.getAttribute('data-track-id') || resolveTrackIdForEl(explicit);
      const attrParam = explicit.getAttribute('data-param');
      const attrLabel = explicit.getAttribute('data-label') || explicit.getAttribute('aria-label') || spec;
      const attrMin = explicit.getAttribute('data-min');
      const attrMax = explicit.getAttribute('data-max');
      const attrKey = explicit.getAttribute('data-key');

      let targetKind = explicit.getAttribute('data-target-kind') || 'track';
      let param = attrParam || spec;
      let key = attrKey != null ? attrKey : undefined;

      if (spec.includes(':')) {
        const parts = spec.split(':');
        targetKind = parts[0];
        param = parts[1];
        if (parts[2] !== undefined && key === undefined) key = parts[2];
      } else if (['play', 'stop', 'rec', 'loop', 'tap', 'metro', 'start'].includes(spec)) {
        targetKind = 'transport';
        param = spec;
      } else if (spec === 'lowLatency' || spec === 'low-latency') {
        targetKind = 'action';
        param = 'lowLatency';
      } else if (spec === 'send') {
        targetKind = 'send';
        if (key !== undefined && !isNaN(Number(key))) key = Number(key);
      } else if (spec === 'scene') {
        targetKind = 'scene';
        if (key !== undefined && !isNaN(Number(key))) key = Number(key);
      }

      const min = attrMin != null && isFinite(Number(attrMin)) ? Number(attrMin) : (param === 'pan' || param === 'crossfader' ? -1 : 0);
      const max = attrMax != null && isFinite(Number(attrMax)) ? Number(attrMax) : 1;
      return {
        targetKind,
        trackId: (targetKind === 'track' || targetKind === 'send' || targetKind === 'devParam') ? attrTrack : null,
        param,
        key,
        label: attrLabel,
        min,
        max,
        el: explicit,
      };
    }

    /* 2. Transport & top-level action buttons */
    const transportMap = [
      ['#btnPlay', 'transport', 'play', 'Transport Play'],
      ['#btnStop', 'transport', 'stop', 'Transport Stop'],
      ['#btnRec', 'transport', 'rec', 'Transport Record'],
      ['#btnSessionRec', 'transport', 'sessionRec', 'Session Record'],
      ['#btnBackToArr', 'transport', 'backToArr', 'Back to Arrangement'],
      ['#btnGlobalFollow', 'transport', 'globalFollow', 'Enable Follow Actions'],
      ['#btnLoop', 'transport', 'loop', 'Transport Loop'],
      ['#btnTap', 'transport', 'tap', 'Tap Tempo'],
      ['#btnMetro', 'transport', 'metro', 'Metronome'],
      ['#btnStart', 'transport', 'start', 'Go to Start'],
      ['#btnLowLatency', 'action', 'lowLatency', 'Low Latency Monitoring'],
      ['#btnSceneUp', 'sceneNav', 'up', 'Scene Up'],
      ['#btnSceneDown', 'sceneNav', 'down', 'Scene Down'],
    ];
    for (let i = 0; i < transportMap.length; i++) {
      const [sel, targetKind, param, label] = transportMap[i];
      const hit = closest(sel);
      if (hit) {
        return { targetKind, trackId: null, param, label, min: 0, max: 1, el: hit };
      }
    }

    /* 3. Mixer strip controls */
    const fader = closest('.strip .fader');
    if (fader) {
      const trackId = resolveTrackIdForEl(fader);
      const t = findTrack(trackId);
      return {
        targetKind: 'track',
        trackId,
        param: 'fader',
        label: (t ? t.name : trackId || 'Track') + ' Volume',
        min: 0,
        max: 1,
        el: fader,
      };
    }

    const muteBtn = closest('.strip .tog.m');
    if (muteBtn) {
      const trackId = resolveTrackIdForEl(muteBtn);
      const t = findTrack(trackId);
      return {
        targetKind: 'track',
        trackId,
        param: 'mute',
        label: (t ? t.name : trackId || 'Track') + ' Mute',
        min: 0,
        max: 1,
        el: muteBtn,
      };
    }

    const soloBtn = closest('.strip .tog.s');
    if (soloBtn) {
      const trackId = resolveTrackIdForEl(soloBtn);
      const t = findTrack(trackId);
      return {
        targetKind: 'track',
        trackId,
        param: 'solo',
        label: (t ? t.name : trackId || 'Track') + ' Solo',
        min: 0,
        max: 1,
        el: soloBtn,
      };
    }

    const armBtn = closest('.strip .tog.r');
    if (armBtn) {
      const trackId = resolveTrackIdForEl(armBtn);
      const t = findTrack(trackId);
      return {
        targetKind: 'track',
        trackId,
        param: 'arm',
        label: (t ? t.name : trackId || 'Track') + ' Arm',
        min: 0,
        max: 1,
        el: armBtn,
      };
    }

    const xfSlider = closest('.strip .xf-slider, #xfSlider');
    if (xfSlider) {
      return {
        targetKind: 'track',
        trackId: 'master',
        param: 'crossfader',
        label: 'Crossfader',
        min: -1,
        max: 1,
        el: xfSlider,
      };
    }

    const xfAb = closest('.strip .xf-ab, .strip .xf-btn, [data-xf-assign]');
    if (xfAb) {
      const trackId = resolveTrackIdForEl(xfAb);
      const t = findTrack(trackId);
      const side = (typeof xfAb.getAttribute === 'function' && xfAb.getAttribute('data-xf-assign'))
        || (xfAb.textContent && /^[AB]$/i.test(xfAb.textContent.trim()) ? xfAb.textContent.trim().toUpperCase() : null);
      return {
        targetKind: 'track',
        trackId,
        param: 'crossfadeAssign',
        key: side || undefined,
        label: (t ? t.name : trackId || 'Track') + ' Crossfade ' + (side || 'A/B'),
        min: 0,
        max: 1,
        el: xfAb,
      };
    }

    /* 3b. Tempo display/control */
    const tempoEl = closest('#tempoVal, #tempoBox, [data-tempo]');
    if (tempoEl) {
      return {
        targetKind: 'transport',
        trackId: null,
        param: 'tempo',
        label: 'Session Tempo (BPM)',
        min: 40,
        max: 240,
        el: tempoEl,
      };
    }

    /* 3c. Arrangement Locators */
    const locEl = closest('.loc-flag, [data-locator-id], [data-locator]');
    if (locEl) {
      const locId = (typeof locEl.getAttribute === 'function' && (locEl.getAttribute('data-locator-id') || locEl.getAttribute('data-locator'))) || '0';
      const locName = (typeof locEl.getAttribute === 'function' && locEl.getAttribute('data-locator-name'))
        || (locEl.textContent && locEl.textContent.trim()) || ('Locator ' + locId);
      return {
        targetKind: 'locator',
        trackId: null,
        param: 'jump',
        key: locId,
        label: 'Locator · ' + locName,
        min: 0,
        max: 1,
        el: locEl,
      };
    }

    /* 3d. Device On/Off toggle (.dev-on) */
    const devOnEl = closest('.dev-on');
    if (devOnEl) {
      const trackId = resolveTrackIdForEl(devOnEl);
      const devCard = typeof devOnEl.closest === 'function' ? devOnEl.closest('[data-dev-idx], .dev') : null;
      const rawIdx = (typeof devOnEl.getAttribute === 'function' && devOnEl.getAttribute('data-dev-idx'))
        || (devCard && typeof devCard.getAttribute === 'function' && devCard.getAttribute('data-dev-idx'));
      const devIdx = rawIdx != null && rawIdx !== '' ? Number(rawIdx) : 0;
      const t = findTrack(trackId);
      const d = t && Array.isArray(t.devices) ? t.devices[devIdx] : null;
      return {
        targetKind: 'devOn',
        trackId,
        param: 'devOn',
        key: devIdx,
        label: (d ? d.name : 'Device ' + (devIdx + 1)) + ' On/Off',
        min: 0,
        max: 1,
        el: devOnEl,
      };
    }

    /* 3e. Rack Macros (.rack-macro, .macro-knob, [data-macro-idx]) */
    const macroEl = closest('.rack-macro, .macro-knob, [data-macro-idx]');
    if (macroEl) {
      const trackId = resolveTrackIdForEl(macroEl);
      const devIdx = Number((typeof macroEl.getAttribute === 'function' && macroEl.getAttribute('data-dev-idx')) || 0) || 0;
      const mIdx = Number((typeof macroEl.getAttribute === 'function' && macroEl.getAttribute('data-macro-idx')) || 0) || 0;
      const mLabel = (typeof macroEl.getAttribute === 'function' && macroEl.getAttribute('data-label'))
        || ('Macro ' + (mIdx + 1));
      return {
        targetKind: 'macro',
        trackId,
        param: 'macro',
        key: [devIdx, mIdx],
        label: 'Rack · ' + mLabel,
        min: 0,
        max: 1,
        el: macroEl,
      };
    }

    const stripKnob = closest('.strip .knob');
    if (stripKnob) {
      const trackId = resolveTrackIdForEl(stripKnob);
      const t = findTrack(trackId);
      if (stripKnob.classList && stripKnob.classList.contains('bi')) {
        return {
          targetKind: 'track',
          trackId,
          param: 'pan',
          label: (t ? t.name : trackId || 'Track') + ' Pan',
          min: -1,
          max: 1,
          el: stripKnob,
        };
      }
      const stripEl = closest('.strip');
      let sendIdx = 0;
      if (stripEl && typeof stripEl.querySelectorAll === 'function') {
        const sendKnobs = Array.from(stripEl.querySelectorAll('.s-sends .knob:not(.bi)'));
        const pos = sendKnobs.indexOf(stripKnob);
        if (pos >= 0) sendIdx = pos;
      }
      const sendObj = t && Array.isArray(t.sends) ? t.sends[sendIdx] : null;
      const sendKey = sendObj && sendObj.index != null ? sendObj.index : sendIdx;
      return {
        targetKind: 'send',
        trackId,
        param: 'send',
        key: sendKey,
        label: (t ? t.name : trackId || 'Track') + ' Send ' + (sendObj && sendObj.name ? sendObj.name : String.fromCharCode(65 + sendIdx)),
        min: 0,
        max: 1,
        el: stripKnob,
      };
    }

    /* 4. DJ knobs */
    const djKnob = closest('.dj-knob, [data-learn]');
    if (djKnob) {
      const param = (typeof djKnob.getAttribute === 'function' && (djKnob.getAttribute('data-learn') || djKnob.getAttribute('data-param'))) || 'washout';
      const nameEl = typeof djKnob.querySelector === 'function' ? djKnob.querySelector('.dj-knob-name') : null;
      const label = (nameEl && nameEl.textContent) || param;
      return {
        targetKind: 'dj',
        trackId: null,
        param,
        label: 'DJ · ' + label,
        min: 0,
        max: 1,
        el: djKnob,
      };
    }

    /* 5. Device knobs */
    const devKnob = closest('.knob');
    if (devKnob) {
      const trackId = resolveTrackIdForEl(devKnob);
      const di = Number(devKnob.getAttribute && devKnob.getAttribute('data-dev-idx')) || 0;
      const pi = Number(devKnob.getAttribute && devKnob.getAttribute('data-param-idx')) || 0;
      const t = findTrack(trackId);
      const d = t && Array.isArray(t.devices) ? t.devices[di] : null;
      const p = d && Array.isArray(d.params) ? d.params[pi] : null;
      return {
        targetKind: 'devParam',
        trackId,
        param: 'devParam',
        key: [di, pi],
        label: (d ? d.name + ' · ' : '') + (p ? p.n : 'Param ' + (pi + 1)),
        min: p && typeof p.min === 'number' ? p.min : 0,
        max: p && typeof p.max === 'number' ? p.max : 1,
        el: devKnob,
      };
    }

    /* 6. Session clip slots (.slot.clip / .slot.empty with data-key="<trackId>:<slotIdx>") */
    const slotEl = closest('.slot.clip, .slot.empty');
    if (slotEl) {
      const dKey = (slotEl.dataset && slotEl.dataset.key) || (typeof slotEl.getAttribute === 'function' ? slotEl.getAttribute('data-key') : '') || '';
      const ci = dKey.lastIndexOf(':');
      if (ci > 0) {
        const trackId = dKey.slice(0, ci);
        const slotIdx = Number(dKey.slice(ci + 1));
        if (Number.isInteger(slotIdx) && slotIdx >= 0) {
          const t = findTrack(trackId);
          const nameEl = typeof slotEl.querySelector === 'function' ? slotEl.querySelector('span') : null;
          const clipName = nameEl && nameEl.textContent ? nameEl.textContent.trim() : '';
          return {
            targetKind: 'clip',
            trackId,
            param: 'clip',
            key: slotIdx,
            label: (t ? t.name : trackId) + ' · Slot ' + (slotIdx + 1) + (clipName ? ' (' + clipName + ')' : ''),
            min: 0,
            max: 1,
            mode: 'momentary',
            el: slotEl,
          };
        }
      }
    }

    /* 7. Track Stop / Stop All buttons (.stoprow) */
    const stopEl = closest('.stoprow');
    if (stopEl) {
      const dKey = (stopEl.dataset && stopEl.dataset.key) || (typeof stopEl.getAttribute === 'function' ? stopEl.getAttribute('data-key') : '') || '';
      if (dKey === 'stop:all') {
        return {
          targetKind: 'transport',
          trackId: null,
          param: 'stopAll',
          label: 'Stop All Clips',
          min: 0,
          max: 1,
          el: stopEl,
        };
      }
      if (dKey.startsWith('stop:')) {
        const trackId = dKey.slice(5);
        const t = findTrack(trackId);
        return {
          targetKind: 'track',
          trackId,
          param: 'stopClip',
          label: (t ? t.name : trackId) + ' Stop Clip',
          min: 0,
          max: 1,
          el: stopEl,
        };
      }
    }

    /* 8. Scene launch buttons (.scene with data-key="scene:<idx>", [data-scene], .scene-btn, .sc-launch) */
    const sceneBtn = closest('.scene, [data-scene], .scene-btn, .sc-launch');
    if (sceneBtn) {
      let idx = NaN;
      if (typeof sceneBtn.getAttribute === 'function') {
        const ds = sceneBtn.getAttribute('data-scene');
        if (ds != null && ds !== '') idx = Number(ds);
        if (!Number.isFinite(idx)) {
          const dk = (sceneBtn.dataset && sceneBtn.dataset.key) || sceneBtn.getAttribute('data-key') || '';
          if (dk.startsWith('scene:')) idx = Number(dk.slice(6));
        }
      } else if (sceneBtn.dataset && sceneBtn.dataset.key && sceneBtn.dataset.key.startsWith('scene:')) {
        idx = Number(sceneBtn.dataset.key.slice(6));
      }
      if (!Number.isFinite(idx) || idx < 0) idx = 0;
      const nameEl = typeof sceneBtn.querySelector === 'function' ? sceneBtn.querySelector('.scene-name') : null;
      const scName = nameEl && nameEl.textContent ? nameEl.textContent.trim() : ('Scene ' + (idx + 1));
      return {
        targetKind: 'scene',
        trackId: null,
        param: 'scene',
        key: idx,
        label: scName,
        min: 0,
        max: 1,
        el: sceneBtn,
      };
    }

    return null;
  }

  /* ── Ableton-style Mapping Browser Panel & Live Highlight Badges ── */
  function ensureMapStyles() {
    if (typeof document === 'undefined' || !document || !document.head || typeof document.createElement !== 'function') return;
    if (typeof document.getElementById === 'function' && document.getElementById('hxMidiMapStyles')) return;
    const style = document.createElement('style');
    style.id = 'hxMidiMapStyles';
    style.textContent = [
      'body.midi-map-mode .strip .fader, body.midi-map-mode .strip .tog, body.midi-map-mode .strip .knob, body.midi-map-mode .strip .xf-ab, body.midi-map-mode .strip .xf-btn, body.midi-map-mode .dev-on, body.midi-map-mode .rack-macro, body.midi-map-mode .macro-knob, body.midi-map-mode .loc-flag, body.midi-map-mode #tempoVal, body.midi-map-mode #tempoBox, body.midi-map-mode #btnPlay, body.midi-map-mode #btnStop, body.midi-map-mode #btnRec, body.midi-map-mode #btnSessionRec, body.midi-map-mode #btnBackToArr, body.midi-map-mode #btnGlobalFollow, body.midi-map-mode #btnLoop, body.midi-map-mode #btnTap, body.midi-map-mode #btnMetro, body.midi-map-mode #btnSceneUp, body.midi-map-mode #btnSceneDown, body.midi-map-mode .dj-knob, body.midi-map-mode .knob, body.midi-map-mode [data-midi-target], body.midi-map-mode [data-scene], body.midi-map-mode .scene, body.midi-map-mode .slot.clip, body.midi-map-mode .slot.empty, body.midi-map-mode .stoprow { outline: 1.5px solid rgba(72, 160, 255, 0.72); background-color: rgba(56, 132, 244, 0.16); cursor: crosshair !important; position: relative; }',
      'body.key-map-mode .strip .tog, body.key-map-mode .strip .xf-ab, body.key-map-mode .strip .xf-btn, body.key-map-mode .dev-on, body.key-map-mode .loc-flag, body.key-map-mode #tempoVal, body.key-map-mode #tempoBox, body.key-map-mode #btnPlay, body.key-map-mode #btnStop, body.key-map-mode #btnRec, body.key-map-mode #btnSessionRec, body.key-map-mode #btnBackToArr, body.key-map-mode #btnGlobalFollow, body.key-map-mode #btnLoop, body.key-map-mode #btnTap, body.key-map-mode #btnMetro, body.key-map-mode #btnLowLatency, body.key-map-mode #btnSceneUp, body.key-map-mode #btnSceneDown, body.key-map-mode [data-midi-target], body.key-map-mode [data-scene], body.key-map-mode .scene, body.key-map-mode .scene-btn, body.key-map-mode .slot.clip, body.key-map-mode .slot.empty, body.key-map-mode .stoprow { outline: 1.5px solid rgba(255, 168, 52, 0.78); background-color: rgba(255, 152, 32, 0.16); cursor: crosshair !important; position: relative; }',
      '.midi-learn-armed { outline: 2px solid #4aa8ff !important; box-shadow: 0 0 0 3px rgba(74, 168, 255, 0.35); }',
      '.key-learn-armed { outline: 2px solid #ffa93a !important; box-shadow: 0 0 0 3px rgba(255, 169, 58, 0.35); }',
      '.hx-map-badge { position: absolute; top: -7px; right: -4px; z-index: 40; pointer-events: none; font: 700 9px/1.2 ui-monospace, Menlo, monospace; padding: 1px 4px; border-radius: 3px; background: #2674e8; color: #fff; box-shadow: 0 1px 3px rgba(0,0,0,0.5); white-space: nowrap; }',
      'body.key-map-mode .hx-map-badge { background: #d97706; }',
      '.hx-map-panel { position: fixed; left: 14px; bottom: 44px; z-index: 950; width: min(680px, calc(100vw - 28px)); max-height: min(380px, 52vh); display: flex; flex-direction: column; background: var(--panel, #191c22); color: var(--text, #e8ecf2); border: 1px solid var(--line, #2e3440); border-radius: 10px; box-shadow: 0 14px 36px rgba(0,0,0,0.55); font: 12px/1.35 system-ui, -apple-system, sans-serif; overflow: hidden; }',
      'body.midi-map-mode #toast, body.key-map-mode #toast, body.midi-map-mode .toast, body.key-map-mode .toast { bottom: auto !important; top: 86px !important; z-index: 1000; }',
      '.hx-map-panel-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 12px; background: rgba(255,255,255,0.03); border-bottom: 1px solid var(--line, #2e3440); }',
      '.hx-map-panel-title { font-weight: 700; font-size: 12px; letter-spacing: 0.02em; }',
      '.hx-map-panel-status { font-size: 11px; color: var(--muted, #9aa4b2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }',
      '.hx-map-panel-body { overflow: auto; flex: 1; padding: 6px 10px; }',
      '.hx-map-table { width: 100%; border-collapse: collapse; font-size: 11px; }',
      '.hx-map-table th { text-align: left; font-weight: 600; color: var(--muted, #9aa4b2); padding: 4px 6px; border-bottom: 1px solid var(--line, #2e3440); }',
      '.hx-map-table td { padding: 4px 6px; border-bottom: 1px solid rgba(255,255,255,0.05); vertical-align: middle; }',
      '.hx-map-table select, .hx-map-table input[type="number"] { background: var(--bg, #111419); color: inherit; border: 1px solid var(--line, #2e3440); border-radius: 4px; padding: 2px 4px; font-size: 11px; }',
      '.hx-map-table input[type="number"] { width: 52px; }',
      '.hx-map-btn { background: rgba(255,255,255,0.07); color: inherit; border: 1px solid var(--line, #2e3440); border-radius: 4px; padding: 2px 7px; font-size: 11px; cursor: pointer; }',
      '.hx-map-btn:hover { background: rgba(255,255,255,0.14); }',
      '.hx-map-btn.primary { background: #2674e8; border-color: #3a85f2; color: #fff; font-weight: 600; }',
      '.hx-map-panel-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 12px; background: rgba(255,255,255,0.03); border-top: 1px solid var(--line, #2e3440); }',
      '.hx-map-foot-grp { display: flex; align-items: center; gap: 8px; }',
      '.hx-map-empty { padding: 14px 6px; color: var(--muted, #9aa4b2); text-align: center; }',
    ].join('\n');
    if (typeof document.head.appendChild === 'function') document.head.appendChild(style);
  }

  function makeDomEl(tag, opts, text) {
    const el = document.createElement(tag);
    const o = opts || {};
    if (o.id) el.id = o.id;
    if (o.className) {
      el.className = o.className;
      if (el.classList && typeof el.classList.add === 'function') {
        String(o.className).split(/\s+/).filter(Boolean).forEach((c) => el.classList.add(c));
      }
    }
    if (o.attrs && typeof el.setAttribute === 'function') {
      for (const k of Object.keys(o.attrs)) {
        if (o.attrs[k] != null) el.setAttribute(k, String(o.attrs[k]));
      }
    }
    if (o.value !== undefined) el.value = String(o.value);
    if (text !== undefined && text !== null) el.textContent = String(text);
    if (o.on && typeof el.addEventListener === 'function') {
      for (const ev of Object.keys(o.on)) {
        el.addEventListener(ev, o.on[ev]);
      }
    } else if (o.on) {
      for (const ev of Object.keys(o.on)) {
        el['on' + ev] = o.on[ev];
      }
    }
    return el;
  }

  function formatMidiAddress(b) {
    const chDisp = (b.ch || 0) + 1;
    if (b.type === 'note') return 'Ch ' + chDisp + ' · Note ' + b.num;
    return 'Ch ' + chDisp + ' · CC ' + b.num + (b.mode === 'abs14' ? ' (14b)' : '');
  }

  function formatBadgeText(kind, b) {
    if (kind === 'key') return 'Key ' + String(b.key || '').toUpperCase();
    return b.type === 'note' ? ('N' + b.num) : ('CC ' + b.num);
  }

  function syncMappedBadges() {
    if (typeof document === 'undefined' || !document || !document.body) return;
    if (typeof document.body.querySelectorAll !== 'function' && typeof document.querySelectorAll !== 'function') return;
    const qAll = (sel) => (typeof document.querySelectorAll === 'function'
      ? Array.from(document.querySelectorAll(sel))
      : Array.from(document.body.querySelectorAll(sel)));

    /* Remove old badges first */
    qAll('.hx-map-badge').forEach((node) => {
      if (typeof node.remove === 'function') node.remove();
    });

    if (!midiMapMode && !keyMapMode) return;
    if (typeof document.createElement !== 'function') return;

    const activeKind = midiMapMode ? 'midi' : 'key';
    const candidates = qAll(MAPPABLE_SELECTORS);
    for (let i = 0; i < candidates.length; i++) {
      const el = candidates[i];
      const resolved = resolveTargetElement(el);
      if (!resolved) continue;
      const sig = targetSignature(resolved);
      let match = null;
      if (activeKind === 'midi') {
        match = midiBindings.find((b) => targetSignature(b) === sig) || null;
        if (el.classList) el.classList.toggle('midi-mapped', !!match);
      } else {
        match = keyBindings.find((b) => targetSignature({
          targetKind: b.targetKind,
          trackId: b.trackId,
          param: b.param,
          key: b.paramKey,
        }) === sig) || null;
        if (el.classList) el.classList.toggle('key-mapped', !!match);
      }
      if (match && typeof el.appendChild === 'function') {
        const badge = makeDomEl('span', {
          className: 'hx-map-badge',
          attrs: { 'data-midi-ignore': '1' },
        }, formatBadgeText(activeKind, match));
        el.appendChild(badge);
      }
    }
  }

  function removeMappingPanel() {
    if (typeof document === 'undefined' || !document) return;
    const existing = typeof document.getElementById === 'function' ? document.getElementById('hxMappingPanel') : null;
    if (existing && typeof existing.remove === 'function') existing.remove();
  }

  function renderMappingPanel(kind) {
    if (typeof document === 'undefined' || !document || !document.body || typeof document.createElement !== 'function') {
      return null;
    }
    const modeKind = kind || (midiMapMode ? 'midi' : (keyMapMode ? 'key' : null));
    if (!modeKind) {
      removeMappingPanel();
      return null;
    }

    ensureMapStyles();
    removeMappingPanel();

    const isMidi = modeKind === 'midi';
    const list = isMidi ? midiBindings : keyBindings;
    const pending = isMidi ? pendingMidiTarget : pendingKeyTarget;

    const panel = makeDomEl('aside', {
      id: 'hxMappingPanel',
      className: 'hx-map-panel',
      attrs: {
        role: 'region',
        'aria-label': isMidi ? 'MIDI Mappings Browser' : 'Key Mappings Browser',
        'data-midi-ignore': '1',
        'data-map-kind': modeKind,
      },
    });

    /* Header */
    const head = makeDomEl('div', { className: 'hx-map-panel-head' });
    head.appendChild(makeDomEl('span', { className: 'hx-map-panel-title' },
      (isMidi ? 'MIDI Mappings' : 'Key Mappings') + ' (' + list.length + ')'));
    const statusText = pending
      ? ('Armed: ' + pending.label + (isMidi ? ' — move a MIDI control' : ' — press any key'))
      : (isMidi ? 'Click any highlighted control, then turn a MIDI knob/button' : 'Click any highlighted control, then press a key');
    head.appendChild(makeDomEl('span', { className: 'hx-map-panel-status' }, statusText));
    panel.appendChild(head);

    /* Body */
    const body = makeDomEl('div', { className: 'hx-map-panel-body' });
    if (!list.length) {
      body.appendChild(makeDomEl('div', { className: 'hx-map-empty' },
        isMidi ? 'No MIDI mappings yet. Click a fader, knob, or button to learn.' : 'No Key mappings yet. Click a control and press a key.'));
    } else {
      const table = makeDomEl('table', { className: 'hx-map-table' });
      const thead = makeDomEl('thead');
      const headRow = makeDomEl('tr');
      const cols = isMidi
        ? ['Ch / CC', 'Target', 'Mode', 'Min %', 'Max %', '⇄', '×']
        : ['Key', 'Target', '×'];
      cols.forEach((c) => headRow.appendChild(makeDomEl('th', null, c)));
      thead.appendChild(headRow);
      table.appendChild(thead);

      const tbody = makeDomEl('tbody');
      list.forEach((b) => {
        const tr = makeDomEl('tr', { attrs: { 'data-binding-id': b.id } });
        if (isMidi) {
          tr.appendChild(makeDomEl('td', { className: 'hx-map-addr' }, formatMidiAddress(b)));
          tr.appendChild(makeDomEl('td', { className: 'hx-map-target' }, b.label));

          /* Mode <select> */
          const modeTd = makeDomEl('td');
          const modeSel = makeDomEl('select', {
            className: 'hx-map-mode-sel',
            attrs: { 'aria-label': 'Mapping mode for ' + b.label, 'data-binding-id': b.id },
            on: {
              change(e) {
                const val = (e && e.target && e.target.value) || modeSel.value;
                updateMidiBinding(b.id, { mode: val });
              },
            },
          });
          MAPPING_MODES.forEach((m) => {
            const opt = makeDomEl('option', {
              value: m.id,
              attrs: m.id === b.mode ? { value: m.id, selected: 'selected' } : { value: m.id },
            }, m.label);
            if (m.id === b.mode) opt.selected = true;
            modeSel.appendChild(opt);
          });
          modeSel.value = b.mode;
          modeTd.appendChild(modeSel);
          tr.appendChild(modeTd);

          /* Min % */
          const minTd = makeDomEl('td');
          const minPct = Math.round((typeof b.rangeMin === 'number' ? b.rangeMin : 0) * 100);
          const minInp = makeDomEl('input', {
            className: 'hx-map-min',
            value: String(minPct),
            attrs: { type: 'number', min: '0', max: '100', step: '1', 'aria-label': 'Min % for ' + b.label, 'data-binding-id': b.id },
            on: {
              change(e) {
                const v = clamp(Number((e && e.target && e.target.value) || minInp.value) || 0, 0, 100);
                updateMidiBinding(b.id, { rangeMin: v / 100 });
              },
            },
          });
          minTd.appendChild(minInp);
          tr.appendChild(minTd);

          /* Max % */
          const maxTd = makeDomEl('td');
          const maxPct = Math.round((typeof b.rangeMax === 'number' ? b.rangeMax : 1) * 100);
          const maxInp = makeDomEl('input', {
            className: 'hx-map-max',
            value: String(maxPct),
            attrs: { type: 'number', min: '0', max: '100', step: '1', 'aria-label': 'Max % for ' + b.label, 'data-binding-id': b.id },
            on: {
              change(e) {
                const v = clamp(Number((e && e.target && e.target.value) || maxInp.value) || 0, 0, 100);
                updateMidiBinding(b.id, { rangeMax: v / 100 });
              },
            },
          });
          maxTd.appendChild(maxInp);
          tr.appendChild(maxTd);

          /* Invert button */
          const invTd = makeDomEl('td');
          invTd.appendChild(makeDomEl('button', {
            className: 'hx-map-btn hx-map-invert',
            attrs: { type: 'button', title: 'Invert Min / Max range', 'aria-label': 'Invert range for ' + b.label, 'data-binding-id': b.id },
            on: { click() { invertRange(b.id); } },
          }, '⇄'));
          tr.appendChild(invTd);

          /* Delete button */
          const delTd = makeDomEl('td');
          delTd.appendChild(makeDomEl('button', {
            className: 'hx-map-btn hx-map-del',
            attrs: { type: 'button', title: 'Delete mapping', 'aria-label': 'Delete mapping for ' + b.label, 'data-binding-id': b.id },
            on: { click() { removeMidiBinding(b.id); } },
          }, '×'));
          tr.appendChild(delTd);
        } else {
          tr.appendChild(makeDomEl('td', { className: 'hx-map-addr' }, String(b.key || '').toUpperCase()));
          tr.appendChild(makeDomEl('td', { className: 'hx-map-target' }, b.label));
          const delTd = makeDomEl('td');
          delTd.appendChild(makeDomEl('button', {
            className: 'hx-map-btn hx-map-del',
            attrs: { type: 'button', title: 'Delete key mapping', 'aria-label': 'Delete key mapping for ' + b.label, 'data-binding-id': b.id },
            on: { click() { removeKeyBinding(b.id); } },
          }, '×'));
          tr.appendChild(delTd);
        }
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      body.appendChild(table);
    }
    panel.appendChild(body);

    /* Footer */
    const foot = makeDomEl('div', { className: 'hx-map-panel-foot' });
    const leftGrp = makeDomEl('div', { className: 'hx-map-foot-grp' });
    if (isMidi) {
      leftGrp.appendChild(makeDomEl('span', null, 'Takeover:'));
      const tkSel = makeDomEl('select', {
        className: 'hx-map-takeover',
        attrs: { 'aria-label': 'Takeover Mode' },
        on: {
          change(e) {
            const val = (e && e.target && e.target.value) || tkSel.value;
            setTakeoverMode(val);
          },
        },
      });
      TAKEOVER_MODES.forEach((tm) => {
        const opt = makeDomEl('option', {
          value: tm,
          attrs: tm === takeoverMode ? { value: tm, selected: 'selected' } : { value: tm },
        }, TAKEOVER_LABELS[tm] || tm);
        if (tm === takeoverMode) opt.selected = true;
        tkSel.appendChild(opt);
      });
      tkSel.value = takeoverMode;
      leftGrp.appendChild(tkSel);
    }
    foot.appendChild(leftGrp);

    const rightGrp = makeDomEl('div', { className: 'hx-map-foot-grp' });
    rightGrp.appendChild(makeDomEl('button', {
      className: 'hx-map-btn hx-map-scene-up',
      attrs: { type: 'button', title: 'Map Scene Up navigation' },
      on: {
        click() {
          const tgt = { targetKind: 'sceneNav', trackId: null, param: 'up', label: 'Scene Up', min: 0, max: 1 };
          if (isMidi) armMidiLearn(tgt); else armKeyLearn(tgt);
        },
      },
    }, 'Scene ▲'));
    rightGrp.appendChild(makeDomEl('button', {
      className: 'hx-map-btn hx-map-scene-down',
      attrs: { type: 'button', title: 'Map Scene Down navigation' },
      on: {
        click() {
          const tgt = { targetKind: 'sceneNav', trackId: null, param: 'down', label: 'Scene Down', min: 0, max: 1 };
          if (isMidi) armMidiLearn(tgt); else armKeyLearn(tgt);
        },
      },
    }, 'Scene ▼'));
    if (isMidi) {
      rightGrp.appendChild(makeDomEl('button', {
        className: 'hx-map-btn hx-map-push3',
        attrs: { type: 'button', title: 'Load Ableton Push 3 preset: 8 top encoders → DJ Mode knobs, Scene buttons & top 2 pad rows → Scenes 1–16, Play/Rec/Stop All' },
        on: {
          click() {
            applyPush3Preset();
          },
        },
      }, 'Push 3 Preset'));
    }
    rightGrp.appendChild(makeDomEl('button', {
      className: 'hx-map-btn hx-map-clear',
      attrs: { type: 'button' },
      on: {
        click() {
          if (isMidi) clearMidiBindings();
          else clearKeyBindings();
        },
      },
    }, 'Clear All'));
    rightGrp.appendChild(makeDomEl('button', {
      className: 'hx-map-btn primary hx-map-done',
      attrs: { type: 'button' },
      on: {
        click() {
          if (isMidi) setMidiMapMode(false);
          else setKeyMapMode(false);
        },
      },
    }, isMidi ? 'Done (⌘M)' : 'Done (⌥⌘K)'));
    foot.appendChild(rightGrp);
    panel.appendChild(foot);

    if (typeof document.body.appendChild === 'function') {
      document.body.appendChild(panel);
    }
    return panel;
  }

  /* ── Global MIDI Map Mode (⌘M) ── */
  function clearPendingMidiTarget(opts) {
    if (pendingMidiEl && pendingMidiEl.classList) {
      pendingMidiEl.classList.remove('midi-learn-armed');
    }
    const wasEngineLearning = engineLearnActive;
    stopEngineLearnPoll();
    if (wasEngineLearning && !(opts && opts.skipEngineCancel) && mcpHasTool('midi_map_learn_cancel')) {
      HX.mcp.call('midi_map_learn_cancel', {}, { quiet: true }).catch(() => {});
    }
    pendingMidiTarget = null;
    pendingMidiEl = null;
  }

  function updateModeBanner(kind, on, text) {
    if (typeof document === 'undefined' || !document || !document.body) return;
    const id = kind === 'midi' ? 'midiMapBanner' : 'keyMapBanner';
    const existing = typeof document.getElementById === 'function' ? document.getElementById(id) : null;
    if (!on) {
      if (existing && typeof existing.remove === 'function') existing.remove();
      return;
    }
    if (existing) {
      existing.textContent = text;
      return;
    }
    if (typeof document.createElement !== 'function') return;
    const el = document.createElement('div');
    el.id = id;
    el.className = kind === 'midi' ? 'midi-map-banner' : 'key-map-banner';
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    el.textContent = text;
    if (typeof document.body.appendChild === 'function') {
      document.body.appendChild(el);
    }
  }

  function setMidiMapMode(on) {
    const next = !!on;
    if (next && keyMapMode) setKeyMapMode(false);
    midiMapMode = next;
    if (!midiMapMode) clearPendingMidiTarget();

    const st = getS();
    if (st && st.ui) st.ui.midiMap = midiMapMode;

    if (typeof document !== 'undefined' && document) {
      if (document.body && document.body.classList) {
        document.body.classList.toggle('midi-map-mode', midiMapMode);
      }
      if (typeof document.getElementById === 'function') {
        const btn = document.getElementById('btnMidiMap');
        if (btn && btn.classList) {
          btn.classList.toggle('on', midiMapMode);
          btn.setAttribute('aria-pressed', String(midiMapMode));
        }
      }
    }

    const onMsg = 'MIDI Map Mode ON — click any fader, knob, mute, solo, or transport button, then twist a MIDI knob';
    const offMsg = 'MIDI Map Mode OFF';
    updateModeBanner('midi', midiMapMode, onMsg);
    if (midiMapMode) {
      renderMappingPanel('midi');
      if (engineMidiMapAvailable()) syncEngineMidiMappings().catch(() => {});
    } else if (!keyMapMode) {
      removeMappingPanel();
    }
    syncMappedBadges();
    toast(midiMapMode ? onMsg : offMsg, midiMapMode ? 3600 : 1600);
    info(midiMapMode ? onMsg : offMsg);
    emit('midi-map-mode', midiMapMode);
    return midiMapMode;
  }

  function armMidiLearn(target) {
    if (!target || typeof target !== 'object') return null;
    clearPendingMidiTarget();
    pendingMidiTarget = {
      targetKind: String(target.targetKind || 'track'),
      trackId: target.trackId != null ? String(target.trackId) : null,
      param: String(target.param || ''),
      key: target.key !== undefined ? target.key : undefined,
      label: String(target.label || target.param || 'Control'),
      min: typeof target.min === 'number' && isFinite(target.min) ? target.min : 0,
      max: typeof target.max === 'number' && isFinite(target.max) ? target.max : 1,
      mode: VALID_MAPPING_MODES.has(target.mode) ? target.mode : undefined,
      rangeMin: typeof target.rangeMin === 'number' && isFinite(target.rangeMin) ? clamp(target.rangeMin, 0, 1) : 0,
      rangeMax: typeof target.rangeMax === 'number' && isFinite(target.rangeMax) ? clamp(target.rangeMax, 0, 1) : 1,
      sensitivity: typeof target.sensitivity === 'number' && isFinite(target.sensitivity)
        ? clamp(target.sensitivity, MIN_SENSITIVITY, MAX_SENSITIVITY)
        : 1,
    };
    if (target.el && target.el.classList) {
      pendingMidiEl = target.el;
      pendingMidiEl.classList.add('midi-learn-armed');
    }
    if (engineMidiMapAvailable()) {
      const engTarget = engineTargetFromUiTarget(pendingMidiTarget);
      if (engTarget) {
        const expectedLabel = pendingMidiTarget.label;
        HX.mcp.call('midi_map_learn_start', { target: engTarget, timeout_ms: 30000 })
          .then(() => { startEngineLearnPoll(expectedLabel); })
          .catch(() => {});
      }
    }
    if (midiMapMode) renderMappingPanel('midi');
    info('MIDI Learn armed: ' + pendingMidiTarget.label + ' — move a MIDI knob, fader, or pad');
    emit('midi-learn-armed', Object.assign({}, pendingMidiTarget));
    return Object.assign({}, pendingMidiTarget);
  }

  /* Multi-Target Macro Mapping: only replace duplicate (type, ch, num, targetSignature) */
  function upsertMidiBinding(normalized) {
    const sig = targetSignature(normalized);
    midiBindings = midiBindings.filter((b) => !(
      b.type === normalized.type &&
      b.ch === normalized.ch &&
      b.num === normalized.num &&
      targetSignature(b) === sig
    ));
    midiBindings.push(normalized);
    takeoverState.delete(normalized.id);
    ccButtonPressed.delete(normalized.id);
    saveMidiBindings();
    if (midiMapMode) {
      renderMappingPanel('midi');
      syncMappedBadges();
    }
    emit('midi-bindings', listMidiBindings());
    return Object.assign({}, normalized);
  }

  function bindMidiTarget(target, type, ch, num) {
    const normalized = normalizeMidiBinding({
      id: genId('mb'),
      type,
      ch,
      num,
      targetKind: target.targetKind,
      trackId: target.trackId,
      param: target.param,
      key: target.key,
      label: target.label,
      min: target.min,
      max: target.max,
      mode: target.mode,
      rangeMin: target.rangeMin,
      rangeMax: target.rangeMax,
      sensitivity: target.sensitivity,
      velThreshold: target.velThreshold,
    });
    const out = upsertMidiBinding(normalized);
    if (target.el && target.el.classList) target.el.classList.add('midi-mapped');
    return out;
  }

  function addMidiBinding(raw) {
    const b = normalizeMidiBinding(raw);
    if (!b) return null;
    return upsertMidiBinding(b);
  }

  function updateMidiBinding(id, patch) {
    const idx = midiBindings.findIndex((b) => b.id === id);
    if (idx < 0) return null;
    const cur = midiBindings[idx];
    const p = patch && typeof patch === 'object' ? patch : {};
    const merged = normalizeMidiBinding(Object.assign({}, cur, p, { id: cur.id }));
    if (!merged) return null;
    midiBindings[idx] = merged;
    takeoverState.delete(cur.id);
    ccButtonPressed.delete(cur.id);
    if (cur.engineId && mcpHasTool('midi_map_set')) {
      HX.mcp.call('midi_map_set', {
        id: cur.engineId,
        min: merged.rangeMin,
        max: merged.rangeMax,
        mode: merged.mode,
      }, { quiet: true }).catch(() => {});
    }
    saveMidiBindings();
    if (midiMapMode) {
      renderMappingPanel('midi');
      syncMappedBadges();
    }
    emit('midi-bindings', listMidiBindings());
    return Object.assign({}, merged);
  }

  function invertRange(id) {
    const b = midiBindings.find((x) => x.id === id);
    if (!b) return null;
    return updateMidiBinding(id, { rangeMin: b.rangeMax, rangeMax: b.rangeMin });
  }

  function listMidiBindings() {
    return midiBindings.map((b) => Object.assign({}, b));
  }

  function removeMidiBinding(id) {
    const found = midiBindings.find((b) => b.id === id);
    const before = midiBindings.length;
    midiBindings = midiBindings.filter((b) => b.id !== id);
    takeoverState.delete(id);
    ccButtonPressed.delete(id);
    if (found && found.engineId && mcpHasTool('midi_map_remove')) {
      HX.mcp.call('midi_map_remove', { id: found.engineId }, { quiet: true }).catch(() => {});
    }
    if (midiBindings.length !== before) {
      saveMidiBindings();
      if (midiMapMode) {
        renderMappingPanel('midi');
        syncMappedBadges();
      }
      emit('midi-bindings', listMidiBindings());
      return true;
    }
    return false;
  }

  function clearMidiBindings() {
    midiBindings = [];
    takeoverState.clear();
    cc14State.clear();
    ccButtonPressed.clear();
    if (mcpHasTool('midi_map_clear')) {
      HX.mcp.call('midi_map_clear', { confirm: true }, { quiet: true }).catch(() => {});
    }
    saveMidiBindings();
    if (midiMapMode) {
      renderMappingPanel('midi');
      syncMappedBadges();
    }
    emit('midi-bindings', []);
  }

  /* ── Global Key Map Mode (⌥⌘K) ── */
  function clearPendingKeyTarget() {
    if (pendingKeyEl && pendingKeyEl.classList) {
      pendingKeyEl.classList.remove('key-learn-armed');
    }
    pendingKeyTarget = null;
    pendingKeyEl = null;
  }

  function setKeyMapMode(on) {
    const next = !!on;
    if (next && midiMapMode) setMidiMapMode(false);
    keyMapMode = next;
    if (!keyMapMode) clearPendingKeyTarget();

    const st = getS();
    if (st && st.ui) st.ui.keyMap = keyMapMode;

    if (typeof document !== 'undefined' && document) {
      if (document.body && document.body.classList) {
        document.body.classList.toggle('key-map-mode', keyMapMode);
      }
      if (typeof document.getElementById === 'function') {
        const btn = document.getElementById('btnKeyMap');
        if (btn && btn.classList) {
          btn.classList.toggle('on', keyMapMode);
          btn.setAttribute('aria-pressed', String(keyMapMode));
        }
      }
    }

    const onMsg = 'Key Map Mode ON — click any button or track control, then press a key';
    const offMsg = 'Key Map Mode OFF';
    updateModeBanner('key', keyMapMode, onMsg);
    if (keyMapMode) renderMappingPanel('key');
    else if (!midiMapMode) removeMappingPanel();
    syncMappedBadges();
    toast(keyMapMode ? onMsg : offMsg, keyMapMode ? 3200 : 1600);
    info(keyMapMode ? onMsg : offMsg);
    emit('key-map-mode', keyMapMode);
    return keyMapMode;
  }

  function armKeyLearn(target) {
    if (!target || typeof target !== 'object') return null;
    clearPendingKeyTarget();
    pendingKeyTarget = {
      targetKind: String(target.targetKind || 'transport'),
      trackId: target.trackId != null ? String(target.trackId) : null,
      param: String(target.param || ''),
      paramKey: target.paramKey !== undefined ? target.paramKey : target.key,
      label: String(target.label || target.param || 'Control'),
    };
    if (target.el && target.el.classList) {
      pendingKeyEl = target.el;
      pendingKeyEl.classList.add('key-learn-armed');
    }
    if (keyMapMode) renderMappingPanel('key');
    info('Key Learn armed: ' + pendingKeyTarget.label + ' — press any key');
    emit('key-learn-armed', Object.assign({}, pendingKeyTarget));
    return Object.assign({}, pendingKeyTarget);
  }

  function addKeyBinding(raw) {
    const b = normalizeKeyBinding(raw);
    if (!b) return null;
    keyBindings = keyBindings.filter((x) => x.key !== b.key);
    keyBindings.push(b);
    saveKeyBindings();
    if (keyMapMode) {
      renderMappingPanel('key');
      syncMappedBadges();
    }
    emit('key-bindings', listKeyBindings());
    return Object.assign({}, b);
  }

  function listKeyBindings() {
    return keyBindings.map((b) => Object.assign({}, b));
  }

  function removeKeyBinding(id) {
    const before = keyBindings.length;
    keyBindings = keyBindings.filter((b) => b.id !== id);
    if (keyBindings.length !== before) {
      saveKeyBindings();
      if (keyMapMode) {
        renderMappingPanel('key');
        syncMappedBadges();
      }
      emit('key-bindings', listKeyBindings());
      return true;
    }
    return false;
  }

  function clearKeyBindings() {
    keyBindings = [];
    saveKeyBindings();
    if (keyMapMode) {
      renderMappingPanel('key');
      syncMappedBadges();
    }
    emit('key-bindings', []);
  }

  function dispatchKeyBinding(b) {
    if (!b) return false;
    if (b.targetKind === 'clip') {
      const slotIdx = b.paramKey != null ? Number(b.paramKey) : Number(b.param);
      if (!isFinite(slotIdx)) return false;
      if (HX.launch && typeof HX.launch.triggerSlotDown === 'function') {
        HX.launch.triggerSlotDown(b.trackId, slotIdx, { source: 'key:' + b.key });
      } else if (typeof HX.launch === 'function') {
        HX.launch(b.trackId, slotIdx);
      }
      return true;
    }
    if (b.targetKind === 'locator') {
      const locKey = b.paramKey != null ? b.paramKey : b.param;
      const st = getS();
      const locs = (st && st.session && Array.isArray(st.session.locators)) ? st.session.locators : [];
      const found = locs.find((l, i) => String(l.id) === String(locKey) || String(i) === String(locKey)) || null;
      if (HX.locators && typeof HX.locators.jump === 'function') {
        HX.locators.jump(found ? found.id : locKey);
      } else if (found && typeof HX.locate === 'function') {
        HX.locate(found.beat);
      }
      return true;
    }
    if (b.targetKind === 'devOn') {
      const devIdx = b.paramKey != null ? Number(b.paramKey) : Number(b.param || 0);
      const t = findTrack(b.trackId);
      const d = t && Array.isArray(t.devices) ? t.devices[devIdx] : null;
      const next = !(d ? !!d.on : true);
      if (typeof HX.edit === 'function') {
        HX.edit({ trackId: b.trackId, param: 'devOn', key: devIdx }, next, (next ? 'Enable ' : 'Bypass ') + (d ? d.name : 'Device'));
      }
      return true;
    }
    if (b.targetKind === 'macro') {
      const devIdx = Array.isArray(b.paramKey) ? Number(b.paramKey[0]) : 0;
      const mIdx = Array.isArray(b.paramKey) ? Number(b.paramKey[1]) : Number(b.paramKey || 0);
      const cur = readTargetNorm({ targetKind: 'macro', trackId: b.trackId, key: [devIdx, mIdx] });
      writeContinuousNorm({ targetKind: 'macro', trackId: b.trackId, key: [devIdx, mIdx], min: 0, max: 1 }, cur >= 0.5 ? 0 : 1);
      return true;
    }
    if (b.targetKind === 'track' && b.param === 'crossfadeAssign') {
      const t = findTrack(b.trackId);
      const cur = t ? (t.crossfadeAssign || null) : null;
      const side = b.paramKey;
      const next = (side === 'A' || side === 'B') ? (cur === side ? null : side) : (cur === null ? 'A' : (cur === 'A' ? 'B' : null));
      if (typeof HX.edit === 'function') {
        HX.edit({ trackId: b.trackId, param: 'crossfadeAssign' }, next, (t ? t.name : b.trackId) + ' Crossfade ' + (next || 'Off'));
      }
      return true;
    }
    if (b.targetKind === 'transport' && b.param === 'tempo') {
      if (HX.tempo && typeof HX.tempo.tap === 'function') HX.tempo.tap();
      return true;
    }
    if (b.targetKind === 'transport') {
      dispatchTransportAction(b.param);
      return true;
    }
    if (b.targetKind === 'track' && b.param === 'stopClip') {
      if (typeof HX.stopTrackClip === 'function') HX.stopTrackClip(b.trackId);
      return true;
    }
    if (b.targetKind === 'track' && b.param === 'crossfadeAssign') {
      if (!isPress) return { applied: false };
      const t = findTrack(b.trackId);
      const cur = t ? (t.crossfadeAssign || null) : null;
      let next = null;
      if (b.key === 'A' || b.key === 'B') {
        next = cur === b.key ? null : b.key;
      } else {
        next = cur === null ? 'A' : (cur === 'A' ? 'B' : null);
      }
      if (typeof HX.edit === 'function') {
        HX.edit({ trackId: b.trackId, param: 'crossfadeAssign' }, next, (t ? t.name : b.trackId) + ' Crossfade ' + (next || 'Off'));
      }
      return { applied: true, value: next };
    }

    if (b.targetKind === 'devOn') {
      if (isToggleMode && !isPress) return { applied: false };
      const devIdx = b.key != null ? Number(b.key) : Number(b.paramKey || 0);
      const t = findTrack(b.trackId);
      const d = t && Array.isArray(t.devices) ? t.devices[devIdx] : null;
      const cur = d ? !!d.on : true;
      const next = isToggleMode ? !cur : !!isPress;
      if (typeof HX.edit === 'function') {
        HX.edit({ trackId: b.trackId, param: 'devOn', key: devIdx }, next, (next ? 'Enable ' : 'Bypass ') + (d ? d.name : 'Device'));
      }
      return { applied: true, value: next };
    }

    if (b.targetKind === 'locator') {
      if (!isPress) return { applied: false };
      const locKey = b.key != null ? b.key : b.paramKey;
      const st = getS();
      const locs = (st && st.session && Array.isArray(st.session.locators)) ? st.session.locators : [];
      const found = locs.find((l, i) => String(l.id) === String(locKey) || String(i) === String(locKey)) || null;
      if (HX.locators && typeof HX.locators.jump === 'function') {
        HX.locators.jump(found ? found.id : locKey);
      } else if (found && typeof HX.locate === 'function') {
        HX.locate(found.beat);
      }
      return { applied: true, locator: found ? found.id : locKey };
    }

    if (b.targetKind === 'track' && (b.param === 'mute' || b.param === 'solo' || b.param === 'arm')) {
      const t = findTrack(b.trackId);
      const cur = t ? !!t[b.param] : false;
      const next = !cur;
      if (typeof HX.edit === 'function') {
        const verb = b.param === 'mute' ? (next ? 'Mute ' : 'Unmute ')
          : b.param === 'solo' ? (next ? 'Solo ' : 'Unsolo ')
            : (next ? 'Arm ' : 'Disarm ');
        HX.edit({ trackId: b.trackId, param: b.param }, next, verb + (t && t.name ? t.name : b.trackId));
      }
      return true;
    }
    if (b.targetKind === 'scene') {
      const idx = b.paramKey != null ? Number(b.paramKey) : Number(b.param);
      if (typeof HX.launchScene === 'function' && isFinite(idx)) HX.launchScene(idx);
      else if (HX.launch && typeof HX.launch.onSceneLaunched === 'function' && isFinite(idx)) HX.launch.onSceneLaunched(idx);
      return true;
    }
    if (b.targetKind === 'sceneNav') {
      dispatchSceneNav(b.param);
      return true;
    }
    if (b.targetKind === 'action' && b.param === 'lowLatency') {
      dispatchLowLatencyToggle();
      return true;
    }
    if (b.targetKind === 'element') {
      if (typeof document !== 'undefined' && document && typeof document.querySelector === 'function') {
        const el = document.querySelector(b.param);
        if (el && typeof el.click === 'function') el.click();
      }
      return true;
    }
    return false;
  }

  /* ── Global DOM Capture Handlers ── */
  function handleDocumentClick(e) {
    if (!midiMapMode && !keyMapMode) return false;
    if (!e || !e.target) return false;
    const target = resolveTargetElement(e.target);
    if (!target) return false;
    if (typeof e.preventDefault === 'function') e.preventDefault();
    if (typeof e.stopPropagation === 'function') e.stopPropagation();
    if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();

    if (midiMapMode) {
      armMidiLearn(target);
      return true;
    }
    if (keyMapMode) {
      armKeyLearn(target);
      return true;
    }
    return false;
  }

  function handleKeyDown(e) {
    if (!e) return false;
    const rawKey = e.key;
    const norm = normalizeKeyName(rawKey);

    /* Escape cancels pending learn or exits map mode */
    if (norm === 'escape') {
      if (midiMapMode) {
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
        if (pendingMidiTarget) { clearPendingMidiTarget(); renderMappingPanel('midi'); }
        else setMidiMapMode(false);
        return true;
      }
      if (keyMapMode) {
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
        if (pendingKeyTarget) { clearPendingKeyTarget(); renderMappingPanel('key'); }
        else setKeyMapMode(false);
        return true;
      }
      return false;
    }

    /* Never intercept modifier combos or typing inside inputs */
    if (e.metaKey || e.ctrlKey || e.altKey) return false;
    if (isUiBlockedForKeys(e.target)) return false;
    if (!norm || MODIFIER_KEYS.has(norm)) return false;

    /* Key Map Mode learning */
    if (keyMapMode && pendingKeyTarget) {
      if (typeof e.preventDefault === 'function') e.preventDefault();
      if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
      const created = addKeyBinding({
        key: norm,
        targetKind: pendingKeyTarget.targetKind,
        trackId: pendingKeyTarget.trackId,
        param: pendingKeyTarget.param,
        paramKey: pendingKeyTarget.paramKey,
        label: pendingKeyTarget.label,
      });
      if (pendingKeyEl && pendingKeyEl.classList) pendingKeyEl.classList.add('key-mapped');
      clearPendingKeyTarget();
      renderMappingPanel('key');
      syncMappedBadges();
      if (created) {
        toast('Mapped Key "' + created.key.toUpperCase() + '" → ' + created.label, 2200);
        info('Mapped Key "' + created.key.toUpperCase() + '" → ' + created.label);
        emit('key-learned', created);
      }
      return true;
    }

    if (keyMapMode || midiMapMode) return false;
    if (e.repeat) return false;

    /* Dispatch mapped keystroke */
    const binding = keyBindings.find((b) => b.key === norm);
    if (!binding) return false;
    if (typeof e.preventDefault === 'function') e.preventDefault();
    if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
    dispatchKeyBinding(binding);
    return true;
  }

  function handleKeyUp(e) {
    if (!e || keyMapMode || midiMapMode) return false;
    const norm = normalizeKeyName(e.key);
    if (!norm) return false;
    const binding = keyBindings.find((b) => b.key === norm);
    if (!binding || binding.targetKind !== 'clip') return false;
    const slotIdx = binding.paramKey != null ? Number(binding.paramKey) : Number(binding.param);
    if (isFinite(slotIdx) && HX.launch && typeof HX.launch.triggerSlotUp === 'function') {
      HX.launch.triggerSlotUp(binding.trackId, slotIdx, { source: 'key:' + binding.key });
      return true;
    }
    return false;
  }

  if (typeof document !== 'undefined' && document && typeof document.addEventListener === 'function') {
    document.addEventListener('click', handleDocumentClick, true);
    document.addEventListener('keydown', handleKeyDown, true);
    document.addEventListener('keyup', handleKeyUp, true);
  }
  if (typeof HX.on === 'function') {
    HX.on('cues-structure', () => { if (midiMapMode || keyMapMode) syncMappedBadges(); });
    HX.on('view', () => { if (midiMapMode || keyMapMode) syncMappedBadges(); });
  }

  /* ── Ableton Push 3 Preset (Scenes 1–16 + DJ Mode Knobs + Transport) ──
     Push 3 (like Push 2) sends these only in its User mode (the User button), on MIDI channel 1 (ch 0 here: the
     channel is status & 0x0f). The 8 track encoders are CC 71–78, Master 79, Tempo 14, Swing 15, all relative two's
     complement; the right-hand scene buttons are CC 43 (top) down to CC 36; the 8×8 pads are notes 36–99 with the top
     row 92–99; Play 85, Record 86, Stop Clip 29. Loading it again replaces only its own mappings (label "Push 3 …");
     mappings of your own on the same controls are kept and counted in the message. */
  const PUSH3_PRESET = [
    /* 8 Top Encoders (CC 71–78, relative 2's complement) → DJ Mode performance knobs */
    { type: 'cc', ch: 0, num: 71, targetKind: 'dj', param: 'filter_pos', label: 'Push 3 Enc 1 · DJ Filter Sweep', min: -1, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    { type: 'cc', ch: 0, num: 72, targetKind: 'dj', param: 'filter_res', label: 'Push 3 Enc 2 · DJ Filter Res', min: 0, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    { type: 'cc', ch: 0, num: 73, targetKind: 'dj', param: 'washout',    label: 'Push 3 Enc 3 · DJ Washout',    min: 0, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    { type: 'cc', ch: 0, num: 74, targetKind: 'dj', param: 'reverb_mix', label: 'Push 3 Enc 4 · DJ Reverb Mix', min: 0, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    { type: 'cc', ch: 0, num: 75, targetKind: 'dj', param: 'delay_mix',  label: 'Push 3 Enc 5 · DJ Delay Mix',  min: 0, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    { type: 'cc', ch: 0, num: 76, targetKind: 'dj', param: 'pump_depth', label: 'Push 3 Enc 6 · DJ Pump Depth', min: 0, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    { type: 'cc', ch: 0, num: 77, targetKind: 'dj', param: 'saturation', label: 'Push 3 Enc 7 · DJ Saturation', min: 0, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    { type: 'cc', ch: 0, num: 78, targetKind: 'dj', param: 'trance',     label: 'Push 3 Enc 8 · DJ Trance FX',  min: 0, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    /* Master, Tempo & Swing Encoders → DJ Dry/Wet, Warmth, Gate Depth */
    { type: 'cc', ch: 0, num: 79, targetKind: 'dj', param: 'mix',        label: 'Push 3 Master · DJ Dry/Wet',   min: 0, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    { type: 'cc', ch: 0, num: 14, targetKind: 'dj', param: 'warmth',     label: 'Push 3 Tempo · DJ Warmth',     min: 0, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    { type: 'cc', ch: 0, num: 15, targetKind: 'dj', param: 'gate_depth', label: 'Push 3 Swing · DJ Gate Depth', min: 0, max: 1, mode: 'rel_twos', sensitivity: 1.0 },
    /* Right-side Scene Launch buttons (CC 43 down to CC 36) → Scenes 1–8 */
    { type: 'cc', ch: 0, num: 43, targetKind: 'scene', param: '0', key: 0, label: 'Push 3 Scene 1 (1/4)',  mode: 'toggle' },
    { type: 'cc', ch: 0, num: 42, targetKind: 'scene', param: '1', key: 1, label: 'Push 3 Scene 2 (1/4T)', mode: 'toggle' },
    { type: 'cc', ch: 0, num: 41, targetKind: 'scene', param: '2', key: 2, label: 'Push 3 Scene 3 (1/8)',  mode: 'toggle' },
    { type: 'cc', ch: 0, num: 40, targetKind: 'scene', param: '3', key: 3, label: 'Push 3 Scene 4 (1/8T)', mode: 'toggle' },
    { type: 'cc', ch: 0, num: 39, targetKind: 'scene', param: '4', key: 4, label: 'Push 3 Scene 5 (1/16)', mode: 'toggle' },
    { type: 'cc', ch: 0, num: 38, targetKind: 'scene', param: '5', key: 5, label: 'Push 3 Scene 6 (1/16T)',mode: 'toggle' },
    { type: 'cc', ch: 0, num: 37, targetKind: 'scene', param: '6', key: 6, label: 'Push 3 Scene 7 (1/32)', mode: 'toggle' },
    { type: 'cc', ch: 0, num: 36, targetKind: 'scene', param: '7', key: 7, label: 'Push 3 Scene 8 (1/32T)',mode: 'toggle' },
    /* Top 2 rows of 8×8 Pads (Notes 92–99 & 84–91) → Scenes 1–16 */
    ...Array.from({ length: 8 }, (_, i) => ({ type: 'note', ch: 0, num: 92 + i, targetKind: 'scene', param: String(i), key: i, label: 'Push 3 Pad Row 1 · Scene ' + (i + 1), mode: 'toggle' })),
    ...Array.from({ length: 8 }, (_, i) => ({ type: 'note', ch: 0, num: 84 + i, targetKind: 'scene', param: String(8 + i), key: 8 + i, label: 'Push 3 Pad Row 2 · Scene ' + (9 + i), mode: 'toggle' })),
    /* Transport buttons: Play (CC 85), Record (CC 86), Stop Clip (CC 29) */
    { type: 'cc', ch: 0, num: 85, targetKind: 'transport', param: 'play',    label: 'Push 3 Play',     mode: 'toggle' },
    { type: 'cc', ch: 0, num: 86, targetKind: 'transport', param: 'rec',     label: 'Push 3 Record',   mode: 'toggle' },
    { type: 'cc', ch: 0, num: 29, targetKind: 'transport', param: 'stopAll', label: 'Push 3 Stop All', mode: 'toggle' },
  ];

  function applyPush3Preset(opts) {
    const replace = !opts || opts.replace !== false;
    if (replace) {
      midiBindings = midiBindings.filter((b) => !String((b && b.label) || '').startsWith('Push 3 '));
    }
    const claimed = new Set(PUSH3_PRESET.map((p) => p.type + ':' + p.ch + ':' + p.num));
    const shared = midiBindings.filter((b) => claimed.has(b.type + ':' + b.ch + ':' + b.num)
      && !String((b && b.label) || '').startsWith('Push 3 ')).length;
    PUSH3_PRESET.forEach((spec) => {
      addMidiBinding(Object.assign({}, spec));
    });
    saveMidiBindings();
    if (midiMapMode) renderMappingPanel('midi');
    syncMappedBadges();
    toast('Loaded Ableton Push 3 preset (Scenes 1–16 + DJ Mode knobs + Transport): put Push 3 in User mode'
      + (shared ? '. ' + shared + ' of your own mapping' + (shared === 1 ? '' : 's') + ' share these controls and still work' : ''), 4600);
    info('Push 3 preset active: Encoders 1–8 → DJ knobs, Scene buttons & top 2 pad rows → Scenes 1–16, Play/Rec/Stop All');
    return midiBindings.slice();
  }

  /* ── Public API ── */
  HX.midiMap = {
    CONTROL_SURFACES,
    TAKEOVER_MODES,
    MAPPING_MODES,
    SURFACE_SLOT_COUNT,
    PUSH3_PRESET,
    applyPush3Preset,
    STORAGE_KEYS: {
      ports: STORAGE_PORTS,
      surfaces: STORAGE_SURFACES,
      takeover: STORAGE_TAKEOVER,
      bindings: STORAGE_MIDI_BINDINGS,
    },
    init,
    getPorts,
    setPortFlag,
    getSurfaces,
    setSurface,
    setSurfaceSlot: setSurface,
    getTakeoverMode,
    setTakeoverMode,
    getDefaultMode,
    setDefaultMode,
    decodeRelativeDelta,
    detectEncoderMode,
    applyRange,
    setMapMode: setMidiMapMode,
    isMapMode: () => midiMapMode,
    toggleMapMode: () => setMidiMapMode(!midiMapMode),
    armLearn: armMidiLearn,
    cancelLearn: clearPendingMidiTarget,
    getPendingTarget: () => (pendingMidiTarget ? Object.assign({}, pendingMidiTarget) : null),
    listBindings: listMidiBindings,
    addBinding: addMidiBinding,
    updateBinding: updateMidiBinding,
    invertRange,
    removeBinding: removeMidiBinding,
    clearBindings: clearMidiBindings,
    renderMappingPanel,
    syncMappedBadges,
    handleMidiMessage,
    handleDocumentClick,
    resolveTargetElement,
    MAPPABLE_SELECTORS,
    engineMidiMapAvailable,
    syncEngineMappings: syncEngineMidiMappings,
    _engineTargetFromUiTarget: engineTargetFromUiTarget,
    _reloadFromStorage: reloadFromStorage,
    _setNowFn(fn) { nowFn = typeof fn === 'function' ? fn : () => Date.now(); },
    _resetTakeoverState() { takeoverState.clear(); cc14State.clear(); ccButtonPressed.clear(); },
  };

  HX.keyMap = {
    STORAGE_KEY: STORAGE_KEY_BINDINGS,
    setMode: setKeyMapMode,
    isMode: () => keyMapMode,
    toggleMode: () => setKeyMapMode(!keyMapMode),
    armLearn: armKeyLearn,
    cancelLearn: clearPendingKeyTarget,
    getPendingTarget: () => (pendingKeyTarget ? Object.assign({}, pendingKeyTarget) : null),
    listBindings: listKeyBindings,
    addBinding: addKeyBinding,
    removeBinding: removeKeyBinding,
    clearBindings: clearKeyBindings,
    renderMappingPanel: () => renderMappingPanel('key'),
    syncMappedBadges,
    handleKeyDown,
    handleKeyUp,
    handleDocumentClick,
    dispatchBinding: dispatchKeyBinding,
    _reloadFromStorage: reloadFromStorage,
  };
})();
