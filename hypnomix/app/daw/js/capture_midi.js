/* Hypnomix · Computer MIDI Keyboard (QWERTY) & Capture MIDI (Ableton Live 12 workflow).
 *
 * - HX.midiKbd: toggles QWERTY piano input (A W S E D F T G Y H U J K -> C..C),
 *   Z/X shift octave (C0..C7, default C3 = 48), C/V adjust velocity (20..127).
 *   Fires read-only midi_note_preview and records note-on/note-off into a rolling 30s buffer.
 * - HX.captureMidi: converts the rolling 30s buffer's recent notes into a new MIDI clip
 *   on the selected MIDI track at the playhead (without needing Record armed) as a single
 *   reversible undo step via HX.commit.
 */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  /* the app's real globals: HX.S (store.js: session, ui, history) and HX.T (transport.js: playing, stopBeat, anchorBeat) */
  const getS = () => HX.S;
  const allTracks = () => {
    if (HX.allTracks) return HX.allTracks();
    const st = getS();
    return (st && st.session && Array.isArray(st.session.tracks) ? st.session.tracks : ((st && st.tracks) || []));
  };
  const trackById = (id) => (HX.track ? HX.track(id) : allTracks().find((x) => x.id === id)) || null;

  const WINDOW_MS = 30000;
  const MIN_OCTAVE = 0;   /* C0 = 12 */
  const MAX_OCTAVE = 7;   /* C7 = 96 */
  const DEFAULT_OCTAVE = 3; /* C3 = 48 */
  const MIN_VEL = 20;
  const MAX_VEL = 127;
  const DEFAULT_VEL = 100;
  const VEL_STEP = 10;

  /* QWERTY -> semitone offset from current octave's C */
  const KEY_TO_SEMITONE = {
    a: 0,  /* C  */
    w: 1,  /* C# */
    s: 2,  /* D  */
    e: 3,  /* D# */
    d: 4,  /* E  */
    f: 5,  /* F  */
    t: 6,  /* F# */
    g: 7,  /* G  */
    y: 8,  /* G# */
    h: 9,  /* A  */
    u: 10, /* A# */
    j: 11, /* B  */
    k: 12, /* C+1 */
  };

  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const round4 = (v) => Math.round(v * 10000) / 10000;
  const cloneClip = (c) => (c ? JSON.parse(JSON.stringify(c)) : null);

  let enabled = false;
  let octave = DEFAULT_OCTAVE;
  let velocity = DEFAULT_VEL;
  let clipSeq = 0;
  let noteSeq = 0;

  /* Rolling buffer of completed notes: { pitch, vel, startMs, endMs, trackId } */
  const buffer = [];
  /* Currently held keys: key (lowercase) -> { pitch, vel, startMs, trackId } */
  const active = new Map();
  /* Currently held external/hardware notes (Push 3 / MIDI): id -> { pitch, vel, startMs, trackId } */
  const extActive = new Map();

  let nowFn = () => Date.now();

  function pruneBuffer(now) {
    const cutoff = now - WINDOW_MS;
    while (buffer.length && buffer[0].endMs < cutoff) buffer.shift();
  }

  function basePitch() {
    return (octave + 1) * 12; /* octave 3 -> 48 (C3) */
  }

  function pitchForKey(key) {
    const k = String(key || '').toLowerCase();
    if (!Object.prototype.hasOwnProperty.call(KEY_TO_SEMITONE, k)) return null;
    return clamp(basePitch() + KEY_TO_SEMITONE[k], 0, 127);
  }

  function noteName(p) {
    return NOTE_NAMES[((p % 12) + 12) % 12] + (Math.floor(p / 12) - 1);
  }

  function selectedMidiTrack(explicitTrackId) {
    const st = getS();
    if (!st && explicitTrackId == null) return null;
    const tid = explicitTrackId != null ? explicitTrackId : (st.ui && st.ui.trackId);
    if (tid == null) return null;
    const t = trackById(tid);
    if (t && t.kind === 'midi') return t;
    return null;
  }

  function previewTrackId() {
    const t = selectedMidiTrack();
    if (t) return t.id;
    const st = getS();
    if (st && st.ui && st.ui.trackId) return st.ui.trackId;
    const firstMidi = allTracks().find((x) => x.kind === 'midi');
    return firstMidi ? firstMidi.id : 't1';
  }

  function firePreview(trackId, pitch, vel) {
    if (HX.batchd && typeof HX.batchd.previewNote === 'function') {
      return HX.batchd.previewNote(trackId, pitch, vel, 250, 1);
    }
    const args = {
      track_id: String(trackId),
      note: clamp(Math.round(pitch), 0, 127),
      velocity: clamp(Math.round(vel), 1, 127),
      duration_ms: 250,
      channel: 1,
    };
    if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
      return HX.mcp.call('midi_note_preview', args, { quiet: true });
    }
    if (HX.log) HX.log('mock', 'midi_note_preview ' + JSON.stringify(args));
    return Promise.resolve(args);
  }

  function isTypingTarget(el) {
    if (!el) return false;
    const tag = el.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
    if (el.isContentEditable) return true;
    return false;
  }

  function isBlockedByUi(target) {
    if (HX.noEngineScreen && HX.noEngineScreen()) return true;
    if (HX.modalOpen && HX.modalOpen()) return true;
    if (isTypingTarget(target)) return true;
    if (typeof document !== 'undefined' && isTypingTarget(document.activeElement)) return true;
    return false;
  }

  function noteOn(key, opts) {
    const k = String(key || '').toLowerCase();
    const pitch = pitchForKey(k);
    if (pitch === null) return null;
    if (active.has(k)) return active.get(k);
    const now = (opts && typeof opts.now === 'number') ? opts.now : nowFn();
    pruneBuffer(now);
    const trackId = (opts && opts.trackId) || previewTrackId();
    const ev = { pitch, vel: velocity, startMs: now, trackId };
    active.set(k, ev);
    firePreview(trackId, pitch, velocity);
    syncButtons();
    return ev;
  }

  function noteOff(key, opts) {
    const k = String(key || '').toLowerCase();
    const ev = active.get(k);
    if (!ev) return null;
    active.delete(k);
    const now = (opts && typeof opts.now === 'number') ? opts.now : nowFn();
    const endMs = Math.max(now, ev.startMs + 30);
    const rec = { pitch: ev.pitch, vel: ev.vel, startMs: ev.startMs, endMs, trackId: ev.trackId };
    buffer.push(rec);
    pruneBuffer(now);
    syncButtons();
    return rec;
  }

  function releaseAll(now) {
    const t = typeof now === 'number' ? now : nowFn();
    for (const k of Array.from(active.keys())) noteOff(k, { now: t });
  }

  function setOctave(next) {
    octave = clamp(Math.round(next), MIN_OCTAVE, MAX_OCTAVE);
    syncButtons();
    if (HX.toast) HX.toast('MIDI Keyboard: C' + octave + ' (' + basePitch() + ') · vel ' + velocity, 1400);
    return octave;
  }

  function shiftOctave(delta) {
    return setOctave(octave + delta);
  }

  function setVelocity(next) {
    velocity = clamp(Math.round(next), MIN_VEL, MAX_VEL);
    syncButtons();
    if (HX.toast) HX.toast('MIDI Keyboard: vel ' + velocity + ' · C' + octave, 1400);
    return velocity;
  }

  function shiftVelocity(delta) {
    return setVelocity(velocity + delta);
  }

  function setEnabled(on) {
    const next = !!on;
    if (enabled === next) return enabled;
    enabled = next;
    if (!enabled) releaseAll();
    syncButtons();
    if (HX.toast) HX.toast(enabled ? ('Computer MIDI Keyboard ON (C' + octave + ', vel ' + velocity + ')') : 'Computer MIDI Keyboard OFF', 1800);
    return enabled;
  }

  function toggle() {
    return setEnabled(!enabled);
  }

  function getBuffer(now) {
    const t = typeof now === 'number' ? now : nowFn();
    pruneBuffer(t);
    const out = buffer.slice();
    for (const ev of active.values()) {
      out.push({ pitch: ev.pitch, vel: ev.vel, startMs: ev.startMs, endMs: Math.max(t, ev.startMs + 30), trackId: ev.trackId });
    }
    for (const ev of extActive.values()) {
      out.push({ pitch: ev.pitch, vel: ev.vel, startMs: ev.startMs, endMs: Math.max(t, ev.startMs + 30), trackId: ev.trackId });
    }
    out.sort((a, b) => a.startMs - b.startMs);
    return out;
  }

  function recordNote(ev) {
    if (!ev || ev.pitch == null) return null;
    const now = nowFn();
    const startMs = typeof ev.startMs === 'number' ? ev.startMs : now;
    const endMs = Math.max(typeof ev.endMs === 'number' ? ev.endMs : (startMs + 140), startMs + 30);
    const velRaw = ev.vel != null ? Number(ev.vel) : DEFAULT_VEL;
    const vel = clamp(Math.round(velRaw <= 1 && velRaw > 0 ? velRaw * 127 : velRaw), 1, 127);
    const rec = {
      pitch: clamp(Math.round(Number(ev.pitch)), 0, 127),
      vel,
      startMs,
      endMs,
      trackId: ev.trackId || previewTrackId(),
    };
    buffer.push(rec);
    pruneBuffer(now);
    syncButtons();
    return rec;
  }

  function recordNoteOn(pitch, vel, opts) {
    if (pitch == null) return null;
    const p = clamp(Math.round(Number(pitch)), 0, 127);
    const now = (opts && typeof opts.now === 'number') ? opts.now : nowFn();
    const key = String((opts && opts.key != null) ? opts.key : ('p:' + p));
    const vRaw = vel != null ? Number(vel) : DEFAULT_VEL;
    const v = clamp(Math.round(vRaw <= 1 && vRaw > 0 ? vRaw * 127 : vRaw), 1, 127);
    pruneBuffer(now);
    const ev = { pitch: p, vel: v, startMs: now, trackId: (opts && opts.trackId) || previewTrackId() };
    extActive.set(key, ev);
    syncButtons();
    return ev;
  }

  function recordNoteOff(pitch, opts) {
    const p = pitch != null ? clamp(Math.round(Number(pitch)), 0, 127) : null;
    const key = String((opts && opts.key != null) ? opts.key : (p != null ? ('p:' + p) : ''));
    const ev = extActive.get(key);
    if (!ev) return null;
    extActive.delete(key);
    const now = (opts && typeof opts.now === 'number') ? opts.now : nowFn();
    return recordNote({
      pitch: ev.pitch,
      vel: ev.vel,
      startMs: ev.startMs,
      endMs: Math.max(now, ev.startMs + 30),
      trackId: ev.trackId,
    });
  }

  function clearBuffer() {
    buffer.length = 0;
    active.clear();
    extActive.clear();
    syncButtons();
  }

  /* ── Op handler for reversible Capture MIDI clip creation via HX.commit ── */
  const H = (HX.opHandlers = HX.opHandlers || {});
  /* the engine makes the captured clip a real MIDI region (engine undo steps "add midi region" + "import midi json"); the view then
     reads the track's regions back (HX.afterEngineOps), so the clip survives every reload */
  function captureCall(op, v) {
    if (!v || !v.clip) return null;
    const c = v.clip;
    const st = getS();
    const sess = (st && st.session) || {};
    const spb = ((Number(sess.sampleRate) || 48000) * 60) / (Number(sess.tempo) || 120);
    const b2s = HX.beatsToSamples || ((b) => Math.max(0, Math.round(b * spb)));
    const toJson = HX.pianoRoll && HX.pianoRoll.notesToImportJson;
    const midi = toJson ? toJson(c.notes || []) : {
      ticks_per_quarter: 960, time_signature: '4/4', channel_base: 'one',
      midi_events: (c.notes || []).map((n) => ({ bar: Math.floor(n.t / 4) + 1, b: 1 + (n.t % 4), n: n.pitch, v: n.vel, l: n.len, channel: n.channel || 1 })),
    };
    return {
      tool: 'midi_note_import_json_to_new_region_samples',
      args: { trackId: String(op.trackId), name: c.name || 'Captured MIDI', startSample: b2s(c.start), endSample: b2s(c.start + c.len), midi },
    };
  }

  H.midiClipCapture = {
    undo: ['import midi json', 'add midi region'],   // the engine's two steps for a new region with notes, last first
    get: (op) => {
      const t = trackById(op.trackId);
      if (!t || !t.clips) return null;
      const c = t.clips.find((x) => x.id === op.key);
      return c ? { clip: cloneClip(c) } : null;
    },
    apply(op, v) {
      const st = getS();
      const t = trackById(op.trackId);
      if (!t) return;
      t.clips = t.clips || [];
      if (v && v.clip) {
        if (!t.clips.some((c) => c.id === v.clip.id)) t.clips.push(cloneClip(v.clip));
        if (st && st.ui) st.ui.clipId = v.clip.id;
      } else {
        t.clips = t.clips.filter((c) => c.id !== op.key);
        if (st && st.ui && st.ui.clipId === op.key) st.ui.clipId = null;
      }
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.emit) { HX.emit('session'); HX.emit('select'); }
    },
    call: captureCall,
    async send(op, v) {
      const d = captureCall(op, v);
      if (!d) return null;                                      // undo on the demo session: apply() already took it out
      if (!HX.mcp || !HX.mcp.connected) { if (HX.log) HX.log('mock', d.tool + ' ' + JSON.stringify(d.args)); return null; }
      const t = trackById(op.trackId);
      if (!t || !t.real) { if (HX.log) HX.log('err', d.tool + ' skipped: mock track'); return null; }
      const r = await HX.mcp.call(d.tool, d.args);
      const rid = r && ((r.region && r.region.regionId) || r.regionId);
      const st = getS();
      if (rid && st && st.ui && st.ui.clipId === op.key) st.ui.clipId = String(rid);   // the engine's region stays selected after the re-read
      return r;
    },
    tracks: (op) => [op.trackId],
  };

  /* ── Capture MIDI: convert rolling buffer -> new MIDI clip at playhead ── */
  async function captureMidi(opts) {
    const now = (opts && typeof opts.now === 'number') ? opts.now : nowFn();
    const autoCreate = !!(opts && opts.autoCreateMidiTrack);
    let t = selectedMidiTrack(opts && opts.trackId);
    const events = getBuffer(now);
    if (!t && autoCreate) {
      if (!events.length) {
        if (HX.toast) HX.toast('No recent MIDI notes — play Push 3 pads, MIDI controller, or QWERTY keys first', 2600);
        return null;
      }
      // Pick an existing MIDI track if present, else automatically create a new MIDI track (Ableton Live parity)
      t = allTracks().find((x) => x && x.kind === 'midi' && !x.isMaster && !x.isReturn) || null;
      if (!t && typeof HX.addTrack === 'function') {
        try {
          await HX.addTrack('midi');
          t = selectedMidiTrack() || allTracks().find((x) => x && x.kind === 'midi' && !x.isMaster && !x.isReturn) || null;
        } catch (_) {}
      }
    }
    if (!t) {
      if (HX.toast) HX.toast('Select a MIDI track to capture MIDI', 2400);
      return null;
    }
    if (!events.length) {
      if (HX.toast) HX.toast('No recent MIDI notes to capture', 2200);
      return null;
    }
    const st = getS();
    const tr = HX.T;
    const tempo = (opts && opts.tempo) || (st && st.session && st.session.tempo) || 120;
    const beatsPerMs = tempo / 60000;
    const t0 = events[0].startMs;
    let maxEndBeat = 0;

    const notes = events.map((ev) => {
      const startBeat = Math.max(0, (ev.startMs - t0) * beatsPerMs);
      const durBeat = Math.max(0.125, (Math.max(ev.endMs, ev.startMs + 50) - ev.startMs) * beatsPerMs);
      if (startBeat + durBeat > maxEndBeat) maxEndBeat = startBeat + durBeat;
      return {
        noteId: 'cap-n' + (++noteSeq),
        channel: 1,
        t: round4(startBeat),
        len: round4(durBeat),
        pitch: clamp(Math.round(ev.pitch), 0, 127),
        vel: clamp(Math.round(ev.vel), 1, 127),
      };
    });

    const playhead = (opts && typeof opts.playhead === 'number')
      ? opts.playhead
      : (HX.pos ? HX.pos() : ((tr && (tr.playing ? tr.anchorBeat : tr.stopBeat)) || 0));
    const clipLen = Math.max(4, Math.ceil(maxEndBeat / 4) * 4);
    const clip = {
      id: 'cap-clip-' + (++clipSeq),
      name: 'Captured MIDI',
      start: round4(Math.max(0, playhead)),
      len: clipLen,
      gainDb: 0,
      kind: 'midi',
      fadeIn: 0,
      fadeOut: 0,
      notes,
    };

    const op = {
      trackId: t.id,
      param: 'midiClipCapture',
      key: clip.id,
      before: null,
      after: { clip },
    };

    if (HX.commit) {
      await HX.commit('Capture MIDI (' + notes.length + (notes.length === 1 ? ' note)' : ' notes)'), [op]);
    } else {
      H.midiClipCapture.apply(op, op.after);
    }

    if (HX.toast) HX.toast('Captured ' + notes.length + (notes.length === 1 ? ' note' : ' notes') + ' to ' + (t.name || t.id), 2200);
    return clip;
  }

  /* ── Keyboard listeners (capture phase so active QWERTY piano preempts single-key DAW shortcuts) ── */
  function handleKeyDown(e) {
    if (!enabled) return false;
    if (e.metaKey || e.ctrlKey || e.altKey) return false;
    if (isBlockedByUi(e.target)) return false;
    const k = String(e.key || '').toLowerCase();

    if (k === 'z') {
      e.preventDefault();
      if (e.stopImmediatePropagation) e.stopImmediatePropagation();
      if (!e.repeat) shiftOctave(-1);
      return true;
    }
    if (k === 'x') {
      e.preventDefault();
      if (e.stopImmediatePropagation) e.stopImmediatePropagation();
      if (!e.repeat) shiftOctave(1);
      return true;
    }
    if (k === 'c') {
      e.preventDefault();
      if (e.stopImmediatePropagation) e.stopImmediatePropagation();
      if (!e.repeat) shiftVelocity(-VEL_STEP);
      return true;
    }
    if (k === 'v') {
      e.preventDefault();
      if (e.stopImmediatePropagation) e.stopImmediatePropagation();
      if (!e.repeat) shiftVelocity(VEL_STEP);
      return true;
    }
    if (Object.prototype.hasOwnProperty.call(KEY_TO_SEMITONE, k)) {
      e.preventDefault();
      if (e.stopImmediatePropagation) e.stopImmediatePropagation();
      if (!e.repeat) noteOn(k);
      return true;
    }
    return false;
  }

  function handleKeyUp(e) {
    if (!enabled) return false;
    const k = String(e.key || '').toLowerCase();
    if (!active.has(k)) return false;
    e.preventDefault();
    if (e.stopImmediatePropagation) e.stopImmediatePropagation();
    noteOff(k);
    return true;
  }

  /* ── Top bar buttons ── */
  let btnKbd = null;
  let btnCap = null;
  let btnCapTop = null;

  function syncButtons() {
    if (btnKbd) {
      btnKbd.classList.toggle('on', enabled);
      btnKbd.setAttribute('aria-pressed', enabled ? 'true' : 'false');
      btnKbd.title = 'Computer MIDI Keyboard (' + (enabled ? 'ON' : 'OFF') + ' · C' + octave + ' · vel ' + velocity + ')';
    }
    const hasNotes = buffer.length > 0 || active.size > 0 || extActive.size > 0;
    if (btnCap) btnCap.classList.toggle('has-notes', hasNotes);
    if (btnCapTop && btnCapTop !== btnCap) btnCapTop.classList.toggle('has-notes', hasNotes);
  }

  function mount() {
    if (typeof document === 'undefined') return;
    btnKbd = document.getElementById('btnMidiKbd');
    btnCap = document.getElementById('btnCaptureMidi');
    btnCapTop = document.getElementById('btnCaptureMidiTop');
    if (btnKbd && !btnKbd._hxMidiKbdBound) {
      btnKbd._hxMidiKbdBound = true;
      btnKbd.addEventListener('click', () => toggle());
    }
    [btnCap, btnCapTop].forEach((b) => {
      if (b && !b._hxCaptureMidiBound) {
        b._hxCaptureMidiBound = true;
        b.addEventListener('click', () => { captureMidi({ autoCreateMidiTrack: true }); });
      }
    });
    syncButtons();
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('keydown', handleKeyDown, true);
    document.addEventListener('keyup', handleKeyUp, true);
    if (typeof window !== 'undefined') window.addEventListener('blur', () => releaseAll());
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
    else mount();
  }

  HX.midiKbd = {
    KEY_TO_SEMITONE,
    WINDOW_MS,
    MIN_OCTAVE,
    MAX_OCTAVE,
    DEFAULT_OCTAVE,
    MIN_VEL,
    MAX_VEL,
    DEFAULT_VEL,
    VEL_STEP,
    get enabled() { return enabled; },
    get octave() { return octave; },
    get velocity() { return velocity; },
    basePitch,
    pitchForKey,
    noteName,
    setEnabled,
    toggle,
    setOctave,
    shiftOctave,
    setVelocity,
    shiftVelocity,
    noteOn,
    noteOff,
    releaseAll,
    getBuffer,
    clearBuffer,
    handleKeyDown,
    handleKeyUp,
    mount,
    _setNowFn(fn) { nowFn = typeof fn === 'function' ? fn : () => Date.now(); },
  };

  HX.captureMidi = {
    capture: captureMidi,
    recordNote,
    recordNoteOn,
    recordNoteOff,
    getBuffer,
    clearBuffer,
    WINDOW_MS,
  };
})();
