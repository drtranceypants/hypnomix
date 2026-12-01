/* Hypnomix · the mock session: a vocal-led song with generated audio peaks.
   Everything here is invented. Positions are in beats (quarter notes); a bar is 4 beats. */
(function () {
  'use strict';
  const HX = window.HX;
  const RES = 48; // peak points per beat
  HX.PEAK_RES = RES;

  const SECTIONS = [
    { name: 'Intro', bar: 1, len: 8 },
    { name: 'Verse 1', bar: 9, len: 16 },
    { name: 'Chorus 1', bar: 25, len: 16 },
    { name: 'Verse 2', bar: 41, len: 16 },
    { name: 'Chorus 2', bar: 57, len: 16 },
    { name: 'Bridge', bar: 73, len: 8 },
    { name: 'Chorus 3', bar: 81, len: 16 },
    { name: 'Outro', bar: 97, len: 8 },
  ];
  const B = (bar) => (bar - 1) * 4; // bar number → beat

  /* ── peak generators ── */
  function genVocal(len, rnd, level) {
    const p = new Float32Array(len * RES);
    let t = 0.5 + rnd() * 0.5;
    while (t < len - 0.5) {
      // a phrase: 4–7 syllables, then a breath
      const syl = 4 + Math.floor(rnd() * 4);
      for (let s = 0; s < syl && t < len; s++) {
        const d = [0.5, 0.5, 1, 1, 1.5, 2][Math.floor(rnd() * 6)];
        const a = (0.42 + rnd() * 0.4) * level;
        const i0 = Math.floor(t * RES), i1 = Math.min(p.length, Math.floor((t + d * 0.92) * RES));
        for (let i = i0; i < i1; i++) {
          const x = (i - i0) / Math.max(1, i1 - i0);
          const env = Math.min(1, x * 14) * (1 - Math.pow(x, 5) * 0.85);
          const vib = 1 + Math.sin(i * 0.9) * 0.05 + (rnd() - 0.5) * 0.18;
          p[i] = Math.max(p[i], a * env * vib);
        }
        // consonant burst at the start of some syllables
        if (rnd() < 0.35 && i0 > 1) for (let k = -2; k < 2; k++) p[i0 + k] = Math.max(p[i0 + k] || 0, a * 0.55);
        t += d;
      }
      t += 0.5 + rnd() * 1.5;
      t = Math.ceil(t * 2) / 2;
    }
    for (let i = 0; i < p.length; i++) p[i] = Math.max(p[i], 0.012 + rnd() * 0.01);
    return p;
  }
  function genDrums(len, rnd, fill) {
    const p = new Float32Array(len * RES);
    const hit = (beat, a, decay) => {
      const i0 = Math.floor(beat * RES);
      for (let i = i0; i < Math.min(p.length, i0 + RES * 2); i++) p[i] = Math.max(p[i], a * Math.exp(-(i - i0) / (RES * decay)));
    };
    for (let b = 0; b < len; b++) {
      const inBar = b % 4;
      hit(b + 0, 0.24 + rnd() * 0.05, 0.08);
      hit(b + 0.5, 0.2 + rnd() * 0.05, 0.08);
      if (inBar === 0 || inBar === 2) hit(b, 0.92 + rnd() * 0.06, 0.22);
      if (inBar === 2 && rnd() < 0.3) hit(b + 0.75, 0.6, 0.15);
      if (inBar === 1 || inBar === 3) hit(b, 0.78 + rnd() * 0.08, 0.3);
      if (fill && b >= len - 4) for (let s = 0; s < 4; s++) hit(b + s * 0.25, 0.45 + rnd() * 0.4, 0.12);
    }
    for (let i = 0; i < p.length; i++) p[i] = Math.max(p[i], 0.02 + rnd() * 0.02);
    return p;
  }
  function genBass(len, rnd) {
    const p = new Float32Array(len * RES);
    let b = 0;
    while (b < len) {
      const d = rnd() < 0.7 ? 1 : rnd() < 0.5 ? 0.5 : 2;
      const a = 0.55 + rnd() * 0.18;
      const i0 = Math.floor(b * RES), i1 = Math.min(p.length, Math.floor((b + d * 0.95) * RES));
      for (let i = i0; i < i1; i++) { const x = (i - i0) / (i1 - i0); p[i] = a * Math.min(1, x * 30) * (1 - x * 0.35) * (1 + Math.sin(i * 0.31) * 0.04); }
      b += d;
    }
    return p;
  }
  function genGuitar(len, rnd, soft) {
    const p = new Float32Array(len * RES);
    for (let b = 0; b < len; b += soft ? 2 : 1) {
      const a = (soft ? 0.32 : 0.5) + rnd() * 0.2;
      const i0 = Math.floor(b * RES);
      for (let i = i0; i < Math.min(p.length, i0 + RES * (soft ? 2 : 1)); i++) {
        const x = (i - i0) / RES;
        p[i] = Math.max(p[i], a * Math.min(1, x * 40) * Math.exp(-x * (soft ? 0.7 : 1.6)) * (1 + (rnd() - 0.5) * 0.25));
      }
    }
    for (let i = 0; i < p.length; i++) p[i] = Math.max(p[i], 0.03 + rnd() * 0.025); // a little hiss (the scan finds it)
    return p;
  }
  /* MIDI keys: Am – F – C – G, one chord per bar, voiced around middle C */
  const CHORDS = [[57, 60, 64, 69], [53, 57, 60, 65], [55, 60, 64, 67], [55, 59, 62, 67]];
  let mockNoteSeq = 0;
  function genNotes(len, rnd, offsetBar) {
    const notes = [];
    for (let bar = 0; bar < len / 4; bar++) {
      const ch = CHORDS[(bar + offsetBar) % 4];
      ch.forEach((pitch, k) => notes.push({ noteId: 'mn' + ++mockNoteSeq, channel: 1, t: bar * 4 + (k === 0 ? 0 : 0.02 * k), len: k === 0 ? 4 : 3.5, pitch, vel: 70 + Math.floor(rnd() * 30) }));
      if (rnd() < 0.6) notes.push({ noteId: 'mn' + ++mockNoteSeq, channel: 1, t: bar * 4 + 2.5, len: 1, pitch: ch[3] + 12, vel: 64 });
    }
    return notes;
  }

  /* mock engine for MIDI note tools (midi_note_list, midi_note_edit, midi_note_import_json_into_region, track_get_mpe) */
  HX.createMockMidiEngine = function (initialByRegion, mpeByTrack) {
    const store = new Map();
    let seq = 1000;
    if (initialByRegion) {
      Object.keys(initialByRegion).forEach((rid) => {
        store.set(rid, (initialByRegion[rid] || []).map((n) => ({
          noteId: n.noteId != null ? String(n.noteId) : 'n' + ++seq,
          note: n.note != null ? n.note : (n.pitch != null ? n.pitch : 60),
          velocity: n.velocity != null ? n.velocity : (n.vel != null ? n.vel : 100),
          channel: n.channel != null ? n.channel : 1,
          startRegionBeats: n.startRegionBeats != null ? n.startRegionBeats : (n.t != null ? n.t : 0),
          lengthBeats: n.lengthBeats != null ? n.lengthBeats : (n.len != null ? n.len : 0.5),
        })));
      });
    }
    const calls = [];
    function call(tool, args) {
      calls.push({ tool, args: JSON.parse(JSON.stringify(args || {})) });
      const rid = args && args.regionId;
      if (tool === 'midi_note_list') {
        const list = store.get(rid) || [];
        return {
          regionId: rid,
          notes: list.map((n) => Object.assign({}, n, { endRegionBeats: n.startRegionBeats + n.lengthBeats })),
        };
      }
      if (tool === 'midi_note_edit') {
        const list = store.get(rid) || [];
        const edits = (args && args.edits) || [];
        let changed = 0, deleted = 0, unchanged = 0, notFound = 0;
        const toDelete = new Set();
        edits.forEach((ed) => {
          const item = list.find((n) => n.noteId === String(ed.noteId));
          if (!item) { notFound++; return; }
          if (ed.delete) { toDelete.add(item.noteId); deleted++; return; }
          let dirty = false;
          if (typeof ed.note === 'number' && ed.note !== item.note) { item.note = Math.max(0, Math.min(127, Math.round(ed.note))); dirty = true; }
          if (typeof ed.deltaSemitones === 'number' && ed.deltaSemitones !== 0) { item.note = Math.max(0, Math.min(127, Math.round(item.note + ed.deltaSemitones))); dirty = true; }
          if (typeof ed.velocity === 'number' && ed.velocity !== item.velocity) { item.velocity = Math.max(1, Math.min(127, Math.round(ed.velocity))); dirty = true; }
          if (typeof ed.deltaVelocity === 'number' && ed.deltaVelocity !== 0) { item.velocity = Math.max(1, Math.min(127, Math.round(item.velocity + ed.deltaVelocity))); dirty = true; }
          if (typeof ed.channel === 'number' && ed.channel !== item.channel) { item.channel = Math.max(1, Math.min(16, Math.round(ed.channel))); dirty = true; }
          if (typeof ed.startBeats === 'number' && ed.startBeats !== item.startRegionBeats) { item.startRegionBeats = Math.max(0, ed.startBeats); dirty = true; }
          if (typeof ed.deltaBeats === 'number' && ed.deltaBeats !== 0) { item.startRegionBeats = Math.max(0, item.startRegionBeats + ed.deltaBeats); dirty = true; }
          if (typeof ed.lengthBeats === 'number' && ed.lengthBeats !== item.lengthBeats) { item.lengthBeats = Math.max(1 / 64, ed.lengthBeats); dirty = true; }
          if (typeof ed.probability === 'number') {
            const p = Math.max(0, Math.min(100, Math.round(ed.probability)));
            if (p !== (typeof item.probability === 'number' ? item.probability : 100)) { item.probability = p; dirty = true; }
          }
          if (dirty) changed++; else unchanged++;
        });
        store.set(rid, list.filter((n) => !toDelete.has(n.noteId)));
        return { regionId: rid, summary: { changed, deleted, unchanged, notFound } };
      }
      if (tool === 'midi_note_import_json_into_region') {
        /* the engine's format: midi.midi_events, each note { bar, b, n, v?, l?, t?, channel? }, bar 1 beat 1 = region start,
           b in the time signature's beat unit, l in beats (quarter notes), t extra ticks */
        const list = store.get(rid) || [];
        const midi = (args && args.midi) || {};
        if (!Array.isArray(midi.midi_events)) throw new Error('Missing midi.midi_events (expected an array of event objects)');
        const tpq = midi.ticks_per_quarter || 480;
        const sig = String(midi.time_signature || '4/4').split('/').map(Number);
        const qPerUnit = 4 / (sig[1] || 4), qPerBar = (sig[0] || 4) * qPerUnit;
        let added = 0;
        midi.midi_events.forEach((n) => {
          const startRegionBeats = Math.max(0, ((n.bar || 1) - 1) * qPerBar + ((n.b || 1) - 1) * qPerUnit + (n.t || 0) / tpq);
          list.push({
            noteId: 'n' + ++seq,
            note: Math.max(0, Math.min(127, Math.round(n.n != null ? n.n : 60))),
            velocity: Math.max(1, Math.min(127, Math.round(n.v != null ? n.v : 64))),
            channel: Math.max(1, Math.min(16, Math.round(n.channel != null ? n.channel : (midi.channel || 1)))),
            startRegionBeats,
            lengthBeats: Math.max(1 / 64, n.l != null ? n.l : 1),
          });
          added++;
        });
        store.set(rid, list);
        return { regionId: rid, importedNotes: added };
      }
      if (tool === 'track_get_mpe') {
        const tid = (args && (args.track_id || args.trackId)) || '';
        const cfg = mpeByTrack && mpeByTrack[tid];
        if (cfg && cfg.on) {
          const members = Array.isArray(cfg.memberChannels) ? cfg.memberChannels.slice() : [];
          return {
            trackId: tid,
            name: cfg.name || 'Track',
            on: true,
            zone: cfg.zone || 'lower',
            members: typeof cfg.members === 'number' ? cfg.members : members.length,
            memberBendRange: cfg.memberBendRange != null ? cfg.memberBendRange : 48,
            globalBendRange: cfg.globalBendRange != null ? cfg.globalBendRange : 2,
            globalChannel: cfg.globalChannel != null ? cfg.globalChannel : (cfg.zone === 'upper' ? 16 : 1),
            memberChannels: members,
          };
        }
        return {
          trackId: tid,
          name: (cfg && cfg.name) || 'Track',
          on: false,
          zone: 'off',
          members: null,
          memberBendRange: null,
          globalBendRange: null,
          globalChannel: null,
          memberChannels: [],
        };
      }
      throw new Error('mock midi engine: unknown tool ' + tool);
    }
    return { call, calls, store };
  };

  let clipSeq = 0;
  function clip(track, startBar, lenBars, name, opts) {
    const len = lenBars * 4;
    const seed = HX.hash(track.name + ':' + startBar);
    const rnd = HX.rng(seed);
    const c = { id: 'c' + ++clipSeq, name, start: B(startBar), len, gainDb: 0, kind: track.kind === 'midi' ? 'midi' : 'audio', seed, fadeIn: 0.02, fadeOut: 0.12 };
    const k = track.role;
    if (c.kind === 'midi') c.notes = genNotes(len, rnd, 0);
    else if (k === 'vocal') c.peaks = genVocal(len, rnd, (opts && opts.level) || 1);
    else if (k === 'drums') c.peaks = genDrums(len, rnd, opts && opts.fill);
    else if (k === 'bass') c.peaks = genBass(len, rnd);
    else c.peaks = genGuitar(len, rnd, opts && opts.soft);
    track.clips.push(c);
    return c;
  }

  const P = (n, v, min, max, unit, extra) => Object.assign({ n, v, min, max, unit: unit || '' }, extra || {});
  const dev = (name, kind, params, extra) => Object.assign({ id: 'd' + HX.hash(name + Math.random()).toString(36), name, kind, on: true, params }, extra || {});
  const EQ = (bands) => dev('ACE EQ', 'eq', [P('Low', bands[0], -12, 12, 'dB'), P('Lo-Mid', bands[1], -12, 12, 'dB'), P('Hi-Mid', bands[2], -12, 12, 'dB'), P('High', bands[3], -12, 12, 'dB'), P('HPF', bands[4], 20, 400, 'Hz', { log: true }), P('Output', 0, -12, 12, 'dB')]);
  const COMP = (thr, ratio, att, rel, mk) => dev('ACE Compressor', 'comp', [P('Threshold', thr, -40, 0, 'dB'), P('Ratio', ratio, 1, 20, ':1'), P('Attack', att, 0.1, 100, 'ms', { log: true }), P('Release', rel, 10, 1000, 'ms', { log: true }), P('Makeup', mk, 0, 24, 'dB'), P('Mix', 100, 0, 100, '%')]);

  function makeTrack(id, name, role, kind, color, faderDb, pan, devices, sendDb) {
    return { id, name, role, kind, color, faderDb, pan, mute: false, solo: false, arm: false, monitor: 'auto', clips: [], devices, sends: sendDb == null ? [] : [{ index: 0, name: 'Reverb', db: sendDb, postFader: true }, { index: 1, name: 'Delay', db: -193, postFader: true }], height: 60, meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false } };
  }

  HX.makeMockStreamBus = function (pairId) {
    const bus = makeTrack('stream', 'Stream', 'return', 'bus', '#5ba8a0', 0, 0, [
      dev('Limiter', 'limiter', [P('Ceiling', -1, -6, 0, 'dBTP')]),
    ], null);
    bus.isReturn = true;
    bus.isStream = true;
    bus.streamPair = pairId || 'out:3-4';
    return bus;
  };

  function makeBigSession() {
    clipSeq = 0;
    const ROLES = ['vocal', 'drums', 'bass', 'keys', 'guitar'];
    const COLORS = ['#d9967a', '#c8b37c', '#93b39a', '#8eaab8', '#a9a0c4'];
    const len = 16; // 4 bars = 16 beats
    const peakPool = {
      vocal: genVocal(len, HX.rng(101), 1),
      drums: genDrums(len, HX.rng(102), false),
      bass: genBass(len, HX.rng(103)),
      guitar: genGuitar(len, HX.rng(104), false),
    };
    const midiPool = genNotes(len, HX.rng(105), 0);
    const tracks = [];
    for (let i = 0; i < 100; i++) {
      const role = ROLES[i % ROLES.length];
      const kind = role === 'keys' ? 'midi' : 'audio';
      const devices = i < 40 ? [i % 2 === 0 ? EQ([-1.5, -1, 1, 1.5, 80]) : COMP(-18, 3, 10, 120, 2)] : [];
      const tr = makeTrack('t' + (i + 1), 'Track ' + (i + 1), role, kind, COLORS[i % COLORS.length], -3, 0, devices, i < 20 ? -14 : null);
      if (i < 20) tr.autoShown = ['gain'];
      for (let c = 0; c < 20; c++) {
        const startBar = 1 + c * 4;
        const cl = {
          id: 'c' + ++clipSeq, name: 'Clip ' + (c + 1), start: B(startBar), len,
          gainDb: 0, kind, seed: i * 31 + c, fadeIn: 0.02, fadeOut: 0.12,
        };
        if (kind === 'midi') cl.notes = midiPool;
        else cl.peaks = peakPool[role];
        tr.clips.push(cl);
      }
      tracks.push(tr);
    }
    const ret = makeTrack('r1', 'Reverb', 'return', 'bus', '#9aa3ad', -2.0, 0, [dev('ACE Reverb', 'reverb', [P('Size', 64, 0, 100, '%'), P('Decay', 2.4, 0.2, 10, 's', { log: true }), P('Mix', 100, 0, 100, '%')])], null);
    ret.isReturn = true; ret.height = 24;
    const retDelay = makeTrack('r2', 'Delay', 'return', 'bus', '#8eaab8', -4.0, 0, [dev('ACE Delay', 'delay', [P('Time', 0.75, 0.125, 2, 'beat'), P('Feedback', 35, 0, 95, '%'), P('Mix', 100, 0, 100, '%')])], null);
    retDelay.isReturn = true; retDelay.height = 24;
    const master = makeTrack('m', 'Master', 'master', 'master', '#bdb6aa', 0, 0, [dev('Limiter', 'limiter', [P('Gain', 3, 0, 24, 'dB'), P('Ceiling', -0.3, -6, 0, 'dBTP')])], null);
    master.isMaster = true; master.height = 64;
    const cues = [];
    for (let i = 0; i < 64; i++) {
      const tr = tracks[i % 8];
      const slot = Math.floor(i / 8);
      cues.push({ id: 'cue' + (i + 1), trackId: tr.id, slot, name: 'Cue ' + (i + 1), clipId: tr.clips[slot % tr.clips.length].id });
    }
    return {
      name: 'Big Practice Song',
      tempo: 120, sig: [4, 4], sampleRate: 48000,
      lengthBeats: B(81),
      sections: SECTIONS.slice(0, 8).map((s, idx) => ({ name: s.name, start: B(1 + idx * 10), len: 40 })),
      loop: { on: false, start: B(17), end: B(33) },
      tracks, returns: [ret, retDelay], master, cues,
      snapshots: [{ name: 'Big Practice Song', when: 'current', current: true }],
    };
  }
  HX.makeBigMockSession = makeBigSession;

  HX.makeMockSession = function (opts) {
    if (opts && opts.big) return makeBigSession();
    clipSeq = 0;
    const t = [
      makeTrack('t1', 'Lead Vocal', 'vocal', 'audio', '#d9967a', -3.2, 0, [
        EQ([-1.5, -2, 1.5, 2.5, 90]), COMP(-18, 3, 8, 120, 3),
        dev('De-esser', 'deess', [
          P('Freq', 6800, 3000, 12000, 'Hz', { log: true, def: 6800 }),
          P('Amount', 4.5, 0, 12, 'dB', { def: 4.5 }),
          P('Threshold', -22, -48, 0, 'dB', { def: -22 }),
          P('Q', 2.4, 0.5, 8, '', { def: 2.4 }),
          P('Range', 8, 0, 18, 'dB', { def: 8 }),
          P('Listen', 0, 0, 1, '', { toggle: true, def: 0 }),
        ]),
        dev('hx Smooth', 'hx', [
          P('Amount', 22, 0, 100, '%', { def: 22 }),
          P('Focus', 3200, 1000, 8000, 'Hz', { log: true, def: 3200 }),
          P('Sharpness', 55, 0, 100, '%', { def: 55 }),
          P('Selectivity', 60, 0, 100, '%', { def: 60 }),
          P('Mix', 100, 0, 100, '%', { def: 100 }),
          P('Delta', 0, 0, 1, '', { toggle: true, def: 0 }),
        ]),
      ], -14),
      makeTrack('t2', 'Harmony 1', 'vocal', 'audio', '#d6a98c', -6.0, -0.32, [EQ([-3, -2.5, 0.5, 2, 140]), COMP(-20, 4, 6, 100, 4)], -10),
      makeTrack('t3', 'Harmony 2', 'vocal', 'audio', '#cdb48f', -8.5, 0.34, [EQ([-3, -2.5, 0.5, 2, 140]), COMP(-20, 4, 6, 100, 4)], -10),
      makeTrack('t4', 'Drums', 'drums', 'audio', '#c8b37c', -4.0, 0, [
        EQ([2, -3, 1, 1.5, 30]), COMP(-14, 4, 20, 80, 2),
        dev('Saturator', 'sat', [
          P('Drive', 3.5, 0, 24, 'dB', { def: 3.5 }),
          P('Color', 40, 0, 100, '%', { def: 40 }),
          P('Tone', 0, -12, 12, 'dB', { def: 0 }),
          P('Bias', 15, 0, 100, '%', { def: 15 }),
          P('Output', -1.5, -12, 12, 'dB', { def: -1.5 }),
          P('Mix', 35, 0, 100, '%', { def: 35 }),
        ]),
      ], -24),
      makeTrack('t5', 'Bass', 'bass', 'audio', '#93b39a', -5.5, 0, [
        EQ([1.5, -2, 0, -1, 35]), COMP(-16, 4, 15, 150, 2),
        dev('hx Sidechain', 'hx', [
          P('Key', 0, 0, 1, '', { labels: ['Drums', 'Kick'], def: 0 }),
          P('Depth', 0, 0, 12, 'dB', { def: 0 }),
          P('Attack', 5, 0.5, 50, 'ms', { log: true, def: 5 }),
          P('Hold', 18, 0, 120, 'ms', { def: 18 }),
          P('Release', 90, 20, 400, 'ms', { def: 90 }),
          P('Curve', 50, 0, 100, '%', { def: 50 }),
        ]),
      ], null),
      makeTrack('t6', 'Keys', 'keys', 'midi', '#8eaab8', -9.0, -0.12, [
        dev('Electric Piano', 'instrument', [
          P('Tone', 45, 0, 100, '%', { def: 45 }),
          P('Tine', 55, 0, 100, '%', { def: 55 }),
          P('Drive', 18, 0, 100, '%', { def: 18 }),
          P('Tremolo', 18, 0, 100, '%', { def: 18 }),
          P('Rate', 4.2, 0.5, 12, 'Hz', { def: 4.2 }),
          P('Release', 420, 50, 2000, 'ms', { log: true, def: 420 }),
        ]),
        EQ([-2, -1, -1.5, 1, 80]),
      ], -16),
      makeTrack('t7', 'Guitar', 'guitar', 'audio', '#a9a0c4', -8.0, 0.4, [
        EQ([-4, -1, 1, 1, 110]), COMP(-18, 2.5, 12, 160, 2),
        dev('ACE Delay', 'delay', [
          P('Time', 0.75, 0.125, 2, 'beat', { def: 0.75 }),
          P('Feedback', 28, 0, 95, '%', { def: 28 }),
          P('Low Cut', 180, 20, 1000, 'Hz', { log: true, def: 180 }),
          P('High Cut', 6800, 1000, 18000, 'Hz', { log: true, def: 6800 }),
          P('Spread', 45, 0, 100, '%', { def: 45 }),
          P('Mix', 14, 0, 100, '%', { def: 14 }),
        ]),
      ], -18),
    ];
    const ret = makeTrack('r1', 'Reverb', 'return', 'bus', '#9aa3ad', -2.0, 0, [dev('ACE Reverb', 'reverb', [P('Size', 64, 0, 100, '%'), P('Decay', 2.4, 0.2, 10, 's', { log: true }), P('Pre-delay', 22, 0, 200, 'ms'), P('Damping', 55, 0, 100, '%'), P('Mix', 100, 0, 100, '%')]), EQ([-6, -1, 0, -3, 220])], null);
    ret.isReturn = true; ret.height = 24;
    const retDelay = makeTrack('r2', 'Delay', 'return', 'bus', '#8eaab8', -4.0, 0, [dev('ACE Delay', 'delay', [P('Time', 0.75, 0.125, 2, 'beat', { def: 0.75 }), P('Feedback', 35, 0, 95, '%', { def: 35 }), P('Low Cut', 220, 20, 1000, 'Hz', { log: true, def: 220 }), P('High Cut', 5800, 1000, 18000, 'Hz', { log: true, def: 5800 }), P('Spread', 60, 0, 100, '%', { def: 60 }), P('Mix', 100, 0, 100, '%', { def: 100 })])], null);
    retDelay.isReturn = true; retDelay.height = 24;
    const master = makeTrack('m', 'Master', 'master', 'master', '#bdb6aa', 0, 0, [EQ([0.5, 0, 0, 0.8, 20]), dev('Bus Comp', 'comp', [P('Threshold', -10, -40, 0, 'dB'), P('Ratio', 2, 1, 20, ':1'), P('Attack', 30, 0.1, 100, 'ms', { log: true }), P('Release', 200, 10, 1000, 'ms', { log: true }), P('Makeup', 1, 0, 24, 'dB'), P('Mix', 100, 0, 100, '%')]), dev('Limiter', 'limiter', [P('Gain', 4.5, 0, 24, 'dB', { def: 4.5 }), P('Ceiling', -0.3, -6, 0, 'dBTP', { def: -0.3 }), P('Release', 60, 1, 1000, 'ms', { log: true, def: 60 }), P('Lookahead', 1.5, 0, 10, 'ms', { def: 1.5 })])], null);
    master.isMaster = true; master.height = 64;

    const [lead, h1, h2, dr, bs, ky, gt] = t;
    clip(lead, 9, 8, 'Verse 1 A'); clip(lead, 17, 8, 'Verse 1 B');
    clip(lead, 25, 16, 'Chorus 1');
    clip(lead, 41, 8, 'Verse 2 A'); clip(lead, 49, 8, 'Verse 2 B', { level: 0.72 });
    clip(lead, 57, 16, 'Chorus 2'); clip(lead, 73, 8, 'Bridge'); clip(lead, 81, 16, 'Chorus 3'); clip(lead, 97, 4, 'Ad-lib');
    [25, 57, 81].forEach((b, i) => clip(h1, b, 16, 'Chorus ' + (i + 1) + ' hi', { level: i === 0 ? 1.15 : 0.9 }));
    clip(h1, 73, 8, 'Bridge hi');
    [25, 57, 81].forEach((b, i) => clip(h2, b, 16, 'Chorus ' + (i + 1) + ' lo', { level: 0.85 }));
    clip(dr, 5, 4, 'Intro fill', { fill: true });
    [[9, 16, 'Verse'], [25, 16, 'Chorus'], [41, 16, 'Verse'], [57, 16, 'Chorus'], [73, 8, 'Bridge'], [81, 16, 'Chorus'], [97, 4, 'Outro']].forEach(([b, l, n]) => clip(dr, b, l, n, { fill: n === 'Chorus' }));
    [[9, 16, 'Verse'], [25, 16, 'Chorus'], [41, 16, 'Verse'], [57, 16, 'Chorus'], [73, 8, 'Bridge'], [81, 16, 'Chorus'], [97, 8, 'Outro']].forEach(([b, l, n]) => clip(bs, b, l, n));
    SECTIONS.forEach((s) => clip(ky, s.bar, s.len, s.name));
    clip(gt, 1, 8, 'Intro', { soft: true });
    [25, 57, 81].forEach((b, i) => clip(gt, b, 16, 'Chorus ' + (i + 1)));
    clip(gt, 97, 8, 'Outro', { soft: true });

    return {
      name: 'Practice Song',
      tempo: 92, sig: [4, 4], meter: [4, 4], sampleRate: 48000,
      lengthBeats: B(105),
      sections: SECTIONS.map((s) => ({ name: s.name, start: B(s.bar), len: s.len * 4 })),
      loop: { on: false, start: B(25), end: B(41) },
      tracks: t, returns: [ret, retDelay], master,
      snapshots: [
        { name: 'Practice Song', file: '/mock/Practice Song.ardour', when: 'current', current: true },
        { name: 'Practice Song — rough 3', file: '/mock/Practice Song — rough 3.ardour', when: '2 days ago', current: false },
        { name: 'Practice Song — pre-comp', file: '/mock/Practice Song — pre-comp.ardour', when: 'last week', current: false },
      ],
    };
  };

  /* mock engine tool handler for page tests and offline demo */
  HX.mockCall = function (name, args) {
    args = args || {};
    const sess = HX.S && HX.S.session;
    if (!sess) return { ok: false };
    if (name === 'session_list_snapshots') {
      return {
        folder: sess.folder || '/mock',
        dirty: !!HX.dirty,
        snapshots: (sess.snapshots || []).map((s) => ({
          name: s.name,
          file: s.file || ((sess.folder || '/mock') + '/' + s.name + '.ardour'),
          open: !!s.current,
          current: !!s.current,
          when: s.when || '',
        })),
      };
    }
    if (name === 'session_save') {
      if (args.snapshotName) {
        const sn = String(args.snapshotName).trim();
        const sw = !!args.switchToSnapshot;
        if (sw) (sess.snapshots || []).forEach((s) => { s.current = false; });
        const existing = (sess.snapshots || []).find((s) => s.name === sn);
        if (existing) { existing.when = 'just now'; if (sw) existing.current = true; }
        else (sess.snapshots = sess.snapshots || []).push({ name: sn, file: (sess.folder || '/mock') + '/' + sn + '.ardour', when: 'just now', current: sw });
        return { ok: true, snapshotName: sn, switchToSnapshot: sw };
      }
      return { ok: true };
    }
    if (name === 'session_quick_snapshot') {
      const sw = !!args.switchToSnapshot;
      const n = (sess.snapshots ? sess.snapshots.length : 0) + 1;
      const sn = sess.name + ' — snapshot ' + n;
      if (sw) (sess.snapshots || []).forEach((s) => { s.current = false; });
      (sess.snapshots = sess.snapshots || []).push({ name: sn, file: (sess.folder || '/mock') + '/' + sn + '.ardour', when: 'just now', current: sw });
      return { ok: true, snapshotName: sn, switchToSnapshot: sw };
    }
    if (name === 'session_undo') {
      const count = Math.max(1, args.count || 1);
      const before = sess._mockUndoDepth != null ? sess._mockUndoDepth : (HX.S.history ? HX.S.history.length : 0);
      const after = Math.max(0, before - count);
      sess._mockUndoDepth = after;
      return { undoDepthBefore: before, undoDepthAfter: after, redoDepthBefore: 0, redoDepthAfter: before - after };
    }
    if (name === 'session_redo') {
      const count = Math.max(1, args.count || 1);
      const before = sess._mockRedoDepth != null ? sess._mockRedoDepth : (HX.S.future ? HX.S.future.length : 0);
      const after = Math.max(0, before - count);
      sess._mockRedoDepth = after;
      return { undoDepthBefore: 0, undoDepthAfter: before - after, redoDepthBefore: before, redoDepthAfter: after };
    }
    return { ok: true };
  };

  /* session clip grid derived from the arrangement: one scene per section (or explicit cues when present) */
  HX.buildScenes = function (S) {
    if (S.cues && S.cues.length) {
      const byKey = new Map();
      S.cues.forEach((cue) => byKey.set(cue.trackId + ':' + cue.slot, cue));
      return S.sections.map((sec, si) => ({
        name: sec.name, start: sec.start, len: sec.len,
        slots: S.tracks.map((tr) => {
          const cue = byKey.get(tr.id + ':' + si);
          return cue ? { clipId: cue.clipId, name: cue.name, len: 16 } : null;
        }),
      }));
    }
    return S.sections.map((sec) => ({
      name: sec.name, start: sec.start, len: sec.len,
      slots: S.tracks.map((tr) => {
        const c = tr.clips.find((c) => c.start < sec.start + sec.len && c.start + c.len > sec.start);
        return c ? { clipId: c.id, name: c.name, len: Math.min(c.len, 16) } : null;
      }),
    }));
  };

  /* scan findings, in hypnomix's own terms (rules from the toolkit: vocallevel, harmony balance,
     comp edges, chord-checked gentle tuning, stacks, masking, dehiss, true peak after AAC) */
  HX.makeFindings = function () {
    return [
      { id: 'f1', sev: 'high', kind: 'vocallevel', track: 't1', at: 48 * 4, title: 'Verse 2 B sits 2.8 dB under the rest of the lead', detail: 'Line-to-line vocal level drops in bars 49–56 (short-term LUFS −2.8 against the song median). The listener loses the words in the second half of verse 2.', fix: { label: 'Clip gain on “Verse 2 B”', param: 'clipGain', clip: 'Verse 2 B', amount: 2.5, unit: 'dB', min: 0, max: 4, step: 0.5, tool: 'region_set_gain_db' }, ev: 'level' },
      { id: 'f2', sev: 'high', kind: 'harmony', track: 't2', at: 24 * 4, title: 'Harmony 1 is louder than the lead in Chorus 1', detail: 'In bars 25–40 Harmony 1 peaks 0.9 dB above the lead line. Rule: uppers sit 1.5 dB under the melody. Only this chorus overshadows; choruses 2 and 3 are fine and are left alone.', fix: { label: 'Clip gain on “Chorus 1 hi”', param: 'clipGain', clip: 'Chorus 1 hi', amount: -2.4, unit: 'dB', min: -4, max: 0, step: 0.1, tool: 'region_set_gain_db' }, ev: 'harmony' },
      { id: 'f3', sev: 'med', kind: 'edge', track: 't1', at: 32 * 4 + 1, title: 'Comp edge clips the “s” of “stay” (bar 33)', detail: 'The clip fade-in starts 14 ms after the consonant onset, so the first “s” is cut. Fix moves the clip start and fade 18 ms earlier on your comp; nothing is re-rendered.', fix: { label: 'Extend clip start earlier', param: 'edge', amount: 18, unit: 'ms', min: 6, max: 30, step: 1, tool: 'region_resize_samples' }, ev: 'edge' },
      { id: 'f4', sev: 'med', kind: 'tune', track: 't1', at: 61 * 4 + 2, title: 'Held note 28 c flat on “home” (bar 62)', detail: 'Chord check: A minor under the note, target A4 is a chord tone, no clash. Gentle tune: 35% toward pitch (≈10 c), only this note is spliced. The scoop into the note is kept.', fix: { label: 'Tune toward A4', param: 'tune', amount: 35, unit: '%', min: 10, max: 60, step: 5, tool: 'HypnoMix fix (bridge)' }, ev: 'pitch' },
      { id: 'f5', sev: 'med', kind: 'mask', track: 't5', at: 56 * 4, title: 'Bass and kick mask each other at 60–90 Hz in choruses', detail: 'Kick and bass share 72 Hz energy on the downbeats of every chorus; the low end blurs and the master compressor pumps. A 2 dB keyed dip on the bass clears it.', fix: { label: 'hx Sidechain depth (Bass ← Kick)', param: 'device', device: 'hx Sidechain', p: 'Depth', amount: 2, unit: 'dB', min: 0.5, max: 6, step: 0.5, tool: 'plugin_set_parameter_by_index_value' }, ev: 'spectrum' },
      { id: 'f6', sev: 'low', kind: 'res', track: 't6', at: 24 * 4, title: 'Keys ring at 3.1 kHz behind the vocal', detail: 'A narrow resonance at 3.1 kHz overlaps the lead’s presence range in choruses. A small hi-mid cut leaves room without dulling the keys.', fix: { label: 'ACE EQ Hi-Mid', param: 'device', device: 'ACE EQ', p: 'Hi-Mid', amount: -2.5, unit: 'dB', min: -6, max: 0, step: 0.5, tool: 'plugin_set_parameter_by_index_value' }, ev: 'spectrum' },
      { id: 'f7', sev: 'med', kind: 'stack', track: 't3', at: 58 * 4, title: 'Harmony 2 lands 38 ms late in Chorus 2', detail: 'Against the stack’s average onset, Harmony 2 is late on 6 of 9 phrases in bars 57–72. Nudge halfway to the group mean with a slight grid pull, never onto the lead.', fix: { label: 'Nudge earlier', param: 'nudge', amount: 19, unit: 'ms', min: 5, max: 38, step: 1, tool: 'region_move_by_samples' }, ev: 'timing' },
      { id: 'f8', sev: 'low', kind: 'hiss', track: 't7', at: 0, title: 'Guitar hiss under the intro (−58 dBFS floor)', detail: 'The intro guitar has a steady broadband floor that becomes audible before the drums enter. A light dehiss (6 dB) keeps the pick noise.', fix: { label: 'hx Dehiss reduction', param: 'insert', device: 'hx Dehiss', amount: 6, unit: 'dB', min: 2, max: 12, step: 1, tool: 'plugin_add_by_plugin_id' }, ev: 'floor' },
      { id: 'f9', sev: 'high', kind: 'peak', track: 'm', at: 80 * 4, title: 'Master reaches +0.7 dBTP after AAC encoding', detail: 'Streaming encodes overshoot: the chorus 3 peaks clip after AAC at 256 kbps. Lower the limiter ceiling so the encoded file stays under −1 dBTP.', fix: { label: 'Limiter ceiling', param: 'device', device: 'Limiter', p: 'Ceiling', amount: -1.0, unit: 'dBTP', min: -2, max: -0.5, step: 0.1, tool: 'plugin_set_parameter_by_index_value' }, ev: 'peak' },
    ].map((f) => Object.assign(f, { status: 'open', ab: 'A', orig: f.fix.amount }));
  };

  HX.BROWSER = {
    cats: [
      { id: 'sounds', name: 'Sounds', n: 12 }, { id: 'drums', name: 'Drums', n: 8 }, { id: 'inst', name: 'Instruments', n: 9 },
      { id: 'afx', name: 'Audio Effects', n: 16 }, { id: 'mfx', name: 'MIDI Effects', n: 7 }, { id: 'plug', name: 'Plug-ins', n: 7 },
      { id: 'hx', name: 'HypnoMix Tools', n: 6 },
      { id: 'grooves', name: 'Grooves', n: 7 }, { id: 'clips', name: 'Clips', n: 8 }, { id: 'samples', name: 'Samples', n: 10 },
    ],
    places: [{ id: 'proj', name: 'This Project', n: 7 }, { id: 'snaps', name: 'Snapshots', n: 3 }, { id: 'user', name: 'User Library', n: 3 }],
    items: {
      sounds: [
        { name: 'Analog Pad · Dusk', cat: 'Pads', type: 'Built-in', sub: 'Pad' },
        { name: 'Bowed Glass', cat: 'Pads', type: 'Built-in', sub: 'Pad' },
        { name: 'Cassette Choir', cat: 'Pads', type: 'Built-in', sub: 'Pad' },
        { name: 'Felt Piano Close', cat: 'Keys', type: 'Built-in', sub: 'Keys' },
        { name: 'Mellow Keys', cat: 'Keys', type: 'Built-in', sub: 'Keys' },
        { name: 'Night Bus Keys', cat: 'Keys', type: 'Built-in', sub: 'Keys' },
        { name: 'Tremolo Keys', cat: 'Keys', type: 'Built-in', sub: 'Keys' },
        { name: 'Warm Sub', cat: 'Bass', type: 'Built-in', sub: 'Bass' },
        { name: 'Analog Reese Bass', cat: 'Bass', type: 'Built-in', sub: 'Bass' },
        { name: 'Soft Strings', cat: 'Strings & Winds', type: 'Built-in', sub: 'Strings' },
        { name: 'Tape Flute', cat: 'Strings & Winds', type: 'Built-in', sub: 'Winds' },
        { name: 'Plucked Nylon Arp', cat: 'Plucks', type: 'Built-in', sub: 'Pluck' },
      ],
      drums: [
        { name: 'AVL Drumkits · Black Pearl', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'AVL · Acoustic' },
        { name: 'AVL Drumkits · Red Zeppelin', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'AVL · Rock' },
        { name: 'AVL Drumkits · Blonde Bop', cat: 'Acoustic Kits', type: 'Free / Open Source', sub: 'AVL · Jazz' },
        { name: '808 Kit', cat: 'Electronic Kits', type: 'Built-in', sub: 'Built-in · 808' },
        { name: '909 Kit', cat: 'Electronic Kits', type: 'Built-in', sub: 'Built-in · 909' },
        { name: 'Acoustic Boom-Bap', cat: 'Hip-Hop & Lo-Fi', type: 'Built-in', sub: 'Built-in · Boom-Bap' },
        { name: 'Lo-Fi Dusty Kit', cat: 'Hip-Hop & Lo-Fi', type: 'Built-in', sub: 'Built-in · Lo-Fi' },
        { name: 'Perc & Shakers', cat: 'Percussion', type: 'Built-in', sub: 'Built-in · Percussion' },
      ],
      inst: [
        { name: 'General MIDI Synth', cat: 'Built-in', type: 'Built-in', sub: 'Built-in · GM' },
        { name: 'Reasonable Synth', cat: 'Built-in', type: 'Built-in', sub: 'Built-in · Synth' },
        { name: 'ACE Fluid Synth', cat: 'Sampler', type: 'Built-in', sub: 'Built-in · SF2' },
        { name: 'Surge XT', cat: 'Synth', type: 'Free / Open Source', sub: 'Free · Hybrid Synth' },
        { name: 'Dexed', cat: 'Synth', type: 'Free / Open Source', sub: 'Free · FM Synth' },
        { name: 'OB-Xd', cat: 'Synth', type: 'Free / Open Source', sub: 'Free · Analog Synth' },
        { name: 'Odin 2', cat: 'Synth', type: 'Free / Open Source', sub: 'Free · Semi-Modular' },
        { name: 'sfizz', cat: 'Sampler', type: 'Free / Open Source', sub: 'Free · SFZ Player' },
        { name: 'Decent Sampler', cat: 'Sampler', type: 'Free / Open Source', sub: 'Free · Sampler' },
      ],
      afx: [
        { name: 'ACE EQ', cat: 'EQ & Filter', type: 'Built-in', sub: 'EQ & Filter' },
        { name: 'ACE High/Low Pass', cat: 'EQ & Filter', type: 'Built-in', sub: 'EQ & Filter' },
        { name: 'Auto Filter', cat: 'EQ & Filter', type: 'Built-in', sub: 'EQ & Filter' },
        { name: 'ACE Compressor', cat: 'Dynamics', type: 'Built-in', sub: 'Dynamics' },
        { name: 'ACE Expander', cat: 'Dynamics', type: 'Built-in', sub: 'Dynamics' },
        { name: 'Limiter', cat: 'Dynamics', type: 'Built-in', sub: 'Dynamics' },
        { name: 'ACE Reverb', cat: 'Time & Space', type: 'Built-in', sub: 'Time & Space' },
        { name: 'ACE Delay', cat: 'Time & Space', type: 'Built-in', sub: 'Time & Space' },
        { name: 'Chorus', cat: 'Modulation', type: 'Built-in', sub: 'Modulation' },
        { name: 'Phaser', cat: 'Modulation', type: 'Built-in', sub: 'Modulation' },
        { name: 'Saturator', cat: 'Drive & Tone', type: 'Built-in', sub: 'Drive & Tone' },
        { name: 'The Entrancer', cat: 'HypnoMix', type: 'Built-in', sub: 'HypnoMix' },
        { name: 'HypnoMix Turnaround', cat: 'HypnoMix', type: 'Built-in', sub: 'HypnoMix' },
        { name: 'HypnoMix Tempo Follower', cat: 'HypnoMix', type: 'Built-in', sub: 'HypnoMix' },
        { name: 'Utility', cat: 'Utility', type: 'Built-in', sub: 'Utility' },
        { name: 'ACE Inline Scope', cat: 'Utility', type: 'Built-in', sub: 'Utility' },
      ],
      mfx: ['Arpeggiator', 'Chord', 'Scale', 'Velocity', 'Note Length', 'Pitch', 'Humanize'],
      plug: ['LSP Compressor Stereo', 'LSP Graphic EQ x32', 'x42 Dynamic EQ', 'x42 dpl Digital Peak Limiter', 'Dragonfly Hall Reverb', 'Calf Vintage Delay', 'Stereo Chorus LX'],
      grooves: [
        { name: 'MPC 16-Swing 54%', cat: 'Swing', type: 'Groove', sub: '16th · 54%' },
        { name: 'MPC 16-Swing 58%', cat: 'Swing', type: 'Groove', sub: '16th · 58%' },
        { name: 'MPC 16-Swing 62%', cat: 'Swing', type: 'Groove', sub: '16th · 62%' },
        { name: 'Triplet Shuffle', cat: 'Triplet', type: 'Groove', sub: '8th Triplet' },
        { name: 'Laid-Back Pocket', cat: 'Human', type: 'Groove', sub: 'Behind Beat' },
        { name: 'Pushing Drive', cat: 'Human', type: 'Groove', sub: 'Ahead of Beat' },
        { name: 'Dilla Feel', cat: 'Human', type: 'Groove', sub: 'Unquantized Swing' },
      ],
      clips: [
        { name: 'Chorus Lift · 8 Bars', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 8 bars' },
        { name: 'Drum Fill · 1 Bar', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 1 bar' },
        { name: 'Riser · 2 Bars', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 2 bars' },
        { name: 'Stop-Time Hit', cat: 'Transitions', type: 'Audio Clip', sub: 'Audio · 1 beat' },
        { name: 'Neo-Soul Chords · Am9', cat: 'MIDI Progressions', type: 'MIDI Clip', sub: 'MIDI · 4 bars' },
        { name: 'Four-on-the-Floor Beat', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 2 bars' },
        { name: 'Boom-Bap Groove · 92 BPM', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 4 bars' },
        { name: 'Walking Bassline · C', cat: 'MIDI Patterns', type: 'MIDI Clip', sub: 'MIDI · 4 bars' },
      ],
      samples: [
        { name: 'kick_808_sub.wav', cat: 'Kicks', type: 'One-Shot', sub: 'Kick · 808' },
        { name: 'kick_round_A.wav', cat: 'Kicks', type: 'One-Shot', sub: 'Kick · Acoustic' },
        { name: 'snare_brush_02.wav', cat: 'Snares & Claps', type: 'One-Shot', sub: 'Snare · Brush' },
        { name: 'clap_room_03.wav', cat: 'Snares & Claps', type: 'One-Shot', sub: 'Clap · Room' },
        { name: 'hat_closed_tight.wav', cat: 'Hats & Cymbals', type: 'One-Shot', sub: 'Hi-Hat' },
        { name: 'shaker_16th_loop.wav', cat: 'Percussion', type: 'Loop', sub: 'Perc · Loop' },
        { name: 'riser_tape_4bar.wav', cat: 'FX & Textures', type: 'FX', sub: 'FX · 4 bars' },
        { name: 'room_tone_studioB.wav', cat: 'FX & Textures', type: 'Texture', sub: 'Ambience' },
        { name: 'vinyl_crackle.wav', cat: 'FX & Textures', type: 'Texture', sub: 'Lo-Fi Texture' },
        { name: 'sub_drop_clean.wav', cat: 'FX & Textures', type: 'FX', sub: 'Sub Drop' },
      ],
      hx: ['hx Align (vocal stacks)', 'hx Dehiss', 'hx Sidechain', 'hx Smooth', 'Scan session…', 'Vocal level check'],
      proj: ['Lead Vocal comp.wav', 'Harmony 1.wav', 'Harmony 2.wav', 'Drums (stem).wav', 'Bass DI.wav', 'Guitar L.wav', 'Keys.mid'],
      user: ['My Vocal Chain', 'Parallel Drum Bus', 'Tape Master'],
    },
  };

  /* mock engine warp store: mirrors region_get_warp / region_set_warp / region_clear_warp */
  const warpStore = new Map();
  function cloneAnchors(list) {
    return (list || []).map((a) => ({
      source_time: Number(a.source_time),
      timeline_time: Number(a.timeline_time),
    })).sort((a, b) => a.timeline_time - b.timeline_time);
  }
  HX.mockWarp = {
    reset() { warpStore.clear(); },
    region_get_warp(args) {
      const rid = args && (args.region_id || args.regionId);
      const anchors = cloneAnchors(warpStore.get(rid) || []);
      return {
        regionId: rid,
        warped: anchors.length > 0,
        anchors,
        playingSources: [],
        originalSources: [],
      };
    },
    region_set_warp(args) {
      const rid = args && (args.region_id || args.regionId);
      const anchors = cloneAnchors(args && args.anchors);
      if (anchors.length) warpStore.set(rid, anchors);
      else warpStore.delete(rid);
      return {
        regionId: rid,
        previousRegionId: rid,
        warped: anchors.length > 0,
        anchors,
      };
    },
    region_clear_warp(args) {
      const rid = args && (args.region_id || args.regionId);
      warpStore.delete(rid);
      return {
        regionId: rid,
        previousRegionId: rid,
        warped: false,
        anchors: [],
      };
    },
  };

  /* ── mock engine tempo/meter tools (matching tests/data/engine_tools_shape.json) ── */
  HX.makeMockTempoEngine = function (opts) {
    const o = opts || {};
    let tempos = (o.tempos || [{ time: 0, bbt: { bar: 1, beat: 1 }, bpm: o.bpm || 120, bpmEnd: o.bpm || 120, ramped: false }]).map((p) => Object.assign({}, p));
    let meters = (o.meters || [{ bar: 1, divisionsPerBar: 4, noteValue: 4 }]).map((m) => Object.assign({}, m));
    const calls = [];
    const VALID_NV = [1, 2, 4, 8, 16, 32];
    return {
      calls,
      get tempos() { return tempos; },
      get meters() { return meters; },
      call(name, args) {
        args = args || {};
        calls.push({ name, args: JSON.parse(JSON.stringify(args)) });
        if (name === 'tempo_get_map') {
          return Promise.resolve({ tempos: tempos.map((p) => Object.assign({}, p)), meters: meters.map((m) => Object.assign({}, m)) });
        }
        if (name === 'tempo_set_points') {
          const pts = Array.isArray(args.points) ? args.points : [];
          if (!pts.length) return Promise.reject(new Error('points must not be empty'));
          for (const p of pts) {
            if (typeof p.bpm !== 'number' || !isFinite(p.bpm) || p.bpm < 20 || p.bpm > 999) {
              return Promise.reject(new Error('bpm must be between 20 and 999'));
            }
          }
          const norm = (p) => ({
            time: typeof p.time === 'number' ? p.time : 0,
            bbt: { bar: p.bar || 1, beat: p.beat || 1 },
            bpm: Math.round(p.bpm * 100) / 100,
            bpmEnd: typeof p.bpm_end === 'number' ? Math.round(p.bpm_end * 100) / 100 : Math.round(p.bpm * 100) / 100,
            ramped: typeof p.bpm_end === 'number' && Math.abs(p.bpm_end - p.bpm) > 1e-6,
          });
          if (args.mode === 'replace-range' && typeof args.start_bar === 'number') {
            const sb = args.start_bar, eb = typeof args.end_bar === 'number' ? args.end_bar : sb;
            tempos = tempos.filter((t) => { const b = t.bbt ? t.bbt.bar : 1; return b < sb || b > eb; }).concat(pts.map(norm));
            tempos.sort((a, b) => (a.bbt.bar - b.bbt.bar) || (a.bbt.beat - b.bbt.beat));
          } else if (args.mode === 'replace-all') {
            tempos = pts.map(norm);
          } else {
            /* replace-range with no range (the engine's default mode): only the beats the points sit on change */
            const same = (t, p) => t.bbt && t.bbt.bar === (p.bar || 1) && t.bbt.beat === (p.beat || 1);
            const repl = pts.map((p) => { const old = tempos.find((t) => same(t, p)); const n = norm(p); if (old) n.time = old.time; return n; });
            tempos = tempos.filter((t) => !pts.some((p) => same(t, p))).concat(repl);
            tempos.sort((a, b) => (a.bbt.bar - b.bbt.bar) || (a.bbt.beat - b.bbt.beat));
          }
          return Promise.resolve({ ok: true, count: tempos.length });
        }
        if (name === 'tempo_set_meter') {
          const bar = args.bar;
          if (!Number.isInteger(bar) || bar < 1) return Promise.reject(new Error('bar must be >= 1'));
          if (args.remove) {
            meters = meters.filter((m) => m.bar !== bar);
            return Promise.resolve({ ok: true, removed: true });
          }
          const dpb = args.divisions_per_bar, nv = args.note_value;
          if (!Number.isInteger(dpb) || dpb < 1 || dpb > 32) return Promise.reject(new Error('divisions_per_bar must be 1..32'));
          if (!VALID_NV.includes(nv)) return Promise.reject(new Error('note_value must be 1, 2, 4, 8, 16 or 32'));
          meters = meters.filter((m) => m.bar !== bar).concat([{ bar, divisionsPerBar: dpb, noteValue: nv }]);
          meters.sort((a, b) => a.bar - b.bar);
          return Promise.resolve({ ok: true, bar, divisionsPerBar: dpb, noteValue: nv });
        }
        return Promise.reject(new Error('unknown tool: ' + name));
      },
    };
  };

  /* Mock engine tools for Record mode until neon/r20-eng-io-routing lands: the engine's argument and answer shapes */
  const MOCK_COLORS = ['#d9967a', '#d6a98c', '#c8b37c', '#93b39a', '#8eaab8', '#a9a0c4', '#c48f9f', '#8fb8a8'];
  let mockInputSeq = 0;
  HX.mockTools = {
    io_list_hardware(args) {
      if ((args && args.direction || 'input') !== 'input') return { direction: 'output', ports: [] };
      const ports = [];
      for (let i = 1; i <= 8; i++) ports.push({ port: 'system:capture_' + i, pretty_name: 'Input ' + i, channel: i - 1 });
      return { backend: 'Demo', direction: 'input', ports };
    },
    tracks_from_inputs(args) {
      const S = HX.S;
      const ports = (args && args.ports) || [];
      if (!ports.length) throw new Error('ports must be a non-empty array of port names');
      const tracks = [];
      ports.forEach((port) => {
        const name = 'Input ' + (+String(port).replace(/\D+/g, '') || tracks.length + 1);
        const n = S.session.tracks.length + 1;
        const id = 'rec_' + (++mockInputSeq);
        const t = makeTrack(id, n + ' · ' + name, 'audio', 'audio', MOCK_COLORS[(n - 1) % MOCK_COLORS.length], 0, 0, [], null);
        t.input = port;
        t.arm = true;
        S.session.tracks.push(t);
        tracks.push({ id: t.id, name: t.name, ports: [port] });
      });
      HX.emit && HX.emit('session');
      return { trackIds: tracks.map((t) => t.id), tracks };
    },
    track_set_monitoring(args) {
      const id = args && (args.track_id || args.id);
      const mode = (args && args.mode) || '';
      const t = HX.track && HX.track(id);
      if (!t) throw new Error('track_id is not a track or bus in this session');
      if (!['auto', 'input', 'disk'].includes(mode)) throw new Error('mode must be auto, input or disk');
      t.monitor = mode;
      HX.emit && HX.emit('param', { trackId: id, param: 'monitor' });
      return { trackId: id, name: t.name, monitoring: mode };
    },
  };

  /* ── mock scanned plug-in tools (plugin_list_available, plugin_scan_status, plugin_rescan, plugin_add, plugin_blocklist) ── */
  const MOCK_PLUGINS = [
    { pluginId: 'au:eq-1', uniqueId: 'au-eq-1', name: 'Channel EQ', format: 'AU', type: 'AU', category: 'EQ', maker: 'OpenDSP', isEffect: true, isInstrument: false, status: 'ok' },
    { pluginId: 'au:comp-1', uniqueId: 'au-comp-1', name: 'Opto Compressor', format: 'AU', type: 'AU', category: 'Dynamics', maker: 'OpenDSP', isEffect: true, isInstrument: false, status: 'ok' },
    { pluginId: 'au:rev-1', uniqueId: 'au-rev-1', name: 'Plate Reverb', format: 'AU', type: 'AU', category: 'Reverb', maker: 'OpenDSP', isEffect: true, isInstrument: false, status: 'ok' },
    { pluginId: 'au:bad-1', uniqueId: 'au-bad-1', name: 'Broken Tape', format: 'AU', type: 'AU', category: 'Utility', maker: 'LegacyAudio', isEffect: true, isInstrument: false, status: 'failed', reason: 'Crashed during scan' },
    { pluginId: 'vst3:eq-1', uniqueId: 'vst3-eq-1', name: 'Linear Phase EQ', format: 'VST3', type: 'VST3', category: 'EQ', maker: 'FreeFX', isEffect: true, isInstrument: false, status: 'ok' },
    { pluginId: 'vst3:del-1', uniqueId: 'vst3-del-1', name: 'BBD Delay', format: 'VST3', type: 'VST3', category: 'Delay', maker: 'FreeFX', isEffect: true, isInstrument: false, status: 'ok' },
    { pluginId: 'vst3:inst-1', uniqueId: 'vst3-inst-1', name: 'Poly Synth', format: 'VST3', type: 'VST3', category: 'Instrument', maker: 'FreeFX', isEffect: false, isInstrument: true, status: 'ok' },
    { pluginId: 'vst3:blk-1', uniqueId: 'vst3-blk-1', name: 'Unstable Limiter', format: 'VST3', type: 'VST3', category: 'Dynamics', maker: 'OldWare', isEffect: true, isInstrument: false, status: 'blocklisted', reason: 'Blocklisted: validation failed' },
    { pluginId: 'lv2:comp-1', uniqueId: 'lv2-comp-1', name: 'LSP Compressor Stereo', format: 'LV2', type: 'LV2', category: 'Dynamics', maker: 'LSP', isEffect: true, isInstrument: false, status: 'ok' },
    { pluginId: 'lv2:eq-1', uniqueId: 'lv2-eq-1', name: 'x42 Dynamic EQ', format: 'LV2', type: 'LV2', category: 'EQ', maker: 'x42', isEffect: true, isInstrument: false, status: 'ok' },
  ];
  HX.MOCK_PLUGINS = MOCK_PLUGINS;

  const mockScan = { scanning: false, scanned: MOCK_PLUGINS.length, total: MOCK_PLUGINS.length, current: '', timer: null };
  HX.mockPluginTools = {
    call(name, args) {
      args = args || {};
      if (name === 'plugin_list_available') {
        const q = (args.search || '').toLowerCase();
        const type = args.type ? String(args.type).toLowerCase() : '';
        const list = MOCK_PLUGINS.filter((p) => {
          if (type && (p.format || p.type || '').toLowerCase() !== type) return false;
          if (q && !(p.name.toLowerCase().includes(q) || (p.category || '').toLowerCase().includes(q) || (p.format || '').toLowerCase().includes(q))) return false;
          return true;
        }).map((p) => Object.assign({}, p));
        return Promise.resolve({ plugins: list });
      }
      if (name === 'plugin_blocklist') {
        const entries = MOCK_PLUGINS.filter((p) => p.status === 'failed' || p.status === 'blocklisted').map((p) => ({
          pluginId: p.pluginId, name: p.name, format: p.format, category: p.category, status: p.status, reason: p.reason || 'Blocklisted',
        }));
        return Promise.resolve({ entries });
      }
      if (name === 'plugin_scan_status') {
        return Promise.resolve({
          scanning: mockScan.scanning,
          scanned: mockScan.scanned,
          total: mockScan.total,
          current: mockScan.current,
          failed: MOCK_PLUGINS.filter((p) => p.status === 'failed').length,
          blocklisted: MOCK_PLUGINS.filter((p) => p.status === 'blocklisted').length,
        });
      }
      if (name === 'plugin_rescan') {
        clearInterval(mockScan.timer);
        mockScan.scanning = true;
        mockScan.scanned = 0;
        mockScan.total = MOCK_PLUGINS.length;
        mockScan.current = MOCK_PLUGINS[0] ? MOCK_PLUGINS[0].name : '';
        mockScan.timer = setInterval(() => {
          mockScan.scanned = Math.min(mockScan.total, mockScan.scanned + 2);
          mockScan.current = MOCK_PLUGINS[Math.min(mockScan.scanned, MOCK_PLUGINS.length - 1)].name;
          if (mockScan.scanned >= mockScan.total) {
            mockScan.scanning = false;
            mockScan.current = '';
            clearInterval(mockScan.timer);
            mockScan.timer = null;
          }
        }, 60);
        return Promise.resolve({ started: true, scanning: true, total: mockScan.total });
      }
      if (name === 'plugin_add') {
        const t = HX.track && HX.track(args.id);
        const p = MOCK_PLUGINS.find((x) => x.pluginId === args.pluginId || x.uniqueId === args.uniqueId);
        if (!t) return Promise.reject(new Error('Unknown track: ' + args.id));
        if (p && (p.status === 'failed' || p.status === 'blocklisted')) return Promise.reject(new Error(p.reason || 'Plug-in cannot be loaded'));
        const nm = p ? p.name : (args.name || args.pluginId || 'Plug-in');
        const kind = /EQ/i.test(nm) ? 'eq' : /Comp/i.test(nm) ? 'comp' : /Reverb/i.test(nm) ? 'reverb' : /Delay/i.test(nm) ? 'delay' : 'hx';
        const d = { id: 'd' + Date.now(), name: nm, kind, on: args.enabled !== false, params: [{ n: 'Amount', v: 50, min: 0, max: 100, unit: '%' }, { n: 'Mix', v: 100, min: 0, max: 100, unit: '%' }] };
        if (typeof args.position === 'number' && args.position >= 0 && args.position <= t.devices.length) t.devices.splice(args.position, 0, d);
        else t.devices.push(d);
        return Promise.resolve({ ok: true, pluginIndex: t.devices.indexOf(d), name: d.name });
      }
      return Promise.reject(new Error('Unknown mock plugin tool: ' + name));
    },
  };

  /* ── mock device & editor tools (plugin_get_description, plugin_set_parameter_by_index_value, plugin_editor_state/open/close) ── */
  const editorState = new Map();
  function devKey(id, ix) { return id + ':' + ix; }
  function findDev(id, ix) {
    const t = HX.track && HX.track(id);
    if (!t || !t.devices || !t.devices[ix]) return null;
    return t.devices[ix];
  }
  HX.mockDeviceTools = {
    call(name, args) {
      args = args || {};
      const tid = args.track !== undefined ? args.track : args.id;
      const pix = args.plugin !== undefined ? args.plugin : args.pluginIndex;
      const d = findDev(tid, pix);
      if (!d) return Promise.reject(new Error('Unknown device: ' + tid + '[' + pix + ']'));
      if (name === 'plugin_get_description') {
        return Promise.resolve({
          plugin: { name: d.name, maker: d.maker || 'HypnoMix' },
          parameters: (d.params || []).map((p, i) => ({
            index: p.realIndex != null ? p.realIndex : i,
            label: p.n,
            currentValue: p.v,
            lower: p.min,
            upper: p.max,
            isControl: true,
            isInput: true,
            isOutput: false,
            isHidden: false,
            flags: (p.log ? 4 : 0) | (p.toggle ? 64 : 0),
          })),
        });
      }
      if (name === 'plugin_set_parameter_by_index_value') {
        const p = (d.params || []).find((q, i) => (q.realIndex != null ? q.realIndex : i) === args.parameterIndex);
        if (!p) return Promise.reject(new Error('Unknown parameter: ' + args.parameterIndex));
        p.v = args.value;
        return Promise.resolve({ ok: true, value: p.v });
      }
      const k = devKey(tid, pix);
      const hasEditor = d.hasEditor !== undefined ? !!d.hasEditor : d.kind !== 'hx';
      if (name === 'plugin_editor_state') {
        return Promise.resolve({ hasEditor, open: !!(hasEditor && editorState.get(k)) });
      }
      if (name === 'plugin_editor_open') {
        if (!hasEditor) return Promise.reject(new Error(d.name + ' has no editor window'));
        editorState.set(k, true);
        return Promise.resolve({ hasEditor: true, open: true });
      }
      if (name === 'plugin_editor_close') {
        editorState.set(k, false);
        return Promise.resolve({ hasEditor, open: false });
      }
      return Promise.reject(new Error('Unknown mock device tool: ' + name));
    },
  };

  /* ── mock region effects (region_fx_* tools, used until the engine side is accepted) ── */
  /* region-effect stand-ins with parameters (offline Clip effects picker); HX.MOCK_PLUGINS is the scanned list */
  HX.MOCK_FX_PLUGINS = [
    { pluginId: 'lv2:urn:ardour:a-eq', name: 'ACE EQ', type: 'LV2', typeLabel: 'LV2', creator: 'HypnoMix', isEffect: true, isInstrument: false, needsMidiInput: false,
      params: [P('Low', 0, -15, 15, 'dB'), P('Mid', 0, -15, 15, 'dB'), P('High', 0, -15, 15, 'dB'), P('Out', 0, -12, 12, 'dB')] },
    { pluginId: 'lv2:urn:ardour:a-comp', name: 'ACE Compressor', type: 'LV2', typeLabel: 'LV2', creator: 'HypnoMix', isEffect: true, isInstrument: false, needsMidiInput: false,
      params: [P('Thresh', -18, -48, 0, 'dB'), P('Ratio', 3, 1, 20, ':1'), P('Attack', 10, 0.1, 100, 'ms'), P('Release', 80, 10, 500, 'ms')] },
    { pluginId: 'lv2:urn:ardour:a-reverb', name: 'ACE Reverb', type: 'LV2', typeLabel: 'LV2', creator: 'HypnoMix', isEffect: true, isInstrument: false, needsMidiInput: false,
      params: [P('Room', 50, 0, 100, '%'), P('Decay', 1.8, 0.2, 8, 's'), P('Wet', 25, 0, 100, '%')] },
    { pluginId: 'lv2:urn:ardour:a-delay', name: 'ACE Delay', type: 'LV2', typeLabel: 'LV2', creator: 'HypnoMix', isEffect: true, isInstrument: false, needsMidiInput: false,
      params: [P('Time', 250, 10, 1000, 'ms'), P('Feedback', 30, 0, 95, '%'), P('Mix', 20, 0, 100, '%')] },
    { pluginId: 'lv2:urn:hypnomix:saturator', name: 'HypnoMix Saturator', type: 'LV2', typeLabel: 'LV2', creator: 'HypnoMix', isEffect: true, isInstrument: false, needsMidiInput: false,
      params: [P('Drive', 3, 0, 24, 'dB'), P('Warmth', 35, 0, 100, '%'), P('Mix', 50, 0, 100, '%')] },
    { pluginId: 'lv2:urn:hypnomix:distortion', name: 'HypnoMix Distortion', type: 'LV2', typeLabel: 'LV2', creator: 'HypnoMix', isEffect: true, isInstrument: false, needsMidiInput: false,
      params: [P('Drive', 6, 0, 36, 'dB'), P('Tone', 4200, 400, 14000, 'Hz', { log: true }), P('Crunch', 30, 0, 100, '%'), P('Mix', 45, 0, 100, '%')] },
    { pluginId: 'lv2:urn:hypnomix:chorus', name: 'HypnoMix Chorus', type: 'LV2', typeLabel: 'LV2', creator: 'HypnoMix', isEffect: true, isInstrument: false, needsMidiInput: false,
      params: [P('Rate', 0.8, 0.1, 8, 'Hz'), P('Depth', 40, 0, 100, '%'), P('Mix', 35, 0, 100, '%')] },
  ];

  let rfxSeq = 0;
  function findClipObj(regionId) {
    const f = HX.findClip && HX.findClip(regionId);
    return f ? f.clip : null;
  }

  HX.mockRegionFx = {
    list(regionId) {
      const c = findClipObj(regionId);
      if (!c) return { regionId, effects: [] };
      c.fx = c.fx || [];
      return { regionId, effects: c.fx.map((e, i) => Object.assign({}, e, { index: i })) };
    },
    add(regionId, plugin) {
      const c = findClipObj(regionId);
      if (!c) return null;
      c.fx = c.fx || [];
      const tpl = HX.MOCK_FX_PLUGINS.find((p) => p.pluginId === (plugin.pluginId || plugin.uniqueId) || p.name === plugin.name);
      const params = (tpl ? tpl.params : [P('Mix', 50, 0, 100, '%')]).map((p) => Object.assign({}, p));
      const fx = { id: 'rfx' + (++rfxSeq), pluginId: plugin.pluginId || plugin.uniqueId || plugin.name, name: plugin.name, on: true, params };
      c.fx.push(fx);
      return fx;
    },
    remove(regionId, fxId) {
      const c = findClipObj(regionId);
      if (!c || !c.fx) return false;
      const idx = c.fx.findIndex((e) => e.id === fxId);
      if (idx < 0) return false;
      c.fx.splice(idx, 1);
      return true;
    },
    setEnabled(regionId, fxId, enabled) {
      const c = findClipObj(regionId);
      const fx = c && c.fx && c.fx.find((e) => e.id === fxId);
      if (!fx) return false;
      fx.on = !!enabled;
      return true;
    },
    setParam(regionId, fxId, paramIndex, value) {
      const c = findClipObj(regionId);
      const fx = c && c.fx && c.fx.find((e) => e.id === fxId);
      if (!fx || !fx.params || !fx.params[paramIndex]) return false;
      const p = fx.params[paramIndex];
      p.v = Math.max(p.min, Math.min(p.max, Number(value)));
      return true;
    },
  };

  HX.regionFx = {
    isLive() {
      return !!(HX.mcp && HX.mcp.connected && HX.mcp.tools.includes('region_fx_list'));
    },
    /* connected to an engine without the tools: the section is hidden (no pretend effects on real clips) */
    hidden() {
      return !!(HX.mcp && HX.mcp.connected) && !this.isLive();
    },
    async list(c) {
      if (this.isLive() && c.real) {
        const res = await HX.mcp.call('region_fx_list', { region_id: c.id }, { quiet: true });
        const raw = (res && res.fx) || [];
        const items = await Promise.all(raw.map(async (item) => {
          let params = [];
          try {
            const d = await HX.mcp.call('region_fx_get_description', { region_id: c.id, index: item.index }, { quiet: true });
            params = ((d && d.parameters) || [])
              .filter((p) => p.isControl && p.isInput && !p.isHidden)
              .map((p) => ({
                n: p.label, v: p.currentValue, min: p.lower, max: p.upper, unit: '',
                control: p.controlId != null ? p.controlId : p.index,
              }));
          } catch (e) {}
          return {
            id: 'rfx-' + item.index,
            index: item.index,
            pluginId: item.plugin_id,
            name: item.name,
            on: item.enabled !== false,
            params,
          };
        }));
        c.fx = items;
        c.fxCount = items.length;
        return c.fx;
      }
      const list = HX.mockRegionFx.list(c.id).effects;
      c.fxCount = list.length;
      return list;
    },
    async add(t, c, plugin) {
      if (HX.commit && HX.opHandlers && HX.opHandlers.regionFxAdd) {
        const pid = plugin.pluginId || plugin.uniqueId || plugin.name;
        return HX.commit('Add ' + plugin.name + ' to ' + c.name, [{
          trackId: t ? t.id : '', param: 'regionFxAdd', key: c.id,
          before: null, after: { pluginId: pid, name: plugin.name, plugin },
        }]);
      }
      if (this.isLive() && c.real) {
        await HX.mcp.call('region_fx_add', { region_id: c.id, plugin_id: plugin.pluginId || plugin.uniqueId });
        await this.list(c);
      } else {
        HX.mockRegionFx.add(c.id, plugin);
        c.fxCount = (c.fx && c.fx.length) || 0;
        HX.log('mock', 'region_fx_add ' + JSON.stringify({ region_id: c.id, plugin: plugin.name }));
      }
      HX.emit('select');
      HX.emit('session');
    },
    async remove(t, c, fx) {
      if (HX.commit && HX.opHandlers && HX.opHandlers.regionFxRemove) {
        const idx = typeof fx.index === 'number' ? fx.index : ((c.fx || []).findIndex((e) => e.id === fx.id));
        const snapFx = Object.assign({}, fx, { params: (fx.params || []).map((p) => Object.assign({}, p)) });
        return HX.commit('Remove ' + fx.name + ' from ' + c.name, [{
          trackId: t ? t.id : '', param: 'regionFxRemove', key: c.id,
          before: { index: Math.max(0, idx), fx: snapFx }, after: null,
        }]);
      }
      if (this.isLive() && c.real) {
        await HX.mcp.call('region_fx_remove', { region_id: c.id, index: fx.index });
        await this.list(c);
      } else {
        HX.mockRegionFx.remove(c.id, fx.id);
        c.fxCount = (c.fx && c.fx.length) || 0;
        HX.log('mock', 'region_fx_remove ' + JSON.stringify({ region_id: c.id, index: fx.index }));
      }
      HX.emit('select');
      HX.emit('session');
    },
    async setEnabled(t, c, fx, on) {
      if (HX.commit && HX.opHandlers && HX.opHandlers.regionFxEnabled) {
        const idx = typeof fx.index === 'number' ? fx.index : ((c.fx || []).findIndex((e) => e.id === fx.id));
        return HX.commit((on ? 'Enable ' : 'Bypass ') + fx.name + ' on ' + c.name, [{
          trackId: t ? t.id : '', param: 'regionFxEnabled', key: c.id,
          fxIndex: Math.max(0, idx), fxId: fx.id,
          before: !!fx.on, after: !!on,
        }]);
      }
      if (this.isLive() && c.real) {
        await HX.mcp.call('region_fx_set_enabled', { region_id: c.id, index: fx.index, enabled: !!on });
        await this.list(c);
      } else {
        HX.mockRegionFx.setEnabled(c.id, fx.id, on);
        HX.log('mock', 'region_fx_set_enabled ' + JSON.stringify({ region_id: c.id, index: fx.index, enabled: !!on }));
      }
      HX.emit('select');
    },
    async setParam(t, c, fx, pIdx, val) {
      const p = fx.params && fx.params[pIdx];
      const control = p && p.control != null ? p.control : pIdx;
      if (HX.commit && HX.opHandlers && HX.opHandlers.regionFxParam) {
        const idx = typeof fx.index === 'number' ? fx.index : ((c.fx || []).findIndex((e) => e.id === fx.id));
        const before = p ? p.v : val;
        return HX.commit(c.name + ' · ' + fx.name + ' ' + (p ? p.n : pIdx), [{
          trackId: t ? t.id : '', param: 'regionFxParam', key: c.id,
          fxIndex: Math.max(0, idx), fxId: fx.id, pIdx, control,
          before, after: val,
        }]);
      }
      if (this.isLive() && c.real) {
        await HX.mcp.call('region_fx_set_parameter', { region_id: c.id, index: fx.index, control, value: val });
        if (p) p.v = val;
      } else {
        HX.mockRegionFx.setParam(c.id, fx.id, pIdx, val);
        HX.log('mock', 'region_fx_set_parameter ' + JSON.stringify({ region_id: c.id, index: fx.index, control: pIdx, value: val }));
      }
      HX.emit('select');
    },
  };

  /* ── mock plug-in health tools (plugin_scan_status, plugin_blocklist, plugin_rescan) ── */
  const mockHealth = {
    scanning: false,
    currentPlugin: '',
    failed: [
      { format: 'vst3', path: '/Library/Audio/Plug-Ins/VST3/BrokenDemo.vst3', status: 'blacklisted', reason: 'Cannot load VST3 module' },
    ],
    bypassed: [
      { id: 'vst3:watchdog-1', name: 'Heavy Reverb', elapsedMs: 620, reason: 'Process call stalled past watchdog limit' },
    ],
    blocklist: [
      { id: 'au:bad-crash', reason: 'Crashed engine during previous load' },
    ],
    rescanCalls: 0,
  };
  HX.MOCK_PLUGIN_HEALTH = mockHealth;
  HX.mockPluginHealthTools = {
    call(name, args) {
      args = args || {};
      if (name === 'plugin_scan_status') {
        return Promise.resolve({
          scanning: mockHealth.scanning,
          currentPlugin: mockHealth.currentPlugin,
          failed: mockHealth.failed.map((x) => Object.assign({}, x)),
          bypassed: mockHealth.bypassed.map((x) => Object.assign({}, x)),
        });
      }
      if (name === 'plugin_blocklist') {
        if (args.action === 'remove') {
          if (!args.id) return Promise.reject(new Error('Missing id for plugin_blocklist remove'));
          const before = mockHealth.blocklist.length;
          mockHealth.blocklist = mockHealth.blocklist.filter((x) => x.id !== args.id);
          return Promise.resolve({ ok: true, action: 'remove', id: args.id, removed: mockHealth.blocklist.length < before, count: mockHealth.blocklist.length, entries: mockHealth.blocklist.map((x) => Object.assign({}, x)) });
        }
        if (args.action === 'clear_bypassed') {
          const before = mockHealth.bypassed.length;
          if (args.id) mockHealth.bypassed = mockHealth.bypassed.filter((x) => x.id !== args.id);
          else mockHealth.bypassed = [];
          return Promise.resolve({ ok: true, action: 'clear_bypassed', id: args.id || '', cleared: before - mockHealth.bypassed.length });
        }
        return Promise.resolve({ ok: true, action: 'list', count: mockHealth.blocklist.length, entries: mockHealth.blocklist.map((x) => Object.assign({}, x)) });
      }
      if (name === 'plugin_rescan') {
        mockHealth.rescanCalls++;
        mockHealth.lastRescanArgs = Object.assign({}, args);
        if (args.force) {
          if (Array.isArray(args.formats) && args.formats.length) {
            const fmts = new Set(args.formats.map((f) => String(f).toLowerCase()));
            mockHealth.failed = mockHealth.failed.filter((x) => !fmts.has(String(x.format || '').toLowerCase()));
          } else {
            mockHealth.failed = [];
          }
        }
        return Promise.resolve({ ok: true, started: true, scanning: false });
      }
      return Promise.reject(new Error('Unknown mock plugin health tool: ' + name));
    },
  };

  /* ── mock sync tools (Ableton Link + MIDI Clock for Demo mode) ── */
  const mockSync = {
    enabled: false,
    startStopSync: false,
    peers: 2,
    tempo: 92,
    beat: 0,
    phase: 0,
    midiClockSend: false,
    midiClockOutputPort: '',
    syncSource: 'internal',
    syncInputPort: '',
    ports: {
      inputs: [
        { id: 'midi:in:1', name: 'USB MIDI In 1' },
        { id: 'midi:in:2', name: 'IAC Driver Bus 1' },
      ],
      outputs: [
        { id: 'midi:out:1', name: 'USB MIDI Out 1' },
        { id: 'midi:out:2', name: 'IAC Driver Bus 1' },
      ],
    },
  };
  HX.MOCK_SYNC = mockSync;
  HX.mockSyncTools = {
    call(name, args) {
      args = args || {};
      const linkState = () => ({
        enabled: mockSync.enabled,
        startStopSync: mockSync.startStopSync,
        peers: mockSync.enabled ? mockSync.peers : 0,
        tempo: (HX.S && HX.S.session && HX.S.session.tempo) || mockSync.tempo,
        beat: mockSync.beat,
        phase: mockSync.phase,
      });
      if (name === 'link_get_state') return Promise.resolve(linkState());
      if (name === 'link_set_enabled') {
        mockSync.enabled = !!args.enabled;
        return Promise.resolve(linkState());
      }
      if (name === 'link_set_start_stop_sync') {
        mockSync.startStopSync = !!args.enabled;
        return Promise.resolve(linkState());
      }
      if (name === 'link_set_tempo') {
        const bpm = Number(args.bpm);
        if (!isFinite(bpm) || bpm < 20 || bpm > 999) return Promise.reject(new Error('Invalid Link BPM'));
        mockSync.tempo = Math.round(bpm * 100) / 100;
        return Promise.resolve(Object.assign(linkState(), { tempo: mockSync.tempo }));
      }
      if (name === 'midi_clock_send') {
        mockSync.midiClockSend = !!args.enabled;
        if (args.port !== undefined) mockSync.midiClockOutputPort = String(args.port || '');
        return Promise.resolve({ ok: true, enabled: mockSync.midiClockSend, port: mockSync.midiClockOutputPort });
      }
      if (name === 'transport_set_sync_source') {
        const src = String(args.source || 'internal');
        if (!['internal', 'midi_clock', 'link'].includes(src)) {
          return Promise.reject(new Error('Invalid sync source: ' + src));
        }
        mockSync.syncSource = src;
        if (args.port !== undefined) mockSync.syncInputPort = String(args.port || '');
        return Promise.resolve({ ok: true, source: mockSync.syncSource, port: mockSync.syncInputPort });
      }
      if (name === 'midi_list_ports') {
        return Promise.resolve({
          inputs: mockSync.ports.inputs.map((p) => Object.assign({}, p)),
          outputs: mockSync.ports.outputs.map((p) => Object.assign({}, p)),
        });
      }
      return Promise.reject(new Error('Unknown mock sync tool: ' + name));
    },
  };
})();
