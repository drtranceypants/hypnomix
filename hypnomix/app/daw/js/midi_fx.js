/* Hypnomix · Ableton Live 12-style MIDI Effects Rack (HX.midiFx).
   Pure note-processing chain for 6 built-in MIDI effects:
   Arpeggiator, Chord, Scale, Velocity, Note Length, Pitch.
   Applies non-destructively in the rack and prints to a MIDI clip in one reversible undo step via HX.commit. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});

  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const SCALES = {
    major: [0, 2, 4, 5, 7, 9, 11],
    minor: [0, 2, 3, 5, 7, 8, 10],
    dorian: [0, 2, 3, 5, 7, 9, 10],
    phrygian: [0, 1, 3, 5, 7, 8, 10],
    lydian: [0, 2, 4, 6, 7, 9, 11],
    mixolydian: [0, 2, 4, 5, 7, 9, 10],
    locrian: [0, 1, 3, 5, 6, 8, 10],
    minor_pentatonic: [0, 3, 5, 7, 10],
    major_pentatonic: [0, 2, 4, 7, 9],
    blues: [0, 3, 5, 6, 7, 10],
    harmonic_minor: [0, 2, 3, 5, 7, 8, 11],
    chromatic: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
  };

  function resolveScaleIntervals(mode) {
    if (HX.midiTools && HX.midiTools.SCALES && HX.midiTools.SCALES[mode]) {
      const entry = HX.midiTools.SCALES[mode];
      if (Array.isArray(entry)) return entry;
      if (Array.isArray(entry.intervals)) return entry.intervals;
      if (Array.isArray(entry.notes)) return entry.notes;
    }
    return SCALES[mode] || SCALES.major;
  }

  function getActiveSongScale(params) {
    const sk = (typeof HX.getSongKey === 'function' ? HX.getSongKey() : null) || {};
    const root = typeof sk.root === 'number' ? sk.root : (Number(params && params.root) || 0);
    const mode = (sk.scaleId && sk.scaleId !== 'none') ? sk.scaleId : ((params && params.mode) || 'major');
    return { root: ((root % 12) + 12) % 12, mode, intervals: resolveScaleIntervals(mode) };
  }

  function stepPitchInScale(pitch, degreeSteps, root, mode) {
    const intervals = resolveScaleIntervals(mode);
    if (!intervals || !intervals.length || degreeSteps === 0) return clamp(Math.round(pitch), 0, 127);
    const snapped = snapPitch(pitch, root, mode);
    const rel = snapped - root;
    const oct = Math.floor(rel / 12);
    const pc = ((rel % 12) + 12) % 12;
    let degIdx = intervals.indexOf(pc);
    if (degIdx < 0) degIdx = 0;
    const totalDeg = oct * intervals.length + degIdx + Math.round(degreeSteps);
    const newOct = Math.floor(totalDeg / intervals.length);
    const newDeg = ((totalDeg % intervals.length) + intervals.length) % intervals.length;
    return clamp(root + newOct * 12 + intervals[newDeg], 0, 127);
  }

  const CATALOG = [
    {
      type: 'arpeggiator',
      name: 'Arpeggiator',
      params: [
        { key: 'style', label: 'Style', kind: 'select', options: [
          { value: 'up', label: 'Up' },
          { value: 'down', label: 'Down' },
          { value: 'updown', label: 'UpDown' },
          { value: 'random', label: 'Random' },
        ], def: 'up' },
        { key: 'rate', label: 'Rate', kind: 'select', options: [
          { value: '1', label: '1/4' },
          { value: '0.5', label: '1/8' },
          { value: '0.25', label: '1/16' },
          { value: '0.125', label: '1/32' },
        ], def: 0.25, numeric: true },
        { key: 'gate', label: 'Gate', kind: 'range', min: 0.1, max: 1.0, step: 0.05, def: 0.8, unit: '' },
        { key: 'octaves', label: 'Octaves', kind: 'range', min: 1, max: 4, step: 1, def: 1, unit: 'oct' },
      ],
    },
    {
      type: 'chord',
      name: 'Chord',
      params: [
        { key: 'shift1', label: 'Shift 1', kind: 'range', min: -24, max: 24, step: 1, def: 4, unit: 'st' },
        { key: 'shift2', label: 'Shift 2', kind: 'range', min: -24, max: 24, step: 1, def: 7, unit: 'st' },
        { key: 'shift3', label: 'Shift 3', kind: 'range', min: -24, max: 24, step: 1, def: 0, unit: 'st' },
        { key: 'shift4', label: 'Shift 4', kind: 'range', min: -24, max: 24, step: 1, def: 0, unit: 'st' },
        { key: 'useScale', label: 'Scale Aware', kind: 'select', options: [
          { value: 'off', label: 'Chromatic (st)' },
          { value: 'song', label: 'Song Scale (deg)' },
        ], def: 'off' },
      ],
    },
    {
      type: 'scale',
      name: 'Scale',
      params: [
        { key: 'useScale', label: 'Source', kind: 'select', options: [
          { value: 'off', label: 'Manual' },
          { value: 'song', label: 'Use Song Scale' },
        ], def: 'off' },
        { key: 'root', label: 'Root', kind: 'select', options: NOTE_NAMES.map((n, i) => ({ value: String(i), label: n })), def: 0, numeric: true },
        { key: 'mode', label: 'Mode', kind: 'select', options: [
          { value: 'major', label: 'Major' },
          { value: 'minor', label: 'Minor' },
          { value: 'dorian', label: 'Dorian' },
          { value: 'phrygian', label: 'Phrygian' },
          { value: 'lydian', label: 'Lydian' },
          { value: 'mixolydian', label: 'Mixolydian' },
          { value: 'locrian', label: 'Locrian' },
          { value: 'minor_pentatonic', label: 'Minor Pent' },
          { value: 'major_pentatonic', label: 'Major Pent' },
          { value: 'blues', label: 'Blues' },
          { value: 'harmonic_minor', label: 'Harmonic Min' },
          { value: 'chromatic', label: 'Chromatic' },
        ], def: 'major' },
      ],
    },
    {
      type: 'velocity',
      name: 'Velocity',
      params: [
        { key: 'outLow', label: 'Out Low', kind: 'range', min: 1, max: 127, step: 1, def: 1, unit: '' },
        { key: 'outHigh', label: 'Out High', kind: 'range', min: 1, max: 127, step: 1, def: 127, unit: '' },
        { key: 'drive', label: 'Drive', kind: 'range', min: -1, max: 1, step: 0.05, def: 0, unit: '' },
        { key: 'random', label: 'Random', kind: 'range', min: 0, max: 64, step: 1, def: 0, unit: '' },
      ],
    },
    {
      type: 'note_length',
      name: 'Note Length',
      params: [
        { key: 'mode', label: 'Mode', kind: 'select', options: [
          { value: 'gate', label: 'Gate %' },
          { value: 'fixed', label: 'Fixed Beats' },
        ], def: 'gate' },
        { key: 'gate', label: 'Gate', kind: 'range', min: 10, max: 400, step: 5, def: 100, unit: '%' },
        { key: 'beats', label: 'Length', kind: 'range', min: 0.0625, max: 4, step: 0.0625, def: 0.5, unit: 'bt' },
      ],
    },
    {
      type: 'pitch',
      name: 'Pitch',
      params: [
        { key: 'semitones', label: 'Pitch', kind: 'range', min: -48, max: 48, step: 1, def: 0, unit: 'st' },
        { key: 'useScale', label: 'Scale Aware', kind: 'select', options: [
          { value: 'off', label: 'Chromatic (st)' },
          { value: 'song', label: 'Song Scale (deg)' },
        ], def: 'off' },
      ],
    },
    {
      type: 'humanize',
      name: 'Humanize',
      params: [
        { key: 'timing', label: 'Timing', kind: 'range', min: 0, max: 0.1, step: 0.005, def: 0.02, unit: 'bt' },
        { key: 'velocity', label: 'Velocity', kind: 'range', min: 0, max: 40, step: 1, def: 10, unit: '' },
      ],
    },
  ];

  const BY_TYPE = Object.create(null);
  CATALOG.forEach((def) => { BY_TYPE[def.type] = def; });

  /* Engine 0.6.0 Real-Time Lua MIDI FX catalog (runs sample-accurately on the engine audio/MIDI thread
     ahead of the track's instrument; Print to Clip remains available for explicit offline baking). */
  const REALTIME_CATALOG = [
    { type: 'arpeggiator', name: 'Arpeggiator', pluginName: 'Arpeggiator', script: 'simple_arp.lua', uniqueId: 'simple_arp.lua', offlineType: 'arpeggiator' },
    { type: 'chord', name: 'HypnoMix Chord', pluginName: 'HypnoMix Chord', script: 'hx_chord.lua', uniqueId: 'hx_chord.lua', offlineType: 'chord' },
    { type: 'scale', name: 'HypnoMix Scale', pluginName: 'HypnoMix Scale', script: 'hx_scale.lua', uniqueId: 'hx_scale.lua', offlineType: 'scale' },
    { type: 'velocity', name: 'HypnoMix Velocity', pluginName: 'HypnoMix Velocity', script: 'hx_midi_velocity.lua', uniqueId: 'hx_midi_velocity.lua', offlineType: 'velocity' },
    { type: 'note_length', name: 'HypnoMix Note Length', pluginName: 'HypnoMix Note Length', script: 'hx_midi_notelength.lua', uniqueId: 'hx_midi_notelength.lua', offlineType: 'note_length' },
    { type: 'pitch', name: 'HypnoMix Pitch', pluginName: 'HypnoMix Pitch', script: 'hx_midi_pitch.lua', uniqueId: 'hx_midi_pitch.lua', offlineType: 'pitch' },
    { type: 'random', name: 'HypnoMix Random', pluginName: 'HypnoMix Random', script: 'hx_midi_random.lua', uniqueId: 'hx_midi_random.lua', offlineType: null },
    { type: 'midi_echo', name: 'HypnoMix MIDI Echo', pluginName: 'HypnoMix MIDI Echo', script: 'hx_midi_echo.lua', uniqueId: 'hx_midi_echo.lua', offlineType: null },
    { type: 'midi_cc', name: 'HypnoMix MIDI CC', pluginName: 'HypnoMix MIDI CC', script: 'hx_midi_cc.lua', uniqueId: 'hx_midi_cc.lua', offlineType: null },
    { type: 'mpe_control', name: 'HypnoMix MPE Control', pluginName: 'HypnoMix MPE Control', script: 'hx_midi_mpe.lua', uniqueId: 'hx_midi_mpe.lua', offlineType: null },
    { type: 'microtuner', name: 'HypnoMix Microtuner', pluginName: 'HypnoMix Microtuner', script: 'hx_midi_microtuner.lua', uniqueId: 'hx_midi_microtuner.lua', offlineType: null },
    { type: 'midi_monitor', name: 'ACE MIDI Monitor', pluginName: 'ACE MIDI Monitor', script: 'midimon.lua', uniqueId: 'midimon.lua', offlineType: null },
  ];

  const REALTIME_BY_TYPE = Object.create(null);
  REALTIME_CATALOG.forEach((def) => {
    REALTIME_BY_TYPE[def.type] = def;
    REALTIME_BY_TYPE[def.script] = def;
    REALTIME_BY_TYPE[def.script.replace(/\.lua$/i, '')] = def;
  });

  function isInstrumentDevice(d) {
    if (!d) return false;
    if (d.isInstrument || d.kind === 'instrument' || d.kind === 'drum_rack') return true;
    const text = [d.name || '', d.uid || '', d.uri || '', d.pluginId || ''].join(' ');
    return /\b(simpler|sampler|synth|fluidsynth|sfizz|vital|surge|dexed|helm|odin|piano|organ|drum\s*rack)\b/i.test(text);
  }

  function isRealtimeMidiFxDevice(d) {
    if (!d) return false;
    if (d.kind === 'midifx' || d.isMidiFx) return true;
    const text = [d.name || '', d.uid || '', d.uniqueId || '', d.pluginId || ''].join(' ').toLowerCase();
    return REALTIME_CATALOG.some((r) => text.includes(r.script.toLowerCase()) || text.includes(r.pluginName.toLowerCase()));
  }

  /* Compute the pre-instrument insertion slot on a MIDI track so real-time MIDI FX process notes BEFORE the synth/sampler */
  function preInstrumentPosition(track) {
    const devs = (track && Array.isArray(track.devices)) ? track.devices : [];
    for (let i = 0; i < devs.length; i++) {
      if (isInstrumentDevice(devs[i])) return i;
    }
    let lastMidiFx = -1;
    for (let i = 0; i < devs.length; i++) {
      if (isRealtimeMidiFxDevice(devs[i])) lastMidiFx = i;
    }
    return lastMidiFx >= 0 ? lastMidiFx + 1 : 0;
  }

  function resolveRealtimePlugin(def) {
    const discovered = (HX.liveEngine && Array.isArray(HX.liveEngine.plugins)) ? HX.liveEngine.plugins : [];
    const stem = def.script.replace(/\.lua$/i, '').toLowerCase();
    const hit = discovered.find((p) => {
      if (!p) return false;
      const nm = String(p.name || '').toLowerCase();
      const uid = String(p.uniqueId || '').toLowerCase();
      const pid = String(p.pluginId || '').toLowerCase();
      return nm === def.pluginName.toLowerCase()
        || uid.includes(def.script.toLowerCase())
        || uid.includes(stem)
        || pid.includes(stem);
    });
    if (hit) {
      return {
        pluginId: hit.pluginId || ('lua:' + def.script),
        uniqueId: hit.uniqueId || def.uniqueId || def.script,
        type: hit.type || 'Lua',
        name: hit.name || def.pluginName,
      };
    }
    return {
      pluginId: 'lua:' + def.script,
      uniqueId: def.uniqueId || def.script,
      type: 'Lua',
      name: def.pluginName,
    };
  }

  function hasMcpTool(name) {
    if (!HX.mcp) return false;
    if (typeof HX.mcp.has === 'function') return !!HX.mcp.has(name);
    if (Array.isArray(HX.mcp.tools) && HX.mcp.tools.length) return HX.mcp.tools.includes(name);
    return true;
  }

  /* Insert a real-time Engine 0.6.0 Lua MIDI FX processor ahead of the track's instrument */
  async function addRealtimeEffect(track, type, opts) {
    if (!track) return null;
    const def = REALTIME_BY_TYPE[type] || REALTIME_CATALOG.find((r) => r.name.toLowerCase() === String(type || '').toLowerCase());
    if (!def) {
      if (BY_TYPE[type]) return addEffect(track, type, opts);
      throw new Error('Unknown real-time MIDI FX type: ' + type);
    }
    const position = (opts && Number.isFinite(Number(opts.position))) ? Math.max(0, Math.round(Number(opts.position))) : preInstrumentPosition(track);
    const resolved = resolveRealtimePlugin(def);

    if (HX.mcp && HX.mcp.connected) {
      let res = null;
      if (hasMcpTool('plugin_add_by_unique_id')) {
        try {
          res = await HX.mcp.call('plugin_add_by_unique_id', {
            id: String(track.id),
            uniqueId: resolved.uniqueId,
            type: resolved.type || 'Lua',
            position,
          });
        } catch (err) {
          if (hasMcpTool('plugin_add_by_plugin_id')) {
            res = await HX.mcp.call('plugin_add_by_plugin_id', {
              id: String(track.id),
              pluginId: resolved.pluginId,
              position,
            });
          } else {
            throw err;
          }
        }
      } else if (hasMcpTool('plugin_add_by_plugin_id')) {
        res = await HX.mcp.call('plugin_add_by_plugin_id', {
          id: String(track.id),
          pluginId: resolved.pluginId,
          position,
        });
      }
      const insertedIdx = (res && Number.isFinite(Number(res.pluginIndex))) ? Number(res.pluginIndex) : position;
      if (!Array.isArray(track.devices)) track.devices = [];
      const devEntry = {
        id: 'rt_mfx_' + def.type + '_' + (++seq),
        name: resolved.name,
        uid: resolved.uniqueId,
        pluginId: resolved.pluginId,
        script: def.script,
        kind: 'midifx',
        isMidiFx: true,
        realtime: true,
        real: true,
        on: true,
        index: insertedIdx,
        params: [],
      };
      track.devices.splice(Math.min(position, track.devices.length), 0, devEntry);
      if (HX.liveEngine && typeof HX.liveEngine.refreshTrackDevices === 'function') {
        try { await HX.liveEngine.refreshTrackDevices(track); } catch (_) {}
      }
      if (HX.emit) {
        HX.emit('devices', track.id);
        HX.emit('session-light');
      }
      if (HX.toast) HX.toast('Inserted real-time MIDI FX: ' + def.name, 2200);
      return devEntry;
    }

    /* Offline / Demo fallback: add to track.midiFx when offline processor exists, plus pre-instrument device entry */
    if (def.offlineType && BY_TYPE[def.offlineType]) {
      return addEffect(track, def.offlineType, opts);
    }
    if (!Array.isArray(track.devices)) track.devices = [];
    const demoDev = {
      id: 'rt_mfx_' + def.type + '_' + (++seq),
      name: def.pluginName,
      uid: def.uniqueId,
      pluginId: 'lua:' + def.script,
      script: def.script,
      kind: 'midifx',
      isMidiFx: true,
      realtime: true,
      real: false,
      on: true,
      index: position,
      params: [],
    };
    track.devices.splice(Math.min(position, track.devices.length), 0, demoDev);
    if (HX.emit) HX.emit('devices', track.id);
    return demoDev;
  }

  let seq = 0;

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  /* a finite number, or the fallback (NaN and Infinity must never reach a note or the engine) */
  function finiteOr(v, def) {
    const n = Number(v);
    return Number.isFinite(n) ? n : def;
  }

  /* Hard limit on what one effect may generate: a single very long note through a fast Arpeggiator
     must not freeze the app building hundreds of thousands of notes. */
  const MAX_GENERATED_NOTES = 20000;

  function cloneNote(n, idOverride) {
    const src = n || {};
    const hasId = (id) => id != null && id !== '' && id !== false;
    return {
      /* an engine note id of 0 is a real id: dropping it would leave that note behind on Print */
      noteId: hasId(idOverride) ? idOverride : (hasId(src.noteId) ? src.noteId : ('mfx_' + (++seq))),
      t: Math.max(0, finiteOr(src.t, 0)),
      len: Math.max(0.03125, finiteOr(src.len, 0.25) || 0.25),
      /* MIDI note 0 is a real pitch: only a missing or broken pitch falls back to middle C */
      pitch: clamp(Math.round(src.pitch == null || src.pitch === '' ? 60 : finiteOr(src.pitch, 60)), 0, 127),
      vel: clamp(Math.round(finiteOr(src.vel, 100) || 100), 1, 127),
      channel: clamp(Math.round(finiteOr(src.channel, 1) || 1), 1, 16),
    };
  }

  function cloneNotes(notes) {
    return (notes || []).map((n) => cloneNote(n));
  }

  function createEffect(type, overrides) {
    const def = BY_TYPE[type];
    if (!def) throw new Error('Unknown MIDI FX type: ' + type);
    const params = {};
    def.params.forEach((p) => { params[p.key] = p.def; });
    if (overrides && typeof overrides === 'object') {
      Object.keys(overrides).forEach((k) => {
        if (k in params) params[k] = overrides[k];
      });
    }
    return {
      id: 'mfx_' + type + '_' + (++seq),
      type: def.type,
      name: def.name,
      enabled: true,
      params,
    };
  }

  /* ── 1. Arpeggiator ── */
  function applyArpeggiator(notes, params, opts) {
    const list = cloneNotes(notes);
    if (!list.length) return [];
    const style = (params && params.style) || 'up';
    const rate = Math.max(0.0625, Number(params && params.rate) || 0.25);
    const gate = clamp(Number(params && params.gate) || 0.8, 0.05, 1.0);
    const octaves = clamp(Math.round(Number(params && params.octaves) || 1), 1, 4);
    const rng = (opts && typeof opts.rng === 'function') ? opts.rng : Math.random;

    /* Group overlapping/simultaneous notes into chords by start time (within 1/64 beat) */
    list.sort((a, b) => a.t - b.t || a.pitch - b.pitch);
    const groups = [];
    for (const n of list) {
      const g = groups[groups.length - 1];
      if (g && Math.abs(n.t - g.t) <= 0.03125) {
        g.notes.push(n);
        g.end = Math.max(g.end, n.t + n.len);
      } else {
        groups.push({ t: n.t, end: n.t + n.len, notes: [n] });
      }
    }

    const out = [];
    for (const g of groups) {
      const basePitches = g.notes.map((n) => n.pitch).sort((a, b) => a - b);
      const pool = [];
      for (let oct = 0; oct < octaves; oct++) {
        for (const p of basePitches) {
          const shifted = p + oct * 12;
          if (shifted <= 127) pool.push(shifted);
        }
      }
      if (!pool.length) continue;

      let order;
      if (style === 'down') {
        order = pool.slice().reverse();
      } else if (style === 'updown') {
        order = pool.length > 2
          ? pool.concat(pool.slice(1, -1).reverse())
          : pool.slice();
      } else {
        order = pool.slice();
      }

      const avgVel = clamp(Math.round(g.notes.reduce((s, n) => s + n.vel, 0) / g.notes.length), 1, 127);
      const ch = g.notes[0].channel || 1;
      const steps = Math.max(1, Math.min(MAX_GENERATED_NOTES - out.length, Math.round((g.end - g.t) / rate)));
      if (out.length >= MAX_GENERATED_NOTES) break;
      for (let i = 0; i < steps; i++) {
        const pitch = style === 'random'
          ? order[Math.floor(clamp(rng(), 0, 0.999999) * order.length)]
          : order[i % order.length];
        out.push(cloneNote({
          noteId: 'mfx_arp_' + (++seq),
          t: Number((g.t + i * rate).toFixed(6)),
          len: Math.max(0.03125, Number((rate * gate).toFixed(6))),
          pitch,
          vel: avgVel,
          channel: ch,
        }));
      }
    }
    return out;
  }

  /* ── 2. Chord ── */
  function applyChord(notes, params) {
    const list = cloneNotes(notes);
    const useScale = params && params.useScale === 'song';
    const sc = useScale ? getActiveSongScale(params) : null;
    const shifts = [
      Math.round(Number(params && params.shift1) || 0),
      Math.round(Number(params && params.shift2) || 0),
      Math.round(Number(params && params.shift3) || 0),
      Math.round(Number(params && params.shift4) || 0),
    ].filter((s) => s !== 0);

    const out = [];
    for (const n of list) {
      out.push(n);
      const seen = new Set([n.pitch]);
      for (const s of shifts) {
        const p = useScale ? stepPitchInScale(n.pitch, s, sc.root, sc.mode) : (n.pitch + s);
        if (p < 0 || p > 127 || seen.has(p)) continue;
        seen.add(p);
        out.push(cloneNote({
          noteId: 'mfx_chd_' + (++seq),
          t: n.t,
          len: n.len,
          pitch: p,
          vel: n.vel,
          channel: n.channel,
        }));
      }
    }
    return out;
  }

  /* ── 3. Scale ── */
  function snapPitch(pitch, root, mode) {
    const intervals = resolveScaleIntervals(mode);
    const r = ((Math.round(Number(root) || 0) % 12) + 12) % 12;
    const p = clamp(Math.round(pitch), 0, 127);
    const pc = ((p - r) % 12 + 12) % 12;
    if (intervals.includes(pc)) return p;
    let best = p;
    let bestDist = 99;
    for (let d = 1; d <= 6; d++) {
      const lo = p - d;
      if (lo >= 0 && intervals.includes(((lo - r) % 12 + 12) % 12)) {
        best = lo; bestDist = d; break;
      }
      const hi = p + d;
      if (hi <= 127 && intervals.includes(((hi - r) % 12 + 12) % 12)) {
        best = hi; bestDist = d; break;
      }
    }
    return bestDist < 99 ? best : p;
  }

  function applyScale(notes, params) {
    const useSong = params && params.useScale === 'song';
    const sc = useSong ? getActiveSongScale(params) : null;
    const root = useSong ? sc.root : (Number(params && params.root) || 0);
    const mode = useSong ? sc.mode : ((params && params.mode) || 'major');
    return cloneNotes(notes).map((n) => {
      n.pitch = snapPitch(n.pitch, root, mode);
      return n;
    });
  }

  /* ── 4. Velocity ── */
  function applyVelocity(notes, params, opts) {
    const outLow = clamp(Math.round(finiteOr(params && params.outLow != null ? params.outLow : 1, 1)), 1, 127);
    const outHigh = clamp(Math.round(finiteOr(params && params.outHigh != null ? params.outHigh : 127, 127)), 1, 127);
    const lo = Math.min(outLow, outHigh);
    const hi = Math.max(outLow, outHigh);
    const drive = clamp(Number(params && params.drive) || 0, -1, 1);
    const random = clamp(Math.round(Number(params && params.random) || 0), 0, 64);
    const rng = (opts && typeof opts.rng === 'function') ? opts.rng : Math.random;

    /* Drive > 0 lifts mid velocities (concave up); drive < 0 softens (concave down) */
    const gamma = Math.pow(2, -drive * 2);
    return cloneNotes(notes).map((n) => {
      const norm = clamp((n.vel - 1) / 126, 0, 1);
      const shaped = Math.pow(norm, gamma);
      let v = lo + shaped * (hi - lo);
      if (random > 0) {
        v += (rng() * 2 - 1) * random;
      }
      n.vel = clamp(Math.round(v), 1, 127);
      return n;
    });
  }

  /* ── 5. Note Length ── */
  function applyNoteLength(notes, params) {
    const mode = (params && params.mode) || 'gate';
    const gate = clamp(finiteOr(params && params.gate != null ? params.gate : 100, 100), 5, 400);
    const beats = clamp(finiteOr(params && params.beats != null ? params.beats : 0.5, 0.5), 0.03125, 16);
    return cloneNotes(notes).map((n) => {
      const nextLen = mode === 'fixed' ? beats : n.len * (gate / 100);
      n.len = Math.max(0.03125, Number(nextLen.toFixed(6)));
      return n;
    });
  }

  /* ── 6. Pitch ── */
  function applyPitch(notes, params) {
    const semitones = clamp(Math.round(Number(params && params.semitones) || 0), -48, 48);
    const useScale = params && params.useScale === 'song';
    const sc = useScale ? getActiveSongScale(params) : null;
    return cloneNotes(notes).map((n) => {
      n.pitch = useScale ? stepPitchInScale(n.pitch, semitones, sc.root, sc.mode) : clamp(n.pitch + semitones, 0, 127);
      return n;
    });
  }

  /* ── 7. Humanize ── */
  function applyHumanize(notes, params, opts) {
    const timing = clamp(Number(params && params.timing) || 0, 0, 0.25);
    const velocity = clamp(Math.round(Number(params && params.velocity) || 0), 0, 64);
    const rng = (opts && typeof opts.rng === 'function') ? opts.rng : Math.random;
    return cloneNotes(notes).map((n) => {
      if (timing > 0) {
        const dt = (rng() * 2 - 1) * timing;
        n.t = Math.max(0, Number((n.t + dt).toFixed(6)));
      }
      if (velocity > 0) {
        const dv = Math.round((rng() * 2 - 1) * velocity);
        n.vel = clamp(n.vel + dv, 1, 127);
      }
      return n;
    });
  }

  const PROCESSORS = {
    arpeggiator: applyArpeggiator,
    chord: applyChord,
    scale: applyScale,
    velocity: applyVelocity,
    note_length: applyNoteLength,
    pitch: applyPitch,
    humanize: applyHumanize,
  };

  function processNoteChain(notes, chain, opts) {
    let cur = cloneNotes(notes);
    for (const fx of (chain || [])) {
      if (!fx || fx.enabled === false) continue;
      const fn = PROCESSORS[fx.type];
      if (typeof fn === 'function') cur = fn(cur, fx.params || {}, opts);
    }
    cur.sort((a, b) => a.t - b.t || a.pitch - b.pitch);
    return cur;
  }

  /* ── Track MIDI FX rack state helpers ── */
  function getTrackChain(track) {
    if (!track) return [];
    if (!Array.isArray(track.midiFx)) track.midiFx = [];
    return track.midiFx;
  }

  function addEffect(track, type, overrides) {
    const chain = getTrackChain(track);
    const fx = createEffect(type, overrides);
    chain.push(fx);
    if (HX.emit) HX.emit('devices', track.id);
    return fx;
  }

  function removeEffect(track, fxId) {
    const chain = getTrackChain(track);
    const idx = chain.findIndex((f) => f.id === fxId);
    if (idx < 0) return false;
    chain.splice(idx, 1);
    if (HX.emit) HX.emit('devices', track.id);
    return true;
  }

  function toggleEffect(track, fxId, enabled) {
    const chain = getTrackChain(track);
    const fx = chain.find((f) => f.id === fxId);
    if (!fx) return null;
    fx.enabled = typeof enabled === 'boolean' ? enabled : !fx.enabled;
    if (HX.emit) HX.emit('devices', track.id);
    return fx;
  }

  function setParam(track, fxId, key, value) {
    const chain = getTrackChain(track);
    const fx = chain.find((f) => f.id === fxId);
    if (!fx) return null;
    const def = BY_TYPE[fx.type];
    const pdef = def && def.params.find((p) => p.key === key);
    if (!pdef) return null;
    let v = value;
    if (pdef.kind === 'range' || pdef.numeric) {
      v = Number(value);
      if (!Number.isFinite(v)) return null;
      if (typeof pdef.min === 'number') v = Math.max(pdef.min, v);
      if (typeof pdef.max === 'number') v = Math.min(pdef.max, v);
    }
    fx.params[key] = v;
    if (HX.emit) HX.emit('devices', track.id);
    return fx;
  }

  /* ── Reversible undo handler for Print to Clip via HX.commit ── */
  const H = (HX.opHandlers = HX.opHandlers || {});
  const findC = (id) => { const f = HX.findClip && HX.findClip(id); return f ? f.clip : null; };

  /* the printed notes replace the region's notes in the engine with one midi_note_edit (delete + add in one engine
     undo step, "edit midi notes"); the view then reads the region back, so the print survives every reload */
  const noteEdit = (ids, notes) => ids.map((id) => ({ noteId: Number(id), delete: true })).concat((notes || []).map((n) => ({
    add: true,
    note: Math.max(0, Math.min(127, Math.round(n.pitch))),
    startBeats: Math.max(0, Number(n.t) || 0),
    lengthBeats: Math.max(1 / 64, Number(n.len) || 0.25),
    velocity: Math.max(1, Math.min(127, Math.round(n.vel != null ? n.vel : 100))),
    channel: typeof n.channel === 'number' ? Math.max(1, Math.min(16, Math.round(n.channel))) : 1,
  })));
  const engineIds = (notes) => (notes || []).map((n) => n.noteId).filter((id) => id != null && /^\d+$/.test(String(id)));

  H.midiFxPrint = {
    undo: 'edit midi notes',
    get: (op) => {
      const c = findC(op.key);
      return c ? { notes: cloneNotes(c.notes || []) } : null;
    },
    apply(op, v) {
      const c = findC(op.key);
      if (!c || !v) return;
      c.notes = cloneNotes(v.notes || []);
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.emit) HX.emit('midiNotes', c.id);
    },
    call: (op, v) => (v ? { tool: 'midi_note_edit', args: { regionId: op.key, edits: noteEdit(engineIds(op.before && op.before.notes), v.notes) } } : null),
    async send(op, v) {
      if (!v) return null;
      const d = H.midiFxPrint.call(op, v);
      if (!HX.mcp || !HX.mcp.connected) { if (HX.log) HX.log('mock', d.tool + ' ' + JSON.stringify(d.args)); return null; }
      const c = findC(op.key);
      if (!c || !c.real) { if (HX.log) HX.log('err', d.tool + ' skipped: mock clip'); return null; }
      /* only the notes the print read (op.before) are replaced: a note the view never showed is never deleted */
      const r = await HX.mcp.call('midi_note_edit', { regionId: op.key, edits: noteEdit(engineIds(op.before && op.before.notes), v.notes) });
      if (HX.loadClipNotes) await HX.loadClipNotes(c);
      return r;
    },
    done: async (op) => {
      const c = findC(op.key);
      if (c && c.real && HX.loadClipNotes) await HX.loadClipNotes(c);
    },
    tracks: (op) => [op.trackId],
  };

  function resolveTargetClip(track, clip) {
    if (clip && clip.kind === 'midi') return clip;
    if (HX.S && HX.S.ui && HX.S.ui.clipId && HX.findClip) {
      const f = HX.findClip(HX.S.ui.clipId);
      if (f && f.track && track && f.track.id === track.id && f.clip && f.clip.kind === 'midi') {
        return f.clip;
      }
    }
    const clips = (track && track.clips) || [];
    return clips.find((c) => c && c.kind === 'midi') || null;
  }

  function printToClip(track, clip, opts) {
    if (!track) return null;
    const target = resolveTargetClip(track, clip);
    if (!target) return null;
    const active = getTrackChain(track).filter((f) => f && f.enabled !== false);
    if (!active.length) return null;
    const beforeNotes = cloneNotes(target.notes || []);
    if (!beforeNotes.length) {   // nothing to print (or the region's notes are still being read)
      if (HX.toast) HX.toast(target.real && !target.notesLoaded ? 'The clip\'s notes are still loading; try again in a moment' : 'The clip has no notes to print', 2600);
      return null;
    }
    const afterNotes = processNoteChain(beforeNotes, active, opts);
    const label = 'Print MIDI FX (' + active.map((f) => f.name).join(' → ') + ') to ' + (target.name || target.id);
    const op = {
      trackId: track.id,
      param: 'midiFxPrint',
      key: target.id,
      before: { notes: beforeNotes },
      after: { notes: afterNotes },
    };
    if (typeof HX.commit === 'function') {
      /* the commit talks to the engine: a failed print must not surface as an unhandled rejection */
      try {
        const committing = HX.commit(label, [op]);
        if (committing && typeof committing.catch === 'function') {
          committing.catch((e) => { if (HX.log) HX.log('err', 'Print MIDI FX · ' + ((e && e.message) || e)); });
        }
      } catch (e) {
        if (HX.log) HX.log('err', 'Print MIDI FX · ' + ((e && e.message) || e));
      }
    } else {
      target.notes = afterNotes;
      if (HX.emit) HX.emit('midiNotes', target.id);
    }
    return {
      clipId: target.id,
      label,
      beforeCount: beforeNotes.length,
      afterCount: afterNotes.length,
      notes: afterNotes,
    };
  }

  HX.midiFx = {
    CATALOG,
    BY_TYPE,
    REALTIME_CATALOG,
    REALTIME_BY_TYPE,
    SCALES,
    NOTE_NAMES,
    createEffect,
    preInstrumentPosition,
    resolveRealtimePlugin,
    addRealtimeEffect,
    isRealtimeMidiFxDevice,
    applyArpeggiator,
    applyChord,
    applyScale,
    applyVelocity,
    applyNoteLength,
    applyPitch,
    applyHumanize,
    processNoteChain,
    getTrackChain,
    addEffect,
    removeEffect,
    toggleEffect,
    setParam,
    resolveTargetClip,
    printToClip,
  };
})();
