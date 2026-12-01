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
    major:            { label: 'Major (Ionian)',    intervals: [0, 2, 4, 5, 7, 9, 11] },
    dorian:           { label: 'Dorian',            intervals: [0, 2, 3, 5, 7, 9, 10] },
    phrygian:         { label: 'Phrygian',          intervals: [0, 1, 3, 5, 7, 8, 10] },
    lydian:           { label: 'Lydian',            intervals: [0, 2, 4, 6, 7, 9, 11] },
    mixolydian:       { label: 'Mixolydian',        intervals: [0, 2, 4, 5, 7, 9, 10] },
    minor:            { label: 'Minor (Aeolian)',   intervals: [0, 2, 3, 5, 7, 8, 10] },
    locrian:          { label: 'Locrian',           intervals: [0, 1, 3, 5, 6, 8, 10] },
    minor_pentatonic: { label: 'Minor Pentatonic',  intervals: [0, 3, 5, 7, 10] },
    major_pentatonic: { label: 'Major Pentatonic',  intervals: [0, 2, 4, 7, 9] },
    blues:            { label: 'Blues',             intervals: [0, 3, 5, 6, 7, 10] },
    harmonic_minor:   { label: 'Harmonic Minor',    intervals: [0, 2, 3, 5, 7, 8, 11] },
    chromatic:        { label: 'Chromatic',         intervals: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11] },
  };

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
    else if (sNorm.includes('harmonic')) scaleId = 'harmonic_minor';
    else if (sNorm.includes('blues')) scaleId = 'blues';
    else if (sNorm.includes('minor_pent') || sNorm.includes('pentatonic_minor')) scaleId = 'minor_pentatonic';
    else if (sNorm.includes('major_pent') || sNorm.includes('pentatonic_major')) scaleId = 'major_pentatonic';
    else if (sNorm.includes('dorian')) scaleId = 'dorian';
    else if (sNorm.includes('phrygian')) scaleId = 'phrygian';
    else if (sNorm.includes('lydian')) scaleId = 'lydian';
    else if (sNorm.includes('mixolydian')) scaleId = 'mixolydian';
    else if (sNorm.includes('locrian')) scaleId = 'locrian';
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

  /* ── Generators ── */

  function euclideanPattern(steps, pulses) {
    const s = clamp(Math.round(steps || 16), 1, 64);
    const k = clamp(Math.round(pulses || 0), 0, s);
    const pat = [];
    /* pulses spread evenly with the first on step 1 (the downbeat), e.g. 3 of 8 = x..x..x. */
    for (let i = 0; i < s; i++) {
      pat.push((i * k) % s < k);
    }
    return pat;
  }

  function generateRhythm(opts) {
    const o = opts || {};
    const steps = clamp(Math.round(Number(o.steps) || 16), 1, 64);
    const pulses = clamp(Math.round(Number(o.pulses) || 4), 0, steps);
    const pitch = clamp(Math.round(Number(o.pitch != null ? o.pitch : 36)), MIN_PITCH, MAX_PITCH);
    const lengthBeats = o.lengthBeats != null ? Math.max(MIN_LEN, Number(o.lengthBeats)) : null;
    const stepLen = o.stepLen != null
      ? Math.max(MIN_LEN, Number(o.stepLen))
      : (lengthBeats != null ? Math.max(MIN_LEN, lengthBeats / steps) : 0.25);
    const start = Math.max(0, Number(o.start) || 0);
    const vel = clamp(Math.round(Number(o.vel != null ? o.vel : 100)), 1, 127);
    const channel = clamp(Math.round(Number(o.channel) || 1), 1, 16);
    const pat = euclideanPattern(steps, pulses);
    const totalSlots = lengthBeats != null ? Math.max(1, Math.round(lengthBeats / stepLen)) : pat.length;
    const added = [];
    for (let i = 0; i < totalSlots; i++) {
      if (pat[i % pat.length]) {
        const t = Number((start + i * stepLen).toFixed(6));
        if (lengthBeats != null && t >= start + lengthBeats - 1e-6) break;
        added.push({ noteId: '', t, len: Number(stepLen.toFixed(6)), pitch, vel, channel });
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
    const density = clamp(Number(o.density != null ? o.density : 0.5), 0.05, 1.0);
    const count = o.count != null && Number(o.count) > 0 ? Math.max(1, Math.round(Number(o.count))) : null;
    const velMin = clamp(Math.round(Number(o.velMin != null ? o.velMin : 70)), 1, 127);
    const velMax = clamp(Math.round(Number(o.velMax != null ? o.velMax : 110)), velMin, 127);
    const start = Math.max(0, Number(o.start) || 0);
    const rng = typeof o.rng === 'function' ? o.rng : Math.random;

    const pool = scalePitches(root, scaleId, minPitch, maxPitch);
    if (!pool.length) return { notes: [], added: [], label: 'Generate seed' };
    const totalSlots = Math.max(1, Math.floor(lengthBeats / stepLen));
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
        const vel = clamp(Math.round(velMin + rng() * (velMax - velMin)), 1, 127);
        added.push({ noteId: '', t: Number((start + slot * stepLen).toFixed(6)), len: stepLen, pitch, vel, channel: 1 });
      }
      if (added.length < target) {
        for (let slot = 0; slot < totalSlots && added.length < target; slot++) {
          for (let pi = 0; pi < pool.length && added.length < target; pi++) {
            const pitch = pool[pi];
            const key = slot + ':' + pitch;
            if (used.has(key)) continue;
            used.add(key);
            const vel = clamp(Math.round(velMin + rng() * (velMax - velMin)), 1, 127);
            added.push({ noteId: '', t: Number((start + slot * stepLen).toFixed(6)), len: stepLen, pitch, vel, channel: 1 });
          }
        }
      }
      added.sort((a, b) => a.t - b.t || a.pitch - b.pitch);
    } else {
      for (let slot = 0; slot < totalSlots; slot++) {
        if (rng() <= density) {
          const pitch = pool[Math.floor(rng() * pool.length) % pool.length];
          const vel = clamp(Math.round(velMin + rng() * (velMax - velMin)), 1, 127);
          added.push({ noteId: '', t: Number((start + slot * stepLen).toFixed(6)), len: stepLen, pitch, vel, channel: 1 });
        }
      }
    }
    return { notes: added, added, label: 'Generate seed' };
  }

  HX.midiTools = {
    NOTE_NAMES,
    SCALES,
    inScale,
    scalePitches,
    snapPitchToScale,
    transposePitchInScale,
    parseSongKeyScale,
    euclideanPattern,
    strum,
    arpeggiate,
    chop,
    velocityRamp,
    velocityRandomize,
    humanizeTiming,
    humanize,
    chords,
    transposeScale,
    generateRhythm,
    generateSeed,
  };
})();
