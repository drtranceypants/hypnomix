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
  const KEY_W = 48;
  const ROW_H = 12;
  const MIN_PITCH = 0;
  const MAX_PITCH = 127;
  const MIN_LEN = 1 / 64;
  const TPQ = 480;
  const MIXED_REFUSAL = 'Adding and editing notes in one step is not supported yet.';
  const SVG_NS = 'http://www.w3.org/2000/svg';

  /* Crisp 13x13 monochrome inline SVG micro-icon (gracefully degrades in mock DOM tests) */
  function prIco(shapes) {
    if (typeof document !== 'undefined' && typeof document.createElementNS === 'function') {
      const s = document.createElementNS(SVG_NS, 'svg');
      s.setAttribute('class', 'hx-ico');
      s.setAttribute('width', '13');
      s.setAttribute('height', '13');
      s.setAttribute('viewBox', '0 0 16 16');
      s.setAttribute('fill', 'none');
      s.setAttribute('stroke', 'currentColor');
      s.setAttribute('stroke-width', '1.4');
      s.setAttribute('stroke-linecap', 'round');
      s.setAttribute('stroke-linejoin', 'round');
      s.setAttribute('aria-hidden', 'true');
      for (let i = 0; i < shapes.length; i++) {
        const [tag, attrs] = shapes[i];
        const el = document.createElementNS(SVG_NS, tag);
        for (const k in attrs) el.setAttribute(k, String(attrs[k]));
        s.appendChild(el);
      }
      return s;
    }
    return h('svg.hx-ico', {
      width: '13',
      height: '13',
      viewBox: '0 0 16 16',
      fill: 'none',
      stroke: 'currentColor',
      'aria-hidden': 'true',
    });
  }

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
    lastScaleId: 'major',
    scaleHighlight: true,
    scaleTouched: false,
    foldToScale: false,
    foldUsed: false,
    tuningId: '12tet',
    audition: true,
    quantStrength: 1,
    quantAdjustStart: true,
    quantAdjustEnd: false,
    quantGrid: 'auto',
    activeKeyPitch: -1,
    focused: false,
    dirty: true,
    root: null,
    keysCv: null,
    gridCv: null,
    playhead: null,
    velEl: null,
    infoEl: null,
    mpeEl: null,
    gridSel: null,
    multiClipBar: null,
    chanceInp: null,
    velRangeInp: null,
    tuningSel: null,
    drag: null,
    marquee: null,
    hoverBeat: null,
    hoverPitch: null,
    hoverNoteId: null,
    eKeyDown: false,
    mpeByTrack: {},
    ghostClips: [],
    expressionLane: 'velocity',
    lanesCtl: null,
  };
  Object.defineProperty(state, 'pxPerBeat', {
    get() { return state.zoom; },
    set(v) { if (typeof v === 'number' && v > 0 && Number.isFinite(v)) state.zoom = v; },
    enumerable: true,
    configurable: true,
  });

  /* ── Headphone Note Preview (crisp WebAudio synth tone when audition is ON) ── */
  let previewCtx = null;
  function auditionPitch(pitch, vel) {
    if (!state.audition) return;
    const p = Math.max(MIN_PITCH, Math.min(MAX_PITCH, Math.round(pitch)));
    try {
      const AC = typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext);
      if (!AC) return;
      if (!previewCtx) previewCtx = new AC();
      if (previewCtx.state === 'suspended' && previewCtx.resume) previewCtx.resume().catch(() => {});
      const now = previewCtx.currentTime;
      const freq = (HX.midiTools && HX.midiTools.midiNoteToFreq && state.tuningId && state.tuningId !== '12tet')
        ? HX.midiTools.midiNoteToFreq(p, state.tuningId)
        : ((HX.tuning && typeof HX.tuning.midiToHz === 'function')
          ? HX.tuning.midiToHz(p)
          : (440 * Math.pow(2, (p - 69) / 12)));
      const amp = Math.max(0.03, Math.min(0.22, ((vel != null ? vel : 100) / 127) * 0.18));
      const osc1 = previewCtx.createOscillator();
      const osc2 = previewCtx.createOscillator();
      const gain = previewCtx.createGain();
      osc1.type = 'triangle';
      osc1.frequency.setValueAtTime(freq, now);
      osc2.type = 'sine';
      osc2.frequency.setValueAtTime(freq * 2, now);
      const g2 = previewCtx.createGain();
      g2.gain.setValueAtTime(0.25, now);
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.linearRampToValueAtTime(amp, now + 0.005);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.24);
      osc1.connect(gain);
      osc2.connect(g2);
      g2.connect(gain);
      gain.connect(previewCtx.destination);
      osc1.start(now);
      osc2.start(now);
      osc1.stop(now + 0.25);
      osc2.stop(now + 0.25);
    } catch (_) {}
  }

  /* ── MPE helpers (read once on mount via track_get_mpe, never polled) ── */
  function activeMpe(mpe) {
    if (!mpe || !mpe.on || !mpe.zone || mpe.zone === 'off') return null;
    if (!Array.isArray(mpe.memberChannels) || !mpe.memberChannels.length) return null;
    return mpe;
  }

  function mpeForTrack(trackId) {
    if (!trackId || !HX.mcp || !HX.mcp.connected) return null;
    return activeMpe(state.mpeByTrack[trackId]);
  }

  function mpeTooltip(mpe) {
    const m = activeMpe(mpe);
    if (!m) return '';
    const count = typeof m.members === 'number' ? m.members : m.memberChannels.length;
    return 'MPE ' + m.zone + ' zone, ' + count + ' member channels';
  }

  function updateMpeBadge(trackId, c) {
    if (!state.mpeEl) return;
    const m = (c && c.real) ? mpeForTrack(trackId) : null;
    if (m) {
      state.mpeEl.textContent = 'MPE';
      state.mpeEl.title = mpeTooltip(m);
      state.mpeEl.style.display = '';
    } else {
      state.mpeEl.textContent = '';
      state.mpeEl.title = '';
      state.mpeEl.style.display = 'none';
    }
  }

  function loadTrackMpe(t, c) {
    if (!t || !c || !c.real || !HX.mcp || !HX.mcp.connected || !HX.mcp.call) {
      updateMpeBadge(t && t.id, c);
      return Promise.resolve(null);
    }
    return HX.mcp.call('track_get_mpe', { track_id: t.id }, { quiet: true }).then((res) => {
      state.mpeByTrack[t.id] = (res && typeof res === 'object') ? res : null;
      if (state.trackId === t.id) updateMpeBadge(t.id, c);
      return state.mpeByTrack[t.id];
    }).catch(() => {
      state.mpeByTrack[t.id] = null;
      if (state.trackId === t.id) updateMpeBadge(t.id, c);
      return null;
    });
  }

  function spanOverlaps(a0, a1, b0, b1) {
    return a0 < b1 - 1e-9 && b0 < a1 - 1e-9;
  }

  function channelFreeOver(notes, ch, t, len) {
    const end = t + len;
    return !(notes || []).some((n) => (typeof n.channel === 'number' ? n.channel : 1) === ch && spanOverlaps(n.t, n.t + n.len, t, end));
  }

  function pickMemberChannel(notes, t, len, mpe, opts) {
    const m = activeMpe(mpe);
    if (!m) return 1;
    const members = m.memberChannels.filter((ch) => ch !== m.globalChannel);
    if (!members.length) return 1;
    for (let i = 0; i < members.length; i++) {
      if (channelFreeOver(notes, members[i], t, len)) return members[i];
    }
    /* every member is busy: the one whose sounding notes (over [t, t+len)) end earliest frees first */
    let bestCh = members[0];
    let bestEnd = Infinity;
    for (let i = 0; i < members.length; i++) {
      const ch = members[i];
      let lastEnd = -Infinity;
      (notes || []).forEach((n) => {
        if ((typeof n.channel === 'number' ? n.channel : 1) === ch && spanOverlaps(n.t, n.t + n.len, t, t + len)) {
          const e = n.t + n.len;
          if (e > lastEnd) lastEnd = e;
        }
      });
      if (lastEnd < bestEnd) {
        bestEnd = lastEnd;
        bestCh = ch;
      }
    }
    if (!(opts && opts.quiet) && HX.toast) {
      HX.toast('All MPE member channels are busy here; using channel ' + bestCh + '.', 3200);
    }
    return bestCh;
  }

  function pitchName(p) {
    const n = Math.max(0, Math.min(127, Math.round(p)));
    if (state.tuningId && state.tuningId !== '12tet' && HX.midiTools && HX.midiTools.microtonalPitchLabel) {
      return HX.midiTools.microtonalPitchLabel(n, state.tuningId);
    }
    return NOTE_NAMES[n % 12] + (Math.floor(n / 12) - 1);
  }

  function setTuningSystem(tuningId) {
    const MT = HX.midiTools;
    const tid = (MT && MT.TUNING_SYSTEMS && MT.TUNING_SYSTEMS[tuningId]) ? tuningId : '12tet';
    state.tuningId = tid;
    if (state.tuningSel) state.tuningSel.value = tid;
    const tuning = MT && MT.getTuning ? MT.getTuning(tid) : { id: tid, count: 12, cents: [] };
    if (S && S.session) S.session.tuningId = tid;
    /* Sync with any hx_midi_microtuner plugin on the active track or session */
    const pair = currentPair();
    if (pair && pair.track && Array.isArray(pair.track.devices) && HX.mcp && HX.mcp.connected && HX.mcp.call) {
      const mtDev = pair.track.devices.find((d) => d && /microtuner|hx_midi_microtuner/i.test(String(d.id || d.uri || d.name || '')));
      if (mtDev && typeof mtDev.index === 'number') {
        const idxMap = Object.keys((MT && MT.TUNING_SYSTEMS) || {});
        const pIdx = Math.max(0, idxMap.indexOf(tid));
        HX.mcp.call('plugin_set_parameter_by_index_value', {
          id: pair.track.id,
          pluginIndex: mtDev.index,
          parameterIndex: 0,
          value: pIdx,
        }, { quiet: true }).catch(() => {});
      }
    }
    if (HX.emit) HX.emit('tuning-system', tuning);
    state.dirty = true;
    draw();
    return tuning;
  }

  function loadScalaFile(text, name) {
    if (!HX.midiTools || !HX.midiTools.registerCustomTuning) return null;
    const parsed = HX.midiTools.registerCustomTuning(text, name);
    if (!parsed) {
      if (HX.toast) HX.toast('Could not parse Scala (.scl/.ascl) tuning file', 3200);
      return null;
    }
    if (state.tuningSel && typeof document !== 'undefined') {
      const exists = Array.from(state.tuningSel.options || []).some((o) => o.value === parsed.id);
      if (!exists) state.tuningSel.append(h('option', { value: parsed.id }, parsed.label));
    }
    setTuningSystem(parsed.id);
    if (HX.toast) HX.toast('Loaded tuning: ' + parsed.label + ' (' + parsed.count + ' notes)', 2800);
    return parsed;
  }

  function cloneNoteMpe(mpe) {
    if (!mpe || typeof mpe !== 'object') return null;
    if (HX.prMpeMulti && HX.prMpeMulti.cloneMpe) return HX.prMpeMulti.cloneMpe(mpe);
    const cp = (arr) => Array.isArray(arr)
      ? arr.map((pt) => ({ t: Math.max(0, Math.min(1, Number(pt.t) || 0)), v: Number(pt.v) || 0 }))
      : [];
    return { bend: cp(mpe.bend), slide: cp(mpe.slide), pressure: cp(mpe.pressure), poly_pressure: cp(mpe.poly_pressure) };
  }

  function cloneNotes(list) {
    return (list || []).map((n) => {
      const out = {
        noteId: n.noteId != null ? String(n.noteId) : '',
        t: n.t,
        len: n.len,
        pitch: n.pitch,
        vel: n.vel,
        channel: typeof n.channel === 'number' ? n.channel : 1,
      };
      if (typeof n.probability === 'number' && !isNaN(n.probability)) {
        out.probability = Math.max(0, Math.min(100, Math.round(n.probability)));
      }
      if (n.velRange != null && n.velRange > 0) out.velRange = n.velRange;
      if (typeof n.releaseVelocity === 'number' && !isNaN(n.releaseVelocity)) {
        out.releaseVelocity = Math.max(0, Math.min(127, Math.round(n.releaseVelocity)));
      }
      if (n.mpe) {
        const cloned = cloneNoteMpe(n.mpe);
        if (cloned) out.mpe = cloned;
      }
      return out;
    });
  }

  function pxPerBeat() {
    return (typeof state.pxPerBeat === 'number' && state.pxPerBeat > 0) ? state.pxPerBeat : (state.zoom || 48);
  }

  function adaptiveGridBeats(z) {
    return z < 5 ? 4 : z < 16 ? 1 : z >= 120 ? 0.125 : 0.25;
  }

  function pageGridBeats() {
    if (state.grid === 'off') return 0;
    if (state.grid !== 'auto' && state.grid !== 'adaptive') return parseFloat(state.grid) || 0.25;
    const z = pxPerBeat();
    /* Grid: Auto follows Arrangement's fixed grid/triplet when set, using Piano Roll's own zoom (pxPerBeat) for adaptive spacing */
    if (HX.arrange && HX.arrange.snapBeats) {
      if (S && S.ui && S.ui.grid === 'adaptive') {
        const base = adaptiveGridBeats(z);
        return S.ui.triplet ? base * (2 / 3) : base;
      }
      return HX.arrange.snapBeats(z) || 0.25;
    }
    return adaptiveGridBeats(z);
  }

  function snapBeat(b, ev) {
    if (ev && (ev.metaKey || ev.ctrlKey || ev.altKey)) return Math.max(0, b);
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
    /* the meter as the engine last reported it (session.meter); session.sig is only set by a local change and is
       missing (or stale) on a session opened in 3/4, 6/8 or 7/8 */
    const sig = (S && S.session && (S.session.meter || S.session.sig)) || [4, 4];
    const num = Number(sig[0]) > 0 ? Number(sig[0]) : 4, den = Number(sig[1]) > 0 ? Number(sig[1]) : 4;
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

  async function reloadClipNotes(op, v) {
    const c = findC(op.key);
    if (!c || !c.real || !HX.loadClipNotes) return;
    const hasCcList = !!(HX.mcp && Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('midi_cc_list'));
    const fallbackMpe = !hasCcList && v && Array.isArray(v.notes)
      ? new Map(v.notes.filter((n) => n && n.noteId != null && n.mpe).map((n) => [String(n.noteId), cloneNoteMpe(n.mpe)]))
      : null;
    const fallbackMeta = v && Array.isArray(v.notes)
      ? new Map(v.notes.filter((n) => n && n.noteId != null).map((n) => [String(n.noteId), {
        probability: n.probability,
        velRange: n.velRange,
        releaseVelocity: n.releaseVelocity,
      }]))
      : null;
    await HX.loadClipNotes(c);
    if (Array.isArray(c.notes)) {
      let restored = false;
      c.notes.forEach((n) => {
        const key = String(n.noteId);
        if (fallbackMpe && !n.mpe && fallbackMpe.has(key)) {
          n.mpe = cloneNoteMpe(fallbackMpe.get(key));
          restored = true;
        }
        if (fallbackMeta && fallbackMeta.has(key)) {
          const m = fallbackMeta.get(key);
          if (n.probability == null && typeof m.probability === 'number') { n.probability = m.probability; restored = true; }
          if (n.velRange == null && m.velRange > 0) { n.velRange = m.velRange; restored = true; }
          if (n.releaseVelocity == null && typeof m.releaseVelocity === 'number') { n.releaseVelocity = m.releaseVelocity; restored = true; }
        }
      });
      if (restored) {
        state.dirty = true;
        HX.emit('midiNotes', c.id);
      }
    }
  }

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
    done: (op, v) => reloadClipNotes(op, v),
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
    done: (op, v) => reloadClipNotes(op, v),
  };

  /* an expression lane (Pitch Bend, Slide = CC 74, Pressure) of one note: written to the engine's MIDI controllers
     (midi_cc_write, its undo step "edit midi controller"); before/after carry the notes (with their lanes) for the view */
  H.midiExpr = {
    undo: 'edit midi controller',
    get: (op) => { const c = findC(op.key); return c ? { notes: cloneNotes(c.notes) } : null; },
    apply(op, v) {
      const c = findC(op.key);
      if (!c || !v) return;
      c.notes = cloneNotes(v.notes);
      state.dirty = true;
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('midiNotes', c.id);
    },
    call: (op, v) => (v && v.write ? { tool: 'midi_cc_write', args: v.write } : null),
    done: (op, v) => reloadClipNotes(op, v),
  };

  /* the pitch-bend range a lane's semitones are scaled by: the track's MPE member bend range, else 48 (the lane's own scale) */
  function bendRangeFor(trackId) {
    const m = (state.mpeByTrack && state.mpeByTrack[trackId]) || (HX.mpe && HX.mpe.state && HX.mpe.state[trackId]) || null;
    const r = m && (m.member_bend_range != null ? m.member_bend_range : m.memberBendRange);
    return Number(r) > 0 ? Number(r) : 48;
  }

  /* one click in an expression lane: one history step, sent to the engine when the clip is the engine's and it can */
  function commitLaneEdit(note, laneId, beforePts) {
    const pair = currentPair();
    if (!pair || !note) return null;
    const c = pair.clip;
    const M = HX.prMpeMulti;
    const canWrite = c.real && HX.mcp && HX.mcp.connected && Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('midi_cc_write');
    if (laneId === 'velocity' || laneId === 'release_vel' || !M || !M.laneWriteArgs || !canWrite) {
      state.dirty = true;
      draw();
      return null;
    }
    const after = cloneNotes(c.notes);
    const before = cloneNotes(c.notes);
    const b = before.find((n) => String(n.noteId) === String(note.noteId));
    if (b) {
      b.mpe = b.mpe || { bend: [], slide: [], pressure: [], poly_pressure: [] };
      b.mpe[laneId] = (beforePts || []).map((p) => ({ t: p.t, v: p.v }));
    }
    const target = after.find((n) => String(n.noteId) === String(note.noteId)) || note;
    const pts = (target.mpe && target.mpe[laneId]) || [];
    const write = M.laneWriteArgs(c.id, target, laneId, pts, bendRangeFor(pair.track.id));
    if (!write) { state.dirty = true; draw(); return null; }
    const label = { bend: 'Edit pitch bend', slide: 'Edit slide', pressure: 'Edit pressure', poly_pressure: 'Edit poly aftertouch' }[laneId] || 'Edit expression';
    return HX.commit(label, [{
      trackId: pair.track.id,
      param: 'midiExpr',
      key: c.id,
      before: { notes: before },
      after: { notes: after, write },
    }]);
  }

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
    if (state.chanceInp) {
      const pVal = sel.length ? (typeof sel[0].probability === 'number' ? sel[0].probability : 100) : 100;
      state.chanceInp.value = String(Math.round(pVal));
    }
    if (state.velRangeInp) {
      const vrVal = sel.length ? (sel[0].velRange != null ? sel[0].velRange : 0) : 0;
      state.velRangeInp.value = String(Math.round(vrVal));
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
      let chCount = 0;
      spec.edits.forEach((ed) => {
        if (typeof ed.channel !== 'number') return;
        const b = (beforeNotes || []).find((n) => String(n.noteId) === String(ed.noteId));
        if (!b) return;
        const cur = typeof b.channel === 'number' ? b.channel : 1;
        if (ed.channel !== cur) chCount++;
      });
      const sendEdit = () => {
        const op = {
          trackId: t.id,
          param: 'midiNotes',
          key: c.id,
          before: { notes: cloneNotes(beforeNotes), edits: [] },
          after: { notes: afterNotes, edits: spec.edits },
        };
        return HX.commit(label, (spec.preOps || []).concat([op], spec.extraOps || []));
      };
      if (chCount > 0) {
        const body = (chCount === 1 ? '1 note moves' : chCount + ' notes move') + ' to another MIDI channel. Their expression stays on the old channel.';
        return Promise.resolve(HX.confirm ? HX.confirm('Change MIDI channel?', body, 'Change channel') : false).then((yes) => {
          if (!yes) {
            c.notes = cloneNotes(beforeNotes);
            state.dirty = true;
            if (HX.arrange) HX.arrange.dirty = true;
            HX.emit('midiNotes', c.id);
            return { cancelled: true };
          }
          return sendEdit();
        });
      }
      return sendEdit();
    }
    const op = {
      trackId: t.id,
      param: 'midiNotesImport',
      key: c.id,
      before: { notes: cloneNotes(beforeNotes), added: [] },
      after: { notes: afterNotes, added: spec.added },
    };
    return HX.commit(label, (spec.preOps || []).concat([op], spec.extraOps || []));
  }

  function gridDivisionLabel(g) {
    if (Math.abs(g - 4) < 1e-4) return '1 bar';
    if (Math.abs(g - 2) < 1e-4) return '1/2';
    if (Math.abs(g - 1) < 1e-4) return '1/4';
    if (Math.abs(g - 0.5) < 1e-4) return '1/8';
    if (Math.abs(g - 0.25) < 1e-4) return '1/16';
    if (Math.abs(g - 0.125) < 1e-4) return '1/32';
    if (Math.abs(g - 1 / 3) < 1e-3) return '1/8T';
    if (Math.abs(g - 1 / 6) < 1e-3) return '1/16T';
    return g.toFixed(3).replace(/\.?0+$/, '') + ' beats';
  }

  function quantiseNotes(opts) {
    const f = currentPair();
    if (!f) return null;
    const c = f.clip;
    const all = c.notes || [];
    if (!all.length) {
      if (HX.toast) HX.toast('No notes to quantise');
      return null;
    }
    const sel = selectedNotes(c);
    const targetIds = new Set((sel.length ? sel : all).map((n) => n.noteId));
    const g = (opts && typeof opts.grid === 'number' && opts.grid > 0) ? opts.grid : (pageGridBeats() || 0.25);
    const rawStrength = opts && typeof opts.strength === 'number' ? opts.strength : (typeof state.quantStrength === 'number' ? state.quantStrength : 1);
    const strength = Math.max(0, Math.min(1, rawStrength));
    const adjustStart = opts && typeof opts.adjustStart === 'boolean' ? opts.adjustStart : state.quantAdjustStart !== false;
    const adjustEnd = opts && typeof opts.adjustEnd === 'boolean' ? opts.adjustEnd : !!state.quantAdjustEnd;
    if (!adjustStart && !adjustEnd) return null;
    const before = cloneNotes(all);
    const next = cloneNotes(all);
    const edits = [];
    next.forEach((n) => {
      if (!targetIds.has(n.noteId)) return;
      const origT = n.t;
      const origEnd = n.t + n.len;
      let nextT = origT;
      let nextLen = n.len;
      if (adjustStart) {
        const snapped = Math.max(0, Math.round(origT / g) * g);
        nextT = Math.max(0, origT + (snapped - origT) * strength);
      }
      if (adjustEnd) {
        const snappedEnd = Math.max(nextT + MIN_LEN, Math.round(origEnd / g) * g);
        const targetEnd = origEnd + (snappedEnd - origEnd) * strength;
        nextLen = Math.max(MIN_LEN, targetEnd - nextT);
      }
      const ed = { noteId: n.noteId };
      let ch = false;
      if (Math.abs(nextT - origT) > 1e-6) { n.t = nextT; ed.startBeats = nextT; ch = true; }
      if (Math.abs(nextLen - n.len) > 1e-6) { n.len = nextLen; ed.lengthBeats = nextLen; ch = true; }
      if (ch) edits.push(ed);
    });
    if (!edits.length) {
      if (HX.toast) HX.toast('Already on the ' + gridDivisionLabel(g) + ' grid');
      return null;
    }
    const pct = strength < 1 ? ' (' + Math.round(strength * 100) + '%)' : '';
    const msg = 'Quantised ' + edits.length + ' ' + (edits.length === 1 ? 'note' : 'notes') + ' to ' + gridDivisionLabel(g) + pct;
    const extraOps = moveLaneOps(f, c, before, next);
    const res = commitGesture(f.track, c, 'Quantise notes', before, { edits, afterNotes: next, extraOps });
    if (HX.toast) HX.toast(msg);
    return res;
  }

  /* ── Quantize Settings Dialog (⇧⌘U) ── */
  let quantDlgEl = null;
  function closeQuantizeDialog() {
    if (quantDlgEl && quantDlgEl.parentNode) quantDlgEl.parentNode.removeChild(quantDlgEl);
    quantDlgEl = null;
  }
  function openQuantizeDialog() {
    if (typeof document === 'undefined' || !document.body) return null;
    closeQuantizeDialog();
    const gridSel = h('select.hx-lp-select', { 'aria-label': 'Quantize To grid' },
      h('option', { value: 'auto' }, 'Current Grid'),
      h('option', { value: '1' }, '1/4'),
      h('option', { value: '0.5' }, '1/8'),
      h('option', { value: String(1 / 3) }, '1/8 Triplet'),
      h('option', { value: '0.25' }, '1/16'),
      h('option', { value: String(1 / 6) }, '1/16 Triplet'),
      h('option', { value: '0.125' }, '1/32'),
      h('option', { value: String(1 / 12) }, '1/32 Triplet'));
    gridSel.value = state.quantGrid || 'auto';
    const chkStart = h('input', { type: 'checkbox', 'aria-label': 'Adjust Note Start' });
    chkStart.checked = state.quantAdjustStart !== false;
    const chkEnd = h('input', { type: 'checkbox', 'aria-label': 'Adjust Note End' });
    chkEnd.checked = !!state.quantAdjustEnd;
    const amtVal = h('span.hx-lp-val', null, Math.round((state.quantStrength != null ? state.quantStrength : 1) * 100) + '%');
    const amtRange = h('input', {
      type: 'range', min: '0', max: '100', step: '1',
      value: String(Math.round((state.quantStrength != null ? state.quantStrength : 1) * 100)),
      'aria-label': 'Quantize Amount',
      oninput: (e) => { amtVal.textContent = e.target.value + '%'; },
    });
    const apply = () => {
      state.quantGrid = gridSel.value;
      state.quantAdjustStart = !!chkStart.checked;
      state.quantAdjustEnd = !!chkEnd.checked;
      state.quantStrength = Math.max(0, Math.min(1, Number(amtRange.value) / 100));
      const g = gridSel.value === 'auto' ? (pageGridBeats() || 0.25) : (parseFloat(gridSel.value) || 0.25);
      quantiseNotes({ grid: g, strength: state.quantStrength, adjustStart: state.quantAdjustStart, adjustEnd: state.quantAdjustEnd });
      closeQuantizeDialog();
    };
    const box = h('div.hx-lp-dialog', { role: 'dialog', 'aria-label': 'Quantize Settings' },
      h('div.hx-lp-dlg-hdr', null,
        h('strong', null, 'Quantize Settings'),
        h('button.btn.sm', { type: 'button', 'aria-label': 'Close', onclick: closeQuantizeDialog }, '×')),
      h('div.hx-lp-dlg-row', null, h('span', null, 'Quantize To'), gridSel),
      h('div.hx-lp-dlg-row', null,
        h('span', null, 'Adjust Note'),
        h('label.hx-lp-chk', null, chkStart, 'Start'),
        h('label.hx-lp-chk', null, chkEnd, 'End')),
      h('div.hx-lp-dlg-row', null, h('span', null, 'Amount'), amtRange, amtVal),
      h('div.hx-lp-dlg-actions', null,
        h('button.btn', { type: 'button', onclick: closeQuantizeDialog }, 'Cancel'),
        h('button.btn.primary', { type: 'button', onclick: apply }, 'Quantize')));
    const backdrop = h('div.hx-lp-modal-backdrop', {
      onclick: (e) => { if (e.target === backdrop) closeQuantizeDialog(); },
    }, box);
    document.body.appendChild(backdrop);
    quantDlgEl = backdrop;
    return backdrop;
  }

  /* ── Note Stretch Marker: proportionally stretch/compress selected notes ── */
  function selectionSpan(c) {
    const sel = selectedNotes(c);
    if (sel.length < 2) return null;
    let minT = Infinity, maxEnd = -Infinity;
    for (let i = 0; i < sel.length; i++) {
      if (sel[i].t < minT) minT = sel[i].t;
      if (sel[i].t + sel[i].len > maxEnd) maxEnd = sel[i].t + sel[i].len;
    }
    if (!isFinite(minT) || !isFinite(maxEnd) || maxEnd - minT <= 1e-6) return null;
    return { minT, maxEnd, span: maxEnd - minT, count: sel.length };
  }

  function stretchSelected(factor, anchorSide) {
    const f = currentPair();
    if (!f) return null;
    const c = f.clip;
    const sp = selectionSpan(c);
    if (!sp) return null;
    /* stretched to the left from its right edge, the selection stops at the clip's start (its notes used to be pressed
       together there) */
    const roomF = anchorSide === 'right' && sp.span > 0 ? Math.max(0.1, sp.maxEnd / sp.span) : 8;
    const scale = Math.max(0.1, Math.min(8, roomF, Number(factor) || 1));
    if (Math.abs(scale - 1) < 1e-5) return null;
    const before = cloneNotes(c.notes);
    const next = cloneNotes(c.notes);
    const anchor = anchorSide === 'right' ? sp.maxEnd : sp.minT;
    const edits = [];
    next.forEach((n) => {
      if (!state.selected.has(n.noteId)) return;
      const newT = anchorSide === 'right'
        ? Math.max(0, anchor - (anchor - n.t) * scale)
        : Math.max(0, anchor + (n.t - anchor) * scale);
      const newLen = Math.max(MIN_LEN, n.len * scale);
      const ed = { noteId: n.noteId };
      let ch = false;
      if (Math.abs(newT - n.t) > 1e-6) { n.t = Number(newT.toFixed(6)); ed.startBeats = n.t; ch = true; }
      if (Math.abs(newLen - n.len) > 1e-6) { n.len = Number(newLen.toFixed(6)); ed.lengthBeats = n.len; ch = true; }
      if (ch) edits.push(ed);
    });
    if (!edits.length) return null;
    const extraOps = moveLaneOps(f, c, before, next);
    return commitGesture(f.track, c, 'Stretch notes', before, { edits, afterNotes: next, extraOps });
  }

  /* ── Interactive E Note Chop / Split (atomic delete+add via midi_note_edit) ── */
  function buildAtomicReplaceEdits(deletes, added) {
    const edits = [];
    (deletes || []).forEach((d) => {
      if (d && d.noteId != null && d.noteId !== '') {
        edits.push({ noteId: d.noteId, delete: true });
      }
    });
    (added || []).forEach((n) => {
      const item = {
        add: true,
        note: Math.max(MIN_PITCH, Math.min(MAX_PITCH, Math.round(n.pitch))),
        startBeats: Math.max(0, Number(n.t) || 0),
        lengthBeats: Math.max(MIN_LEN, Number(n.len) || 0.25),
        velocity: Math.max(1, Math.min(127, Math.round(n.vel != null ? n.vel : 100))),
        channel: typeof n.channel === 'number' ? Math.max(1, Math.min(16, Math.round(n.channel))) : 1,
      };
      if (typeof n.probability === 'number') item.probability = Math.max(0, Math.min(100, Math.round(n.probability)));
      if (n.velRange != null && n.velRange > 0) item.vel_range = Math.max(0, Math.min(127, Math.round(n.velRange)));
      edits.push(item);
    });
    return edits;
  }

  function chopNoteAt(targetNotes, splitBeat, parts) {
    const f = currentPair();
    if (!f) return null;
    const c = f.clip;
    const list = Array.isArray(targetNotes) ? targetNotes : (targetNotes ? [targetNotes] : selectedNotes(c));
    if (!list.length) return null;
    const before = cloneNotes(c.notes);
    const stamp = Date.now();
    const delIds = new Set();
    const deletes = [];
    const added = [];
    let seq = 0;
    const splitParts = parts && parts >= 2 ? Math.max(2, Math.min(16, Math.round(parts))) : 0;

    list.forEach((n) => {
      if (!n || n.len < MIN_LEN * 2) return;
      if (splitParts >= 2) {
        /* a short note takes fewer pieces: none shorter than MIN_LEN, and together never longer than the note was */
        const nParts = Math.max(2, Math.min(splitParts, Math.floor(n.len / MIN_LEN + 1e-9)));
        const pieceLen = n.len / nParts;
        delIds.add(n.noteId);
        deletes.push({ noteId: n.noteId, delete: true });
        for (let i = 0; i < nParts; i++) {
          added.push({
            noteId: 'chop_' + stamp + '_' + (++seq),
            t: Number((n.t + i * pieceLen).toFixed(6)),
            len: Number(pieceLen.toFixed(6)),
            pitch: n.pitch,
            vel: n.vel,
            channel: typeof n.channel === 'number' ? n.channel : 1,
            probability: n.probability,
            velRange: n.velRange,
          });
        }
      } else {
        let cut = typeof splitBeat === 'number' && splitBeat > n.t + MIN_LEN && splitBeat < n.t + n.len - MIN_LEN
          ? splitBeat
          : (n.t + n.len / 2);
        const l1 = Number((cut - n.t).toFixed(6));
        const l2 = Number((n.t + n.len - cut).toFixed(6));
        if (l1 < MIN_LEN || l2 < MIN_LEN) return;
        delIds.add(n.noteId);
        deletes.push({ noteId: n.noteId, delete: true });
        added.push({
          noteId: 'chop_' + stamp + '_' + (++seq),
          t: n.t, len: l1, pitch: n.pitch, vel: n.vel,
          channel: typeof n.channel === 'number' ? n.channel : 1,
          probability: n.probability, velRange: n.velRange,
        });
        added.push({
          noteId: 'chop_' + stamp + '_' + (++seq),
          t: Number(cut.toFixed(6)), len: l2, pitch: n.pitch, vel: n.vel,
          channel: typeof n.channel === 'number' ? n.channel : 1,
          probability: n.probability, velRange: n.velRange,
        });
      }
    });
    if (!added.length) return null;
    const afterNotes = cloneNotes(c.notes).filter((n) => !delIds.has(n.noteId)).concat(added);
    state.selected = new Set(added.map((n) => n.noteId));
    const edits = buildAtomicReplaceEdits(deletes, added);
    return commitGesture(f.track, c, 'Chop notes', before, { edits, afterNotes });
  }

  /* how far a set of notes can move in pitch (semitones) or in time (beats) before the first of them reaches the edge
     of the range: the whole set moves by that much, so the notes keep their distance from each other */
  function groupPitchDelta(notes, delta) {
    let lo = MAX_PITCH, hi = MIN_PITCH;
    for (let i = 0; i < notes.length; i++) { const p = Number(notes[i].pitch) || 0; if (p < lo) lo = p; if (p > hi) hi = p; }
    if (!notes.length) return 0;
    return Math.max(Math.min(0, MIN_PITCH - lo), Math.min(Math.max(0, MAX_PITCH - hi), Math.round(delta) || 0));
  }
  function groupTimeDelta(notes, delta) {
    let minT = Infinity;
    for (let i = 0; i < notes.length; i++) { const t = Number(notes[i].t) || 0; if (t < minT) minT = t; }
    if (!notes.length || !Number.isFinite(delta)) return 0;
    return Math.max(-Math.max(0, minT), delta);
  }

  function transposeSelected(delta) {
    const f = currentPair();
    if (!f || !delta) return null;
    const c = f.clip;
    const sel = selectedNotes(c);
    if (!sel.length) return null;
    /* the selection moves as one: a chord at the top or bottom of the range (0..127) stops there together, its notes
       are never pressed onto one pitch. An octave that does not fit is not turned into a smaller step. */
    const room = groupPitchDelta(sel, delta);
    if (room !== delta && Math.abs(delta) % 12 === 0) {
      if (HX.toast) HX.toast('No room to transpose ' + (delta > 0 ? 'up' : 'down') + ' an octave');
      return null;
    }
    delta = room;
    if (!delta) return null;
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
    if (edits.length) auditionPitch(edits[0].note, sel[0].vel);
    return commitGesture(f.track, c, 'Transpose notes', before, { edits, afterNotes: next });
  }

  /* Dup with nothing selected doubles the whole clip: its notes are copied one clip length later and the MIDI region is
     made twice as long (one history step: the region's resize, then the copied notes; each is its own engine step) */
  function duplicateLoopOrSelected() {
    const f = currentPair();
    if (!f) return null;
    const c = f.clip;
    if (!selectedNotes(c).length && c.notes && c.notes.length) return duplicateWholeClip(f);
    return duplicateSelected();
  }

  /* copied notes carry copies of their expression lanes (lane points are relative to the note, so the shift is automatic);
     the engine gets one midi_cc_write per copied lane, as ops of the same commit (one history step) */
  function copyLanes(item, src, canWrite) {
    if (!canWrite || !src || !src.mpe || !HX.prMpeMulti || !HX.prMpeMulti.cloneMpe) return;
    const m = HX.prMpeMulti.cloneMpe(src.mpe);
    if (m && MPE_LANES.some((k) => m[k] && m[k].length)) item.mpe = m;
  }
  function canWriteLanes(c) {
    const M = HX.prMpeMulti;
    return !c.real || !!(M && M.laneWriteArgs && HX.mcp && HX.mcp.connected && Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('midi_cc_write'));
  }
  const MPE_LANES = ['bend', 'slide', 'pressure', 'poly_pressure'];

  /* When notes move horizontally, clear each moved note's old [oldT, oldT + oldLen] controller span first and then
     write the shifted Pitch Bend / Slide (CC74) / Pressure curves at [nt, nt + len] in the same undoable gesture. */
  function moveLaneOps(f, c, before, next) {
    const M = HX.prMpeMulti;
    if (!c || !c.real || !M || !M.laneWriteArgs || !canWriteLanes(c)) return [];
    const range = bendRangeFor(f.track.id);
    const beforeById = new Map();
    (before || []).forEach((n) => {
      if (n && n.noteId != null) beforeById.set(String(n.noteId), n);
    });
    const moved = [];
    const movedIds = new Set();
    (next || []).forEach((n) => {
      if (!n || n.noteId == null) return;
      const id = String(n.noteId);
      const b = beforeById.get(id);
      if (!b) return;
      const actualDt = n.t - b.t;
      if (Math.abs(actualDt) <= 1e-6) return;
      movedIds.add(id);
      const srcMpe = b.mpe || n.mpe;
      if (!srcMpe) return;
      const activeLanes = MPE_LANES.filter((lane) => Array.isArray(srcMpe[lane]) && srcMpe[lane].length > 0);
      if (activeLanes.length) moved.push({ before: b, after: n, actualDt, activeLanes });
    });
    if (!moved.length) return [];

    const unmoved = (before || []).filter((u) => u && !movedIds.has(String(u.noteId)));
    const beforeSnap = cloneNotes(before);
    const nextSnap = cloneNotes(next);
    const clearOps = [];
    const writeOps = [];

    moved.forEach(({ before: b, activeLanes }) => {
      const bCh = typeof b.channel === 'number' ? b.channel : 1;
      const oldT = Math.max(0, Number(b.t) || 0);
      const oldEnd = oldT + Math.max(MIN_LEN, Number(b.len) || MIN_LEN);
      activeLanes.forEach((lane) => {
        const clearWrite = M.laneWriteArgs(c.id, b, lane, [], range);
        if (!clearWrite) return;
        const keepPts = [];
        unmoved.forEach((u) => {
          const uCh = typeof u.channel === 'number' ? u.channel : 1;
          if (uCh !== bCh || !u.mpe || !Array.isArray(u.mpe[lane]) || !u.mpe[lane].length) return;
          if (!spanOverlaps(u.t, u.t + u.len, oldT, oldEnd)) return;
          const uw = M.laneWriteArgs(c.id, u, lane, u.mpe[lane], range);
          if (!uw || !Array.isArray(uw.points)) return;
          uw.points.forEach((pt) => {
            if (pt.beat >= oldT - 1e-6 && pt.beat <= oldEnd + 1e-6) keepPts.push(pt);
          });
        });
        if (keepPts.length) {
          keepPts.sort((a, bPt) => a.beat - bPt.beat);
          clearWrite.points = keepPts;
        }
        const origPts = (b.mpe && b.mpe[lane]) || [];
        const undoWrite = M.laneWriteArgs(c.id, b, lane, origPts, range);
        clearOps.push({
          trackId: f.track.id,
          param: 'midiExpr',
          key: c.id,
          before: { notes: cloneNotes(beforeSnap), write: undoWrite },
          after: { notes: cloneNotes(nextSnap), write: clearWrite },
        });
      });
    });

    moved.forEach(({ before: b, after: n, activeLanes }) => {
      activeLanes.forEach((lane) => {
        const pts = (n.mpe && Array.isArray(n.mpe[lane]) && n.mpe[lane].length)
          ? n.mpe[lane]
          : ((b.mpe && b.mpe[lane]) || []);
        if (!pts.length) return;
        const moveWrite = M.laneWriteArgs(c.id, n, lane, pts, range);
        if (!moveWrite) return;
        const undoWrite = M.laneWriteArgs(c.id, n, lane, [], range);
        writeOps.push({
          trackId: f.track.id,
          param: 'midiExpr',
          key: c.id,
          before: { notes: cloneNotes(beforeSnap), write: undoWrite },
          after: { notes: cloneNotes(nextSnap), write: moveWrite },
        });
      });
    });

    return clearOps.concat(writeOps);
  }

  function laneOps(f, c, before, next, added) {
    const M = HX.prMpeMulti;
    if (!c.real || !M || !M.laneWriteArgs) return [];
    const range = bendRangeFor(f.track.id);
    const ops = [];
    added.forEach((n) => {
      if (!n.mpe) return;
      MPE_LANES.forEach((lane) => {
        const pts = n.mpe[lane];
        if (!pts || !pts.length) return;
        const write = M.laneWriteArgs(c.id, n, lane, pts, range);
        if (write) ops.push({ trackId: f.track.id, param: 'midiExpr', key: c.id, before: { notes: before }, after: { notes: next, write } });
      });
    });
    return ops;
  }

  /* how long a clip is in the beats its notes count: with a tempo map not the length it has on the view's axis */
  const noteSpan = (c) => (HX.noteLen ? HX.noteLen(c.start, c.len) : c.len);
  const viewSpan = (c, beats) => (HX.viewLen ? HX.viewLen(c.start, beats) : beats);

  function duplicateWholeClip(f) {
    const c = f.clip;
    const span = Math.max(MIN_LEN, Number(noteSpan(c)) || 0);
    const before = cloneNotes(c.notes);
    const canLanes = canWriteLanes(c);
    const added = (c.notes || []).map((n, idx) => {
      const item = { noteId: 'dup_' + Date.now() + '_' + idx, t: n.t + span, len: n.len, pitch: n.pitch, vel: n.vel, channel: typeof n.channel === 'number' ? n.channel : 1 };
      copyLanes(item, n, canLanes);
      return item;
    });
    if (!added.length) return null;
    const next = cloneNotes(c.notes).concat(added);
    state.selected = new Set(added.map((n) => n.noteId));
    const ops = [];
    if (H.regionTrim) {
      ops.push({ trackId: f.track.id, param: 'regionTrim', key: c.id, before: { start: c.start, len: c.len }, after: { start: c.start, len: viewSpan(c, noteSpan(c) + span) } });
    }
    ops.push({
      trackId: f.track.id,
      param: 'midiNotesImport',
      key: c.id,
      before: { notes: before, added: [] },
      after: { notes: next, added },
    });
    laneOps(f, c, before, next, added).forEach((o) => ops.push(o));
    return HX.commit('Duplicate clip', ops);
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
    const mpe = c.real ? mpeForTrack(f.track.id) : null;
    const pool = cloneNotes(c.notes);
    const canLanes = canWriteLanes(c);
    let busyCh = null;   // one toast for the whole duplicate, not one per note
    const added = sel.map((n, idx) => {
      const nt = n.t + span;
      let ch = typeof n.channel === 'number' ? n.channel : 1;
      if (mpe) {
        const isMember = mpe.memberChannels.indexOf(ch) !== -1 && ch !== mpe.globalChannel;
        if (!isMember || !channelFreeOver(pool, ch, nt, n.len)) {
          ch = pickMemberChannel(pool, nt, n.len, mpe, { quiet: true });
          if (busyCh === null && !channelFreeOver(pool, ch, nt, n.len)) busyCh = ch;
        }
      }
      const item = {
        noteId: 'dup_' + Date.now() + '_' + idx,
        t: nt,
        len: n.len,
        pitch: n.pitch,
        vel: n.vel,
        channel: ch,
      };
      copyLanes(item, n, canLanes);
      pool.push(item);
      return item;
    });
    if (busyCh !== null && HX.toast) HX.toast('All MPE member channels are busy here; using channel ' + busyCh + '.', 3200);
    const next = cloneNotes(c.notes).concat(added);
    state.selected = new Set(added.map((n) => n.noteId));
    const maxDupEnd = added.reduce((m, n) => Math.max(m, n.t + n.len), 0);
    const curLen = Number(noteSpan(c)) || 0;
    const preOps = [];
    if (H.regionTrim && Number.isFinite(maxDupEnd) && maxDupEnd > curLen + 1e-6 && maxDupEnd <= Math.max(4096, curLen * 4)) {
      preOps.push({
        trackId: f.track.id,
        param: 'regionTrim',
        key: c.id,
        before: { start: c.start, len: c.len },
        after: { start: c.start, len: viewSpan(c, Math.max(curLen, maxDupEnd)) },
      });
    }
    return commitGesture(f.track, c, 'Duplicate notes', before, { added, afterNotes: next, preOps, extraOps: laneOps(f, c, before, next, added) });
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
    const mpe = c.real ? mpeForTrack(f.track.id) : null;
    const ch = mpe ? pickMemberChannel(c.notes, t0, len, mpe) : 1;
    const added = [{
      noteId: 'new_' + Date.now(),
      t: t0,
      len,
      pitch: p,
      vel: 100,
      channel: ch,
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
    /* as a group: the earliest note stops at the clip's start and the others stop with it (each one clamped on its
       own used to pile them up there), and the same at the top and bottom of the pitch range */
    const dt = groupTimeDelta(sel, snappedDelta(sel[0].t, deltaBeats, ev));
    const dp = deltaPitch ? groupPitchDelta(sel, deltaPitch) : 0;
    let horizontalMoved = false;
    next.forEach((n) => {
      if (!state.selected.has(n.noteId)) return;
      const oldT = n.t;
      const nt = Math.max(0, oldT + dt);
      const np = dp ? snapPitch(n.pitch + dp) : n.pitch;
      const ed = { noteId: n.noteId };
      let changed = false;
      if (Math.abs(nt - oldT) > 1e-6) {
        ed.startBeats = nt;
        n.t = nt;
        horizontalMoved = true;
        changed = true;
      }
      if (np !== n.pitch) { ed.note = np; n.pitch = np; changed = true; }
      if (changed) edits.push(ed);
    });
    if (!edits.length) return null;
    const extraOps = horizontalMoved ? moveLaneOps(f, c, before, next) : [];
    return commitGesture(f.track, c, 'Move notes', before, { edits, afterNotes: next, extraOps });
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
    if (state.foldUsed) {
      const f = currentPair();
      const notes = f && f.clip && Array.isArray(f.clip.notes) ? f.clip.notes : [];
      if (notes.length) {
        const uniq = Array.from(new Set(notes.map((n) => Math.max(MIN_PITCH, Math.min(MAX_PITCH, Math.round(n.pitch)))))).sort((a, b) => a - b);
        if (uniq.length) return uniq;
      }
    }
    if (state.foldToScale && state.scaleId && state.scaleId !== 'none' && HX.midiTools) {
      return HX.midiTools.scalePitches(state.scaleRoot, state.scaleId, MIN_PITCH, MAX_PITCH);
    }
    return null;
  }

  function fitView() {
    const f = currentPair();
    if (!f || !state.gridCv) return;
    const c = f.clip;
    const gw = state.gridCv.clientWidth || 400;
    const gh = state.gridCv.clientHeight || 140;
    const notes = c.notes || [];
    const maxEnd = Math.max(noteSpan(c) || 4, notes.reduce((m, n) => Math.max(m, n.t + n.len), 0));
    state.zoom = Math.max(16, Math.min(240, (gw - 16) / Math.max(1, maxEnd)));
    state.scrollX = 0;
    if (notes.length) {
      const avg = notes.reduce((a, n) => a + n.pitch, 0) / notes.length;
      const vp = visiblePitches();
      if (vp && vp.length) {
        let best = vp[0];
        vp.forEach((p) => { if (Math.abs(p - avg) < Math.abs(best - avg)) best = p; });
        const row = vp.length - 1 - vp.indexOf(best);
        state.scrollY = row * ROW_H + ROW_H / 2 - gh / 2;
      } else {
        state.scrollY = (MAX_PITCH - Math.round(avg)) * ROW_H + ROW_H / 2 - gh / 2;
      }
      clampScrollY();
    }
    state.dirty = true;
    draw();
  }

  /* engine tools each MIDI tool needs (gated on the engine's tools/list; the menu hides a tool whose engine tool is missing) */
  const EDIT_TOOL = 'midi_note_edit', IMPORT_TOOL = 'midi_note_import_json_into_region';
  const MIDI_TOOL_NEEDS = {
    strum: [EDIT_TOOL], velocityRamp: [EDIT_TOOL], velocityRandomize: [EDIT_TOOL], humanizeTiming: [EDIT_TOOL], humanize: [EDIT_TOOL],
    transposeScale: [EDIT_TOOL], fitToScale: [EDIT_TOOL], recombine: [EDIT_TOOL], timeWarp: [EDIT_TOOL], velocityShaper: [EDIT_TOOL],
    chords: [IMPORT_TOOL], generateRhythm: [IMPORT_TOOL], generateSeed: [IMPORT_TOOL], generateShape: [IMPORT_TOOL], generateStacks: [IMPORT_TOOL],
    arpeggiate: [EDIT_TOOL], chop: [EDIT_TOOL],
    swing: [EDIT_TOOL], legato: [EDIT_TOOL], invert: [EDIT_TOOL], reverse: [EDIT_TOOL],
    doubleTime: [EDIT_TOOL], halfTime: [EDIT_TOOL], setProbability: [EDIT_TOOL],
  };
  function midiToolAvailable(toolName) {
    const needs = MIDI_TOOL_NEEDS[toolName];
    if (!needs) return false;
    const has = HX.mcp && typeof HX.mcp.has === 'function' ? (n) => HX.mcp.has(n) : () => true;
    return needs.every(has);
  }

  function generatorRange(c, sel) {
    if (sel && sel.length) {
      const start = Math.min(...sel.map((n) => n.t));
      const end = Math.max(...sel.map((n) => n.t + n.len));
      return { start: Math.max(0, start), lengthBeats: Math.max(0.25, end - start) };
    }
    const L = S && S.session && S.session.loop;
    const clipStart = (c && c.start) || 0;
    const clipLen = (c && noteSpan(c)) || 4;
    const rel = (b) => (HX.noteLen ? HX.noteLen(clipStart, b - clipStart) : b - clipStart);
    if (L && L.on && typeof L.start === 'number' && typeof L.end === 'number' && L.end > L.start) {
      const relStart = Math.max(0, rel(L.start));
      const relEnd = Math.min(clipLen, rel(L.end));
      if (relEnd > relStart + 1e-6) {
        return { start: relStart, lengthBeats: relEnd - relStart };
      }
    }
    return { start: 0, lengthBeats: clipLen };
  }

  function applyMidiTool(toolName, opts) {
    const f = currentPair();
    if (!f || !midiToolAvailable(toolName)) return null;
    const isOp = ['swing', 'legato', 'invert', 'reverse', 'doubleTime', 'halfTime', 'setProbability'].indexOf(toolName) >= 0;
    if (isOp && !HX.midiOps) return null;
    if (!isOp && !HX.midiTools) return null;
    const c = f.clip;
    const MT = HX.midiTools;
    const MO = HX.midiOps;
    const sel = selectedNotes(c);
    const useSel = sel.length > 0;
    const target = useSel ? sel : (c.notes || []);
    const tempo = (S && S.session && (HX.tempoOf ? HX.tempoOf(c.start, c.len) : S.session.tempo)) || 120;
    const isGen = toolName === 'generateRhythm' || toolName === 'generateSeed' || toolName === 'generateShape' || toolName === 'generateStacks';
    const range = isGen ? generatorRange(c, sel) : { start: 0, lengthBeats: noteSpan(c) || 4 };
    const o = Object.assign({
      tempo,
      root: state.scaleRoot,
      scaleId: state.scaleId,
      start: range.start,
      lengthBeats: range.lengthBeats,
    }, opts || {});

    const before = cloneNotes(c.notes);
    let res = null;
    if (toolName === 'swing') res = MO.swing(target, o);
    else if (toolName === 'legato') res = MO.legato(target, o);
    else if (toolName === 'invert') res = MO.invert(target, o);
    else if (toolName === 'reverse') res = MO.reverse(target, o);
    else if (toolName === 'doubleTime') res = MO.doubleTime(target, o);
    else if (toolName === 'halfTime') res = MO.halfTime(target, o);
    else if (toolName === 'setProbability') res = MO.setProbability(target, o);
    else if (toolName === 'strum') res = MT.strum(target, o);
    else if (toolName === 'arpeggiate') res = MT.arpeggiate(target, o);
    else if (toolName === 'chop') res = MT.chop(target, o);
    else if (toolName === 'fitToScale') res = MT.fitToScale(target, o);
    else if (toolName === 'recombine') res = MT.recombine(target, o);
    else if (toolName === 'timeWarp') res = MT.timeWarp(target, o);
    else if (toolName === 'velocityShaper') res = MT.velocityShaper(target, o);
    else if (toolName === 'velocityRamp') res = MT.velocityRamp(target, o);
    else if (toolName === 'velocityRandomize') res = MT.velocityRandomize(target, o);
    else if (toolName === 'humanizeTiming') res = MT.humanizeTiming(target, o);
    else if (toolName === 'humanize') res = MT.humanize(target, o);
    else if (toolName === 'chords') res = MT.chords(target, o);
    else if (toolName === 'transposeScale') res = MT.transposeScale(target, o);
    else if (toolName === 'generateRhythm') res = MT.generateRhythm(o);
    else if (toolName === 'generateSeed') res = MT.generateSeed(o);
    else if (toolName === 'generateShape') res = MT.generateShape(o);
    else if (toolName === 'generateStacks') res = MT.generateStacks(o);
    else return null;

    if (!res) return null;
    if (isGen && o.replace && sel.length) {
      res.deletes = sel.filter((n) => n.noteId).map((n) => ({ noteId: n.noteId, delete: true }));
    }
    if (res.edits && res.edits.length) {
      const byId = new Map(res.notes.map((n) => [n.noteId, n]));
      const next = cloneNotes(c.notes).map((n) => byId.has(n.noteId) ? cloneNotes([byId.get(n.noteId)])[0] : n);
      const mapped = res.edits.map((ed) => {
        const out = { noteId: ed.noteId };
        if (ed.start != null) out.startBeats = ed.start;
        if (ed.length != null) out.lengthBeats = ed.length;
        if (ed.pitch != null) out.note = ed.pitch;
        if (ed.velocity != null) out.velocity = ed.velocity;
        if (ed.probability != null) out.probability = ed.probability;
        if (ed.velRange != null) { out.velRange = ed.velRange; out.vel_range = ed.velRange; }
        return out;
      });
      const extraOps = moveLaneOps(f, c, before, next);
      return commitGesture(f.track, c, res.label, before, { edits: mapped, afterNotes: next, extraOps });
    }
    if (toolName === 'strum') {
      const msg = o.ms != null && !(Number(o.ms) > 0)
        ? 'Strum time is 0 ms, so no notes moved.'
        : 'No chords to strum (notes must start at the same time).';
      if (HX.toast) HX.toast(msg, 3200);
      return { noop: true, message: msg };
    }
    if (res.deletes && res.deletes.length) {
      /* Engine 0.6.0 midi_note_edit supports atomic delete + add in ONE undo step (Arpeggiate, Chop, Replace). */
      const delIds = new Set(res.deletes.map((d) => String(d.noteId)));
      const stamp = Date.now();
      const added = cloneNotes(res.added || []).map((n, i) => (n.noteId ? n : Object.assign(n, { noteId: 'new_' + stamp + '_' + i })));
      const remaining = cloneNotes(c.notes).filter((n) => !delIds.has(String(n.noteId)));
      const mpe = c.real ? mpeForTrack(f.track.id) : null;
      if (mpe && added.length) {
        const taken = remaining.slice();
        added.forEach((n) => { n.channel = pickMemberChannel(taken, n.t, n.len, mpe, { quiet: true }); taken.push(n); });
      }
      const afterNotes = remaining.concat(cloneNotes(added));
      state.selected = new Set(added.map((n) => n.noteId));
      const edits = buildAtomicReplaceEdits(res.deletes, added);
      return commitGesture(f.track, c, res.label, before, { edits, afterNotes });
    }
    if (res.added && res.added.length) {
      /* the tools leave new notes without an id: give each its own, as drawing does, so the page can select them apart */
      const stamp = Date.now();
      const added = cloneNotes(res.added).map((n, i) => (n.noteId ? n : Object.assign(n, { noteId: 'new_' + stamp + '_' + i })));
      /* on an MPE track the tools' new notes take free member channels, as drawn notes do (never the global channel) */
      const mpe = c.real ? mpeForTrack(f.track.id) : null;
      if (mpe) {
        const taken = cloneNotes(c.notes);
        added.forEach((n) => { n.channel = pickMemberChannel(taken, n.t, n.len, mpe, { quiet: true }); taken.push(n); });
      }
      const afterNotes = cloneNotes(c.notes).concat(cloneNotes(added));
      return commitGesture(f.track, c, res.label, before, { added, afterNotes });
    }
    return null;
  }

  function maxScrollY() {
    const vp = visiblePitches();
    const rows = vp ? vp.length : (MAX_PITCH - MIN_PITCH + 1);
    const gh = (state.gridCv && state.gridCv.clientHeight) || 140;
    const visibleRows = Math.max(1, Math.floor(gh / ROW_H));
    return Math.max(0, (rows - visibleRows) * ROW_H);
  }

  function clampScrollY() {
    state.scrollY = Math.max(0, Math.min(maxScrollY(), state.scrollY));
  }

  /* how far right the grid scrolls: to one bar past the clip's end (or its last note, if a note runs past it) at the
     right edge, never on into empty grid for ever */
  function maxScrollX() {
    const f = currentPair();
    const c = f && f.clip;
    let end = (c && c.len > 0) ? noteSpan(c) : 4;
    const ns = c && c.notes;
    if (Array.isArray(ns)) {
      for (let i = 0; i < ns.length; i++) { const n = ns[i]; const e = n ? (Number(n.t) || 0) + (Number(n.len) || 0) : 0; if (e > end) end = e; }
    }
    const gw = (state.gridCv && state.gridCv.clientWidth) || 600;
    return Math.max(0, (end + 4) * state.zoom - gw);
  }

  /* the zoom buttons: the beat in the middle of the grid stays there, and the view never ends up past the clip's end
     (zooming out used to leave the scroll where it was, showing empty grid beyond the last bar) */
  function zoomAroundCentre(factor) {
    const gw = (state.gridCv && state.gridCv.clientWidth) || 600;
    const z0 = state.zoom > 0 ? state.zoom : 48;
    const mid = (gw / 2 + (Number(state.scrollX) || 0)) / z0;
    state.zoom = Math.max(16, Math.min(240, z0 * (factor > 0 ? factor : 1)));
    state.scrollX = mid * state.zoom - gw / 2;
    clampScrollX();
    state.dirty = true;
    draw();
  }

  function clampScrollX() {
    const v = Number(state.scrollX);
    state.scrollX = Math.max(0, Math.min(maxScrollX(), Number.isFinite(v) ? v : 0));
  }

  /* change the rows (fold, key, scale) but keep the pitch in the middle of the view in the middle, so folding never
     leaves the notes off screen */
  function relayoutRows(change) {
    const gh = (state.gridCv && state.gridCv.clientHeight) || 140;
    const mid = pitchOfY(gh / 2);
    change();
    const vp = visiblePitches();
    let row;
    if (vp && vp.length) {
      let p = vp[0];
      vp.forEach((q) => { if (Math.abs(q - mid) < Math.abs(p - mid)) p = q; });
      row = vp.length - 1 - vp.indexOf(p);
    } else {
      row = MAX_PITCH - mid;
    }
    state.scrollY = row * ROW_H + ROW_H / 2 - gh / 2;
    clampScrollY();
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

  /* ── Multi-clip ghost notes, MPE expression lanes, velocity deviation & Live 12 transforms ── */
  function renderMultiClipBar() {
    const bar = state.multiClipBar;
    if (!bar) return;
    bar.innerHTML = '';
    const f = currentPair();
    if (!f || !state.ghostClips || !state.ghostClips.length) {
      bar.hidden = true;
      return;
    }
    bar.hidden = false;
    const activePill = h('button.pr-mc-pill.on', {
      type: 'button',
      'aria-pressed': 'true',
      style: { '--mc': f.track.color || '#8eaab8' },
      onclick: () => {},
    }, h('i.pr-mc-dot'), (f.clip.name || f.track.name || 'Active'));
    bar.append(activePill);
    state.ghostClips.forEach((gc) => {
      const pill = h('button.pr-mc-pill', {
        type: 'button',
        'aria-pressed': 'false',
        style: { '--mc': gc.color || '#7c9eb2' },
        title: 'Switch active editing to ' + (gc.name || gc.clipId),
        onclick: () => switchActiveClip(gc.clipId),
      }, h('i.pr-mc-dot'), gc.name || gc.clipId);
      bar.append(pill);
    });
  }

  function setGhostClips(clips) {
    const M = HX.prMpeMulti;
    const f = currentPair();
    const activeId = f ? f.clip.id : state.clipId;
    state.ghostClips = M && M.normalizeGhostClips
      ? M.normalizeGhostClips(clips, activeId)
      : (Array.isArray(clips) ? clips.slice() : []);
    renderMultiClipBar();
    state.dirty = true;
    draw();
    return state.ghostClips;
  }

  function getGhostClips() {
    return state.ghostClips.slice();
  }

  function syncMultiClipSelection(clipIds) {
    const ids = Array.isArray(clipIds) ? clipIds : (S && S.ui && Array.isArray(S.ui.clipSel) ? S.ui.clipSel : []);
    const midiClips = [];
    const seen = new Set();
    for (let i = 0; i < ids.length; i++) {
      const id = String(ids[i]);
      if (seen.has(id)) continue;
      seen.add(id);
      const hit = HX.findClip && HX.findClip(id);
      if (hit && hit.clip && hit.clip.kind === 'midi') {
        midiClips.push({
          clipId: hit.clip.id,
          trackId: hit.track.id,
          name: hit.clip.name || hit.track.name,
          trackName: hit.track.name || '',
          color: hit.track.color || '#7c9eb2',
          start: hit.clip.start,
          notes: hit.clip.notes || [],
        });
      }
    }
    if (midiClips.length >= 2) {
      state.multiClipIds = midiClips.map((m) => m.clipId);
      return setGhostClips(midiClips);
    }
    if (state.multiClipIds && state.multiClipIds.length) {
      state.multiClipIds = [];
      return setGhostClips([]);
    }
    return state.ghostClips;
  }

  function switchActiveClip(clipId, selectNoteId) {
    if (!clipId || String(clipId) === String(state.clipId)) return false;
    const target = HX.findClip && HX.findClip(clipId);
    if (!target || !target.clip || target.clip.kind !== 'midi') return false;
    const prev = currentPair();
    const pool = [];
    if (prev && prev.clip) {
      pool.push({
        clipId: prev.clip.id,
        trackId: prev.track.id,
        name: prev.clip.name || prev.track.name,
        trackName: prev.track.name || '',
        color: prev.track.color || '#8eaab8',
        start: prev.clip.start,
        notes: prev.clip.notes || [],
      });
    }
    (state.ghostClips || []).forEach((gc) => {
      if (String(gc.clipId) !== String(clipId)) {
        const latest = HX.findClip && HX.findClip(gc.clipId);
        pool.push(latest ? {
          clipId: latest.clip.id,
          trackId: latest.track.id,
          name: latest.clip.name || latest.track.name,
          trackName: latest.track.name || '',
          color: latest.track.color || gc.color,
          start: latest.clip.start,
          notes: latest.clip.notes || [],
        } : gc);
      }
    });
    state.clipId = target.clip.id;
    state.trackId = target.track.id;
    state.selected = selectNoteId ? new Set([String(selectNoteId)]) : new Set();
    if (S && S.ui) {
      S.ui.clipId = target.clip.id;
      S.ui.trackId = target.track.id;
    }
    if (target.clip.real && !target.clip.notesLoaded && HX.mcp && HX.mcp.connected && HX.loadClipNotes) {
      HX.loadClipNotes(target.clip);
    }
    setGhostClips(pool);
    const hdrName = state.root && state.root.querySelector && state.root.querySelector('.clip-card-name');
    if (hdrName) hdrName.textContent = target.clip.name || target.track.name || 'MIDI Clip';
    if (HX.emit) HX.emit('select');
    state.dirty = true;
    draw();
    return true;
  }

  function setExpressionLane(laneId) {
    state.expressionLane = laneId || 'velocity';
    if (state.lanesCtl && state.lanesCtl.setLane) state.lanesCtl.setLane(state.expressionLane);
    return state.expressionLane;
  }

  function getExpressionLane() {
    return state.lanesCtl && state.lanesCtl.getLane ? state.lanesCtl.getLane() : state.expressionLane;
  }

  function setVelocityDeviation(range) {
    const M = HX.prMpeMulti;
    const f = currentPair();
    if (!f || !M || !M.setVelocityDeviation) return null;
    const c = f.clip;
    const before = cloneNotes(c.notes);
    const res = M.setVelocityDeviation(before, range, { selectedIds: state.selected });
    return commitGesture(f.track, c, res.label, before, { edits: res.edits, afterNotes: res.afterNotes });
  }

  function applyTransform(name, opts) {
    const M = HX.prMpeMulti;
    const f = currentPair();
    if (!f || !M || typeof M[name] !== 'function') return null;
    const c = f.clip;
    const before = cloneNotes(c.notes);
    const res = M[name](before, Object.assign({}, opts || {}, { selectedIds: state.selected }));
    if (!res) return null;
    if (res.kind === 'add') {
      if (!res.added || !res.added.length) {
        if (HX.toast) HX.toast('No notes changed for ' + (res.label || name), 1800);
        return null;
      }
      return commitGesture(f.track, c, res.label, before, {
        added: res.added,
        afterNotes: res.afterNotes,
      });
    }
    if (!res.edits || !res.edits.length) {
      if (HX.toast) HX.toast('No notes changed for ' + (res.label || name), 1800);
      return null;
    }
    return commitGesture(f.track, c, res.label, before, { edits: res.edits, afterNotes: res.afterNotes });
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
    const hasScale = state.scaleHighlight && state.scaleId && state.scaleId !== 'none' && HX.midiTools;
    const acc = HX.css('--acc') || '#e0895d';
    for (let i = 0; i < rowPitches.length; i++) {
      const p = rowPitches[i];
      const y = yOfPitch(p);
      if (y < -ROW_H || y > gh + ROW_H) continue;
      const isBlack = BLACK.has(p % 12);
      const isRoot = hasScale && (p % 12 === state.scaleRoot);
      const outOfScale = hasScale && !HX.midiTools.inScale(p, state.scaleRoot, state.scaleId);
      const isPressedKey = p === state.activeKeyPitch;
      kctx.fillStyle = isPressedKey ? acc : (outOfScale ? bg0 : (isBlack ? bg0 : bg2));
      kctx.fillRect(0, y, KEY_W - 1, ROW_H - 1);
      if (isRoot && !isPressedKey) {
        kctx.fillStyle = acc;
        kctx.fillRect(KEY_W - 4, y + 1, 3, ROW_H - 3);
      }
      if (p % 12 === 0 || vp || isRoot || isPressedKey) {
        kctx.fillStyle = isPressedKey ? bg0 : (isRoot ? tx0 : tx2);
        kctx.font = '9px ' + mono;
        kctx.fillText(pitchName(p), 4, y + ROW_H - 2);
      }
      ctx.fillStyle = outOfScale ? bg0 : (isBlack ? bg0 : bg1);
      ctx.fillRect(0, y, gw, ROW_H);
      if (outOfScale) {
        ctx.fillStyle = tx2;
        ctx.globalAlpha = 0.055;
        ctx.fillRect(0, y, gw, ROW_H);
        ctx.globalAlpha = 1;
      }
      if (isRoot) {
        ctx.fillStyle = acc;
        ctx.globalAlpha = 0.07;
        ctx.fillRect(0, y, gw, ROW_H);
        ctx.globalAlpha = 1;
      }
      ctx.fillStyle = grid1;
      ctx.fillRect(0, y + ROW_H - 1, gw, 1);
    }

    if (HX.prChords && HX.prChords.shade) HX.prChords.shade(ctx, { clipStart: c.start || 0, xOfBeat, yOfPitch, rowH: ROW_H, gw, gh, rowPitches, scaleOn: !!hasScale });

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
      if (isBar && b >= 0) {
        ctx.globalAlpha = 0.75;
        ctx.fillStyle = tx2;
        ctx.font = '600 9px ' + mono;
        ctx.fillText(String(Math.round(b / 4) + 1) + '.1', x + 3, 10);
      }
    }
    ctx.globalAlpha = 1;

    if (HX.prMpeMulti && HX.prMpeMulti.drawGhostNotes && state.ghostClips && state.ghostClips.length) {
      HX.prMpeMulti.drawGhostNotes(ctx, state.ghostClips, c, {
        xOfBeat,
        yOfPitch,
        zoom: state.zoom,
        rowH: ROW_H,
        gw,
        gh,
      });
    }

    (c.notes || []).forEach((n) => {
      const nx = xOfBeat(n.t);
      const nw = Math.max(4, n.len * state.zoom - 1);
      const ny = yOfPitch(n.pitch) + 1;
      if (nx + nw < 0 || nx > gw || ny + ROW_H < 0 || ny > gh) return;
      const prob = typeof n.probability === 'number' ? Math.max(0, Math.min(100, Math.round(n.probability))) : 100;
      ctx.fillStyle = t.color || '#8eaab8';
      ctx.globalAlpha = 0.45 + (Math.max(1, Math.min(127, n.vel || 100)) / 127) * 0.55;
      ctx.fillRect(nx, ny, nw, ROW_H - 2);
      ctx.globalAlpha = 1;
      if (prob < 100) {
        const barH = 2;
        const barY = ny + ROW_H - 2 - barH;
        ctx.fillStyle = 'rgba(0, 0, 0, 0.45)';
        ctx.fillRect(nx, barY, nw, barH);
        ctx.fillStyle = tx0;
        ctx.fillRect(nx, barY, Math.max(1, Math.round(nw * (prob / 100))), barH);
        if (nw >= 26) {
          ctx.fillStyle = tx0;
          ctx.font = '8px ' + mono;
          ctx.fillText(prob + '%', nx + 2, ny + ROW_H - 4);
        }
      }
      if (state.selected.has(n.noteId)) {
        ctx.strokeStyle = tx0;
        ctx.lineWidth = 1.5;
        ctx.strokeRect(nx + 0.5, ny + 0.5, Math.max(2, nw - 1), ROW_H - 3);
      }
      if (HX.prMpeMulti && HX.prMpeMulti.drawOnNotePitchBend && n.mpe && n.mpe.bend && n.mpe.bend.length) {
        HX.prMpeMulti.drawOnNotePitchBend(ctx, n, { x: nx, y: ny, w: nw }, ROW_H, state.selected.has(n.noteId) ? '#ffffff' : acc);
      }
    });

    /* Top-bar Note Stretch Marker bracket when 2+ notes are selected */
    const sp = selectionSpan(c);
    if (sp) {
      const sx0 = xOfBeat(sp.minT);
      const sx1 = xOfBeat(sp.maxEnd);
      if (sx1 >= 0 && sx0 <= gw) {
        const bx0 = Math.max(0, sx0);
        const bx1 = Math.min(gw, sx1);
        ctx.fillStyle = acc;
        ctx.globalAlpha = 0.22;
        ctx.fillRect(bx0, 0, Math.max(2, bx1 - bx0), 11);
        ctx.globalAlpha = 0.95;
        ctx.fillRect(bx0, 0, Math.max(2, bx1 - bx0), 2);
        /* Left & right bracket handles */
        ctx.fillRect(sx0 - 1, 0, 4, 11);
        ctx.fillRect(sx1 - 3, 0, 4, 11);
        ctx.globalAlpha = 1;
      }
    }

    /* Rubber-band Marquee Selection rectangle */
    if (state.marquee) {
      const mq = state.marquee;
      const rx = Math.min(mq.x0, mq.x1);
      const ry = Math.min(mq.y0, mq.y1);
      const rw = Math.abs(mq.x1 - mq.x0);
      const rh = Math.abs(mq.y1 - mq.y0);
      ctx.fillStyle = acc;
      ctx.globalAlpha = 0.16;
      ctx.fillRect(rx, ry, rw, rh);
      ctx.strokeStyle = acc;
      ctx.globalAlpha = 0.85;
      ctx.lineWidth = 1;
      ctx.strokeRect(rx + 0.5, ry + 0.5, Math.max(1, rw - 1), Math.max(1, rh - 1));
      ctx.globalAlpha = 1;
    }

    updateReadout(c);
    if (state.lanesCtl && state.lanesCtl.draw) state.lanesCtl.draw();
    state.dirty = false;
  }

  /* the note under the pointer now (the view may have scrolled or zoomed since the pointer last moved) */
  function hoverNote(c) {
    const xy = state._hoverXY;
    if (!xy || !c) { state.hoverNoteId = null; return null; }
    state.hoverBeat = beatOfX(xy[0]);
    state.hoverPitch = pitchOfY(xy[1]);
    const hit = hitTestNote(c, xy[0], xy[1]);
    state.hoverNoteId = hit ? hit.note.noteId : null;
    return hit ? hit.note : null;
  }

  /* ── pointer interaction on the grid canvas ── */
  /* Escape while a note gesture is held ends it like a cancelled pointer: the notes go back, nothing is sent. The key
     is taken in the capture phase so the app's own Escape (close a panel, clear a selection) does not also run.
     Returns the function that stops listening (called when the gesture ends either way). */
  function escCancels(cancel) {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function' || typeof window.removeEventListener !== 'function') return () => {};
    let live = true;
    const onKey = (ev) => {
      if (!live || !ev || ev.key !== 'Escape') return;
      if (ev.preventDefault) ev.preventDefault();
      if (ev.stopImmediatePropagation) ev.stopImmediatePropagation();
      cancel();
    };
    window.addEventListener('keydown', onKey, true);
    return () => { if (!live) return; live = false; window.removeEventListener('keydown', onKey, true); };
  }

  function bindGridPointer(cv) {
    /* Where the pointer is, for the E key (chop the note under the pointer). Only the position is kept here: the
       search for the note under it (every note of the clip, and the clip itself among every track's clips) is done
       when E is pressed (hoverNote), not on every pointer move, and so also not during every step of a note drag. */
    cv.addEventListener('pointermove', (e) => {
      const rect = cv.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      state.hoverBeat = beatOfX(x);
      state.hoverPitch = pitchOfY(y);
      state._hoverXY = [x, y];
    });

    cv.addEventListener('contextmenu', (e) => {
      const f = currentPair();
      if (!f || !HX.openContextMenu) return;
      e.preventDefault();
      e.stopPropagation();
      const rect = cv.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      const hit = hitTestNote(f.clip, x, y);
      if (hit && hit.note && hit.note.noteId != null && !state.selected.has(hit.note.noteId)) {
        state.selected = new Set([hit.note.noteId]);
        state.dirty = true;
      }
      const selCount = selectedNotes(f.clip).length;
      const totalCount = (f.clip.notes || []).length;
      const items = [
        { header: selCount ? (selCount + (selCount === 1 ? ' Note Selected' : ' Notes Selected')) : (f.clip.name || 'MIDI Clip') },
        HX.askAIForSelection && { label: '✦ Ask AI about "' + (f.clip.name || 'MIDI Clip') + '"…', run: () => HX.askAIForSelection({ kind: 'clip', track: f.track, clip: f.clip }) },
        { sep: true },
        totalCount > 0 && { label: 'Quantize Notes', kbd: '⌘U', run: () => quantiseNotes() },
        totalCount > 0 && { label: 'Quantize Settings…', kbd: '⇧⌘U', run: () => openQuantizeDialog() },
        HX.midiHumanize && { label: 'Humanize, Strum & Scale-Snap…', kbd: '⌥⇧Z', run: () => HX.midiHumanize.open() },
        HX.chordPads && { label: 'Chord Pads & Progression Builder…', kbd: '⌥⇧C', run: () => HX.chordPads.open() },
        { sep: true },
        selCount > 0 && { label: 'Transpose +1 Octave', kbd: '⇧↑', run: () => transposeSelected(12) },
        selCount > 0 && { label: 'Transpose -1 Octave', kbd: '⇧↓', run: () => transposeSelected(-12) },
        selCount > 0 && { label: 'Duplicate Selected Notes', kbd: '⌘D', run: () => duplicateLoopOrSelected() },
        totalCount > 0 && { label: 'Select All Notes', kbd: '⌘A', run: () => {
          state.selected = new Set((f.clip.notes || []).map((n) => n.noteId));
          state.dirty = true;
        } },
        selCount > 0 && { sep: true },
        selCount > 0 && { label: 'Delete Selected Notes', kbd: '⌫', danger: true, run: () => deleteSelected() },
      ];
      HX.openContextMenu(e.clientX, e.clientY, items, 'Piano Roll options');
    });

    cv.addEventListener('dblclick', (e) => {
      const f = currentPair();
      if (!f) return;
      const rect = cv.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      if (hitTestNote(f.clip, x, y)) return;
      const beat = beatOfX(x);
      const pitch = pitchOfY(y);
      auditionPitch(pitch, 100);
      drawNewNote(beat, pitch, pageGridBeats() || 0.25, e);
    });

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

      /* 0. Top-bar Note Stretch Marker bracket drag when 2+ notes are selected */
      const sp = y <= 14 ? selectionSpan(c) : null;
      if (sp) {
        const sx0 = xOfBeat(sp.minT);
        const sx1 = xOfBeat(sp.maxEnd);
        const side = Math.abs(x - sx1) <= 9 ? 'left' : (Math.abs(x - sx0) <= 9 ? 'right' : null);
        if (side) {
          const before = cloneNotes(c.notes);
          let last = null;
          let stretched = false;
          const anchor = side === 'right' ? sp.maxEnd : sp.minT;
          const roomF = side === 'right' && sp.span > 0 ? Math.max(0.1, anchor / sp.span) : 8;   // not past the clip's start
          let offEsc = () => {};
          if (cv.setPointerCapture) try { cv.setPointerCapture(e.pointerId); } catch (_) {}
          const mvS = (ev) => {
            const mx = ev.clientX - rect.left;
            const rawB = beatOfX(mx);
            const targetB = ev.altKey ? rawB : snapBeat(rawB, ev);
            const newSpan = side === 'right' ? Math.max(MIN_LEN, anchor - targetB) : Math.max(MIN_LEN, targetB - anchor);
            const factor = Math.max(0.1, Math.min(8, roomF, newSpan / sp.span));
            const next = cloneNotes(before);
            next.forEach((n) => {
              if (!state.selected.has(n.noteId)) return;
              n.t = side === 'right'
                ? Math.max(0, Number((anchor - (anchor - n.t) * factor).toFixed(6)))
                : Math.max(0, Number((anchor + (n.t - anchor) * factor).toFixed(6)));
              n.len = Math.max(MIN_LEN, Number((n.len * factor).toFixed(6)));
            });
            c.notes = next;
            last = next;
            stretched = true;
            state.dirty = true;
            draw();
          };
          const cancelS = () => {
            cv.removeEventListener('pointermove', mvS);
            cv.removeEventListener('pointerup', upS);
            cv.removeEventListener('pointercancel', cancelS);
            offEsc();
            if (stretched) { c.notes = cloneNotes(before); state.dirty = true; draw(); }
          };
          const upS = () => {
            cv.removeEventListener('pointermove', mvS);
            cv.removeEventListener('pointerup', upS);
            cv.removeEventListener('pointercancel', cancelS);
            offEsc();
            if (!stretched || !last) return;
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
              if (ch) edits.push(ed);
            });
            c.notes = cloneNotes(before);
            if (edits.length) {
              const extraOps = moveLaneOps(f, c, before, after);
              commitGesture(f.track, c, 'Stretch notes', before, { edits, afterNotes: after, extraOps });
            }
          };
          cv.addEventListener('pointermove', mvS);
          cv.addEventListener('pointerup', upS);
          cv.addEventListener('pointercancel', cancelS);
          offEsc = escCancels(cancelS);
          return;
        }
      }

      const hit = hitTestNote(c, x, y);

      /* Holding E + clicking a note chops/splits it immediately at clicked beat (drag vertically for 2..8 parts) */
      if (hit && state.eKeyDown) {
        const splitB = snapBeat(beatOfX(x), e);
        let dragParts = 0;
        if (cv.setPointerCapture) try { cv.setPointerCapture(e.pointerId); } catch (_) {}
        const mvE = (ev) => {
          const dy = Math.abs((ev.clientY - rect.top) - y);
          if (dy > 8) dragParts = Math.max(2, Math.min(8, Math.round(dy / 14) + 1));
        };
        let offEsc = () => {};
        const endE = () => {
          cv.removeEventListener('pointermove', mvE);
          cv.removeEventListener('pointerup', upE);
          cv.removeEventListener('pointercancel', endE);
          offEsc();
        };
        /* a cancelled pointer or Escape chops nothing (a cancel used to chop, as if the button had been released) */
        const upE = () => { endE(); chopNoteAt([hit.note], splitB, dragParts); };
        cv.addEventListener('pointermove', mvE);
        cv.addEventListener('pointerup', upE);
        cv.addEventListener('pointercancel', endE);
        offEsc = escCancels(endE);
        return;
      }

      if (!hit) {
        /* Clicking a ghost note switches active editing to that clip! */
        if (state.ghostClips && state.ghostClips.length && HX.prMpeMulti && HX.prMpeMulti.hitTestGhostNote) {
          const gHit = HX.prMpeMulti.hitTestGhostNote(state.ghostClips, c, x, y, {
            xOfBeat, yOfPitch, zoom: state.zoom, rowH: ROW_H,
          });
          if (gHit && gHit.ghostClip && gHit.ghostClip.clipId) {
            switchActiveClip(gHit.ghostClip.clipId, gHit.note && gHit.note.noteId);
            return;
          }
        }

        const hasDrawApi = typeof HX.drawMode === 'function' || (S && S.ui && typeof S.ui.drawMode === 'boolean');
        const drawOn = hasDrawApi ? (typeof HX.drawMode === 'function' ? !!HX.drawMode() : !!S.ui.drawMode) : true;

        /* Select mode (Draw OFF): rubber-band Marquee Box Selection! */
        if (!drawOn) {
          const selAtDown = new Set(state.selected);
          const prevSel = e.shiftKey ? new Set(state.selected) : new Set();
          let offEsc = () => {};
          if (!e.shiftKey) state.selected.clear();
          updateReadout(c);
          state.dirty = true;
          let draggingMq = false;
          if (cv.setPointerCapture) try { cv.setPointerCapture(e.pointerId); } catch (_) {}
          const mvMq = (ev) => {
            const mx = ev.clientX - rect.left;
            const my = ev.clientY - rect.top;
            if (!draggingMq && Math.abs(mx - x) < 3 && Math.abs(my - y) < 3) return;
            draggingMq = true;
            state.marquee = { x0: x, y0: y, x1: mx, y1: my };
            const bx0 = beatOfX(Math.min(x, mx));
            const bx1 = beatOfX(Math.max(x, mx));
            const pHi = pitchOfY(Math.min(y, my));
            const pLo = pitchOfY(Math.max(y, my));
            const nextSel = new Set(prevSel);
            (c.notes || []).forEach((n) => {
              const nEnd = n.t + n.len;
              if (nEnd >= bx0 && n.t <= bx1 && n.pitch >= Math.min(pLo, pHi) && n.pitch <= Math.max(pLo, pHi)) {
                nextSel.add(n.noteId);
              }
            });
            state.selected = nextSel;
            state.dirty = true;
            draw();
          };
          const endMq = () => {
            cv.removeEventListener('pointermove', mvMq);
            cv.removeEventListener('pointerup', endMq);
            cv.removeEventListener('pointercancel', endMq);
            offEsc();
            state.marquee = null;
            state.dirty = true;
            draw();
          };
          cv.addEventListener('pointermove', mvMq);
          cv.addEventListener('pointerup', endMq);
          cv.addEventListener('pointercancel', endMq);
          /* Escape: the rubber band goes and the selection is what it was before the press */
          offEsc = escCancels(() => { state.selected = selAtDown; updateReadout(c); endMq(); });
          return;
        }

        /* Draw mode (B ON): click/drag draws a new note; plain click without drag clears selection if not explicit draw */
        state.selected.clear();
        updateReadout(c);
        state.dirty = true;
        const startBeat = snapBeat(beatOfX(x), e);
        const pitch = pitchOfY(y);
        const before = cloneNotes(c.notes);
        const tempId = 'new_' + Date.now();
        const defLen = pageGridBeats() || 0.25;
        const mpe = c.real ? mpeForTrack(f.track.id) : null;
        const draftCh = mpe ? pickMemberChannel(before, startBeat, defLen, mpe, { quiet: true }) : 1;
        const draft = { noteId: tempId, t: startBeat, len: defLen, pitch, vel: 100, channel: draftCh };
        const explicitDraw = !!(HX.drawMode && HX.drawMode());
        let drawing = false;
        if (explicitDraw) {
          drawing = true;
          c.notes.push(draft);
          state.selected.add(tempId);
          auditionPitch(pitch, 100);
          state.dirty = true;
        }
        /* a capture the browser refuses must not leave the draft note in the clip with nothing listening for its end */
        if (cv.setPointerCapture) try { cv.setPointerCapture(e.pointerId); } catch (_) {}
        let offEsc = () => {};
        const mv = (ev) => {
          const mx = ev.clientX - rect.left;
          if (!drawing) {
            if (Math.abs(mx - x) < 3 && Math.abs((ev.clientY - rect.top) - y) < 3) return;
            drawing = true;
            c.notes.push(draft);
            state.selected.add(tempId);
            auditionPitch(pitch, 100);
          }
          const endBeat = snapBeat(beatOfX(mx), ev);
          /* dragged back past where it began, the note is drawn to the left (it used to shrink to a 1/64 sliver) */
          if (endBeat < startBeat - 1e-9) { draft.t = endBeat; draft.len = Math.max(MIN_LEN, startBeat - endBeat); }
          else { draft.t = startBeat; draft.len = Math.max(MIN_LEN, endBeat - startBeat || defLen); }
          state.dirty = true;
        };
        /* a cancelled pointer (the browser took it): the draft note goes away, nothing is sent */
        const cancel = () => {
          cv.removeEventListener('pointermove', mv);
          cv.removeEventListener('pointerup', up);
          cv.removeEventListener('pointercancel', cancel);
          offEsc();
          if (drawing) { c.notes = cloneNotes(before); state.selected.clear(); state.dirty = true; draw(); }
        };
        const up = () => {
          cv.removeEventListener('pointermove', mv);
          cv.removeEventListener('pointerup', up);
          cv.removeEventListener('pointercancel', cancel);
          offEsc();
          if (!drawing) return;
          const mpeNow = c.real ? mpeForTrack(f.track.id) : null;
          draft.channel = mpeNow ? pickMemberChannel(before, draft.t, draft.len, mpeNow) : 1;
          /* from the notes as they were plus the draft: a read-back in between does not drop the drawn note */
          const after = cloneNotes(before).concat(cloneNotes([draft]));
          c.notes = cloneNotes(before);
          commitGesture(f.track, c, 'Draw note', before, { added: [draft], afterNotes: after });
        };
        cv.addEventListener('pointermove', mv);
        cv.addEventListener('pointerup', up);
        cv.addEventListener('pointercancel', cancel);
        offEsc = escCancels(cancel);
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
      auditionPitch(hit.note.pitch, hit.note.vel);

      const before = cloneNotes(c.notes);
      const startX = x, startY = y;
      const mode = hit.edge === 'right' ? 'resize' : (e.altKey ? 'vel' : 'move');
      let moved = false, last = null, lastAudPitch = hit.note.pitch, lastStepKey = null;
      const anchor = before.find((o) => o.noteId === hit.note.noteId) || hit.note;
      const selAtDown = before.filter((o) => state.selected.has(o.noteId));
      let offEsc = () => {};
      if (cv.setPointerCapture) try { cv.setPointerCapture(e.pointerId); } catch (_) {}

      const mv = (ev) => {
        const mx = ev.clientX - rect.left;
        const my = ev.clientY - rect.top;
        if (!moved && Math.abs(mx - startX) < 3 && Math.abs(my - startY) < 3) return;
        moved = true;
        const dxBeats = (mx - startX) / state.zoom;
        /* the selection moves as one: it stops when its earliest note reaches the clip's start or its highest / lowest
           note reaches the end of the range (each note clamped on its own used to press them together there) */
        const dyPitch = mode === 'move' ? groupPitchDelta(selAtDown, -Math.round((my - startY) / ROW_H)) : 0;
        const dt = mode === 'move' ? groupTimeDelta(selAtDown, snappedDelta(anchor.t, dxBeats, ev)) : 0;
        const dl = mode === 'resize' ? snappedDelta(anchor.t + anchor.len, dxBeats, ev) : 0;
        /* Every note of the clip is copied for each step drawn. With snap on, most pointer moves stay inside the grid
           step and row already drawn: those copy and re-draw nothing. */
        const stepKey = mode === 'move' ? (dt + '|' + dyPitch) : mode === 'resize' ? String(dl) : String(Math.round(-(my - startY)));
        if (stepKey === lastStepKey && last && c.notes === last) return;
        lastStepKey = stepKey;
        const next = cloneNotes(before);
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
        if (mode === 'move') {
          const newAnchorP = Math.max(MIN_PITCH, Math.min(MAX_PITCH, anchor.pitch + dyPitch));
          if (newAnchorP !== lastAudPitch) {
            lastAudPitch = newAnchorP;
            auditionPitch(newAnchorP, anchor.vel);
          }
        }
        c.notes = next;
        last = next;
        state.dirty = true;
      };

      /* a cancelled pointer: the notes go back to where they were, nothing is sent */
      const cancel = () => {
        cv.removeEventListener('pointermove', mv);
        cv.removeEventListener('pointerup', up);
        cv.removeEventListener('pointercancel', cancel);
        offEsc();
        if (moved) { c.notes = cloneNotes(before); state.dirty = true; draw(); }
      };
      const up = () => {
        cv.removeEventListener('pointermove', mv);
        cv.removeEventListener('pointerup', up);
        cv.removeEventListener('pointercancel', cancel);
        offEsc();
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
          const extraOps = mode === 'move' ? moveLaneOps(f, c, before, after) : [];
          commitGesture(f.track, c, label, before, { edits, afterNotes: after, extraOps });
        }
      };

      cv.addEventListener('pointermove', mv);
      cv.addEventListener('pointerup', up);
      cv.addEventListener('pointercancel', cancel);
      offEsc = escCancels(cancel);
    });

    cv.addEventListener('wheel', (e) => {
      e.preventDefault();
      if (e.ctrlKey || e.metaKey || e.shiftKey) {
        const rect = cv.getBoundingClientRect ? cv.getBoundingClientRect() : { left: 0 };
        const px = Math.max(0, (e.clientX || 0) - rect.left);
        const beatAtCursor = beatOfX(px);
        const delta = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
        state.zoom = Math.max(16, Math.min(240, state.zoom * Math.exp(-delta * 0.004)));
        state.scrollX = Math.max(0, beatAtCursor * state.zoom - px);
        clampScrollX();
      } else {
        state.scrollX = state.scrollX + e.deltaX;
        clampScrollX();
        state.scrollY = state.scrollY + e.deltaY;
        clampScrollY();
      }
      state.dirty = true;
    }, { passive: false });
  }

  function bindKeysPointer(kcv) {
    if (!kcv || !kcv.addEventListener) return;
    let pressing = false;
    const playAt = (e) => {
      const rect = kcv.getBoundingClientRect ? kcv.getBoundingClientRect() : { top: 0 };
      const y = (e.clientY || 0) - rect.top;
      const p = pitchOfY(y);
      if (p !== state.activeKeyPitch) {
        state.activeKeyPitch = p;
        auditionPitch(p, 104);
        state.dirty = true;
        draw();
      }
    };
    kcv.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      pressing = true;
      if (kcv.setPointerCapture) try { kcv.setPointerCapture(e.pointerId); } catch (_) {}
      playAt(e);
    });
    kcv.addEventListener('pointermove', (e) => { if (pressing) playAt(e); });
    const stopKey = () => {
      if (!pressing) return;
      pressing = false;
      state.activeKeyPitch = -1;
      state.dirty = true;
      draw();
    };
    kcv.addEventListener('pointerup', stopKey);
    kcv.addEventListener('pointercancel', stopKey);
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
    if (k === 'ArrowLeft' && !mod) {
      take();
      const step = pageGridBeats() || 0.25;
      moveSelected(-(e.shiftKey ? step / 4 : step), 0, { altKey: true });
      return;
    }
    if (k === 'ArrowRight' && !mod) {
      take();
      const step = pageGridBeats() || 0.25;
      moveSelected(e.shiftKey ? step / 4 : step, 0, { altKey: true });
      return;
    }
    if ((k === 'Delete' || k === 'Backspace') && !mod) { take(); deleteSelected(); return; }
    if (!mod && !e.altKey && !e.shiftKey && k.toLowerCase() === 'b') {
      take();
      if (HX.toggleDrawMode) HX.toggleDrawMode();
      return;
    }
    if (!mod && !e.altKey && !e.shiftKey && k.toLowerCase() === 'e') {
      take();
      if (e.repeat) return;                 // a held key repeats: one chop for one press, not one every repeat
      state.eKeyDown = true;
      const f = currentPair();
      if (!f) return;
      const hovered = hoverNote(f.clip);
      if (hovered) {
        const sb = state.hoverBeat != null ? snapBeat(state.hoverBeat, e) : (hovered.t + hovered.len / 2);
        chopNoteAt([hovered], sb);
      } else {
        const sel = selectedNotes(f.clip);
        if (sel.length) chopNoteAt(sel, null, 2);
      }
      return;
    }
    if (mod && !e.shiftKey && k.toLowerCase() === 'd') { take(); duplicateLoopOrSelected(); return; }
    if (mod && e.shiftKey && !e.altKey && k.toLowerCase() === 'u') { take(); openQuantizeDialog(); return; }
    if (mod && !e.shiftKey && !e.altKey && k.toLowerCase() === 'u') { take(); quantiseNotes(); return; }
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
      onchange: (e) => { state.grid = e.target.value; state.dirty = true; draw(); },
    },
      h('option', { value: 'auto' }, 'Grid: Auto'),
      h('option', { value: '1' }, '1/4'),
      h('option', { value: '0.5' }, '1/8'),
      h('option', { value: String(1 / 3) }, '1/8T'),
      h('option', { value: '0.25' }, '1/16'),
      h('option', { value: String(1 / 6) }, '1/16T'),
      h('option', { value: '0.125' }, '1/32'),
      h('option', { value: 'off' }, 'Off'));
    gridSel.value = state.grid;

    const quantStrSel = h('select.pr-qstr-sel', {
      'aria-label': 'Quantize strength',
      'data-info': 'Quantize pull strength (100% hard snap to 25% gentle groove tighten)',
      onchange: (e) => { state.quantStrength = parseFloat(e.target.value) || 1; },
    },
      h('option', { value: '1' }, '100%'),
      h('option', { value: '0.85' }, '85%'),
      h('option', { value: '0.75' }, '75%'),
      h('option', { value: '0.5' }, '50%'),
      h('option', { value: '0.25' }, '25%'));
    quantStrSel.value = String(state.quantStrength);

    const velEl = h('span.pr-vel', null, 'Vel: —');
    const velDown = h('button.btn', { type: 'button', 'aria-label': 'Decrease velocity', title: 'Decrease velocity (−10)', onclick: () => adjustVelocitySelected(-10) }, '−');
    const velUp = h('button.btn', { type: 'button', 'aria-label': 'Increase velocity', title: 'Increase velocity (+10)', onclick: () => adjustVelocitySelected(10) }, '+');
    const infoEl = h('span.pr-info', null, (c.notes ? c.notes.length : 0) + ' notes');
    const mpeEl = h('span.pr-mpe', null, '');
    mpeEl.style.display = 'none';

    if (!state.scaleTouched && HX.midiTools) {
      const parsed = HX.midiTools.parseSongKeyScale(S && S.session);
      if (parsed) { state.scaleRoot = parsed.root; state.scaleId = parsed.scaleId; state.lastScaleId = parsed.scaleId; }
    }

    const keySel = h('select.pr-key-sel', {
      'aria-label': 'Scale root key',
      onchange: (e) => {
        relayoutRows(() => { state.scaleRoot = parseInt(e.target.value, 10) || 0; state.scaleTouched = true; });
        state.dirty = true; draw();
        if (HX.emit) HX.emit('song-key', { root: state.scaleRoot, scaleId: state.scaleId, source: 'pianoroll' });
      },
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
      onchange: (e) => {
        relayoutRows(() => {
          state.scaleId = e.target.value;
          if (state.scaleId !== 'none') { state.lastScaleId = state.scaleId; state.scaleHighlight = true; }
          state.scaleTouched = true;
        });
        syncScaleBtns();
        state.dirty = true;
        draw();
        if (HX.emit) HX.emit('song-key', { root: state.scaleRoot, scaleId: state.scaleId, source: 'pianoroll' });
      },
    }, ...scaleOpts);
    scaleSel.value = state.scaleId;
    state._syncKeySel = () => {
      if (keySel) keySel.value = String(state.scaleRoot);
      if (scaleSel) scaleSel.value = state.scaleId;
    };

    const scaleHiBtn = h('button.btn.pr-scale-btn', {
      type: 'button',
      'aria-label': 'Highlight scale notes',
      title: 'Highlight scale notes',
      'aria-pressed': String(!!(state.scaleHighlight && state.scaleId !== 'none')),
      'data-info': 'Toggle Ableton-style scale highlight on the Piano Roll grid',
      onclick: () => {
        relayoutRows(() => {
          if (state.scaleId === 'none') {
            state.scaleId = state.lastScaleId || 'major';
            scaleSel.value = state.scaleId;
            state.scaleHighlight = true;
          } else {
            state.scaleHighlight = !state.scaleHighlight;
          }
          state.scaleTouched = true;
        });
        syncScaleBtns();
        state.dirty = true;
        draw();
      },
    }, prIco([
      ['path', { d: 'M6 12V4.5l7-1.5v7.5' }],
      ['circle', { cx: '4.5', cy: '12', r: '1.6' }],
      ['circle', { cx: '11.5', cy: '10.5', r: '1.6' }],
    ]), 'Scale');

    const foldUsedBtn = h('button.btn.pr-fold-used-btn', {
      type: 'button',
      'aria-label': 'Fold to used notes',
      title: 'Fold to used notes',
      'aria-pressed': String(state.foldUsed),
      'data-info': 'Fold Piano Roll rows to only the pitches used in this clip',
      onclick: () => {
        relayoutRows(() => {
          state.foldUsed = !state.foldUsed;
          if (state.foldUsed) state.foldToScale = false;
        });
        syncScaleBtns();
        state.dirty = true;
        draw();
      },
    }, 'Fold');

    const foldBtn = h('button.btn.pr-fold-btn', {
      type: 'button',
      'aria-label': 'Fold to scale',
      title: 'Fold to scale',
      'aria-pressed': String(state.foldToScale),
      'data-info': 'Fold Piano Roll rows to only pitches in the selected scale',
      onclick: () => {
        relayoutRows(() => {
          if (!state.foldToScale && state.scaleId === 'none') {
            state.scaleId = state.lastScaleId || 'major';
            scaleSel.value = state.scaleId;
            state.scaleHighlight = true;
          }
          state.foldToScale = !state.foldToScale;
          if (state.foldToScale) state.foldUsed = false;
        });
        syncScaleBtns();
        state.dirty = true;
        draw();
      },
    }, 'Fold Scale');

    const syncScaleBtns = () => {
      const hiOn = !!(state.scaleHighlight && state.scaleId !== 'none');
      if (scaleHiBtn.setAttribute) scaleHiBtn.setAttribute('aria-pressed', String(hiOn));
      if (scaleHiBtn.classList) scaleHiBtn.classList.toggle('on', hiOn);
      if (foldUsedBtn.setAttribute) foldUsedBtn.setAttribute('aria-pressed', String(state.foldUsed));
      if (foldUsedBtn.classList) foldUsedBtn.classList.toggle('on', state.foldUsed);
      if (foldBtn.setAttribute) foldBtn.setAttribute('aria-pressed', String(state.foldToScale));
      if (foldBtn.classList) foldBtn.classList.toggle('on', state.foldToScale);
    };
    syncScaleBtns();

    /* Restore Arpeggiate & Chop (single-step atomic delete+add via midi_note_edit) + Live 12 Generators & Transforms */
    const TOOL_DEFS = [
      { id: 'arpeggiate', label: 'Arpeggiate…' },
      { id: 'chop', label: 'Chop / Split…' },
      { id: 'recombine', label: 'Recombine…' },
      { id: 'timeWarp', label: 'Time Warp…' },
      { id: 'velocityShaper', label: 'Velocity Shaper…' },
      { id: 'generateShape', label: 'Generate: Shape…' },
      { id: 'generateStacks', label: 'Generate: Stacks…' },
      { id: 'generateRhythm', label: 'Generate: Rhythm…' },
      { id: 'generateSeed', label: 'Generate: Seed…' },
      { id: 'swing', label: 'Groove / Swing…' },
      { id: 'setProbability', label: 'Probability / Chance…' },
      { id: 'strum', label: 'Strum…' },
      { id: 'velocityRamp', label: 'Velocity Ramp…' },
      { id: 'velocityRandomize', label: 'Randomise Velocity…' },
      { id: 'humanizeTiming', label: 'Humanize Timing…' },
      { id: 'chords', label: 'Add Chords…' },
      { id: 'transposeScale', label: 'Transpose in Scale…' },
      { id: 'fitToScale', label: 'Fit to Scale' },
    ].filter((d) => midiToolAvailable(d.id));
    if (HX.prMpeMulti) {
      TOOL_DEFS.push(
        { id: 'ornament', label: 'Ornament…' },
        { id: 'span', label: 'Span…' },
        { id: 'connect', label: 'Connect…' },
        { id: 'glissando', label: 'Glissando…' }
      );
    }

    const toolPanel = h('div.pr-tool-panel', { hidden: true, role: 'region', 'aria-label': 'MIDI tool parameters' });

    function openToolPanel(toolId) {
      toolPanel.innerHTML = '';
      if (!toolId) { toolPanel.hidden = true; return; }
      if (toolId === 'fitToScale') {
        toolPanel.hidden = true;
        applyMidiTool('fitToScale');
        return;
      }
      const def = TOOL_DEFS.find((d) => d.id === toolId);
      if (!def) { toolPanel.hidden = true; return; }
      const fields = {};
      let shapeContour = [0.1, 0.35, 0.7, 0.95, 0.85, 0.55, 0.3, 0.15];
      let velShaperPts = [{ x: 0, y: 0.2 }, { x: 0.5, y: 0.8 }, { x: 1, y: 1.0 }];
      const numField = (key, lbl, val, min, max, step) => {
        const inp = h('input', { type: 'number', value: String(val), min: String(min), max: String(max), step: String(step || 1), 'aria-label': lbl });
        fields[key] = inp;
        return h('label', null, lbl, inp);
      };
      const txtField = (key, lbl, val, placeholder) => {
        const inp = h('input', { type: 'text', value: String(val || ''), placeholder: placeholder || '', 'aria-label': lbl });
        fields[key] = inp;
        return h('label', null, lbl, inp);
      };
      const selField = (key, lbl, opts, val) => {
        const s = h('select', { 'aria-label': lbl }, ...opts.map(([v, t]) => h('option', { value: v }, t)));
        s.value = String(val);
        fields[key] = s;
        return h('label', null, lbl, s);
      };
      const chkField = (key, lbl, checked) => {
        const inp = h('input', { type: 'checkbox', 'aria-label': lbl });
        inp.checked = !!checked;
        fields[key] = inp;
        return h('label', null, inp, lbl);
      };

      const controls = [h('span.pr-tool-title', null, def.label.replace('…', ''))];
      if (toolId === 'swing') {
        const grooveOpts = [['', 'Custom']].concat(
          HX.midiOps && HX.midiOps.GROOVES
            ? Object.keys(HX.midiOps.GROOVES).map((k) => [k, HX.midiOps.GROOVES[k].label])
            : []
        );
        controls.push(selField('groove', 'Groove', grooveOpts, ''));
        controls.push(selField('division', 'Grid', [['1/16', '1/16'], ['1/8', '1/8']], '1/16'));
        controls.push(numField('amount', 'Swing %', 50, 0, 100, 1));
        if (fields.groove) {
          fields.groove.onchange = () => {
            const g = HX.midiOps && HX.midiOps.GROOVES && HX.midiOps.GROOVES[fields.groove.value];
            if (g) {
              if (fields.division) fields.division.value = g.division;
              if (fields.amount) fields.amount.value = String(g.amount);
            }
          };
        }
      } else if (toolId === 'setProbability') {
        controls.push(numField('probability', 'Chance %', 80, 0, 100, 5));
      } else if (toolId === 'strum') {
        controls.push(selField('direction', 'Dir', [['up', 'Up'], ['down', 'Down']], 'up'));
        controls.push(numField('ms', 'ms', 25, 0, 100, 1));
      } else if (toolId === 'arpeggiate') {
        controls.push(selField('order', 'Order', [['up', 'Up'], ['down', 'Down'], ['up_down', 'Up-Down'], ['random', 'Random']], 'up'));
        controls.push(selField('rate', 'Rate', [['1', '1/4'], ['0.5', '1/8'], ['0.25', '1/16'], ['0.125', '1/32']], '0.25'));
        controls.push(numField('gatePct', 'Gate %', 80, 10, 100, 5));
      } else if (toolId === 'chop') {
        controls.push(numField('parts', 'Parts', 2, 2, 8, 1));
      } else if (toolId === 'recombine') {
        controls.push(selField('mode', 'Mode', [['rotate', 'Rotate'], ['shuffle', 'Shuffle'], ['mirror', 'Mirror']], 'rotate'));
        controls.push(numField('rotateSteps', 'Steps', 1, -16, 16, 1));
        controls.push(chkField('affectPitch', 'Pitch', true));
        controls.push(chkField('affectLen', 'Length', false));
        controls.push(chkField('affectVel', 'Velocity', false));
      } else if (toolId === 'timeWarp') {
        controls.push(numField('curve', 'Curve (-1..1)', 0.35, -1, 1, 0.05));
        controls.push(selField('shape', 'Shape', [['exp', 'Accel / Decel'], ['s', 'S-Curve']], 'exp'));
        controls.push(chkField('scaleLength', 'Scale Lengths', true));
      } else if (toolId === 'velocityShaper') {
        controls.push(selField('mode', 'Mode', [['time', 'Over Time'], ['input', 'Transfer Curve']], 'time'));
        controls.push(numField('min', 'Min', 35, 1, 127, 1));
        controls.push(numField('max', 'Max', 120, 1, 127, 1));
        controls.push(numField('curve', 'Curve', 0.25, -1, 1, 0.05));
        const scv = h('canvas.pr-contour-cv', { width: '120', height: '36', title: 'Click to shape transfer curve' });
        const drawCurve = () => {
          const g = scv.getContext && scv.getContext('2d');
          if (!g) return;
          g.clearRect(0, 0, 120, 36);
          g.fillStyle = '#18181b';
          g.fillRect(0, 0, 120, 36);
          g.strokeStyle = (HX.css && HX.css('--acc')) || '#e0895d';
          g.lineWidth = 1.6;
          g.beginPath();
          velShaperPts.forEach((pt, idx) => {
            const px = pt.x * 116 + 2, py = (1 - pt.y) * 32 + 2;
            if (idx === 0) g.moveTo(px, py); else g.lineTo(px, py);
          });
          g.stroke();
          g.fillStyle = '#ffffff';
          velShaperPts.forEach((pt) => { g.fillRect(pt.x * 116, (1 - pt.y) * 32, 4, 4); });
        };
        if (scv.addEventListener) {
          scv.addEventListener('pointerdown', (ev) => {
            const r = scv.getBoundingClientRect();
            const nx = Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width)));
            const ny = Math.max(0, Math.min(1, 1 - (ev.clientY - r.top) / Math.max(1, r.height)));
            velShaperPts.push({ x: nx, y: ny });
            velShaperPts.sort((a, b) => a.x - b.x);
            if (velShaperPts.length > 8) velShaperPts.splice(1, 1);
            fields._usePts = true;
            drawCurve();
          });
        }
        drawCurve();
        controls.push(scv);
      } else if (toolId === 'generateShape') {
        const presets = HX.midiTools && HX.midiTools.SHAPE_PRESETS ? Object.keys(HX.midiTools.SHAPE_PRESETS) : ['arch', 'rise', 'fall', 'wave', 'valley', 'zigzag'];
        controls.push(selField('preset', 'Shape', presets.map((k) => [k, k.charAt(0).toUpperCase() + k.slice(1)]), 'arch'));
        const ccv = h('canvas.pr-contour-cv', { width: '132', height: '38', title: 'Draw pitch contour' });
        const drawShape = () => {
          const g = ccv.getContext && ccv.getContext('2d');
          if (!g) return;
          g.clearRect(0, 0, 132, 38);
          g.fillStyle = '#18181b';
          g.fillRect(0, 0, 132, 38);
          g.strokeStyle = (HX.css && HX.css('--acc')) || '#e0895d';
          g.lineWidth = 1.8;
          g.beginPath();
          shapeContour.forEach((v, idx) => {
            const px = (idx / Math.max(1, shapeContour.length - 1)) * 124 + 4;
            const py = (1 - v) * 30 + 4;
            if (idx === 0) g.moveTo(px, py); else g.lineTo(px, py);
          });
          g.stroke();
        };
        if (fields.preset) {
          fields.preset.onchange = () => {
            const p = HX.midiTools && HX.midiTools.SHAPE_PRESETS && HX.midiTools.SHAPE_PRESETS[fields.preset.value];
            if (p) { shapeContour = p.slice(); drawShape(); }
          };
        }
        if (ccv.addEventListener) {
          let painting = false;
          const paint = (ev) => {
            const r = ccv.getBoundingClientRect();
            const nx = Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width)));
            const ny = Math.max(0, Math.min(1, 1 - (ev.clientY - r.top) / Math.max(1, r.height)));
            const idx = Math.max(0, Math.min(shapeContour.length - 1, Math.round(nx * (shapeContour.length - 1))));
            shapeContour[idx] = ny;
            drawShape();
          };
          ccv.addEventListener('pointerdown', (ev) => { painting = true; paint(ev); });
          ccv.addEventListener('pointermove', (ev) => { if (painting) paint(ev); });
          ccv.addEventListener('pointerup', () => { painting = false; });
        }
        drawShape();
        controls.push(ccv);
        controls.push(numField('steps', 'Steps', 16, 2, 64, 1));
        controls.push(numField('minPitch', 'Min', 48, 0, 127, 1));
        controls.push(numField('maxPitch', 'Max', 72, 0, 127, 1));
        controls.push(chkField('tie', 'Tie repeats', false));
      } else if (toolId === 'generateStacks') {
        const progs = HX.midiTools && HX.midiTools.STACK_PROGRESSIONS
          ? Object.keys(HX.midiTools.STACK_PROGRESSIONS).map((k) => [k, HX.midiTools.STACK_PROGRESSIONS[k].label])
          : [['pop', 'I – V – vi – IV']];
        controls.push(selField('progression', 'Progression', progs, 'pop'));
        controls.push(numField('voices', 'Voices', 4, 2, 5, 1));
        controls.push(selField('inversion', 'Inversion', [['auto', 'Auto Voice-Lead'], ['0', 'Root'], ['1', '1st Inv'], ['2', '2nd Inv']], 'auto'));
        controls.push(selField('voicing', 'Voicing', [['close', 'Close'], ['open', 'Open'], ['drop2', 'Drop 2'], ['spread', 'Spread']], 'close'));
        controls.push(numField('octave', 'Octave', 4, 1, 7, 1));
      } else if (toolId === 'velocityRamp') {
        controls.push(numField('from', 'From', 50, 1, 127, 1));
        controls.push(numField('to', 'To', 115, 1, 127, 1));
      } else if (toolId === 'velocityRandomize') {
        controls.push(numField('min', 'Min', 65, 1, 127, 1));
        controls.push(numField('max', 'Max', 110, 1, 127, 1));
      } else if (toolId === 'humanizeTiming') {
        controls.push(numField('ms', 'ms', 5, 0, 20, 1));
      } else if (toolId === 'chords') {
        controls.push(selField('mode', 'Mode', [['triad', 'Scale Triad'], ['seventh', 'Scale 7th'], ['fixed', 'Fixed Shape']], 'triad'));
        controls.push(selField('shape', 'Shape', [['4,7', 'Major'], ['3,7', 'Minor'], ['5,7', 'Sus4'], ['4,7,11', 'Maj7'], ['3,7,10', 'Min7'], ['7', 'Fifth']], '4,7'));
      } else if (toolId === 'transposeScale') {
        controls.push(numField('steps', 'Steps', 1, -12, 12, 1));
      } else if (toolId === 'generateRhythm') {
        controls.push(numField('steps', 'Steps', 16, 1, 64, 1));
        controls.push(numField('pulses', 'Pulses', 4, 0, 64, 1));
        controls.push(numField('pitch', 'Pitch', 36, 0, 127, 1));
        controls.push(txtField('pitches', 'Multi-Pitch', '', 'e.g. 36,38,42'));
        controls.push(numField('accent', 'Accent %', 25, 0, 100, 5));
        controls.push(numField('shift', 'Shift', 0, -16, 16, 1));
      } else if (toolId === 'generateSeed') {
        controls.push(numField('count', 'Notes (0 = use density)', 8, 0, 64, 1));
        controls.push(numField('minPitch', 'Min', 48, 0, 127, 1));
        controls.push(numField('maxPitch', 'Max', 72, 0, 127, 1));
        controls.push(numField('densityPct', 'Density %', 50, 5, 100, 5));
        controls.push(numField('durMin', 'Min Dur', 0.25, 0.0625, 4, 0.0625));
        controls.push(numField('durMax', 'Max Dur', 0.5, 0.0625, 4, 0.0625));
        controls.push(numField('voices', 'Voices', 1, 1, 6, 1));
      } else if (toolId === 'ornament') {
        controls.push(numField('offsetBeats', 'Offset (beats)', 0.0625, 0.015625, 1, 0.0625));
        controls.push(numField('pitchOffset', 'Pitch ±', 0, -12, 12, 1));
        controls.push(numField('velScale', 'Vel scale', 0.65, 0.1, 1.5, 0.05));
        controls.push(numField('flamHits', 'Hits', 1, 1, 4, 1));
        controls.push(chkField('trill', 'Trill', false));
        controls.push(chkField('useScale', 'Scale-Aware', true));
      } else if (toolId === 'span') {
        controls.push(selField('mode', 'Mode', [['stretch', 'Stretch'], ['tenuto', 'Fixed'], ['legato', 'Legato'], ['offset', 'Offset']], 'stretch'));
        controls.push(numField('factor', 'Factor', 1.5, 0.1, 8, 0.1));
        controls.push(numField('targetBeats', 'Fixed (beats)', 0.5, 0.0625, 8, 0.0625));
        controls.push(numField('offsetBeats', 'Offset ±', 0, -4, 4, 0.0625));
        controls.push(numField('variation', 'Variation %', 0, 0, 100, 5));
      } else if (toolId === 'connect') {
        controls.push(chkField('samePitchOnly', 'Same pitch only', false));
        controls.push(chkField('passingNotes', 'Passing notes', false));
        controls.push(selField('rate', 'Rate', [['0.125', '1/32'], ['0.25', '1/16'], ['0.5', '1/8']], '0.25'));
        controls.push(numField('densityPct', 'Density %', 100, 10, 100, 10));
        controls.push(chkField('useScale', 'Scale-Aware', true));
      } else if (toolId === 'glissando') {
        controls.push(selField('rate', 'Step rate', [['0.0625', '1/64'], ['0.125', '1/32'], ['0.25', '1/16']], '0.125'));
        controls.push(chkField('useScale', 'Scale-Aware', true));
      }

      const applyBtn = h('button.btn', {
        type: 'button',
        onclick: () => {
          const o = {};
          if (toolId === 'swing') {
            if (fields.groove && fields.groove.value) o.groove = fields.groove.value;
            o.division = fields.division.value;
            o.amount = Number(fields.amount.value);
          } else if (toolId === 'setProbability') {
            o.probability = Number(fields.probability.value);
          } else if (toolId === 'strum') { o.direction = fields.direction.value; o.ms = Number(fields.ms.value); }
          else if (toolId === 'arpeggiate') { o.order = fields.order.value; o.rate = Number(fields.rate.value); o.gate = Number(fields.gatePct.value) / 100; }
          else if (toolId === 'chop') { o.parts = Number(fields.parts.value); }
          else if (toolId === 'recombine') {
            o.mode = fields.mode.value;
            o.rotateSteps = Number(fields.rotateSteps.value);
            o.affectPitch = !!fields.affectPitch.checked;
            o.affectLen = !!fields.affectLen.checked;
            o.affectVel = !!fields.affectVel.checked;
          } else if (toolId === 'timeWarp') {
            o.curve = Number(fields.curve.value);
            o.shape = fields.shape.value;
            o.scaleLength = !!fields.scaleLength.checked;
          } else if (toolId === 'velocityShaper') {
            o.mode = fields.mode.value;
            o.min = Number(fields.min.value);
            o.max = Number(fields.max.value);
            o.curve = Number(fields.curve.value);
            if (fields._usePts) o.points = velShaperPts.slice();
          } else if (toolId === 'generateShape') {
            o.preset = fields.preset.value;
            o.contour = shapeContour.slice();
            o.steps = Number(fields.steps.value);
            o.minPitch = Number(fields.minPitch.value);
            o.maxPitch = Number(fields.maxPitch.value);
            o.tie = !!fields.tie.checked;
          } else if (toolId === 'generateStacks') {
            o.progression = fields.progression.value;
            o.voices = Number(fields.voices.value);
            o.inversion = fields.inversion.value === 'auto' ? 'auto' : Number(fields.inversion.value);
            o.voicing = fields.voicing.value;
            o.octave = Number(fields.octave.value);
          }
          else if (toolId === 'velocityRamp') { o.from = Number(fields.from.value); o.to = Number(fields.to.value); }
          else if (toolId === 'velocityRandomize') { o.min = Number(fields.min.value); o.max = Number(fields.max.value); }
          else if (toolId === 'humanizeTiming') { o.ms = Number(fields.ms.value); }
          else if (toolId === 'chords') {
            o.mode = fields.mode.value;
            o.intervals = String(fields.shape.value).split(',').map((x) => parseInt(x, 10)).filter((x) => !isNaN(x));
          } else if (toolId === 'transposeScale') { o.steps = Number(fields.steps.value); }
          else if (toolId === 'generateRhythm') {
            o.steps = Number(fields.steps.value); o.pulses = Number(fields.pulses.value);
            o.pitch = Number(fields.pitch.value);
            if (fields.pitches && fields.pitches.value.trim()) o.pitches = fields.pitches.value.trim();
            if (fields.accent) o.accent = Number(fields.accent.value) / 100;
            if (fields.shift) o.shift = Number(fields.shift.value);
          } else if (toolId === 'generateSeed') {
            const cnt = Number(fields.count.value);
            o.count = cnt > 0 ? cnt : null;
            o.minPitch = Number(fields.minPitch.value); o.maxPitch = Number(fields.maxPitch.value);
            o.density = Number(fields.densityPct.value) / 100;
            if (fields.durMin) o.durMin = Number(fields.durMin.value);
            if (fields.durMax) o.durMax = Number(fields.durMax.value);
            if (fields.voices) o.voices = Number(fields.voices.value);
          } else if (toolId === 'ornament') {
            applyTransform('ornament', {
              offsetBeats: Number(fields.offsetBeats.value),
              pitchOffset: Number(fields.pitchOffset.value),
              velScale: Number(fields.velScale.value),
              flamHits: fields.flamHits ? Number(fields.flamHits.value) : 1,
              trill: !!(fields.trill && fields.trill.checked),
              useScale: !!(fields.useScale && fields.useScale.checked),
            });
            return;
          } else if (toolId === 'span') {
            applyTransform('span', {
              mode: fields.mode ? fields.mode.value : 'stretch',
              factor: Number(fields.factor.value),
              targetBeats: fields.targetBeats ? Number(fields.targetBeats.value) : 0.5,
              offsetBeats: fields.offsetBeats ? Number(fields.offsetBeats.value) : 0,
              variation: fields.variation ? Number(fields.variation.value) / 100 : 0,
            });
            return;
          } else if (toolId === 'connect') {
            applyTransform('connect', {
              samePitchOnly: !!fields.samePitchOnly.checked,
              passingNotes: !!(fields.passingNotes && fields.passingNotes.checked),
              rate: fields.rate ? Number(fields.rate.value) : 0.25,
              density: fields.densityPct ? Number(fields.densityPct.value) / 100 : 1,
              useScale: !fields.useScale || !!fields.useScale.checked,
            });
            return;
          } else if (toolId === 'glissando') {
            applyTransform('glissando', {
              rate: fields.rate ? Number(fields.rate.value) : 0.125,
              useScale: !fields.useScale || !!fields.useScale.checked,
            });
            return;
          }
          applyMidiTool(toolId, o);
        },
      }, 'Apply');
      const closeBtn = h('button.btn', { type: 'button', 'aria-label': 'Close tool panel', onclick: () => { toolPanel.hidden = true; } }, '×');
      controls.push(applyBtn, closeBtn);
      toolPanel.append(...controls);
      toolPanel.hidden = false;
    }

    const toolsSel = h('select.pr-tools-sel', {
      'aria-label': 'MIDI tools',
      onchange: (e) => {
        const v = e.target.value;
        e.target.value = '';
        if (v) openToolPanel(v);
      },
    }, h('option', { value: '' }, 'Tools…'), ...TOOL_DEFS.map((d) => h('option', { value: d.id }, d.label)));
    if (!TOOL_DEFS.length) toolsSel.hidden = true;

    const drawOn = !!(HX.drawMode && HX.drawMode());
    const drawBtn = h('button.btn.pr-draw-btn' + (drawOn ? '.on' : ''), {
      type: 'button',
      'aria-label': 'Draw mode',
      title: 'Draw mode (B)',
      'aria-pressed': String(drawOn),
      'data-info': 'Draw mode · B (single-click/drag draws notes directly)',
      onclick: () => { if (HX.toggleDrawMode) HX.toggleDrawMode(); },
    }, prIco([
      ['path', { d: 'M11.6 2.4l2 2L6 12l-3 .8.8-3 7.8-7.4z' }],
      ['path', { d: 'M9.8 4.2l2 2' }],
    ]), 'Draw');

    const quantBtn = h('button.btn.pr-quant-btn', {
      type: 'button',
      'aria-label': 'Quantize notes',
      'data-info': 'Quantize selected notes (or all notes) to the active grid · ⌘U',
      onclick: () => quantiseNotes({ strength: state.quantStrength }),
    }, 'Quantize');
    const quantCfgBtn = h('button.btn.sm.pr-qcfg-btn', {
      type: 'button',
      'aria-label': 'Quantize settings',
      title: 'Quantize Settings (⇧⌘U)',
      'data-info': 'Open Quantize Settings dialog: Grid, Adjust Note Start/End, and 0–100% Amount · ⇧⌘U',
      onclick: () => openQuantizeDialog(),
    }, '⚙');
    const fitScaleBtn = h('button.btn.sm.pr-fit-scale-btn', {
      type: 'button',
      'aria-label': 'Fit notes to scale',
      title: 'Fit selected or all notes to the active scale',
      'data-info': 'Snap out-of-scale notes to the nearest pitch in the selected scale',
      onclick: () => applyMidiTool('fitToScale'),
    }, 'Fit');

    /* Tuning System selector + Scala .scl/.ascl loader */
    const tuningOpts = HX.midiTools && HX.midiTools.TUNING_SYSTEMS
      ? Object.keys(HX.midiTools.TUNING_SYSTEMS).map((k) => h('option', { value: k }, HX.midiTools.TUNING_SYSTEMS[k].label))
      : [h('option', { value: '12tet' }, '12-TET (Equal)')];
    const tuningSel = h('select.pr-tuning-sel', {
      'aria-label': 'Tuning system',
      'data-info': 'Microtonal Tuning System (12-TET, Just Intonation, 19-TET, 24-TET, Bohlen-Pierce, Pelog, Slendro, or custom .scl/.ascl)',
      onchange: (e) => setTuningSystem(e.target.value),
    }, ...tuningOpts);
    tuningSel.value = state.tuningId || '12tet';
    const sclInput = h('input', {
      type: 'file',
      accept: '.scl,.ascl,text/plain',
      hidden: true,
      onchange: (e) => {
        const file = e.target && e.target.files && e.target.files[0];
        if (!file || typeof FileReader === 'undefined') return;
        const fr = new FileReader();
        fr.onload = () => loadScalaFile(String(fr.result || ''), file.name.replace(/\.(a?scl)$/i, ''));
        fr.readAsText(file);
        e.target.value = '';
      },
    });
    const sclLoadBtn = h('button.btn.sm.pr-scl-btn', {
      type: 'button',
      'aria-label': 'Load Scala tuning file',
      title: 'Load .scl / .ascl tuning file',
      'data-info': 'Import a Scala (.scl) or Ableton (.ascl) microtonal tuning file',
      onclick: () => { if (sclInput.click) sclInput.click(); },
    }, '.scl');

    /* Direct Note Chance (%) & Velocity Deviation (±velRange) controls wired to Engine 0.6.0 midi_note_edit */
    const chanceInp = h('input.pr-mini-num', {
      type: 'number', min: '0', max: '100', step: '5', value: '100',
      'aria-label': 'Note chance probability percent',
      title: 'Note Chance (0–100%)',
      onchange: (e) => applyMidiTool('setProbability', { probability: Number(e.target.value) }),
    });
    const velRangeInp = h('input.pr-mini-num', {
      type: 'number', min: '0', max: '127', step: '1', value: '0',
      'aria-label': 'Velocity deviation range',
      title: 'Velocity Deviation (±0–127)',
      onchange: (e) => setVelocityDeviation(Number(e.target.value)),
    });

    const opBtns = [];
    if (HX.midiOps && midiToolAvailable('legato')) {
      opBtns.push(
        h('button.btn.pr-op-btn', { type: 'button', 'aria-label': 'Legato notes', title: 'Extend each note to the next note start', onclick: () => applyMidiTool('legato') }, 'Legato'),
        h('button.btn.pr-op-btn', { type: 'button', 'aria-label': 'Halve note timing (÷2)', title: 'Halve note offsets and lengths', onclick: () => applyMidiTool('halfTime') }, '÷2'),
        h('button.btn.pr-op-btn', { type: 'button', 'aria-label': 'Double note timing (×2)', title: 'Double note offsets and lengths', onclick: () => applyMidiTool('doubleTime') }, '×2'),
        h('button.btn.pr-op-btn', { type: 'button', 'aria-label': 'Reverse notes', title: 'Reverse note positions in selection span', onclick: () => applyMidiTool('reverse') }, 'Rev'),
        h('button.btn.pr-op-btn', { type: 'button', 'aria-label': 'Invert notes', title: 'Mirror note pitches around selection center', onclick: () => applyMidiTool('invert') }, 'Inv')
      );
    }
    const opBtns2 = [];
    if (midiToolAvailable('humanize')) {
      opBtns2.push(h('button.btn.pr-op-btn', { type: 'button', 'aria-label': 'Humanize timing and velocity', title: 'Add subtle timing & velocity human feel', onclick: () => applyMidiTool('humanize', { ms: 6, velAmt: 8 }) }, 'Humanize'));
    }
    if (midiToolAvailable('strum')) {
      opBtns2.push(h('button.btn.pr-op-btn', { type: 'button', 'aria-label': 'Strum chords', title: 'Spread chord notes into a natural strum', onclick: () => openToolPanel('strum') }, 'Strum'));
    }
    opBtns2.push(h('button.btn.pr-op-btn', { type: 'button', 'aria-label': 'Duplicate notes or loop', title: 'Duplicate selected notes or full clip loop · ⌘D', onclick: () => duplicateLoopOrSelected() }, 'Dup'));

    const auditionBtn = h('button.btn.sm.pr-aud-btn' + (state.audition ? '.on' : ''), {
      type: 'button',
      'aria-label': 'Note preview audition',
      title: 'Note preview audition',
      'aria-pressed': String(!!state.audition),
      'data-info': 'Toggle headphone note preview when clicking piano keys or editing notes',
      onclick: () => {
        state.audition = !state.audition;
        if (auditionBtn.classList) auditionBtn.classList.toggle('on', state.audition);
        if (auditionBtn.setAttribute) auditionBtn.setAttribute('aria-pressed', String(state.audition));
        if (state.audition) auditionPitch(60, 90);
      },
    }, prIco([
      ['path', { d: 'M3 9.5V8a5 5 0 0 1 10 0v1.5' }],
      ['rect', { x: '2', y: '9', width: '2.8', height: '4.2', rx: '1' }],
      ['rect', { x: '11.2', y: '9', width: '2.8', height: '4.2', rx: '1' }],
    ]));

    const zoomOutBtn = h('button.btn.sm.pr-zoom-btn', {
      type: 'button',
      'aria-label': 'Zoom out horizontally',
      title: 'Zoom out horizontally',
      'data-info': 'Zoom out Piano Roll (Shift+Scroll)',
      onclick: () => { zoomAroundCentre(1 / 1.3); },
    }, prIco([['path', { d: 'M3.5 8h9' }]]));
    const zoomInBtn = h('button.btn.sm.pr-zoom-btn', {
      type: 'button',
      'aria-label': 'Zoom in horizontally',
      title: 'Zoom in horizontally',
      'data-info': 'Zoom in Piano Roll (Shift+Scroll)',
      onclick: () => { zoomAroundCentre(1.3); },
    }, prIco([['path', { d: 'M8 3.5v9M3.5 8h9' }]]));
    const zoomFitBtn = h('button.btn.sm.pr-zoom-btn', {
      type: 'button',
      'aria-label': 'Fit notes in view',
      title: 'Fit notes in view',
      'data-info': 'Fit all clip notes horizontally and center vertically',
      onclick: () => fitView(),
    }, 'Fit');

    const keysCv = h('canvas.pr-keys');
    const gridCv = h('canvas.pr-grid');
    const playhead = h('div.pr-playhead');
    const gridWrap = h('div.pr-grid-wrap', null, gridCv, playhead);
    const body = h('div.pr-body', null, keysCv, gridWrap);

    /* Ableton Live 12 two-column MIDI editor: compact tabbed left inspector + full-height Piano Roll on the right */
    const clipHdr = h('div.clip-card-hdr', { style: { '--c': t.color || 'var(--acc)' } },
      h('i.clip-dot'),
      h('b.clip-card-name', { title: c.name }, c.name),
      infoEl,
      h('button.clip-play-btn', {
        type: 'button', 'aria-label': 'Audition MIDI clip from start',
        'data-info': 'Play from the start of ' + c.name,
        onclick: () => { if (HX.locate) HX.locate(c.start); if (HX.play) HX.play(); },
      }, '▶'));

    const grooveRow = h('div.pr-side-row', { hidden: !HX.groovePool },
      h('span.clip-lbl', null, 'Groove'));
    if (HX.groovePool && HX.groovePool.renderClipGrooveControls) {
      HX.groovePool.renderClipGrooveControls(grooveRow, c);
    }

    const prBar = h('div.pr-bar.pr-side-box', null,
      h('div.pr-side-row', null,
        h('span.clip-lbl', null, 'Grid'),
        h('div.pr-cluster', { role: 'group', 'aria-label': 'Grid and draw mode' }, gridSel, drawBtn)),
      h('div.pr-side-row', null,
        h('span.clip-lbl', null, 'Quant'),
        h('div.pr-cluster', { role: 'group', 'aria-label': 'Quantize controls' }, quantBtn, quantStrSel, quantCfgBtn)),
      h('div.pr-side-row', null,
        h('span.clip-lbl', null, 'Key'),
        h('div.pr-cluster', { role: 'group', 'aria-label': 'Scale key and mode' }, keySel, scaleSel, fitScaleBtn)),
      h('div.pr-side-row', null,
        h('span.clip-lbl', null, 'Tune'),
        h('div.pr-cluster', { role: 'group', 'aria-label': 'Tuning system' }, tuningSel, sclLoadBtn, sclInput)),
      HX.groovePool ? grooveRow : null,
      h('div.pr-side-row', null,
        h('span.clip-lbl', null, 'Expr'),
        h('div.pr-cluster', { role: 'group', 'aria-label': 'Chance and velocity deviation' },
          h('label.pr-inline-lbl', null, 'Chance%', chanceInp),
          h('label.pr-inline-lbl', null, '±Vel', velRangeInp))),
      opBtns.length ? h('div.pr-side-row.pr-ops-row', null,
        h('div.pr-cluster', { role: 'group', 'aria-label': 'Note timing and pitch transforms' }, ...opBtns)) : null,
      opBtns2.length ? h('div.pr-side-row.pr-ops-row', null,
        h('div.pr-cluster', { role: 'group', 'aria-label': 'Humanize, strum and duplicate' }, ...opBtns2)) : null,
      h('div.pr-side-row', null,
        toolsSel,
        velEl,
        h('div.pr-cluster', { role: 'group', 'aria-label': 'Velocity step controls' }, velDown, velUp),
        mpeEl));

    let prSideTab = 'notes';
    const notesPane = h('div.clip-pane.on', null, prBar);
    const envPane = h('div.clip-pane.clip-pane-env');
    const hasEnv = !!(HX.clipEnv && HX.clipEnv.mount && HX.clipEnv.mount(envPane, t, c));   // nothing to draw: this engine keeps no line for the notes of a clip
    const sideTabBtns = [];
    const setPrTab = (id) => {
      prSideTab = id;
      notesPane.classList.toggle('on', id === 'notes');
      envPane.classList.toggle('on', id === 'env');
      sideTabBtns.forEach((b) => {
        const on = b.dataset.prtab === id;
        b.classList.toggle('on', on);
        b.setAttribute('aria-selected', String(on));
      });
    };
    const mkTab = (id, label) => {
      const b = h('button.clip-stab' + (prSideTab === id ? '.on' : ''), {
        type: 'button', role: 'tab', 'data-prtab': id, 'aria-selected': String(prSideTab === id),
        onclick: () => setPrTab(id),
      }, label);
      sideTabBtns.push(b);
      return b;
    };
    const sideTabs = h('div.clip-side-tabs', { role: 'tablist', 'aria-label': 'MIDI clip tabs' },
      mkTab('notes', 'Notes'),
      hasEnv ? mkTab('env', 'Envelopes') : null);
    const side = h('div.pr-side', null, clipHdr, sideTabs, h('div.clip-panes', null, notesPane, hasEnv ? envPane : null));

    const prTopBar = h('div.pr-top-bar', { role: 'toolbar', 'aria-label': 'Piano roll view controls' },
      h('div.pr-cluster', { role: 'group', 'aria-label': 'Preview and scale' }, auditionBtn, scaleHiBtn, HX.prChords && HX.prChords.button ? HX.prChords.button(() => { state.dirty = true; draw(); }) : null),
      h('div.pr-cluster', { role: 'group', 'aria-label': 'Fold view' }, foldUsedBtn, foldBtn),
      h('span.hx-bar-spacer.pr-top-spacer'),
      h('div.pr-cluster', { role: 'group', 'aria-label': 'Zoom' }, zoomOutBtn, zoomInBtn, zoomFitBtn));

    const multiClipBar = h('div.pr-multiclip-bar', { hidden: true, role: 'tablist', 'aria-label': 'Multi-clip MIDI switcher' });
    const prMain = h('div.pr-main', null, prTopBar, multiClipBar, toolPanel, body);
    const root = h('div.pr-wrap', { tabindex: '0', role: 'region', 'aria-label': 'MIDI Piano Roll' }, side, prMain);

    root.addEventListener('focusin', () => { state.focused = true; });
    root.addEventListener('focusout', (e) => { if (!root.contains(e.relatedTarget)) state.focused = false; });

    bindGridPointer(gridCv);
    bindKeysPointer(keysCv);
    container.append(root);

    if (HX.bindToolbarOverflow && typeof prTopBar.getBoundingClientRect === 'function') {
      HX.bindToolbarOverflow(prTopBar, { keepFirst: 1, label: 'More' });
    }

    state.root = root;
    state.keysCv = keysCv;
    state.gridCv = gridCv;
    state.playhead = playhead;
    state.velEl = velEl;
    state.infoEl = infoEl;
    state.mpeEl = mpeEl;
    state.gridSel = gridSel;
    state.drawBtn = drawBtn;
    state.quantBtn = quantBtn;
    state.multiClipBar = multiClipBar;
    state.chanceInp = chanceInp;
    state.velRangeInp = velRangeInp;
    state.tuningSel = tuningSel;
    renderMultiClipBar();

    if (HX.prMpeMulti && HX.prMpeMulti.mountExpressionLanes) {
      const baseLanes = HX.prMpeMulti.mountExpressionLanes(prMain, {
        initialLane: state.expressionLane === 'chance' ? 'velocity' : state.expressionLane,
        onLaneChange: (id) => { state.expressionLane = id; },
        getContextData: () => {
          const pair = currentPair();
          if (!pair) return null;
          return {
            clip: pair.clip,
            color: pair.track.color || '#8eaab8',
            selected: state.selected,
            zoom: state.zoom,
            xOfBeat,
            beatOfX,
          };
        },
        onVelocitySet: (note, vel) => {
          const pair = currentPair();
          if (!pair || !note) return;
          const before = cloneNotes(pair.clip.notes);
          const next = cloneNotes(pair.clip.notes);
          const target = next.find((x) => x.noteId === note.noteId);
          if (!target) return;
          target.vel = Math.max(1, Math.min(127, vel));
          const edits = target.noteId ? [{ noteId: target.noteId, velocity: target.vel }] : [];
          commitGesture(pair.track, pair.clip, 'Edit note velocity', before, { edits, afterNotes: next });
        },
        onReleaseVelSet: (note, rv) => {
          const pair = currentPair();
          if (!pair || !note) return;
          const before = cloneNotes(pair.clip.notes);
          const next = cloneNotes(pair.clip.notes);
          const target = next.find((x) => x.noteId === note.noteId);
          if (!target) return;
          target.releaseVelocity = Math.max(0, Math.min(127, Math.round(rv)));
          const edits = target.noteId ? [{ noteId: target.noteId, release_velocity: target.releaseVelocity, releaseVelocity: target.releaseVelocity }] : [];
          commitGesture(pair.track, pair.clip, 'Edit release velocity', before, { edits, afterNotes: next });
        },
        onMpeChange: (note, laneId, beforePts) => { commitLaneEdit(note, laneId, beforePts); draw(); },
      });
      state.lanesCtl = baseLanes;

      /* Ableton Live 11/12 bottom expression drawer polish:
         add Chance (0-100% probability) tab, drag/ramp velocity & chance drawing, and collapsible toggle (safe in mock DOM). */
      const lanesEl = (baseLanes && baseLanes.el) || (prMain.querySelector && prMain.querySelector('.pr-lanes'));
      const lanesTabs = lanesEl && lanesEl.querySelector && lanesEl.querySelector('.pr-lane-tabs');
      const laneCv = lanesEl && lanesEl.querySelector && lanesEl.querySelector('.pr-lane-cv');
      if (lanesEl && lanesTabs && laneCv && baseLanes) {
        let rampLine = null;
        let isChance = state.expressionLane === 'chance';

        const drawChanceOrOverlay = () => {
          const pair = currentPair();
          if (!pair) return;
          const w = laneCv.clientWidth || 400;
          const ch = laneCv.clientHeight || 56;
          if (isChance) {
            const ctx = HX.fitCanvas ? HX.fitCanvas(laneCv, w, ch) : (laneCv.getContext && laneCv.getContext('2d'));
            if (!ctx) return;
            const bg0 = (HX.css && HX.css('--bg0')) || '#18181b';
            const grid1 = (HX.css && HX.css('--grid1')) || '#2c2c34';
            const acc = pair.track.color || '#8eaab8';
            const tx0 = (HX.css && HX.css('--tx0')) || '#f4f4f5';
            const mono = (HX.css && HX.css('--mono')) || 'monospace';
            const pad = 6;
            const plotH = Math.max(8, ch - pad * 2);
            if (HX.prMpeMulti && HX.prMpeMulti.drawLaneGrid) {
              HX.prMpeMulti.drawLaneGrid(ctx, w, ch, pad, plotH, {
                clip: pair.clip,
                zoom: state.zoom,
                xOfBeat,
                beatOfX,
              }, 'chance', { min: 0, max: 100, unit: '%' });
            } else {
              ctx.fillStyle = bg0;
              ctx.fillRect(0, 0, w, ch);
              ctx.fillStyle = grid1;
              ctx.fillRect(0, Math.round(pad + plotH * 0.5), w, 1);
            }
            const notes = pair.clip.notes || [];
            for (let i = 0; i < notes.length; i++) {
              const n = notes[i];
              const nx = xOfBeat(n.t);
              if (nx < -8 || nx > w + 8) continue;
              const prob = typeof n.probability === 'number' ? Math.max(0, Math.min(100, Math.round(n.probability))) : 100;
              const yv = pad + (1 - prob / 100) * plotH;
              const sel = state.selected.has(n.noteId);
              ctx.fillStyle = acc;
              ctx.globalAlpha = sel ? 1 : 0.78;
              ctx.fillRect(nx, yv, 2.5, ch - pad - yv);
              ctx.fillRect(nx - 2.5, yv - 2.5, 7, 5);
              if (sel) {
                ctx.fillStyle = tx0;
                ctx.font = '9px ' + mono;
                ctx.fillText(prob + '%', nx + 5, Math.max(10, yv + 3));
              }
              ctx.globalAlpha = 1;
            }
          } else {
            baseLanes.draw();
          }
          if (rampLine && laneCv.getContext) {
            const ctx = laneCv.getContext('2d');
            if (ctx) {
              ctx.save();
              ctx.strokeStyle = (HX.css && HX.css('--acc')) || '#e0895d';
              ctx.lineWidth = 1.5;
              if (ctx.setLineDash) ctx.setLineDash([4, 3]);
              ctx.beginPath();
              ctx.moveTo(rampLine.x0, rampLine.y0);
              ctx.lineTo(rampLine.x1, rampLine.y1);
              ctx.stroke();
              if (ctx.setLineDash) ctx.setLineDash([]);
              ctx.restore();
            }
          }
        };

        const chanceBtn = h('button.pr-lane-tab', {
          type: 'button',
          role: 'tab',
          'data-lane': 'chance',
          'aria-selected': String(isChance),
          'data-info': 'Per-note Chance / Probability (0–100%) · drag bars or ⌘/⌥-drag linear ramp',
          onclick: () => setLaneWithChance('chance'),
        }, 'Chance');

        const setLaneWithChance = (id) => {
          if (id === 'chance') {
            isChance = true;
            state.expressionLane = 'chance';
            lanesTabs.querySelectorAll('.pr-lane-tab[data-lane]').forEach((btn) => {
              btn.setAttribute('aria-selected', btn === chanceBtn ? 'true' : 'false');
            });
            drawChanceOrOverlay();
          } else {
            isChance = false;
            chanceBtn.setAttribute('aria-selected', 'false');
            baseLanes.setLane(id);
            state.expressionLane = id;
            drawChanceOrOverlay();
          }
        };

        /* Insert Chance right after Velocity tab */
        const velTab = lanesTabs.querySelector('.pr-lane-tab[data-lane="velocity"]');
        if (velTab && velTab.nextSibling) lanesTabs.insertBefore(chanceBtn, velTab.nextSibling);
        else lanesTabs.append(chanceBtn);

        /* Ensure clicking other tabs clears Chance active state */
        lanesTabs.querySelectorAll('.pr-lane-tab[data-lane]').forEach((btn) => {
          if (btn === chanceBtn) return;
          btn.addEventListener('click', () => {
            isChance = false;
            chanceBtn.setAttribute('aria-selected', 'false');
          });
        });

        /* Smooth drag + Cmd/Alt linear ramp drawing in Velocity & Chance lanes */
        let laneDrag = null;
        laneCv.addEventListener('pointerdown', (e) => {
          if (e.button !== 0) return;
          const active = isChance ? 'chance' : baseLanes.getLane();
          if (active !== 'velocity' && active !== 'chance') return;
          const pair = currentPair();
          if (!pair) return;
          e.stopImmediatePropagation();
          const rect = laneCv.getBoundingClientRect();
          const x = e.clientX - rect.left;
          const y = e.clientY - rect.top;
          const isRamp = !!(e.metaKey || e.ctrlKey || e.altKey);
          const before = cloneNotes(pair.clip.notes);
          laneDrag = { mode: active, isRamp, x0: x, y0: y, before, changed: false, byId: new Map(before.map((n) => [n.noteId, n])) };
          let offEsc = () => {};
          if (laneCv.setPointerCapture) try { laneCv.setPointerCapture(e.pointerId); } catch (_) {}

          const applyPointOrRamp = (cx, cy) => {
            const ch = laneCv.clientHeight || 56;
            const pad = 6;
            const plotH = Math.max(8, ch - pad * 2);
            const normOf = (py) => Math.max(0, Math.min(1, 1 - (py - pad) / plotH));
            const valOf = (py) => active === 'chance'
              ? Math.round(normOf(py) * 100)
              : Math.max(1, Math.min(127, Math.round(1 + normOf(py) * 126)));

            const notes = pair.clip.notes || [];
            if (laneDrag.isRamp) {
              /* each ramp is drawn from the notes as they were: a note the line no longer reaches (the drag came
                 back) gets its own value again, it does not keep the value of a longer ramp */
              notes.forEach((n) => {
                const b = laneDrag.byId.get(n.noteId);
                if (!b) return;
                if (active === 'chance') n.probability = b.probability; else n.vel = b.vel;
              });
              laneDrag.changed = false;
              rampLine = { x0: laneDrag.x0, y0: laneDrag.y0, x1: cx, y1: cy };
              const b0 = beatOfX(laneDrag.x0), b1 = beatOfX(cx);
              const loB = Math.min(b0, b1), hiB = Math.max(b0, b1);
              const v0 = valOf(laneDrag.y0), v1 = valOf(cy);
              const delta = b1 - b0;
              const span = Math.abs(delta) < 1e-6 ? 1e-6 : delta;
              const hasSel = state.selected.size > 0;
              notes.forEach((n) => {
                if (hasSel && !state.selected.has(n.noteId)) return;
                if (n.t >= loB - 0.05 && n.t <= hiB + 0.05) {
                  const frac = Math.max(0, Math.min(1, (n.t - b0) / span));
                  const v = Math.round(v0 + (v1 - v0) * frac);
                  if (active === 'chance') n.probability = Math.max(0, Math.min(100, v));
                  else n.vel = Math.max(1, Math.min(127, v));
                  laneDrag.changed = true;
                }
              });
            } else {
              const beat = beatOfX(cx);
              const v = valOf(cy);
              const tolBeats = Math.max(0.08, 10 / Math.max(16, state.zoom));
              let hit = null, bestD = tolBeats;
              for (let i = notes.length - 1; i >= 0; i--) {
                const d = Math.abs(notes[i].t - beat);
                if (d <= bestD) { bestD = d; hit = notes[i]; }
              }
              if (!hit) {
                for (let i = notes.length - 1; i >= 0; i--) {
                  if (beat >= notes[i].t && beat <= notes[i].t + notes[i].len) { hit = notes[i]; break; }
                }
              }
              if (hit) {
                if (active === 'chance') hit.probability = v;
                else hit.vel = v;
                laneDrag.changed = true;
              }
            }
            state.dirty = true;
            draw();
            drawChanceOrOverlay();
          };
          applyPointOrRamp(x, y);

          const onMove = (ev) => {
            if (!laneDrag) return;
            const r = laneCv.getBoundingClientRect();
            applyPointOrRamp(ev.clientX - r.left, ev.clientY - r.top);
          };
          const onUp = () => {
            laneCv.removeEventListener('pointermove', onMove);
            laneCv.removeEventListener('pointerup', onUp);
            laneCv.removeEventListener('pointercancel', onCancel);
            offEsc();
            rampLine = null;
            if (!laneDrag) return;
            const d = laneDrag;
            laneDrag = null;
            if (!d.changed) { drawChanceOrOverlay(); return; }
            const after = cloneNotes(pair.clip.notes);
            const edits = [];
            after.forEach((n) => {
              const b = d.before.find((o) => o.noteId === n.noteId);
              if (!b || !n.noteId) return;
              if (d.mode === 'chance' && n.probability !== b.probability) {
                edits.push({ noteId: n.noteId, probability: n.probability });
              } else if (d.mode === 'velocity' && n.vel !== b.vel) {
                edits.push({ noteId: n.noteId, velocity: n.vel });
              }
            });
            pair.clip.notes = cloneNotes(d.before);
            if (edits.length) {
              const lbl = d.mode === 'chance'
                ? (d.isRamp ? 'Chance ramp' : 'Edit note probability')
                : (d.isRamp ? 'Velocity ramp' : 'Edit note velocity');
              commitGesture(pair.track, pair.clip, lbl, d.before, { edits, afterNotes: after });
            }
            drawChanceOrOverlay();
          };
          const onCancel = () => {
            laneCv.removeEventListener('pointermove', onMove);
            laneCv.removeEventListener('pointerup', onUp);
            laneCv.removeEventListener('pointercancel', onCancel);
            offEsc();
            rampLine = null;
            if (laneDrag) { pair.clip.notes = cloneNotes(laneDrag.before); laneDrag = null; }
            state.dirty = true;
            draw();
            drawChanceOrOverlay();
          };
          laneCv.addEventListener('pointermove', onMove);
          laneCv.addEventListener('pointerup', onUp);
          laneCv.addEventListener('pointercancel', onCancel);
          offEsc = escCancels(onCancel);
        }, true);

        state.lanesCtl = {
          el: lanesEl,
          getLane: () => (isChance ? 'chance' : baseLanes.getLane()),
          setLane: setLaneWithChance,
          draw: drawChanceOrOverlay,
        };

        let collapsed = HX.prefs ? HX.prefs.get('prLanesCollapsed', false) === true : false;
        const syncCollapse = () => {
          if (lanesEl.classList) lanesEl.classList.toggle('collapsed', collapsed);
          togBtn.textContent = collapsed ? '▴ Show' : '▾ Hide';
          if (togBtn.setAttribute) togBtn.setAttribute('aria-expanded', String(!collapsed));
          state.dirty = true;
          requestAnimationFrame(draw);
        };
        const togBtn = h('button.pr-lane-tab.pr-lane-tog', {
          type: 'button',
          'data-info': 'Show or hide the Velocity, Chance & MPE expression lane below the Piano Roll',
          onclick: () => {
            collapsed = !collapsed;
            if (HX.prefs) HX.prefs.set('prLanesCollapsed', collapsed);
            syncCollapse();
          },
        }, collapsed ? '▴ Show' : '▾ Hide');
        lanesTabs.append(togBtn);
        /* Clicking any lane tab when collapsed opens the drawer automatically */
        lanesTabs.addEventListener('click', (e) => {
          if (e.target && e.target !== togBtn && collapsed) {
            collapsed = false;
            if (HX.prefs) HX.prefs.set('prLanesCollapsed', false);
            syncCollapse();
          }
        });
        syncCollapse();
      }
    }

    if (state._gridRO && typeof state._gridRO.disconnect === 'function') {
      try { state._gridRO.disconnect(); } catch (_) {}
      state._gridRO = null;
    }
    if (typeof ResizeObserver === 'function') {
      state._gridRO = new ResizeObserver(() => { state.dirty = true; requestAnimationFrame(draw); });
      state._gridRO.observe(gridWrap);
    }

    updateMpeBadge(t.id, c);
    loadTrackMpe(t, c);

    requestAnimationFrame(draw);
  }

  if (HX.onFrame) {
    /* The open clip is searched for among every track's clips once and kept while it is still on its track (the
       search used to run sixty times a second), and the playhead's style is written only when it moved. */
    let framePair = null;
    const framePairNow = () => {
      const id = state.clipId || (S && S.ui && S.ui.clipId);
      if (!id) { framePair = null; return null; }
      const fp = framePair;
      if (fp && fp.clip.id === id && fp.clip.kind === 'midi' && fp.track.clips && fp.track.clips.indexOf(fp.clip) >= 0) return fp;
      framePair = currentPair();
      return framePair;
    };
    HX.onFrame((beat) => {
      if (!state.root || !state.root.isConnected) return;
      if (state.dirty) draw();
      const ph = state.playhead;
      if (!ph) return;
      const f = framePairNow();
      if (f) {
        const rel = HX.noteLen ? HX.noteLen(f.clip.start, beat - f.clip.start) : beat - f.clip.start;
        const tx = 'translateX(' + Math.round(xOfBeat(rel)) + 'px)';
        const op = (rel >= 0 && rel <= noteSpan(f.clip)) ? '1' : '0';
        if (ph._tx !== tx) { ph._tx = tx; ph.style.transform = tx; }
        if (ph._op !== op) { ph._op = op; ph.style.opacity = op; }
      }
    });
  }

  document.addEventListener('keyup', (e) => {
    if (e && e.key && e.key.toLowerCase() === 'e') state.eKeyDown = false;
  }, true);
  /* E let go while another window had the keys never sends its keyup: without this every later click chopped a note */
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('blur', () => { state.eKeyDown = false; });
  }

  HX.on('midiNotes', (cid) => { if (cid === state.clipId) { state.dirty = true; draw(); } });
  HX.on('select', () => {
    if (S && S.ui && Array.isArray(S.ui.clipSel) && S.ui.clipSel.length >= 2) {
      syncMultiClipSelection(S.ui.clipSel);
    }
  });
  HX.on('theme', () => { state.dirty = true; });
  HX.on('drawMode', (on) => {
    if (state.drawBtn && state.drawBtn.setAttribute) {
      state.drawBtn.setAttribute('aria-pressed', String(!!on));
      if (state.drawBtn.classList) state.drawBtn.classList.toggle('on', !!on);
    }
  });

  if (HX.on) {
    HX.on('song-key', (ev) => {
      if (!ev || ev.source === 'pianoroll') return;
      relayoutRows(() => {
        state.scaleRoot = ((parseInt(ev.root, 10) || 0) % 12 + 12) % 12;
        state.scaleId = ev.scaleId || 'none';
        if (state.scaleId !== 'none') { state.lastScaleId = state.scaleId; state.scaleHighlight = true; }
        state.scaleTouched = true;
      });
      if (state._syncKeySel) state._syncKeySel();
      state.dirty = true;
      draw();
    });
  }

  HX.pianoRoll = {
    mount,
    draw,
    state,
    notesToImportJson,
    snapBeat,
    pxPerBeat,
    pageGridBeats,
    quantiseNotes,
    openQuantizeDialog,
    closeQuantizeDialog,
    stretchSelected,
    chopNoteAt,
    setTuningSystem,
    loadScalaFile,
    transposeSelected,
    deleteSelected,
    duplicateSelected,
    duplicateLoopOrSelected,
    commitLaneEdit,
    bendRangeFor,
    adjustVelocitySelected,
    drawNewNote,
    moveSelected,
    moveLaneOps,
    resizeSelected,
    snapPitch,
    visiblePitches,
    fitView,
    auditionPitch,
    maxScrollY,
    clampScrollY,
    relayoutRows,
    generatorRange,
    applyMidiTool,
    applyMidiOp: applyMidiTool,
    midiToolAvailable,
    commitGesture,
    pickMemberChannel,
    setGhostClips,
    getGhostClips,
    syncMultiClipSelection,
    switchActiveClip,
    setExpressionLane,
    getExpressionLane,
    setVelocityDeviation,
    applyTransform,
    MIXED_REFUSAL,
  };
})();
