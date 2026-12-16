/* HypnoMix Studio · Live Ableton Push 3 Controller Bridge & 960x160 LCD Mirror (window.HX.push3)
 *
 * Provides:
 *   - Interactive docked Live 960x160 Push 3 LCD Mirror (preview & control pedalboard stompbox
 *     cards in the browser even without hardware attached, and stream directly to real Push 3 USB!)
 *   - 8 Touch-Sensitive Virtual Encoders aligned 1:1 with the 960x160 LCD columns (hover/hold =
 *     capacitive touch highlight + expanded value readout; drag/wheel = live parameter edit)
 *   - Context-aware Auto-Mode switching across all 11 Push 3 modes:
 *       pedalboard | dj | morph | looper | modular | drummer | mpe | review | mixer | session | visualizer
 *   - Per-device Single / Board View / Close-Up full-editor view + on-screen 8-encoder Options menu
 *   - Full Ableton-Live-parity physical Push 3 button routing & external USB/TRS knob MIDI Learn
 *   - Intuitive Looper Tap / Double-Tap Stop (<=320ms) / Press-and-Hold Delete (>=650ms) synced to HX.looperAudio
 *   - Audio-reactive Rainbow Visualizer mode with 8-band spectrum & interactive pad ripples
 *   - Interactive 64-Pad RGB Matrix drawer & customizable Push 3 / External Controller mappings
 *   - Bidirectional sync with Python Push 3 USB Display & CoreMIDI bridge (/api/daw/push/*)
 * Strict CSP safe: DOM createElement / addEventListener only.
 */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});
  const LS_OPEN = 'hx.push3.open';
  const LS_MAPPINGS = 'hx.push3.mappings';
  const LS_AUTO_MODE = 'hx.push3.autoMode';

  const LOOPER_DOUBLE_TAP_MS = 320;
  const LOOPER_HOLD_DELETE_MS = 650;
  const PEDALBOARD_VIEWS = ['single', 'board', 'closeup'];
  const VIZ_STYLES = ['spectrum', 'spiral', 'plasma', 'vu', 'ripple'];
  const TOUCH_STRIP_OVERRIDES = [
    'auto', 'master_filter', 'crossfader', 'fx_morph_z', 'tape_speed',
    'mod_wheel', 'repeat_swing', 'pitch_bend', 'review_amount',
    'master_vol', 'scene_xfade', 'viz_hue',
  ];
  const LOOPER_INPUT_SOURCES = ['drums', 'synth', 'input_1', 'input_2', 'stereo_1_2', 'all'];
  const EXTERNAL_MODES = ['auto', 'learn', 'off'];

  const MODES = [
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

  const VIEW_TO_MODE = {
    arrange: 'pedalboard',
    review: 'review',
    record: 'looper',
    looper: 'looper',
    dj: 'dj',
    modular: 'modular',
    mixer: 'mixer',
    session: 'session',
    create: 'drummer',
    visualizer: 'visualizer',
  };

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

  function el(tag, attrs, ...kids) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k === 'className' || k === 'class') node.className = String(v);
        else if (k === 'text') node.textContent = String(v);
        else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
        else if (k === 'style' && typeof v === 'object') {
          for (const sk in v) {
            if (v[sk] == null) continue;
            if (sk.startsWith('--')) node.style.setProperty(sk, String(v[sk]));
            else node.style[sk] = String(v[sk]);
          }
        }
        else node.setAttribute(k, v === true ? '' : String(v));
      }
    }
    for (const k of kids.flat()) {
      if (k != null && k !== false) node.append(k.nodeType ? k : document.createTextNode(String(k)));
    }
    return node;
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

  function apiHeaders(isPost) {
    const h = {};
    if (isPost) h['Content-Type'] = 'application/json';
    if (window.HX_TOKEN && !/^__/.test(window.HX_TOKEN)) {
      h['X-Hypnomix'] = window.HX_TOKEN;
    }
    return h;
  }

  async function apiGet(path) {
    try {
      const r = await fetch(path, { credentials: 'same-origin', headers: apiHeaders(false) });
      if (!r.ok) return null;
      return await r.json();
    } catch (_) {
      return null;
    }
  }

  async function apiPost(path, body) {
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

  function readBool(key, fallback) {
    try {
      const v = localStorage.getItem(key);
      if (v === '1' || v === 'true') return true;
      if (v === '0' || v === 'false') return false;
    } catch (_) {}
    return fallback;
  }

  function writeBool(key, val) {
    try { localStorage.setItem(key, val ? '1' : '0'); } catch (_) {}
  }

  /* ── Local Mirror State ── */
  const initAuto = readBool(LS_AUTO_MODE, true);
  const st = {
    open: false,
    showPads: false,
    showMappings: false,
    mode: 'pedalboard',
    autoSwitch: initAuto,
    bank: 0,
    selectedDeviceIdx: 0,
    selectedModularMod: 'vco',
    streamToHardware: true,
    hardwareConnected: false,
    hardwareModel: 'Virtual 960×160 Mirror',
    measuredFps: 0,
    touchedEncoders: [false, false, false, false, false, false, false, false],
    activeDjFx: new Set(),
    looper: {
      selected_slot: 0,
      slot_offset: 0,
      slot_count: 8,
      fx_mode: 'none',
      master_fx: { filter: 0, reverb: 0, delay: 0, pump: 0, trance: 0, drive: 0, crush: 0, width: 0 },
      master_fx_bypass: false,
      default_bars: 4,
      quantize: '1 Bar',
      tempo: 120,
      input_source: 'synth',
      cycle_order: 'rec_play_overdub',
      slots: Array.from({ length: 8 }, (_, i) => ({
        slot: i, name: 'LOOP ' + (i + 1), state: 'empty', bars: 4, phase: 0, level: 0.85, layers: 0, has_audio: false, hold_progress: 0,
      })),
    },
    mpe: { scale_root: 'A', scale_name: 'Minor', octave: 3, pitch_bend: 0, slide: 0, pressure: 0, pitch_bend_range: 48 },
    pedalboard: {
      view: 'single',
      parallel_split: false,
      parallel_mix: 0.5,
      options_open: false,
      options_index: 0,
      preset_index: 0,
      dry_wet: 1.0,
      device_enabled: true,
      strip_mode: 'auto',
      ext_knobs: 'auto',
    },
    options: {
      view: 'single',
      device_enabled: true,
      preset_index: 0,
      parallel_split: false,
      dry_wet: 1.0,
      touch_strip_override: 'auto',
      looper_input: 'synth',
      external_mode: 'auto',
    },
    visualizer: {
      style: 'spectrum',
      styles: VIZ_STYLES.slice(),
      gain: 0.78,
      decay: 0.62,
      hue_shift: 0.0,
      saturation: 1.0,
      speed: 0.55,
      pad_bright: 1.0,
      mirror: false,
      bands: [0.45, 0.72, 0.88, 0.65, 0.76, 0.58, 0.42, 0.30],
      ripples: [],
    },
    morph: { x: 0.5, y: 0.25, z: 0.0, active: false, latch: false },
    touchStrip: { touched: false, value: 0.0, role: 'master_filter', label: 'FILTER', bipolar: true, override: 'auto' },
    review: {
      index: 0, amount: 75, ab_bypass: false,
      findings: [
        { id: 'f1', title: 'Vocal 3.2 kHz Presence Lift', track: 'Lead Vocal', category: 'EQ', detail: '+2.1 dB wide bell for clarity over synths', amount: 75, decision: 'pending' },
        { id: 'f2', title: 'Bass / Kick Sub Masking 62 Hz', track: 'Sub Bass', category: 'Dynamics', detail: 'Sidechain dip -3.4 dB @ 62 Hz on kick hits', amount: 80, decision: 'pending' },
        { id: 'f3', title: 'Master Glue Compression', track: 'Master', category: 'Master', detail: '1.8 dB GR gentle bus cohesion', amount: 60, decision: 'pending' },
      ],
    },
    drummer: {
      swing: 18, humanize: 24, groove_lock: 65, velocity: 108, kick_punch: 72, hat_groove: 58, kit_drive: 32,
      repeat_div: '1/16', active_step: 0, steps: [1, 0, 0, 0, 1, 0, 1, 0, 1, 0, 0, 1, 1, 0, 1, 0], last_hit: 'KICK', last_chord: 'i',
    },
    layout: 'pedalboard',
    looperSublayout: 'drums',
    djDetailIdx: -1,
    drumEditor: {
      active: false,
      pad_id: null,
      pad_label: '',
      page: 0,
      kit: 'modern_club',
      params: {},
    },
    synth: {
      category: 'bass',
      patch_id: 'sub_808_glide',
      patch_name: 'Sub 808 Glide',
      root: 'A',
      scale: 'minor',
      in_key: true,
      octave: 3,
      editor_open: false,
      editor_page: 0,
      scale_menu_open: false,
    },
    controllers: [],
    externalMidi: {
      mode: 'auto',
      enabled: true,
      learn_active: false,
      learn_target: 'encoder_0',
      lastEvent: null,
      mappings: {},
    },
    ledGrid: null,
    mappings: { encoders: {}, pads: {}, encoder_sensitivity: 1.0, auto_switch_modes: initAuto },
    eventSeq: 0,
    lastProcessedSeq: 0,
    phase: 0,
    lastFramePushMs: 0,
    lastStatePushMs: 0,
    lastBgRenderMs: 0,
    lastPollMs: 0,
    frameInFlight: false,
    framePending: false,
    frameSeq: 0,
    eventsInFlight: false,
    clientId: 'tab-' + Math.random().toString(36).slice(2, 10),
  };

  // Per-slot looper press/hold/double-tap gesture trackers (grows dynamically up to 32 tracks)
  function makeLooperGesture() {
    return {
      down: false,
      downTs: 0,
      lastTapTs: 0,
      lastHwTapTs: 0,
      lastBrowserActionTs: 0,
      holdTriggered: false,
      holdTimer: null,
      holdProgress: 0,
    };
  }
  const looperGestures = Array.from({ length: 8 }, makeLooperGesture);

  function ensureLooperGesture(slotIdx) {
    const idx = Math.max(0, Math.min(31, Math.round(Number(slotIdx) || 0)));
    while (looperGestures.length <= idx) looperGestures.push(makeLooperGesture());
    return looperGestures[idx];
  }

  function ensureLooperSlotCount(count) {
    const target = clamp(Math.round(Number(count) || 8), 8, 32);
    while (st.looper.slots.length < target) {
      const i = st.looper.slots.length;
      st.looper.slots.push({
        slot: i,
        name: 'LOOP ' + (i + 1),
        state: 'empty',
        bars: st.looper.default_bars || 4,
        phase: 0,
        level: 0.85,
        layers: 0,
        has_audio: false,
        hold_progress: 0,
        input_source: 'input_1',
        source: 'input_1',
        source_badge: 'IN 1',
      });
    }
    while (looperGestures.length < st.looper.slots.length) looperGestures.push(makeLooperGesture());
    st.looper.slot_count = st.looper.slots.length;
  }

  function maxLooperSlotIdx() {
    return Math.max(7, st.looper.slots.length - 1);
  }

  function visibleLooperSlot(col) {
    const off = Math.max(0, Number(st.looper.slot_offset || 0));
    return clamp(off + clamp(col, 0, 7), 0, maxLooperSlotIdx());
  }

  let vizStyleAccum = 0;
  let optionStepAccum = [0, 0, 0, 0, 0, 0, 0, 0];
  let lastLocalLooperActionMs = 0;
  let lastActiveDrumPad = null;
  let lastActiveSynthNote = null;
  let lastActiveSynthChannel = 1;
  let fftScratch = null;

  let dockEl = null;
  let canvasEl = null;
  let attachedCanvasEl = null;
  let offscreenCanvasEl = null;
  let badgeEl = null;
  let stripFillEl = null;
  let stripLblEl = null;
  let pbSubbarEl = null;
  let pbBtnGroupEl = null;
  let looperHintEl = null;
  let singleBtnEl = null;
  let boardBtnEl = null;
  let closeupBtnEl = null;
  let optionsBtnEl = null;
  let parBtnEl = null;
  let autoBtnEl = null;
  let modeBtns = {};
  let encEls = [];
  let padsHostEl = null;
  let padEls = null;
  let mappingsHostEl = null;
  let extControllersListEl = null;
  let extTargetSelectEl = null;
  let extLearnBtnEl = null;
  let extCcBadgeEl = null;
  let rafId = null;
  let pollTimer = null;
  let eventsTimer = null;

  /* ── Helpers: Active Track, Visualizer Bands, Ripples, Options, Looper Sync ── */
  function getActiveTrack() {
    const S = HX.S;
    if (!S || !S.session) return null;
    if (HX.track && S.ui && S.ui.trackId) {
      const t = HX.track(S.ui.trackId);
      if (t) return t;
    }
    return (S.session.tracks && S.session.tracks[0]) || S.session.master || null;
  }

  function navigateTrack(dir) {
    const list = typeof HX.allTracks === 'function' ? HX.allTracks() : [];
    if (!list.length || typeof HX.select !== 'function') return;
    const cur = getActiveTrack();
    const curIdx = cur ? list.findIndex((t) => t.id === cur.id) : 0;
    const base = curIdx >= 0 ? curIdx : 0;
    const nextIdx = clamp(base + (dir < 0 ? -1 : 1), 0, list.length - 1);
    if (list[nextIdx]) {
      HX.select(list[nextIdx].id);
      renderNow(true);
    }
  }

  function postVisualizerState(extra) {
    const v = st.visualizer;
    const payload = Object.assign({
      style: v.style,
      gain: v.gain,
      decay: v.decay,
      hue_shift: v.hue_shift,
      saturation: v.saturation,
      speed: v.speed,
      pad_bright: v.pad_bright,
      mirror: v.mirror,
    }, extra || null);
    return apiPost('/api/daw/push/visualizer', payload);
  }

  function spawnVisualizerRipple(row, col) {
    const r = clamp(Math.round(Number(row) || 0), 0, 7);
    const c = clamp(Math.round(Number(col) || 0), 0, 7);
    const ts = Date.now();
    st.visualizer.ripples.push({ row: r, col: c, ts });
    if (st.visualizer.ripples.length > 16) {
      st.visualizer.ripples.splice(0, st.visualizer.ripples.length - 16);
    }
    if (Array.isArray(st.visualizer.bands) && st.visualizer.bands.length === 8) {
      st.visualizer.bands[c] = clamp((st.visualizer.bands[c] || 0.35) + 0.45, 0, 1);
      if (c > 0) st.visualizer.bands[c - 1] = clamp((st.visualizer.bands[c - 1] || 0.25) + 0.22, 0, 1);
      if (c < 7) st.visualizer.bands[c + 1] = clamp((st.visualizer.bands[c + 1] || 0.25) + 0.22, 0, 1);
    }
  }

  function bucketFftTo8Bands(fft) {
    const n = fft.length;
    if (n < 8) return null;
    const out = new Array(8);
    // Log-weighted frequency bin edges from sub-bass to air
    for (let b = 0; b < 8; b++) {
      const startF = Math.pow(b / 8, 1.55) * n;
      const endF = Math.pow((b + 1) / 8, 1.55) * n;
      const lo = Math.max(0, Math.min(n - 1, Math.floor(startF)));
      const hi = Math.max(lo + 1, Math.min(n, Math.ceil(endF)));
      let sum = 0;
      for (let i = lo; i < hi; i++) sum += Number(fft[i] || 0);
      out[b] = clamp((sum / Math.max(1, hi - lo)) / 255, 0, 1);
    }
    return out;
  }

  function meterDbToNorm(db) {
    const val = Number(db);
    if (!Number.isFinite(val) || val <= -72) return 0;
    if (typeof HX.meterPos === 'function') return clamp(HX.meterPos(val), 0, 1);
    return clamp((val + 60) / 60, 0, 1);
  }

  function computeVisualizerBands(tempo, beatPos, modTel, allTracks, sess) {
    const now = Date.now();
    const v = st.visualizer;
    // Prune expired ripples (> 2.4s)
    if (v.ripples.length) {
      v.ripples = v.ripples.filter((rp) => rp && (now - Number(rp.ts || 0)) < 2400);
    }

    let liveBands = null;

    // 1. Live WebAudio FFT from Modular Rack when active
    if (modTel && (modTel.running || modTel.playing) && Array.isArray(modTel.fft) && modTel.fft.length >= 8) {
      const binned = bucketFftTo8Bands(modTel.fft);
      if (binned && binned.some((x) => x > 0.02)) liveBands = binned;
    }

    // 2. Live WebAudio Analyser if exposed on HX
    if (!liveBands) {
      const analyser = (HX.masterAnalyser && typeof HX.masterAnalyser.getByteFrequencyData === 'function' && HX.masterAnalyser)
        || (HX.analyser && typeof HX.analyser.getByteFrequencyData === 'function' && HX.analyser);
      if (analyser) {
        const bins = analyser.frequencyBinCount || 64;
        if (!fftScratch || fftScratch.length !== bins) fftScratch = new Uint8Array(bins);
        try {
          analyser.getByteFrequencyData(fftScratch);
          const binned = bucketFftTo8Bands(fftScratch);
          if (binned && binned.some((x) => x > 0.02)) liveBands = binned;
        } catch (_) {}
      }
    }

    // 3. Live Looper WebAudio input / active loop slot peaks
    if (!liveBands && HX.looperAudio && typeof HX.looperAudio.getState === 'function') {
      const ls = HX.looperAudio.getState();
      const inLvl = typeof HX.looperAudio.getInputLevels === 'function' ? HX.looperAudio.getInputLevels() : null;
      const inEnergy = inLvl ? clamp(Math.max(Number(inLvl.left || 0), Number(inLvl.right || 0)), 0, 1) : 0;
      let anyPlaying = inEnergy > 0.03;
      const arr = new Array(8).fill(0);
      if (ls && Array.isArray(ls.slots)) {
        for (let i = 0; i < Math.min(8, ls.slots.length); i++) {
          const sl = ls.slots[i];
          if (sl && (sl.state === 'playing' || sl.state === 'overdubbing' || sl.state === 'recording')) {
            anyPlaying = true;
            let pk = 0.45 * clamp(sl.level != null ? sl.level : 0.85, 0, 1);
            if (typeof HX.looperAudio.getSlotPeaks === 'function') {
              const pks = HX.looperAudio.getSlotPeaks(i);
              if (Array.isArray(pks) && pks.length) {
                const bi = Math.floor(clamp(sl.phase || 0, 0, 0.999) * pks.length);
                pk = Math.max(pk * 0.4, clamp(Number(pks[bi] || 0) * (sl.level != null ? sl.level : 0.85), 0, 1));
              }
            }
            arr[i] = clamp(pk + inEnergy * 0.5, 0, 1);
          } else if (inEnergy > 0.03) {
            arr[i] = clamp(inEnergy * (0.65 + 0.35 * Math.sin(st.phase * 1.4 + i * 0.7)), 0, 1);
          }
        }
      }
      if (anyPlaying) liveBands = arr;
    }

    // 4. Live DAW Master / Track Meters when transport is rolling or meters have signal
    if (!liveBands) {
      const masterM = sess && sess.master && sess.master.meter;
      const masterE = masterM ? Math.max(meterDbToNorm(masterM.l), meterDbToNorm(masterM.r)) : 0;
      let maxTrackE = masterE;
      const trEnergies = new Array(8).fill(0);
      for (let i = 0; i < 8; i++) {
        const t = allTracks[i];
        const m = t && t.meter;
        const e = m ? Math.max(meterDbToNorm(m.l), meterDbToNorm(m.r)) : 0;
        trEnergies[i] = e;
        if (e > maxTrackE) maxTrackE = e;
      }
      if (maxTrackE > 0.04) {
        liveBands = new Array(8);
        for (let b = 0; b < 8; b++) {
          const shape = 0.72 + 0.28 * Math.sin(st.phase * 1.3 + b * 0.85);
          liveBands[b] = clamp(Math.max(trEnergies[b], masterE * shape), 0, 1);
        }
      }
    }

    // Smooth BPM-synced harmonic motion so Rainbow mode ALWAYS looks alive even when idle!
    const rawSpd = clamp(v.speed != null ? v.speed : 0.55, 0.05, 4.0);
    const spd = rawSpd <= 1.0 ? (0.45 + rawSpd * 1.9) : rawSpd;
    const tSec = now * 0.001;
    const bpmPhase = (Number.isFinite(beatPos) && beatPos > 0)
      ? beatPos * Math.PI * spd
      : tSec * (clamp(tempo, 40, 240) / 60) * Math.PI * spd;
    const beatPulse = Math.pow(0.5 + 0.5 * Math.sin(bpmPhase), 2.2);

    const rawGain = clamp(v.gain != null ? v.gain : 0.78, 0.1, 3.0);
    const gain = rawGain <= 1.0 ? (0.45 + rawGain * 0.95) : rawGain;
    const decay = clamp(v.decay != null ? v.decay : 0.62, 0.1, 0.98);
    const prevBands = Array.isArray(v.bands) && v.bands.length === 8 ? v.bands : [0.3, 0.4, 0.5, 0.5, 0.5, 0.45, 0.35, 0.25];
    const nextBands = new Array(8);

    for (let i = 0; i < 8; i++) {
      const normI = v.mirror ? (Math.abs(i - 3.5) / 3.5) : (i / 7);
      const waveA = 0.5 + 0.5 * Math.sin(bpmPhase * 0.75 - normI * Math.PI * 1.7);
      const waveB = 0.5 + 0.5 * Math.cos(bpmPhase * 1.25 + i * 0.65);
      const idleTarget = 0.16 + 0.38 * waveA + 0.18 * waveB + 0.20 * beatPulse * (1 - normI * 0.55);

      // Add active pad ripple boost radiating across columns
      let rippleBoost = 0;
      for (let ri = 0; ri < v.ripples.length; ri++) {
        const rp = v.ripples[ri];
        const ageSec = Math.max(0, (now - rp.ts) * 0.001);
        const radius = ageSec * 5.2 * spd;
        const dist = Math.abs(i - rp.col);
        const ring = Math.exp(-Math.pow(dist - radius, 2) / 1.4) * Math.max(0, 1 - ageSec / 1.6);
        if (ring > rippleBoost) rippleBoost = ring;
      }

      const raw = liveBands
        ? clamp(liveBands[i] * 0.85 + idleTarget * 0.18 + rippleBoost * 0.55, 0, 1.4)
        : clamp(idleTarget + rippleBoost * 0.6, 0, 1.4);

      const target = clamp(raw * gain, 0.05, 1.0);
      const prev = clamp(prevBands[i] != null ? prevBands[i] : 0.3, 0.04, 1.0);
      // Fast attack, smooth decay controlled by v.decay
      nextBands[i] = target >= prev
        ? prev + (target - prev) * 0.55
        : prev * decay + target * (1 - decay);
    }

    v.bands = nextBands;
    return {
      style: v.style,
      styles: VIZ_STYLES.slice(),
      gain: v.gain,
      decay: v.decay,
      hue_shift: v.hue_shift,
      saturation: v.saturation,
      sat: v.saturation,
      speed: v.speed,
      pad_bright: v.pad_bright,
      bright: v.pad_bright,
      mirror: !!v.mirror,
      bands: nextBands.slice(),
      ripples: v.ripples.slice(),
    };
  }

  function syncOptionsToState(patch) {
    if (!patch || typeof patch !== 'object') return;
    if (typeof patch.view === 'string' && PEDALBOARD_VIEWS.includes(patch.view)) {
      st.options.view = patch.view;
      st.pedalboard.view = patch.view;
    }
    if (typeof patch.device_enabled === 'boolean') {
      st.options.device_enabled = patch.device_enabled;
      st.pedalboard.device_enabled = patch.device_enabled;
    }
    if (patch.preset_index != null) {
      st.options.preset_index = Math.round(clamp(patch.preset_index, 0, 63));
      st.pedalboard.preset_index = st.options.preset_index;
    }
    if (typeof patch.parallel_split === 'boolean') {
      st.options.parallel_split = patch.parallel_split;
      st.pedalboard.parallel_split = patch.parallel_split;
    }
    if (patch.parallel_mix != null) {
      st.pedalboard.parallel_mix = clamp(patch.parallel_mix, 0, 1);
    }
    if (patch.dry_wet != null) {
      const rawDw = Number(patch.dry_wet);
      const dw = clamp(rawDw > 1 ? (rawDw / 100) : rawDw, 0, 1);
      st.options.dry_wet = Math.round(dw * 1000) / 1000;
      st.pedalboard.dry_wet = st.options.dry_wet;
    }
    const stripOv = patch.touch_strip_override || patch.strip_mode || patch.touch_strip;
    if (typeof stripOv === 'string' && stripOv) {
      st.options.touch_strip_override = stripOv;
      st.touchStrip.override = stripOv;
      st.pedalboard.strip_mode = stripOv;
    }
    if (typeof patch.looper_input === 'string' && patch.looper_input) {
      st.options.looper_input = patch.looper_input;
      st.looper.input_source = patch.looper_input;
    }
    const extM = patch.external_mode || patch.ext_knobs || patch.external_knobs;
    if (typeof extM === 'string' && EXTERNAL_MODES.includes(extM)) {
      st.options.external_mode = extM;
      st.pedalboard.ext_knobs = extM;
      st.externalMidi.mode = extM;
      st.externalMidi.enabled = extM !== 'off';
      st.externalMidi.learn_active = extM === 'learn';
      if (st.showMappings) updateExternalLearnUI();
    }
    if (typeof patch.options_open === 'boolean') {
      st.pedalboard.options_open = patch.options_open;
    } else if (typeof patch.open === 'boolean') {
      st.pedalboard.options_open = patch.open;
    }
    if (patch.options_index != null) {
      st.pedalboard.options_index = clamp(Math.round(patch.options_index), 0, 7);
    }
  }

  function postOptionsState(extra) {
    const payload = Object.assign({
      open: st.pedalboard.options_open,
      options_open: st.pedalboard.options_open,
      options_index: st.pedalboard.options_index,
      view: st.pedalboard.view,
      device_enabled: st.pedalboard.device_enabled,
      preset_index: st.pedalboard.preset_index,
      parallel_split: st.pedalboard.parallel_split,
      parallel_mix: st.pedalboard.parallel_mix,
      dry_wet: st.pedalboard.dry_wet,
      touch_strip_override: st.options.touch_strip_override,
      looper_input: st.options.looper_input,
      external_mode: st.options.external_mode,
    }, extra || null);
    return apiPost('/api/daw/push/options', payload).then((res) => {
      if (res && res.pedalboard) Object.assign(st.pedalboard, res.pedalboard);
      if (res && res.options) syncOptionsToState(res.options);
      if (res && res.status) ingestServerStatus(res.status);
      syncPedalboardSubbarUI();
      return res;
    });
  }

  function setPedalboardView(nextView) {
    const v = PEDALBOARD_VIEWS.includes(nextView) ? nextView : 'single';
    st.pedalboard.view = v;
    st.options.view = v;
    syncPedalboardSubbarUI();
    apiPost('/api/daw/push/pedalboard', { view: v });
    renderNow(true);
  }

  function cyclePedalboardView() {
    const idx = PEDALBOARD_VIEWS.indexOf(st.pedalboard.view);
    const next = PEDALBOARD_VIEWS[(idx + 1) % PEDALBOARD_VIEWS.length];
    setPedalboardView(next);
  }

  function setOptionsOpen(nextOpen) {
    st.pedalboard.options_open = !!nextOpen;
    syncPedalboardSubbarUI();
    postOptionsState();
    apiPost('/api/daw/push/pedalboard', { options_open: st.pedalboard.options_open });
    renderNow(true);
  }

  const ENUM_DETENT = 0.18;
  const BOOL_DETENT = 0.14;
  let devEnumAccum = [0, 0, 0, 0, 0, 0, 0, 0];

  function stepOptionDiscrete(idx, deltaNorm, list, curVal) {
    optionStepAccum[idx] += deltaNorm;
    if (Math.abs(optionStepAccum[idx]) < ENUM_DETENT) return curVal;
    const dir = optionStepAccum[idx] > 0 ? 1 : -1;
    optionStepAccum[idx] = 0;
    const ci = list.indexOf(curVal);
    const base = ci >= 0 ? ci : 0;
    return list[(base + dir + list.length) % list.length];
  }

  function applyOptionEncoder(idx, deltaNorm, absNorm) {
    const isAbs = typeof absNorm === 'number' && Number.isFinite(absNorm);
    const o = st.options;
    st.pedalboard.options_index = idx;

    if (idx === 0) {
      // Encoder 0: Pedalboard View (single | board | closeup)
      const nxt = isAbs
        ? PEDALBOARD_VIEWS[Math.min(PEDALBOARD_VIEWS.length - 1, Math.floor(absNorm * PEDALBOARD_VIEWS.length))]
        : stepOptionDiscrete(0, deltaNorm, PEDALBOARD_VIEWS, st.pedalboard.view);
      o.view = nxt;
      st.pedalboard.view = nxt;
    } else if (idx === 1) {
      // Encoder 1: Active Pedal Bypass (ON / BYP)
      const wantEnabled = isAbs ? (absNorm >= 0.5) : (deltaNorm >= 0);
      if (wantEnabled !== st.pedalboard.device_enabled) {
        st.pedalboard.device_enabled = wantEnabled;
        o.device_enabled = wantEnabled;
        const track = getActiveTrack();
        const devices = (track && Array.isArray(track.devices)) ? track.devices : [];
        const d = devices[clamp(st.selectedDeviceIdx, 0, Math.max(0, devices.length - 1))];
        if (d && (d.on !== false) !== wantEnabled) toggleSelectedDeviceBypass();
      }
    } else if (idx === 2) {
      // Encoder 2: Preset Index (#1..#64)
      if (isAbs) {
        o.preset_index = Math.round(clamp(absNorm, 0, 1) * 63);
      } else {
        optionStepAccum[2] += deltaNorm;
        if (Math.abs(optionStepAccum[2]) >= 0.03) {
          const dir = optionStepAccum[2] > 0 ? 1 : -1;
          optionStepAccum[2] = 0;
          o.preset_index = clamp((o.preset_index || 0) + dir, 0, 63);
        }
      }
      st.pedalboard.preset_index = o.preset_index;
    } else if (idx === 3) {
      // Encoder 3: Series / Parallel A/B Split
      o.parallel_split = isAbs ? (absNorm >= 0.5) : (deltaNorm >= 0);
      st.pedalboard.parallel_split = o.parallel_split;
    } else if (idx === 4) {
      // Encoder 4: Dry/Wet Mix (0..1)
      o.dry_wet = Math.round(clamp(isAbs ? absNorm : ((o.dry_wet != null ? o.dry_wet : 1.0) + deltaNorm), 0, 1) * 1000) / 1000;
      st.pedalboard.dry_wet = o.dry_wet;
    } else if (idx === 5) {
      // Encoder 5: Touch Strip Role Override
      const nxtOv = isAbs
        ? TOUCH_STRIP_OVERRIDES[Math.min(TOUCH_STRIP_OVERRIDES.length - 1, Math.floor(absNorm * TOUCH_STRIP_OVERRIDES.length))]
        : stepOptionDiscrete(5, deltaNorm, TOUCH_STRIP_OVERRIDES, o.touch_strip_override);
      o.touch_strip_override = nxtOv;
      st.touchStrip.override = nxtOv;
      st.pedalboard.strip_mode = nxtOv;
    } else if (idx === 6) {
      // Encoder 6: Looper Audio Input Source (input_1 | input_2 | stereo_1_2 | synth | daw_bus)
      const nxtIn = isAbs
        ? LOOPER_INPUT_SOURCES[Math.min(LOOPER_INPUT_SOURCES.length - 1, Math.floor(absNorm * LOOPER_INPUT_SOURCES.length))]
        : stepOptionDiscrete(6, deltaNorm, LOOPER_INPUT_SOURCES, o.looper_input);
      o.looper_input = nxtIn;
      st.looper.input_source = nxtIn;
      if (HX.looperAudio && typeof HX.looperAudio.setGlobalInput === 'function' && nxtIn !== 'daw_bus') {
        HX.looperAudio.setGlobalInput(nxtIn);
      }
    } else if (idx === 7) {
      // Encoder 7: External Knob Controller Mode (auto | learn | off)
      const nxtExt = isAbs
        ? EXTERNAL_MODES[Math.min(EXTERNAL_MODES.length - 1, Math.floor(absNorm * EXTERNAL_MODES.length))]
        : stepOptionDiscrete(7, deltaNorm, EXTERNAL_MODES, o.external_mode);
      o.external_mode = nxtExt;
      st.pedalboard.ext_knobs = nxtExt;
      st.externalMidi.mode = nxtExt;
      st.externalMidi.enabled = nxtExt !== 'off';
      st.externalMidi.learn_active = nxtExt === 'learn';
      if (st.showMappings) updateExternalLearnUI();
    }
    syncPedalboardSubbarUI();
    const steps = isAbs ? 0 : (deltaNorm >= 0 ? 1 : -1);
    const extraOpt = isAbs ? { encoder: idx, value: absNorm } : { encoder: idx, delta: deltaNorm, steps };
    if (idx === 1) extraOpt.bypass = !st.pedalboard.device_enabled;
    postOptionsState(extraOpt);
  }

  /* ── Looper Gesture State Machine (Tap / Double-Tap <= 320ms / Hold >= 650ms Clear) ── */
  function syncLooperFromAudioEngine() {
    if (!HX.looperAudio || typeof HX.looperAudio.getState !== 'function') return;
    const as = HX.looperAudio.getState();
    if (!as || !Array.isArray(as.slots)) return;
    ensureLooperSlotCount(as.slots.length);
    st.looper.slot_count = as.slots.length;
    st.looper.slot_offset = clamp(as.slotOffset != null ? as.slotOffset : (st.looper.slot_offset || 0), 0, Math.max(0, as.slots.length - 8));
    st.looper.selected_slot = clamp(as.selectedSlot != null ? as.selectedSlot : st.looper.selected_slot, 0, Math.max(0, as.slots.length - 1));
    if (as.fxMode) st.looper.fx_mode = as.fxMode;
    if (as.masterFx && typeof as.masterFx === 'object') st.looper.master_fx = Object.assign({}, st.looper.master_fx, as.masterFx);
    if (typeof as.masterFxBypass === 'boolean') st.looper.master_fx_bypass = as.masterFxBypass;
    if (as.defaultBars != null) st.looper.default_bars = as.defaultBars;
    if (as.timingMode) st.looper.timing_mode = as.timingMode;
    if (as.masterDurationSec != null) st.looper.master_duration_s = as.masterDurationSec;
    if (as.impliedBpm != null) st.looper.freeform_bpm = as.impliedBpm;
    if (as.quantize) st.looper.quantize = as.quantize;
    if (as.tempo) st.looper.tempo = as.tempo;
    if (as.globalInput) {
      st.looper.input_source = as.globalInput;
      st.options.looper_input = as.globalInput;
    }
    if (as.cycleOrder) st.looper.cycle_order = as.cycleOrder;
    for (let i = 0; i < as.slots.length; i++) {
      const src = as.slots[i];
      const dst = st.looper.slots[i];
      if (!src || !dst) continue;
      dst.name = src.name || dst.name;
      dst.state = src.state || dst.state;
      dst.bars = src.bars != null ? src.bars : dst.bars;
      dst.phase = src.phase != null ? src.phase : dst.phase;
      dst.level = src.level != null ? src.level : dst.level;
      dst.layers = src.layers != null ? src.layers : dst.layers;
      dst.has_audio = !!src.has_audio;
      dst.muted = !!src.muted;
      dst.solo = !!src.solo;
      if (src.sourceBadge) dst.source_badge = src.sourceBadge;
      if (src.effectiveInput) dst.input_source = src.effectiveInput;
      if (src.multiplier != null) dst.multiplier = src.multiplier;
      dst.speed = src.speed != null ? src.speed : 1;
      dst.reverse = !!src.reverse;
      if (src.fx && typeof src.fx === 'object') dst.fx = Object.assign({}, dst.fx || {}, src.fx);
      if (typeof src.fx_bypass === 'boolean') dst.fx_bypass = src.fx_bypass;
      const slotSrc = src.inputSource || src.input_source || src.effectiveInput || st.looper.input_source || 'synth';
      dst.input_source = slotSrc;
      dst.source = slotSrc;
      dst.multiplier = src.multiplier != null ? Number(src.multiplier) : (src.barsMult != null ? Number(src.barsMult) : (dst.multiplier != null ? dst.multiplier : 1));
      dst.hold_progress = ensureLooperGesture(i).holdProgress;
    }
  }

  function updateLooperPadHoldVisual(slotIdx, progress, holding) {
    if (st.looper.slots[slotIdx]) {
      st.looper.slots[slotIdx].hold_progress = clamp(progress, 0, 1);
    }
    const visCol = slotIdx - (st.looper.slot_offset || 0);
    if (visCol >= 0 && visCol < 8 && padEls && padEls[7] && padEls[7][visCol]) {
      const btn = padEls[7][visCol];
      btn.classList.toggle('is-holding', !!holding);
      btn.style.setProperty('--hold-pct', Math.round(clamp(progress, 0, 1) * 100) + '%');
    }
  }

  function clearLooperHoldTimer(slotIdx) {
    const g = ensureLooperGesture(slotIdx);
    if (!g) return;
    if (g.holdTimer) {
      clearTimeout(g.holdTimer);
      g.holdTimer = null;
    }
    g.down = false;
    g.holdProgress = 0;
    updateLooperPadHoldVisual(slotIdx, 0, false);
  }

  function triggerLooperClear(slotIdx) {
    const c = clamp(slotIdx, 0, maxLooperSlotIdx());
    const slot = st.looper.slots[c];
    lastLocalLooperActionMs = Date.now();
    if (HX.looperAudio && typeof HX.looperAudio.clear === 'function') {
      HX.looperAudio.clear(c);
      syncLooperFromAudioEngine();
    } else if (slot) {
      slot.state = 'empty';
      slot.has_audio = false;
      slot.layers = 0;
      slot.phase = 0;
    }
    st.looper.selected_slot = c;
    apiPost('/api/daw/push/looper', { action: 'clear', slot: c }).then((res) => {
      if (res && res.led_grid) { st.ledGrid = res.led_grid; if (st.showPads) renderPadMatrix(); }
    });
    const visCol = c - (st.looper.slot_offset || 0);
    if (visCol >= 0 && visCol < 8 && padEls && padEls[7] && padEls[7][visCol]) {
      const btn = padEls[7][visCol];
      btn.classList.add('is-cleared');
      setTimeout(() => btn.classList.remove('is-cleared'), 260);
    }
    if (HX.toast) HX.toast('Cleared Loop ' + (c + 1) + ' (press Undo to restore)', 1500);
    renderNow(true);
  }

  function triggerLooperDoubleTap(slotIdx) {
    const c = clamp(slotIdx, 0, maxLooperSlotIdx());
    const slot = st.looper.slots[c];
    lastLocalLooperActionMs = Date.now();
    if (HX.looperAudio && typeof HX.looperAudio.doubleTap === 'function') {
      HX.looperAudio.doubleTap(c);
      syncLooperFromAudioEngine();
    } else if (slot) {
      if (slot.has_audio) slot.state = 'stopped';
      else if (slot.state === 'armed') slot.state = 'empty';
    }
    st.looper.selected_slot = c;
    apiPost('/api/daw/push/looper', { action: 'set_state', slot: c, state: 'stopped' }).then((res) => {
      if (res && res.led_grid) { st.ledGrid = res.led_grid; if (st.showPads) renderPadMatrix(); }
    });
    renderNow(true);
  }

  function triggerLooperTap(slotIdx) {
    const c = clamp(slotIdx, 0, maxLooperSlotIdx());
    const slot = st.looper.slots[c];
    lastLocalLooperActionMs = Date.now();
    if (HX.looperAudio && typeof HX.looperAudio.tap === 'function') {
      HX.looperAudio.tap(c);
      syncLooperFromAudioEngine();
    } else if (slot) {
      if (slot.state === 'empty' || slot.state === 'armed') { slot.state = 'recording'; slot.has_audio = true; slot.layers = 1; }
      else if (slot.state === 'recording') slot.state = 'playing';
      else if (slot.state === 'playing') { slot.state = 'overdubbing'; slot.layers += 1; }
      else if (slot.state === 'overdubbing') slot.state = 'playing';
      else slot.state = 'playing';
    }
    st.looper.selected_slot = c;
    apiPost('/api/daw/push/looper', { action: 'trigger', slot: c }).then((res) => {
      if (res && res.led_grid) { st.ledGrid = res.led_grid; if (st.showPads) renderPadMatrix(); }
    });
    renderNow(true);
  }

  function startLooperHoldWatcher(slotIdx, onHoldComplete) {
    const c = clamp(slotIdx, 0, maxLooperSlotIdx());
    const g = ensureLooperGesture(c);
    clearLooperHoldTimer(c);
    g.down = true;
    g.downTs = Date.now();
    g.holdTriggered = false;
    g.holdProgress = 0.02;
    updateLooperPadHoldVisual(c, 0.02, true);
    g.holdTimer = setTimeout(() => {
      g.holdTimer = null;
      if (!g.down) return;
      g.holdTriggered = true;
      g.down = false;
      g.holdProgress = 0;
      g.lastTapTs = 0;
      g.lastHwTapTs = 0;
      updateLooperPadHoldVisual(c, 0, false);
      onHoldComplete(c);
    }, LOOPER_HOLD_DELETE_MS);
  }

  function handleLooperSlotPress(col, pressed) {
    const c = visibleLooperSlot(col);
    const g = ensureLooperGesture(c);
    const now = Date.now();
    if (pressed) {
      g.lastBrowserActionTs = now;
      startLooperHoldWatcher(c, (slotIdx) => triggerLooperClear(slotIdx));
      return;
    }
    // Release
    const wasDown = g.down;
    const wasHold = g.holdTriggered;
    clearLooperHoldTimer(c);
    g.holdTriggered = false;
    if (wasHold || !wasDown) return;

    g.lastBrowserActionTs = now;
    const dt = now - g.lastTapTs;
    if (g.lastTapTs > 0 && dt <= LOOPER_DOUBLE_TAP_MS) {
      g.lastTapTs = 0;
      triggerLooperDoubleTap(c);
    } else {
      g.lastTapTs = now;
      triggerLooperTap(c);
    }
  }

  function tickLooperHoldAnimations() {
    const now = Date.now();
    for (let c = 0; c < st.looper.slots.length; c++) {
      const g = ensureLooperGesture(c);
      if (g.down && !g.holdTriggered) {
        const pct = clamp((now - g.downTs) / LOOPER_HOLD_DELETE_MS, 0, 1);
        g.holdProgress = pct;
        updateLooperPadHoldVisual(c, pct, true);
      } else if (st.looper.slots[c] && st.looper.slots[c].hold_progress) {
        st.looper.slots[c].hold_progress = 0;
      }
    }
  }

  /* ── Build Live Studio Snapshot for the 960x160 LCD ── */
  function getModularDeviceDescriptor() {
    const ma = HX.modularAudio;
    const modIds = ['vco', 'vcf', 'adsr', 'lfo', 'seq', 'drums', 'delay', 'reverb', 'mixer', 'crt'];
    const idx = clamp(st.selectedDeviceIdx, 0, modIds.length - 1);
    const modId = modIds[idx] || 'vco';
    st.selectedModularMod = modId;
    const modSpec = (ma && ma.MODULES && ma.MODULES[modId]) || null;
    const devices = modIds.slice(0, 5).map((id) => {
      const sp = ma && ma.MODULES && ma.MODULES[id];
      return {
        id,
        name: (sp && (sp.code || sp.title)) || id.toUpperCase(),
        kind: 'modular',
        on: true,
        params: ((sp && sp.params) || []).map((p) => ({
          id: p.id,
          n: p.label || p.id,
          v: ma && typeof ma.getParam === 'function' ? ma.getParam(id, p.id) : p.def,
          min: p.min,
          max: p.max,
          unit: p.unit || '',
        })),
      };
    });
    const curParams = ((modSpec && modSpec.params) || [
      { id: 'coarse', label: 'Coarse', min: -24, max: 24, def: 0, unit: 'st' },
      { id: 'pw', label: 'PW', min: 5, max: 95, def: 50, unit: '%' },
      { id: 'sub', label: 'Sub', min: 0, max: 100, def: 35, unit: '%' },
      { id: 'detune', label: 'Detune', min: 0, max: 100, def: 15, unit: '%' },
    ]).map((p) => ({
      id: p.id,
      n: p.label || p.id,
      v: ma && typeof ma.getParam === 'function' ? ma.getParam(modId, p.id) : p.def,
      min: p.min,
      max: p.max,
      unit: p.unit || '',
    }));
    return {
      device: {
        id: modId,
        name: (modSpec && (modSpec.code + ' ' + modSpec.title)) || modId.toUpperCase(),
        kind: 'modular',
        on: true,
        params: curParams,
      },
      devices,
    };
  }

  function buildRenderState() {
    const S = HX.S || {};
    const sess = S.session || {};
    const track = getActiveTrack();
    const tempo = Number(sess.tempo || 120);
    st.looper.tempo = tempo;

    // Sync live WebAudio looper engine & hold progress
    if (HX.looperAudio && typeof HX.looperAudio.getState === 'function') {
      syncLooperFromAudioEngine();
    } else {
      const beatPosFallback = typeof HX.pos === 'function' ? HX.pos() : (st.phase * 0.5);
      for (let i = 0; i < st.looper.slots.length; i++) {
        const s = st.looper.slots[i];
        if (s.state === 'recording' || s.state === 'overdubbing' || s.state === 'playing' || s.state === 'muted') {
          const totalBeats = Math.max(1, (s.bars || 4) * 4);
          s.phase = ((beatPosFallback % totalBeats) + totalBeats) % totalBeats / totalBeats;
        }
        s.hold_progress = ensureLooperGesture(i).holdProgress;
      }
    }

    const beatPos = typeof HX.pos === 'function' ? HX.pos() : (st.phase * 0.5);

    let device = null;
    let devices = [];
    if (st.mode === 'modular') {
      const m = getModularDeviceDescriptor();
      device = m.device;
      devices = m.devices;
    } else {
      devices = (track && Array.isArray(track.devices) && track.devices.length)
        ? track.devices
        : [
            {
              id: 'demo-eq',
              name: 'ACE EQ',
              kind: 'eq',
              on: true,
              params: [
                { n: 'Low', v: 1.8, min: -15, max: 15, unit: 'dB' },
                { n: 'Mid', v: -1.2, min: -15, max: 15, unit: 'dB' },
                { n: 'High', v: 2.6, min: -15, max: 15, unit: 'dB' },
                { n: 'HPF', v: 65, min: 20, max: 500, unit: 'Hz' },
                { n: 'Q', v: 1.4, min: 0.2, max: 8, unit: '' },
                { n: 'Out', v: 0.4, min: -12, max: 12, unit: 'dB' },
              ],
            },
          ];
      st.selectedDeviceIdx = clamp(st.selectedDeviceIdx, 0, Math.max(0, devices.length - 1));
      device = devices[st.selectedDeviceIdx] || devices[0];
    }

    const allTracks = typeof HX.allTracks === 'function' ? HX.allTracks() : (sess.tracks || []);
    const trackSummaries = allTracks.slice(0, 8).map((t, i) => ({
      id: t.id,
      name: t.name || ('Track ' + (i + 1)),
      color: t.color || '#58b6ff',
      vol_db: Number(t.vol != null ? t.vol : -4),
      meter: (t.meter && (meterDbToNorm(t.meter.l) > 0.01 || meterDbToNorm(t.meter.r) > 0.01))
        ? Math.max(meterDbToNorm(t.meter.l), meterDbToNorm(t.meter.r))
        : clamp(0.28 + 0.32 * Math.abs(Math.sin(st.phase * 1.4 + i * 0.9)), 0, 0.95),
      mute: !!t.mute,
      solo: !!t.solo,
      clip: (t.clips && t.clips[0] && t.clips[0].name) || ('Clip ' + (i + 1)),
      playing: !!(S.launched && S.launched[t.id]),
    }));

    const djHw = HX.djHardware && typeof HX.djHardware.getState === 'function' ? HX.djHardware.getState() : null;
    const modTel = HX.modularAudio && typeof HX.modularAudio.getTelemetry === 'function' ? HX.modularAudio.getTelemetry() : null;
    const rawScope = modTel && (Array.isArray(modTel.scope) ? modTel.scope : (Array.isArray(modTel.waveform) ? modTel.waveform : null));
    const scope = rawScope && rawScope.length >= 16 ? rawScope : null;
    const visualizer = computeVisualizerBands(tempo, beatPos, modTel, allTracks, sess);

    const looperSlotsSnapshot = (st.looper && Array.isArray(st.looper.slots) ? st.looper.slots : []).map((sl) => {
      const slotSrc = sl.input_source || sl.source || st.looper.input_source || 'synth';
      const mult = sl.multiplier != null ? Number(sl.multiplier) : (sl.bars_mult != null ? Number(sl.bars_mult) : 1);
      return Object.assign({}, sl, {
        source: slotSrc,
        input_source: slotSrc,
        multiplier: mult,
      });
    });

    return {
      view: (S.ui && S.ui.view) || 'arrange',
      mode: st.mode,
      layout: st.layout,
      looper_sublayout: st.looperSublayout,
      bank: st.bank,
      tempo,
      track_name: (track && track.name) || 'Master',
      selected_device_idx: st.selectedDeviceIdx,
      device,
      devices,
      tracks: trackSummaries,
      dj: djHw || { A: { bpm: tempo, playing: false, eqLow: 0.5, eqMid: 0.5, eqHigh: 0.5, filter: 0.5 }, B: { bpm: tempo, playing: false, eqLow: 0.5, eqMid: 0.5, eqHigh: 0.5, filter: 0.5 }, crossfader: 0 },
      djState: HX.djState || {},
      dj_detail_idx: st.djDetailIdx,
      active_dj_fx: Array.from(st.activeDjFx),
      looper: Object.assign({}, st.looper, { slots: looperSlotsSnapshot }),
      mpe: st.mpe,
      drum_editor: Object.assign({}, st.drumEditor, { params: Object.assign({}, st.drumEditor.params) }),
      synth: Object.assign({}, st.synth),
      pedalboard: Object.assign({}, st.pedalboard, { device_enabled: device ? device.on !== false : true }),
      options: Object.assign({}, st.options, { open: st.pedalboard.options_open, options_open: st.pedalboard.options_open }),
      ext_knobs: st.externalMidi.mode || (st.externalMidi.learn_active ? 'learn' : 'auto'),
      external: Object.assign({}, st.externalMidi),
      controllers: st.controllers.slice(),
      visualizer,
      morph: st.morph,
      touch_strip: st.touchStrip,
      review: (S.findings && S.findings.length) ? Object.assign({}, st.review, { findings: S.findings }) : st.review,
      drummer: Object.assign({}, st.drummer, { active_step: Math.floor(st.phase * 2) % 16 }),
      touched_encoders: st.touchedEncoders.slice(0, 8),
      gr_db: 2.2 + 3.4 * Math.abs(Math.sin(st.phase * 1.8)),
      scope,
      phase: st.phase,
    };
  }

  let djEnumAccum = [0, 0, 0, 0, 0, 0, 0, 0];

  function setDjDetail(idx) {
    const pedals = HX.pushPedalboard && Array.isArray(HX.pushPedalboard.DJ_PEDALS) ? HX.pushPedalboard.DJ_PEDALS : [];
    if (idx == null || idx < 0 || idx >= pedals.length) {
      st.djDetailIdx = -1;
    } else {
      st.djDetailIdx = Math.round(idx);
    }
    djEnumAccum = [0, 0, 0, 0, 0, 0, 0, 0];
    renderNow(true);
    return st.djDetailIdx;
  }

  function toggleDjPedal(idx) {
    const pedals = HX.pushPedalboard && Array.isArray(HX.pushPedalboard.DJ_PEDALS) ? HX.pushPedalboard.DJ_PEDALS : [];
    const i = clamp(idx != null ? idx : st.djDetailIdx, 0, pedals.length - 1);
    const pedal = pedals[i];
    if (!pedal || !HX.djState) return;
    if (typeof HX.djToggleKnobEnabled === 'function') {
      HX.djToggleKnobEnabled(pedal.key);
    } else {
      HX.djState.knobEnabled = HX.djState.knobEnabled || {};
      HX.djState.knobEnabled[pedal.key] = HX.djState.knobEnabled[pedal.key] === false;
      if (typeof HX.djPushState === 'function') HX.djPushState(true);
      if (typeof HX.renderDj === 'function') HX.renderDj();
    }
    renderNow(true);
  }

  function resetDjPedal(idx) {
    const pedals = HX.pushPedalboard && Array.isArray(HX.pushPedalboard.DJ_PEDALS) ? HX.pushPedalboard.DJ_PEDALS : [];
    const i = clamp(idx != null ? idx : st.djDetailIdx, 0, pedals.length - 1);
    const pedal = pedals[i];
    if (!pedal || !HX.djState) return;
    pedal.params.forEach((spec) => {
      if (spec.k !== 'mix' && spec.k !== 'keep_lows' && spec.action !== 'drop') {
        HX.djState[spec.k] = spec.def;
      }
    });
    if (HX.djState.knobEnabled) HX.djState.knobEnabled[pedal.key] = true;
    if (typeof HX.djPushState === 'function') HX.djPushState(true);
    if (typeof HX.renderDj === 'function') HX.renderDj();
    renderNow(true);
  }

  /* ── Apply Push 3 Encoder Turn (Relative & Absolute) / Bypass / Pad Actions ── */
  function applyEncoderDelta(encIdx, deltaNorm) {
    const idx = clamp(encIdx, 0, 7);

    // On-screen 8-encoder Options menu takes priority when open
    if (st.pedalboard.options_open) {
      applyOptionEncoder(idx, deltaNorm, null);
      return;
    }

    // Active Hold-to-Edit MPE Drum Pad Sound Editor intercepts encoders 0..7
    if (st.drumEditor.active) {
      apiPost('/api/daw/push/drum_editor', {
        action: 'encoder',
        pad_id: st.drumEditor.pad_id,
        page: st.drumEditor.page,
        encoder: idx,
        delta: deltaNorm,
      }).then((res) => {
        if (res && res.drum_editor) {
          st.drumEditor = Object.assign({}, st.drumEditor, res.drum_editor);
          emitDrumEditorUpdate();
          renderNow(true);
        }
      });
      return;
    }

    if (st.mode === 'visualizer') {
      const v = st.visualizer;
      if (idx === 0) {
        vizStyleAccum += deltaNorm;
        if (Math.abs(vizStyleAccum) >= ENUM_DETENT) {
          const dir = vizStyleAccum > 0 ? 1 : -1;
          vizStyleAccum = 0;
          const curI = VIZ_STYLES.indexOf(v.style);
          const baseI = curI >= 0 ? curI : 0;
          v.style = VIZ_STYLES[(baseI + dir + VIZ_STYLES.length) % VIZ_STYLES.length];
        }
      } else if (idx === 1) {
        v.gain = Math.round(clamp(Number(v.gain != null ? v.gain : 0.78) + deltaNorm, 0.1, 1.0) * 1000) / 1000;
      } else if (idx === 2) {
        v.decay = Math.round(clamp(Number(v.decay != null ? v.decay : 0.62) + deltaNorm * 0.88, 0.1, 0.98) * 1000) / 1000;
      } else if (idx === 3) {
        v.hue_shift = Math.round((((Number(v.hue_shift) || 0) + deltaNorm) % 1 + 1) % 1 * 1000) / 1000;
      } else if (idx === 4) {
        v.saturation = Math.round(clamp(Number(v.saturation != null ? v.saturation : 1.0) + deltaNorm, 0, 1) * 1000) / 1000;
      } else if (idx === 5) {
        v.speed = Math.round(clamp(Number(v.speed != null ? v.speed : 0.55) + deltaNorm, 0.05, 1.0) * 1000) / 1000;
      } else if (idx === 6) {
        v.pad_bright = Math.round(clamp(Number(v.pad_bright != null ? v.pad_bright : 1.0) + deltaNorm * 0.85, 0.15, 1.0) * 1000) / 1000;
      } else if (idx === 7) {
        v.mirror = deltaNorm >= 0;
      }
      postVisualizerState();
      if (st.showPads) renderPadMatrix();
      return;
    }

    // Active Push 3 Scale Selector LCD screen intercepts Encoders 1-4 (Root / Scale / In-Key / Octave)
    if (st.synth && st.synth.scale_menu_open) {
      const ROOTS = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
      const SCALES = ['minor', 'major', 'dorian', 'phrygian', 'lydian', 'mixolydian', 'harmonic_minor', 'pentatonic_minor', 'pentatonic_major', 'blues', 'hirajoshi', 'chromatic'];
      if (idx === 0) {
        devEnumAccum[0] = (devEnumAccum[0] || 0) + deltaNorm;
        if (Math.abs(devEnumAccum[0]) >= ENUM_DETENT) {
          const dir = devEnumAccum[0] > 0 ? 1 : -1;
          devEnumAccum[0] = 0;
          const ci = ROOTS.indexOf(st.synth.root || 'A');
          setSynthScale(ROOTS[((ci >= 0 ? ci : 9) + dir + ROOTS.length) % ROOTS.length], null, null);
        }
      } else if (idx === 1) {
        devEnumAccum[1] = (devEnumAccum[1] || 0) + deltaNorm;
        if (Math.abs(devEnumAccum[1]) >= ENUM_DETENT) {
          const dir = devEnumAccum[1] > 0 ? 1 : -1;
          devEnumAccum[1] = 0;
          const curS = String(st.synth.scale || 'minor').toLowerCase().replace(/\s+/g, '_');
          const ci = SCALES.indexOf(curS);
          setSynthScale(null, SCALES[((ci >= 0 ? ci : 0) + dir + SCALES.length) % SCALES.length], null);
        }
      } else if (idx === 2) {
        devEnumAccum[2] = (devEnumAccum[2] || 0) + deltaNorm;
        if (Math.abs(devEnumAccum[2]) >= BOOL_DETENT) {
          const dir = devEnumAccum[2] > 0 ? 1 : -1;
          devEnumAccum[2] = 0;
          setSynthScale(null, null, dir > 0);
        }
      } else if (idx === 3) {
        devEnumAccum[3] = (devEnumAccum[3] || 0) + deltaNorm;
        if (Math.abs(devEnumAccum[3]) >= ENUM_DETENT) {
          const dir = devEnumAccum[3] > 0 ? 1 : -1;
          devEnumAccum[3] = 0;
          setSynthOctave((st.synth.octave != null ? st.synth.octave : 3) + dir);
        }
      }
      return;
    }

    if (st.mode === 'looper') {
      if (st.looper.fx_mode === 'track') {
        const sIdx = clamp(st.looper.selected_slot || 0, 0, maxLooperSlotIdx());
        if (HX.looperAudio && typeof HX.looperAudio.setTrackFx === 'function') {
          HX.looperAudio.setTrackFx(sIdx, idx, deltaNorm, true);
          syncLooperFromAudioEngine();
        }
        apiPost('/api/daw/push/looper', { action: 'track_fx', slot: sIdx, encoder: idx, delta: deltaNorm });
        if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
        return;
      }
      if (st.looper.fx_mode === 'master') {
        if (HX.looperAudio && typeof HX.looperAudio.setMasterFx === 'function') {
          HX.looperAudio.setMasterFx(idx, deltaNorm, true);
          syncLooperFromAudioEngine();
        }
        apiPost('/api/daw/push/looper', { action: 'master_fx', encoder: idx, delta: deltaNorm });
        if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
        return;
      }
      const slotIdx = visibleLooperSlot(idx);
      const slot = st.looper.slots[slotIdx];
      if (slot) {
        slot.level = clamp((slot.level != null ? slot.level : 0.85) + deltaNorm, 0, 1);
        if (HX.looperAudio && typeof HX.looperAudio.setLevel === 'function') {
          HX.looperAudio.setLevel(slotIdx, slot.level);
        }
        apiPost('/api/daw/push/looper', { action: 'level', slot: slotIdx, delta: deltaNorm, level: slot.level });
      }
      return;
    }

    if (st.mode === 'dj') {
      const pedals = HX.pushPedalboard && Array.isArray(HX.pushPedalboard.DJ_PEDALS) ? HX.pushPedalboard.DJ_PEDALS : null;
      const ent = HX.djState;
      if (pedals && ent) {
        // Auto-enable DJ Mode (Entrancer on Master) when turning a Push 3 DJ knob so audio responds immediately!
        if (!ent.djEnabled && typeof HX.setDjEnabled === 'function') {
          try { HX.setDjEnabled(true); } catch (_) { ent.djEnabled = true; }
        } else if (!ent.djEnabled) {
          ent.djEnabled = true;
        }
        const inDetail = st.djDetailIdx >= 0 && st.djDetailIdx < pedals.length;
        const pedal = inDetail ? pedals[st.djDetailIdx] : pedals[idx];
        const spec = inDetail ? (pedal && pedal.params && pedal.params[idx]) : (pedal && pedal.params && pedal.params[0]);
        if (spec) {
          if (spec.bool) {
            djEnumAccum[idx] = (djEnumAccum[idx] || 0) + deltaNorm;
            if (Math.abs(djEnumAccum[idx]) >= BOOL_DETENT) {
              const dir = djEnumAccum[idx] > 0 ? 1 : -1;
              djEnumAccum[idx] = 0;
              if (spec.action === 'drop' && typeof HX.djArmDrop === 'function') {
                HX.djArmDrop();
              } else {
                ent[spec.k] = dir > 0;
              }
            }
          } else if (Array.isArray(spec.opts) && spec.opts.length) {
            djEnumAccum[idx] = (djEnumAccum[idx] || 0) + deltaNorm;
            if (Math.abs(djEnumAccum[idx]) >= ENUM_DETENT) {
              const dir = djEnumAccum[idx] > 0 ? 1 : -1;
              djEnumAccum[idx] = 0;
              const curIdx = spec.opts.findIndex((o) => String(o) === String(ent[spec.k]));
              const baseIdx = curIdx >= 0 ? curIdx : 0;
              ent[spec.k] = spec.opts[(baseIdx + dir + spec.opts.length) % spec.opts.length];
            }
          } else {
            const lo = Number(spec.min != null ? spec.min : 0);
            const hi = Number(spec.max != null ? spec.max : 1);
            const cur = Number(ent[spec.k] != null ? ent[spec.k] : spec.def);
            const nv = Math.round(clamp(cur + deltaNorm * (hi - lo), lo, hi) * 1000) / 1000;
            ent[spec.k] = nv;
            if (ent.knobEnabled && ent.knobEnabled[pedal.key] === false) {
              ent.knobEnabled[pedal.key] = true;
            }
          }
          if (typeof HX.djPushState === 'function') HX.djPushState();
          if (typeof HX.djSyncDial === 'function') HX.djSyncDial(spec.k, ent[spec.k]);
        }
      }
      return;
    }

    if (st.mode === 'mixer') {
      const tracks = typeof HX.allTracks === 'function' ? HX.allTracks() : [];
      const tr = tracks[idx];
      if (tr) {
        const curDb = Number(tr.faderDb != null ? tr.faderDb : (tr.vol != null ? tr.vol : 0));
        const nv = clamp(curDb + deltaNorm * 48, -60, 6);
        if (typeof HX.live === 'function') HX.live({ trackId: tr.id, param: 'fader' }, nv);
        else tr.faderDb = nv;
      }
      return;
    }

    if (st.mode === 'modular') {
      const ma = HX.modularAudio;
      const modSpec = ma && ma.MODULES && ma.MODULES[st.selectedModularMod];
      const p = modSpec && modSpec.params && modSpec.params[st.bank * 8 + idx];
      if (ma && p && typeof ma.setParam === 'function') {
        const cur = Number(ma.getParam(st.selectedModularMod, p.id));
        const span = Number(p.max) - Number(p.min);
        const nv = clamp((Number.isFinite(cur) ? cur : p.def) + deltaNorm * span, p.min, p.max);
        ma.setParam(st.selectedModularMod, p.id, nv);
      }
      return;
    }

    if (st.mode === 'review') {
      if (idx === 0) {
        st.review.amount = clamp(Math.round(st.review.amount + deltaNorm * 100), 0, 100);
        apiPost('/api/daw/push/review', { amount: st.review.amount });
      } else if (idx === 1 && st.review.findings.length) {
        st.review.index = (st.review.index + (deltaNorm >= 0 ? 1 : -1) + st.review.findings.length) % st.review.findings.length;
        apiPost('/api/daw/push/review', { index: st.review.index });
      }
      return;
    }

    if (st.mode === 'drummer') {
      const keys = ['swing', 'humanize', 'groove_lock', 'velocity', 'kick_punch', 'hat_groove', 'kit_drive'];
      if (idx < keys.length) {
        const k = keys[idx];
        const hi = k === 'swing' ? 75 : (k === 'velocity' ? 127 : 100);
        st.drummer[k] = Math.round(clamp(Number(st.drummer[k] || 0) + deltaNorm * hi, 0, hi) * 10) / 10;
        apiPost('/api/daw/push/drummer', { [k]: st.drummer[k] });
      }
      return;
    }

    if (st.mode === 'morph') {
      if (idx === 0) st.morph.x = clamp(st.morph.x + deltaNorm, 0, 1);
      if (idx === 1) st.morph.y = clamp(st.morph.y + deltaNorm, 0, 1);
      if (idx === 2) st.morph.z = clamp(st.morph.z + deltaNorm, 0, 1);
      applyMorphToDj();
      apiPost('/api/daw/push/morph', st.morph);
      return;
    }

    // Default: Pedalboard / Device Mode
    const track = getActiveTrack();
    const devices = (track && Array.isArray(track.devices)) ? track.devices : [];
    const di = clamp(st.selectedDeviceIdx, 0, Math.max(0, devices.length - 1));
    const d = devices[di];
    if (!d || !Array.isArray(d.params)) return;
    const pi = st.bank * 8 + idx;
    const p = d.params[pi];
    if (!p) return;
    const lo = Number(p.min != null ? p.min : 0);
    const hi = Number(p.max != null ? p.max : 1);
    const cur = Number(p.v != null ? p.v : lo);
    const isDiscrete = !!(p.enum || p.toggled || p.integer || (Array.isArray(p.scalePoints) && p.scalePoints.length > 0) || (Number.isInteger(lo) && Number.isInteger(hi) && hi > lo && (hi - lo) <= 12 && Number.isInteger(cur)));
    let nv;
    if (isDiscrete) {
      const thresh = (hi - lo === 1) ? BOOL_DETENT : ENUM_DETENT;
      devEnumAccum[idx] = (devEnumAccum[idx] || 0) + deltaNorm;
      if (Math.abs(devEnumAccum[idx]) < thresh) return;
      const dir = devEnumAccum[idx] > 0 ? 1 : -1;
      devEnumAccum[idx] = 0;
      nv = clamp(Math.round(cur) + dir, lo, hi);
    } else {
      nv = Math.round(clamp(cur + deltaNorm * (hi - lo), lo, hi) * 1000) / 1000;
    }
    const op = Object.assign({ trackId: track.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
    if (typeof HX.live === 'function') HX.live(op, nv);
    else if (typeof HX.edit === 'function') HX.edit(op, nv, d.name + ' ' + p.n);
    else p.v = nv;
  }

  function applyEncoderAbsolute(encIdx, normVal) {
    const idx = clamp(encIdx, 0, 7);
    const u = clamp(normVal, 0, 1);

    if (st.pedalboard.options_open) {
      applyOptionEncoder(idx, 0, u);
      return;
    }

    if (st.drumEditor.active) {
      apiPost('/api/daw/push/drum_editor', {
        action: 'encoder',
        pad_id: st.drumEditor.pad_id,
        page: st.drumEditor.page,
        encoder: idx,
        value: u,
      }).then((res) => {
        if (res && res.drum_editor) {
          st.drumEditor = Object.assign({}, st.drumEditor, res.drum_editor);
          emitDrumEditorUpdate();
          renderNow(true);
        }
      });
      return;
    }

    if (st.mode === 'visualizer') {
      const v = st.visualizer;
      if (idx === 0) v.style = VIZ_STYLES[Math.min(VIZ_STYLES.length - 1, Math.floor(u * VIZ_STYLES.length))];
      else if (idx === 1) v.gain = Math.round((0.1 + u * 0.9) * 1000) / 1000;
      else if (idx === 2) v.decay = Math.round((0.1 + u * 0.88) * 1000) / 1000;
      else if (idx === 3) v.hue_shift = Math.round(u * 1000) / 1000;
      else if (idx === 4) v.saturation = Math.round(u * 1000) / 1000;
      else if (idx === 5) v.speed = Math.round((0.05 + u * 0.95) * 1000) / 1000;
      else if (idx === 6) v.pad_bright = Math.round((0.15 + u * 0.85) * 1000) / 1000;
      else if (idx === 7) v.mirror = u >= 0.5;
      postVisualizerState();
      if (st.showPads) renderPadMatrix();
      return;
    }

    if (st.mode === 'looper') {
      if (st.looper.fx_mode === 'track') {
        const sIdx = clamp(st.looper.selected_slot || 0, 0, maxLooperSlotIdx());
        const sp = HX.looperAudio && Array.isArray(HX.looperAudio.TRACK_FX_SPECS) ? HX.looperAudio.TRACK_FX_SPECS[idx] : null;
        const v = sp ? (sp.min + u * (sp.max - sp.min)) : u;
        if (HX.looperAudio && typeof HX.looperAudio.setTrackFx === 'function') {
          HX.looperAudio.setTrackFx(sIdx, idx, v, false);
          syncLooperFromAudioEngine();
        }
        apiPost('/api/daw/push/looper', { action: 'track_fx', slot: sIdx, encoder: idx, value: v });
        if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
        return;
      }
      if (st.looper.fx_mode === 'master') {
        const sp = HX.looperAudio && Array.isArray(HX.looperAudio.MASTER_FX_SPECS) ? HX.looperAudio.MASTER_FX_SPECS[idx] : null;
        const v = sp ? (sp.min + u * (sp.max - sp.min)) : u;
        if (HX.looperAudio && typeof HX.looperAudio.setMasterFx === 'function') {
          HX.looperAudio.setMasterFx(idx, v, false);
          syncLooperFromAudioEngine();
        }
        apiPost('/api/daw/push/looper', { action: 'master_fx', encoder: idx, value: v });
        if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
        return;
      }
      const slotIdx = visibleLooperSlot(idx);
      const slot = st.looper.slots[slotIdx];
      if (slot) {
        const delta = u - (slot.level != null ? slot.level : 0.85);
        slot.level = u;
        if (HX.looperAudio && typeof HX.looperAudio.setLevel === 'function') HX.looperAudio.setLevel(slotIdx, u);
        apiPost('/api/daw/push/looper', { action: 'level', slot: slotIdx, delta, level: u });
      }
      return;
    }

    if (st.mode === 'dj') {
      const pedals = HX.pushPedalboard && Array.isArray(HX.pushPedalboard.DJ_PEDALS) ? HX.pushPedalboard.DJ_PEDALS : null;
      const ent = HX.djState;
      if (pedals && ent) {
        if (!ent.djEnabled && typeof HX.setDjEnabled === 'function') {
          try { HX.setDjEnabled(true); } catch (_) { ent.djEnabled = true; }
        } else if (!ent.djEnabled) {
          ent.djEnabled = true;
        }
        const inDetail = st.djDetailIdx >= 0 && st.djDetailIdx < pedals.length;
        const pedal = inDetail ? pedals[st.djDetailIdx] : pedals[idx];
        const spec = inDetail ? (pedal && pedal.params && pedal.params[idx]) : (pedal && pedal.params && pedal.params[0]);
        if (spec) {
          if (spec.bool) {
            if (spec.action === 'drop' && typeof HX.djArmDrop === 'function') {
              if (u >= 0.5) HX.djArmDrop();
            } else {
              ent[spec.k] = u >= 0.5;
            }
          } else if (Array.isArray(spec.opts) && spec.opts.length) {
            const oi = Math.min(spec.opts.length - 1, Math.floor(u * spec.opts.length));
            ent[spec.k] = spec.opts[oi];
          } else {
            const lo = Number(spec.min != null ? spec.min : 0);
            const hi = Number(spec.max != null ? spec.max : 1);
            ent[spec.k] = Math.round(clamp(lo + u * (hi - lo), lo, hi) * 1000) / 1000;
            if (ent.knobEnabled && ent.knobEnabled[pedal.key] === false) {
              ent.knobEnabled[pedal.key] = true;
            }
          }
          if (typeof HX.djPushState === 'function') HX.djPushState();
          if (typeof HX.djSyncDial === 'function') HX.djSyncDial(spec.k, ent[spec.k]);
        }
      }
      return;
    }

    if (st.mode === 'mixer') {
      const tracks = typeof HX.allTracks === 'function' ? HX.allTracks() : [];
      const tr = tracks[idx];
      if (tr) {
        const nv = clamp(-60 + u * 66, -60, 6);
        if (typeof HX.live === 'function') HX.live({ trackId: tr.id, param: 'fader' }, nv);
        else tr.faderDb = nv;
      }
      return;
    }

    if (st.mode === 'modular') {
      const ma = HX.modularAudio;
      const modSpec = ma && ma.MODULES && ma.MODULES[st.selectedModularMod];
      const p = modSpec && modSpec.params && modSpec.params[st.bank * 8 + idx];
      if (ma && p && typeof ma.setParam === 'function') {
        const nv = clamp(Number(p.min) + u * (Number(p.max) - Number(p.min)), p.min, p.max);
        ma.setParam(st.selectedModularMod, p.id, nv);
      }
      return;
    }

    if (st.mode === 'review') {
      if (idx === 0) {
        st.review.amount = Math.round(u * 100);
        apiPost('/api/daw/push/review', { amount: st.review.amount });
      } else if (idx === 1 && st.review.findings.length) {
        st.review.index = Math.min(st.review.findings.length - 1, Math.floor(u * st.review.findings.length));
        apiPost('/api/daw/push/review', { index: st.review.index });
      }
      return;
    }

    if (st.mode === 'drummer') {
      const keys = ['swing', 'humanize', 'groove_lock', 'velocity', 'kick_punch', 'hat_groove', 'kit_drive'];
      if (idx < keys.length) {
        const k = keys[idx];
        const hi = k === 'swing' ? 75 : (k === 'velocity' ? 127 : 100);
        st.drummer[k] = Math.round(u * hi * 10) / 10;
        apiPost('/api/daw/push/drummer', { [k]: st.drummer[k] });
      }
      return;
    }

    if (st.mode === 'morph') {
      if (idx === 0) st.morph.x = u;
      if (idx === 1) st.morph.y = u;
      if (idx === 2) st.morph.z = u;
      applyMorphToDj();
      apiPost('/api/daw/push/morph', st.morph);
      return;
    }

    // Default: Pedalboard / Device Mode
    const track = getActiveTrack();
    const devices = (track && Array.isArray(track.devices)) ? track.devices : [];
    const di = clamp(st.selectedDeviceIdx, 0, Math.max(0, devices.length - 1));
    const d = devices[di];
    if (!d || !Array.isArray(d.params)) return;
    const pi = st.bank * 8 + idx;
    const p = d.params[pi];
    if (!p) return;
    const lo = Number(p.min != null ? p.min : 0);
    const hi = Number(p.max != null ? p.max : 1);
    const nv = Math.round(clamp(lo + u * (hi - lo), lo, hi) * 1000) / 1000;
    const op = Object.assign({ trackId: track.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
    if (typeof HX.live === 'function') HX.live(op, nv);
    else if (typeof HX.edit === 'function') HX.edit(op, nv, d.name + ' ' + p.n);
    else p.v = nv;
  }

  function applyExternalKnobEvent(ev) {
    if (!ev || typeof ev !== 'object') return;
    const rawCcVal = ev.raw_value != null ? Number(ev.raw_value)
      : (ev.raw != null ? Number(ev.raw) : (ev.value != null && Number(ev.value) > 1 ? Math.round(Number(ev.value)) : null));
    const resolvedTarget = ev.target || (ev.mapped && ev.mapped.target) || null;
    st.externalMidi.lastEvent = {
      controller: String(ev.controller || ev.port || ev.source || 'External MIDI'),
      channel: ev.channel != null ? Number(ev.channel) : 0,
      cc: ev.cc != null ? Number(ev.cc) : null,
      raw: rawCcVal,
      value: ev.value != null ? Number(ev.value) : null,
      target: resolvedTarget,
      ts: Date.now(),
    };
    if (ev.learned) {
      st.externalMidi.learn_active = false;
      st.externalMidi.mode = 'auto';
      st.options.external_mode = 'auto';
      st.pedalboard.ext_knobs = 'auto';
      if (st.showMappings) updateExternalLearnUI();
    }
    if (st.showMappings) updateExternalCcBadge();

    // Unmapped raw external_cc only updates the live CC badge unless it explicitly names a target/encoder
    if (ev.kind === 'external_cc' && !resolvedTarget && ev.encoder == null) {
      return;
    }

    // Determine whether this event carries an absolute 0..1 value or relative delta
    const hasDelta = typeof ev.delta === 'number' && Number.isFinite(ev.delta);
    const forceRel = ev.relative === true || ev.is_relative === true || ev.absolute === false || ev.mode === 'relative';
    const forceAbs = ev.absolute === true || ev.mode === 'absolute' || typeof ev.norm === 'number' || typeof ev.value_norm === 'number';
    let useAbs = false;
    let absVal = 0.5;
    let relDelta = 0;

    if (forceRel && hasDelta) {
      useAbs = false;
      relDelta = ev.delta;
    } else if (forceAbs) {
      useAbs = true;
      const rawV = typeof ev.norm === 'number' ? ev.norm : (typeof ev.value_norm === 'number' ? ev.value_norm : Number(ev.value));
      absVal = rawV > 1 ? clamp(rawV / 127, 0, 1) : clamp(rawV, 0, 1);
    } else if (hasDelta) {
      useAbs = false;
      relDelta = ev.delta;
    } else if (typeof ev.value === 'number' && Number.isFinite(ev.value)) {
      useAbs = true;
      absVal = ev.value > 1 ? clamp(ev.value / 127, 0, 1) : clamp(ev.value, 0, 1);
    } else {
      return;
    }

    const target = String(resolvedTarget || '').toLowerCase();
    if (target === 'crossfader') {
      const curXf = (HX.djHardware && typeof HX.djHardware.getState === 'function')
        ? Number((HX.djHardware.getState() || {}).crossfader || 0)
        : Number(st.touchStrip.value || 0);
      const nextXf = useAbs ? (absVal * 2 - 1) : clamp(curXf + relDelta * 2, -1, 1);
      if (HX.djHardware && typeof HX.djHardware.setState === 'function') {
        HX.djHardware.setState({ crossfader: nextXf });
      }
      st.touchStrip.value = nextXf;
      syncTouchStripUI();
      renderNow(true);
      return;
    }

    if (target === 'dj_filter') {
      if (HX.djState) {
        const curF = Number(HX.djState.filter_pos || 0);
        HX.djState.filter_pos = useAbs ? (absVal * 2 - 1) : clamp(curF + relDelta * 2, -1, 1);
        if (typeof HX.renderDj === 'function') HX.renderDj();
      }
      renderNow(true);
      return;
    }

    if (target === 'looper_slot' || /^looper_[0-7]$/.test(target)) {
      const slotIdx = /^looper_([0-7])$/.test(target)
        ? parseInt(target.slice(7), 10)
        : clamp(ev.slot != null ? ev.slot : st.looper.selected_slot, 0, 7);
      const slot = st.looper.slots[slotIdx];
      if (slot) {
        const prevL = slot.level != null ? slot.level : 0.85;
        const nextL = useAbs ? absVal : clamp(prevL + relDelta, 0, 1);
        slot.level = nextL;
        if (HX.looperAudio && typeof HX.looperAudio.setLevel === 'function') HX.looperAudio.setLevel(slotIdx, nextL);
        apiPost('/api/daw/push/looper', { action: 'level', slot: slotIdx, delta: nextL - prevL, level: nextL });
      }
      renderNow(true);
      return;
    }

    // Encoder target (encoder_0..encoder_7 or active encoder index)
    let encIdx = 0;
    const m = /^encoder_([0-7])$/.exec(target);
    if (m) encIdx = parseInt(m[1], 10);
    else if (ev.encoder != null) encIdx = clamp(ev.encoder, 0, 7);

    if (useAbs) applyEncoderAbsolute(encIdx, absVal);
    else applyEncoderDelta(encIdx, relDelta);
    renderNow(true);
  }

  function reorderSelectedDevice(dir) {
    const track = getActiveTrack();
    if (!track || !Array.isArray(track.devices) || track.devices.length < 2) return;
    const from = clamp(st.selectedDeviceIdx, 0, track.devices.length - 1);
    const to = clamp(from + (dir > 0 ? 1 : -1), 0, track.devices.length - 1);
    if (from === to) return;
    const item = track.devices.splice(from, 1)[0];
    track.devices.splice(to, 0, item);
    st.selectedDeviceIdx = to;
    if (typeof HX.emit === 'function') HX.emit('devices', track.id);
    if (HX.toast) HX.toast('Moved ' + (item.name || 'device') + ' → Slot ' + (to + 1), 1200);
    renderNow(true);
  }

  function applyMorphToDj() {
    if (HX.djState) {
      HX.djState.filter_pos = Math.round((st.morph.x * 2 - 1) * 100) / 100;
      HX.djState.washout = Math.round(st.morph.y * 100) / 100;
      HX.djState.reverb_mix = Math.round(st.morph.y * 0.85 * 100) / 100;
      HX.djState.filter_res = Math.round(st.morph.z * 0.78 * 100) / 100;
      HX.djState.saturation = Math.round(st.morph.z * 0.65 * 100) / 100;
      if (typeof HX.renderDj === 'function') HX.renderDj();
    }
  }

  function setTouchStripValue(normVal, touched) {
    const cfg = TOUCH_STRIP_ROLES[st.mode] || TOUCH_STRIP_ROLES.pedalboard;
    st.touchStrip.role = cfg.role;
    st.touchStrip.label = cfg.label;
    st.touchStrip.bipolar = cfg.bipolar;
    if (typeof touched === 'boolean') st.touchStrip.touched = touched;
    st.touchStrip.value = cfg.bipolar ? clamp(normVal, -1, 1) : clamp(normVal, 0, 1);
    if (cfg.role === 'crossfader' && HX.djHardware && typeof HX.djHardware.setState === 'function') {
      HX.djHardware.setState({ crossfader: st.touchStrip.value });
    } else if (cfg.role === 'master_filter' && HX.djState) {
      HX.djState.filter_pos = st.touchStrip.value;
    } else if (cfg.role === 'fx_morph_z') {
      st.morph.z = st.touchStrip.value;
      applyMorphToDj();
    } else if (cfg.role === 'review_amount') {
      st.review.amount = Math.round(st.touchStrip.value * 100);
    } else if (cfg.role === 'repeat_swing') {
      st.drummer.swing = Math.round(st.touchStrip.value * 75);
    } else if (cfg.role === 'viz_hue' || cfg.role === 'hue_shift') {
      st.visualizer.hue_shift = Math.round(clamp(st.touchStrip.value, 0, 1) * 1000) / 1000;
      postVisualizerState();
    }
    syncTouchStripUI();
    apiPost('/api/daw/push/touchstrip', { value: st.touchStrip.value, touched: st.touchStrip.touched });
    renderNow(true);
  }

  function syncTouchStripUI() {
    const cfg = TOUCH_STRIP_ROLES[st.mode] || TOUCH_STRIP_ROLES.pedalboard;
    if (stripLblEl) stripLblEl.textContent = cfg.label;
    if (stripFillEl) {
      const pct = cfg.bipolar ? ((st.touchStrip.value + 1) * 50) : (st.touchStrip.value * 100);
      stripFillEl.style.height = clamp(pct, 2, 100).toFixed(1) + '%';
    }
  }

  function toggleSelectedDeviceBypass(explicitIdx) {
    const track = getActiveTrack();
    const devices = (track && Array.isArray(track.devices)) ? track.devices : [];
    const di = clamp(explicitIdx != null ? explicitIdx : st.selectedDeviceIdx, 0, Math.max(0, devices.length - 1));
    const d = devices[di];
    if (!d) return;
    const next = d.on === false;
    const op = Object.assign({ trackId: track.id, param: 'devOn', key: di }, d.real ? { pluginIndex: d.index } : null);
    if (typeof HX.edit === 'function') HX.edit(op, next, (next ? 'Enable ' : 'Bypass ') + d.name);
    else d.on = next;
    if (typeof HX.emit === 'function') HX.emit('devices', track.id);
    renderNow(true);
  }

  function getSessionTracks() {
    const sess = HX.S && HX.S.session;
    if (sess && Array.isArray(sess.tracks) && sess.tracks.length) {
      return sess.tracks.filter((t) => t && !t.isMaster && !t.isReturn);
    }
    const all = typeof HX.allTracks === 'function' ? HX.allTracks() : [];
    return all.filter((t) => t && !t.isMaster && !t.isReturn);
  }

  function hexToRgbTriplet(hex) {
    const s = String(hex || '').trim();
    const m = /^#?([0-9a-f]{6})$/i.exec(s);
    if (!m) return null;
    const n = parseInt(m[1], 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }

  function getSessionSlotInfo(tr, slotIdx) {
    if (!tr) return { empty: true, state: 'empty', name: '', color: null };
    const cueSlot = (HX.cues && typeof HX.cues.slot === 'function') ? HX.cues.slot(tr.id, slotIdx) : null;
    const launched = HX.S && HX.S.launched && HX.S.launched[tr.id];
    const isLaunchedPlaying = !!(launched && Number(launched.slot) === slotIdx && !launched.queued);
    const isLaunchedQueued = !!(launched && Number(launched.slot) === slotIdx && launched.queued);
    if (cueSlot) {
      const empty = !!cueSlot.empty;
      let state = String(cueSlot.state || (empty ? 'empty' : 'stopped')).toLowerCase();
      if (isLaunchedPlaying && state !== 'recording') state = 'playing';
      else if (isLaunchedQueued && state === 'stopped') state = 'queued';
      return {
        empty,
        state,
        name: String(cueSlot.name || ''),
        color: cueSlot.color || tr.color || null,
      };
    }
    const sc = HX.S && Array.isArray(HX.S.scenes) ? HX.S.scenes[slotIdx] : null;
    const cell = sc && sc.cells ? sc.cells[tr.id] : null;
    if (cell) {
      return {
        empty: false,
        state: isLaunchedPlaying ? 'playing' : (isLaunchedQueued ? 'queued' : 'stopped'),
        name: String(cell.name || ''),
        color: cell.color || tr.color || null,
      };
    }
    return { empty: true, state: 'empty', name: '', color: tr.color || null };
  }

  function handleSessionPad(row, col, pressed) {
    const tracks = getSessionTracks();
    const tr = tracks[col];
    if (!tr) return;
    const slotIdx = 7 - clamp(row, 0, 7);
    if (!pressed) {
      if (HX.launch && typeof HX.launch.triggerSlotUp === 'function') {
        HX.launch.triggerSlotUp(tr.id, slotIdx, { source: 'push3' });
      }
      return;
    }
    const info = getSessionSlotInfo(tr, slotIdx);
    if (info.state === 'playing' || info.state === 'queued' || info.state === 'recording') {
      if (typeof HX.stopTrackClip === 'function') HX.stopTrackClip(tr.id);
      else if (HX.mcp && HX.mcp.connected) HX.mcp.call('cue_stop', { track_id: tr.id }).catch(() => {});
    } else if (info.empty) {
      if (tr.arm) {
        if (HX.launch && typeof HX.launch.recordSlot === 'function') {
          HX.launch.recordSlot(tr.id, slotIdx);
        } else if (HX.mcp && HX.mcp.connected) {
          HX.mcp.call('cue_record_arm', { track_id: tr.id, slot: slotIdx }).catch(() => {});
        }
      } else {
        if (typeof HX.stopTrackClip === 'function') HX.stopTrackClip(tr.id);
        else if (HX.mcp && HX.mcp.connected) HX.mcp.call('cue_stop', { track_id: tr.id }).catch(() => {});
      }
    } else {
      if (HX.launch && typeof HX.launch.triggerSlotDown === 'function') {
        HX.launch.triggerSlotDown(tr.id, slotIdx, { source: 'push3' });
      } else if (typeof HX.launch === 'function') {
        HX.launch(tr.id, slotIdx);
      } else if (HX.mcp && HX.mcp.connected) {
        HX.mcp.call('cue_launch', { track_id: tr.id, slot: slotIdx }).catch(() => {});
      }
    }
    if (st.showPads) renderPadMatrix();
    renderNow(true);
  }

  function handleMixerPad(row, col, pressed) {
    if (!pressed) return;
    const tracks = getSessionTracks();
    const tr = tracks[col];
    if (!tr) return;
    if (row === 7) {
      if (typeof HX.select === 'function') HX.select(tr.id);
    } else if (row === 2) {
      const next = !tr.mute;
      if (typeof HX.edit === 'function') HX.edit({ trackId: tr.id, param: 'mute' }, next, (next ? 'Mute ' : 'Unmute ') + tr.name);
      else tr.mute = next;
    } else if (row === 1) {
      if (typeof HX.soloTrack === 'function') HX.soloTrack(tr, false);
      else if (typeof HX.edit === 'function') HX.edit({ trackId: tr.id, param: 'solo' }, !tr.solo, (tr.solo ? 'Unsolo ' : 'Solo ') + tr.name);
      else tr.solo = !tr.solo;
    } else if (row === 0) {
      const next = !tr.arm;
      if (typeof HX.edit === 'function') HX.edit({ trackId: tr.id, param: 'arm' }, next, (next ? 'Arm ' : 'Disarm ') + tr.name);
      else tr.arm = next;
    }
    if (st.showPads) renderPadMatrix();
    renderNow(true);
  }

  function handlePadInteraction(row, col, pressed) {
    // Looper Row 7 uses tap / double-tap (<=320ms) / hold-to-clear (>=650ms) state machine
    if (st.mode === 'looper' && row === 7) {
      handleLooperSlotPress(col, pressed);
      return;
    }

    // Rainbow Visualizer mode spawns interactive ripple on press
    if (st.mode === 'visualizer') {
      if (pressed) {
        spawnVisualizerRipple(row, col);
        postVisualizerState({ action: 'ripple', row, col, ripple: { row, col, ts: Date.now() } });
        apiPost('/api/daw/push/input', { kind: 'pad', row, col, pressed: true, velocity: 115 });
        renderNow(true);
      }
      return;
    }

    apiPost('/api/daw/push/input', { kind: 'pad', row, col, pressed, velocity: pressed ? 110 : 0 }).then((res) => {
      if (res && res.status) ingestServerStatus(res.status);
    });

    if (st.mode === 'dj') {
      const row7Ids = ['roll_4', 'roll_8', 'roll_16', 'roll_32', 'brake', 'backspin', 'echo_out', 'riser'];
      const row6Ids = ['filter_lp', 'filter_hp', 'tape_stop', 'stutter_8t', 'dub_throw', 'washout_hold', 'phaser_jet', 'trance_gate'];
      if (row === 7 || row === 6) {
        const fxId = row === 7 ? row7Ids[col] : row6Ids[col];
        if (pressed) st.activeDjFx.add(fxId);
        else st.activeDjFx.delete(fxId);
        if (row === 7 && HX.djState) {
          HX.djState.activePad = pressed ? fxId : null;
          if (typeof HX.renderDj === 'function') HX.renderDj();
        }
      } else if (pressed && row === 5 && HX.djHardware && typeof HX.djHardware.triggerHotCue === 'function') {
        HX.djHardware.triggerHotCue(col < 4 ? 'A' : 'B', col % 4);
      } else if (pressed && row === 3 && HX.djState) {
        if (col === 0) HX.djState.kill_low = !HX.djState.kill_low;
        if (col === 1) HX.djState.kill_mid = !HX.djState.kill_mid;
        if (col === 2) HX.djState.kill_high = !HX.djState.kill_high;
        if (col === 3) HX.djState.keep_lows = !HX.djState.keep_lows;
        if (typeof HX.renderDj === 'function') HX.renderDj();
      } else if (pressed && row === 0 && HX.djHardware) {
        if (col === 0 && HX.djHardware.togglePlay) HX.djHardware.togglePlay('A');
        if (col === 4 && HX.djHardware.togglePlay) HX.djHardware.togglePlay('B');
      }
      renderNow(true);
      return;
    }

    if (st.mode === 'looper' && pressed) {
      const slotIdx = visibleLooperSlot(col);
      const slot = st.looper.slots[slotIdx];
      lastLocalLooperActionMs = Date.now();
      if (row === 6 && slot) {
        if (HX.looperAudio && typeof HX.looperAudio.arm === 'function') { HX.looperAudio.arm(slotIdx); syncLooperFromAudioEngine(); }
        else slot.state = 'armed';
        st.looper.selected_slot = slotIdx;
      } else if (row === 5 && slot && slot.has_audio) {
        if (HX.looperAudio && typeof HX.looperAudio.toggleMute === 'function') { HX.looperAudio.toggleMute(slotIdx); syncLooperFromAudioEngine(); }
        else slot.state = slot.state === 'muted' ? 'playing' : 'muted';
      } else if (row === 4) {
        // Row 4 matches Push 3 hardware & Companion matrix: 1B | 2B | 4B | 8B | CLR SEL | UNDO | METRO | STOP ALL
        const bars = [1, 2, 4, 8];
        if (col < 4) {
          st.looper.default_bars = bars[col];
          if (HX.looperAudio && typeof HX.looperAudio.setBars === 'function') HX.looperAudio.setBars(bars[col]);
        } else if (col === 4) {
          triggerLooperClear(clamp(st.looper.selected_slot || 0, 0, maxLooperSlotIdx()));
          return;
        } else if (col === 5) {
          if (HX.looperAudio && typeof HX.looperAudio.undo === 'function') { HX.looperAudio.undo(); syncLooperFromAudioEngine(); }
        } else if (col === 6) {
          if (HX.looperAudio && typeof HX.looperAudio.toggleMetronome === 'function') { HX.looperAudio.toggleMetronome(); syncLooperFromAudioEngine(); }
          else if (typeof HX.toggleMetro === 'function') HX.toggleMetro();
        } else if (col === 7) {
          if (HX.looperAudio && typeof HX.looperAudio.stopAll === 'function') { HX.looperAudio.stopAll(); syncLooperFromAudioEngine(); }
          else st.looper.slots.forEach((s) => { if (s.has_audio) s.state = 'stopped'; });
        }
      }
      renderNow(true);
      return;
    }

    if (st.mode === 'modular' && pressed && HX.modularAudio) {
      if (row === 5 && col < 4 && typeof HX.modularAudio.triggerDrum === 'function') {
        HX.modularAudio.triggerDrum(['kick', 'snare', 'hat', 'perc'][col], 0.9);
      } else if (row < 4 && typeof HX.modularAudio.noteOn === 'function') {
        const note = 48 + row * 5 + col;
        HX.modularAudio.noteOn(note, 0.85);
        setTimeout(() => HX.modularAudio.noteOff && HX.modularAudio.noteOff(note), 240);
      }
    }

    if (st.mode === 'morph') {
      st.morph.x = clamp(col / 7, 0, 1);
      st.morph.y = clamp(row / 7, 0, 1);
      st.morph.z = pressed ? 0.85 : 0;
      st.morph.active = !!pressed;
      applyMorphToDj();
      renderNow(true);
      return;
    }

    if (st.mode === 'review' && pressed) {
      const cur = st.review.findings[st.review.index];
      if (row >= 5 && col <= 1) st.review.ab_bypass = !st.review.ab_bypass;
      else if (row >= 5 && col >= 2 && col <= 4 && cur) cur.decision = 'approved';
      else if (row >= 5 && col >= 5 && cur) cur.decision = 'declined';
      else if (row === 3 && col < st.review.findings.length) st.review.index = col;
      renderNow(true);
      return;
    }

    if (st.mode === 'drummer' && pressed) {
      if (row === 7 || row === 6) {
        const si = (row === 7 ? 0 : 8) + col;
        st.drummer.steps[si] = ((st.drummer.steps[si] || 0) + 1) % 3;
      } else if (row < 4 && col < 4 && HX.modularAudio && typeof HX.modularAudio.triggerDrum === 'function') {
        HX.modularAudio.triggerDrum(['kick', 'snare', 'hat', 'perc'][col % 4], 0.9);
      } else if (row < 4 && col >= 4 && HX.modularAudio && typeof HX.modularAudio.noteOn === 'function') {
        const base = 57;
        [0, 3, 7].forEach((iv) => {
          HX.modularAudio.noteOn(base + iv, 0.72);
          setTimeout(() => HX.modularAudio.noteOff && HX.modularAudio.noteOff(base + iv), 340);
        });
      }
      renderNow(true);
      return;
    }

    if (st.mode === 'session') {
      handleSessionPad(row, col, pressed);
      return;
    }

    if (st.mode === 'mixer') {
      handleMixerPad(row, col, pressed);
      return;
    }

    if (st.mode === 'pedalboard' && pressed && row === 7) {
      st.selectedDeviceIdx = col;
      renderNow(true);
    } else if (st.mode === 'pedalboard' && pressed && row === 6 && col === st.selectedDeviceIdx) {
      toggleSelectedDeviceBypass();
    }
  }

  /* ── Controller Auto-Detection Normalization ── */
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

    const rawList = Array.isArray(data.controllers)
      ? data.controllers
      : (data.external && Array.isArray(data.external.controllers) ? data.external.controllers : null);

    if (rawList) {
      for (let i = 0; i < rawList.length; i++) {
        const item = rawList[i];
        if (typeof item === 'string') pushItem(item, true, 'midi');
        else if (item && typeof item === 'object') {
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
            const portName = String(data.midi.all_inputs[i] || '');
            const low = portName.toLowerCase();
            const kind = low.includes('port 3') ? 'ext_port' : (low.includes('push') ? 'push' : 'external');
            pushItem(portName, true, kind);
          }
        }
        if (Array.isArray(data.midi.external_inputs)) {
          for (let i = 0; i < data.midi.external_inputs.length; i++) {
            pushItem(data.midi.external_inputs[i], true, 'external');
          }
        }
      }
    }
    return out;
  }

  /* ── Full Ableton-Live-Parity Physical Button Dispatch ── */
  function handleHardwareButton(ev) {
    if (!ev || ev.pressed === false) return;
    const btn = String(ev.button || '').toLowerCase();
    if (!btn) return;

    if (btn === 'play') {
      if (st.mode === 'looper' && HX.looperAudio && typeof HX.looperAudio.getState === 'function') {
        const ls = HX.looperAudio.getState();
        const recIdx = ls && Array.isArray(ls.slots)
          ? ls.slots.findIndex((sl) => sl && (sl.state === 'recording' || sl.state === 'overdubbing'))
          : -1;
        if (recIdx >= 0 && typeof HX.looperAudio.tap === 'function') {
          HX.looperAudio.tap(recIdx);
          syncLooperFromAudioEngine();
          renderNow(true);
          if (HX.toast) HX.toast('Loop L' + (recIdx + 1) + ' playing', 1400);
          return;
        }
        const hasPlaying = ls && Array.isArray(ls.slots) && ls.slots.some((sl) => sl && sl.state === 'playing');
        const hasStopped = ls && Array.isArray(ls.slots) && ls.slots.some((sl) => sl && sl.has_audio && (sl.state === 'stopped' || sl.state === 'muted'));
        if (hasPlaying && typeof HX.looperAudio.stopAll === 'function') {
          HX.looperAudio.stopAll();
          syncLooperFromAudioEngine();
          renderNow(true);
          return;
        }
        if (hasStopped && typeof HX.looperAudio.tap === 'function') {
          ls.slots.forEach((sl) => { if (sl && sl.has_audio && sl.state === 'stopped') HX.looperAudio.tap(sl.slot); });
          syncLooperFromAudioEngine();
          renderNow(true);
          return;
        }
      }
      if (typeof HX.toggle === 'function') HX.toggle();
      else if (HX.T && typeof HX.T.toggle === 'function') HX.T.toggle();
      return;
    }
    if (btn === 'record') {
      if (st.mode === 'looper' && HX.looperAudio && typeof HX.looperAudio.toggleRecord === 'function') {
        const res = HX.looperAudio.toggleRecord();
        syncLooperFromAudioEngine();
        renderNow(true);
        if (HX.toast) {
          if (res.action === 'armed') HX.toast('Loop L' + (res.slot + 1) + ' ARMED — hit any Drum or Synth pad to start recording', 2400);
          else if (res.action === 'disarmed') HX.toast('Loop L' + (res.slot + 1) + ' disarmed', 1400);
          else HX.toast('Loop L' + (res.slot + 1) + ' playing', 1400);
        }
        return;
      }
      if (typeof HX.toggleRec === 'function') HX.toggleRec();
      return;
    }
    if (btn === 'metronome') {
      if (typeof HX.toggleMetro === 'function') HX.toggleMetro();
      return;
    }
    if (btn === 'tap_tempo') {
      const tapEl = document.getElementById('btnTap');
      if (tapEl) tapEl.click();
      return;
    }
    if (btn === 'undo') {
      if (st.mode === 'looper') {
        if (HX.looperAudio && typeof HX.looperAudio.undo === 'function') {
          HX.looperAudio.undo();
          syncLooperFromAudioEngine();
        }
      } else if (typeof HX.undo === 'function') {
        HX.undo();
      }
      return;
    }
    if (btn === 'duplicate') {
      const dupEl = document.getElementById('btnEditDuplicate');
      if (dupEl) dupEl.click();
      else if (typeof HX.duplicateClip === 'function') HX.duplicateClip();
      return;
    }
    if (btn === 'delete') {
      const delEl = document.getElementById('btnEditDelete');
      if (delEl) delEl.click();
      return;
    }
    if (btn === 'capture') {
      if (HX.captureMidi && typeof HX.captureMidi.capture === 'function') {
        HX.captureMidi.capture({ autoCreateMidiTrack: true });
        return;
      }
      const capEl = document.getElementById('btnCaptureMidi');
      if (capEl) capEl.click();
      return;
    }
    if (btn === 'automation') {
      if (typeof HX.toggleAutoArm === 'function') HX.toggleAutoArm();
      return;
    }
    if (btn === 'mute') {
      const tr = getActiveTrack();
      if (tr && !tr.isMaster && typeof HX.edit === 'function') {
        HX.edit({ trackId: tr.id, param: 'mute' }, !tr.mute, (tr.mute ? 'Unmute ' : 'Mute ') + tr.name);
      }
      return;
    }
    if (btn === 'solo') {
      const tr = getActiveTrack();
      if (tr && !tr.isMaster && typeof HX.edit === 'function') {
        HX.edit({ trackId: tr.id, param: 'solo' }, !tr.solo, (tr.solo ? 'Unsolo ' : 'Solo ') + tr.name);
      }
      return;
    }
    if (btn === 'left' || btn === 'up') {
      navigateTrack(-1);
      return;
    }
    if (btn === 'right' || btn === 'down') {
      navigateTrack(1);
      return;
    }
    if (btn === 'add_track') {
      if (typeof HX.addTrack === 'function') HX.addTrack('audio');
      return;
    }
    if (btn === 'browse' || btn === 'add_device') {
      if (typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
      return;
    }
    if (btn === 'setup') {
      setOptionsOpen(!st.pedalboard.options_open);
      return;
    }
    if (btn === 'clip' || btn === 'layout') {
      if (st.mode === 'pedalboard') cyclePedalboardView();
      return;
    }
    if (btn === 'page_left') {
      if (st.mode === 'looper') {
        pageLooper(-1);
        return;
      }
      st.bank = Math.max(0, st.bank - 1);
      return;
    }
    if (btn === 'page_right') {
      if (st.mode === 'looper') {
        pageLooper(1);
        return;
      }
      st.bank = Math.min(7, st.bank + 1);
      return;
    }
    const sceneMatch = /^scene_([1-8])$/.exec(btn);
    if (sceneMatch && typeof HX.launchScene === 'function') {
      HX.launchScene(parseInt(sceneMatch[1], 10) - 1);
    }
  }

  /* ── Layout Switcher, Drum Pad Hold Editor, MPE Synth & Live Rig Helpers ── */
  function deriveLooperSublayout(layoutName) {
    const l = String(layoutName || '').toLowerCase();
    if (l === 'looper_drums') return 'drums';
    if (l === 'looper_synth') return 'synth';
    if (l === 'looper_pure') return 'pure';
    return null;
  }

  function deriveModeFromLayout(layoutName) {
    const l = String(layoutName || '').toLowerCase();
    if (l === 'looper_drums' || l === 'looper_synth' || l === 'looper_pure' || l === 'looper') return 'looper';
    if (l === 'mpe_synth' || l === 'mpe') return 'mpe';
    if (MODES.some((m) => m.id === l)) return l;
    return null;
  }

  function emitDrumEditorUpdate() {
    if (typeof HX.emit === 'function') {
      try {
        HX.emit('push3_drum_editor', Object.assign({}, st.drumEditor, { params: Object.assign({}, st.drumEditor.params) }));
      } catch (_) {}
    }
  }

  function setPushLayout(layout, sublayout) {
    const l = String(layout || 'pedalboard').toLowerCase().trim();
    st.layout = l;
    const derivedSub = sublayout || deriveLooperSublayout(l);
    if (derivedSub && (derivedSub === 'drums' || derivedSub === 'synth' || derivedSub === 'pure')) {
      st.looperSublayout = derivedSub;
    }
    const mappedMode = deriveModeFromLayout(l);
    if (mappedMode && mappedMode !== st.mode) {
      st.mode = mappedMode;
      st.bank = 0;
      syncModeButtons();
    }
    apiPost('/api/daw/push/layout', { layout: st.layout, looper_sublayout: st.looperSublayout }).then((res) => {
      if (res && typeof res === 'object') {
        const payload = (res.status && typeof res.status === 'object') ? res.status : res;
        ingestServerStatus(payload);
      }
    });
    if (typeof HX.emit === 'function') {
      try { HX.emit('push3_layout', { layout: st.layout, looper_sublayout: st.looperSublayout, mode: st.mode }); } catch (_) {}
    }
    renderNow(true);
    return st.layout;
  }

  function getLayout() {
    return st.layout;
  }

  function openDrumEditor(padId, padLabel, opts) {
    const o = opts && typeof opts === 'object' ? opts : {};
    const id = padId != null ? padId : st.drumEditor.pad_id;
    st.drumEditor = {
      active: true,
      pad_id: id,
      pad_label: String(padLabel || o.pad_label || id || ''),
      page: o.page != null ? clamp(Math.round(o.page), 0, 3) : 0,
      kit: String(o.kit || st.drumEditor.kit || 'modern_club'),
      params: Object.assign({}, (o.params && typeof o.params === 'object') ? o.params : st.drumEditor.params),
    };
    apiPost('/api/daw/push/drum_editor', {
      action: 'open',
      pad_id: st.drumEditor.pad_id,
      pad_label: st.drumEditor.pad_label,
      page: st.drumEditor.page,
      kit: st.drumEditor.kit,
    });
    renderNow(true);
    emitDrumEditorUpdate();
    return Object.assign({}, st.drumEditor, { params: Object.assign({}, st.drumEditor.params) });
  }

  function closeDrumEditor() {
    st.drumEditor.active = false;
    apiPost('/api/daw/push/drum_editor', { action: 'close' });
    renderNow(true);
    emitDrumEditorUpdate();
    return Object.assign({}, st.drumEditor, { params: Object.assign({}, st.drumEditor.params) });
  }

  function setDrumEditorPage(page) {
    st.drumEditor.page = clamp(Math.round(Number(page) || 0), 0, 3);
    apiPost('/api/daw/push/drum_editor', { action: 'page', page: st.drumEditor.page, pad_id: st.drumEditor.pad_id });
    renderNow(true);
    emitDrumEditorUpdate();
    return st.drumEditor.page;
  }

  function setDrumEditorParam(padId, param, value) {
    const pid = padId != null ? padId : st.drumEditor.pad_id;
    if (pid != null) st.drumEditor.pad_id = pid;
    if (param != null) st.drumEditor.params[String(param)] = value;
    if (HX.mpeDrums && typeof HX.mpeDrums.setPadParam === 'function') {
      HX.mpeDrums.setPadParam(pid, param, value);
    }
    apiPost('/api/daw/push/drum_editor', { action: 'param', pad_id: pid, param, value });
    renderNow(true);
    emitDrumEditorUpdate();
    return value;
  }

  function resetDrumPad(padId) {
    const pid = padId != null ? padId : st.drumEditor.pad_id;
    st.drumEditor.params = {};
    if (HX.mpeDrums && typeof HX.mpeDrums.resetPadParams === 'function') {
      HX.mpeDrums.resetPadParams(pid);
    } else if (HX.mpeDrums && typeof HX.mpeDrums.resetPad === 'function') {
      HX.mpeDrums.resetPad(pid);
    }
    apiPost('/api/daw/push/drum_editor', { action: 'reset', pad_id: pid });
    renderNow(true);
    emitDrumEditorUpdate();
    return true;
  }

  function setSynthPatch(patchId, patchName, category) {
    if (patchId != null) st.synth.patch_id = String(patchId);
    if (patchName != null) st.synth.patch_name = String(patchName);
    if (category != null) st.synth.category = String(category);
    if (HX.mpeSynth && typeof HX.mpeSynth.selectPatch === 'function') {
      HX.mpeSynth.selectPatch(st.synth.patch_id);
    } else if (HX.mpeSynth && typeof HX.mpeSynth.setPatch === 'function') {
      HX.mpeSynth.setPatch(st.synth.patch_id);
    } else if (HX.looperAudio && typeof HX.looperAudio.setSynthPatch === 'function') {
      HX.looperAudio.setSynthPatch(st.synth.patch_id);
    }
    apiPost('/api/daw/push/synth', {
      action: 'patch',
      patch_id: st.synth.patch_id,
      patch_name: st.synth.patch_name,
      category: st.synth.category,
    });
    renderNow(true);
    return Object.assign({}, st.synth);
  }

  function selectSynthCategory(category) {
    if (category != null) st.synth.category = String(category);
    if (HX.mpeSynth && typeof HX.mpeSynth.selectCategory === 'function') {
      HX.mpeSynth.selectCategory(st.synth.category);
    }
    apiPost('/api/daw/push/synth', { action: 'category', category: st.synth.category });
    renderNow(true);
    return st.synth.category;
  }

  function setSynthScale(root, scale, inKey) {
    if (root != null) {
      st.synth.root = String(root);
      st.mpe.scale_root = st.synth.root;
    }
    if (scale != null) {
      st.synth.scale = String(scale);
      st.mpe.scale_name = st.synth.scale;
    }
    if (typeof inKey === 'boolean') st.synth.in_key = inKey;
    if (HX.mpeSynth && typeof HX.mpeSynth.setScaleConfig === 'function') {
      HX.mpeSynth.setScaleConfig({ root: st.synth.root, scale: st.synth.scale, inKey: st.synth.in_key });
    } else if (HX.mpeSynth && typeof HX.mpeSynth.setScale === 'function') {
      HX.mpeSynth.setScale(st.synth.root, st.synth.scale, st.synth.in_key);
    }
    apiPost('/api/daw/push/synth', {
      action: 'scale',
      root: st.synth.root,
      scale: st.synth.scale,
      in_key: st.synth.in_key,
    });
    renderNow(true);
    return Object.assign({}, st.synth);
  }

  function setSynthOctave(octave) {
    const oct = clamp(Math.round(Number(octave)), 0, 7);
    st.synth.octave = oct;
    st.mpe.octave = oct;
    if (HX.mpeSynth && typeof HX.mpeSynth.setScaleConfig === 'function') {
      HX.mpeSynth.setScaleConfig({ octave: oct });
    } else if (HX.mpeSynth && typeof HX.mpeSynth.setOctave === 'function') {
      HX.mpeSynth.setOctave(oct);
    }
    apiPost('/api/daw/push/synth', { action: 'octave', octave: oct });
    if (typeof HX.emit === 'function') {
      try { HX.emit('push3_scale_change', Object.assign({}, st.synth)); } catch (_) {}
    }
    renderNow(true);
    return oct;
  }

  function setScaleMenuOpen(open) {
    const next = typeof open === 'boolean' ? open : !st.synth.scale_menu_open;
    st.synth.scale_menu_open = next;
    apiPost('/api/daw/push/synth', { action: 'scale_menu', open: next });
    if (typeof HX.emit === 'function') {
      try { HX.emit('push3_scale_change', Object.assign({}, st.synth)); } catch (_) {}
    }
    renderNow(true);
    return next;
  }

  function pageLooper(dir, opts) {
    const d = Number(dir || 1) >= 0 ? 1 : -1;
    let res = null;
    if (d > 0) {
      const curIn = st.looper.input_source;
      const audioSrc = (opts && opts.inputSource) || (curIn === 'input_2' || curIn === 'stereo_1_2' ? curIn : 'input_1');
      if (HX.looperAudio && typeof HX.looperAudio.pageRight === 'function') {
        res = HX.looperAudio.pageRight({ inputSource: audioSrc });
        syncLooperFromAudioEngine();
      } else {
        if (st.looper.slot_offset + 8 >= st.looper.slots.length && st.looper.slots.length < 32) {
          ensureLooperSlotCount(st.looper.slots.length + 1);
        }
        st.looper.slot_offset = Math.min(Math.max(0, st.looper.slots.length - 8), (st.looper.slot_offset || 0) + 1);
      }
      apiPost('/api/daw/push/looper', { action: 'page_right', input_source: audioSrc }).then((r) => {
        if (r && r.led_grid) { st.ledGrid = r.led_grid; if (st.showPads) renderPadMatrix(); }
      });
      if (res && res.created && HX.toast) {
        const num = (res.newSlot && res.newSlot.slot != null ? res.newSlot.slot : (st.looper.slots.length - 1)) + 1;
        const badge = (res.newSlot && res.newSlot.sourceBadge) || (audioSrc === 'stereo_1_2' ? 'ST 1+2' : (audioSrc === 'input_2' ? 'IN 2' : 'IN 1'));
        HX.toast('Added Loop Track L' + num + ' (' + badge + ' live audio input)', 1800);
      }
    } else {
      if (HX.looperAudio && typeof HX.looperAudio.pageLeft === 'function') {
        res = HX.looperAudio.pageLeft();
        syncLooperFromAudioEngine();
      } else {
        st.looper.slot_offset = Math.max(0, (st.looper.slot_offset || 0) - 1);
      }
      apiPost('/api/daw/push/looper', { action: 'page_left' }).then((r) => {
        if (r && r.led_grid) { st.ledGrid = r.led_grid; if (st.showPads) renderPadMatrix(); }
      });
    }
    if (typeof HX.emit === 'function') {
      try {
        HX.emit('push3_looper_page', {
          direction: d > 0 ? 'right' : 'left',
          slot_offset: st.looper.slot_offset,
          slot_count: st.looper.slots.length,
          selected_slot: st.looper.selected_slot,
          created: !!(res && res.created),
        });
      } catch (_) {}
    }
    renderNow(true);
    return res;
  }

  function setLooperFxMode(mode, toggle, slotIdx) {
    const m = ['none', 'track', 'master'].includes(String(mode || '').toLowerCase()) ? String(mode).toLowerCase() : 'none';
    const nextMode = (toggle && st.looper.fx_mode === m) ? 'none' : m;
    st.looper.fx_mode = nextMode;
    if (slotIdx != null) {
      st.looper.selected_slot = clamp(slotIdx, 0, maxLooperSlotIdx());
      if (HX.looperAudio && typeof HX.looperAudio.setSelectedSlot === 'function') {
        HX.looperAudio.setSelectedSlot(st.looper.selected_slot);
      }
    }
    if (HX.looperAudio && typeof HX.looperAudio.setFxMode === 'function') {
      HX.looperAudio.setFxMode(nextMode, false);
      syncLooperFromAudioEngine();
    }
    const payload = { action: 'set_fx_mode', fx_mode: nextMode };
    if (slotIdx != null) payload.slot = st.looper.selected_slot;
    apiPost('/api/daw/push/looper', payload);
    if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
    renderNow(true);
    return nextMode;
  }

  function setLooperTrackFx(slotIdx, param, val, isDelta) {
    const sIdx = clamp(slotIdx != null ? slotIdx : (st.looper.selected_slot || 0), 0, maxLooperSlotIdx());
    if (HX.looperAudio && typeof HX.looperAudio.setTrackFx === 'function') {
      HX.looperAudio.setTrackFx(sIdx, param, val, !!isDelta);
      syncLooperFromAudioEngine();
    }
    apiPost('/api/daw/push/looper', isDelta
      ? { action: 'track_fx', slot: sIdx, param, delta: val }
      : { action: 'track_fx', slot: sIdx, param, value: val });
    if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
    renderNow(true);
  }

  function setLooperMasterFx(param, val, isDelta) {
    if (HX.looperAudio && typeof HX.looperAudio.setMasterFx === 'function') {
      HX.looperAudio.setMasterFx(param, val, !!isDelta);
      syncLooperFromAudioEngine();
    }
    apiPost('/api/daw/push/looper', isDelta
      ? { action: 'master_fx', param, delta: val }
      : { action: 'master_fx', param, value: val });
    if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
    renderNow(true);
  }

  function toggleLooperFxBypass(scope, slotIdx) {
    const isMaster = scope === 'master' || (scope == null && st.looper.fx_mode === 'master');
    if (isMaster) {
      if (HX.looperAudio && typeof HX.looperAudio.toggleMasterFxBypass === 'function') {
        HX.looperAudio.toggleMasterFxBypass();
        syncLooperFromAudioEngine();
      }
      apiPost('/api/daw/push/looper', { action: 'master_fx_bypass' });
    } else {
      const sIdx = clamp(slotIdx != null ? slotIdx : (st.looper.selected_slot || 0), 0, maxLooperSlotIdx());
      if (HX.looperAudio && typeof HX.looperAudio.toggleTrackFxBypass === 'function') {
        HX.looperAudio.toggleTrackFxBypass(sIdx);
        syncLooperFromAudioEngine();
      }
      apiPost('/api/daw/push/looper', { action: 'track_fx_bypass', slot: sIdx });
    }
    if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
    renderNow(true);
  }

  function resetLooperFx(scope, opts) {
    const isMaster = scope === 'master' || (scope == null && st.looper.fx_mode === 'master');
    const dropOnly = !!(opts && opts.dropOnly);
    if (isMaster) {
      if (HX.looperAudio && typeof HX.looperAudio.resetMasterFx === 'function') {
        HX.looperAudio.resetMasterFx(dropOnly);
        syncLooperFromAudioEngine();
      }
      apiPost('/api/daw/push/looper', { action: 'master_fx_reset', drop_only: dropOnly });
    } else {
      const sIdx = clamp((opts && opts.slot != null) ? opts.slot : (st.looper.selected_slot || 0), 0, maxLooperSlotIdx());
      if (HX.looperAudio && typeof HX.looperAudio.resetTrackFx === 'function') {
        HX.looperAudio.resetTrackFx(sIdx);
        syncLooperFromAudioEngine();
      }
      apiPost('/api/daw/push/looper', { action: 'track_fx_reset', slot: sIdx });
    }
    if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
    renderNow(true);
  }

  function applyLiveRig(rigConfig) {
    const cfg = rigConfig && typeof rigConfig === 'object' ? rigConfig : {};
    if (cfg.layout) {
      st.layout = String(cfg.layout).toLowerCase();
      const sub = cfg.looper_sublayout || deriveLooperSublayout(st.layout);
      if (sub) st.looperSublayout = sub;
      const m = deriveModeFromLayout(st.layout);
      if (m) { st.mode = m; syncModeButtons(); }
    } else if (cfg.mode && MODES.some((m) => m.id === cfg.mode)) {
      st.mode = cfg.mode;
      syncModeButtons();
    }
    if (cfg.kit) {
      st.drumEditor.kit = String(cfg.kit);
      if (HX.mpeDrums && typeof HX.mpeDrums.setKit === 'function') HX.mpeDrums.setKit(st.drumEditor.kit);
    }
    if (cfg.synth && typeof cfg.synth === 'object') {
      Object.assign(st.synth, cfg.synth);
      if (cfg.synth.patch_id && HX.mpeSynth && typeof HX.mpeSynth.setPatch === 'function') HX.mpeSynth.setPatch(cfg.synth.patch_id);
      if (cfg.synth.root) st.mpe.scale_root = String(cfg.synth.root);
      if (cfg.synth.scale) st.mpe.scale_name = String(cfg.synth.scale);
      if (cfg.synth.octave != null) st.mpe.octave = clamp(Math.round(cfg.synth.octave), 0, 7);
    }
    if (HX.looperAudio && typeof HX.looperAudio.applyLiveRigPreset === 'function') {
      HX.looperAudio.applyLiveRigPreset();
    }
    if (cfg.looper_input && cfg.looper_input !== 'daw_bus') {
      st.looper.input_source = String(cfg.looper_input);
      st.options.looper_input = st.looper.input_source;
      if (HX.looperAudio && typeof HX.looperAudio.setGlobalInput === 'function') HX.looperAudio.setGlobalInput(st.looper.input_source);
    }
    if (cfg.pedalboard && typeof cfg.pedalboard === 'object') {
      Object.assign(st.pedalboard, cfg.pedalboard);
      syncOptionsToState(cfg.pedalboard);
      syncPedalboardSubbarUI();
    }
    apiPost('/api/daw/push/live_rig', cfg).then((res) => {
      if (res && res.status) ingestServerStatus(res.status);
    });
    if (typeof HX.emit === 'function') {
      try { HX.emit('push3_layout', { layout: st.layout, looper_sublayout: st.looperSublayout, mode: st.mode, rig: cfg }); } catch (_) {}
    }
    renderNow(true);
    return { layout: st.layout, mode: st.mode, looper_sublayout: st.looperSublayout, synth: Object.assign({}, st.synth), drum_editor: Object.assign({}, st.drumEditor) };
  }

  /* ── Server Sync & Hardware Frame Streaming ── */
  function handlePushEvent(ev) {
    if (!ev || typeof ev !== 'object') return;

    if (ev.kind === 'encoder_touch') {
      st.touchedEncoders[clamp(ev.encoder, 0, 7)] = !!ev.touched;
      syncEncoderHighlightUI();
    } else if (ev.kind === 'encoder_turn') {
      applyEncoderDelta(ev.encoder, Number(ev.delta || 0));
    } else if (ev.kind === 'external_knob' || ev.kind === 'external_cc') {
      applyExternalKnobEvent(ev);
    } else if (ev.kind === 'external_learn') {
      st.externalMidi.learn_active = false;
      st.externalMidi.mode = 'auto';
      st.options.external_mode = 'auto';
      st.pedalboard.ext_knobs = 'auto';
      if (ev.cc != null) {
        st.externalMidi.lastEvent = {
          controller: String(ev.source || ev.controller || 'External MIDI'),
          channel: ev.channel != null ? Number(ev.channel) : 0,
          cc: Number(ev.cc),
          raw: ev.raw_value != null ? Number(ev.raw_value) : null,
          value: ev.value != null ? Number(ev.value) : null,
          target: ev.target || st.externalMidi.learn_target,
          ts: Date.now(),
        };
      }
      if (st.showMappings) {
        updateExternalLearnUI();
        updateExternalCcBadge();
      }
      if (HX.toast) HX.toast('Learned External CC ' + ev.cc + ' → ' + (ev.target || st.externalMidi.learn_target), 1600);
    } else if (ev.kind === 'looper_drum') {
      if (ev.pressed === false) {
        if (HX.mpeDrums && typeof HX.mpeDrums.release === 'function') {
          HX.mpeDrums.release(ev.drum);
        }
      } else {
        lastActiveDrumPad = ev.drum;
        if (HX.captureMidi && typeof HX.captureMidi.recordNote === 'function') {
          const padsList = HX.looperAudio && Array.isArray(HX.looperAudio.DRUM_KIT_PADS) ? HX.looperAudio.DRUM_KIT_PADS : [];
          const dSpec = padsList.find((p) => p && (p.id === ev.drum || p.label === ev.drum));
          const midiPitch = ev.note != null ? Number(ev.note) : (dSpec && dSpec.note != null ? dSpec.note : 36);
          HX.captureMidi.recordNote({ pitch: midiPitch, vel: ev.velocity != null ? ev.velocity : 100 });
        }
        if (HX.looperAudio && typeof HX.looperAudio.getAudioContext === 'function') {
          HX.looperAudio.getAudioContext();
        }
        if (st.mode === 'looper' && HX.looperAudio && typeof HX.looperAudio.triggerArmedOnFirstHit === 'function') {
          if (HX.looperAudio.triggerArmedOnFirstHit('drums') >= 0) syncLooperFromAudioEngine();
        }
        const velNorm = clamp(Number(ev.velocity != null ? ev.velocity : 100) / 127, 0.05, 1.0);
        if (HX.mpeDrums && typeof HX.mpeDrums.trigger === 'function') {
          HX.mpeDrums.trigger(ev.drum, velNorm, ev.mpe);
        } else if (HX.looperAudio && typeof HX.looperAudio.triggerDrum === 'function') {
          HX.looperAudio.triggerDrum(ev.drum, velNorm);
        } else if (HX.modularAudio && typeof HX.modularAudio.triggerDrum === 'function') {
          HX.modularAudio.triggerDrum(ev.drum, velNorm);
        }
        if (HX.looperView && typeof HX.looperView.syncFromPush === 'function') {
          try { HX.looperView.syncFromPush(ev); } catch (_) {}
        }
      }
      if (typeof HX.emit === 'function') {
        try { HX.emit('push3_drum_hit', ev); } catch (_) {}
      }
    } else if (ev.kind === 'drum_editor_open') {
      st.drumEditor = {
        active: true,
        pad_id: ev.pad_id != null ? ev.pad_id : (ev.drum || st.drumEditor.pad_id),
        pad_label: String(ev.pad_label || ev.label || ev.pad_id || ''),
        page: ev.page != null ? clamp(Math.round(ev.page), 0, 3) : 0,
        kit: String(ev.kit || st.drumEditor.kit || 'modern_club'),
        params: Object.assign({}, st.drumEditor.params, (ev.params && typeof ev.params === 'object') ? ev.params : null),
      };
      renderNow(true);
      emitDrumEditorUpdate();
    } else if (ev.kind === 'drum_editor_param') {
      if (ev.pad_id != null) st.drumEditor.pad_id = ev.pad_id;
      if (ev.pad_label) st.drumEditor.pad_label = String(ev.pad_label);
      if (ev.page != null) st.drumEditor.page = clamp(Math.round(ev.page), 0, 3);
      if (ev.params && typeof ev.params === 'object') {
        st.drumEditor.params = Object.assign({}, st.drumEditor.params, ev.params);
      }
      if (ev.param != null) {
        st.drumEditor.params[String(ev.param)] = ev.value;
      }
      const targetPad = ev.pad_id != null ? ev.pad_id : st.drumEditor.pad_id;
      if (HX.mpeDrums && typeof HX.mpeDrums.setPadParam === 'function') {
        HX.mpeDrums.setPadParam(targetPad, ev.param, ev.value);
      }
      renderNow(true);
      emitDrumEditorUpdate();
    } else if (ev.kind === 'drum_editor_close') {
      st.drumEditor.active = false;
      renderNow(true);
      emitDrumEditorUpdate();
    } else if (ev.kind === 'synth_note') {
      lastActiveSynthNote = ev.note;
      const ch = ev.channel != null ? Number(ev.channel) : 0;
      lastActiveSynthChannel = ch;
      const voiceId = 'p3:' + ch + ':' + ev.note;
      if (ev.patch_id && st.synth.patch_id !== String(ev.patch_id)) {
        st.synth.patch_id = String(ev.patch_id);
        if (ev.patch_name) st.synth.patch_name = String(ev.patch_name);
        if (ev.category) st.synth.category = String(ev.category);
        if (HX.mpeSynth && typeof HX.mpeSynth.selectPatch === 'function') {
          try { HX.mpeSynth.selectPatch(st.synth.patch_id); } catch (_) {}
        }
      }
      if (ev.pressed) {
        if (HX.captureMidi && typeof HX.captureMidi.recordNoteOn === 'function' && ev.note != null) {
          HX.captureMidi.recordNoteOn(ev.note, ev.velocity != null ? ev.velocity : 100, { key: voiceId });
        }
        if (HX.looperAudio && typeof HX.looperAudio.getAudioContext === 'function') {
          HX.looperAudio.getAudioContext();
        }
        if (st.mode === 'looper' && HX.looperAudio && typeof HX.looperAudio.triggerArmedOnFirstHit === 'function') {
          if (HX.looperAudio.triggerArmedOnFirstHit('synth') >= 0) syncLooperFromAudioEngine();
        }
        const rawVel = Number(ev.velocity != null ? ev.velocity : 100);
        const velNorm = rawVel > 1 ? clamp(rawVel / 127, 0.05, 1.0) : clamp(rawVel, 0.05, 1.0);
        if (HX.looperAudio && typeof HX.looperAudio.noteOnSynth === 'function') {
          HX.looperAudio.noteOnSynth(voiceId, ev.note, velNorm, { channel: ch });
        } else if (HX.mpeSynth && typeof HX.mpeSynth.noteOn === 'function') {
          HX.mpeSynth.noteOn(voiceId, ev.note, velNorm, { channel: ch });
        } else if (HX.modularAudio && typeof HX.modularAudio.noteOn === 'function') {
          HX.modularAudio.noteOn(ev.note, velNorm);
        }
      } else {
        if (HX.captureMidi && typeof HX.captureMidi.recordNoteOff === 'function' && ev.note != null) {
          HX.captureMidi.recordNoteOff(ev.note, { key: voiceId });
        }
        if (HX.looperAudio && typeof HX.looperAudio.noteOffSynth === 'function') {
          HX.looperAudio.noteOffSynth(voiceId);
        } else if (HX.mpeSynth && typeof HX.mpeSynth.noteOff === 'function') {
          HX.mpeSynth.noteOff(voiceId);
        } else if (HX.modularAudio && typeof HX.modularAudio.noteOff === 'function') {
          HX.modularAudio.noteOff(ev.note);
        }
      }
      if (typeof HX.emit === 'function') {
        try { HX.emit('push3_synth_note', ev); } catch (_) {}
      }
    } else if (ev.kind === 'mpe_pitch_bend' || ev.kind === 'mpe_slide' || ev.kind === 'mpe_pressure') {
      const expr = {};
      if (ev.kind === 'mpe_pitch_bend') {
        const pb = Number(ev.value != null ? ev.value : (ev.pitch_bend || 0));
        st.mpe.pitch_bend = pb;
        expr.pitchBend = pb;
        expr.x = pb;
      } else if (ev.kind === 'mpe_slide') {
        const sl = Number(ev.value != null ? ev.value : (ev.slide || 0));
        st.mpe.slide = sl;
        expr.slideY = sl;
        expr.y = sl;
      } else {
        const pr = Number(ev.pressure != null ? ev.pressure : (ev.value || 0));
        st.mpe.pressure = pr;
        expr.pressureZ = pr;
        expr.z = pr;
        expr.pressure = pr;
      }
      const inDrumLayout = st.layout === 'looper_drums' || (st.mode === 'looper' && st.looperSublayout === 'drums') || !!ev.drum || !!ev.pad_id;
      if (inDrumLayout && HX.mpeDrums && typeof HX.mpeDrums.modulate === 'function') {
        const drumTarget = ev.pad_id || ev.drum || ev.note || lastActiveDrumPad;
        if (drumTarget != null) HX.mpeDrums.modulate(drumTarget, expr);
      }
      const inSynthLayout = st.layout === 'looper_synth' || st.layout === 'mpe_synth' || st.mode === 'mpe' || (st.mode === 'looper' && st.looperSublayout === 'synth');
      if (inSynthLayout && HX.mpeSynth && typeof HX.mpeSynth.modulate === 'function') {
        const mCh = ev.channel != null ? Number(ev.channel) : (lastActiveSynthChannel != null ? lastActiveSynthChannel : 0);
        const mNote = ev.note != null ? ev.note : lastActiveSynthNote;
        const synthTarget = mNote != null ? ('p3:' + mCh + ':' + mNote) : mCh;
        HX.mpeSynth.modulate(synthTarget, expr);
      }
    } else if (ev.kind === 'looper_source') {
      // 1-Tap Row 3 Live Instrument & Input Source Switcher from physical Push 3 (DRUMS / BASS / LEAD / PAD / STR/KEY / IN 1 / IN 2 / ST 1+2)
      const nextLayout = ev.layout ? String(ev.layout).toLowerCase() : null;
      if (nextLayout) {
        st.layout = nextLayout;
        const sub = ev.looper_sublayout || deriveLooperSublayout(nextLayout);
        if (sub) st.looperSublayout = sub;
      }
      const inSrc = String(ev.input_source || ev.source || 'drums');
      st.looper.input_source = inSrc;
      st.options.looper_input = inSrc;
      if (ev.category) st.synth.category = String(ev.category);
      if (ev.patch_id) st.synth.patch_id = String(ev.patch_id);
      if (ev.patch_name) st.synth.patch_name = String(ev.patch_name);
      if (ev.octave != null) st.synth.octave = clamp(Number(ev.octave), 0, 7);
      if (inSrc === 'synth') {
        if (HX.mpeSynth) {
          try {
            if (ev.patch_id && typeof HX.mpeSynth.selectPatch === 'function') HX.mpeSynth.selectPatch(ev.patch_id);
            else if (ev.category && typeof HX.mpeSynth.selectCategory === 'function') HX.mpeSynth.selectCategory(ev.category);
            if (ev.octave != null && typeof HX.mpeSynth.setScaleConfig === 'function') {
              HX.mpeSynth.setScaleConfig({ octave: st.synth.octave });
            }
          } catch (_) {}
        }
        if (HX.looperAudio && typeof HX.looperAudio.setActiveInstrumentSource === 'function') {
          HX.looperAudio.setActiveInstrumentSource('synth', ev.source_label || String(ev.category || 'SYNTH').toUpperCase());
        } else if (HX.looperAudio && typeof HX.looperAudio.setGlobalInput === 'function') {
          HX.looperAudio.setGlobalInput('synth');
        }
      } else {
        if (HX.looperAudio && typeof HX.looperAudio.setActiveInstrumentSource === 'function') {
          HX.looperAudio.setActiveInstrumentSource(inSrc, ev.source_label || inSrc.toUpperCase());
        } else if (HX.looperAudio && typeof HX.looperAudio.setGlobalInput === 'function') {
          HX.looperAudio.setGlobalInput(inSrc);
        }
      }
      syncLooperFromAudioEngine();
      renderNow(true);
      if (typeof HX.emit === 'function') {
        try { HX.emit('push3_looper_source', ev); } catch (_) {}
        try { HX.emit('push3_layout', { layout: st.layout, looper_sublayout: st.looperSublayout, mode: st.mode, source: ev }); } catch (_) {}
      }
    } else if (ev.kind === 'synth_patch') {
      if (ev.category) st.synth.category = String(ev.category);
      if (ev.patch_id) st.synth.patch_id = String(ev.patch_id);
      if (ev.patch_name) st.synth.patch_name = String(ev.patch_name);
      if (ev.octave != null) st.synth.octave = clamp(Number(ev.octave), 0, 7);
      if (HX.mpeSynth) {
        try {
          if (ev.patch_id && typeof HX.mpeSynth.selectPatch === 'function') HX.mpeSynth.selectPatch(ev.patch_id);
          if (ev.octave != null && typeof HX.mpeSynth.setScaleConfig === 'function') {
            HX.mpeSynth.setScaleConfig({ octave: st.synth.octave });
          }
        } catch (_) {}
      }
      renderNow(true);
      if (typeof HX.emit === 'function') {
        try { HX.emit('push3_preset_change', { kind: 'synth', patch_id: st.synth.patch_id, patch_name: st.synth.patch_name, category: st.synth.category, octave: st.synth.octave, mpe: ev.mpe !== false }); } catch (_) {}
      }
    } else if (ev.kind === 'drum_editor_kit' && ev.kit) {
      const kitId = String(ev.kit);
      st.drumEditor.kit = kitId;
      if (st.drummer) st.drummer.kit = kitId;
      if (HX.mpeDrums && typeof HX.mpeDrums.setKit === 'function') {
        try { HX.mpeDrums.setKit(kitId); } catch (_) {}
      }
      renderNow(true);
      if (typeof HX.emit === 'function') {
        try { HX.emit('push3_preset_change', { kind: 'drums', kit: kitId, kit_name: ev.kit_name || kitId, mpe: ev.mpe !== false }); } catch (_) {}
      }
    } else if (ev.kind === 'synth_scale_menu') {
      st.synth.scale_menu_open = !!ev.open;
      if (ev.root) { st.synth.root = String(ev.root); st.mpe.scale_root = st.synth.root; }
      if (ev.scale) { st.synth.scale = String(ev.scale); st.mpe.scale_name = st.synth.scale; }
      if (typeof ev.in_key === 'boolean') st.synth.in_key = ev.in_key;
      if (ev.octave != null) { st.synth.octave = clamp(Number(ev.octave), 0, 7); st.mpe.octave = st.synth.octave; }
      renderNow(true);
      if (typeof HX.emit === 'function') {
        try { HX.emit('push3_scale_change', Object.assign({}, st.synth)); } catch (_) {}
      }
    } else if (ev.kind === 'synth_scale') {
      if (ev.root) { st.synth.root = String(ev.root); st.mpe.scale_root = st.synth.root; }
      if (ev.scale) { st.synth.scale = String(ev.scale); st.mpe.scale_name = st.synth.scale; }
      if (typeof ev.in_key === 'boolean') st.synth.in_key = ev.in_key;
      if (ev.octave != null) { st.synth.octave = clamp(Number(ev.octave), 0, 7); st.mpe.octave = st.synth.octave; }
      if (typeof ev.scale_menu_open === 'boolean') st.synth.scale_menu_open = ev.scale_menu_open;
      if (HX.mpeSynth && typeof HX.mpeSynth.setScaleConfig === 'function') {
        try {
          HX.mpeSynth.setScaleConfig({
            root: st.synth.root,
            scale: st.synth.scale,
            inKey: st.synth.in_key,
            octave: st.synth.octave,
          });
        } catch (_) {}
      }
      renderNow(true);
      if (typeof HX.emit === 'function') {
        try { HX.emit('push3_scale_change', Object.assign({}, st.synth)); } catch (_) {}
      }
    } else if (ev.kind === 'looper_page') {
      const targetCount = clamp(Number(ev.slot_count || st.looper.slots.length || 8), 8, 32);
      const targetOff = clamp(Number(ev.slot_offset || 0), 0, Math.max(0, targetCount - 8));
      if (HX.looperAudio) {
        if (ev.direction === 'right' || Number(ev.direction) > 0) {
          if (typeof HX.looperAudio.getState === 'function') {
            const curLen = (HX.looperAudio.getState().slots || []).length;
            if (targetCount > curLen && typeof HX.looperAudio.addTrack === 'function') {
              const src = (ev.new_slot && ev.new_slot.input_source) || 'input_1';
              while ((HX.looperAudio.getState().slots || []).length < targetCount) {
                HX.looperAudio.addTrack({ inputSource: src, enableAudio: true });
              }
            }
          }
          if (typeof HX.looperAudio.setSlotOffset === 'function') HX.looperAudio.setSlotOffset(targetOff);
        } else if (typeof HX.looperAudio.setSlotOffset === 'function') {
          HX.looperAudio.setSlotOffset(targetOff);
        }
        syncLooperFromAudioEngine();
      } else {
        ensureLooperSlotCount(targetCount);
        st.looper.slot_offset = targetOff;
      }
      if (ev.created && HX.toast) {
        const nIdx = (ev.new_slot && ev.new_slot.slot != null ? ev.new_slot.slot : (targetCount - 1)) + 1;
        const badge = (ev.new_slot && ev.new_slot.source_label) || 'IN 1';
        HX.toast('Added Loop Track L' + nIdx + ' (' + badge + ' live audio input)', 1800);
      }
      renderNow(true);
      if (typeof HX.emit === 'function') {
        try { HX.emit('push3_looper_page', ev); } catch (_) {}
      }
    } else if (ev.kind === 'looper_fx_mode') {
      const nextM = ['none', 'track', 'master'].includes(String(ev.fx_mode || '').toLowerCase()) ? String(ev.fx_mode).toLowerCase() : 'none';
      st.looper.fx_mode = nextM;
      if (ev.selected_slot != null) {
        st.looper.selected_slot = clamp(Number(ev.selected_slot), 0, maxLooperSlotIdx());
        if (HX.looperAudio && typeof HX.looperAudio.setSelectedSlot === 'function') {
          HX.looperAudio.setSelectedSlot(st.looper.selected_slot);
        }
      }
      if (HX.looperAudio && typeof HX.looperAudio.setFxMode === 'function') {
        HX.looperAudio.setFxMode(nextM, false);
        syncLooperFromAudioEngine();
      }
      renderNow(true);
      if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
    } else if (ev.kind === 'looper_track_fx') {
      const sIdx = clamp(ev.slot != null ? ev.slot : (st.looper.selected_slot || 0), 0, maxLooperSlotIdx());
      if (ev.fx && typeof ev.fx === 'object' && HX.looperAudio && typeof HX.looperAudio.setTrackFx === 'function') {
        for (const k in ev.fx) HX.looperAudio.setTrackFx(sIdx, k, ev.fx[k], false);
        if (typeof ev.fx_bypass === 'boolean' && HX.looperAudio.getTrackFx) {
          const cur = HX.looperAudio.getTrackFx(sIdx);
          if (cur && cur.fx_bypass !== ev.fx_bypass) HX.looperAudio.toggleTrackFxBypass(sIdx);
        }
        syncLooperFromAudioEngine();
      }
      renderNow(true);
      if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
    } else if (ev.kind === 'looper_master_fx') {
      if (ev.master_fx && typeof ev.master_fx === 'object' && HX.looperAudio && typeof HX.looperAudio.setMasterFx === 'function') {
        for (const k in ev.master_fx) HX.looperAudio.setMasterFx(k, ev.master_fx[k], false);
        if (typeof ev.master_fx_bypass === 'boolean' && HX.looperAudio.getMasterFx) {
          const cur = HX.looperAudio.getMasterFx();
          if (cur && cur.masterFxBypass !== ev.master_fx_bypass) HX.looperAudio.toggleMasterFxBypass();
        }
        syncLooperFromAudioEngine();
      }
      renderNow(true);
      if (typeof HX.emit === 'function') { try { HX.emit('push3_looper_fx', st.looper); } catch (_) {} }
    } else if (ev.kind === 'looper_timing_mode' && ev.timing_mode) {
      if (HX.looperAudio && typeof HX.looperAudio.setTimingMode === 'function') {
        HX.looperAudio.setTimingMode(ev.timing_mode);
        syncLooperFromAudioEngine();
      }
    } else if (ev.kind === 'looper_metronome') {
      if (HX.looperAudio && typeof HX.looperAudio.setMetronome === 'function') {
        HX.looperAudio.setMetronome(!!ev.metronome);
        syncLooperFromAudioEngine();
      }
    } else if (ev.kind === 'looper_clear_all') {
      if (HX.looperAudio && typeof HX.looperAudio.clearAll === 'function') {
        HX.looperAudio.clearAll();
        syncLooperFromAudioEngine();
      }
    } else if (ev.kind === 'looper_slot_source') {
      const sl = clamp(ev.slot != null ? ev.slot : st.looper.selected_slot, 0, maxLooperSlotIdx());
      const src = String(ev.input_source || ev.source || 'synth');
      if (st.looper.slots[sl]) {
        st.looper.slots[sl].input_source = src;
        st.looper.slots[sl].source = src;
      }
      if (HX.looperAudio && typeof HX.looperAudio.setSlotSource === 'function') {
        HX.looperAudio.setSlotSource(sl, src);
      } else if (HX.looperAudio && typeof HX.looperAudio.setInputSource === 'function') {
        HX.looperAudio.setInputSource(sl, src);
      }
      renderNow(true);
    } else if (ev.kind === 'layout_change') {
      const nextLayout = String(ev.layout || ev.target_layout || st.layout).toLowerCase();
      st.layout = nextLayout;
      const sub = ev.looper_sublayout || deriveLooperSublayout(nextLayout);
      if (sub) st.looperSublayout = sub;
      const mappedMode = ev.mode || deriveModeFromLayout(nextLayout);
      if (mappedMode && MODES.some((m) => m.id === mappedMode) && mappedMode !== st.mode) {
        st.mode = mappedMode;
        syncModeButtons();
      }
      renderNow(true);
      if (typeof HX.emit === 'function') {
        try { HX.emit('push3_layout', ev); } catch (_) {}
      }
    } else if (ev.kind === 'mode_change' && ev.target_mode) {
      st.mode = ev.target_mode;
      if (st.drumEditor && st.drumEditor.active) {
        st.drumEditor.active = false;
        emitDrumEditorUpdate();
      }
      syncModeButtons();
      if (typeof HX.emit === 'function') {
        try { HX.emit('push3_layout', { layout: ev.layout || st.layout, mode: st.mode }); } catch (_) {}
      }
    } else if (ev.kind === 'upper_button') {
      const idx = clamp(ev.index, 0, 7);
      if (st.synth && st.synth.scale_menu_open) {
        // Handled server-side by _handle_scale_menu_button -> synth_scale / synth_scale_menu
      } else if (st.mode === 'dj') {
        // Clicking the button for a DJ pedal opens its detail screen; clicking it again returns to the 8-pedal board
        setDjDetail(st.djDetailIdx === idx ? -1 : idx);
      } else {
        st.selectedDeviceIdx = idx;
      }
    } else if (ev.kind === 'lower_button') {
      const idx = clamp(ev.index, 0, 7);
      if (st.synth && st.synth.scale_menu_open) {
        // Handled server-side by _handle_scale_menu_button -> synth_scale / synth_scale_menu
      } else if (st.mode === 'dj') {
        if (st.djDetailIdx < 0) {
          setDjDetail(idx);
        } else if (idx === 0 || idx === st.djDetailIdx) {
          setDjDetail(-1);
        } else if (idx === 1) {
          toggleDjPedal(st.djDetailIdx);
        } else if (idx === 7) {
          resetDjPedal(st.djDetailIdx);
        } else {
          setDjDetail(idx);
        }
      } else if (st.mode === 'pedalboard') {
        toggleSelectedDeviceBypass();
      }
    } else if (ev.kind === 'device_reorder') {
      reorderSelectedDevice(Number(ev.direction || 1));
    } else if (ev.kind === 'pedalboard_view' && ev.view) {
      if (PEDALBOARD_VIEWS.includes(ev.view)) {
        st.pedalboard.view = ev.view;
        syncPedalboardSubbarUI();
      }
    } else if (ev.kind === 'options_toggle' || ev.kind === 'options' || ev.kind === 'options_change') {
      if (ev.options && typeof ev.options === 'object') syncOptionsToState(ev.options);
      else syncOptionsToState(ev);
      if (ev.kind === 'options_toggle' && typeof ev.open !== 'boolean' && typeof ev.options_open !== 'boolean') {
        st.pedalboard.options_open = !st.pedalboard.options_open;
      }
      if (ev.option === 'bypass' || ev.action === 'bypass') {
        const wantOn = typeof ev.device_enabled === 'boolean' ? ev.device_enabled : !ev.bypass;
        const trk = getActiveTrack();
        const devs = (trk && Array.isArray(trk.devices)) ? trk.devices : [];
        const dev = devs[clamp(ev.device_idx != null ? ev.device_idx : st.selectedDeviceIdx, 0, Math.max(0, devs.length - 1))];
        if (dev && (dev.on !== false) !== wantOn) toggleSelectedDeviceBypass(ev.device_idx);
      } else if (ev.option === 'looper_input' && typeof ev.value === 'string' && ev.value !== 'daw_bus') {
        if (HX.looperAudio && typeof HX.looperAudio.setGlobalInput === 'function') HX.looperAudio.setGlobalInput(ev.value);
      }
      syncPedalboardSubbarUI();
    } else if (ev.kind === 'visualizer_ripple' || (ev.kind === 'visualizer_pad' && ev.pressed)) {
      spawnVisualizerRipple(ev.row, ev.col);
    } else if (ev.kind === 'touch_strip') {
      st.touchStrip.value = Number(ev.value || 0);
      syncTouchStripUI();
      if (ev.role === 'crossfader' && HX.djHardware && HX.djHardware.setState) HX.djHardware.setState({ crossfader: st.touchStrip.value });
      else if (ev.role === 'viz_hue' || ev.role === 'hue_shift') st.visualizer.hue_shift = clamp(st.touchStrip.value, 0, 1);
    } else if (ev.kind === 'morph_xy') {
      st.morph.x = Number(ev.x); st.morph.y = Number(ev.y); st.morph.z = Number(ev.z); st.morph.active = !!ev.active;
      applyMorphToDj();
    } else if (ev.kind === 'looper_trigger' || ev.kind === 'looper_tap') {
      const sl = clamp(ev.slot != null ? ev.slot : 0, 0, maxLooperSlotIdx());
      const g = ensureLooperGesture(sl);
      const now = Date.now();
      if (now - g.lastBrowserActionTs > 160) {
        // NOTE: push3_midi.py owns the hardware hold-to-clear timer and emits 'looper_clear'
        // only when the physical pad is genuinely held; never start a duplicate browser-side
        // clear timer here (previously caused every tap to auto-delete after 650ms!).
        clearLooperHoldTimer(sl);
        if (g.lastHwTapTs > 0 && (now - g.lastHwTapTs) <= LOOPER_DOUBLE_TAP_MS) {
          g.lastHwTapTs = 0;
          triggerLooperDoubleTap(sl);
        } else {
          g.lastHwTapTs = now;
          if (HX.looperAudio && typeof HX.looperAudio.tap === 'function') {
            HX.looperAudio.tap(sl);
            syncLooperFromAudioEngine();
          }
        }
      }
    } else if (ev.kind === 'looper_pad_release') {
      const sl = clamp(ev.slot != null ? ev.slot : 0, 0, maxLooperSlotIdx());
      clearLooperHoldTimer(sl);
    } else if (ev.kind === 'looper_double_tap' || ev.kind === 'looper_stop') {
      const sl = clamp(ev.slot != null ? ev.slot : 0, 0, maxLooperSlotIdx());
      clearLooperHoldTimer(sl);
      ensureLooperGesture(sl).lastHwTapTs = 0;
      if (HX.looperAudio && typeof HX.looperAudio.doubleTap === 'function') {
        HX.looperAudio.doubleTap(sl);
        syncLooperFromAudioEngine();
      }
    } else if (ev.kind === 'looper_clear' || ev.kind === 'looper_hold_clear') {
      const sl = clamp(ev.slot != null ? ev.slot : 0, 0, maxLooperSlotIdx());
      clearLooperHoldTimer(sl);
      ensureLooperGesture(sl).lastHwTapTs = 0;
      if (HX.looperAudio && typeof HX.looperAudio.clear === 'function') {
        HX.looperAudio.clear(sl);
        syncLooperFromAudioEngine();
      }
    } else if (ev.kind === 'looper_mute') {
      const sl = clamp(ev.slot != null ? ev.slot : 0, 0, maxLooperSlotIdx());
      if (HX.looperAudio && typeof HX.looperAudio.toggleMute === 'function') {
        HX.looperAudio.toggleMute(sl);
        syncLooperFromAudioEngine();
      }
    } else if (ev.kind === 'looper_arm') {
      const sl = clamp(ev.slot != null ? ev.slot : 0, 0, maxLooperSlotIdx());
      if (HX.looperAudio && typeof HX.looperAudio.arm === 'function') {
        HX.looperAudio.arm(sl);
        syncLooperFromAudioEngine();
      }
    } else if (ev.kind === 'looper_undo') {
      if (HX.looperAudio && typeof HX.looperAudio.undo === 'function') {
        const ok = HX.looperAudio.undo(ev.slot);
        syncLooperFromAudioEngine();
        if (ok && HX.toast) HX.toast('Undid last loop edit / deletion', 1400);
      }
    } else if (ev.kind === 'looper_stop_all') {
      if (HX.looperAudio && typeof HX.looperAudio.stopAll === 'function') {
        HX.looperAudio.stopAll();
        syncLooperFromAudioEngine();
      }
    } else if (ev.kind === 'looper_bars' && ev.bars != null) {
      if (HX.looperAudio && typeof HX.looperAudio.setBars === 'function') {
        HX.looperAudio.setBars(ev.bars);
        syncLooperFromAudioEngine();
      }
    } else if (ev.kind === 'looper_input' && ev.input_source) {
      st.looper.input_source = ev.input_source;
      st.options.looper_input = ev.input_source;
      if (ev.input_source !== 'daw_bus' && HX.looperAudio && typeof HX.looperAudio.setGlobalInput === 'function') {
        HX.looperAudio.setGlobalInput(ev.input_source);
      }
    } else if (ev.kind === 'looper_cycle_order' && ev.cycle_order) {
      st.looper.cycle_order = ev.cycle_order;
      if (HX.looperAudio && typeof HX.looperAudio.setCycleOrder === 'function') {
        HX.looperAudio.setCycleOrder(ev.cycle_order);
      }
    } else if (ev.kind === 'looper_monitor' && typeof ev.monitor_input === 'boolean') {
      if (HX.looperAudio && typeof HX.looperAudio.setMonitor === 'function') {
        HX.looperAudio.setMonitor(ev.monitor_input);
      }
    } else if (ev.kind === 'looper_reverse') {
      const sl = clamp(ev.slot != null ? ev.slot : st.looper.selected_slot, 0, maxLooperSlotIdx());
      if (HX.looperAudio && typeof HX.looperAudio.setReverse === 'function' && typeof ev.reverse === 'boolean') {
        HX.looperAudio.setReverse(sl, ev.reverse);
        syncLooperFromAudioEngine();
      } else if (HX.looperAudio && typeof HX.looperAudio.toggleReverse === 'function') {
        HX.looperAudio.toggleReverse(sl);
        syncLooperFromAudioEngine();
      }
    } else if (ev.kind === 'session_pad') {
      handleSessionPad(Number(ev.row || 0), Number(ev.col || 0), ev.pressed !== false);
    } else if (ev.kind === 'mixer_pad') {
      handleMixerPad(Number(ev.row || 0), Number(ev.col || 0), ev.pressed !== false);
    } else if (ev.kind === 'pad' || ev.kind === 'looper_pad') {
      if (ev.kind === 'pad' && st.mode === 'session') {
        handleSessionPad(Number(ev.row || 0), Number(ev.col || 0), ev.pressed !== false);
      } else if (ev.kind === 'pad' && st.mode === 'mixer') {
        handleMixerPad(Number(ev.row || 0), Number(ev.col || 0), ev.pressed !== false);
      }
      if (ev.kind === 'pad' && ev.note != null && HX.captureMidi) {
        if (ev.pressed && typeof HX.captureMidi.recordNoteOn === 'function') {
          HX.captureMidi.recordNoteOn(ev.note, ev.velocity != null ? ev.velocity : 100, { key: 'pad:' + ev.note });
        } else if (!ev.pressed && typeof HX.captureMidi.recordNoteOff === 'function') {
          HX.captureMidi.recordNoteOff(ev.note, { key: 'pad:' + ev.note });
        }
      }
      if (st.mode === 'visualizer' && ev.pressed) {
        spawnVisualizerRipple(ev.row, ev.col);
      } else if (st.mode === 'looper' && ev.row === 7 && ev.pressed === false) {
        clearLooperHoldTimer(visibleLooperSlot(ev.col));
      }
    } else if (ev.kind === 'button') {
      handleHardwareButton(ev);
    }
  }

  /* Coalesce bursts of relative encoder turns for the same knob into 1 summed update */
  function processPushEvents(events, displayOwnerClient) {
    if (!Array.isArray(events) || !events.length) return;
    // Prevent duplicate audio / looper recording when a second browser tab is open alongside the main app
    const otherTabOwnsHardware = !!(displayOwnerClient && displayOwnerClient !== st.clientId);
    const AUDIO_OWNED_KINDS = new Set(['looper_drum', 'synth_note', 'looper_trigger', 'looper_tap', 'looper_double_tap', 'looper_stop', 'looper_arm', 'looper_clear', 'looper_clear_all', 'looper_undo']);
    let i = 0;
    while (i < events.length) {
      const ev = events[i];
      if (ev && typeof ev.seq === 'number') {
        if (ev.seq <= st.lastProcessedSeq) {
          i++;
          continue;
        }
        st.lastProcessedSeq = ev.seq;
      }
      if (otherTabOwnsHardware && ev && (AUDIO_OWNED_KINDS.has(ev.kind) || (ev.kind === 'button' && (ev.button === 'record' || ev.button === 'play')))) {
        i++;
        continue;
      }
      if (ev && ev.kind === 'encoder_turn') {
        const enc = ev.encoder;
        let totalDelta = Number(ev.delta || 0);
        let j = i + 1;
        while (j < events.length && events[j] && events[j].kind === 'encoder_turn' && events[j].encoder === enc) {
          if (typeof events[j].seq === 'number') {
            if (events[j].seq <= st.lastProcessedSeq) { j++; continue; }
            st.lastProcessedSeq = events[j].seq;
          }
          totalDelta += Number(events[j].delta || 0);
          j++;
        }
        applyEncoderDelta(enc, totalDelta);
        i = j;
      } else {
        handlePushEvent(ev);
        i++;
      }
    }
  }

  function ingestServerStatus(data) {
    if (!data || typeof data !== 'object') return;
    if (data.display) {
      setHardwareConnected(data.display.connected);
      st.hardwareModel = data.display.model || 'Virtual 960×160 Mirror';
      st.measuredFps = Number(data.display.measured_fps || 0);
    }

    // Update auto-detected controllers & external MIDI Learn state
    const detected = normalizeControllers(data);
    if (detected.length || Array.isArray(data.controllers) || (data.external && Array.isArray(data.external.controllers))) {
      st.controllers = detected;
      if (st.showMappings) updateControllersUI();
    }
    const ext = data.external || data.external_midi;
    if (ext && typeof ext === 'object') {
      if (typeof ext.mode === 'string' && EXTERNAL_MODES.includes(ext.mode)) {
        st.externalMidi.mode = ext.mode;
        st.options.external_mode = ext.mode;
        st.pedalboard.ext_knobs = ext.mode;
      }
      if (typeof ext.enabled === 'boolean') st.externalMidi.enabled = ext.enabled;
      if (typeof ext.learn_active === 'boolean') st.externalMidi.learn_active = ext.learn_active;
      if (typeof ext.learn_target === 'string' && ext.learn_target) st.externalMidi.learn_target = ext.learn_target;
      if (ext.mappings && typeof ext.mappings === 'object') st.externalMidi.mappings = ext.mappings;
      else if (ext.cc_map && typeof ext.cc_map === 'object') st.externalMidi.mappings = ext.cc_map;
      const lastEv = ext.last_event || ext.last_cc;
      if (lastEv && typeof lastEv === 'object') {
        st.externalMidi.lastEvent = Object.assign({ ts: Date.now() }, lastEv, {
          controller: lastEv.controller || lastEv.source || lastEv.port || 'External MIDI',
          raw: lastEv.raw_value != null ? lastEv.raw_value : lastEv.raw,
        });
      }
      if (st.showMappings) {
        updateExternalLearnUI();
        updateExternalCcBadge();
      }
    }

    // Sync Layout, Looper Sublayout, Drum Editor & MPE Synth state
    if (typeof data.layout === 'string' && data.layout) {
      st.layout = data.layout;
      const sub = deriveLooperSublayout(data.layout);
      if (sub) st.looperSublayout = sub;
    }
    if (typeof data.looper_sublayout === 'string' && data.looper_sublayout) {
      st.looperSublayout = data.looper_sublayout;
    }
    if (data.drum_editor && typeof data.drum_editor === 'object') {
      st.drumEditor = Object.assign({}, st.drumEditor, data.drum_editor, {
        params: Object.assign({}, st.drumEditor.params, (data.drum_editor.params && typeof data.drum_editor.params === 'object') ? data.drum_editor.params : null),
      });
    }
    if (data.synth && typeof data.synth === 'object') {
      st.synth = Object.assign({}, st.synth, data.synth);
    }

    if (data.looper && Array.isArray(data.looper.slots)) {
      // HX.looperAudio is the live authoritative WebAudio loop engine; never let a stale
      // server poll clobber client-side armed / recording / playing loop slots!
      if (HX.looperAudio && typeof HX.looperAudio.getState === 'function') {
        syncLooperFromAudioEngine();
      } else if (Date.now() - lastLocalLooperActionMs > 450) {
        st.looper = data.looper;
      }
    }
    if (data.pedalboard) {
      st.pedalboard = Object.assign({}, st.pedalboard, data.pedalboard);
      syncOptionsToState(data.pedalboard);
      syncPedalboardSubbarUI();
    }
    if (data.options && typeof data.options === 'object') {
      syncOptionsToState(data.options);
      syncPedalboardSubbarUI();
    }
    if (data.visualizer && typeof data.visualizer === 'object') {
      const dv = data.visualizer;
      if (typeof dv.style === 'string' && dv.style) st.visualizer.style = dv.style;
      if (dv.gain != null) st.visualizer.gain = clamp(dv.gain, 0.1, 4.0);
      if (dv.decay != null) st.visualizer.decay = clamp(dv.decay, 0.1, 0.98);
      if (dv.hue_shift != null) {
        const rh = Number(dv.hue_shift);
        st.visualizer.hue_shift = Math.abs(rh) > 1.0 ? (((rh / 360) % 1) + 1) % 1 : ((rh % 1) + 1) % 1;
      }
      if (dv.saturation != null) st.visualizer.saturation = clamp(dv.saturation, 0, 1);
      if (dv.speed != null) st.visualizer.speed = clamp(dv.speed, 0.05, 4.0);
      if (dv.pad_bright != null) st.visualizer.pad_bright = clamp(dv.pad_bright, 0.15, 1.0);
      if (typeof dv.mirror === 'boolean') st.visualizer.mirror = dv.mirror;
    }
    if (data.morph) st.morph = Object.assign({}, st.morph, data.morph);
    if (data.touch_strip) { st.touchStrip = Object.assign({}, st.touchStrip, data.touch_strip); syncTouchStripUI(); }
    if (data.review) st.review = Object.assign({}, st.review, data.review);
    if (data.drummer) st.drummer = Object.assign({}, st.drummer, data.drummer);
    if (data.led_grid) {
      st.ledGrid = data.led_grid;
      if (st.showPads) renderPadMatrix();
    }
    if (data.mappings) {
      st.mappings = data.mappings;
    }
    if (typeof data.event_seq === 'number' && data.event_seq > st.eventSeq) {
      st.eventSeq = data.event_seq;
    }

    if (Array.isArray(data.events) && data.events.length) {
      processPushEvents(data.events, data.display_owner_client);
      renderNow(true);
    }

    // Automatically keep single-flight background Push 3 USB & MIDI sync alive whenever hardware is connected
    if (st.hardwareConnected) {
      startLoop();
    }

    syncHeaderBadge();
    if (HX.looperView && typeof HX.looperView.syncFromPush === 'function') {
      try { HX.looperView.syncFromPush(data); } catch (_) {}
    }
    if (typeof HX.emit === 'function') {
      try { HX.emit('push3_status', data); } catch (_) {}
    }
  }

  function bytesToBase64(u8) {
    let bin = '';
    const chunk = 0x8000;
    for (let i = 0; i < u8.length; i += chunk) {
      bin += String.fromCharCode.apply(null, u8.subarray(i, i + chunk));
    }
    return btoa(bin);
  }

  function shouldLoopRun() {
    return Boolean(attachedCanvasEl || st.open || st.hardwareConnected);
  }

  function getActiveCanvas() {
    if (attachedCanvasEl) return attachedCanvasEl;
    if (st.open && canvasEl) return canvasEl;
    if (st.hardwareConnected && typeof document !== 'undefined' && typeof document.createElement === 'function') {
      if (!offscreenCanvasEl) {
        offscreenCanvasEl = document.createElement('canvas');
        offscreenCanvasEl.width = 960;
        offscreenCanvasEl.height = 160;
      }
      return offscreenCanvasEl;
    }
    return null;
  }

  function attachCanvas(targetCanvas) {
    if (!targetCanvas) return false;
    attachedCanvasEl = targetCanvas;
    startLoop();
    renderNow(true);
    return true;
  }

  function detachCanvas(targetCanvas) {
    if (!targetCanvas || attachedCanvasEl === targetCanvas) {
      attachedCanvasEl = null;
    }
    if (!shouldLoopRun()) {
      stopLoop();
    }
    return true;
  }

  function sendRawFrame(bgr565, seq, force) {
    const isFocused = (typeof document !== 'undefined' && typeof document.hasFocus === 'function')
      ? (document.hasFocus() && !document.hidden)
      : true;
    const url = '/api/daw/push/frame-raw?client_id=' + encodeURIComponent(st.clientId)
      + '&seq=' + encodeURIComponent(String(seq))
      + '&force=' + (force ? '1' : '0')
      + '&focused=' + (isFocused ? '1' : '0');
    const hdrs = Object.assign({}, apiHeaders(false), { 'Content-Type': 'application/octet-stream' });
    return fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: hdrs,
      body: bgr565,
    }).then((r) => {
      if (r && r.status === 404) {
        return apiPost('/api/daw/push/frame', {
          format: 'bgr565',
          data_b64: bytesToBase64(bgr565),
          client_id: st.clientId,
          seq,
          force: !!force,
          focused: isFocused,
        });
      }
      return null;
    }).catch(() => null);
  }

  function maybePushToHardware(renderState, force) {
    if (!st.streamToHardware) return;
    // Never let a background/hidden tab fight the foreground tab for the physical Push 3 LCD
    if (typeof document !== 'undefined' && document.hidden) return;
    const now = performance.now ? performance.now() : Date.now();
    const activeCanvas = getActiveCanvas();
    // Single-flight raw binary BGR565 streaming (up to 60fps) with pending-frame coalescing so rapid knob turns never lag or drop
    if (st.hardwareConnected && activeCanvas && HX.pushPedalboard) {
      if (st.frameInFlight) {
        if (force) st.framePending = true;
        return;
      }
      if (!force && now - st.lastFramePushMs < 16) return;
      st.lastFramePushMs = now;
      st.framePending = false;
      const bgr565 = HX.pushPedalboard.packCanvasToBgr565(activeCanvas);
      if (bgr565) {
        st.frameInFlight = true;
        st.frameSeq += 1;
        sendRawFrame(bgr565, st.frameSeq, !!force).finally(() => {
          st.frameInFlight = false;
          if (st.framePending) {
            st.framePending = false;
            renderNow(true);
          }
        });
      }
    } else if (st.hardwareConnected && (force || now - st.lastStatePushMs >= 400)) {
      st.lastStatePushMs = now;
      const sessionTracksPayload = getSessionTracks().slice(0, 8).map((t) => ({
        id: t.id,
        name: t.name,
        color: t.color || null,
        mute: !!t.mute,
        solo: !!t.solo,
        arm: !!t.arm,
        faderDb: Number(t.faderDb != null ? t.faderDb : 0),
        selected: !!(HX.S && HX.S.ui && HX.S.ui.trackId === t.id),
        slots: Array.from({ length: 8 }, (_, si) => getSessionSlotInfo(t, si)),
      }));
      apiPost('/api/daw/push/state', {
        view: renderState.view,
        layout: renderState.layout,
        looper_sublayout: renderState.looper_sublayout,
        track_name: renderState.track_name,
        tempo: renderState.tempo,
        device: renderState.device,
        devices: renderState.devices,
        tracks: sessionTracksPayload,
        selected_device_idx: renderState.selected_device_idx,
        dj: renderState.dj,
        pedalboard: renderState.pedalboard,
        options: renderState.options,
        drum_editor: renderState.drum_editor,
        synth: renderState.synth,
        visualizer: renderState.visualizer,
        gr_db: renderState.gr_db,
        phase: renderState.phase,
      });
    }
  }

  function renderNow(forcePush) {
    const activeCanvas = getActiveCanvas();
    if (!activeCanvas || !HX.pushPedalboard) return;
    const renderState = buildRenderState();
    HX.pushPedalboard.render(activeCanvas, renderState);
    if (forcePush) maybePushToHardware(renderState, true);
  }

  function tickLoop() {
    if (!shouldLoopRun()) {
      rafId = null;
      stopLoop();   // nothing to draw and no controller: no timers or event stream left running either
      return;
    }
    const now = performance.now ? performance.now() : Date.now();
    // Skip idle redraws while tab is hidden or a hardware frame upload is already in flight
    if ((typeof document !== 'undefined' && document.hidden) || st.frameInFlight) {
      rafId = requestAnimationFrame(tickLoop);
      return;
    }
    // Keep animated modes fluid (~20-30fps idle) while static modes (DJ / Pedalboard / Mixer)
    // rest at ~8fps idle so interactive knob turns always get an uncontested ~16ms frame via renderNow(true).
    const animated = st.mode === 'visualizer' || st.mode === 'looper' || st.mode === 'mpe' || st.mode === 'modular' || st.mode === 'morph' || st.mode === 'drummer';
    const minIdleMs = animated ? 34 : 120;
    if ((now - st.lastBgRenderMs) < minIdleMs) {
      rafId = requestAnimationFrame(tickLoop);
      return;
    }
    st.lastBgRenderMs = now;
    st.phase += 0.08;
    /* one failed frame must not freeze the controller's display for good: skip it and draw the next one */
    try {
      tickLooperHoldAnimations();
      const activeCanvas = getActiveCanvas();
      if (activeCanvas && HX.pushPedalboard) {
        const renderState = buildRenderState();
        HX.pushPedalboard.render(activeCanvas, renderState);
        maybePushToHardware(renderState, false);
      }
    } catch (_) {}
    rafId = requestAnimationFrame(tickLoop);
  }

  let sseSource = null;
  let sseConnected = false;
  let pendingHitRenderRaf = null;

  function scheduleHitRender() {
    if (pendingHitRenderRaf != null) return;
    if (typeof requestAnimationFrame === 'function') {
      pendingHitRenderRaf = requestAnimationFrame(() => {
        pendingHitRenderRaf = null;
        renderNow(true);
      });
    } else {
      renderNow(true);
    }
  }

  function applyFastEventPayload(res) {
    if (!res || !res.ok) return;
    if (typeof res.hardware_connected === 'boolean') setHardwareConnected(res.hardware_connected);
    if (Array.isArray(res.touched_encoders) && res.touched_encoders.length === 8) {
      let touchChanged = false;
      for (let i = 0; i < 8; i++) {
        const nextT = !!res.touched_encoders[i];
        if (st.touchedEncoders[i] !== nextT) {
          st.touchedEncoders[i] = nextT;
          touchChanged = true;
        }
      }
      if (touchChanged) syncEncoderHighlightUI();
    }
    if (typeof res.event_seq === 'number' && res.event_seq > st.eventSeq) {
      st.eventSeq = res.event_seq;
    }
    if (Array.isArray(res.events) && res.events.length) {
      // Process audio triggers FIRST before any Canvas/DOM redraw
      processPushEvents(res.events, res.display_owner_client);
      scheduleHitRender();
    }
  }

  // Global 1-click / Shift+Esc MIDI Panic (silences all synth, drum, modular & fallback voices)
  HX.midiPanic = function midiPanic() {
    try { if (HX.mpeSynth && typeof HX.mpeSynth.panic === 'function') HX.mpeSynth.panic(); } catch (_) {}
    try { if (HX.mpeDrums && typeof HX.mpeDrums.stopAll === 'function') HX.mpeDrums.stopAll(); } catch (_) {}
    try { if (HX.mpeDrums && typeof HX.mpeDrums.releaseAll === 'function') HX.mpeDrums.releaseAll(); } catch (_) {}
    try { if (HX.looperAudio && typeof HX.looperAudio.panicSynth === 'function') HX.looperAudio.panicSynth(); } catch (_) {}
    try { if (HX.modularAudio && typeof HX.modularAudio.panic === 'function') HX.modularAudio.panic(); } catch (_) {}
    try { if (HX.modularAudio && typeof HX.modularAudio.allNotesOff === 'function') HX.modularAudio.allNotesOff(); } catch (_) {}
    if (typeof document !== 'undefined') {
      const btn = document.getElementById('btnMidiPanic');
      if (btn) {
        btn.classList.add('is-flashing');
        setTimeout(() => btn.classList.remove('is-flashing'), 260);
      }
    }
    if (HX.toast) HX.toast('MIDI Panic — All Notes Off', 1400);
    return true;
  };
  if (typeof document !== 'undefined') {
    const wirePanicBtn = () => {
      const btn = document.getElementById('btnMidiPanic');
      if (btn && !btn._hxPanicWired) {
        btn._hxPanicWired = true;
        btn.addEventListener('click', () => HX.midiPanic());
      }
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wirePanicBtn);
    else wirePanicBtn();
  }
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('keydown', (e) => {
      if (!e || e.defaultPrevented) return;
      if (e.key !== 'Escape' || !e.shiftKey) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const t = e.target;
      const tag = t && t.tagName ? String(t.tagName).toUpperCase() : '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (t && t.isContentEditable)) return;
      if (HX.modalOpen && HX.modalOpen()) return;
      if (typeof e.preventDefault === 'function') e.preventDefault();
      if (typeof e.stopPropagation === 'function') e.stopPropagation();
      HX.midiPanic();
    });
  }

  // Direct zero-HTTP MIDI fast-path hook (for native WKWebView CoreMIDI or browser WebMIDI)
  HX._onFastMidi = function onFastMidi(b0, b1, b2) {
    const cmd = b0 & 0xf0;
    const ch = b0 & 0x0f;
    if (cmd === 0x90 && b2 > 0) {
      const vel = clamp(b2 / 127, 0.05, 1.0);
      if (st.mode === 'looper' && st.layout === 'looper_drums' && b1 >= 36 && b1 <= 59) {
        const idx = b1 - 36;
        const pad = HX.mpeDrums && typeof HX.mpeDrums.getPadByCoords === 'function'
          ? HX.mpeDrums.getPadByCoords(Math.floor(idx / 8), idx % 8) : null;
        if (pad && HX.mpeDrums && typeof HX.mpeDrums.trigger === 'function') {
          HX.mpeDrums.trigger(pad.id, vel, { channel: ch });
          return true;
        }
      }
      if (HX.mpeSynth && typeof HX.mpeSynth.noteOn === 'function' && (st.mode === 'mpe' || st.layout === 'looper_synth')) {
        HX.mpeSynth.noteOn('fast-' + ch + '-' + b1, b1, vel, { channel: ch });
        return true;
      }
    } else if (cmd === 0x80 || (cmd === 0x90 && b2 === 0)) {
      if (HX.mpeSynth && typeof HX.mpeSynth.noteOff === 'function') {
        HX.mpeSynth.noteOff('fast-' + ch + '-' + b1);
      }
    }
    return false;
  };

  function startSseStream() {
    if (sseSource || typeof EventSource !== 'function') return;
    try {
      const sinceParam = st.eventSeq > 0 ? String(st.eventSeq) : 'latest';
      const es = new EventSource('/api/daw/push/stream?since=' + sinceParam);
      sseSource = es;
      es.onopen = () => { sseConnected = true; };
      es.onmessage = (msg) => {
        sseConnected = true;
        try {
          applyFastEventPayload(JSON.parse(msg.data));
        } catch (_) {}
      };
      es.onerror = () => {
        sseConnected = false;
      };
    } catch (_) {
      sseConnected = false;
    }
  }

  function stopSseStream() {
    sseConnected = false;
    if (sseSource) {
      try { sseSource.close(); } catch (_) {}
      sseSource = null;
    }
  }

  function startLoop() {
    if (rafId == null && typeof requestAnimationFrame === 'function') {
      rafId = requestAnimationFrame(tickLoop);
    }
    startSseStream();
    if (!eventsTimer) {
      let lastEventsPollMs = 0;
      let eventsBackoffMs = 64;
      eventsTimer = setInterval(async () => {
        if (sseConnected && sseSource && sseSource.readyState === 1) { eventsBackoffMs = 64; return; } // Instant SSE push active (<2ms)
        if (st.eventsInFlight) return;
        if (typeof document !== 'undefined' && document.hidden) return;
        const nowEv = Date.now();
        const interval = st.hardwareConnected ? 24 : eventsBackoffMs;
        if (nowEv - lastEventsPollMs < interval) return;
        lastEventsPollMs = nowEv;
        st.eventsInFlight = true;
        try {
          const res = await apiGet('/api/daw/push/events?since=' + st.eventSeq);
          if (res) {
            eventsBackoffMs = st.hardwareConnected ? 24 : 500;
            applyFastEventPayload(res);
          } else {
            eventsBackoffMs = Math.min(3000, eventsBackoffMs * 2);
          }
        } finally {
          st.eventsInFlight = false;
        }
      }, 24);
    }
    if (!pollTimer) {
      let statusInFlight = false;
      pollTimer = setInterval(async () => {
        if (typeof document !== 'undefined' && document.hidden) return;
        /* a slow answer must not pile up requests: wait for the last one before asking again */
        if (statusInFlight) return;
        statusInFlight = true;
        try {
          const res = await apiGet('/api/daw/push/status?since=' + st.eventSeq);
          if (res) ingestServerStatus(res);
        } catch (_) {
          /* a bad reply is skipped: the next check runs as usual */
        } finally {
          statusInFlight = false;
        }
      }, 750);
    }
  }

  function stopLoop() {
    stopSseStream();
    if (pendingHitRenderRaf != null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(pendingHitRenderRaf);
      pendingHitRenderRaf = null;
    }
    if (rafId != null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    if (eventsTimer) {
      clearInterval(eventsTimer);
      eventsTimer = null;
    }
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  /* ── UI Builders (Strict CSP Safe) ── */
  function syncHeaderBadge() {
    if (!badgeEl) return;
    badgeEl.className = 'p3-hw-badge' + (st.hardwareConnected ? ' is-live' : '');
    const fpsTxt = st.hardwareConnected && st.measuredFps > 0 ? ' · ' + Math.round(st.measuredFps) + ' FPS' : '';
    badgeEl.textContent = (st.hardwareConnected ? '● ' + st.hardwareModel : '○ Virtual 960×160 Mirror') + fpsTxt;
  }

  function syncPedalboardSubbarUI() {
    if (singleBtnEl) {
      const on = st.pedalboard.view === 'single';
      singleBtnEl.classList.toggle('is-active', on);
      singleBtnEl.setAttribute('aria-pressed', String(on));
    }
    if (boardBtnEl) {
      const on = st.pedalboard.view === 'board';
      boardBtnEl.classList.toggle('is-active', on);
      boardBtnEl.setAttribute('aria-pressed', String(on));
    }
    if (closeupBtnEl) {
      const on = st.pedalboard.view === 'closeup';
      closeupBtnEl.classList.toggle('is-active', on);
      closeupBtnEl.setAttribute('aria-pressed', String(on));
    }
    if (optionsBtnEl) {
      const on = !!st.pedalboard.options_open;
      optionsBtnEl.classList.toggle('is-active', on);
      optionsBtnEl.setAttribute('aria-pressed', String(on));
    }
    if (parBtnEl) {
      const on = !!st.pedalboard.parallel_split;
      parBtnEl.classList.toggle('is-active', on);
      parBtnEl.setAttribute('aria-pressed', String(on));
    }
    const showPb = st.mode === 'pedalboard';
    const showLooper = st.mode === 'looper';
    if (pbBtnGroupEl) pbBtnGroupEl.hidden = !showPb && !st.pedalboard.options_open;
    if (looperHintEl) looperHintEl.hidden = !showLooper;
    if (pbSubbarEl) pbSubbarEl.hidden = !(showPb || showLooper || st.pedalboard.options_open);
  }

  function syncModeButtons() {
    for (const k in modeBtns) {
      const btn = modeBtns[k];
      const on = k === st.mode;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-pressed', String(on));
    }
    syncPedalboardSubbarUI();
    syncTouchStripUI();
  }

  function syncEncoderHighlightUI() {
    for (let i = 0; i < encEls.length; i++) {
      encEls[i].classList.toggle('is-touched', !!st.touchedEncoders[i]);
    }
  }

  function setMode(mode, manual) {
    if (!MODES.some((m) => m.id === mode)) return;
    st.mode = mode;
    st.bank = 0;
    if (mode === 'dj') {
      st.djDetailIdx = -1;
      if (HX.djState && !HX.djState.connected && typeof HX.djSyncEngine === 'function') {
        try { HX.djSyncEngine(false, { quiet: true }); } catch (_) {}
      }
    }
    syncModeButtons();
    apiPost('/api/daw/push/mode', { mode, auto_switch: st.autoSwitch, bank: 0 }).then((res) => {
      if (res) ingestServerStatus(res);
    });
    if (st.showPads) renderPadMatrix();
    renderNow(true);
  }

  function touchEncoder(idx, touched) {
    const i = clamp(idx, 0, 7);
    st.touchedEncoders[i] = !!touched;
    syncEncoderHighlightUI();
    apiPost('/api/daw/push/input', { kind: 'encoder_touch', encoder: i, touched: !!touched });
    renderNow(true);
  }

  function ensurePadMatrixBuilt() {
    if (!padsHostEl) return;
    if (padEls && padsHostEl.children.length === 64) return;
    while (padsHostEl.firstChild) padsHostEl.removeChild(padsHostEl.firstChild);
    padEls = Array.from({ length: 8 }, () => new Array(8));
    // Render top row (row 7) down to bottom row (row 0) just like physical Push 3
    for (let r = 7; r >= 0; r--) {
      for (let c = 0; c < 8; c++) {
        const pad = el('button', {
          type: 'button',
          className: 'p3-pad',
          'data-row': String(r),
          'data-col': String(c),
        });
        pad.addEventListener('pointerdown', (e) => {
          e.preventDefault();
          pad.classList.add('is-pressed');
          handlePadInteraction(r, c, true);
        });
        const rel = () => {
          if (pad.classList.contains('is-pressed')) {
            pad.classList.remove('is-pressed');
            handlePadInteraction(r, c, false);
          }
        };
        pad.addEventListener('pointerup', rel);
        pad.addEventListener('pointerleave', rel);
        pad.addEventListener('pointercancel', rel);
        padEls[r][c] = pad;
        padsHostEl.appendChild(pad);
      }
    }
  }

  function renderPadMatrix() {
    if (!padsHostEl) return;
    ensurePadMatrixBuilt();
    const grid = st.ledGrid;
    const isViz = st.mode === 'visualizer';
    for (let r = 7; r >= 0; r--) {
      for (let c = 0; c < 8; c++) {
        const pad = padEls[r][c];
        if (!pad) continue;
        const cell = grid && grid[r] && grid[r][c] ? grid[r][c] : null;
        let rgb = cell && cell.rgb ? cell.rgb : [42, 48, 60];
        let label = cell && cell.label ? cell.label : '';
        if (isViz && (!cell || !cell.rgb || (rgb[0] <= 18 && rgb[1] <= 18 && rgb[2] <= 24))) {
          const baseHue = Math.abs(st.visualizer.hue_shift || 0) <= 1 ? ((st.visualizer.hue_shift || 0) * 360) : (st.visualizer.hue_shift || 0);
          const hue = (baseHue + c * 42 + r * 14) % 360;
          const lit = clamp(0.28 + 0.32 * (st.visualizer.pad_bright || 1.0) * (st.visualizer.bands[c] || 0.5), 0.16, 0.62);
          rgb = hslToRgb(hue, st.visualizer.saturation != null ? st.visualizer.saturation : 1.0, lit);
          if (!label && r === 7) label = 'B' + (c + 1);
        } else if (st.mode === 'session') {
          const sTracks = getSessionTracks();
          const tr = sTracks[c];
          if (tr) {
            const slotIdx = 7 - r;
            const slotInfo = getSessionSlotInfo(tr, slotIdx);
            if (slotInfo.state === 'playing') {
              rgb = [54, 216, 118];
              label = (slotInfo.name || ('S' + (slotIdx + 1))).slice(0, 7);
            } else if (slotInfo.state === 'recording' || slotInfo.state === 'overdubbing') {
              rgb = [238, 58, 68];
              label = 'REC';
            } else if (slotInfo.state === 'queued' || slotInfo.state === 'launching') {
              rgb = [152, 232, 74];
              label = (slotInfo.name || ('S' + (slotIdx + 1))).slice(0, 7);
            } else if (!slotInfo.empty) {
              rgb = hexToRgbTriplet(slotInfo.color) || [52, 138, 245];
              label = (slotInfo.name || ('S' + (slotIdx + 1))).slice(0, 7);
            } else if (tr.arm) {
              rgb = [96, 28, 34];
              label = '●';
            } else {
              rgb = [20, 24, 30];
              label = '';
            }
          } else {
            rgb = [12, 14, 18];
            label = '';
          }
        } else if (st.mode === 'mixer') {
          const mTracks = getSessionTracks();
          const tr = mTracks[c];
          if (tr) {
            const selId = HX.S && HX.S.ui && HX.S.ui.trackId;
            if (r === 7) {
              rgb = tr.id === selId ? [242, 244, 248] : (hexToRgbTriplet(tr.color) || [52, 138, 245]);
              label = String(tr.name || ('T' + (c + 1))).slice(0, 7);
            } else if (r === 2) {
              rgb = tr.mute ? [246, 148, 42] : [48, 54, 64];
              label = 'MUTE';
            } else if (r === 1) {
              rgb = tr.solo ? [46, 212, 232] : [48, 54, 64];
              label = 'SOLO';
            } else if (r === 0) {
              rgb = tr.arm ? [238, 58, 68] : [48, 54, 64];
              label = 'ARM';
            } else {
              rgb = [22, 26, 32];
              label = '';
            }
          } else {
            rgb = [12, 14, 18];
            label = '';
          }
        } else if (st.mode === 'looper' && r === 7 && st.looper.slots[c]) {
          const sl = st.looper.slots[c];
          if (!label) label = 'L' + (c + 1) + ' ' + String(sl.state || 'empty').slice(0, 3).toUpperCase();
        }
        pad.style.setProperty('--pad-rgb', rgb[0] + ',' + rgb[1] + ',' + rgb[2]);
        pad.textContent = label;
        if (cell && typeof cell.pressed === 'boolean' && !looperGestures[c].down) {
          pad.classList.toggle('is-pressed', cell.pressed);
        }
      }
    }
  }

  /* ── Customize Drawer: Auto-Detected Controllers + External Knob MIDI Learn ── */
  function updateControllersUI() {
    if (!extControllersListEl) return;
    while (extControllersListEl.firstChild) extControllersListEl.removeChild(extControllersListEl.firstChild);

    if (!st.controllers.length) {
      extControllersListEl.appendChild(
        el('span', {
          className: 'p3-ctrl-chip is-virtual',
          text: '○ Virtual Mirror · Plug in Ableton Push 3, Port 3 (Ext USB/TRS), or any USB MIDI Knob Box',
        })
      );
      return;
    }

    for (let i = 0; i < st.controllers.length; i++) {
      const ctrl = st.controllers[i];
      const dot = ctrl.connected ? '● ' : '○ ';
      extControllersListEl.appendChild(
        el('span', {
          className: 'p3-ctrl-chip' + (ctrl.connected ? ' is-connected' : ''),
          'data-ctrl-kind': ctrl.kind || 'midi',
          text: dot + ctrl.name,
        })
      );
    }
  }

  function updateExternalLearnUI() {
    if (extTargetSelectEl && st.externalMidi.learn_target) {
      extTargetSelectEl.value = st.externalMidi.learn_target;
    }
    if (extLearnBtnEl) {
      const on = !!st.externalMidi.learn_active;
      extLearnBtnEl.classList.toggle('is-learning', on);
      extLearnBtnEl.classList.toggle('is-active', on);
      extLearnBtnEl.setAttribute('aria-pressed', String(on));
      extLearnBtnEl.textContent = on ? '● Learning… Turn Knob' : 'Learn External Knob';
    }
  }

  function updateExternalCcBadge() {
    if (!extCcBadgeEl) return;
    const ev = st.externalMidi.lastEvent;
    if (!ev || (ev.cc == null && ev.value == null)) {
      extCcBadgeEl.className = 'p3-ext-cc-badge';
      extCcBadgeEl.textContent = 'Last Ext CC: —';
      return;
    }
    const ccStr = ev.cc != null ? ('CC ' + ev.cc) : 'MIDI';
    const chStr = 'Ch ' + (Number(ev.channel || 0) + 1);
    const valStr = ev.raw != null
      ? ('Val ' + ev.raw)
      : (ev.value != null ? ('Val ' + (ev.value <= 1 ? Math.round(ev.value * 127) : Math.round(ev.value))) : '');
    const srcStr = ev.controller ? (' · ' + ev.controller) : '';
    extCcBadgeEl.className = 'p3-ext-cc-badge is-live';
    extCcBadgeEl.textContent = [ccStr, chStr, valStr].filter(Boolean).join(' · ') + srcStr;
  }

  function postExternalLearnState() {
    return apiPost('/api/daw/push/external', {
      learn_active: st.externalMidi.learn_active,
      learn_target: st.externalMidi.learn_target,
    }).then((res) => {
      if (res && typeof res === 'object') {
        if (res.external) {
          if (typeof res.external.learn_active === 'boolean') st.externalMidi.learn_active = res.external.learn_active;
          if (typeof res.external.learn_target === 'string') st.externalMidi.learn_target = res.external.learn_target;
        }
        if (Array.isArray(res.controllers)) {
          st.controllers = normalizeControllers(res);
          updateControllersUI();
        }
        updateExternalLearnUI();
      }
      return res;
    });
  }

  function renderMappingsEditor() {
    if (!mappingsHostEl) return;
    while (mappingsHostEl.firstChild) mappingsHostEl.removeChild(mappingsHostEl.firstChild);

    // Section 1: Auto-Detected Controllers (Push 3 / Port 3 Ext / External USB Knob Box)
    extControllersListEl = el('div', { className: 'p3-ctrl-list' });
    updateControllersUI();
    const rescanBtn = el('button', {
      type: 'button',
      className: 'p3-btn',
      text: 'Rescan MIDI',
      onclick: async () => {
        const res = await apiPost('/api/daw/push/probe', { smoke_test: false });
        if (res) {
          const det = normalizeControllers(res);
          if (det.length) st.controllers = det;
          updateControllersUI();
        }
      },
    });
    const ctrlSection = el('div', { className: 'p3-map-row p3-map-ctrl-row' },
      el('span', { className: 'p3-map-lbl', text: 'Controllers' }),
      extControllersListEl,
      rescanBtn
    );

    // Section 2: External Cheap Knob Controller One-Click MIDI Learn
    extTargetSelectEl = el('select', {
      className: 'p3-map-select',
      'aria-label': 'External Knob Learn Target',
    });
    for (let i = 0; i < EXTERNAL_LEARN_TARGETS.length; i++) {
      const optSpec = EXTERNAL_LEARN_TARGETS[i];
      const opt = el('option', { value: optSpec.value, text: optSpec.label });
      if (optSpec.value === st.externalMidi.learn_target) opt.selected = true;
      extTargetSelectEl.appendChild(opt);
    }
    extTargetSelectEl.addEventListener('change', () => {
      st.externalMidi.learn_target = extTargetSelectEl.value;
      if (st.externalMidi.learn_active) postExternalLearnState();
    });

    extLearnBtnEl = el('button', {
      type: 'button',
      className: 'p3-btn p3-learn-btn',
      'aria-pressed': String(!!st.externalMidi.learn_active),
      text: 'Learn External Knob',
      onclick: () => {
        st.externalMidi.learn_active = !st.externalMidi.learn_active;
        st.externalMidi.mode = st.externalMidi.learn_active ? 'learn' : 'auto';
        st.options.external_mode = st.externalMidi.mode;
        st.pedalboard.ext_knobs = st.externalMidi.mode;
        updateExternalLearnUI();
        postExternalLearnState();
      },
    });
    extCcBadgeEl = el('span', { className: 'p3-ext-cc-badge', text: 'Last Ext CC: —' });
    updateExternalLearnUI();
    updateExternalCcBadge();

    const extLearnSection = el('div', { className: 'p3-map-row p3-map-ext-row' },
      el('span', { className: 'p3-map-lbl', text: 'Ext Knob Learn' }),
      extTargetSelectEl,
      extLearnBtnEl,
      extCcBadgeEl
    );

    // Section 3: Encoder Sensitivity + Reset Defaults
    const sensVal = Number(st.mappings.encoder_sensitivity || 1.0);
    const sensInput = el('input', {
      type: 'range', min: '0.25', max: '3.0', step: '0.05', value: String(sensVal),
      className: 'p3-map-range',
    });
    const sensReadout = el('span', { className: 'p3-map-val', text: sensVal.toFixed(2) + 'x' });
    sensInput.addEventListener('input', () => {
      const nv = parseFloat(sensInput.value);
      sensReadout.textContent = nv.toFixed(2) + 'x';
      st.mappings.encoder_sensitivity = nv;
      apiPost('/api/daw/push/mappings', { encoder_sensitivity: nv });
      try { localStorage.setItem(LS_MAPPINGS, JSON.stringify(st.mappings)); } catch (_) {}
    });

    const resetBtn = el('button', {
      type: 'button',
      className: 'p3-btn',
      text: 'Reset Defaults',
      onclick: () => {
        apiPost('/api/daw/push/mappings', { reset: true }).then((res) => {
          if (res && res.mappings) st.mappings = res.mappings;
          st.externalMidi.learn_active = false;
          renderMappingsEditor();
        });
      },
    });

    const sensSection = el('div', { className: 'p3-map-row' },
      el('span', { className: 'p3-map-lbl', text: 'Encoder Sensitivity' }),
      sensInput,
      sensReadout,
      resetBtn
    );

    mappingsHostEl.appendChild(ctrlSection);
    mappingsHostEl.appendChild(extLearnSection);
    mappingsHostEl.appendChild(sensSection);
  }

  function buildDock() {
    if (dockEl) return dockEl;

    badgeEl = el('span', { className: 'p3-hw-badge', text: '○ Virtual 960×160 Mirror' });

    autoBtnEl = el('button', {
      type: 'button',
      className: 'p3-btn' + (st.autoSwitch ? ' is-active' : ''),
      'aria-pressed': String(st.autoSwitch),
      text: 'Auto-Mode',
      title: 'Automatically switch Push 3 mode when changing HypnoMix Studio views',
      onclick: () => {
        st.autoSwitch = !st.autoSwitch;
        writeBool(LS_AUTO_MODE, st.autoSwitch);
        autoBtnEl.classList.toggle('is-active', st.autoSwitch);
        autoBtnEl.setAttribute('aria-pressed', String(st.autoSwitch));
        apiPost('/api/daw/push/mode', { auto_switch: st.autoSwitch });
      },
    });

    const padsBtn = el('button', {
      type: 'button',
      className: 'p3-btn',
      'aria-pressed': 'false',
      text: '64 Pads',
      onclick: () => {
        st.showPads = !st.showPads;
        padsBtn.classList.toggle('is-active', st.showPads);
        padsBtn.setAttribute('aria-pressed', String(st.showPads));
        if (padsHostEl) {
          padsHostEl.hidden = !st.showPads;
          if (st.showPads) renderPadMatrix();
        }
      },
    });

    const mapBtn = el('button', {
      type: 'button',
      className: 'p3-btn',
      'aria-pressed': 'false',
      text: 'Customize',
      onclick: () => {
        st.showMappings = !st.showMappings;
        mapBtn.classList.toggle('is-active', st.showMappings);
        mapBtn.setAttribute('aria-pressed', String(st.showMappings));
        if (mappingsHostEl) {
          mappingsHostEl.hidden = !st.showMappings;
          if (st.showMappings) renderMappingsEditor();
        }
      },
    });

    const probeBtn = el('button', {
      type: 'button',
      className: 'p3-btn',
      text: 'Scan USB',
      title: 'Scan & connect Ableton Push 3 USB display + CoreMIDI ports',
      onclick: async () => {
        const res = await apiPost('/api/daw/push/probe', { smoke_test: true });
        if (res && res.display) {
          setHardwareConnected(res.display.connected);
          st.hardwareModel = res.display.model || 'Virtual 960×160 Mirror';
          const det = normalizeControllers(res);
          if (det.length) {
            st.controllers = det;
            if (st.showMappings) updateControllersUI();
          }
          syncHeaderBadge();
          if (HX.toast) HX.toast(st.hardwareConnected ? ('Connected to ' + st.hardwareModel) : 'No Push 3 USB detected (Virtual Mirror active)');
        }
      },
    });

    const closeBtn = el('button', {
      type: 'button',
      className: 'p3-btn p3-close',
      'aria-label': 'Close Push 3 LCD Mirror',
      text: '×',
      onclick: () => toggle(false),
    });

    const modeStrip = el('div', { className: 'p3-modes', role: 'tablist', 'aria-label': 'Push 3 Modes' });
    modeBtns = {};
    for (let i = 0; i < MODES.length; i++) {
      const m = MODES[i];
      const b = el('button', {
        type: 'button',
        className: 'p3-mode-btn' + (m.id === st.mode ? ' is-active' : ''),
        'data-push-mode': m.id,
        'aria-pressed': String(m.id === st.mode),
        text: m.id === 'visualizer' ? (m.icon + ' ' + m.label) : m.label,
        onclick: () => setMode(m.id, true),
      });
      modeBtns[m.id] = b;
      modeStrip.appendChild(b);
    }

    // 8 Touch-Sensitive Virtual Encoders Strip (aligned 1:1 above the 960x160 LCD)
    const encStrip = el('div', { className: 'p3-encoders', 'aria-label': 'Push 3 Touch-Sensitive Encoders' });
    encEls = [];
    for (let i = 0; i < 8; i++) {
      const cap = el('div', { className: 'p3-enc-cap' }, el('span', { className: 'p3-enc-idx', text: String(i + 1) }));
      const enc = el('button', {
        type: 'button',
        className: 'p3-enc',
        'data-enc': String(i),
        title: 'Push 3 Encoder ' + (i + 1) + ': hover/hold for capacitive touch readout, drag up/down or scroll to turn',
      }, cap);

      enc.addEventListener('pointerenter', () => touchEncoder(i, true));
      enc.addEventListener('pointerleave', () => touchEncoder(i, false));
      enc.addEventListener('wheel', (e) => {
        e.preventDefault();
        const step = e.deltaY < 0 ? 0.015 : -0.015;
        applyEncoderDelta(i, step);
        renderNow(true);
      }, { passive: false });

      enc.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        touchEncoder(i, true);
        let lastY = e.clientY;
        const onMove = (me) => {
          const dy = lastY - me.clientY;
          lastY = me.clientY;
          if (Math.abs(dy) > 0) {
            applyEncoderDelta(i, dy * (me.shiftKey ? 0.0018 : 0.006));
            renderNow(true);
          }
        };
        const onUp = () => {
          window.removeEventListener('pointermove', onMove);
          window.removeEventListener('pointerup', onUp);
          touchEncoder(i, false);
        };
        window.addEventListener('pointermove', onMove);
        window.addEventListener('pointerup', onUp);
      });

      encEls.push(enc);
      encStrip.appendChild(enc);
    }

    canvasEl = el('canvas', {
      id: 'push3LcdCanvas',
      className: 'p3-lcd-canvas',
      width: '960',
      height: '160',
      role: 'img',
      'aria-label': 'Ableton Push 3 960x160 Guitar Pedalboard LCD Mirror',
    });

    canvasEl.addEventListener('click', (e) => {
      if (!HX.pushPedalboard) return;
      const rect = canvasEl.getBoundingClientRect();
      const x = ((e.clientX - rect.left) / Math.max(1, rect.width)) * 960;
      const y = ((e.clientY - rect.top) / Math.max(1, rect.height)) * 160;
      const hit = HX.pushPedalboard.hitTest(x, y, { mode: st.mode, pedalboard: st.pedalboard, dj_detail_idx: st.djDetailIdx, synth: st.synth, looper: st.looper });
      if (!hit) {
        if (st.mode === 'visualizer') {
          const col = clamp(Math.floor(x / 120), 0, 7);
          const row = clamp(7 - Math.floor((y / 160) * 8), 0, 7);
          spawnVisualizerRipple(row, col);
          postVisualizerState({ action: 'ripple', row, col, ripple: { row, col, ts: Date.now() } });
          renderNow(true);
        }
        return;
      }
      if (hit.kind === 'scale_close') { setScaleMenuOpen(false); return; }
      if (hit.kind === 'scale_root' && hit.root) { setSynthScale(hit.root, null, null); if (typeof HX.emit === 'function') { try { HX.emit('push3_scale_change', Object.assign({}, st.synth)); } catch (_) {} } return; }
      if (hit.kind === 'scale_select' && hit.scale) { setSynthScale(null, hit.scale, null); if (typeof HX.emit === 'function') { try { HX.emit('push3_scale_change', Object.assign({}, st.synth)); } catch (_) {} } return; }
      if (hit.kind === 'scale_in_key_toggle') { setSynthScale(null, null, !st.synth.in_key); if (typeof HX.emit === 'function') { try { HX.emit('push3_scale_change', Object.assign({}, st.synth)); } catch (_) {} } return; }
      if (hit.kind === 'scale_next') {
        const SCALES = ['minor', 'major', 'dorian', 'phrygian', 'lydian', 'mixolydian', 'harmonic_minor', 'pentatonic_minor', 'pentatonic_major', 'blues', 'hirajoshi', 'chromatic'];
        const curS = String(st.synth.scale || 'minor').toLowerCase().replace(/\s+/g, '_');
        const nxt = SCALES[((SCALES.indexOf(curS) >= 0 ? SCALES.indexOf(curS) : 0) + 1) % SCALES.length];
        setSynthScale(null, nxt, null);
        if (typeof HX.emit === 'function') { try { HX.emit('push3_scale_change', Object.assign({}, st.synth)); } catch (_) {} }
        return;
      }
      if (hit.kind === 'looper_fx_bypass') { toggleLooperFxBypass(); return; }
      if (hit.kind === 'looper_fx_reset') { resetLooperFx(); return; }
      if (hit.kind === 'looper_fx_switch' && hit.fx_mode) { setLooperFxMode(hit.fx_mode, false); return; }
      if (hit.kind === 'looper_fx_drop') { resetLooperFx('master', { dropOnly: true }); return; }
      if (hit.kind === 'looper_fx_close') { setLooperFxMode('none', false); return; }
      if (hit.kind === 'dj_pedal_open') { setDjDetail(hit.index); return; }
      if (hit.kind === 'dj_pedal_back') { setDjDetail(-1); return; }
      if (hit.kind === 'dj_pedal_toggle') { toggleDjPedal(hit.index); return; }
      if (hit.kind === 'dj_pedal_reset') { resetDjPedal(hit.index); return; }
      if (hit.kind === 'options_close') { setOptionsOpen(false); return; }
      if (hit.kind === 'options_toggle') { setOptionsOpen(!st.pedalboard.options_open); return; }
      if (hit.kind === 'option_tile' && hit.index != null) {
        applyOptionEncoder(clamp(hit.index, 0, 7), 0.1, null);
        renderNow(true);
        return;
      }
      if (hit.kind === 'visualizer_style') {
        const curI = VIZ_STYLES.indexOf(st.visualizer.style);
        st.visualizer.style = VIZ_STYLES[((curI >= 0 ? curI : 0) + 1) % VIZ_STYLES.length];
        postVisualizerState();
        renderNow(true);
        return;
      }
      if (hit.kind === 'visualizer_ripple') {
        const col = clamp(Math.floor((hit.x != null ? hit.x : (x / 960)) * 8), 0, 7);
        const row = clamp(7 - Math.floor((hit.y != null ? hit.y : (y / 160)) * 8), 0, 7);
        spawnVisualizerRipple(row, col);
        postVisualizerState({ action: 'ripple', row, col, ripple: { row, col, ts: Date.now() } });
        renderNow(true);
        return;
      }
      if (hit.kind === 'bypass') toggleSelectedDeviceBypass();
      else if (hit.kind === 'board_bypass') toggleSelectedDeviceBypass(hit.index);
      else if (hit.kind === 'board_select') {
        st.selectedDeviceIdx = hit.index;
        setPedalboardView(hit.view && PEDALBOARD_VIEWS.includes(hit.view) ? hit.view : 'single');
      }
      else if (hit.kind === 'device_tab') { st.selectedDeviceIdx = hit.index; renderNow(true); }
      else if (hit.kind === 'closeup_page') { st.bank = (st.bank + 1) % 2; renderNow(true); }
      else if (hit.kind === 'closeup_toggle') setPedalboardView(st.pedalboard.view === 'closeup' ? 'single' : 'closeup');
      else if (hit.kind === 'view_change' && hit.view) setPedalboardView(hit.view);
      else if (hit.kind === 'looper_input') {
        const curI = LOOPER_INPUT_SOURCES.indexOf(st.looper.input_source || 'synth');
        const nxtIn = LOOPER_INPUT_SOURCES[((curI >= 0 ? curI : 0) + 1) % LOOPER_INPUT_SOURCES.length];
        st.looper.input_source = nxtIn;
        st.options.looper_input = nxtIn;
        if (HX.looperAudio && typeof HX.looperAudio.setGlobalInput === 'function' && nxtIn !== 'daw_bus') {
          HX.looperAudio.setGlobalInput(nxtIn);
        }
        apiPost('/api/daw/push/looper', { action: 'set_input', input_source: nxtIn });
        renderNow(true);
      }
      else if (hit.kind === 'looper_cycle') {
        const nxtC = st.looper.cycle_order === 'rec_overdub_play' ? 'rec_play_overdub' : 'rec_overdub_play';
        st.looper.cycle_order = nxtC;
        if (HX.looperAudio && typeof HX.looperAudio.setCycleOrder === 'function') {
          HX.looperAudio.setCycleOrder(nxtC);
        }
        apiPost('/api/daw/push/looper', { action: 'set_cycle_order', cycle_order: nxtC });
        renderNow(true);
      }
      else if (hit.kind === 'review_ab') { st.review.ab_bypass = !st.review.ab_bypass; apiPost('/api/daw/push/review', { ab_bypass: st.review.ab_bypass }); renderNow(true); }
      else if (hit.kind === 'review_approve') { const cur = st.review.findings[st.review.index]; if (cur) cur.decision = 'approved'; apiPost('/api/daw/push/review', { decision: 'approved' }); renderNow(true); }
      else if (hit.kind === 'review_decline') { const cur = st.review.findings[st.review.index]; if (cur) cur.decision = 'declined'; apiPost('/api/daw/push/review', { decision: 'declined' }); renderNow(true); }
    });

    canvasEl.addEventListener('pointerdown', (e) => {
      if (!HX.pushPedalboard) return;
      const rect = canvasEl.getBoundingClientRect();
      const x0 = ((e.clientX - rect.left) / Math.max(1, rect.width)) * 960;
      const y0 = ((e.clientY - rect.top) / Math.max(1, rect.height)) * 160;

      // Support tap / double-tap / hold-to-clear directly on LCD Looper slot rings!
      if (st.mode === 'looper' && !(st.synth && st.synth.scale_menu_open)) {
        const hit = HX.pushPedalboard.hitTest(x0, y0, { mode: 'looper', pedalboard: st.pedalboard, synth: st.synth, looper: st.looper });
        if (hit && hit.kind === 'looper_slot') {
          e.preventDefault();
          const slotCol = clamp(hit.slot, 0, 7);
          handleLooperSlotPress(slotCol, true);
          const onUp = () => {
            window.removeEventListener('pointerup', onUp);
            window.removeEventListener('pointercancel', onUp);
            handleLooperSlotPress(slotCol, false);
          };
          window.addEventListener('pointerup', onUp);
          window.addEventListener('pointercancel', onUp);
        }
        return;
      }

      if (st.mode !== 'morph') return;
      const updateMorph = (ev, active) => {
        const r2 = canvasEl.getBoundingClientRect();
        const x = ((ev.clientX - r2.left) / Math.max(1, r2.width)) * 960;
        const y = ((ev.clientY - r2.top) / Math.max(1, r2.height)) * 160;
        const hit = HX.pushPedalboard.hitTest(x, y, { mode: 'morph' });
        if (!hit || hit.kind !== 'morph_xy') return;
        st.morph.x = hit.x; st.morph.y = hit.y; st.morph.z = active ? 0.88 : 0; st.morph.active = !!active;
        applyMorphToDj();
        apiPost('/api/daw/push/morph', st.morph);
        renderNow(true);
      };
      updateMorph(e, true);
      const onMove = (me) => updateMorph(me, true);
      const onUp = (ue) => {
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        updateMorph(ue, false);
      };
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
    });

    // Interactive Left Touch Strip Ribbon (mirrors physical Push 3 touch strip!)
    stripLblEl = el('span', { className: 'p3-strip-lbl', text: 'FILTER' });
    stripFillEl = el('div', { className: 'p3-strip-fill' });
    const stripTrack = el('div', {
      className: 'p3-strip-track',
      role: 'slider',
      'aria-label': 'Push 3 Touch Strip Ribbon',
      title: 'Push 3 Touch Strip Ribbon (adapts per mode: Filter / Crossfader / Tape Speed / Pitch Glide / Rainbow Hue)',
    }, stripFillEl);
    stripTrack.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      const applyFromEvent = (ev, touched) => {
        const r = stripTrack.getBoundingClientRect();
        const u = clamp(1 - (ev.clientY - r.top) / Math.max(1, r.height), 0, 1);
        const cfg = TOUCH_STRIP_ROLES[st.mode] || TOUCH_STRIP_ROLES.pedalboard;
        setTouchStripValue(cfg.bipolar ? (u * 2 - 1) : u, touched);
      };
      applyFromEvent(e, true);
      const onMove = (me) => applyFromEvent(me, true);
      const onUp = (ue) => {
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        applyFromEvent(ue, false);
      };
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
    });
    const stripCol = el('div', { className: 'p3-strip-col' }, stripLblEl, stripTrack);

    // Pedalboard Chain & Close-Up / Options Subbar + Open Looper View shortcut
    singleBtnEl = el('button', {
      type: 'button',
      className: 'p3-btn' + (st.pedalboard.view === 'single' ? ' is-active' : ''),
      'aria-pressed': String(st.pedalboard.view === 'single'),
      text: 'Single',
      onclick: () => setPedalboardView('single'),
    });
    boardBtnEl = el('button', {
      type: 'button',
      className: 'p3-btn' + (st.pedalboard.view === 'board' ? ' is-active' : ''),
      'aria-pressed': String(st.pedalboard.view === 'board'),
      text: 'Board View',
      onclick: () => setPedalboardView('board'),
    });
    closeupBtnEl = el('button', {
      type: 'button',
      className: 'p3-btn' + (st.pedalboard.view === 'closeup' ? ' is-active' : ''),
      'aria-pressed': String(st.pedalboard.view === 'closeup'),
      text: 'Close-Up',
      onclick: () => setPedalboardView('closeup'),
    });
    optionsBtnEl = el('button', {
      type: 'button',
      className: 'p3-btn' + (st.pedalboard.options_open ? ' is-active' : ''),
      'aria-pressed': String(!!st.pedalboard.options_open),
      text: 'Options',
      title: 'Toggle 8-encoder Push 3 & Device Options menu (also Push 3 Setup button)',
      onclick: () => setOptionsOpen(!st.pedalboard.options_open),
    });
    parBtnEl = el('button', {
      type: 'button',
      className: 'p3-btn' + (st.pedalboard.parallel_split ? ' is-active' : ''),
      'aria-pressed': String(!!st.pedalboard.parallel_split),
      text: 'Parallel Split',
      onclick: () => {
        st.pedalboard.parallel_split = !st.pedalboard.parallel_split;
        st.options.parallel_split = st.pedalboard.parallel_split;
        syncPedalboardSubbarUI();
        apiPost('/api/daw/push/pedalboard', { parallel_split: st.pedalboard.parallel_split });
        renderNow(true);
      },
    });
    const moveLBtn = el('button', { type: 'button', className: 'p3-btn', text: '◀ Move FX', onclick: () => reorderSelectedDevice(-1) });
    const moveRBtn = el('button', { type: 'button', className: 'p3-btn', text: 'Move FX ▶', onclick: () => reorderSelectedDevice(1) });

    pbBtnGroupEl = el('div', { className: 'p3-pb-btn-group' },
      singleBtnEl, boardBtnEl, closeupBtnEl, optionsBtnEl, parBtnEl, moveLBtn, moveRBtn
    );

    looperHintEl = el('span', {
      className: 'p3-looper-hint',
      hidden: true,
      text: 'Tap: Rec/Play/Overdub · Double-Tap (≤320ms): Stop · Hold (650ms): Clear',
    });

    const openLooperViewBtn = el('button', {
      type: 'button',
      className: 'p3-btn p3-btn-looper',
      text: 'Open Looper View',
      title: 'Switch HypnoMix Studio directly to the dedicated Looper View',
      onclick: () => {
        if (typeof HX.setView === 'function') HX.setView('looper');
      },
    });

    pbSubbarEl = el('div', { className: 'p3-pb-subbar' }, pbBtnGroupEl, looperHintEl, openLooperViewBtn);

    padsHostEl = el('div', { className: 'p3-pads-grid', hidden: true });
    mappingsHostEl = el('div', { className: 'p3-map-panel', hidden: true });

    const header = el('div', { className: 'p3-head' },
      el('div', { className: 'p3-brand' },
        el('span', { className: 'p3-title', text: 'PUSH 3' }),
        badgeEl
      ),
      modeStrip,
      el('div', { className: 'p3-actions' }, autoBtnEl, padsBtn, mapBtn, probeBtn, closeBtn)
    );

    const bezel = el('div', { className: 'p3-bezel' },
      pbSubbarEl,
      el('div', { className: 'p3-deck-row' },
        stripCol,
        el('div', { className: 'p3-lcd-col' },
          encStrip,
          el('div', { className: 'p3-lcd-frame' }, canvasEl)
        )
      )
    );

    dockEl = el('section', {
      id: 'push3Dock',
      className: 'p3-dock',
      role: 'region',
      'aria-label': 'Ableton Push 3 Live 960x160 LCD Mirror',
      hidden: true,
    }, header, bezel, mappingsHostEl, padsHostEl);

    document.body.appendChild(dockEl);
    syncPedalboardSubbarUI();
    return dockEl;
  }

  function isCompanionOpen() {
    const cc = HX.controllerCompanion;
    if (!cc) return false;
    if (typeof cc.isOpen === 'function') return !!cc.isOpen();
    if (typeof cc.isMounted === 'function') return !!cc.isMounted();
    return !!(HX.S && HX.S.ui && HX.S.ui.view === 'controller');
  }

  function toggle(force) {
    // Prefer Full-Screen Master Control Surface Companion when loaded (zero floating popup!)
    if (HX.controllerCompanion && typeof HX.controllerCompanion.open === 'function') {
      const next = typeof force === 'boolean' ? force : !isCompanionOpen();
      if (dockEl) dockEl.hidden = true;
      st.open = false;
      if (next) {
        HX.controllerCompanion.open('push3');
      } else if (typeof HX.controllerCompanion.close === 'function') {
        HX.controllerCompanion.close();
      } else if (typeof HX.setView === 'function') {
        HX.setView('arrange');
      }
      const btn = document.getElementById('togPush3');
      if (btn) {
        btn.classList.toggle('on', next);
        btn.setAttribute('aria-pressed', String(next));
      }
      return next;
    }

    // Legacy floating dock fallback ONLY when HX.controllerCompanion is not loaded
    const next = typeof force === 'boolean' ? force : !st.open;
    st.open = next;
    writeBool(LS_OPEN, next);
    const d = buildDock();
    d.hidden = !next;
    const btn = document.getElementById('togPush3');
    if (btn) {
      btn.classList.toggle('on', next);
      btn.setAttribute('aria-pressed', String(next));
    }
    if (next) {
      apiGet('/api/daw/push/status?since=0').then((res) => { if (res) ingestServerStatus(res); });
      renderNow(true);
      startLoop();
    } else if (!shouldLoopRun()) {
      stopLoop();
    }
    return next;
  }

  /* A view switch tells the Push controller which mode to show. With no controller connected there is nobody to
     tell, so nothing is sent (the mode is remembered and sent once, when a controller appears). With one connected,
     quick switches are merged: only the last mode goes out, 150 ms after the last switch. */
  let modeSendTimer = 0;
  let modeNeedsSend = false;
  function flushMode() {
    modeSendTimer = 0;
    if (!st.hardwareConnected) return;
    modeNeedsSend = false;
    apiPost('/api/daw/push/mode', { mode: st.mode, auto_switch: true });
  }
  function sendModeSoon() {
    modeNeedsSend = true;
    if (!st.hardwareConnected) return;
    clearTimeout(modeSendTimer);
    modeSendTimer = setTimeout(flushMode, 150);
  }
  function setHardwareConnected(on) {
    const was = st.hardwareConnected;
    st.hardwareConnected = !!on;
    if (st.hardwareConnected && !was && modeNeedsSend) sendModeSoon();
    /* The controller went away and nothing on screen shows its display: stop the event stream and both status
       timers. They used to keep asking the app several times a second for as long as the song stayed open.
       The Controllers button keeps a slow lookout and wakes this up again when a controller comes back. */
    if (was && !st.hardwareConnected && !shouldLoopRun()) stopLoop();
  }

  function syncView(viewName) {
    if (!st.autoSwitch) return;
    const mapped = VIEW_TO_MODE[String(viewName || '').toLowerCase()];
    if (mapped && mapped !== st.mode) {
      st.mode = mapped;
      st.bank = 0;
      syncModeButtons();
      sendModeSoon();
      if (shouldLoopRun()) renderNow(true);
    }
  }

  function init() {
    const btn = document.getElementById('togPush3');
    if (btn) {
      btn.addEventListener('click', () => toggle());
    }
    if (typeof HX.on === 'function') {
      HX.on('view', (v) => syncView(v || (HX.S && HX.S.ui && HX.S.ui.view)));
      HX.on('select', () => { if (shouldLoopRun()) renderNow(true); });
      HX.on('devices', () => { if (shouldLoopRun()) renderNow(true); });
    }
    if (HX.looperAudio && typeof HX.looperAudio.on === 'function') {
      const lastSyncedSlotStates = [];
      HX.looperAudio.on('state', (ls) => {
        lastLocalLooperActionMs = Date.now();
        syncLooperFromAudioEngine();
        // Mirror slot state transitions to Python so Push 3 hardware Row 8 pad LEDs stay live
        const srcSlots = (ls && Array.isArray(ls.slots)) ? ls.slots : (st.looper && st.looper.slots) || [];
        for (let si = 0; si < srcSlots.length; si++) {
          const nextSt = srcSlots[si] && srcSlots[si].state ? String(srcSlots[si].state) : 'empty';
          if (nextSt !== lastSyncedSlotStates[si]) {
            lastSyncedSlotStates[si] = nextSt;
            apiPost('/api/daw/push/looper', { action: 'set_state', slot: si, state: nextSt });
          }
        }
        if (shouldLoopRun() && st.mode === 'looper') {
          if (st.showPads) renderPadMatrix();
          renderNow(true);
        }
      });
    }
    // Check hardware status once on load (starts silent background USB/MIDI sync if Push 3 is connected — NEVER auto-pops floating dock!)
    apiGet('/api/daw/push/status?since=0').then((res) => {
      if (res) ingestServerStatus(res);
    });
  }

  HX.push3 = {
    MODES,
    init,
    toggle,
    isOpen: () => Boolean(st.open || attachedCanvasEl || isCompanionOpen()),
    isStreaming: () => Boolean(attachedCanvasEl || st.open || st.hardwareConnected),
    setHardwareConnectedForTest: setHardwareConnected,   /* tests: pretend a controller is (not) connected */
    ingestStatus: ingestServerStatus,   /* a status reply fetched elsewhere (the Controllers button's lookout) */
    isLoopRunning: () => !!(pollTimer || eventsTimer || sseSource),
    attachCanvas,
    detachCanvas,
    setMode,
    getMode: () => st.mode,
    setPushLayout,
    getLayout,
    openDrumEditor,
    closeDrumEditor,
    setDrumEditorPage,
    setDrumEditorParam,
    resetDrumPad,
    getDrumEditor: () => Object.assign({}, st.drumEditor, { params: Object.assign({}, st.drumEditor.params) }),
    setSynthPatch,
    selectSynthCategory,
    setSynthScale,
    setSynthOctave,
    setScaleMenuOpen,
    pageLooper,
    setLooperFxMode,
    setLooperTrackFx,
    setLooperMasterFx,
    toggleLooperFxBypass,
    resetLooperFx,
    getSynthState: () => Object.assign({}, st.synth),
    applyLiveRig,
    touchEncoder,
    applyEncoderDelta,
    applyEncoderAbsolute,
    toggleSelectedDeviceBypass,
    handlePadInteraction,
    setPedalboardView,
    cyclePedalboardView,
    setOptionsOpen,
    setDjDetail,
    toggleDjPedal,
    resetDjPedal,
    spawnVisualizerRipple,
    syncView,
    renderNow,
    getState: () => Object.assign({}, st, { activeDjFx: Array.from(st.activeDjFx) }),
    getControllers: () => st.controllers.map((c) => Object.assign({}, c)),
    probe: (smokeTest) => apiPost('/api/daw/push/probe', { smoke_test: !!smokeTest }).then((res) => {
      if (res) {
        if (res.display) {
          setHardwareConnected(res.display.connected);
          st.hardwareModel = res.display.model || 'Virtual 960×160 Mirror';
          syncHeaderBadge();
          if (st.hardwareConnected) startLoop();
        }
        const det = normalizeControllers(res);
        if (det.length) {
          st.controllers = det;
          if (st.showMappings) updateControllersUI();
        }
        if (typeof HX.emit === 'function') {
          try { HX.emit('push3_status', res); } catch (_) {}
        }
      }
      return res;
    }),
    buildRenderState,
  };

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }
})();
