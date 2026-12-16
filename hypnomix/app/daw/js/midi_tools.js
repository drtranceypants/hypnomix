/* HypnoMix Studio · Piano Roll Scales, Transformations and Generators (r22-app-midi-tools).
   Pure note-math helpers + scale tables used by pianoroll.js and tested directly in Node. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});

  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const MIN_PITCH = 0;
  const MAX_PITCH = 127;
  const MIN_LEN = 1 / 64;

  const SCALES = {
    major:             { label: 'Major (Ionian)',       intervals: [0, 2, 4, 5, 7, 9, 11] },
    minor:             { label: 'Minor (Aeolian)',      intervals: [0, 2, 3, 5, 7, 8, 10] },
    dorian:            { label: 'Dorian',               intervals: [0, 2, 3, 5, 7, 9, 10] },
    phrygian:          { label: 'Phrygian',             intervals: [0, 1, 3, 5, 7, 8, 10] },
    lydian:            { label: 'Lydian',               intervals: [0, 2, 4, 6, 7, 9, 11] },
    mixolydian:        { label: 'Mixolydian',           intervals: [0, 2, 4, 5, 7, 9, 10] },
    locrian:           { label: 'Locrian',              intervals: [0, 1, 3, 5, 6, 8, 10] },
    minor_pentatonic:  { label: 'Minor Pentatonic',     intervals: [0, 3, 5, 7, 10] },
    major_pentatonic:  { label: 'Major Pentatonic',     intervals: [0, 2, 4, 7, 9] },
    blues:             { label: 'Minor Blues',          intervals: [0, 3, 5, 6, 7, 10] },
    major_blues:       { label: 'Major Blues',          intervals: [0, 2, 3, 4, 7, 9] },
    harmonic_minor:    { label: 'Harmonic Minor',       intervals: [0, 2, 3, 5, 7, 8, 11] },
    harmonic_major:    { label: 'Harmonic Major',       intervals: [0, 2, 4, 5, 7, 8, 11] },
    melodic_minor:     { label: 'Melodic Minor',        intervals: [0, 2, 3, 5, 7, 9, 11] },
    whole_tone:        { label: 'Whole Tone',           intervals: [0, 2, 4, 6, 8, 10] },
    half_whole_dim:    { label: 'Half-Whole Dim.',      intervals: [0, 1, 3, 4, 6, 7, 9, 10] },
    whole_half_dim:    { label: 'Whole-Half Dim.',      intervals: [0, 2, 3, 5, 6, 8, 9, 11] },
    dorian_sharp_4:    { label: 'Dorian #4',            intervals: [0, 2, 3, 6, 7, 9, 10] },
    phrygian_dominant: { label: 'Phrygian Dominant',    intervals: [0, 1, 4, 5, 7, 8, 10] },
    lydian_augmented:  { label: 'Lydian Augmented',     intervals: [0, 2, 4, 6, 8, 9, 11] },
    lydian_dominant:   { label: 'Lydian Dominant',      intervals: [0, 2, 4, 6, 7, 9, 10] },
    super_locrian:     { label: 'Super Locrian (Alt)',  intervals: [0, 1, 3, 4, 6, 8, 10] },
    spanish_8_tone:    { label: 'Spanish 8-Tone',       intervals: [0, 1, 3, 4, 5, 6, 8, 10] },
    bhairav:           { label: 'Bhairav',              intervals: [0, 1, 4, 5, 7, 8, 11] },
    hungarian_minor:   { label: 'Hungarian Minor',      intervals: [0, 2, 3, 6, 7, 8, 11] },
    hirajoshi:         { label: 'Hirajoshi',            intervals: [0, 2, 3, 7, 8] },
    in_sen:            { label: 'In Sen',               intervals: [0, 1, 5, 7, 10] },
    iwato:             { label: 'Iwato',                intervals: [0, 1, 5, 6, 10] },
    kumoi:             { label: 'Kumoi',                intervals: [0, 2, 3, 7, 9] },
    pelog:             { label: 'Pelog',                intervals: [0, 1, 3, 7, 8] },
    spanish:           { label: 'Spanish',              intervals: [0, 1, 3, 4, 5, 7, 8, 10] },
    gypsy:             { label: 'Gypsy',                intervals: [0, 2, 3, 6, 7, 8, 10] },
    arabic:            { label: 'Arabic',               intervals: [0, 2, 4, 5, 6, 8, 10] },
    flamenco:          { label: 'Flamenco',             intervals: [0, 1, 4, 5, 7, 8, 10] },
    prometheus:        { label: 'Prometheus',           intervals: [0, 2, 4, 6, 9, 10] },
    chromatic:         { label: 'Chromatic',            intervals: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11] },
  };

  /* ── Live 12 Tuning Systems (.scl / .ascl Scala parser + built-in tunings) ── */
  function parseScalaScl(text, fallbackName) {
    const raw = String(text || '');
    const lines = raw.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
    const meta = { referenceMidi: 69, referenceHz: 440, noteNames: null, source: '', link: '' };
    const dataLines = [];
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (!line) continue;
      if (line.charAt(0) === '!') {
        /* Ableton Live 12 .ascl metadata tags: !@ABL KEY VALUE */
        const mAbl = line.match(/^!@ABL\s+([A-Z0-9_]+)\s+(.*)$/i);
        if (mAbl) {
          const k = mAbl[1].toUpperCase();
          const v = mAbl[2].trim();
          if (k === 'REFERENCE_PITCH') {
            const parts = v.split(/\s+/);
            const hz = parseFloat(parts[parts.length - 1]);
            const midi = parseInt(parts[0], 10);
            if (isFinite(hz) && hz > 10 && hz < 20000) meta.referenceHz = hz;
            if (isFinite(midi) && midi >= 0 && midi <= 127) meta.referenceMidi = midi;
          } else if (k === 'NOTE_NAMES') {
            meta.noteNames = v.split(/\s+/).map((s) => s.replace(/^"+|"+$/g, '')).filter(Boolean);
          } else if (k === 'SOURCE') {
            meta.source = v;
          } else if (k === 'LINK') {
            meta.link = v;
          }
        }
        continue;
      }
      dataLines.push(line);
    }
    if (dataLines.length < 2) return null;
    const description = dataLines[0];
    const count = parseInt(dataLines[1], 10);
    if (!isFinite(count) || count < 1 || count > 128) return null;
    const cents = [0];
    for (let i = 0; i < count && (2 + i) < dataLines.length; i++) {
      const tok = dataLines[2 + i].split(/\s+/)[0];
      if (!tok) continue;
      let val = NaN;
      if (tok.indexOf('.') >= 0) {
        val = parseFloat(tok);
      } else if (tok.indexOf('/') >= 0) {
        const ab = tok.split('/');
        const num = parseFloat(ab[0]);
        const den = parseFloat(ab[1]);
        if (isFinite(num) && isFinite(den) && num > 0 && den > 0) {
          val = 1200 * Math.log2(num / den);
        }
      } else {
        const iv = parseFloat(tok);
        if (isFinite(iv) && iv > 0) val = 1200 * Math.log2(iv);
      }
      if (isFinite(val)) cents.push(Number(val.toFixed(4)));
    }
    if (cents.length < 2) return null;
    const periodCents = cents[cents.length - 1] > 0 ? cents[cents.length - 1] : 1200;
    const degrees = cents.slice(0, cents.length - 1);
    return {
      id: 'custom_' + String(fallbackName || description || 'scala').toLowerCase().replace(/[^a-z0-9]+/g, '_').slice(0, 32),
      label: fallbackName || description || 'Custom Scala',
      description,
      count: degrees.length,
      cents: degrees,
      periodCents,
      referenceMidi: meta.referenceMidi,
      referenceHz: meta.referenceHz,
      noteNames: meta.noteNames,
      source: meta.source,
      link: meta.link,
      raw,
    };
  }

  function makeEqualTuning(id, label, steps, periodCents) {
    const p = periodCents || 1200;
    const cents = [];
    for (let i = 0; i < steps; i++) cents.push(Number(((i * p) / steps).toFixed(4)));
    return { id, label, description: label, count: steps, cents, periodCents: p, referenceMidi: 60, referenceHz: 261.6256 };
  }

  const TUNING_SYSTEMS = {
    '12tet':        Object.assign(makeEqualTuning('12tet', '12-TET (Equal)', 12, 1200), { referenceMidi: 69, referenceHz: 440 }),
    just:           parseScalaScl('Just Intonation (5-Limit)\n12\n16/15\n9/8\n6/5\n5/4\n4/3\n45/32\n3/2\n8/5\n5/3\n9/5\n15/8\n2/1', 'Just Intonation'),
    pythagorean:    parseScalaScl('Pythagorean\n12\n256/243\n9/8\n32/27\n81/64\n4/3\n729/512\n3/2\n128/81\n27/16\n16/9\n243/128\n2/1', 'Pythagorean'),
    '19tet':        makeEqualTuning('19tet', '19-TET', 19, 1200),
    '24tet':        makeEqualTuning('24tet', '24-TET Quarter-Tone', 24, 1200),
    bohlen_pierce:  makeEqualTuning('bohlen_pierce', 'Bohlen-Pierce (13-step 3/1)', 13, 1200 * Math.log2(3)),
    pelog:          parseScalaScl('Pelog (7-Tone Gamelan)\n7\n120.0\n270.0\n535.0\n670.0\n810.0\n965.0\n1200.0', 'Pelog'),
    slendro:        parseScalaScl('Slendro (5-Tone Gamelan)\n5\n240.0\n480.0\n720.0\n960.0\n1200.0', 'Slendro'),
    carlos_alpha:   makeEqualTuning('carlos_alpha', 'Wendy Carlos Alpha (78¢)', 9, 702.0),
  };
  Object.keys(TUNING_SYSTEMS).forEach((k) => { if (TUNING_SYSTEMS[k]) TUNING_SYSTEMS[k].id = k; });

  const CUSTOM_TUNINGS_KEY = 'hx_custom_tunings_v1';
  function loadStoredCustomTunings() {
    try {
      if (typeof localStorage === 'undefined') return;
      const raw = localStorage.getItem(CUSTOM_TUNINGS_KEY);
      if (!raw) return;
      const arr = JSON.parse(raw);
      if (Array.isArray(arr)) {
        arr.forEach((item) => {
          if (item && item.raw) {
            const parsed = parseScalaScl(item.raw, item.label);
            if (parsed) {
              parsed.id = item.id || parsed.id;
              TUNING_SYSTEMS[parsed.id] = parsed;
            }
          }
        });
      }
    } catch (_) {}
  }
  loadStoredCustomTunings();

  function registerCustomTuning(text, name) {
    const parsed = parseScalaScl(text, name);
    if (!parsed) return null;
    TUNING_SYSTEMS[parsed.id] = parsed;
    try {
      if (typeof localStorage !== 'undefined') {
        const list = [];
        Object.keys(TUNING_SYSTEMS).forEach((k) => {
          if (k.indexOf('custom_') === 0 && TUNING_SYSTEMS[k] && TUNING_SYSTEMS[k].raw) {
            list.push({ id: k, label: TUNING_SYSTEMS[k].label, raw: TUNING_SYSTEMS[k].raw });
          }
        });
        localStorage.setItem(CUSTOM_TUNINGS_KEY, JSON.stringify(list.slice(-16)));
      }
    } catch (_) {}
    return parsed;
  }

  function getTuning(tuningOrId) {
    if (tuningOrId && typeof tuningOrId === 'object' && Array.isArray(tuningOrId.cents)) return tuningOrId;
    return TUNING_SYSTEMS[tuningOrId] || TUNING_SYSTEMS['12tet'];
  }

  function midiNoteToFreq(midiNote, tuningOrId) {
    const t = getTuning(tuningOrId);
    const n = Number(midiNote);
    if (!isFinite(n)) return 440;
    if (!t || t.id === '12tet') return 440 * Math.pow(2, (n - 69) / 12);
    const refMidi = typeof t.referenceMidi === 'number' ? t.referenceMidi : 60;
    const refHz = typeof t.referenceHz === 'number' && t.referenceHz > 0 ? t.referenceHz : 261.6256;
    const steps = Math.max(1, t.count || t.cents.length);
    const diff = Math.round(n) - refMidi;
    const oct = Math.floor(diff / steps);
    const deg = ((diff % steps) + steps) % steps;
    const totalCents = oct * (t.periodCents || 1200) + (t.cents[deg] || 0);
    return refHz * Math.pow(2, totalCents / 1200);
  }

  function microtonalPitchLabel(midiNote, tuningOrId) {
    const p = clamp(Math.round(midiNote), MIN_PITCH, MAX_PITCH);
    const t = getTuning(tuningOrId);
    if (!t || t.id === '12tet') {
      return NOTE_NAMES[p % 12] + (Math.floor(p / 12) - 1);
    }
    const refMidi = typeof t.referenceMidi === 'number' ? t.referenceMidi : 60;
    const steps = Math.max(1, t.count || t.cents.length);
    const diff = p - refMidi;
    const oct = Math.floor(diff / steps) + Math.floor(refMidi / 12) - 1;
    const deg = ((diff % steps) + steps) % steps;
    if (Array.isArray(t.noteNames) && t.noteNames[deg]) {
      return t.noteNames[deg] + oct;
    }
    if (steps === 12 && Math.abs((t.periodCents || 1200) - 1200) < 1) {
      const stdCents = deg * 100;
      const dev = Math.round((t.cents[deg] || 0) - stdCents);
      const base = NOTE_NAMES[p % 12] + (Math.floor(p / 12) - 1);
      return dev === 0 ? base : (base + (dev > 0 ? '+' : '') + dev + '¢');
    }
    return 'S' + (deg + 1) + '/' + steps + '·' + oct;
  }

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  function inScale(pitch, root, scaleId) {
    if (!scaleId || scaleId === 'none' || !SCALES[scaleId]) return true;
    const ivs = SCALES[scaleId].intervals;
    const pc = ((Math.round(pitch) - (root || 0)) % 12 + 12) % 12;
    return ivs.indexOf(pc) >= 0;
  }

  function scalePitches(root, scaleId, minPitch, maxPitch) {
    const lo = minPitch != null ? clamp(Math.round(minPitch), MIN_PITCH, MAX_PITCH) : MIN_PITCH;
    const hi = maxPitch != null ? clamp(Math.round(maxPitch), MIN_PITCH, MAX_PITCH) : MAX_PITCH;
    const out = [];
    for (let p = lo; p <= hi; p++) {
      if (inScale(p, root, scaleId)) out.push(p);
    }
    return out;
  }

  function snapPitchToScale(pitch, root, scaleId) {
    const p = clamp(Math.round(pitch), MIN_PITCH, MAX_PITCH);
    if (!scaleId || scaleId === 'none' || !SCALES[scaleId]) return p;
    if (inScale(p, root, scaleId)) return p;
    for (let d = 1; d <= 12; d++) {
      if (p - d >= MIN_PITCH && inScale(p - d, root, scaleId)) return p - d;
      if (p + d <= MAX_PITCH && inScale(p + d, root, scaleId)) return p + d;
    }
    return p;
  }

  function transposePitchInScale(pitch, steps, root, scaleId) {
    const p = clamp(Math.round(pitch), MIN_PITCH, MAX_PITCH);
    if (!steps) return p;
    if (!scaleId || scaleId === 'none' || !SCALES[scaleId]) {
      return clamp(p + steps, MIN_PITCH, MAX_PITCH);
    }
    const list = scalePitches(root, scaleId, MIN_PITCH, MAX_PITCH);
    if (!list.length) return p;
    const snapped = snapPitchToScale(p, root, scaleId);
    const idx = list.indexOf(snapped);
    const target = clamp(idx + steps, 0, list.length - 1);
    return list[target];
  }

  function parseSongKeyScale(session) {
    if (!session) return null;
    const rawKey = session.key || (session.songCard && session.songCard.key) || '';
    const rawScale = session.scale || (session.songCard && session.songCard.scale) || '';
    if (!rawKey && !rawScale) return null;
    const m = String(rawKey).trim().match(/^([A-Ga-g])([#b]?)/);
    let root = 0;
    if (m) {
      const base = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 }[m[1].toUpperCase()] || 0;
      root = (base + (m[2] === '#' ? 1 : m[2] === 'b' ? 11 : 0)) % 12;
    }
    const sNorm = String(rawScale || rawKey).toLowerCase().replace(/[\s-]+/g, '_');
    let scaleId = 'major';
    if (SCALES[sNorm]) scaleId = sNorm;
    else if (sNorm.includes('harmonic_major')) scaleId = 'harmonic_major';
    else if (sNorm.includes('harmonic')) scaleId = 'harmonic_minor';
    else if (sNorm.includes('melodic')) scaleId = 'melodic_minor';
    else if (sNorm.includes('major_blues')) scaleId = 'major_blues';
    else if (sNorm.includes('blues')) scaleId = 'blues';
    else if (sNorm.includes('minor_pent') || sNorm.includes('pentatonic_minor')) scaleId = 'minor_pentatonic';
    else if (sNorm.includes('major_pent') || sNorm.includes('pentatonic_major')) scaleId = 'major_pentatonic';
    else if (sNorm.includes('phrygian_dom')) scaleId = 'phrygian_dominant';
    else if (sNorm.includes('lydian_dom')) scaleId = 'lydian_dominant';
    else if (sNorm.includes('lydian_aug')) scaleId = 'lydian_augmented';
    else if (sNorm.includes('super_locrian') || sNorm.includes('altered')) scaleId = 'super_locrian';
    else if (sNorm.includes('dorian')) scaleId = 'dorian';
    else if (sNorm.includes('phrygian')) scaleId = 'phrygian';
    else if (sNorm.includes('lydian')) scaleId = 'lydian';
    else if (sNorm.includes('mixolydian')) scaleId = 'mixolydian';
    else if (sNorm.includes('locrian')) scaleId = 'locrian';
    else if (sNorm.includes('whole_tone')) scaleId = 'whole_tone';
    else if (sNorm.includes('hungarian')) scaleId = 'hungarian_minor';
    else if (sNorm.includes('hirajoshi')) scaleId = 'hirajoshi';
    else if (sNorm.includes('chromatic')) scaleId = 'chromatic';
    else if (sNorm.includes('minor') || /\bm\b/.test(sNorm)) scaleId = 'minor';
    return { root, scaleId };
  }

  function cloneNote(n) {
    return {
      noteId: n.noteId != null ? String(n.noteId) : '',
      t: n.t,
      len: n.len,
      pitch: n.pitch,
      vel: n.vel,
      channel: typeof n.channel === 'number' ? n.channel : 1,
    };
  }

  /* ── Transformations ── */

  function strum(notes, opts) {
    const o = opts || {};
    const ms = clamp(Number(o.ms != null ? o.ms : 25), 0, 100);
    const dir = o.direction === 'down' ? 'down' : 'up';
    const tempo = Number(o.tempo) || 120;
    const stepBeats = (ms / 1000) * (tempo / 60);
    const out = notes.map(cloneNote);
    /* Group notes starting within 0.01 beat as a chord */
    const sorted = out.slice().sort((a, b) => a.t - b.t || a.pitch - b.pitch);
    const groups = [];
    for (const n of sorted) {
      const last = groups[groups.length - 1];
      if (last && Math.abs(n.t - last[0].t) <= 0.01) last.push(n);
      else groups.push([n]);
    }
    const edits = [];
    for (const g of groups) {
      g.sort((a, b) => dir === 'up' ? a.pitch - b.pitch : b.pitch - a.pitch);
      g.forEach((n, idx) => {
        if (idx === 0 || stepBeats === 0) return;
        const dt = idx * stepBeats;
        n.t = Math.max(0, n.t + dt);
        n.len = Math.max(MIN_LEN, n.len - dt);
        edits.push({ noteId: n.noteId, start: n.t, length: n.len });
      });
    }
    return { notes: out, edits, label: 'Strum notes' };
  }

  function arpeggiate(notes, opts) {
    const o = opts || {};
    const order = o.order || 'up';
    const rate = Math.max(MIN_LEN, Number(o.rate) || 0.25);
    const gate = clamp(Number(o.gate != null ? o.gate : 0.8), 0.1, 1.0);
    const rng = typeof o.rng === 'function' ? o.rng : Math.random;
    if (!notes.length) return { notes: [], added: [], edits: [], label: 'Arpeggiate notes' };
    const start = Math.min(...notes.map((n) => n.t));
    const end = Math.max(...notes.map((n) => n.t + n.len));
    const base = notes.slice().sort((a, b) => a.pitch - b.pitch);
    let seq = base.slice();
    if (order === 'down') seq.reverse();
    else if (order === 'up_down' && base.length > 2) seq = base.concat(base.slice(1, -1).reverse());
    const added = [];
    let step = 0;
    for (let t = start; t < end - 1e-9; t += rate) {
      const src = order === 'random'
        ? base[Math.floor(rng() * base.length) % base.length]
        : seq[step % seq.length];
      added.push({
        noteId: '',
        t: Number(t.toFixed(6)),
        len: Math.max(MIN_LEN, Number((Math.min(rate * gate, end - t)).toFixed(6))),
        pitch: src.pitch,
        vel: src.vel,
        channel: typeof src.channel === 'number' ? src.channel : 1,
      });
      step++;
    }
    const deletes = notes.filter((n) => n.noteId).map((n) => ({ noteId: n.noteId, delete: true }));
    return { notes: added, added, deletes, label: 'Arpeggiate notes' };
  }

  function chop(notes, opts) {
    const o = opts || {};
    const parts = clamp(Math.round(Number(o.parts) || 2), 2, 8);
    const added = [];
    for (const n of notes) {
      const partLen = Math.max(MIN_LEN, n.len / parts);
      for (let i = 0; i < parts; i++) {
        added.push({
          noteId: '',
          t: Number((n.t + i * partLen).toFixed(6)),
          len: Number(partLen.toFixed(6)),
          pitch: n.pitch,
          vel: n.vel,
          channel: typeof n.channel === 'number' ? n.channel : 1,
        });
      }
    }
    const deletes = notes.filter((n) => n.noteId).map((n) => ({ noteId: n.noteId, delete: true }));
    return { notes: added, added, deletes, label: 'Chop notes' };
  }

  function velocityRamp(notes, opts) {
    const o = opts || {};
    const from = clamp(Math.round(Number(o.from != null ? o.from : 50)), 1, 127);
    const to = clamp(Math.round(Number(o.to != null ? o.to : 115)), 1, 127);
    const out = notes.map(cloneNote);
    const sorted = out.slice().sort((a, b) => a.t - b.t || a.pitch - b.pitch);
    const edits = [];
    const denom = Math.max(1, sorted.length - 1);
    sorted.forEach((n, i) => {
      const frac = sorted.length === 1 ? 0 : i / denom;
      n.vel = clamp(Math.round(from + (to - from) * frac), 1, 127);
      edits.push({ noteId: n.noteId, velocity: n.vel });
    });
    return { notes: out, edits, label: 'Velocity ramp' };
  }

  function velocityRandomize(notes, opts) {
    const o = opts || {};
    const lo = clamp(Math.round(Number(o.min != null ? o.min : 60)), 1, 127);
    const hi = clamp(Math.round(Number(o.max != null ? o.max : 110)), lo, 127);
    const rng = typeof o.rng === 'function' ? o.rng : Math.random;
    const out = notes.map(cloneNote);
    const edits = [];
    for (const n of out) {
      n.vel = clamp(Math.round(lo + rng() * (hi - lo)), 1, 127);
      edits.push({ noteId: n.noteId, velocity: n.vel });
    }
    return { notes: out, edits, label: 'Randomise velocity' };
  }

  /* Gentle timing humanize (0..20 ms, default 5 ms); NEVER quantises. */
  function humanizeTiming(notes, opts) {
    const o = opts || {};
    const ms = clamp(Number(o.ms != null ? o.ms : 5), 0, 20);
    const tempo = Number(o.tempo) || 120;
    const rng = typeof o.rng === 'function' ? o.rng : Math.random;
    const maxBeats = (ms / 1000) * (tempo / 60);
    const out = notes.map(cloneNote);
    const edits = [];
    for (const n of out) {
      const jitter = (rng() * 2 - 1) * maxBeats;
      n.t = Math.max(0, Number((n.t + jitter).toFixed(6)));
      edits.push({ noteId: n.noteId, start: n.t });
    }
    return { notes: out, edits, label: 'Humanize timing' };
  }

  /* Combined subtle timing + velocity humanize (Ableton-style feel, one undo step). */
  function humanize(notes, opts) {
    const o = opts || {};
    const ms = clamp(Number(o.ms != null ? o.ms : 6), 0, 20);
    const velAmt = clamp(Math.round(Number(o.velAmt != null ? o.velAmt : 8)), 0, 32);
    const tempo = Number(o.tempo) || 120;
    const rng = typeof o.rng === 'function' ? o.rng : Math.random;
    const maxBeats = (ms / 1000) * (tempo / 60);
    const out = notes.map(cloneNote);
    const edits = [];
    for (const n of out) {
      const jitter = (rng() * 2 - 1) * maxBeats;
      const nt = Math.max(0, Number((n.t + jitter).toFixed(6)));
      const dv = Math.round((rng() * 2 - 1) * velAmt);
      const nv = clamp(Math.round((n.vel != null ? n.vel : 100) + dv), 1, 127);
      const ed = { noteId: n.noteId };
      let ch = false;
      if (Math.abs(nt - n.t) > 1e-6) { n.t = nt; ed.start = nt; ch = true; }
      if (nv !== n.vel) { n.vel = nv; ed.velocity = nv; ch = true; }
      if (ch) edits.push(ed);
    }
    return { notes: out, edits, label: 'Humanize notes' };
  }

  function chords(notes, opts) {
    const o = opts || {};
    const mode = o.mode || 'triad';
    const root = o.root || 0;
    const scaleId = o.scaleId && o.scaleId !== 'none' ? o.scaleId : 'major';
    const fixedIntervals = Array.isArray(o.intervals) ? o.intervals : [4, 7];
    const added = [];
    for (const n of notes) {
      let extraPitches = [];
      if (mode === 'fixed') {
        extraPitches = fixedIntervals.filter((iv) => iv !== 0).map((iv) => clamp(n.pitch + iv, MIN_PITCH, MAX_PITCH));
      } else {
        const degrees = mode === 'seventh' ? [2, 4, 6] : [2, 4];
        extraPitches = degrees.map((deg) => transposePitchInScale(n.pitch, deg, root, scaleId));
      }
      for (const p of extraPitches) {
        if (p !== n.pitch) {
          added.push({ noteId: '', t: n.t, len: n.len, pitch: p, vel: n.vel, channel: n.channel || 1 });
        }
      }
    }
    return { notes: notes.map(cloneNote).concat(added), added, label: 'Add chords' };
  }

  function transposeScale(notes, opts) {
    const o = opts || {};
    const steps = Math.round(Number(o.steps) || 0);
    const root = o.root || 0;
    const scaleId = o.scaleId || 'none';
    const out = notes.map(cloneNote);
    const edits = [];
    for (const n of out) {
      const p = transposePitchInScale(n.pitch, steps, root, scaleId);
      n.pitch = p;
      edits.push({ noteId: n.noteId, pitch: p });
    }
    return { notes: out, edits, label: 'Transpose in scale' };
  }

  /* ── 1-Click Fit to Scale ── */
  function fitToScale(notes, opts) {
    const o = opts || {};
    const root = o.root || 0;
    const scaleId = o.scaleId && o.scaleId !== 'none' ? o.scaleId : 'major';
    const out = (notes || []).map(cloneNote);
    const edits = [];
    for (let i = 0; i < out.length; i++) {
      const n = out[i];
      const p = snapPitchToScale(n.pitch, root, scaleId);
      if (p !== n.pitch) {
        n.pitch = p;
        edits.push({ noteId: n.noteId, pitch: p });
      }
    }
    return { notes: out, edits, label: 'Fit notes to scale' };
  }

  /* ── Live 12 Transform: Recombine (rotate / shuffle / mirror pitches, lengths, or velocities) ── */
  function recombine(notes, opts) {
    const o = opts || {};
    const out = (notes || []).map(cloneNote);
    if (out.length < 2) return { notes: out, edits: [], label: 'Recombine notes' };
    const mode = o.mode === 'shuffle' || o.mode === 'mirror' ? o.mode : 'rotate';
    const affectPitch = o.affectPitch !== false;
    const affectLen = !!o.affectLen;
    const affectVel = !!o.affectVel;
    const shift = Math.round(Number(o.rotateSteps != null ? o.rotateSteps : 1)) || 1;
    const rng = typeof o.rng === 'function' ? o.rng : Math.random;

    const order = out.map((_, i) => i).sort((a, b) => out[a].t - out[b].t || out[a].pitch - out[b].pitch);
    const permute = (vals) => {
      const arr = vals.slice();
      if (mode === 'mirror') return arr.reverse();
      if (mode === 'shuffle') {
        for (let i = arr.length - 1; i > 0; i--) {
          const j = Math.floor(rng() * (i + 1)) % (i + 1);
          const tmp = arr[i]; arr[i] = arr[j]; arr[j] = tmp;
        }
        return arr;
      }
      const len = arr.length;
      const k = ((shift % len) + len) % len;
      return arr.slice(len - k).concat(arr.slice(0, len - k));
    };

    const pitches = affectPitch ? permute(order.map((idx) => out[idx].pitch)) : null;
    const lens = affectLen ? permute(order.map((idx) => out[idx].len)) : null;
    const vels = affectVel ? permute(order.map((idx) => out[idx].vel)) : null;
    const edits = [];

    for (let i = 0; i < order.length; i++) {
      const n = out[order[i]];
      const ed = { noteId: n.noteId };
      let ch = false;
      if (pitches && pitches[i] !== n.pitch) { n.pitch = pitches[i]; ed.pitch = pitches[i]; ch = true; }
      if (lens && Math.abs(lens[i] - n.len) > 1e-6) { n.len = Math.max(MIN_LEN, lens[i]); ed.length = n.len; ch = true; }
      if (vels && vels[i] !== n.vel) { n.vel = clamp(Math.round(vels[i]), 1, 127); ed.velocity = n.vel; ch = true; }
      if (ch) edits.push(ed);
    }
    return { notes: out, edits, label: 'Recombine notes' };
  }

  /* ── Live 12 Transform: Time Warp (acceleration / deceleration curve across selection) ── */
  function timeWarp(notes, opts) {
    const o = opts || {};
    const out = (notes || []).map(cloneNote);
    if (out.length < 2) return { notes: out, edits: [], label: 'Time Warp notes' };
    const curve = clamp(Number(o.curve != null ? o.curve : 0.35), -1, 1);
    const shape = o.shape === 's' ? 's' : 'exp';
    const scaleLength = o.scaleLength !== false;
    if (Math.abs(curve) < 1e-4) return { notes: out, edits: [], label: 'Time Warp notes' };

    let minT = Infinity, maxEnd = -Infinity;
    for (let i = 0; i < out.length; i++) {
      if (out[i].t < minT) minT = out[i].t;
      if (out[i].t + out[i].len > maxEnd) maxEnd = out[i].t + out[i].len;
    }
    const span = Math.max(MIN_LEN, maxEnd - minT);
    const gamma = Math.pow(2.5, curve); /* >1 pushes notes toward end (accel); <1 pulls toward start (decel) */
    const mapU = (u) => {
      const cu = clamp(u, 0, 1);
      if (shape === 's') {
        const g = Math.pow(2.2, Math.abs(curve));
        const s = cu < 0.5 ? 0.5 * Math.pow(2 * cu, g) : 1 - 0.5 * Math.pow(2 * (1 - cu), g);
        return curve >= 0 ? s : (2 * cu - s);
      }
      return Math.pow(cu, gamma);
    };

    const edits = [];
    for (let i = 0; i < out.length; i++) {
      const n = out[i];
      const u0 = (n.t - minT) / span;
      const u1 = (n.t + n.len - minT) / span;
      const newT = Number(Math.max(0, minT + mapU(u0) * span).toFixed(6));
      let newLen = n.len;
      if (scaleLength) {
        const newEnd = minT + mapU(u1) * span;
        newLen = Math.max(MIN_LEN, Number((newEnd - newT).toFixed(6)));
      }
      const ed = { noteId: n.noteId };
      let ch = false;
      if (Math.abs(newT - n.t) > 1e-6) { n.t = newT; ed.start = newT; ch = true; }
      if (Math.abs(newLen - n.len) > 1e-6) { n.len = newLen; ed.length = newLen; ch = true; }
      if (ch) edits.push(ed);
    }
    return { notes: out, edits, label: 'Time Warp notes' };
  }

  /* ── Live 12 Transform: Velocity Shaper (transfer curve / multi-point shaper) ── */
  function sampleTransferPoints(points, u) {
    const pts = points.slice().sort((a, b) => a.x - b.x);
    const cu = clamp(u, 0, 1);
    if (!pts.length) return cu;
    if (cu <= pts[0].x) return clamp(pts[0].y, 0, 1);
    if (cu >= pts[pts.length - 1].x) return clamp(pts[pts.length - 1].y, 0, 1);
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1];
      if (cu >= a.x && cu <= b.x) {
        const span = b.x - a.x;
        const f = span <= 1e-9 ? 1 : (cu - a.x) / span;
        return clamp(a.y + (b.y - a.y) * f, 0, 1);
      }
    }
    return clamp(pts[pts.length - 1].y, 0, 1);
  }

  function velocityShaper(notes, opts) {
    const o = opts || {};
    const out = (notes || []).map(cloneNote);
    if (!out.length) return { notes: out, edits: [], label: 'Shape velocity' };
    const rawLo = Number(o.min != null ? o.min : (o.minVel != null ? o.minVel : 30));
    const rawHi = Number(o.max != null ? o.max : (o.maxVel != null ? o.maxVel : 120));
    const lo = clamp(Math.round(isFinite(rawLo) ? rawLo : 30), 1, 127);
    const hi = clamp(Math.round(isFinite(rawHi) ? rawHi : 120), 1, 127);
    const rawCurve = Number(o.curve != null ? o.curve : 0);
    const curve = clamp(isFinite(rawCurve) ? rawCurve : 0, -1, 1);
    const mode = o.mode === 'input' ? 'input' : 'time';
    const presetPoints = o.curve === 'ramp_down' ? [{ x: 0, y: 1 }, { x: 1, y: 0 }]
      : o.curve === 'arch' ? [{ x: 0, y: 0 }, { x: 0.5, y: 1 }, { x: 1, y: 0 }]
      : o.curve === 'valley' ? [{ x: 0, y: 1 }, { x: 0.5, y: 0 }, { x: 1, y: 1 }]
      : null;
    const points = Array.isArray(o.points) && o.points.length >= 2 ? o.points : presetPoints;

    let minT = Infinity, maxT = -Infinity;
    for (let i = 0; i < out.length; i++) {
      if (out[i].t < minT) minT = out[i].t;
      if (out[i].t > maxT) maxT = out[i].t;
    }
    const span = Math.max(1e-6, maxT - minT);
    const gamma = Math.pow(2.5, -curve);
    const edits = [];

    for (let i = 0; i < out.length; i++) {
      const n = out[i];
      const u = mode === 'input'
        ? clamp((n.vel - 1) / 126, 0, 1)
        : (out.length === 1 ? 0.5 : clamp((n.t - minT) / span, 0, 1));
      const shaped = points ? sampleTransferPoints(points, u) : Math.pow(u, gamma);
      const nv = clamp(Math.round(lo + shaped * (hi - lo)), 1, 127);
      if (nv !== n.vel) {
        n.vel = nv;
        edits.push({ noteId: n.noteId, velocity: nv });
      }
    }
    return { notes: out, edits, label: 'Shape velocity' };
  }

  /* ── Generators ── */

  function euclideanPattern(steps, pulses, shift) {
    const s = clamp(Math.round(steps || 16), 1, 64);
    const k = clamp(Math.round(pulses || 0), 0, s);
    const pat = [];
    /* pulses spread evenly with the first on step 1 (the downbeat), e.g. 3 of 8 = x..x..x. */
    for (let i = 0; i < s; i++) {
      pat.push((i * k) % s < k);
    }
    const rot = Math.round(Number(shift) || 0);
    if (rot !== 0 && pat.length) {
      const r = ((rot % pat.length) + pat.length) % pat.length;
      return pat.slice(pat.length - r).concat(pat.slice(0, pat.length - r));
    }
    return pat;
  }

  function generateRhythm(opts) {
    const o = opts || {};
    const steps = clamp(Math.round(Number(o.steps) || 16), 1, 64);
    const pulses = o.pulses != null
      ? clamp(Math.round(Number(o.pulses)), 0, steps)
      : (o.density != null ? clamp(Math.round(Number(o.density) * steps), 0, steps) : Math.min(4, steps));
    const shift = Math.round(Number(o.shift) || 0);
    const accent = clamp(Number(o.accent != null ? o.accent : 0), 0, 1);
    const accentEvery = clamp(Math.round(Number(o.accentEvery) || 4), 1, 16);
    const basePitch = clamp(Math.round(Number(o.pitch != null ? o.pitch : 36)), MIN_PITCH, MAX_PITCH);
    let pitchList = [basePitch];
    if (Array.isArray(o.pitches) && o.pitches.length) {
      const cleaned = o.pitches.map((p) => clamp(Math.round(Number(p)), MIN_PITCH, MAX_PITCH)).filter((p) => isFinite(p));
      if (cleaned.length) pitchList = cleaned;
    } else if (typeof o.pitches === 'string' && o.pitches.trim()) {
      const cleaned = o.pitches.split(/[\s,;]+/).map((s) => parseInt(s, 10)).filter((p) => isFinite(p)).map((p) => clamp(p, MIN_PITCH, MAX_PITCH));
      if (cleaned.length) pitchList = cleaned;
    }
    const lengthBeats = o.lengthBeats != null && Number.isFinite(Number(o.lengthBeats)) ? Math.max(MIN_LEN, Number(o.lengthBeats)) : null;   /* NaN-proof */
    const stepLen = o.stepLen != null && Number.isFinite(Number(o.stepLen))
      ? Math.max(MIN_LEN, Number(o.stepLen))
      : (lengthBeats != null ? Math.max(MIN_LEN, lengthBeats / steps) : 0.25);
    const start = Math.max(0, Number(o.start) || 0);
    const vel = clamp(Math.round(Number(o.vel != null ? o.vel : 100)), 1, 127);
    const channel = clamp(Math.round(Number(o.channel) || 1), 1, 16);
    const pat = euclideanPattern(steps, pulses, shift);
    const totalSlots = lengthBeats != null ? Math.max(1, Math.round(lengthBeats / stepLen)) : pat.length;
    const added = [];
    let hitIdx = 0;
    for (let i = 0; i < totalSlots; i++) {
      if (pat[i % pat.length]) {
        const t = Number((start + i * stepLen).toFixed(6));
        if (lengthBeats != null && t >= start + lengthBeats - 1e-6) break;
        const p = pitchList[hitIdx % pitchList.length];
        const isAcc = accent > 0 && (i % accentEvery === 0 || hitIdx % accentEvery === 0);
        const v = accent > 0
          ? clamp(Math.round(isAcc ? vel + (127 - vel) * accent * 0.85 : vel * (1 - accent * 0.35)), 1, 127)
          : vel;
        added.push({ noteId: '', t, len: Number(stepLen.toFixed(6)), pitch: p, vel: v, channel });
        hitIdx++;
      }
    }
    return { notes: added, added, label: 'Generate rhythm' };
  }

  function generateSeed(opts) {
    const o = opts || {};
    const root = o.root || 0;
    const scaleId = o.scaleId && o.scaleId !== 'none' ? o.scaleId : 'major';
    const minPitch = clamp(Math.round(Number(o.minPitch != null ? o.minPitch : 48)), MIN_PITCH, MAX_PITCH);
    const maxPitch = clamp(Math.round(Number(o.maxPitch != null ? o.maxPitch : 72)), minPitch, MAX_PITCH);
    const lengthBeats = Math.max(0.25, Number(o.lengthBeats) || 4);
    const stepLen = Math.max(MIN_LEN, Number(o.stepLen) || 0.25);
    const durMin = o.durMin != null ? clamp(Number(o.durMin), MIN_LEN, lengthBeats) : stepLen;
    const durMax = o.durMax != null ? clamp(Number(o.durMax), durMin, lengthBeats) : durMin;
    const voices = clamp(Math.round(Number(o.voices != null ? o.voices : 1)), 1, 6);
    const density = clamp(Number(o.density != null ? o.density : 0.5), 0.05, 1.0);
    const count = o.count != null && Number(o.count) > 0 ? Math.max(1, Math.round(Number(o.count))) : null;
    const velMin = clamp(Math.round(Number(o.velMin != null ? o.velMin : 70)), 1, 127);
    const velMax = clamp(Math.round(Number(o.velMax != null ? o.velMax : 110)), velMin, 127);
    const start = Math.max(0, Number(o.start) || 0);
    const rng = typeof o.rng === 'function' ? o.rng : Math.random;

    const pool = scalePitches(root, scaleId, minPitch, maxPitch);
    if (!pool.length) return { notes: [], added: [], label: 'Generate seed' };
    const totalSlots = Math.max(1, Math.floor(lengthBeats / stepLen));
    const pickDur = (slotStart) => {
      const rem = Math.max(MIN_LEN, (start + lengthBeats) - slotStart);
      if (Math.abs(durMax - durMin) < 1e-6) return Math.min(rem, durMin);
      const raw = durMin + rng() * (durMax - durMin);
      const q = Math.max(MIN_LEN, Math.round(raw / stepLen) * stepLen || raw);
      return Number(Math.min(rem, Math.max(durMin, q)).toFixed(6));
    };
    const added = [];
    if (count != null) {
      const maxUnique = totalSlots * pool.length;
      const target = Math.min(count, maxUnique);
      const used = new Set();
      let attempts = 0;
      const maxAttempts = target * 12;
      while (added.length < target && attempts < maxAttempts) {
        attempts++;
        const slot = Math.floor(rng() * totalSlots) % totalSlots;
        const pitch = pool[Math.floor(rng() * pool.length) % pool.length];
        const key = slot + ':' + pitch;
        if (used.has(key)) continue;
        used.add(key);
        const t = Number((start + slot * stepLen).toFixed(6));
        const vel = clamp(Math.round(velMin + rng() * (velMax - velMin)), 1, 127);
        added.push({ noteId: '', t, len: pickDur(t), pitch, vel, channel: 1 });
      }
      if (added.length < target) {
        for (let slot = 0; slot < totalSlots && added.length < target; slot++) {
          for (let pi = 0; pi < pool.length && added.length < target; pi++) {
            const pitch = pool[pi];
            const key = slot + ':' + pitch;
            if (used.has(key)) continue;
            used.add(key);
            const t = Number((start + slot * stepLen).toFixed(6));
            const vel = clamp(Math.round(velMin + rng() * (velMax - velMin)), 1, 127);
            added.push({ noteId: '', t, len: pickDur(t), pitch, vel, channel: 1 });
          }
        }
      }
      added.sort((a, b) => a.t - b.t || a.pitch - b.pitch);
    } else {
      for (let slot = 0; slot < totalSlots; slot++) {
        if (rng() <= density) {
          const t = Number((start + slot * stepLen).toFixed(6));
          const slotUsed = new Set();
          const vCount = voices > 1 ? Math.min(pool.length, 1 + (Math.floor(rng() * voices) % voices)) : 1;
          for (let vi = 0; vi < vCount; vi++) {
            let pitch = pool[Math.floor(rng() * pool.length) % pool.length];
            let tries = 0;
            while (slotUsed.has(pitch) && tries < pool.length) {
              pitch = pool[(pool.indexOf(pitch) + 1) % pool.length];
              tries++;
            }
            if (slotUsed.has(pitch)) continue;
            slotUsed.add(pitch);
            const vel = clamp(Math.round(velMin + rng() * (velMax - velMin)), 1, 127);
            added.push({ noteId: '', t, len: pickDur(t), pitch, vel, channel: 1 });
          }
        }
      }
    }
    return { notes: added, added, label: 'Generate seed' };
  }

  /* ── Live 12 Generator: Shape (drawable pitch contour melody generator) ── */
  const SHAPE_PRESETS = {
    arch:   [0.05, 0.25, 0.55, 0.85, 1.0, 0.8, 0.45, 0.15],
    rise:   [0.05, 0.18, 0.32, 0.46, 0.62, 0.76, 0.90, 1.0],
    fall:   [1.0, 0.86, 0.72, 0.56, 0.42, 0.28, 0.14, 0.0],
    wave:   [0.5, 0.85, 1.0, 0.65, 0.25, 0.05, 0.35, 0.75],
    valley: [0.95, 0.65, 0.30, 0.05, 0.10, 0.40, 0.75, 0.95],
    zigzag: [0.1, 0.9, 0.2, 0.85, 0.3, 0.95, 0.25, 0.8],
  };

  function generateShape(opts) {
    const o = opts || {};
    const root = o.root || 0;
    const scaleId = o.scaleId && o.scaleId !== 'none' ? o.scaleId : 'major';
    const minPitch = clamp(Math.round(Number(o.minPitch != null ? o.minPitch : 48)), MIN_PITCH, MAX_PITCH);
    const maxPitch = clamp(Math.round(Number(o.maxPitch != null ? o.maxPitch : 72)), minPitch, MAX_PITCH);
    const lengthBeats = Math.max(0.25, Number(o.lengthBeats) || 4);
    const steps = clamp(Math.round(Number(o.steps) || 16), 2, 64);
    const stepLen = o.stepLen != null && Number.isFinite(Number(o.stepLen)) ? Math.max(MIN_LEN, Number(o.stepLen)) : Math.max(MIN_LEN, lengthBeats / steps);
    const start = Math.max(0, Number(o.start) || 0);
    const tie = !!o.tie;
    const jitter = clamp(Number(o.jitter || 0), 0, 1);
    const density = clamp(Number(o.density != null ? o.density : 1), 0.1, 1);
    const vel = clamp(Math.round(Number(o.vel != null ? o.vel : 100)), 1, 127);
    const rng = typeof o.rng === 'function' ? o.rng : Math.random;

    const contour = Array.isArray(o.contour) && o.contour.length >= 2
      ? o.contour.map((v) => clamp(Number(v), 0, 1))
      : (SHAPE_PRESETS[o.preset] || SHAPE_PRESETS.arch);
    const pool = scalePitches(root, scaleId, minPitch, maxPitch);
    if (!pool.length) return { notes: [], added: [], label: 'Generate shape' };

    const totalSlots = Math.max(1, Math.min(steps, Math.round(lengthBeats / stepLen)));
    const added = [];
    for (let i = 0; i < totalSlots; i++) {
      if (density < 1 && rng() > density) continue;
      const frac = totalSlots === 1 ? 0 : i / (totalSlots - 1);
      const pos = frac * (contour.length - 1);
      const idx0 = Math.floor(pos);
      const idx1 = Math.min(contour.length - 1, idx0 + 1);
      const mix = pos - idx0;
      let normY = contour[idx0] * (1 - mix) + contour[idx1] * mix;
      if (jitter > 0) normY = clamp(normY + (rng() * 2 - 1) * jitter * 0.35, 0, 1);
      const pitch = pool[clamp(Math.round(normY * (pool.length - 1)), 0, pool.length - 1)];
      const t = Number((start + i * stepLen).toFixed(6));
      if (t >= start + lengthBeats - 1e-6) break;
      const len = Number(Math.min(stepLen, (start + lengthBeats) - t).toFixed(6));
      const prev = added[added.length - 1];
      if (tie && prev && prev.pitch === pitch && Math.abs((prev.t + prev.len) - t) < 1e-4) {
        prev.len = Number((prev.len + len).toFixed(6));
      } else {
        const noteVel = clamp(Math.round(vel * (0.82 + normY * 0.25)), 1, 127);
        added.push({ noteId: '', t, len: Math.max(MIN_LEN, len), pitch, vel: noteVel, channel: 1 });
      }
    }
    return { notes: added, added, label: 'Generate shape' };
  }

  /* ── Live 12 Generator: Stacks (voice-led chord progression generator with inversions & voicings) ── */
  const STACK_PROGRESSIONS = {
    pop:       { label: 'I – V – vi – IV',   degrees: [0, 4, 5, 3] },
    jazz:      { label: 'ii – V – I – vi',   degrees: [1, 4, 0, 5] },
    epic:      { label: 'i – VI – III – VII', degrees: [0, 5, 2, 6] },
    classic:   { label: 'I – IV – V – I',    degrees: [0, 3, 4, 0] },
    minor:     { label: 'i – iv – v – i',    degrees: [0, 3, 4, 0] },
    uplift:    { label: 'vi – IV – I – V',   degrees: [5, 3, 0, 4] },
    trance:    { label: 'i – VII – VI – VII', degrees: [0, 6, 5, 6] },
  };

  function voiceChord(basePitches, inversion, voicing, prevCenter) {
    let notes = basePitches.slice().sort((a, b) => a - b);
    if (!notes.length) return notes;

    const applyInv = (arr, inv) => {
      const out = arr.slice();
      for (let k = 0; k < inv; k++) {
        const low = out.shift();
        if (low + 12 <= MAX_PITCH) out.push(low + 12);
        else out.unshift(low);
      }
      return out.sort((a, b) => a - b);
    };

    if (inversion === 'auto' && typeof prevCenter === 'number') {
      let best = notes;
      let bestCost = Infinity;
      for (let octShift = -12; octShift <= 12; octShift += 12) {
        for (let inv = 0; inv < notes.length; inv++) {
          const cand = applyInv(notes, inv).map((p) => p + octShift);
          if (cand.some((p) => p < 24 || p > 108)) continue;
          const center = cand.reduce((a, b) => a + b, 0) / cand.length;
          const cost = Math.abs(center - prevCenter);
          if (cost < bestCost) { bestCost = cost; best = cand; }
        }
      }
      notes = best;
    } else {
      const invNum = clamp(Math.round(Number(inversion) || 0), 0, Math.max(0, notes.length - 1));
      notes = applyInv(notes, invNum);
    }

    if (voicing === 'drop2' && notes.length >= 3) {
      const idx = notes.length - 2;
      if (notes[idx] - 12 >= MIN_PITCH) notes[idx] -= 12;
      notes.sort((a, b) => a - b);
    } else if (voicing === 'open' && notes.length >= 3) {
      if (notes[1] + 12 <= MAX_PITCH) notes[1] += 12;
      notes.sort((a, b) => a - b);
    } else if (voicing === 'spread' && notes.length >= 2) {
      for (let i = 1; i < notes.length; i += 2) {
        if (notes[i] + 12 <= MAX_PITCH) notes[i] += 12;
      }
      notes.sort((a, b) => a - b);
    }
    return notes;
  }

  function generateStacks(opts) {
    const o = opts || {};
    const root = o.root || 0;
    const scaleId = o.scaleId && o.scaleId !== 'none' ? o.scaleId : 'major';
    const voices = clamp(Math.round(Number(o.voices != null ? o.voices : 3)), 2, 5);
    const inversion = o.inversion != null ? o.inversion : 'auto';
    const voicing = o.voicing || 'close';
    const octave = clamp(Math.round(Number(o.octave != null ? o.octave : 4)), 1, 7);
    const lengthBeats = Math.max(0.5, Number(o.lengthBeats) || 8);
    const start = Math.max(0, Number(o.start) || 0);
    const vel = clamp(Math.round(Number(o.vel != null ? o.vel : 96)), 1, 127);

    let degrees;
    if (Array.isArray(o.degrees) && o.degrees.length) {
      degrees = o.degrees.map((d) => Math.round(Number(d) || 0));
    } else if (typeof o.progression === 'string' && STACK_PROGRESSIONS[o.progression]) {
      degrees = STACK_PROGRESSIONS[o.progression].degrees;
    } else {
      degrees = STACK_PROGRESSIONS.pop.degrees;
    }

    const scale = SCALES[scaleId] || SCALES.major;
    const ivs = scale.intervals;
    const baseMidi = clamp(octave * 12 + root, 24, 84);
    const chordLen = o.chordLen != null && Number.isFinite(Number(o.chordLen)) ? Math.max(MIN_LEN, Number(o.chordLen)) : (lengthBeats / Math.max(1, degrees.length));   /* NaN chordLen sent NaN note starts */
    const added = [];
    let prevCenter = null;

    for (let ci = 0; ci < degrees.length; ci++) {
      const t = Number((start + ci * chordLen).toFixed(6));
      if (t >= start + lengthBeats - 1e-6) break;
      const dur = Number(Math.min(chordLen, (start + lengthBeats) - t).toFixed(6));
      const rootDeg = degrees[ci];
      const rawPitches = [];
      for (let vi = 0; vi < voices; vi++) {
        const d = rootDeg + vi * 2;
        const octOff = Math.floor(d / ivs.length);
        const modDeg = ((d % ivs.length) + ivs.length) % ivs.length;
        const p = clamp(baseMidi + octOff * 12 + ivs[modDeg], MIN_PITCH, MAX_PITCH);
        rawPitches.push(p);
      }
      const voiced = voiceChord(rawPitches, inversion, voicing, prevCenter);
      prevCenter = voiced.reduce((a, b) => a + b, 0) / Math.max(1, voiced.length);
      for (let vi = 0; vi < voiced.length; vi++) {
        added.push({
          noteId: '',
          t,
          len: Math.max(MIN_LEN, dur),
          pitch: voiced[vi],
          vel: clamp(vel - (vi === 0 ? 0 : Math.min(10, vi * 2)), 1, 127),
          channel: 1,
        });
      }
    }
    return { notes: added, added, label: 'Generate chord stacks' };
  }

  HX.midiTools = {
    NOTE_NAMES,
    SCALES,
    TUNING_SYSTEMS,
    SHAPE_PRESETS,
    STACK_PROGRESSIONS,
    parseScalaScl,
    registerCustomTuning,
    getTuning,
    midiNoteToFreq,
    microtonalPitchLabel,
    inScale,
    scalePitches,
    snapPitchToScale,
    transposePitchInScale,
    parseSongKeyScale,
    fitToScale,
    euclideanPattern,
    strum,
    arpeggiate,
    chop,
    recombine,
    timeWarp,
    velocityShaper,
    velocityRamp,
    velocityRandomize,
    humanizeTiming,
    humanize,
    chords,
    transposeScale,
    generateRhythm,
    generateSeed,
    generateShape,
    generateStacks,
  };
})();
