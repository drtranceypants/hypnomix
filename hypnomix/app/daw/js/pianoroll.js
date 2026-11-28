/* HypnoMix · Piano Roll for the selected MIDI clip (bottom Clip tab).
   Keys down the side, grid, notes; click-drag to move, drag right edge to resize,
   up/down arrows transpose (Shift = octave), Delete removes, drag on empty grid draws a new note,
   Cmd+D duplicates selection, velocity shown as note shade with readout and vertical Alt-drag or step buttons.
   Every gesture is ONE engine undo step: moves/lengths/transposes/velocity/deletes via ONE midi_note_edit;
   adds and duplicates via ONE midi_note_import_json_into_region.
   A gesture that both adds and edits is refused with one sentence until the engine adds `add` on midi_note_edit. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;

  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const BLACK = new Set([1, 3, 6, 8, 10]);
  const KEY_W = 44;
  const ROW_H = 12;
  const MIN_PITCH = 0;
  const MAX_PITCH = 127;
  const MIN_LEN = 1 / 64;
  const TPQ = 480;
  const MIXED_REFUSAL = 'Adding and editing notes in one step is not supported yet.';

  const state = {
    clipId: null,
    trackId: null,
    selected: new Set(),
    scrollX: 0,
    scrollY: (MAX_PITCH - 76) * ROW_H,
    zoom: 48,
    grid: 'auto',
    scaleRoot: 0,
    scaleId: 'none',
    scaleTouched: false,
    foldToScale: false,
    focused: false,
    dirty: true,
    root: null,
    keysCv: null,
    gridCv: null,
    playhead: null,
    velEl: null,
    infoEl: null,
    gridSel: null,
    drag: null,
  };

  function pitchName(p) {
    const n = Math.max(0, Math.min(127, Math.round(p)));
    return NOTE_NAMES[n % 12] + (Math.floor(n / 12) - 1);
  }

  function cloneNotes(list) {
    return (list || []).map((n) => ({
      noteId: n.noteId != null ? String(n.noteId) : '',
      t: n.t,
      len: n.len,
      pitch: n.pitch,
      vel: n.vel,
      channel: typeof n.channel === 'number' ? n.channel : 1,
    }));
  }

  function pageGridBeats() {
    if (state.grid === 'off') return 0;
    if (state.grid !== 'auto') return parseFloat(state.grid) || 0.25;
    const z = (S && S.ui && S.ui.zoom) || 16;
    return z < 5 ? 4 : z < 16 ? 1 : 0.25;
  }

  function snapBeat(b, ev) {
    if (ev && (ev.metaKey || ev.altKey)) return Math.max(0, b);
    const g = pageGridBeats();
    if (!g) return Math.max(0, b);
    return Math.max(0, Math.round(b / g) * g);
  }

  /* a drag of many notes snaps one note (the grabbed one) and moves the rest by the same amount, so their
     timing against each other is kept (snapping each note on its own would quantise them) */
  function snappedDelta(anchorBeat, delta, ev) {
    if (!delta) return 0;
    return snapBeat(anchorBeat + delta, ev) - anchorBeat;
  }

  /* convert page notes to the engine's midi_note_import_json_into_region payload: midi.midi_events, one item per note,
     region-relative bar (1 = region start) and b (1-based, in the time signature's beat unit, fractional allowed),
     l = length in beats (quarter notes), channel kept (1..16, so MPE member channels stay) */
  function notesToImportJson(notes) {
    const sig = (S && S.session && S.session.sig) || [4, 4];
    const num = sig[0] || 4, den = sig[1] || 4;
    const qPerUnit = 4 / den, qPerBar = num * qPerUnit;
    const events = notes.map((n) => {
      const start = Math.max(0, n.t);
      let bar = Math.floor(start / qPerBar + 1e-9);
      const rem = Math.max(0, start - bar * qPerBar);
      bar += 1;
      return {
        bar,
        b: 1 + rem / qPerUnit,
        n: Math.max(MIN_PITCH, Math.min(MAX_PITCH, Math.round(n.pitch))),
        v: Math.max(1, Math.min(127, Math.round(n.vel != null ? n.vel : 100))),
        l: Math.max(MIN_LEN, n.len),
        channel: typeof n.channel === 'number' ? Math.max(1, Math.min(16, Math.round(n.channel))) : 1,
      };
    }).sort((a, b) => a.bar - b.bar || a.b - b.b);
    return { ticks_per_quarter: TPQ, time_signature: num + '/' + den, channel_base: 'one', midi_events: events };
  }

  /* ── opHandlers: one engine undo step per gesture ── */
  const H = (HX.opHandlers = HX.opHandlers || {});
  const findC = (id) => { const f = HX.findClip && HX.findClip(id); return f ? f.clip : null; };

  H.midiNotes = {
    undo: 'edit midi notes',
    get: (op) => { const c = findC(op.key); return c ? { notes: cloneNotes(c.notes), edits: [] } : null; },
    apply(op, v) {
      const c = findC(op.key);
      if (!c || !v) return;
      c.notes = cloneNotes(v.notes);
      state.dirty = true;
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('midiNotes', c.id);
    },
    call: (op, v) => {
      if (!v || !v.edits || !v.edits.length) return null;
      return { tool: 'midi_note_edit', args: { regionId: op.key, edits: v.edits } };
    },
    done: async (op) => {
      const c = findC(op.key);
      if (c && c.real && HX.loadClipNotes) await HX.loadClipNotes(c);
    },
  };

  H.midiNotesImport = {
    undo: 'import midi json',
    get: (op) => { const c = findC(op.key); return c ? { notes: cloneNotes(c.notes), added: [] } : null; },
    apply(op, v) {
      const c = findC(op.key);
      if (!c || !v) return;
      c.notes = cloneNotes(v.notes);
      state.dirty = true;
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('midiNotes', c.id);
    },
    call: (op, v) => {
      if (!v || !v.added || !v.added.length) return null;
      return { tool: 'midi_note_import_json_into_region', args: { regionId: op.key, midi: notesToImportJson(v.added) } };
    },
    done: async (op) => {
      const c = findC(op.key);
      if (c && c.real && HX.loadClipNotes) await HX.loadClipNotes(c);
    },
  };

  function currentPair() {
    const id = state.clipId || (S && S.ui && S.ui.clipId);
    const f = id && HX.findClip && HX.findClip(id);
    if (!f || f.clip.kind !== 'midi') return null;
    return f;
  }

  function selectedNotes(c) {
    return (c.notes || []).filter((n) => state.selected.has(n.noteId));
  }

  function updateReadout(c) {
    if (!state.velEl) return;
    const sel = c ? selectedNotes(c) : [];
    if (!sel.length) {
      state.velEl.textContent = 'Vel: —';
    } else if (sel.length === 1) {
      state.velEl.textContent = 'Vel: ' + Math.round(sel[0].vel) + ' (' + pitchName(sel[0].pitch) + ')';
    } else {
      const vels = sel.map((n) => Math.round(n.vel));
      const lo = Math.min(...vels), hi = Math.max(...vels);
      state.velEl.textContent = 'Vel: ' + (lo === hi ? String(lo) : lo + '–' + hi) + ' (' + sel.length + ')';
    }
    if (state.infoEl && c) {
      state.infoEl.textContent = (c.notes ? c.notes.length : 0) + ' notes';
    }
  }

  /* ── commit helpers (always ONE engine undo step, or refuse mixed add+edit) ── */
  function refuseMixedGesture() {
    if (HX.toast) HX.toast(MIXED_REFUSAL, 3600);
    return { refused: true, message: MIXED_REFUSAL };
  }

  function commitGesture(t, c, label, beforeNotes, spec) {
    const hasEdits = !!(spec && spec.edits && spec.edits.length);
    const hasAdds = !!(spec && spec.added && spec.added.length);
    if (hasEdits && hasAdds) return refuseMixedGesture();
    if (!hasEdits && !hasAdds) return Promise.resolve();
    const afterNotes = cloneNotes(spec.afterNotes || c.notes);
    if (hasEdits) {
      const op = {
        trackId: t.id,
        param: 'midiNotes',
        key: c.id,
        before: { notes: cloneNotes(beforeNotes), edits: [] },
        after: { notes: afterNotes, edits: spec.edits },
      };
      return HX.commit(label, [op]);
    }
    const op = {
      trackId: t.id,
      param: 'midiNotesImport',
      key: c.id,
      before: { notes: cloneNotes(beforeNotes), added: [] },
      after: { notes: afterNotes, added: spec.added },
    };
    return HX.commit(label, [op]);
  }

  function transposeSelected(delta) {
    const f = currentPair();
    if (!f || !delta) return null;
    const c = f.clip;
    const sel = selectedNotes(c);
    if (!sel.length) return null;
    const before = cloneNotes(c.notes);
    const edits = [];
    const next = cloneNotes(c.notes);
    next.forEach((n) => {
      if (!state.selected.has(n.noteId)) return;
      const np = Math.max(MIN_PITCH, Math.min(MAX_PITCH, n.pitch + delta));
      const d = np - n.pitch;
      if (d !== 0) {
        n.pitch = np;
        edits.push({ noteId: n.noteId, note: np });
      }
    });
    if (!edits.length) return null;
    return commitGesture(f.track, c, 'Transpose notes', before, { edits, afterNotes: next });
  }

  function deleteSelected() {
    const f = currentPair();
    if (!f) return null;
    const c = f.clip;
    const sel = selectedNotes(c);
    if (!sel.length) return null;
    const before = cloneNotes(c.notes);
    const edits = sel.map((n) => ({ noteId: n.noteId, delete: true }));
    const next = cloneNotes(c.notes).filter((n) => !state.selected.has(n.noteId));
    state.selected.clear();
    return commitGesture(f.track, c, 'Delete notes', before, { edits, afterNotes: next });
  }

  function duplicateSelected() {
    const f = currentPair();
    if (!f) return null;
    const c = f.clip;
    const sel = selectedNotes(c);
    if (!sel.length) return null;
    const before = cloneNotes(c.notes);
    const minT = Math.min(...sel.map((n) => n.t));
    const maxEnd = Math.max(...sel.map((n) => n.t + n.len));
    const span = Math.max(MIN_LEN, maxEnd - minT);
    const added = sel.map((n, idx) => ({
      noteId: 'dup_' + Date.now() + '_' + idx,
      t: n.t + span,
      len: n.len,
      pitch: n.pitch,
      vel: n.vel,
      channel: typeof n.channel === 'number' ? n.channel : 1,
    }));
    const next = cloneNotes(c.notes).concat(added);
    state.selected = new Set(added.map((n) => n.noteId));
    return commitGesture(f.track, c, 'Duplicate notes', before, { added, afterNotes: next });
  }

  function adjustVelocitySelected(delta) {
    const f = currentPair();
    if (!f || !delta) return null;
    const c = f.clip;
    const sel = selectedNotes(c);
    if (!sel.length) return null;
    const before = cloneNotes(c.notes);
    const edits = [];
    const next = cloneNotes(c.notes);
    next.forEach((n) => {
      if (!state.selected.has(n.noteId)) return;
      const nv = Math.max(1, Math.min(127, Math.round(n.vel + delta)));
      if (nv !== n.vel) {
        n.vel = nv;
        edits.push({ noteId: n.noteId, velocity: nv });
      }
    });
    if (!edits.length) return null;
    return commitGesture(f.track, c, 'Edit note velocity', before, { edits, afterNotes: next });
  }

  function drawNewNote(beat, pitch, lengthBeats, ev) {
    const f = currentPair();
    if (!f) return null;
    const c = f.clip;
    const before = cloneNotes(c.notes);
    const t0 = snapBeat(beat, ev);
    const len = Math.max(MIN_LEN, lengthBeats || pageGridBeats() || 0.25);
    const p = snapPitch(pitch);
    const added = [{
      noteId: 'new_' + Date.now(),
      t: t0,
      len,
      pitch: p,
      vel: 100,
      channel: 1,
    }];
    const next = cloneNotes(c.notes).concat(added);
    state.selected = new Set([added[0].noteId]);
    return commitGesture(f.track, c, 'Draw note', before, { added, afterNotes: next });
  }

  function moveSelected(deltaBeats, deltaPitch, ev) {
    const f = currentPair();
    if (!f) return null;
    const c = f.clip;
    const sel = selectedNotes(c);
    if (!sel.length) return null;
    const before = cloneNotes(c.notes);
    const edits = [];
    const next = cloneNotes(c.notes);
    const dt = snappedDelta(sel[0].t, deltaBeats, ev);
    next.forEach((n) => {
      if (!state.selected.has(n.noteId)) return;
      const nt = Math.max(0, n.t + dt);
      const np = deltaPitch ? snapPitch(n.pitch + deltaPitch) : n.pitch;
      const ed = { noteId: n.noteId };
      let changed = false;
      if (Math.abs(nt - n.t) > 1e-6) { ed.startBeats = nt; n.t = nt; changed = true; }
      if (np !== n.pitch) { ed.note = np; n.pitch = np; changed = true; }
      if (changed) edits.push(ed);
    });
    if (!edits.length) return null;
    return commitGesture(f.track, c, 'Move notes', before, { edits, afterNotes: next });
  }

  function resizeSelected(deltaLen, ev) {
    const f = currentPair();
    if (!f) return null;
    const c = f.clip;
    const sel = selectedNotes(c);
    if (!sel.length) return null;
    const before = cloneNotes(c.notes);
    const edits = [];
    const next = cloneNotes(c.notes);
    const dl = snappedDelta(sel[0].t + sel[0].len, deltaLen, ev);
    next.forEach((n) => {
      if (!state.selected.has(n.noteId)) return;
      const nl = Math.max(MIN_LEN, n.len + dl);
      if (Math.abs(nl - n.len) > 1e-6) {
        n.len = nl;
        edits.push({ noteId: n.noteId, lengthBeats: nl });
      }
    });
    if (!edits.length) return null;
    return commitGesture(f.track, c, 'Resize notes', before, { edits, afterNotes: next });
  }

  function snapPitch(p) {
    const clamped = Math.max(MIN_PITCH, Math.min(MAX_PITCH, Math.round(p)));
    if (state.scaleId && state.scaleId !== 'none' && HX.midiTools) {
      return HX.midiTools.snapPitchToScale(clamped, state.scaleRoot, state.scaleId);
    }
    return clamped;
  }

  function visiblePitches() {
    if (state.foldToScale && state.scaleId && state.scaleId !== 'none' && HX.midiTools) {
      return HX.midiTools.scalePitches(state.scaleRoot, state.scaleId, MIN_PITCH, MAX_PITCH);
    }
    return null;
  }

  /* engine tools each MIDI tool needs (gated on the engine's tools/list; the menu hides a tool whose engine tool is missing) */
  const EDIT_TOOL = 'midi_note_edit', IMPORT_TOOL = 'midi_note_import_json_into_region';
  const MIDI_TOOL_NEEDS = {
    strum: [EDIT_TOOL], velocityRamp: [EDIT_TOOL], velocityRandomize: [EDIT_TOOL], humanizeTiming: [EDIT_TOOL],
    transposeScale: [EDIT_TOOL], chords: [IMPORT_TOOL], generateRhythm: [IMPORT_TOOL], generateSeed: [IMPORT_TOOL],
    arpeggiate: [EDIT_TOOL, IMPORT_TOOL], chop: [EDIT_TOOL, IMPORT_TOOL],
  };
  function midiToolAvailable(toolName) {
    const needs = MIDI_TOOL_NEEDS[toolName];
    if (!needs) return false;
    const has = HX.mcp && typeof HX.mcp.has === 'function' ? (n) => HX.mcp.has(n) : () => true;
    return needs.every(has);
  }

  function applyMidiTool(toolName, opts) {
    const f = currentPair();
    if (!f || !HX.midiTools || !midiToolAvailable(toolName)) return null;
    const c = f.clip;
    const MT = HX.midiTools;
    const sel = selectedNotes(c);
    const useSel = sel.length > 0;
    const target = useSel ? sel : (c.notes || []);
    const tempo = (S && S.session && S.session.tempo) || 120;
    const o = Object.assign({
      tempo,
      root: state.scaleRoot,
      scaleId: state.scaleId,
      lengthBeats: c.len || 4,
    }, opts || {});

    const before = cloneNotes(c.notes);
    let res = null;
    if (toolName === 'strum') res = MT.strum(target, o);
    else if (toolName === 'arpeggiate') res = MT.arpeggiate(target, o);
    else if (toolName === 'chop') res = MT.chop(target, o);
    else if (toolName === 'velocityRamp') res = MT.velocityRamp(target, o);
    else if (toolName === 'velocityRandomize') res = MT.velocityRandomize(target, o);
    else if (toolName === 'humanizeTiming') res = MT.humanizeTiming(target, o);
    else if (toolName === 'chords') res = MT.chords(target, o);
    else if (toolName === 'transposeScale') res = MT.transposeScale(target, o);
    else if (toolName === 'generateRhythm') res = MT.generateRhythm(o);
    else if (toolName === 'generateSeed') res = MT.generateSeed(o);
    else return null;

    if (!res) return null;
    if (res.edits && res.edits.length) {
      const byId = new Map(res.notes.map((n) => [n.noteId, n]));
      const next = cloneNotes(c.notes).map((n) => byId.has(n.noteId) ? cloneNotes([byId.get(n.noteId)])[0] : n);
      const mapped = res.edits.map((ed) => {
        const out = { noteId: ed.noteId };
        if (ed.start != null) out.startBeats = ed.start;
        if (ed.length != null) out.lengthBeats = ed.length;
        if (ed.pitch != null) out.note = ed.pitch;
        if (ed.velocity != null) out.velocity = ed.velocity;
        return out;
      });
      return commitGesture(f.track, c, res.label, before, { edits: mapped, afterNotes: next });
    }
    if (res.deletes && res.deletes.length) {
      /* the engine's import only adds notes, so replacing notes would leave the originals in place: refuse, as for any add+edit */
      return refuseMixedGesture();
    }
    if (res.added && res.added.length) {
      /* the tools leave new notes without an id: give each its own, as drawing does, so the page can select them apart */
      const stamp = Date.now();
      const added = cloneNotes(res.added).map((n, i) => (n.noteId ? n : Object.assign(n, { noteId: 'new_' + stamp + '_' + i })));
      const afterNotes = cloneNotes(c.notes).concat(cloneNotes(added));
      return commitGesture(f.track, c, res.label, before, { added, afterNotes });
    }
    return null;
  }

  /* ── coordinate helpers ── */
  const xOfBeat = (b) => (b * state.zoom) - state.scrollX;
  const beatOfX = (x) => Math.max(0, (x + state.scrollX) / state.zoom);
  const yOfPitch = (p) => {
    const vp = visiblePitches();
    if (vp) {
      const idx = vp.indexOf(Math.round(p));
      if (idx < 0) return -9999;
      return ((vp.length - 1 - idx) * ROW_H) - state.scrollY;
    }
    return ((MAX_PITCH - p) * ROW_H) - state.scrollY;
  };
  const pitchOfY = (y) => {
    const vp = visiblePitches();
    if (vp && vp.length) {
      const row = Math.floor((y + state.scrollY) / ROW_H);
      const idx = Math.max(0, Math.min(vp.length - 1, vp.length - 1 - row));
      return vp[idx];
    }
    return Math.max(MIN_PITCH, Math.min(MAX_PITCH, MAX_PITCH - Math.floor((y + state.scrollY) / ROW_H)));
  };

  function hitTestNote(c, x, y) {
    const notes = c.notes || [];
    for (let i = notes.length - 1; i >= 0; i--) {
      const n = notes[i];
      const nx = xOfBeat(n.t);
      const nw = Math.max(6, n.len * state.zoom);
      const ny = yOfPitch(n.pitch);
      if (x >= nx && x <= nx + nw && y >= ny && y <= ny + ROW_H) {
        const edge = (x >= nx + nw - 6) ? 'right' : 'body';
        return { note: n, edge };
      }
    }
    return null;
  }

  /* ── drawing ── */
  function draw() {
    if (!state.root || !state.gridCv || !state.keysCv) return;
    const f = currentPair();
    if (!f) return;
    const t = f.track, c = f.clip;
    const gw = state.gridCv.clientWidth || 400;
    const gh = state.gridCv.clientHeight || 140;
    const kctx = HX.fitCanvas(state.keysCv, KEY_W, gh);
    const ctx = HX.fitCanvas(state.gridCv, gw, gh);
    const bg0 = HX.css('--bg0') || '#18181b';
    const bg1 = HX.css('--bg1') || '#1f1f24';
    const bg2 = HX.css('--bg2') || '#27272d';
    const grid1 = HX.css('--grid1') || '#2c2c34';
    const grid2 = HX.css('--grid2') || '#3a3a44';
    const tx0 = HX.css('--tx0') || '#f4f4f5';
    const tx2 = HX.css('--tx2') || '#a1a1aa';
    const mono = HX.css('--mono') || 'monospace';

    kctx.fillStyle = bg1;
    kctx.fillRect(0, 0, KEY_W, gh);
    ctx.fillStyle = bg0;
    ctx.fillRect(0, 0, gw, gh);

    const vp = visiblePitches();
    const rowPitches = vp || (() => {
      const arr = [];
      const pTop = Math.min(MAX_PITCH, pitchOfY(0) + 1);
      const pBot = Math.max(MIN_PITCH, pitchOfY(gh) - 1);
      for (let p = pBot; p <= pTop; p++) arr.push(p);
      return arr;
    })();
    const hasScale = state.scaleId && state.scaleId !== 'none' && HX.midiTools;
    for (let i = 0; i < rowPitches.length; i++) {
      const p = rowPitches[i];
      const y = yOfPitch(p);
      if (y < -ROW_H || y > gh + ROW_H) continue;
      const isBlack = BLACK.has(p % 12);
      const outOfScale = hasScale && !HX.midiTools.inScale(p, state.scaleRoot, state.scaleId);
      kctx.fillStyle = outOfScale ? bg0 : (isBlack ? bg0 : bg2);
      kctx.fillRect(0, y, KEY_W - 1, ROW_H - 1);
      if (p % 12 === 0 || (vp && p % 12 === state.scaleRoot)) {
        kctx.fillStyle = tx2;
        kctx.font = '9px ' + mono;
        kctx.fillText(pitchName(p), 4, y + ROW_H - 2);
      }
      ctx.fillStyle = outOfScale ? '#121216' : (isBlack ? bg0 : bg1);
      ctx.fillRect(0, y, gw, ROW_H);
      ctx.fillStyle = grid1;
      ctx.fillRect(0, y + ROW_H - 1, gw, 1);
    }

    const step = pageGridBeats() || 0.25;
    const b0 = Math.max(0, Math.floor(beatOfX(0) / step) * step);
    const b1 = Math.ceil(beatOfX(gw) / step) * step;
    for (let b = b0; b <= b1; b += step) {
      const x = Math.round(xOfBeat(b));
      if (x < 0 || x > gw) continue;
      const isBar = Math.abs(b % 4) < 1e-6;
      const isBeat = Math.abs(b % 1) < 1e-6;
      ctx.fillStyle = isBar ? grid2 : grid1;
      ctx.globalAlpha = isBar ? 1 : (isBeat ? 0.7 : 0.4);
      ctx.fillRect(x, 0, 1, gh);
    }
    ctx.globalAlpha = 1;

    (c.notes || []).forEach((n) => {
      const nx = xOfBeat(n.t);
      const nw = Math.max(4, n.len * state.zoom - 1);
      const ny = yOfPitch(n.pitch) + 1;
      if (nx + nw < 0 || nx > gw || ny + ROW_H < 0 || ny > gh) return;
      ctx.fillStyle = t.color || '#8eaab8';
      ctx.globalAlpha = 0.45 + (Math.max(1, Math.min(127, n.vel || 100)) / 127) * 0.55;
      ctx.fillRect(nx, ny, nw, ROW_H - 2);
      ctx.globalAlpha = 1;
      if (state.selected.has(n.noteId)) {
        ctx.strokeStyle = tx0;
        ctx.lineWidth = 1.5;
        ctx.strokeRect(nx + 0.5, ny + 0.5, Math.max(2, nw - 1), ROW_H - 3);
      }
    });
    updateReadout(c);
    state.dirty = false;
  }

  /* ── pointer interaction on the grid canvas ── */
  function bindGridPointer(cv) {
    cv.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      const f = currentPair();
      if (!f) return;
      const c = f.clip;
      if (state.root && state.root.focus) state.root.focus();
      state.focused = true;
      const rect = cv.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      const hit = hitTestNote(c, x, y);

      if (!hit) {
        /* drag on empty grid draws a new note; a plain click only clears the selection (nothing is sent) */
        state.selected.clear();
        updateReadout(c);
        state.dirty = true;
        const startBeat = snapBeat(beatOfX(x), e);
        const pitch = pitchOfY(y);
        const before = cloneNotes(c.notes);
        const tempId = 'new_' + Date.now();
        const defLen = pageGridBeats() || 0.25;
        const draft = { noteId: tempId, t: startBeat, len: defLen, pitch, vel: 100, channel: 1 };
        let drawing = false;
        if (cv.setPointerCapture) cv.setPointerCapture(e.pointerId);
        const mv = (ev) => {
          const mx = ev.clientX - rect.left;
          if (!drawing) {
            if (Math.abs(mx - x) < 3 && Math.abs((ev.clientY - rect.top) - y) < 3) return;
            drawing = true;
            c.notes.push(draft);
            state.selected.add(tempId);
          }
          const endBeat = snapBeat(beatOfX(mx), ev);
          draft.len = Math.max(MIN_LEN, endBeat - startBeat || defLen);
          state.dirty = true;
        };
        /* a cancelled pointer (the browser took it): the draft note goes away, nothing is sent */
        const cancel = () => {
          cv.removeEventListener('pointermove', mv);
          cv.removeEventListener('pointerup', up);
          cv.removeEventListener('pointercancel', cancel);
          if (drawing) { c.notes = cloneNotes(before); state.selected.clear(); state.dirty = true; }
        };
        const up = () => {
          cv.removeEventListener('pointermove', mv);
          cv.removeEventListener('pointerup', up);
          cv.removeEventListener('pointercancel', cancel);
          if (!drawing) return;
          /* from the notes as they were plus the draft: a read-back in between does not drop the drawn note */
          const after = cloneNotes(before).concat(cloneNotes([draft]));
          c.notes = cloneNotes(before);
          commitGesture(f.track, c, 'Draw note', before, { added: [draft], afterNotes: after });
        };
        cv.addEventListener('pointermove', mv);
        cv.addEventListener('pointerup', up);
        cv.addEventListener('pointercancel', cancel);
        return;
      }

      if (e.shiftKey) {
        if (state.selected.has(hit.note.noteId)) state.selected.delete(hit.note.noteId);
        else state.selected.add(hit.note.noteId);
      } else if (!state.selected.has(hit.note.noteId)) {
        state.selected = new Set([hit.note.noteId]);
      }
      state.dirty = true;
      updateReadout(c);

      const before = cloneNotes(c.notes);
      const startX = x, startY = y;
      const mode = hit.edge === 'right' ? 'resize' : (e.altKey ? 'vel' : 'move');
      let moved = false, last = null;
      const anchor = before.find((o) => o.noteId === hit.note.noteId) || hit.note;
      if (cv.setPointerCapture) cv.setPointerCapture(e.pointerId);

      const mv = (ev) => {
        const mx = ev.clientX - rect.left;
        const my = ev.clientY - rect.top;
        if (!moved && Math.abs(mx - startX) < 3 && Math.abs(my - startY) < 3) return;
        moved = true;
        const dxBeats = (mx - startX) / state.zoom;
        const dyPitch = -Math.round((my - startY) / ROW_H);
        const next = cloneNotes(before);
        const dt = mode === 'move' ? snappedDelta(anchor.t, dxBeats, ev) : 0;
        const dl = mode === 'resize' ? snappedDelta(anchor.t + anchor.len, dxBeats, ev) : 0;
        next.forEach((n) => {
          if (!state.selected.has(n.noteId)) return;
          if (mode === 'move') {
            n.t = Math.max(0, n.t + dt);
            n.pitch = Math.max(MIN_PITCH, Math.min(MAX_PITCH, n.pitch + dyPitch));
          } else if (mode === 'resize') {
            n.len = Math.max(MIN_LEN, n.len + dl);
          } else if (mode === 'vel') {
            const dv = Math.round(-(my - startY));
            n.vel = Math.max(1, Math.min(127, n.vel + dv));
          }
        });
        c.notes = next;
        last = next;
        state.dirty = true;
      };

      /* a cancelled pointer: the notes go back to where they were, nothing is sent */
      const cancel = () => {
        cv.removeEventListener('pointermove', mv);
        cv.removeEventListener('pointerup', up);
        cv.removeEventListener('pointercancel', cancel);
        if (moved) { c.notes = cloneNotes(before); state.dirty = true; }
      };
      const up = () => {
        cv.removeEventListener('pointermove', mv);
        cv.removeEventListener('pointerup', up);
        cv.removeEventListener('pointercancel', cancel);
        if (!moved || !last) return;
        /* from the last drawn state: a note list read back from the engine in between does not drop the gesture */
        const after = cloneNotes(last);
        const edits = [];
        after.forEach((n) => {
          if (!state.selected.has(n.noteId)) return;
          const b = before.find((o) => o.noteId === n.noteId);
          if (!b) return;
          const ed = { noteId: n.noteId };
          let ch = false;
          if (Math.abs(n.t - b.t) > 1e-6) { ed.startBeats = n.t; ch = true; }
          if (Math.abs(n.len - b.len) > 1e-6) { ed.lengthBeats = n.len; ch = true; }
          if (n.pitch !== b.pitch) { ed.note = n.pitch; ch = true; }
          if (n.vel !== b.vel) { ed.velocity = n.vel; ch = true; }
          if (ch) edits.push(ed);
        });
        c.notes = cloneNotes(before);
        if (edits.length) {
          const label = mode === 'resize' ? 'Resize notes' : (mode === 'vel' ? 'Edit note velocity' : 'Move notes');
          commitGesture(f.track, c, label, before, { edits, afterNotes: after });
        }
      };

      cv.addEventListener('pointermove', mv);
      cv.addEventListener('pointerup', up);
      cv.addEventListener('pointercancel', cancel);
    });

    cv.addEventListener('wheel', (e) => {
      e.preventDefault();
      if (e.ctrlKey || e.metaKey) {
        state.zoom = Math.max(16, Math.min(240, state.zoom * Math.exp(-e.deltaY * 0.005)));
      } else {
        state.scrollX = Math.max(0, state.scrollX + e.deltaX);
        state.scrollY = Math.max(0, Math.min((MAX_PITCH - 12) * ROW_H, state.scrollY + e.deltaY));
      }
      state.dirty = true;
    }, { passive: false });
  }

  /* ── keyboard shortcuts (must check HX.modalOpen(), HX.noEngineScreen(), typingNow(); never capture Tab) ── */
  const typingNow = () => {
    const el = document.activeElement;
    if (!el) return false;
    const tag = el.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable;
  };

  function isActive() {
    if (!S || !S.ui || S.ui.bottom !== 'clip') return false;
    const f = currentPair();
    if (!f) return false;
    return !!(state.root && state.root.isConnected && document.activeElement && (document.activeElement === state.root || state.root.contains(document.activeElement)));
  }

  /* registered in the capture phase and stopped once handled: the Arrangement's Delete (delete the region) and the
     app's arrows (pick another track) must not also act on a key the piano roll answered */
  document.addEventListener('keydown', (e) => {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen()) || typingNow()) return;
    if (!isActive()) return;
    const mod = e.metaKey || e.ctrlKey;
    const k = e.key;
    const take = () => { e.preventDefault(); if (e.stopPropagation) e.stopPropagation(); };
    if (k === 'ArrowUp' && !mod) { take(); transposeSelected(e.shiftKey ? 12 : 1); return; }
    if (k === 'ArrowDown' && !mod) { take(); transposeSelected(e.shiftKey ? -12 : -1); return; }
    if ((k === 'Delete' || k === 'Backspace') && !mod) { take(); deleteSelected(); return; }
    if (mod && !e.shiftKey && k.toLowerCase() === 'd') { take(); duplicateSelected(); return; }
    if (mod && !e.shiftKey && k.toLowerCase() === 'a') {
      const f = currentPair();
      if (!f) return;
      take();
      state.selected = new Set((f.clip.notes || []).map((n) => n.noteId));
      state.dirty = true;
      updateReadout(f.clip);
    }
  }, true);

  /* ── mount into #devices Clip tab ── */
  function mount(container, t, c) {
    state.clipId = c.id;
    state.trackId = t.id;
    state.dirty = true;
    if (c.real && !c.notesLoaded && HX.mcp && HX.mcp.connected && HX.loadClipNotes) {
      HX.loadClipNotes(c);
    }
    if (c.notes && c.notes.length) {
      const avg = c.notes.reduce((a, n) => a + n.pitch, 0) / c.notes.length;
      state.scrollY = Math.max(0, (MAX_PITCH - Math.round(avg) - 6) * ROW_H);
    }

    const gridSel = h('select.pr-grid-sel', {
      'aria-label': 'Piano roll grid',
      onchange: (e) => { state.grid = e.target.value; state.dirty = true; },
    },
      h('option', { value: 'auto' }, 'Grid: Auto'),
      h('option', { value: '1' }, '1/4'),
      h('option', { value: '0.5' }, '1/8'),
      h('option', { value: '0.25' }, '1/16'),
      h('option', { value: '0.125' }, '1/32'),
      h('option', { value: 'off' }, 'Off'));
    gridSel.value = state.grid;

    const velEl = h('span.pr-vel', null, 'Vel: —');
    const velDown = h('button.btn', { type: 'button', 'aria-label': 'Decrease velocity', onclick: () => adjustVelocitySelected(-10) }, '−');
    const velUp = h('button.btn', { type: 'button', 'aria-label': 'Increase velocity', onclick: () => adjustVelocitySelected(10) }, '+');
    const infoEl = h('span.pr-info', null, (c.notes ? c.notes.length : 0) + ' notes · ⌘/⌥ no snap · ⌘D duplicate');

    if (!state.scaleTouched && HX.midiTools) {
      const parsed = HX.midiTools.parseSongKeyScale(S && S.session);
      if (parsed) { state.scaleRoot = parsed.root; state.scaleId = parsed.scaleId; }
    }

    const keySel = h('select.pr-key-sel', {
      'aria-label': 'Scale root key',
      onchange: (e) => { state.scaleRoot = parseInt(e.target.value, 10) || 0; state.scaleTouched = true; state.dirty = true; draw(); },
    }, ...NOTE_NAMES.map((nm, idx) => h('option', { value: String(idx) }, nm)));
    keySel.value = String(state.scaleRoot);

    const scaleOpts = [h('option', { value: 'none' }, 'Scale: Off')];
    if (HX.midiTools && HX.midiTools.SCALES) {
      Object.keys(HX.midiTools.SCALES).forEach((k) => {
        scaleOpts.push(h('option', { value: k }, HX.midiTools.SCALES[k].label));
      });
    }
    const scaleSel = h('select.pr-scale-sel', {
      'aria-label': 'Piano roll scale',
      onchange: (e) => { state.scaleId = e.target.value; state.scaleTouched = true; state.dirty = true; draw(); },
    }, ...scaleOpts);
    scaleSel.value = state.scaleId;

    const foldBtn = h('button.btn', {
      type: 'button',
      'aria-label': 'Fold to scale',
      'aria-pressed': String(state.foldToScale),
      onclick: () => {
        state.foldToScale = !state.foldToScale;
        foldBtn.setAttribute && foldBtn.setAttribute('aria-pressed', String(state.foldToScale));
        state.dirty = true;
        draw();
      },
    }, 'Fold');

    const TOOL_MENU = [
      ['strum_up', 'Strum Up (25 ms)', 'strum', { direction: 'up', ms: 25 }],
      ['strum_down', 'Strum Down (25 ms)', 'strum', { direction: 'down', ms: 25 }],
      ['arp_up', 'Arpeggiate Up (1/16)', 'arpeggiate', { order: 'up', rate: 0.25, gate: 0.8 }],
      ['arp_down', 'Arpeggiate Down (1/16)', 'arpeggiate', { order: 'down', rate: 0.25, gate: 0.8 }],
      ['arp_ud', 'Arpeggiate Up-Down (1/16)', 'arpeggiate', { order: 'up_down', rate: 0.25, gate: 0.8 }],
      ['chop2', 'Chop ×2', 'chop', { parts: 2 }],
      ['chop4', 'Chop ×4', 'chop', { parts: 4 }],
      ['vel_ramp', 'Velocity Ramp (50→115)', 'velocityRamp', { from: 50, to: 115 }],
      ['vel_rand', 'Randomise Velocity', 'velocityRandomize', { min: 65, max: 110 }],
      ['humanize', 'Humanize Timing (5 ms)', 'humanizeTiming', { ms: 5 }],
      ['chord_triad', 'Add Scale Triad', 'chords', { mode: 'triad' }],
      ['chord_7th', 'Add Scale 7th', 'chords', { mode: 'seventh' }],
      ['tr_up', 'Transpose +1 Scale Step', 'transposeScale', { steps: 1 }],
      ['tr_down', 'Transpose −1 Scale Step', 'transposeScale', { steps: -1 }],
      ['gen_rhythm', 'Generate Euclidean Rhythm', 'generateRhythm', { steps: 16, pulses: 4, pitch: 36 }],
      ['gen_seed', 'Generate Scale Seed', 'generateSeed', { count: 8 }],
    ].filter((row) => midiToolAvailable(row[2]));
    const toolsSel = h('select.pr-tools-sel', {
      'aria-label': 'MIDI tools',
      onchange: (e) => {
        const v = e.target.value;
        e.target.value = '';
        const row = TOOL_MENU.find((r) => r[0] === v);
        if (row) applyMidiTool(row[2], row[3]);
      },
    }, h('option', { value: '' }, 'Tools…'), ...TOOL_MENU.map((r) => h('option', { value: r[0] }, r[1])));
    if (!TOOL_MENU.length) toolsSel.hidden = true;

    const keysCv = h('canvas.pr-keys');
    const gridCv = h('canvas.pr-grid');
    const playhead = h('div.pr-playhead');
    const gridWrap = h('div.pr-grid-wrap', null, gridCv, playhead);
    const body = h('div.pr-body', null, keysCv, gridWrap);
    const bar = h('div.pr-bar', null, gridSel, keySel, scaleSel, foldBtn, toolsSel, velEl, velDown, velUp, infoEl);
    const root = h('div.pr-wrap', { tabindex: '0', role: 'region', 'aria-label': 'MIDI Piano Roll' }, bar, body);

    root.addEventListener('focusin', () => { state.focused = true; });
    root.addEventListener('focusout', (e) => { if (!root.contains(e.relatedTarget)) state.focused = false; });

    bindGridPointer(gridCv);
    container.append(root);

    state.root = root;
    state.keysCv = keysCv;
    state.gridCv = gridCv;
    state.playhead = playhead;
    state.velEl = velEl;
    state.infoEl = infoEl;
    state.gridSel = gridSel;

    requestAnimationFrame(draw);
  }

  if (HX.onFrame) {
    HX.onFrame((beat) => {
      if (!state.root || !state.root.isConnected) return;
      if (state.dirty) draw();
      const f = currentPair();
      if (f && state.playhead) {
        const rel = beat - f.clip.start;
        const x = xOfBeat(rel);
        state.playhead.style.transform = 'translateX(' + Math.round(x) + 'px)';
        state.playhead.style.opacity = (rel >= 0 && rel <= f.clip.len) ? '1' : '0';
      }
    });
  }

  HX.on('midiNotes', (cid) => { if (cid === state.clipId) { state.dirty = true; draw(); } });
  HX.on('theme', () => { state.dirty = true; });

  HX.pianoRoll = {
    mount,
    draw,
    state,
    notesToImportJson,
    snapBeat,
    transposeSelected,
    deleteSelected,
    duplicateSelected,
    adjustVelocitySelected,
    drawNewNote,
    moveSelected,
    resizeSelected,
    snapPitch,
    visiblePitches,
    applyMidiTool,
    midiToolAvailable,
    commitGesture,
    MIXED_REFUSAL,
  };
})();
