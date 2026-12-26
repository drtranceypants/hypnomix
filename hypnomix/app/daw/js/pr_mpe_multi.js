/* HypnoMix · Piano Roll MPE Expression Lanes, Multi-Clip Ghost Notes,
   Velocity Deviation (±velRange), and Live 12 MIDI Transforms (Ornament, Span, Connect).
   Loaded before pianoroll.js so HX.prMpeMulti is available on mount and draw. */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};

  const MIN_PITCH = 0;
  const MAX_PITCH = 127;
  const MIN_LEN = 1 / 64;

  const LANES = [
    { id: 'velocity', label: 'Velocity', min: 1, max: 127, def: 100, unit: '' },
    { id: 'bend', label: 'Pitch Bend', min: -48, max: 48, def: 0, unit: 'st' },
    { id: 'slide', label: 'Slide (CC74)', min: 0, max: 127, def: 64, unit: '' },
    { id: 'pressure', label: 'Pressure', min: 0, max: 127, def: 0, unit: '' },
  ];

  const EXTRA_LANES = [
    { id: 'release_vel', label: 'Release Vel', min: 0, max: 127, def: 64, unit: '' },
    { id: 'poly_pressure', label: 'Poly AT', min: 0, max: 127, def: 0, unit: '' },
  ];

  const ALL_LANES = [
    LANES[0],
    EXTRA_LANES[0],
    LANES[1],
    LANES[2],
    LANES[3],
    EXTRA_LANES[1],
  ];

  const LANE_MAP = {};
  ALL_LANES.forEach((l) => { LANE_MAP[l.id] = l; });

  function isPerNoteScalarLane(laneId) {
    return laneId === 'velocity' || laneId === 'release_vel';
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  // A real number, or `def` when the value is missing, empty or not finite
  // (clamp() alone lets NaN through).
  function num(v, def) {
    if (v == null || v === '') return def;
    const n = Number(v);
    return Number.isFinite(n) ? n : def;
  }

  // Passing notes one tool run may add, per gap and in total.
  const MAX_STEPS_PER_GAP = 512;
  const MAX_ADDED_NOTES = 20000;
  let genSeq = 0;

  function laneSpec(laneId) {
    return LANE_MAP[laneId] || LANE_MAP.velocity;
  }

  /* ── MPE per-note expression breakpoints ── */
  function cloneMpe(mpe) {
    if (!mpe || typeof mpe !== 'object') return { bend: [], slide: [], pressure: [] };
    const cp = (arr) => Array.isArray(arr)
      ? arr.filter((pt) => pt && typeof pt === 'object').map((pt) => ({ t: clamp(num(pt.t, 0), 0, 1), v: num(pt.v, 0) }))
      : [];
    const out = {
      bend: cp(mpe.bend),
      slide: cp(mpe.slide),
      pressure: cp(mpe.pressure),
    };
    const pp = cp(mpe.poly_pressure);
    if (pp.length) out.poly_pressure = pp;
    return out;
  }

  function ensureNoteMpe(note) {
    if (!note || typeof note !== 'object') return { bend: [], slide: [], pressure: [] };
    if (!note.mpe || typeof note.mpe !== 'object') {
      note.mpe = { bend: [], slide: [], pressure: [] };
    } else {
      if (!Array.isArray(note.mpe.bend)) note.mpe.bend = [];
      if (!Array.isArray(note.mpe.slide)) note.mpe.slide = [];
      if (!Array.isArray(note.mpe.pressure)) note.mpe.pressure = [];
    }
    return note.mpe;
  }

  function getLanePoints(note, laneId) {
    if (!note || isPerNoteScalarLane(laneId) || !LANE_MAP[laneId]) return [];
    const mpe = ensureNoteMpe(note);
    if (!Array.isArray(mpe[laneId])) mpe[laneId] = [];
    return mpe[laneId];
  }

  function setLanePoint(note, laneId, t, v, eps) {
    if (!note || isPerNoteScalarLane(laneId) || !LANE_MAP[laneId]) return null;
    const spec = LANE_MAP[laneId];
    const nt = clamp(num(t, 0), 0, 1);
    const nv = clamp(num(v, spec.def), spec.min, spec.max);
    const pts = getLanePoints(note, laneId);
    const tol = typeof eps === 'number' ? eps : 0.02;
    let found = null;
    for (let i = 0; i < pts.length; i++) {
      if (Math.abs(pts[i].t - nt) <= tol) {
        pts[i].t = nt;
        pts[i].v = nv;
        found = pts[i];
        break;
      }
    }
    if (!found) {
      found = { t: nt, v: nv };
      pts.push(found);
    }
    pts.sort((a, b) => a.t - b.t);
    return found;
  }

  function removeLanePoint(note, laneId, index) {
    if (!note || isPerNoteScalarLane(laneId) || !LANE_MAP[laneId]) return false;
    const pts = getLanePoints(note, laneId);
    if (index < 0 || index >= pts.length) return false;
    pts.splice(index, 1);
    return true;
  }

  function clearLane(note, laneId) {
    if (!note || isPerNoteScalarLane(laneId) || !LANE_MAP[laneId]) return false;
    const mpe = ensureNoteMpe(note);
    mpe[laneId] = [];
    return true;
  }

  function sampleLane(note, laneId, t) {
    const spec = laneSpec(laneId);
    if (laneId === 'velocity') {
      return clamp(num(note && note.vel, spec.def), spec.min, spec.max);
    }
    if (laneId === 'release_vel') {
      return clamp(num(note && note.releaseVelocity, spec.def), spec.min, spec.max);
    }
    const pts = note && note.mpe && Array.isArray(note.mpe[laneId]) ? note.mpe[laneId] : [];
    if (!pts.length) return spec.def;
    const nt = clamp(num(t, 0), 0, 1);
    if (pts.length === 1 || nt <= pts[0].t) return pts[0].v;
    if (nt >= pts[pts.length - 1].t) return pts[pts.length - 1].v;
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1];
      if (nt >= a.t && nt <= b.t) {
        const span = b.t - a.t;
        if (span <= 1e-9) return b.v;
        const f = (nt - a.t) / span;
        return a.v + (b.v - a.v) * f;
      }
    }
    return pts[pts.length - 1].v;
  }

  /* ── Expression lanes <-> the engine's MIDI controllers (midi_cc_list / midi_cc_write, engine 0.4.0+ / 0.6.0 poly_pressure) ── */
  const ENGINE_KIND = {
    bend: { kind: 'bend' },
    slide: { kind: 'cc', controller: 74 },
    pressure: { kind: 'pressure' },
    poly_pressure: { kind: 'poly_pressure' },
  };
  function laneOfList(l) {
    if (!l) return null;
    if (l.kind === 'bend') return 'bend';
    if (l.kind === 'pressure') return 'pressure';
    if (l.kind === 'poly_pressure' || l.kind === 'poly_aftertouch') return 'poly_pressure';
    if (l.kind === 'cc' && Number(l.controller) === 74) return 'slide';
    return null;
  }
  function toEngineValue(laneId, v, bendRange) {
    if (laneId === 'bend') {
      const r = bendRange > 0 ? bendRange : 48;
      return clamp(Math.round((Number(v) || 0) / r * 8192), -8192, 8191);
    }
    return clamp(Math.round(Number(v) || 0), 0, 127);
  }
  function fromEngineValue(laneId, v, bendRange) {
    if (laneId === 'bend') {
      const r = bendRange > 0 ? bendRange : 48;
      return clamp(Math.round((Number(v) || 0) / 8192 * r * 100) / 100, -48, 48);
    }
    return clamp(Number(v) || 0, 0, 127);
  }
  /* the engine's midi_cc_write arguments for one note's lane (its whole span is replaced, so removed points go too) */
  function laneWriteArgs(regionId, note, laneId, pts, bendRange) {
    const k = ENGINE_KIND[laneId];
    if (!k || !note) return null;
    const t0 = Math.max(0, Number(note.t) || 0), len = Math.max(MIN_LEN, Number(note.len) || MIN_LEN);
    const args = {
      region_id: String(regionId),
      channel: clamp(Math.round(num(note.channel, 1)), 1, 16),
      kind: k.kind,
      points: (pts || []).map((p) => ({ beat: Math.round((t0 + clamp(Number(p.t) || 0, 0, 1) * len) * 1e6) / 1e6, value: toEngineValue(laneId, p.v, bendRange) })),
      mode: 'replace-range',
      start_beats: t0,
      end_beats: Math.round((t0 + len) * 1e6) / 1e6,
    };
    if (k.controller != null) args.controller = k.controller;
    if (laneId === 'poly_pressure') args.note = clamp(Math.round(Number(note.pitch) || 60), MIN_PITCH, MAX_PITCH);
    return args;
  }
  /* put a midi_cc_list answer on the notes as their lanes (points inside each note's span, on its channel) */
  function applyEngineLists(notes, res, bendRange) {
    const lists = res && Array.isArray(res.lists) ? res.lists : [];
    (notes || []).forEach((n) => {
      const ch = typeof n.channel === 'number' ? n.channel : 1;
      const t0 = Number(n.t) || 0, len = Math.max(MIN_LEN, Number(n.len) || MIN_LEN);
      let mpe = null;
      lists.forEach((l) => {
        const lane = laneOfList(l);
        if (!lane || Number(l.channel) !== ch || !Array.isArray(l.points)) return;
        if (lane === 'poly_pressure' && l.note != null && Number(l.note) !== Math.round(n.pitch)) return;
        const pts = l.points
          .filter((p) => Number(p.beat) >= t0 - 1e-6 && Number(p.beat) <= t0 + len + 1e-6)
          .map((p) => ({ t: clamp((Number(p.beat) - t0) / len, 0, 1), v: fromEngineValue(lane, p.value, bendRange) }));
        if (!pts.length) return;
        mpe = mpe || { bend: [], slide: [], pressure: [] };
        mpe[lane] = pts.sort((a, b) => a.t - b.t);
      });
      if (mpe) n.mpe = mpe;
      else if (n.mpe) delete n.mpe;
    });
    return notes;
  }

  /* ── Multi-Clip Ghost Notes ── */
  function normalizeGhostClips(clips, activeClipId) {
    if (!Array.isArray(clips)) return [];
    const out = [];
    for (let i = 0; i < clips.length; i++) {
      const item = clips[i];
      if (!item || typeof item !== 'object') continue;
      const cid = item.clipId != null ? String(item.clipId) : (item.id != null ? String(item.id) : '');
      if (activeClipId && cid && cid === String(activeClipId)) continue;
      const notes = Array.isArray(item.notes) ? item.notes : [];
      out.push({
        clipId: cid,
        trackId: item.trackId != null ? String(item.trackId) : '',
        name: item.name || item.clipName || cid || 'MIDI Clip',
        trackName: item.trackName || '',
        color: item.color || '#7c9eb2',
        start: typeof item.start === 'number' ? item.start : null,
        notes: notes.map((n) => ({
          noteId: n.noteId != null ? String(n.noteId) : '',
          t: Number(n.t) || 0,
          len: Math.max(MIN_LEN, Number(n.len) || 0.25),
          pitch: clamp(Math.round(Number(n.pitch) || 60), MIN_PITCH, MAX_PITCH),
          vel: clamp(Math.round(n.vel != null ? Number(n.vel) : 100), 1, 127),
        })),
      });
    }
    return out;
  }

  function hitTestGhostNote(ghostClips, activeClip, x, y, view) {
    if (!Array.isArray(ghostClips) || !ghostClips.length || !view) return null;
    const activeStart = activeClip && typeof activeClip.start === 'number' ? activeClip.start : null;
    for (let ci = ghostClips.length - 1; ci >= 0; ci--) {
      const gc = ghostClips[ci];
      if (activeClip && gc.clipId && gc.clipId === String(activeClip.id)) continue;
      const beatShift = (activeStart != null && gc.start != null) ? (HX.noteLen ? HX.noteLen(activeStart, gc.start - activeStart) : gc.start - activeStart) : 0;
      for (let ni = gc.notes.length - 1; ni >= 0; ni--) {
        const n = gc.notes[ni];
        const nx = view.xOfBeat(n.t + beatShift);
        const nw = Math.max(6, n.len * view.zoom);
        const ny = view.yOfPitch(n.pitch);
        if (x >= nx && x <= nx + nw && y >= ny && y <= ny + view.rowH) {
          return { ghostClip: gc, note: n };
        }
      }
    }
    return null;
  }

  /* ── On-Note Pitch-Bend Curve Overlay (Live 12 MPE visual feedback) ── */
  function drawOnNotePitchBend(ctx, note, rect, rowH, color) {
    if (!ctx || !note || !note.mpe || !Array.isArray(note.mpe.bend) || !note.mpe.bend.length) return false;
    const pts = note.mpe.bend;
    const midY = rect.y + (rowH - 2) * 0.5;
    if (ctx.save) ctx.save();
    if (ctx.beginPath && ctx.moveTo && ctx.lineTo && ctx.stroke) {
      ctx.strokeStyle = color || '#ffffff';
      ctx.lineWidth = 1.6;
      ctx.globalAlpha = 0.92;
      ctx.beginPath();
      for (let i = 0; i < pts.length; i++) {
        const px = rect.x + clamp(pts[i].t, 0, 1) * rect.w;
        const py = midY - (Number(pts[i].v) || 0) * rowH;
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.stroke();
    }
    ctx.fillStyle = color || '#ffffff';
    for (let i = 0; i < pts.length; i++) {
      const px = rect.x + clamp(pts[i].t, 0, 1) * rect.w;
      const py = midY - (Number(pts[i].v) || 0) * rowH;
      if (ctx.beginPath && ctx.arc && ctx.fill) {
        ctx.beginPath();
        ctx.arc(px, py, 2.2, 0, Math.PI * 2);
        ctx.fill();
      } else if (ctx.fillRect) {
        ctx.fillRect(px - 2, py - 2, 4, 4);
      }
    }
    if (ctx.restore) ctx.restore();
    return true;
  }

  function drawGhostNotes(ctx, ghostClips, activeClip, view) {
    if (!ctx || !Array.isArray(ghostClips) || !ghostClips.length) return 0;
    const activeStart = activeClip && typeof activeClip.start === 'number' ? activeClip.start : null;
    const xOfBeat = view.xOfBeat;
    const yOfPitch = view.yOfPitch;
    const zoom = view.zoom;
    const rowH = view.rowH;
    const gw = view.gw;
    const gh = view.gh;
    let drawn = 0;

    for (let ci = 0; ci < ghostClips.length; ci++) {
      const gc = ghostClips[ci];
      if (activeClip && gc.clipId && gc.clipId === String(activeClip.id)) continue;
      const beatShift = (activeStart != null && gc.start != null) ? (HX.noteLen ? HX.noteLen(activeStart, gc.start - activeStart) : gc.start - activeStart) : 0;
      const color = gc.color || '#7c9eb2';
      for (let ni = 0; ni < gc.notes.length; ni++) {
        const n = gc.notes[ni];
        const nx = xOfBeat(n.t + beatShift);
        const nw = Math.max(4, n.len * zoom - 1);
        const ny = yOfPitch(n.pitch) + 1;
        if (nx + nw < 0 || nx > gw || ny + rowH < 0 || ny > gh) continue;
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.24;
        ctx.fillRect(nx, ny, nw, rowH - 2);
        ctx.strokeStyle = color;
        ctx.globalAlpha = 0.45;
        ctx.lineWidth = 1;
        ctx.strokeRect(nx + 0.5, ny + 0.5, Math.max(2, nw - 1), rowH - 3);
        drawn++;
      }
    }
    ctx.globalAlpha = 1;
    return drawn;
  }

  /* ── Velocity Deviation (±velRange) ── */
  function resolveVelocity(note, rng) {
    const base = clamp(Math.round(num(note && note.vel, 100)), 1, 127);
    const range = clamp(Math.round(num(note && note.velRange, 0)), 0, 127);
    if (!range) return base;
    const r = typeof rng === 'function' ? rng() : Math.random();
    const delta = Math.round((r * 2 - 1) * range);
    return clamp(base + delta, 1, 127);
  }

  function cloneNoteFull(n) {
    // Good values pass through untouched; a missing or non-numeric start,
    // length, pitch or velocity gets a safe one so the note tools below never
    // do their maths on NaN (and never loop on a pitch outside 0-127).
    const out = {
      noteId: n.noteId != null ? String(n.noteId) : '',
      t: num(n.t, 0),
      len: num(n.len, 0.25),
      pitch: clamp(Math.round(num(n.pitch, 60)), MIN_PITCH, MAX_PITCH),
      vel: n.vel == null ? n.vel : clamp(num(n.vel, 100), 0, 127),
      channel: typeof n.channel === 'number' && Number.isFinite(n.channel) ? n.channel : 1,
    };
    if (typeof n.probability === 'number' && !isNaN(n.probability)) {
      out.probability = clamp(Math.round(n.probability), 0, 100);
    }
    if (n.velRange != null && n.velRange > 0) out.velRange = clamp(Math.round(Number(n.velRange)), 0, 127);
    if (typeof n.releaseVelocity === 'number' && !isNaN(n.releaseVelocity)) {
      out.releaseVelocity = clamp(Math.round(n.releaseVelocity), 0, 127);
    }
    if (n.mpe) out.mpe = cloneMpe(n.mpe);
    return out;
  }

  function targetIndices(notes, selectedIds) {
    const hasSel = selectedIds && selectedIds.size > 0;
    const out = [];
    for (let i = 0; i < notes.length; i++) {
      if (!hasSel || selectedIds.has(notes[i].noteId)) out.push(i);
    }
    return out;
  }

  function setVelocityDeviation(notes, range, opts) {
    const o = opts || {};
    const list = (notes || []).map(cloneNoteFull);
    const idxs = targetIndices(list, o.selectedIds);
    const r = clamp(Math.round(Number(range) || 0), 0, 127);
    const edits = [];
    for (let i = 0; i < idxs.length; i++) {
      const n = list[idxs[i]];
      if (r > 0) n.velRange = r;
      else delete n.velRange;
      if (n.noteId) edits.push({ noteId: n.noteId, velocity: n.vel, velRange: r, vel_range: r });
    }
    return { kind: 'edit', label: 'Velocity deviation', edits, afterNotes: list };
  }

  function setReleaseVelocity(notes, value, opts) {
    const o = opts || {};
    const list = (notes || []).map(cloneNoteFull);
    const idxs = targetIndices(list, o.selectedIds);
    const v = clamp(Math.round(num(value, 64)), 0, 127);
    const edits = [];
    for (let i = 0; i < idxs.length; i++) {
      const n = list[idxs[i]];
      n.releaseVelocity = v;
      if (n.noteId) edits.push({ noteId: n.noteId, release_velocity: v, releaseVelocity: v });
    }
    return { kind: 'edit', label: 'Edit release velocity', edits, afterNotes: list };
  }

  function _resolveScale() {
    const sk = (typeof HX.getSongKey === 'function' ? HX.getSongKey() : null) || { root: 0, scaleId: 'major' };
    const sid = (sk.scaleId && sk.scaleId !== 'none') ? sk.scaleId : 'major';
    let intervals = [0, 2, 4, 5, 7, 9, 11];
    if (HX.midiTools && HX.midiTools.SCALES && HX.midiTools.SCALES[sid]) {
      const e = HX.midiTools.SCALES[sid];
      intervals = Array.isArray(e) ? e : (Array.isArray(e.intervals) ? e.intervals : (Array.isArray(e.notes) ? e.notes : intervals));
    }
    return { root: ((Number(sk.root) || 0) % 12 + 12) % 12, intervals };
  }

  function _snapToScale(pitch, sc) {
    const p = clamp(Math.round(pitch), MIN_PITCH, MAX_PITCH);
    const iv = sc.intervals;
    const r = sc.root;
    const pc = ((p - r) % 12 + 12) % 12;
    if (iv.includes(pc)) return p;
    for (let d = 1; d <= 6; d++) {
      if (p - d >= MIN_PITCH && iv.includes(((p - d - r) % 12 + 12) % 12)) return p - d;
      if (p + d <= MAX_PITCH && iv.includes(((p + d - r) % 12 + 12) % 12)) return p + d;
    }
    return p;
  }

  function _stepInScale(pitch, steps, sc) {
    const snapped = _snapToScale(pitch, sc);
    if (!steps) return snapped;
    const iv = sc.intervals;
    const rel = snapped - sc.root;
    const oct = Math.floor(rel / 12);
    const pc = ((rel % 12) + 12) % 12;
    const idx = Math.max(0, iv.indexOf(pc));
    const tot = oct * iv.length + idx + Math.round(steps);
    const nOct = Math.floor(tot / iv.length);
    const nDeg = ((tot % iv.length) + iv.length) % iv.length;
    return clamp(sc.root + nOct * 12 + iv[nDeg], MIN_PITCH, MAX_PITCH);
  }

  /* ── Live 12 MIDI Transforms: Ornament, Span, Connect, Glissando ── */
  function ornament(notes, opts) {
    const o = opts || {};
    const list = (notes || []).map(cloneNoteFull);
    const idxs = targetIndices(list, o.selectedIds);
    const offsetBeats = Math.max(MIN_LEN, num(o.offsetBeats, 0.0625));
    const lenBeats = Math.max(MIN_LEN, num(o.lenBeats, offsetBeats));
    const pitchOffset = Math.round(num(o.pitchOffset, 0));
    const velScale = clamp(num(o.velScale, 0.65), 0.1, 1.5);
    const hits = clamp(Math.round(num(o.flamHits, 1)), 1, 4);
    const useScale = !!o.useScale;
    const trill = !!o.trill;
    const sc = useScale ? _resolveScale() : null;
    const added = [];
    for (let i = 0; i < idxs.length; i++) {
      const src = list[idxs[i]];
      for (let hIdx = 0; hIdx < hits; hIdx++) {
        const mult = hits - hIdx;
        const graceT = Math.max(0, src.t - offsetBeats * mult);
        const stepOff = trill ? ((hIdx % 2 === 0) ? (pitchOffset || 1) : 0) : pitchOffset;
        const gracePitch = useScale
          ? _stepInScale(src.pitch, stepOff, sc)
          : clamp(src.pitch + stepOff, MIN_PITCH, MAX_PITCH);
        const ramp = hits > 1 ? (0.55 + 0.45 * ((hIdx + 1) / hits)) : 1;
        const graceVel = clamp(Math.round((src.vel != null ? src.vel : 100) * velScale * ramp), 1, 127);
        const graceLen = Math.max(MIN_LEN, Math.min(lenBeats, Math.max(MIN_LEN, offsetBeats)));
        added.push({
          noteId: 'orn_' + Date.now() + '_' + (++genSeq) + '_' + i + '_' + hIdx,
          t: graceT,
          len: graceLen,
          pitch: gracePitch,
          vel: graceVel,
          channel: typeof src.channel === 'number' ? src.channel : 1,
        });
      }
    }
    const afterNotes = list.concat(added).sort((a, b) => a.t - b.t || a.pitch - b.pitch);
    return { kind: 'add', label: trill ? 'Ornament (Trill)' : 'Ornament', added, afterNotes };
  }

  function span(notes, opts) {
    const o = opts || {};
    const list = (notes || []).map(cloneNoteFull);
    const idxs = targetIndices(list, o.selectedIds);
    const mode = String(o.mode || 'stretch').toLowerCase();
    const factor = clamp(num(o.factor, 1.5), 0.05, 16);
    const targetLen = Math.max(MIN_LEN, num(o.targetBeats, 0.5));
    const deltaBeats = num(o.offsetBeats, 0);
    const variation = clamp(num(o.variation, 0), 0, 1);
    const sorted = idxs.slice().sort((a, b) => list[a].t - list[b].t || list[a].pitch - list[b].pitch);
    const edits = [];
    // Legato: `sorted` is in time order, so the next later start only ever
    // moves forward: one pass instead of a fresh scan (and copy) per note.
    let nextPos = 0;
    for (let si = 0; si < sorted.length; si++) {
      const n = list[sorted[si]];
      let newLen = n.len;
      if (mode === 'tenuto') {
        newLen = targetLen;
      } else if (mode === 'legato') {
        if (nextPos <= si) nextPos = si + 1;
        while (nextPos < sorted.length && !(list[sorted[nextPos]].t > n.t + 1e-6)) nextPos++;
        const nextIdx = nextPos < sorted.length ? sorted[nextPos] : null;
        newLen = nextIdx != null ? Math.max(MIN_LEN, list[nextIdx].t - n.t) : n.len;
      } else if (mode === 'offset') {
        newLen = Math.max(MIN_LEN, n.len + deltaBeats);
      } else {
        newLen = Math.max(MIN_LEN, n.len * factor);
      }
      if (variation > 0) {
        const hash = Math.sin((si + 1) * 12.9898 + n.pitch * 78.233) * 43758.5453;
        const r = (hash - Math.floor(hash)) * 2 - 1;
        newLen = Math.max(MIN_LEN, newLen * (1 + r * variation * 0.5));
      }
      if (Math.abs(newLen - n.len) > 1e-9) {
        n.len = newLen;
        if (n.noteId) edits.push({ noteId: n.noteId, lengthBeats: newLen });
      }
    }
    return { kind: 'edit', label: 'Span', edits, afterNotes: list };
  }

  function connect(notes, opts) {
    const o = opts || {};
    const list = (notes || []).map(cloneNoteFull);
    const idxs = targetIndices(list, o.selectedIds);
    const maxGap = o.maxGapBeats != null ? Math.max(0, num(o.maxGapBeats, Infinity)) : Infinity;
    const samePitchOnly = !!o.samePitchOnly;
    const passingNotes = !!o.passingNotes;
    const rate = Math.max(MIN_LEN, num(o.rate, 0.25));
    const density = clamp(num(o.density, 1), 0.1, 1);
    const sc = (o.useScale !== false) ? _resolveScale() : null;
    const sorted = idxs.slice().sort((a, b) => list[a].t - list[b].t || list[a].pitch - list[b].pitch);
    const edits = [];
    const added = [];
    for (let i = 0; i < sorted.length - 1; i++) {
      const cur = list[sorted[i]];
      let next = null;
      for (let j = i + 1; j < sorted.length; j++) {
        const cand = list[sorted[j]];
        if (cand.t <= cur.t + 1e-9) continue;
        if (samePitchOnly && cand.pitch !== cur.pitch) continue;
        next = cand;
        break;
      }
      if (!next) continue;
      const gapStart = cur.t + cur.len;
      const gap = next.t - gapStart;
      if (gap > 1e-9 && gap <= maxGap) {
        if (passingNotes) {
          if (gap >= rate * 0.99) {
            const steps = Math.max(1, Math.min(MAX_STEPS_PER_GAP, Math.floor(gap / rate)));
            for (let k = 0; k < steps && added.length < MAX_ADDED_NOTES; k++) {
              if (density < 1 && ((k + i) % Math.max(1, Math.round(1 / density))) !== 0) continue;
              const frac = (k + 1) / (steps + 1);
              const rawPitch = Math.round(cur.pitch + (next.pitch - cur.pitch) * frac);
              const pitch = sc ? _snapToScale(rawPitch, sc) : clamp(rawPitch, MIN_PITCH, MAX_PITCH);
              const vel = clamp(Math.round(((cur.vel || 96) + (next.vel || 96)) * 0.45), 1, 127);
              added.push({
                noteId: 'conn_' + Date.now() + '_' + (++genSeq) + '_' + i + '_' + k,
                t: Number((gapStart + k * rate).toFixed(6)),
                len: Math.max(MIN_LEN, Math.min(rate * 0.95, next.t - (gapStart + k * rate))),
                pitch,
                vel,
                channel: typeof cur.channel === 'number' ? cur.channel : 1,
              });
            }
          }
        } else {
          const newLen = Math.max(MIN_LEN, next.t - cur.t);
          cur.len = newLen;
          if (cur.noteId) edits.push({ noteId: cur.noteId, lengthBeats: newLen });
        }
      }
    }
    if (passingNotes) {
      const afterNotes = list.concat(added).sort((a, b) => a.t - b.t || a.pitch - b.pitch);
      return { kind: 'add', label: 'Connect (Passing Notes)', added, afterNotes };
    }
    return { kind: 'edit', label: 'Connect', edits, afterNotes: list };
  }

  function glissando(notes, opts) {
    const o = opts || {};
    const list = (notes || []).map(cloneNoteFull);
    const idxs = targetIndices(list, o.selectedIds);
    const useScale = o.useScale !== false;
    const sc = useScale ? _resolveScale() : null;
    const rate = Math.max(MIN_LEN, num(o.rate, 0.125));
    const sorted = idxs.slice().sort((a, b) => list[a].t - list[b].t || list[a].pitch - list[b].pitch);
    const added = [];
    for (let i = 0; i < sorted.length - 1; i++) {
      const a = list[sorted[i]];
      const b = list[sorted[i + 1]];
      if (b.t <= a.t + MIN_LEN || a.pitch === b.pitch) continue;
      const spanBeats = b.t - a.t;
      const dir = b.pitch > a.pitch ? 1 : -1;
      const pitches = [];
      let p = a.pitch;
      // The step count is bounded as well as the pitch list, so a step that
      // cannot move (top or bottom of the keyboard) can never spin forever.
      for (let guard = 0; guard < 256 && p !== b.pitch && pitches.length < 48; guard++) {
        const stepped = useScale ? _stepInScale(p, dir, sc) : clamp(p + dir, MIN_PITCH, MAX_PITCH);
        if (!Number.isFinite(stepped) || stepped === p) break;
        p = stepped;
        if ((dir > 0 && p >= b.pitch) || (dir < 0 && p <= b.pitch)) break;
        if (!pitches.length || pitches[pitches.length - 1] !== p) pitches.push(p);
      }
      if (!pitches.length) continue;
      const stepDur = Math.max(MIN_LEN, Math.min(rate, spanBeats / (pitches.length + 1)));
      for (let k = 0; k < pitches.length; k++) {
        const frac = (k + 1) / (pitches.length + 1);
        const t = Number((a.t + frac * spanBeats).toFixed(6));
        const vel = clamp(Math.round((a.vel || 90) + ((b.vel || 90) - (a.vel || 90)) * frac), 1, 127);
        added.push({
          noteId: 'gliss_' + Date.now() + '_' + (++genSeq) + '_' + i + '_' + k,
          t,
          len: Math.max(MIN_LEN, stepDur * 0.95),
          pitch: pitches[k],
          vel,
          channel: typeof a.channel === 'number' ? a.channel : 1,
        });
      }
    }
    const afterNotes = list.concat(added).sort((a, b) => a.t - b.t || a.pitch - b.pitch);
    return { kind: 'add', label: 'Glissando', added, afterNotes };
  }

  /* ── Expression Lane Backdrop: quartile shading, hairlines, beat/bar grid & scale ticks ── */
  function laneScaleLabels(laneId, spec) {
    if (laneId === 'bend' || (spec && spec.min < 0 && spec.max > 0)) {
      const hi = spec && spec.max != null ? spec.max : 48;
      const lo = spec && spec.min != null ? spec.min : -48;
      return ['+' + hi, '0', String(lo)];
    }
    if (laneId === 'chance' || (spec && spec.unit === '%')) {
      return ['100%', '50%', '0%'];
    }
    return ['127', '64', '0'];
  }

  function drawLaneGrid(ctx, w, ch, pad, plotH, data, laneId, spec) {
    const bg0 = (HX.css && HX.css('--bg0')) || '#18181b';
    const grid1 = (HX.css && HX.css('--grid1')) || '#2c2c34';
    const grid2 = (HX.css && HX.css('--grid2')) || grid1;
    const tx2 = (HX.css && HX.css('--tx2')) || '#a1a1aa';
    const mono = (HX.css && HX.css('--mono')) || 'monospace';
    const dsP = (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset) || {};
    const themeId = dsP.theme || 'dark';
    const isLight = (themeId === 'light' || themeId === 'paper') && (!dsP.emulator || dsP.emulator === 'default');

    ctx.fillStyle = bg0;
    ctx.fillRect(0, 0, w, ch);

    /* Alternating horizontal quartile shading bands (top 25% and 50–75% band) */
    const qH = plotH / 4;
    ctx.fillStyle = isLight ? 'rgba(0,0,0,0.025)' : 'rgba(255,255,255,0.025)';
    ctx.fillRect(0, pad, w, qH);
    ctx.fillRect(0, pad + qH * 2, w, qH);

    /* Subtle vertical bar/beat grid lines synced to data.xOfBeat */
    if (data && typeof data.xOfBeat === 'function') {
      // Bar length in quarter-note beats: 6/8 is 3 beats long, not 6.
      const sig = (HX.S && HX.S.session && (HX.S.session.meter || HX.S.session.sig)) || [4, 4];
      const sigNum = Math.max(1, Number(sig[0]) || 4);
      const sigDen = Math.max(1, Number(sig[1]) || 4);
      const bpb = Math.max(0.25, (sigNum * 4) / sigDen);
      const pxPerBeat = Math.abs(data.xOfBeat(1) - data.xOfBeat(0)) || data.zoom || 48;
      const step = pxPerBeat >= 28 ? 1 : (pxPerBeat >= 12 ? 2 : bpb);
      const b0 = typeof data.beatOfX === 'function' ? Math.floor(data.beatOfX(0)) : 0;
      const b1 = typeof data.beatOfX === 'function'
        ? Math.ceil(data.beatOfX(w))
        : Math.ceil(b0 + w / Math.max(1, pxPerBeat));
      const startBeat = Math.max(0, Math.floor(b0 / step) * step);
      let count = 0;
      for (let b = startBeat; b <= b1 && count < 512; b += step, count++) {
        const bx = Math.round(data.xOfBeat(b));
        if (bx < 0 || bx > w) continue;
        const isBar = Math.abs(b / bpb - Math.round(b / bpb)) < 1e-6;
        ctx.fillStyle = isBar ? grid2 : grid1;
        ctx.globalAlpha = isBar ? (isLight ? 0.55 : 0.6) : (isLight ? 0.28 : 0.32);
        ctx.fillRect(bx, 0, 1, ch);
      }
      ctx.globalAlpha = 1;
    }

    /* Crisp 25% / 50% / 75% horizontal hairline guides */
    const y25 = Math.round(pad + plotH * 0.25);
    const y50 = Math.round(pad + plotH * 0.5);
    const y75 = Math.round(pad + plotH * 0.75);
    ctx.fillStyle = grid1;
    ctx.globalAlpha = isLight ? 0.45 : 0.5;
    ctx.fillRect(0, y25, w, 1);
    ctx.fillRect(0, y75, w, 1);
    ctx.globalAlpha = 1;

    const bipolar = laneId === 'bend' || !!(spec && spec.min < 0 && spec.max > 0);
    if (bipolar) {
      if (ctx.save) ctx.save();
      ctx.strokeStyle = isLight ? 'rgba(0,0,0,0.34)' : 'rgba(255,255,255,0.28)';
      ctx.lineWidth = 1;
      if (ctx.setLineDash) ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(0, y50 + 0.5);
      ctx.lineTo(w, y50 + 0.5);
      ctx.stroke();
      if (ctx.setLineDash) ctx.setLineDash([]);
      if (ctx.restore) ctx.restore();
    } else {
      ctx.fillStyle = grid1;
      ctx.globalAlpha = isLight ? 0.7 : 0.78;
      ctx.fillRect(0, y50, w, 1);
      ctx.globalAlpha = 1;
    }

    /* Crisp left-edge scale tick labels (10.5px monospace, muted alpha so stalks stay legible) */
    const [topLbl, midLbl, botLbl] = laneScaleLabels(laneId, spec);
    ctx.fillStyle = tx2;
    ctx.globalAlpha = isLight ? 0.62 : 0.52;
    ctx.font = '10.5px ' + mono;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillText(topLbl, 4, Math.max(10, pad + 7));
    if (ch >= 42) ctx.fillText(midLbl, 4, y50 + 3.5);
    ctx.fillText(botLbl, 4, Math.min(ch - 2, pad + plotH + 1));
    ctx.globalAlpha = 1;
  }

  /* ── Expression Lanes UI (mounted below the Piano Roll body) ── */
  function mountExpressionLanes(container, opts) {
    const h = HX.h;
    if (!container || !h) return null;
    const o = opts || {};
    const laneState = {
      activeLane: o.initialLane && LANE_MAP[o.initialLane] ? o.initialLane : 'velocity',
      canvas: null,
      tabs: {},
    };

    const tabEls = ALL_LANES.map((lane) => {
      const btn = h('button.pr-lane-tab', {
        type: 'button',
        role: 'tab',
        'data-lane': lane.id,
        'aria-selected': lane.id === laneState.activeLane ? 'true' : 'false',
        onclick: () => setLane(lane.id),
      }, lane.label);
      laneState.tabs[lane.id] = btn;
      return btn;
    });

    const tabBar = h('div.pr-lane-tabs', { role: 'tablist', 'aria-label': 'MPE Expression Lanes' }, ...tabEls);
    const cv = h('canvas.pr-lane-cv');
    const wrap = h('div.pr-lanes', { role: 'region', 'aria-label': 'Expression lane editor' }, tabBar, cv);
    laneState.canvas = cv;

    function setLane(id) {
      if (!LANE_MAP[id]) return;
      laneState.activeLane = id;
      ALL_LANES.forEach((l) => {
        if (laneState.tabs[l.id]) {
          laneState.tabs[l.id].setAttribute('aria-selected', l.id === id ? 'true' : 'false');
        }
      });
      if (o.onLaneChange) o.onLaneChange(id);
      drawLane();
    }

    function drawLane() {
      if (!cv || !o.getContextData) return;
      const data = o.getContextData();
      if (!data || !data.clip) return;
      const w = cv.clientWidth || 400;
      const ch = cv.clientHeight || 56;
      const ctx = HX.fitCanvas ? HX.fitCanvas(cv, w, ch) : cv.getContext('2d');
      if (!ctx) return;

      const acc = data.color || '#8eaab8';
      const tx0 = (HX.css && HX.css('--tx0')) || '#f4f4f5';
      const spec = laneSpec(laneState.activeLane);

      const notes = data.clip.notes || [];
      const pad = 6;
      const plotH = Math.max(8, ch - pad * 2);
      const yOfVal = (v) => pad + (1 - (clamp(v, spec.min, spec.max) - spec.min) / (spec.max - spec.min)) * plotH;

      drawLaneGrid(ctx, w, ch, pad, plotH, data, laneState.activeLane, spec);

      for (let i = 0; i < notes.length; i++) {
        const n = notes[i];
        const nx = data.xOfBeat(n.t);
        const nw = Math.max(4, n.len * data.zoom - 1);
        if (nx + nw < 0 || nx > w) continue;
        const sel = data.selected && data.selected.has(n.noteId);

        if (laneState.activeLane === 'velocity') {
          const yv = yOfVal(n.vel != null ? n.vel : 100);
          ctx.fillStyle = acc;
          ctx.globalAlpha = sel ? 1 : 0.75;
          ctx.fillRect(nx, yv, 2, ch - pad - yv);
          ctx.fillRect(nx - 2, yv - 2, 6, 4);
          if (n.velRange > 0) {
            const yHi = yOfVal((n.vel != null ? n.vel : 100) + n.velRange);
            const yLo = yOfVal((n.vel != null ? n.vel : 100) - n.velRange);
            ctx.globalAlpha = 0.25;
            ctx.fillRect(nx - 3, yHi, 8, Math.max(2, yLo - yHi));
          }
          ctx.globalAlpha = 1;
        } else if (laneState.activeLane === 'release_vel') {
          const rv = n.releaseVelocity != null ? n.releaseVelocity : 64;
          const yv = yOfVal(rv);
          const rx = nx + nw;
          ctx.fillStyle = sel ? tx0 : acc;
          ctx.globalAlpha = sel ? 1 : 0.78;
          ctx.fillRect(rx - 1, yv, 2, ch - pad - yv);
          ctx.fillRect(rx - 3, yv - 2.5, 6, 5);
          ctx.globalAlpha = 1;
        } else {
          const pts = (n.mpe && Array.isArray(n.mpe[laneState.activeLane])) ? n.mpe[laneState.activeLane] : [];
          ctx.strokeStyle = sel ? tx0 : acc;
          ctx.lineWidth = sel ? 1.8 : 1.2;
          ctx.beginPath();
          if (!pts.length) {
            const yDef = yOfVal(spec.def);
            ctx.moveTo(nx, yDef);
            ctx.lineTo(nx + nw, yDef);
          } else {
            for (let pi = 0; pi < pts.length; pi++) {
              const px = nx + pts[pi].t * nw;
              const py = yOfVal(pts[pi].v);
              if (pi === 0) ctx.moveTo(px, py);
              else ctx.lineTo(px, py);
            }
          }
          ctx.stroke();
          ctx.fillStyle = sel ? tx0 : acc;
          for (let pi = 0; pi < pts.length; pi++) {
            const px = nx + pts[pi].t * nw;
            const py = yOfVal(pts[pi].v);
            ctx.fillRect(px - 3, py - 3, 6, 6);
          }
        }
      }
    }

    function hitBreakpoint(notes, laneId, x, y, data, yOfVal) {
      let best = null;
      let bestDist = 9;
      for (let i = notes.length - 1; i >= 0; i--) {
        const n = notes[i];
        const pts = (n.mpe && Array.isArray(n.mpe[laneId])) ? n.mpe[laneId] : [];
        if (!pts.length) continue;
        const nx = data.xOfBeat(n.t);
        const nw = Math.max(4, n.len * data.zoom - 1);
        for (let pi = 0; pi < pts.length; pi++) {
          const px = nx + pts[pi].t * nw;
          const py = yOfVal(pts[pi].v);
          const d = Math.hypot(x - px, y - py);
          if (d <= bestDist) {
            bestDist = d;
            best = { note: n, index: pi, pt: pts[pi] };
          }
        }
      }
      return best;
    }

    if (cv.addEventListener) {
      cv.addEventListener('contextmenu', (e) => {
        if (!o.getContextData || isPerNoteScalarLane(laneState.activeLane)) return;
        const data = o.getContextData();
        if (!data || !data.clip) return;
        const rect = cv.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        const ch = cv.clientHeight || 56;
        const pad = 6;
        const plotH = Math.max(8, ch - pad * 2);
        const spec = laneSpec(laneState.activeLane);
        const yOfVal = (v) => pad + (1 - (clamp(v, spec.min, spec.max) - spec.min) / (spec.max - spec.min)) * plotH;
        const hitBp = hitBreakpoint(data.clip.notes || [], laneState.activeLane, x, y, data, yOfVal);
        if (!hitBp) return;
        if (e.preventDefault) e.preventDefault();
        const beforePts = getLanePoints(hitBp.note, laneState.activeLane).map((p) => ({ t: p.t, v: p.v }));
        removeLanePoint(hitBp.note, laneState.activeLane, hitBp.index);
        if (o.onMpeChange) o.onMpeChange(hitBp.note, laneState.activeLane, beforePts);
        drawLane();
      });

      // The breakpoint drag in progress, if any (ended before a new one starts).
      let endActiveDrag = null;

      cv.addEventListener('pointerdown', (e) => {
        if (e.button !== 0 || !o.getContextData) return;
        if (endActiveDrag) endActiveDrag();
        const data = o.getContextData();
        if (!data || !data.clip) return;
        const rect = cv.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        const ch = cv.clientHeight || 56;
        const pad = 6;
        const plotH = Math.max(8, ch - pad * 2);
        const spec = laneSpec(laneState.activeLane);
        const yOfVal = (v) => pad + (1 - (clamp(v, spec.min, spec.max) - spec.min) / (spec.max - spec.min)) * plotH;
        const valFromY = (py) => spec.min + clamp(1 - (py - pad) / plotH, 0, 1) * (spec.max - spec.min);
        const val = valFromY(y);
        const beat = data.beatOfX(x);
        const notes = data.clip.notes || [];

        if (laneState.activeLane === 'velocity' || laneState.activeLane === 'release_vel') {
          let hit = null;
          if (laneState.activeLane === 'release_vel') {
            let bestD = Math.max(0.15, 12 / Math.max(16, data.zoom || 48));
            for (let i = notes.length - 1; i >= 0; i--) {
              const d = Math.abs((notes[i].t + notes[i].len) - beat);
              if (d <= bestD) { bestD = d; hit = notes[i]; }
            }
          }
          if (!hit) {
            for (let i = notes.length - 1; i >= 0; i--) {
              const n = notes[i];
              if (beat >= n.t && beat <= n.t + n.len) { hit = n; break; }
            }
          }
          if (!hit) return;
          if (laneState.activeLane === 'velocity') {
            if (o.onVelocitySet) o.onVelocitySet(hit, Math.round(val));
          } else {
            const rv = clamp(Math.round(val), 0, 127);
            hit.releaseVelocity = rv;
            if (o.onReleaseVelSet) o.onReleaseVelSet(hit, rv);
            drawLane();
          }
          return;
        }

        const laneId = laneState.activeLane;
        const hitBp = hitBreakpoint(notes, laneId, x, y, data, yOfVal);
        let targetNote = hitBp ? hitBp.note : null;
        if (!targetNote) {
          for (let i = notes.length - 1; i >= 0; i--) {
            const n = notes[i];
            if (beat >= n.t && beat <= n.t + n.len) { targetNote = n; break; }
          }
        }
        if (!targetNote) return;

        const beforePts = getLanePoints(targetNote, laneId).map((p) => ({ t: p.t, v: p.v }));
        let activePt = hitBp ? hitBp.pt : null;
        if (!activePt) {
          const relT = clamp((beat - targetNote.t) / Math.max(MIN_LEN, targetNote.len), 0, 1);
          activePt = setLanePoint(targetNote, laneId, relT, Math.round(val * 10) / 10);
        }
        drawLane();

        let dragged = false;
        let finished = false;
        const onMove = (ev) => {
          // The button came up without a pointerup reaching the lane (released
          // outside the window, capture lost): end the drag instead of letting
          // plain hovering keep moving the point.
          if (ev.pointerType === 'mouse' && ev.buttons === 0) { finish(); return; }
          const r = cv.getBoundingClientRect();
          const mx = ev.clientX - r.left;
          const my = ev.clientY - r.top;
          const mb = data.beatOfX(mx);
          const mv = Math.round(valFromY(my) * 10) / 10;
          const nextT = (mb - targetNote.t) / Math.max(MIN_LEN, targetNote.len);
          if (!Number.isFinite(nextT) || !Number.isFinite(mv)) return;
          activePt.t = clamp(nextT, 0, 1);
          activePt.v = clamp(mv, spec.min, spec.max);
          getLanePoints(targetNote, laneId).sort((a, b) => a.t - b.t);
          dragged = true;
          drawLane();
        };
        const unbind = () => {
          cv.removeEventListener('pointermove', onMove);
          cv.removeEventListener('pointerup', finish);
          cv.removeEventListener('pointercancel', cancel);
          cv.removeEventListener('lostpointercapture', finish);
          if (endActiveDrag === finish) endActiveDrag = null;
        };
        const finish = () => {
          if (finished) return;
          finished = true;
          unbind();
          if (o.onMpeChange) o.onMpeChange(targetNote, laneId, beforePts);
          drawLane();
        };
        const cancel = () => {
          if (finished) return;
          finished = true;
          unbind();
          const mpe = ensureNoteMpe(targetNote);
          mpe[laneId] = beforePts.map((p) => ({ t: p.t, v: p.v }));
          drawLane();
        };
        if (cv.setPointerCapture) try { cv.setPointerCapture(e.pointerId); } catch (_) {}
        cv.addEventListener('pointermove', onMove);
        cv.addEventListener('pointerup', finish);
        cv.addEventListener('pointercancel', cancel);
        cv.addEventListener('lostpointercapture', finish);
        endActiveDrag = finish;
        /* If a synthetic single pointerdown is fired without pointerup in headless tests, still keep point created; real browser commits on pointerup */
        if (!hitBp && !dragged && e && e._instantCommit) finish();
      });
    }

    container.append(wrap);
    return {
      el: wrap,
      getLane: () => laneState.activeLane,
      setLane,
      draw: drawLane,
    };
  }

  HX.prMpeMulti = {
    LANES,
    EXTRA_LANES,
    ALL_LANES,
    laneSpec,
    cloneMpe,
    ensureNoteMpe,
    getLanePoints,
    setLanePoint,
    removeLanePoint,
    clearLane,
    sampleLane,
    normalizeGhostClips,
    hitTestGhostNote,
    drawGhostNotes,
    drawOnNotePitchBend,
    resolveVelocity,
    setVelocityDeviation,
    setReleaseVelocity,
    ornament,
    span,
    connect,
    glissando,
    drawLaneGrid,
    mountExpressionLanes,
    laneWriteArgs,
    applyEngineLists,
    toEngineValue,
    fromEngineValue,
  };
})();
