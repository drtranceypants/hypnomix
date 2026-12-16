/* HypnoMix Studio · Piano Roll Groove Pool / Swing & MIDI Ops (r35-live-groove-swing-midi-ops).
   Pure note-math helpers for Groove/Swing, Legato, Invert, Reverse, ×2/÷2 Speed,
   and per-note Probability / Chance. Used by pianoroll.js and tested directly in Node. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});

  const MIN_PITCH = 0;
  const MAX_PITCH = 127;
  const MIN_LEN = 1 / 64;
  const EPS = 1e-6;

  const GROOVES = {
    straight:   { label: 'Straight (0%)',      division: '1/16', amount: 0 },
    mpc_54:     { label: 'MPC 16th 54%',       division: '1/16', amount: 24 },
    mpc_58:     { label: 'MPC 16th 58%',       division: '1/16', amount: 48 },
    mpc_62:     { label: 'MPC 16th 62%',       division: '1/16', amount: 72 },
    triplet_16: { label: 'Swing 16th Triplet', division: '1/16', amount: 67 },
    triplet_8:  { label: 'Swing 8th Triplet',  division: '1/8',  amount: 67 },
    shuffle_8:  { label: 'Shuffle 8th Heavy',  division: '1/8',  amount: 85 },
  };

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function round6(v) {
    return Number(v.toFixed(6));
  }

  function normalizeProbability(v) {
    if (typeof v !== 'number' || isNaN(v)) return 100;
    return clamp(Math.round(v), 0, 100);
  }

  /* a finite number, or the fallback: NaN / Infinity must never reach a note (Math.max and Math.min
     pass NaN straight through, so clamp() alone does not stop it) */
  function finiteOr(v, def) {
    const n = Number(v);
    return Number.isFinite(n) ? n : def;
  }

  /* quarter-note beats in one bar of the session's time signature (4 in 4/4, 3 in 3/4 and 6/8, 3.5 in 7/8) */
  function sessionBeatsPerBar() {
    const sess = (HX.S && HX.S.session) || {};
    const sig = sess.meter || sess.sig || sess.timeSig;
    const bpb = Array.isArray(sig) ? (Number(sig[0]) * 4) / Number(sig[1]) : NaN;
    return Number.isFinite(bpb) && bpb > 0 ? bpb : 4;
  }

  function cloneNote(n) {
    const out = {
      noteId: n.noteId != null ? String(n.noteId) : '',
      t: finiteOr(n.t, 0),
      len: Math.max(MIN_LEN, finiteOr(n.len, MIN_LEN) || MIN_LEN),
      pitch: clamp(Math.round(finiteOr(n.pitch != null ? n.pitch : 60, 60)), MIN_PITCH, MAX_PITCH),
      vel: clamp(Math.round(finiteOr(n.vel != null ? n.vel : 100, 100)), 1, 127),
      channel: typeof n.channel === 'number' && Number.isFinite(n.channel) ? n.channel : 1,
    };
    if (typeof n.probability === 'number' && !isNaN(n.probability)) {
      out.probability = normalizeProbability(n.probability);
    }
    if (n.velRange != null && n.velRange > 0) {
      out.velRange = clamp(Math.round(Number(n.velRange)), 0, 127);
    }
    if (typeof n.releaseVelocity === 'number' && !isNaN(n.releaseVelocity)) {
      out.releaseVelocity = clamp(Math.round(Number(n.releaseVelocity)), 0, 127);
    }
    return out;
  }

  function divisionToBeats(div) {
    if (typeof div === 'number' && div > 0) return div;
    if (div === '1/8' || div === '8' || div === '8th' || div === '0.5') return 0.5;
    return 0.25; /* default 1/16 */
  }

  /* ── Groove / Swing (0%–100% on 8th or 16th off-beats) ── */
  function swing(notes, opts) {
    const o = opts || {};
    const preset = o.groove && GROOVES[o.groove] ? GROOVES[o.groove] : null;
    const amount = clamp(Number(o.amount != null ? o.amount : (preset ? preset.amount : 50)), 0, 100);
    const step = divisionToBeats(o.division != null ? o.division : (preset ? preset.division : '1/16'));
    const out = (notes || []).map(cloneNote);
    const edits = [];
    if (!out.length || amount <= 0) {
      return { notes: out, edits, label: 'Apply groove / swing' };
    }
    const maxShift = step * 0.5; /* 100% swing delays off-beat by half a grid step */
    const shift = (amount / 100) * maxShift;
    const tol = step * 0.25;

    out.forEach((n) => {
      const idx = Math.round(n.t / step);
      const gridT = idx * step;
      /* Math.abs: an off-beat before the clip start has a negative step number, and -1 % 2 is -1 */
      if (Math.abs(idx % 2) === 1 && Math.abs(n.t - gridT) <= tol + EPS) {
        const newT = round6(Math.max(0, n.t + shift));
        if (Math.abs(newT - n.t) > EPS) {
          n.t = newT;
          edits.push({ noteId: n.noteId, start: newT });
        }
      }
    });
    return { notes: out, edits, label: 'Apply groove / swing' };
  }

  /* ── Legato (extend each note to the next note's start, avoiding overlap) ── */
  function legato(notes, opts) {
    const o = opts || {};
    const out = (notes || []).map(cloneNote);
    const edits = [];
    if (!out.length) return { notes: out, edits, label: 'Legato notes' };

    const starts = Array.from(new Set(out.map((n) => round6(n.t)))).sort((a, b) => a - b);
    const clipEnd = typeof o.clipEnd === 'number' && o.clipEnd > 0 ? o.clipEnd : null;

    out.forEach((n) => {
      const curT = round6(n.t);
      /* first start time after this note: binary search (a linear scan per note made a long clip crawl) */
      let lo = 0;
      let hi = starts.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (starts[mid] > curT + EPS) hi = mid;
        else lo = mid + 1;
      }
      const nextT = lo < starts.length ? starts[lo] : null;
      if (nextT != null) {
        const newLen = Math.max(MIN_LEN, round6(nextT - n.t));
        if (Math.abs(newLen - n.len) > EPS) {
          n.len = newLen;
          edits.push({ noteId: n.noteId, length: newLen });
        }
      } else if (clipEnd != null && clipEnd > n.t + MIN_LEN) {
        const newLen = Math.max(MIN_LEN, round6(clipEnd - n.t));
        if (Math.abs(newLen - n.len) > EPS) {
          n.len = newLen;
          edits.push({ noteId: n.noteId, length: newLen });
        }
      }
    });
    return { notes: out, edits, label: 'Legato notes' };
  }

  /* ── Invert (mirror note pitches around the selection's vertical center) ── */
  function invert(notes) {
    const out = (notes || []).map(cloneNote);
    const edits = [];
    if (out.length < 2) return { notes: out, edits, label: 'Invert notes' };

    let minP = MAX_PITCH;
    let maxP = MIN_PITCH;
    out.forEach((n) => {
      if (n.pitch < minP) minP = n.pitch;
      if (n.pitch > maxP) maxP = n.pitch;
    });

    out.forEach((n) => {
      const newPitch = clamp(Math.round(minP + maxP - n.pitch), MIN_PITCH, MAX_PITCH);
      if (newPitch !== n.pitch) {
        n.pitch = newPitch;
        edits.push({ noteId: n.noteId, pitch: newPitch });
      }
    });
    return { notes: out, edits, label: 'Invert notes' };
  }

  /* ── Reverse (reverse note start positions within the selection span) ── */
  function reverse(notes) {
    const out = (notes || []).map(cloneNote);
    const edits = [];
    if (out.length < 2) return { notes: out, edits, label: 'Reverse notes' };

    let minT = Infinity;
    let maxEnd = -Infinity;
    out.forEach((n) => {
      if (n.t < minT) minT = n.t;
      if (n.t + n.len > maxEnd) maxEnd = n.t + n.len;
    });

    out.forEach((n) => {
      const newT = round6(Math.max(0, minT + maxEnd - (n.t + n.len)));
      if (Math.abs(newT - n.t) > EPS) {
        n.t = newT;
        edits.push({ noteId: n.noteId, start: newT });
      }
    });
    return { notes: out, edits, label: 'Reverse notes' };
  }

  /* ── ×2 / ÷2 Speed (double or halve note start offsets and lengths) ── */
  function scaleTime(notes, opts) {
    const o = opts || {};
    const factor = Number(o.factor) === 0.5 ? 0.5 : 2;
    const label = factor > 1 ? 'Double note timing (×2)' : 'Halve note timing (÷2)';
    const out = (notes || []).map(cloneNote);
    const edits = [];
    if (!out.length) return { notes: out, edits, label };

    let anchor = Infinity;
    out.forEach((n) => { if (n.t < anchor) anchor = n.t; });

    out.forEach((n) => {
      const newT = round6(Math.max(0, anchor + (n.t - anchor) * factor));
      const newLen = Math.max(MIN_LEN, round6(n.len * factor));
      const tChanged = Math.abs(newT - n.t) > EPS;
      const lenChanged = Math.abs(newLen - n.len) > EPS;
      if (tChanged || lenChanged) {
        n.t = newT;
        n.len = newLen;
        const ed = { noteId: n.noteId };
        if (tChanged) ed.start = newT;
        if (lenChanged) ed.length = newLen;
        edits.push(ed);
      }
    });
    return { notes: out, edits, label };
  }

  function doubleTime(notes, opts) {
    return scaleTime(notes, Object.assign({}, opts, { factor: 2 }));
  }

  function halfTime(notes, opts) {
    return scaleTime(notes, Object.assign({}, opts, { factor: 0.5 }));
  }

  /* ── Probability / Chance (0%–100% per-note metadata) ── */
  function setProbability(notes, opts) {
    const o = opts || {};
    const prob = normalizeProbability(o.probability != null ? o.probability : (o.chance != null ? o.chance : 100));
    const out = (notes || []).map(cloneNote);
    const edits = [];
    out.forEach((n) => {
      const prev = normalizeProbability(n.probability);
      if (prev !== prob) {
        n.probability = prob;
        edits.push({ noteId: n.noteId, probability: prob });
      }
    });
    return { notes: out, edits, label: 'Set note probability' };
  }

  /* ── Human-First MIDI Co-Pilot Ops (v1.4.0 — MidiPilot / maidi patterns) ── */
  function _mulberry32(seed) {
    let a = (seed >>> 0) || 1;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function humanize(notes, opts) {
    const o = opts || {};
    const timingBeats = Math.max(0, Math.min(0.125, finiteOr(o.timingBeats != null ? o.timingBeats : 0.015, 0.015)));
    const velocitySpread = Math.max(0, Math.min(32, finiteOr(o.velocitySpread != null ? o.velocitySpread : 8, 8)));
    /* "downbeat" = the first beat of a bar in the session's own time signature, not every 4th beat */
    const bpb = Number(o.beatsPerBar) > 0 && Number.isFinite(Number(o.beatsPerBar)) ? Number(o.beatsPerBar) : sessionBeatsPerBar();
    const preserveDownbeats = o.preserveDownbeats !== false;
    const rng = _mulberry32(o.seed != null ? o.seed : 140);
    const out = (notes || []).map(cloneNote);
    const edits = [];

    out.forEach((n) => {
      const isDownbeat = Math.abs(n.t - Math.round(n.t / bpb) * bpb) < 0.02;
      const dt = (preserveDownbeats && isDownbeat) ? 0 : (rng() * 2 - 1) * timingBeats;
      const dv = Math.round((rng() * 2 - 1) * velocitySpread);
      const newT = round6(Math.max(0, n.t + dt));
      const newVel = clamp(n.vel + dv, 1, 127);
      const tChanged = Math.abs(newT - n.t) > EPS;
      const vChanged = newVel !== n.vel;
      if (tChanged || vChanged) {
        n.t = newT;
        n.vel = newVel;
        const ed = { noteId: n.noteId };
        if (tChanged) ed.start = newT;
        if (vChanged) ed.velocity = newVel;
        edits.push(ed);
      }
    });
    return { notes: out, edits, label: 'Humanize feel (preserve groove)' };
  }

  function repairOverlaps(notes, opts) {
    const o = opts || {};
    const minGap = Math.max(0, Number(o.minGapBeats != null ? o.minGapBeats : 0.005));
    const out = (notes || []).map(cloneNote);
    const byPitch = new Map();
    out.forEach((n) => {
      if (!byPitch.has(n.pitch)) byPitch.set(n.pitch, []);
      byPitch.get(n.pitch).push(n);
    });
    const edits = [];
    byPitch.forEach((group) => {
      group.sort((a, b) => a.t - b.t);
      for (let i = 0; i < group.length - 1; i++) {
        const cur = group[i];
        const nxt = group[i + 1];
        const maxEnd = Math.max(cur.t + MIN_LEN, nxt.t - minGap);
        if (cur.t + cur.len > maxEnd + EPS) {
          const newLen = round6(Math.max(MIN_LEN, maxEnd - cur.t));
          if (Math.abs(newLen - cur.len) > EPS) {
            cur.len = newLen;
            edits.push({ noteId: cur.noteId, length: newLen });
          }
        }
      }
    });
    return { notes: out, edits, label: 'Repair same-pitch overlaps' };
  }

  function voiceLeadChords(notes, opts) {
    const o = opts || {};
    const center = clamp(Math.round(o.centerPitch != null ? o.centerPitch : 60), 24, 96);
    const maxSpread = clamp(Math.round(o.maxSpread != null ? o.maxSpread : 12), 6, 24);
    const out = (notes || []).map(cloneNote);
    const edits = [];
    out.forEach((n) => {
      let p = n.pitch;
      while (p - center > maxSpread / 2 && p - 12 >= MIN_PITCH) p -= 12;
      while (center - p > maxSpread / 2 && p + 12 <= MAX_PITCH) p += 12;
      if (p !== n.pitch) {
        n.pitch = p;
        edits.push({ noteId: n.noteId, pitch: p });
      }
    });
    return { notes: out, edits, label: 'Voice-lead chords around center' };
  }

  HX.midiOps = {
    GROOVES,
    normalizeProbability,
    swing,
    legato,
    invert,
    reverse,
    scaleTime,
    doubleTime,
    halfTime,
    setProbability,
    humanize,
    repairOverlaps,
    voiceLeadChords,
  };
})();
