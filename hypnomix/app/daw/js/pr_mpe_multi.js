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

  const LANE_MAP = {};
  LANES.forEach((l) => { LANE_MAP[l.id] = l; });

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function laneSpec(laneId) {
    return LANE_MAP[laneId] || LANE_MAP.velocity;
  }

  /* ── MPE per-note expression breakpoints ── */
  function cloneMpe(mpe) {
    if (!mpe || typeof mpe !== 'object') return { bend: [], slide: [], pressure: [] };
    const cp = (arr) => Array.isArray(arr)
      ? arr.map((pt) => ({ t: clamp(Number(pt.t) || 0, 0, 1), v: Number(pt.v) || 0 }))
      : [];
    return { bend: cp(mpe.bend), slide: cp(mpe.slide), pressure: cp(mpe.pressure) };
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
    if (!note || laneId === 'velocity' || !LANE_MAP[laneId]) return [];
    const mpe = ensureNoteMpe(note);
    return mpe[laneId];
  }

  function setLanePoint(note, laneId, t, v, eps) {
    if (!note || laneId === 'velocity' || !LANE_MAP[laneId]) return null;
    const spec = LANE_MAP[laneId];
    const nt = clamp(Number(t) || 0, 0, 1);
    const nv = clamp(Number(v), spec.min, spec.max);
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
    if (!note || laneId === 'velocity' || !LANE_MAP[laneId]) return false;
    const pts = getLanePoints(note, laneId);
    if (index < 0 || index >= pts.length) return false;
    pts.splice(index, 1);
    return true;
  }

  function clearLane(note, laneId) {
    if (!note || laneId === 'velocity' || !LANE_MAP[laneId]) return false;
    const mpe = ensureNoteMpe(note);
    mpe[laneId] = [];
    return true;
  }

  function sampleLane(note, laneId, t) {
    const spec = laneSpec(laneId);
    if (laneId === 'velocity') {
      return clamp(note && note.vel != null ? Number(note.vel) : spec.def, spec.min, spec.max);
    }
    const pts = note && note.mpe && Array.isArray(note.mpe[laneId]) ? note.mpe[laneId] : [];
    if (!pts.length) return spec.def;
    const nt = clamp(Number(t) || 0, 0, 1);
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

  /* ── Expression lanes <-> the engine's MIDI controllers (midi_cc_list / midi_cc_write, engine 0.4.0+) ──
     A note's lane is its channel's controller over the note's span: Pitch Bend = pitch bend (the lane's semitones scaled by
     the bend range, 48 on MPE member channels), Slide = CC 74, Pressure = channel pressure. On an MPE track each note has a
     member channel of its own, so the lane is the note's; on a plain track notes share channel 1 and the lane edits that
     channel's controller under the note. */
  const ENGINE_KIND = { bend: { kind: 'bend' }, slide: { kind: 'cc', controller: 74 }, pressure: { kind: 'pressure' } };
  function laneOfList(l) {
    if (!l) return null;
    if (l.kind === 'bend') return 'bend';
    if (l.kind === 'pressure') return 'pressure';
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
      channel: clamp(Math.round(typeof note.channel === 'number' ? note.channel : 1), 1, 16),
      kind: k.kind,
      points: (pts || []).map((p) => ({ beat: Math.round((t0 + clamp(Number(p.t) || 0, 0, 1) * len) * 1e6) / 1e6, value: toEngineValue(laneId, p.v, bendRange) })),
      mode: 'replace-range',
      start_beats: t0,
      end_beats: Math.round((t0 + len) * 1e6) / 1e6,
    };
    if (k.controller != null) args.controller = k.controller;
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
        color: item.color || '#7c9eb2',
        start: typeof item.start === 'number' ? item.start : null,
        notes: notes.map((n) => ({
          t: Number(n.t) || 0,
          len: Math.max(MIN_LEN, Number(n.len) || 0.25),
          pitch: clamp(Math.round(Number(n.pitch) || 60), MIN_PITCH, MAX_PITCH),
          vel: clamp(Math.round(n.vel != null ? Number(n.vel) : 100), 1, 127),
        })),
      });
    }
    return out;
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
      const beatShift = (activeStart != null && gc.start != null) ? (gc.start - activeStart) : 0;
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
    const base = clamp(Math.round(note && note.vel != null ? Number(note.vel) : 100), 1, 127);
    const range = clamp(Math.round(note && note.velRange != null ? Number(note.velRange) : 0), 0, 127);
    if (!range) return base;
    const r = typeof rng === 'function' ? rng() : Math.random();
    const delta = Math.round((r * 2 - 1) * range);
    return clamp(base + delta, 1, 127);
  }

  function cloneNoteFull(n) {
    const out = {
      noteId: n.noteId != null ? String(n.noteId) : '',
      t: n.t,
      len: n.len,
      pitch: n.pitch,
      vel: n.vel,
      channel: typeof n.channel === 'number' ? n.channel : 1,
    };
    if (n.velRange != null && n.velRange > 0) out.velRange = clamp(Math.round(Number(n.velRange)), 0, 127);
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
      if (n.noteId) edits.push({ noteId: n.noteId, velocity: n.vel, velRange: r });
    }
    return { kind: 'edit', label: 'Velocity deviation', edits, afterNotes: list };
  }

  /* ── Live 12 MIDI Transforms: Ornament, Span, Connect ── */
  function ornament(notes, opts) {
    const o = opts || {};
    const list = (notes || []).map(cloneNoteFull);
    const idxs = targetIndices(list, o.selectedIds);
    const offsetBeats = Math.max(MIN_LEN, Number(o.offsetBeats != null ? o.offsetBeats : 0.0625));
    const lenBeats = Math.max(MIN_LEN, Number(o.lenBeats != null ? o.lenBeats : offsetBeats));
    const pitchOffset = Math.round(Number(o.pitchOffset != null ? o.pitchOffset : 0));
    const velScale = clamp(Number(o.velScale != null ? o.velScale : 0.65), 0.1, 1.5);
    const added = [];
    for (let i = 0; i < idxs.length; i++) {
      const src = list[idxs[i]];
      const graceT = Math.max(0, src.t - offsetBeats);
      const gracePitch = clamp(src.pitch + pitchOffset, MIN_PITCH, MAX_PITCH);
      const graceVel = clamp(Math.round((src.vel != null ? src.vel : 100) * velScale), 1, 127);
      const graceLen = Math.max(MIN_LEN, Math.min(lenBeats, Math.max(MIN_LEN, src.t - graceT) || lenBeats));
      const grace = {
        noteId: 'orn_' + Date.now() + '_' + i,
        t: graceT,
        len: graceLen,
        pitch: gracePitch,
        vel: graceVel,
        channel: typeof src.channel === 'number' ? src.channel : 1,
      };
      added.push(grace);
    }
    const afterNotes = list.concat(added).sort((a, b) => a.t - b.t || a.pitch - b.pitch);
    return { kind: 'add', label: 'Ornament', added, afterNotes };
  }

  function span(notes, opts) {
    const o = opts || {};
    const list = (notes || []).map(cloneNoteFull);
    const idxs = targetIndices(list, o.selectedIds);
    const factor = clamp(Number(o.factor != null ? o.factor : 1.5), 0.05, 16);
    const edits = [];
    for (let i = 0; i < idxs.length; i++) {
      const n = list[idxs[i]];
      const newLen = Math.max(MIN_LEN, n.len * factor);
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
    const maxGap = o.maxGapBeats != null ? Math.max(0, Number(o.maxGapBeats)) : Infinity;
    const samePitchOnly = !!o.samePitchOnly;
    const sorted = idxs.slice().sort((a, b) => list[a].t - list[b].t || list[a].pitch - list[b].pitch);
    const edits = [];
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
      const gap = next.t - (cur.t + cur.len);
      if (gap > 1e-9 && gap <= maxGap) {
        const newLen = Math.max(MIN_LEN, next.t - cur.t);
        cur.len = newLen;
        if (cur.noteId) edits.push({ noteId: cur.noteId, lengthBeats: newLen });
      }
    }
    return { kind: 'edit', label: 'Connect', edits, afterNotes: list };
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
    const themeId = (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.theme) || 'dark';
    const isLight = themeId === 'light' || themeId === 'paper';

    ctx.fillStyle = bg0;
    ctx.fillRect(0, 0, w, ch);

    /* Alternating horizontal quartile shading bands (top 25% and 50–75% band) */
    const qH = plotH / 4;
    ctx.fillStyle = isLight ? 'rgba(0,0,0,0.025)' : 'rgba(255,255,255,0.025)';
    ctx.fillRect(0, pad, w, qH);
    ctx.fillRect(0, pad + qH * 2, w, qH);

    /* Subtle vertical bar/beat grid lines synced to data.xOfBeat */
    if (data && typeof data.xOfBeat === 'function') {
      const sig = (HX.S && HX.S.session && (HX.S.session.meter || HX.S.session.sig)) || [4, 4];
      const bpb = Math.max(1, Number(sig[0]) || 4);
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
        const isBar = (b % bpb) === 0;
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

    const tabEls = LANES.map((lane) => {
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
      LANES.forEach((l) => {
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
            ctx.fillRect(px - 2.5, py - 2.5, 5, 5);
          }
        }
      }
    }

    if (cv.addEventListener) {
      cv.addEventListener('pointerdown', (e) => {
        if (e.button !== 0 || !o.getContextData) return;
        const data = o.getContextData();
        if (!data || !data.clip) return;
        const rect = cv.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        const ch = cv.clientHeight || 56;
        const pad = 6;
        const plotH = Math.max(8, ch - pad * 2);
        const spec = laneSpec(laneState.activeLane);
        const normY = clamp(1 - (y - pad) / plotH, 0, 1);
        const val = spec.min + normY * (spec.max - spec.min);
        const beat = data.beatOfX(x);
        const notes = data.clip.notes || [];
        let hit = null;
        for (let i = notes.length - 1; i >= 0; i--) {
          const n = notes[i];
          if (beat >= n.t && beat <= n.t + n.len) { hit = n; break; }
        }
        if (!hit) return;
        if (laneState.activeLane === 'velocity') {
          if (o.onVelocitySet) o.onVelocitySet(hit, Math.round(val));
        } else {
          const relT = clamp((beat - hit.t) / Math.max(MIN_LEN, hit.len), 0, 1);
          const beforePts = getLanePoints(hit, laneState.activeLane).map((p) => ({ t: p.t, v: p.v }));
          setLanePoint(hit, laneState.activeLane, relT, Math.round(val * 10) / 10);
          /* the page writes the lane to the engine (one undo step per click): it gets the points it had before too */
          if (o.onMpeChange) o.onMpeChange(hit, laneState.activeLane, beforePts);
          drawLane();
        }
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
    laneSpec,
    cloneMpe,
    ensureNoteMpe,
    getLanePoints,
    setLanePoint,
    removeLanePoint,
    clearLane,
    sampleLane,
    normalizeGhostClips,
    drawGhostNotes,
    resolveVelocity,
    setVelocityDeviation,
    ornament,
    span,
    connect,
    drawLaneGrid,
    mountExpressionLanes,
    laneWriteArgs,
    applyEngineLists,
    toEngineValue,
    fromEngineValue,
  };
})();
