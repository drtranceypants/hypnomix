/* HypnoMix Studio · Live Ableton Push 3 Controller Bridge & 960x160 LCD Mirror (window.HX.push3)
 *
 * Provides:
 *   - Interactive docked Live 960x160 Push 3 LCD Mirror (preview & control pedalboard stompbox
 *     cards in the browser even without hardware attached, and stream directly to real Push 3 USB!)
 *   - 8 Touch-Sensitive Virtual Encoders aligned 1:1 with the 960x160 LCD columns (hover/hold =
 *     capacitive touch highlight + expanded value readout; drag/wheel = live parameter edit)
 *   - Context-aware Auto-Mode switching across all 7 Push 3 modes:
 *       pedalboard | dj | looper | modular | mpe | mixer | session
 *   - Interactive 64-Pad RGB Matrix drawer (DJ Touch FX, 8-slot Looper, Modular SEQ-16/Drums/Keys,
 *     MPE Scale Pads, Mixer, Session Clips)
 *   - Customizable Push 3 Pad & Encoder Mapping editor persisted to /api/daw/push/mappings + localStorage
 *   - Bidirectional sync with Python Push 3 USB Display & CoreMIDI bridge (/api/daw/push/*)
 * Strict CSP safe: createElement / addEventListener only, zero innerHTML.
 */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});
  const LS_OPEN = 'hx.push3.open';
  const LS_MAPPINGS = 'hx.push3.mappings';
  const LS_AUTO_MODE = 'hx.push3.autoMode';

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
  ];

  const VIEW_TO_MODE = {
    arrange: 'pedalboard',
    review: 'review',
    record: 'looper',
    dj: 'dj',
    modular: 'modular',
    mixer: 'mixer',
    session: 'session',
    create: 'drummer',
  };

  const TOUCH_STRIP_ROLES = {
    pedalboard: { role: 'master_filter', label: 'FILTER', bipolar: true },
    dj:         { role: 'crossfader',    label: 'XFADE',  bipolar: true },
    morph:      { role: 'fx_morph_z',    label: 'MORPH Z',bipolar: false },
    looper:     { role: 'tape_speed',    label: 'SPEED',  bipolar: true },
    modular:    { role: 'mod_wheel',     label: 'CV MOD', bipolar: false },
    drummer:    { role: 'repeat_swing',  label: 'SWING',  bipolar: false },
    mpe:        { role: 'pitch_bend',    label: 'GLIDE',  bipolar: true },
    review:     { role: 'review_amount', label: 'AMT %',  bipolar: false },
    mixer:      { role: 'master_vol',    label: 'TRIM',   bipolar: true },
    session:    { role: 'scene_xfade',   label: 'SCENE',  bipolar: true },
  };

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
  const st = {
    open: false,
    showPads: false,
    showMappings: false,
    mode: 'pedalboard',
    autoSwitch: readBool(LS_AUTO_MODE, true),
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
      default_bars: 4,
      quantize: '1 Bar',
      tempo: 120,
      slots: Array.from({ length: 8 }, (_, i) => ({
        slot: i, name: 'LOOP ' + (i + 1), state: 'empty', bars: 4, phase: 0, level: 0.85, layers: 0, has_audio: false,
      })),
    },
    mpe: { scale_root: 'A', scale_name: 'Minor', octave: 3, pitch_bend: 0, slide: 0, pressure: 0, pitch_bend_range: 48 },
    pedalboard: { view: 'single', parallel_split: false, parallel_mix: 0.5 },
    morph: { x: 0.5, y: 0.25, z: 0.0, active: false, latch: false },
    touchStrip: { touched: false, value: 0.0, role: 'master_filter', label: 'FILTER', bipolar: true },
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
    ledGrid: null,
    mappings: { encoders: {}, pads: {}, encoder_sensitivity: 1.0, auto_switch_modes: true },
    eventSeq: 0,
    phase: 0,
    lastFramePushMs: 0,
    lastStatePushMs: 0,
    lastPollMs: 0,
    frameInFlight: false,
    frameSeq: 0,
    clientId: 'tab-' + Math.random().toString(36).slice(2, 10),
  };

  let dockEl = null;
  let canvasEl = null;
  let badgeEl = null;
  let stripFillEl = null;
  let stripLblEl = null;
  let pbSubbarEl = null;
  let modeBtns = {};
  let encEls = [];
  let padsHostEl = null;
  let mappingsHostEl = null;
  let rafId = null;
  let pollTimer = null;

  /* ── Build Live Studio Snapshot for the 960x160 LCD ── */
  function getActiveTrack() {
    const S = HX.S;
    if (!S || !S.session) return null;
    if (HX.track && S.ui && S.ui.trackId) {
      const t = HX.track(S.ui.trackId);
      if (t) return t;
    }
    return (S.session.tracks && S.session.tracks[0]) || S.session.master || null;
  }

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

    // Advance looper bar-phase smoothly
    const beatPos = typeof HX.pos === 'function' ? HX.pos() : (st.phase * 0.5);
    for (let i = 0; i < st.looper.slots.length; i++) {
      const s = st.looper.slots[i];
      if (s.state === 'recording' || s.state === 'overdubbing' || s.state === 'playing' || s.state === 'muted') {
        const totalBeats = Math.max(1, (s.bars || 4) * 4);
        s.phase = ((beatPos % totalBeats) + totalBeats) % totalBeats / totalBeats;
      }
    }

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
      meter: clamp(0.28 + 0.32 * Math.abs(Math.sin(st.phase * 1.4 + i * 0.9)), 0, 0.95),
      mute: !!t.mute,
      solo: !!t.solo,
      clip: (t.clips && t.clips[0] && t.clips[0].name) || ('Clip ' + (i + 1)),
      playing: !!(S.launched && S.launched[t.id]),
    }));

    const djHw = HX.djHardware && typeof HX.djHardware.getState === 'function' ? HX.djHardware.getState() : null;
    const modTel = HX.modularAudio && typeof HX.modularAudio.getTelemetry === 'function' ? HX.modularAudio.getTelemetry() : null;
    const scope = modTel && Array.isArray(modTel.waveform) && modTel.waveform.length >= 16 ? modTel.waveform : null;

    return {
      view: (S.ui && S.ui.view) || 'arrange',
      mode: st.mode,
      bank: st.bank,
      tempo,
      track_name: (track && track.name) || 'Master',
      selected_device_idx: st.selectedDeviceIdx,
      device,
      devices,
      tracks: trackSummaries,
      dj: djHw || { A: { bpm: tempo, playing: false, eqLow: 0.5, eqMid: 0.5, eqHigh: 0.5, filter: 0.5 }, B: { bpm: tempo, playing: false, eqLow: 0.5, eqMid: 0.5, eqHigh: 0.5, filter: 0.5 }, crossfader: 0 },
      djState: HX.djState || {},
      active_dj_fx: Array.from(st.activeDjFx),
      looper: st.looper,
      mpe: st.mpe,
      pedalboard: st.pedalboard,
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

  /* ── Apply Push 3 Encoder Turn / Bypass / Pad Actions to Real Studio State ── */
  function applyEncoderDelta(encIdx, deltaNorm) {
    const idx = clamp(encIdx, 0, 7);
    if (st.mode === 'looper') {
      const slot = st.looper.slots[idx];
      if (slot) {
        slot.level = clamp((slot.level != null ? slot.level : 0.85) + deltaNorm, 0, 1);
        apiPost('/api/daw/push/looper', { action: 'level', slot: idx, delta: deltaNorm });
      }
      return;
    }

    if (st.mode === 'dj') {
      if (st.bank === 0 && HX.djHardware && typeof HX.djHardware.getState === 'function' && typeof HX.djHardware.setState === 'function') {
        const cur = HX.djHardware.getState();
        const deckKey = idx < 4 ? 'A' : 'B';
        const keys = ['eqLow', 'eqMid', 'eqHigh', 'filter'];
        const prop = keys[idx % 4];
        const nv = clamp(Number(cur[deckKey][prop] || 0.5) + deltaNorm, 0, 1);
        HX.djHardware.setState({ [deckKey]: { [prop]: nv } });
      } else if (HX.djState) {
        const keys = ['filter_pos', 'filter_res', 'washout', 'reverb_mix', 'delay_mix', 'pump_depth', 'warmth', 'trance'];
        const k = keys[idx];
        const lo = k === 'filter_pos' ? -1 : 0;
        const hi = 1;
        HX.djState[k] = clamp(Number(HX.djState[k] || 0) + deltaNorm * (hi - lo), lo, hi);
        if (typeof HX.renderDj === 'function') HX.renderDj();
      }
      return;
    }

    if (st.mode === 'mixer') {
      const tracks = typeof HX.allTracks === 'function' ? HX.allTracks() : [];
      const tr = tracks[idx];
      if (tr) {
        const nv = clamp(Number(tr.vol != null ? tr.vol : 0) + deltaNorm * 48, -60, 6);
        if (typeof HX.live === 'function') HX.live({ trackId: tr.id, param: 'vol' }, nv);
        else tr.vol = nv;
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
    const nv = Math.round(clamp(cur + deltaNorm * (hi - lo), lo, hi) * 1000) / 1000;
    const op = Object.assign({ trackId: track.id, param: 'devParam', key: [di, pi], realIndex: p.realIndex }, d.real ? { pluginIndex: d.index } : null);
    if (typeof HX.live === 'function') HX.live(op, nv);
    else if (typeof HX.edit === 'function') HX.edit(op, nv, d.name + ' ' + p.n);
    else p.v = nv;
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

  function handlePadInteraction(row, col, pressed) {
    apiPost('/api/daw/push/input', { kind: 'pad', row, col, pressed, velocity: pressed ? 110 : 0 }).then((res) => {
      if (res && res.status) ingestServerStatus(res.status);
    });

    if (st.mode === 'dj') {
      // Mirror DJ Momentary Touch FX pads on Row 7 & 6
      const row7Ids = ['roll_4', 'roll_8', 'roll_16', 'roll_32', 'brake', 'backspin', 'echo_out', 'riser'];
      const row6Ids = ['filter_lp', 'filter_hp', 'tape_stop', 'stutter_8t', 'dub_throw', 'washout_hold', 'phaser_jet', 'trance_gate'];
      if (row === 7 || row === 6) {
        const fxId = row === 7 ? row7Ids[col] : row6Ids[col];
        if (pressed) st.activeDjFx.add(fxId);
        else st.activeDjFx.delete(fxId);
        // Mirror onto real DJ Mode Release FX keys 1..8 when available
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
      const slot = st.looper.slots[col];
      if (row === 7 && slot) {
        if (slot.state === 'empty' || slot.state === 'armed') { slot.state = 'recording'; slot.has_audio = true; slot.layers = 1; }
        else if (slot.state === 'recording') slot.state = 'playing';
        else if (slot.state === 'playing') { slot.state = 'overdubbing'; slot.layers += 1; }
        else if (slot.state === 'overdubbing') slot.state = 'playing';
        else slot.state = 'playing';
        st.looper.selected_slot = col;
      } else if (row === 6 && slot) {
        slot.state = 'armed';
        st.looper.selected_slot = col;
      } else if (row === 5 && slot && slot.has_audio) {
        slot.state = slot.state === 'muted' ? 'playing' : 'muted';
      } else if (row === 4 && slot) {
        slot.state = 'empty'; slot.has_audio = false; slot.layers = 0; slot.phase = 0;
      } else if (row === 3) {
        const bars = [1, 2, 4, 8, 16];
        if (col < 5) st.looper.default_bars = bars[col];
        else if (col === 7) st.looper.slots.forEach((s) => { if (s.has_audio) s.state = 'stopped'; });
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

    if (st.mode === 'pedalboard' && pressed && row === 7) {
      st.selectedDeviceIdx = col;
      renderNow(true);
    } else if (st.mode === 'pedalboard' && pressed && row === 6 && col === st.selectedDeviceIdx) {
      toggleSelectedDeviceBypass();
    }
  }

  /* ── Server Sync & Hardware Frame Streaming ── */
  function ingestServerStatus(data) {
    if (!data || typeof data !== 'object') return;
    if (data.display) {
      st.hardwareConnected = !!data.display.connected;
      st.hardwareModel = data.display.model || 'Virtual 960×160 Mirror';
      st.measuredFps = Number(data.display.measured_fps || 0);
    }
    if (data.looper && Array.isArray(data.looper.slots)) {
      st.looper = data.looper;
    }
    if (data.pedalboard) st.pedalboard = Object.assign({}, st.pedalboard, data.pedalboard);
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
      for (let i = 0; i < data.events.length; i++) {
        const ev = data.events[i];
        if (ev.kind === 'encoder_touch') {
          st.touchedEncoders[clamp(ev.encoder, 0, 7)] = !!ev.touched;
          syncEncoderHighlightUI();
        } else if (ev.kind === 'encoder_turn') {
          applyEncoderDelta(ev.encoder, Number(ev.delta || 0));
        } else if (ev.kind === 'mode_change' && ev.target_mode) {
          st.mode = ev.target_mode;
          syncModeButtons();
        } else if (ev.kind === 'upper_button') {
          st.selectedDeviceIdx = clamp(ev.index, 0, 7);
        } else if (ev.kind === 'lower_button' && st.mode === 'pedalboard') {
          toggleSelectedDeviceBypass();
        } else if (ev.kind === 'device_reorder') {
          reorderSelectedDevice(Number(ev.direction || 1));
        } else if (ev.kind === 'touch_strip') {
          st.touchStrip.value = Number(ev.value || 0);
          syncTouchStripUI();
          if (ev.role === 'crossfader' && HX.djHardware && HX.djHardware.setState) HX.djHardware.setState({ crossfader: st.touchStrip.value });
        } else if (ev.kind === 'morph_xy') {
          st.morph.x = Number(ev.x); st.morph.y = Number(ev.y); st.morph.z = Number(ev.z); st.morph.active = !!ev.active;
          applyMorphToDj();
        } else if (ev.kind === 'button') {
          if (ev.button === 'play' && HX.T && HX.T.toggle) HX.T.toggle();
          else if (ev.button === 'undo' && HX.undo) HX.undo();
          else if (ev.button === 'page_left') st.bank = Math.max(0, st.bank - 1);
          else if (ev.button === 'page_right') st.bank = Math.min(7, st.bank + 1);
        }
      }
    }
    syncHeaderBadge();
  }

  function bytesToBase64(u8) {
    let bin = '';
    const chunk = 0x8000;
    for (let i = 0; i < u8.length; i += chunk) {
      bin += String.fromCharCode.apply(null, u8.subarray(i, i + chunk));
    }
    return btoa(bin);
  }

  function maybePushToHardware(renderState, force) {
    if (!st.streamToHardware) return;
    // Never let a background/hidden tab fight the foreground tab for the physical Push 3 LCD
    if (typeof document !== 'undefined' && document.hidden) return;
    const now = performance.now ? performance.now() : Date.now();
    // Single-flight serialized BGR565 streaming (~25fps max) so frames never arrive out-of-order
    if (st.hardwareConnected && canvasEl && HX.pushPedalboard) {
      if (st.frameInFlight) return;
      if (!force && now - st.lastFramePushMs < 40) return;
      st.lastFramePushMs = now;
      const bgr565 = HX.pushPedalboard.packCanvasToBgr565(canvasEl);
      if (bgr565) {
        st.frameInFlight = true;
        st.frameSeq += 1;
        apiPost('/api/daw/push/frame', {
          format: 'bgr565',
          data_b64: bytesToBase64(bgr565),
          client_id: st.clientId,
          seq: st.frameSeq,
          force: !!force,
        }).finally(() => { st.frameInFlight = false; });
      }
    } else if (force || now - st.lastStatePushMs >= 400) {
      st.lastStatePushMs = now;
      apiPost('/api/daw/push/state', {
        view: renderState.view,
        track_name: renderState.track_name,
        tempo: renderState.tempo,
        device: renderState.device,
        devices: renderState.devices,
        selected_device_idx: renderState.selected_device_idx,
        dj: renderState.dj,
        gr_db: renderState.gr_db,
        phase: renderState.phase,
      });
    }
  }

  function renderNow(forcePush) {
    if (!canvasEl || !HX.pushPedalboard) return;
    const renderState = buildRenderState();
    HX.pushPedalboard.render(canvasEl, renderState);
    if (forcePush) maybePushToHardware(renderState, true);
  }

  function tickLoop() {
    if (!st.open) {
      rafId = null;
      return;
    }
    st.phase += 0.08;
    const renderState = buildRenderState();
    if (canvasEl && HX.pushPedalboard) {
      HX.pushPedalboard.render(canvasEl, renderState);
      maybePushToHardware(renderState, false);
    }
    rafId = requestAnimationFrame(tickLoop);
  }

  function startLoop() {
    if (rafId == null && typeof requestAnimationFrame === 'function') {
      rafId = requestAnimationFrame(tickLoop);
    }
    if (!pollTimer) {
      pollTimer = setInterval(async () => {
        const res = await apiGet('/api/daw/push/status?since=' + st.eventSeq);
        if (res) ingestServerStatus(res);
      }, 250);
    }
  }

  function stopLoop() {
    if (rafId != null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(rafId);
      rafId = null;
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

  function syncModeButtons() {
    for (const k in modeBtns) {
      const btn = modeBtns[k];
      const on = k === st.mode;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-pressed', String(on));
    }
    if (pbSubbarEl) pbSubbarEl.hidden = (st.mode !== 'pedalboard');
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
    syncModeButtons();
    apiPost('/api/daw/push/mode', { mode, auto_switch: st.autoSwitch, bank: 0 }).then((res) => {
      if (res) ingestServerStatus(res);
    });
    renderNow(true);
  }

  function touchEncoder(idx, touched) {
    const i = clamp(idx, 0, 7);
    st.touchedEncoders[i] = !!touched;
    syncEncoderHighlightUI();
    apiPost('/api/daw/push/input', { kind: 'encoder_touch', encoder: i, touched: !!touched });
    renderNow(true);
  }

  function renderPadMatrix() {
    if (!padsHostEl) return;
    while (padsHostEl.firstChild) padsHostEl.removeChild(padsHostEl.firstChild);
    const grid = st.ledGrid;
    // Render top row (row 7) down to bottom row (row 0) just like physical Push 3
    for (let r = 7; r >= 0; r--) {
      for (let c = 0; c < 8; c++) {
        const cell = grid && grid[r] && grid[r][c] ? grid[r][c] : { rgb: [42, 48, 60], label: '' };
        const rgb = cell.rgb || [42, 48, 60];
        const pad = el('button', {
          type: 'button',
          className: 'p3-pad' + (cell.pressed ? ' is-pressed' : ''),
          'data-row': String(r),
          'data-col': String(c),
          style: { '--pad-rgb': rgb[0] + ',' + rgb[1] + ',' + rgb[2] },
          text: cell.label || '',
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
        padsHostEl.appendChild(pad);
      }
    }
  }

  function renderMappingsEditor() {
    if (!mappingsHostEl) return;
    while (mappingsHostEl.firstChild) mappingsHostEl.removeChild(mappingsHostEl.firstChild);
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
          renderMappingsEditor();
        });
      },
    });

    mappingsHostEl.appendChild(
      el('div', { className: 'p3-map-row' },
        el('span', { className: 'p3-map-lbl', text: 'Encoder Sensitivity' }),
        sensInput,
        sensReadout,
        resetBtn
      )
    );
  }

  function buildDock() {
    if (dockEl) return dockEl;

    badgeEl = el('span', { className: 'p3-hw-badge', text: '○ Virtual 960×160 Mirror' });

    const autoBtn = el('button', {
      type: 'button',
      className: 'p3-btn' + (st.autoSwitch ? ' is-active' : ''),
      'aria-pressed': String(st.autoSwitch),
      text: 'Auto-Mode',
      title: 'Automatically switch Push 3 mode when changing HypnoMix Studio views',
      onclick: () => {
        st.autoSwitch = !st.autoSwitch;
        writeBool(LS_AUTO_MODE, st.autoSwitch);
        autoBtn.classList.toggle('is-active', st.autoSwitch);
        autoBtn.setAttribute('aria-pressed', String(st.autoSwitch));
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
          st.hardwareConnected = !!res.display.connected;
          st.hardwareModel = res.display.model || 'Virtual 960×160 Mirror';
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
        text: m.label,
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
        const step = e.deltaY < 0 ? 0.035 : -0.035;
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
      const hit = HX.pushPedalboard.hitTest(x, y, { mode: st.mode, pedalboard: st.pedalboard });
      if (!hit) return;
      if (hit.kind === 'bypass') toggleSelectedDeviceBypass();
      else if (hit.kind === 'board_bypass') toggleSelectedDeviceBypass(hit.index);
      else if (hit.kind === 'board_select') { st.selectedDeviceIdx = hit.index; st.pedalboard.view = 'single'; apiPost('/api/daw/push/pedalboard', { view: 'single' }); renderNow(true); }
      else if (hit.kind === 'device_tab') { st.selectedDeviceIdx = hit.index; renderNow(true); }
      else if (hit.kind === 'looper_slot') handlePadInteraction(7, hit.slot, true);
      else if (hit.kind === 'review_ab') { st.review.ab_bypass = !st.review.ab_bypass; apiPost('/api/daw/push/review', { ab_bypass: st.review.ab_bypass }); renderNow(true); }
      else if (hit.kind === 'review_approve') { const cur = st.review.findings[st.review.index]; if (cur) cur.decision = 'approved'; apiPost('/api/daw/push/review', { decision: 'approved' }); renderNow(true); }
      else if (hit.kind === 'review_decline') { const cur = st.review.findings[st.review.index]; if (cur) cur.decision = 'declined'; apiPost('/api/daw/push/review', { decision: 'declined' }); renderNow(true); }
    });

    canvasEl.addEventListener('pointerdown', (e) => {
      if (st.mode !== 'morph' || !HX.pushPedalboard) return;
      const updateMorph = (ev, active) => {
        const rect = canvasEl.getBoundingClientRect();
        const x = ((ev.clientX - rect.left) / Math.max(1, rect.width)) * 960;
        const y = ((ev.clientY - rect.top) / Math.max(1, rect.height)) * 160;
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
      title: 'Push 3 Touch Strip Ribbon (adapts per mode: Filter / Crossfader / Tape Speed / Pitch Glide)',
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

    // Pedalboard Chain sub-controls (Board View / Parallel Split / Reorder Left/Right)
    const boardBtn = el('button', {
      type: 'button', className: 'p3-btn', text: 'Board View',
      onclick: () => {
        st.pedalboard.view = st.pedalboard.view === 'board' ? 'single' : 'board';
        boardBtn.classList.toggle('is-active', st.pedalboard.view === 'board');
        apiPost('/api/daw/push/pedalboard', { view: st.pedalboard.view });
        renderNow(true);
      },
    });
    const parBtn = el('button', {
      type: 'button', className: 'p3-btn', text: 'Parallel Split',
      onclick: () => {
        st.pedalboard.parallel_split = !st.pedalboard.parallel_split;
        parBtn.classList.toggle('is-active', st.pedalboard.parallel_split);
        apiPost('/api/daw/push/pedalboard', { parallel_split: st.pedalboard.parallel_split });
        renderNow(true);
      },
    });
    const moveLBtn = el('button', { type: 'button', className: 'p3-btn', text: '◀ Move FX', onclick: () => reorderSelectedDevice(-1) });
    const moveRBtn = el('button', { type: 'button', className: 'p3-btn', text: 'Move FX ▶', onclick: () => reorderSelectedDevice(1) });
    pbSubbarEl = el('div', { className: 'p3-pb-subbar' }, boardBtn, parBtn, moveLBtn, moveRBtn);

    padsHostEl = el('div', { className: 'p3-pads-grid', hidden: true });
    mappingsHostEl = el('div', { className: 'p3-map-panel', hidden: true });

    const header = el('div', { className: 'p3-head' },
      el('div', { className: 'p3-brand' },
        el('span', { className: 'p3-title', text: 'PUSH 3' }),
        badgeEl
      ),
      modeStrip,
      el('div', { className: 'p3-actions' }, autoBtn, padsBtn, mapBtn, probeBtn, closeBtn)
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
    return dockEl;
  }

  function toggle(force) {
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
    } else {
      stopLoop();
    }
    return next;
  }

  function syncView(viewName) {
    if (!st.autoSwitch) return;
    const mapped = VIEW_TO_MODE[String(viewName || '').toLowerCase()];
    if (mapped && mapped !== st.mode) {
      st.mode = mapped;
      st.bank = 0;
      syncModeButtons();
      apiPost('/api/daw/push/mode', { mode: mapped, auto_switch: true });
      if (st.open) renderNow(true);
    }
  }

  function init() {
    const btn = document.getElementById('togPush3');
    if (btn) {
      btn.addEventListener('click', () => toggle());
    }
    if (typeof HX.on === 'function') {
      HX.on('view', (v) => syncView(v || (HX.S && HX.S.ui && HX.S.ui.view)));
      HX.on('select', () => { if (st.open) renderNow(true); });
      HX.on('devices', () => { if (st.open) renderNow(true); });
    }
    // Check hardware status once on load (auto-activates live status pill if Push 3 is plugged in!)
    apiGet('/api/daw/push/status?since=0').then((res) => {
      if (res) ingestServerStatus(res);
    });
    if (readBool(LS_OPEN, false)) {
      toggle(true);
    }
  }

  HX.push3 = {
    MODES,
    init,
    toggle,
    isOpen: () => st.open,
    setMode,
    getMode: () => st.mode,
    touchEncoder,
    applyEncoderDelta,
    toggleSelectedDeviceBypass,
    handlePadInteraction,
    syncView,
    renderNow,
    getState: () => Object.assign({}, st, { activeDjFx: Array.from(st.activeDjFx) }),
    buildRenderState,
  };

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }
})();
