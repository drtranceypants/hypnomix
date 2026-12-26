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
  /* Hard limits so a note storm or a lost note-off can never grow the capture memory without end */
  const MAX_BUFFER_NOTES = 4096;
  const MAX_HELD_NOTES = 256;
  const HELD_NOTE_MAX_MS = 10 * 60000;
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
  let engineStatus = { capturable: false, noteOns: 0, events: 0, trackId: null, spanSeconds: 0, monitoring: false };
  let statusPollTimer = null;

  function hasEngineTool(name) {
    if (!HX.mcp || !HX.mcp.connected) return false;
    const alt = name.includes('/') ? name.replace(/\//g, '_') : name.replace(/_/, '/');
    if (typeof HX.mcp.has === 'function') return !!(HX.mcp.has(name) || HX.mcp.has(alt));
    return Array.isArray(HX.mcp.tools) && (HX.mcp.tools.includes(name) || HX.mcp.tools.includes(alt));
  }

  function isEmptyUnplayedSet() {
    if (HX.T && HX.T.playing) return false;
    const tracks = allTracks();
    for (let i = 0; i < tracks.length; i++) {
      const tr = tracks[i];
      if (!tr || tr.isMaster || tr.isReturn) continue;
      if (Array.isArray(tr.clips) && tr.clips.length > 0) return false;
    }
    return true;
  }

  /* Estimate BPM from inter-onset intervals of captured note-ons (Ableton Live auto-tempo detection). */
  function detectTempo(events) {
    if (!Array.isArray(events) || events.length < 3) return null;
    const times = events
      .map((e) => (typeof e === 'number' ? e : (e && typeof e.startMs === 'number' ? e.startMs : NaN)))
      .filter((v) => Number.isFinite(v))
      .sort((a, b) => a - b);
    if (times.length < 3) return null;

    /* Collapse simultaneous chord hits within 35 ms into one rhythmic onset */
    const onsets = [times[0]];
    for (let i = 1; i < times.length; i++) {
      if (times[i] - onsets[onsets.length - 1] >= 35) onsets.push(times[i]);
    }
    if (onsets.length < 3) return null;

    const foldIoi = (ms) => {
      let v = ms;
      while (v > 0 && v < 333) v *= 2;
      while (v > 857) v /= 2;
      return v;
    };

    const samples = [];
    for (let i = 1; i < onsets.length; i++) {
      const d1 = onsets[i] - onsets[i - 1];
      if (d1 >= 90 && d1 <= 2500) samples.push({ ioi: foldIoi(d1), w: 1.0 });
      if (i >= 2) {
        const d2 = onsets[i] - onsets[i - 2];
        if (d2 >= 180 && d2 <= 2500) samples.push({ ioi: foldIoi(d2), w: 0.45 });
      }
    }
    if (!samples.length) return null;

    let totalW = 0;
    for (let i = 0; i < samples.length; i++) totalW += samples[i].w;

    let bestScore = -1;
    let bestMean = 500;
    let bestClusterW = 0;
    for (let i = 0; i < samples.length; i++) {
      const center = samples[i].ioi;
      let wSum = 0;
      let valSum = 0;
      for (let j = 0; j < samples.length; j++) {
        if (Math.abs(samples[j].ioi - center) <= center * 0.06) {
          wSum += samples[j].w;
          valSum += samples[j].ioi * samples[j].w;
        }
      }
      const mean = wSum > 0 ? valSum / wSum : center;
      const candBpm = 60000 / mean;
      /* Slight preference for common 80-160 BPM octave on ties */
      const octavePref = (candBpm >= 80 && candBpm <= 160) ? 1.05 : 1.0;
      const score = wSum * octavePref;
      if (score > bestScore) {
        bestScore = score;
        bestMean = mean;
        bestClusterW = wSum;
      }
    }

    const rawBpm = 60000 / bestMean;
    const rounded = Math.abs(rawBpm - Math.round(rawBpm)) <= 0.35
      ? Math.round(rawBpm)
      : Math.round(rawBpm * 10) / 10;
    const confidence = totalW > 0 ? Math.min(1, Math.round((bestClusterW / totalW) * 100) / 100) : 0;
    return {
      bpm: clamp(rounded, 40, 240),
      confidence,
      onsetCount: onsets.length,
    };
  }

  async function applyDetectedTempo(bpm) {
    if (bpm == null || !Number.isFinite(Number(bpm))) return false;   /* never write a NaN tempo to the session */
    const clean = clamp(Math.round(Number(bpm) * 10) / 10, 40, 240);
    const st = getS();
    if (!st || !st.session) return false;
    const prev = st.session.tempo || 120;
    if (HX.tempo && typeof HX.tempo.setBpm === 'function') {
      await HX.tempo.setBpm(clean);
    } else {
      st.session.tempo = clean;
      st.session._userSetTempo = true;
      if (HX.emit) HX.emit('tempo', clean);
      if (HX.mcp && HX.mcp.connected && hasEngineTool('tempo_set_points')) {
        try {
          await HX.mcp.call('tempo_set_points', { points: [{ bar: 1, beat: 1, bpm: clean }], mode: 'replace-all' });
        } catch (_) {}
      }
    }
    if (HX.toast) HX.toast('Session tempo set to ' + clean + ' BPM (was ' + prev + ')', 2200);
    return true;
  }

  async function pollEngineStatus(explicitTrackId) {
    if (!hasEngineTool('midi_capture_status')) {
      engineStatus = { capturable: false, noteOns: 0, events: 0, trackId: null, spanSeconds: 0, monitoring: false };
      return engineStatus;
    }
    const t = selectedMidiTrack(explicitTrackId) || allTracks().find((x) => x && x.kind === 'midi' && x.real && !x.isMaster && !x.isReturn);
    if (!t || !t.real) {
      engineStatus = { capturable: false, noteOns: 0, events: 0, trackId: null, spanSeconds: 0, monitoring: false };
      syncButtons();
      return engineStatus;
    }
    try {
      const r = await HX.mcp.call('midi_capture_status', { track_id: String(t.id) }, { quiet: true });
      engineStatus = {
        capturable: !!(r && (r.capturable || Number(r.noteOns || 0) > 0)),
        noteOns: Number((r && r.noteOns) || 0),
        events: Number((r && r.events) || 0),
        trackId: String((r && r.trackId) || t.id),
        spanSeconds: Number((r && r.spanSeconds) || 0),
        monitoring: !!(r && r.monitoring),
      };
    } catch (_) {
      engineStatus = { capturable: false, noteOns: 0, events: 0, trackId: String(t.id), spanSeconds: 0, monitoring: false };
    }
    syncButtons();
    return engineStatus;
  }

  function pruneBuffer(now) {
    const t = Number.isFinite(now) ? now : nowFn();
    const cutoff = t - WINDOW_MS;
    if (buffer.length) {
      /* Notes are stored in the order they END, so one long note at the head used to shield every
         older note behind it (and a record with a broken end time blocked pruning for good).
         Check each record once instead of only the head. */
      let kept = 0;
      for (let i = 0; i < buffer.length; i++) {
        const rec = buffer[i];
        if (rec && rec.endMs >= cutoff) buffer[kept++] = rec;
      }
      buffer.length = kept;
      if (buffer.length > MAX_BUFFER_NOTES) buffer.splice(0, buffer.length - MAX_BUFFER_NOTES);
    }
    if (extActive.size) {
      /* A hardware note whose note-off never arrived (cable pulled, port closed) must not stay "held" for ever */
      for (const [key, ev] of Array.from(extActive.entries())) {
        if (!ev || !(t - ev.startMs <= HELD_NOTE_MAX_MS)) extActive.delete(key);
      }
    }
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
    try {
      const preview = firePreview(trackId, pitch, velocity);
      if (preview && typeof preview.catch === 'function') preview.catch(() => {});   /* a failed preview is not an unhandled rejection */
    } catch (_) {}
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
    if (!Number.isFinite(Number(next))) return octave;
    octave = clamp(Math.round(Number(next)), MIN_OCTAVE, MAX_OCTAVE);
    syncButtons();
    if (HX.toast) HX.toast('MIDI Keyboard: C' + octave + ' (' + basePitch() + ') · vel ' + velocity, 1400);
    return octave;
  }

  function shiftOctave(delta) {
    return setOctave(octave + delta);
  }

  function setVelocity(next) {
    if (!Number.isFinite(Number(next))) return velocity;
    velocity = clamp(Math.round(Number(next)), MIN_VEL, MAX_VEL);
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
    /* A note still held is reported from no earlier than the start of the capture window: one that
       has been down for minutes would otherwise become the capture's first note and stretch the
       clip to its whole length. */
    const windowStart = t - WINDOW_MS;
    const pushHeld = (ev) => {
      const startMs = Math.max(ev.startMs, windowStart);
      out.push({ pitch: ev.pitch, vel: ev.vel, startMs, endMs: Math.max(t, startMs + 30), trackId: ev.trackId });
    };
    for (const ev of active.values()) pushHeld(ev);
    for (const ev of extActive.values()) pushHeld(ev);
    out.sort((a, b) => a.startMs - b.startMs);
    return out;
  }

  function recordNote(ev) {
    if (!ev || ev.pitch == null || !Number.isFinite(Number(ev.pitch))) return null;
    const now = nowFn();
    const startMs = Number.isFinite(ev.startMs) ? ev.startMs : now;
    const endMs = Math.max(Number.isFinite(ev.endMs) ? ev.endMs : (startMs + 140), startMs + 30);
    const velRaw = ev.vel != null && Number.isFinite(Number(ev.vel)) ? Number(ev.vel) : DEFAULT_VEL;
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
    if (pitch == null || !Number.isFinite(Number(pitch))) return null;
    const p = clamp(Math.round(Number(pitch)), 0, 127);
    const now = (opts && Number.isFinite(opts.now)) ? opts.now : nowFn();
    const key = String((opts && opts.key != null) ? opts.key : ('p:' + p));
    const vRaw = vel != null && Number.isFinite(Number(vel)) ? Number(vel) : DEFAULT_VEL;
    const v = clamp(Math.round(vRaw <= 1 && vRaw > 0 ? vRaw * 127 : vRaw), 1, 127);
    pruneBuffer(now);
    const ev = { pitch: p, vel: v, startMs: now, trackId: (opts && opts.trackId) || previewTrackId() };
    extActive.delete(key);   /* re-inserting keeps the map in oldest-first order */
    extActive.set(key, ev);
    while (extActive.size > MAX_HELD_NOTES) extActive.delete(extActive.keys().next().value);
    syncButtons();
    return ev;
  }

  function recordNoteOff(pitch, opts) {
    const p = pitch != null && Number.isFinite(Number(pitch)) ? clamp(Math.round(Number(pitch)), 0, 127) : null;
    const key = String((opts && opts.key != null) ? opts.key : (p != null ? ('p:' + p) : ''));
    const ev = extActive.get(key);
    if (!ev) return null;
    extActive.delete(key);
    const now = (opts && Number.isFinite(opts.now)) ? opts.now : nowFn();
    return recordNote({
      pitch: ev.pitch,
      vel: ev.vel,
      startMs: ev.startMs,
      endMs: Math.max(now, ev.startMs + 30),
      trackId: ev.trackId,
    });
  }

  function clearBuffer(opts) {
    buffer.length = 0;
    active.clear();
    extActive.clear();
    engineStatus = { capturable: false, noteOns: 0, events: 0, trackId: null, spanSeconds: 0, monitoring: false };
    const t = selectedMidiTrack(opts && opts.trackId);
    if (t && t.real && hasEngineTool('midi_capture_clear')) {
      HX.mcp.call('midi_capture_clear', { track_id: String(t.id) }, { quiet: true }).catch(() => {});
    }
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

  /* ── Capture MIDI: convert rolling buffer + engine hardware capture ring -> new MIDI clip at playhead ── */
  /* One capture at a time: a double click (or the button plus a Push/shortcut press) used to run two
     captures over the same notes and leave two clips. A second call now gets the first one's result. */
  let captureInFlight = null;
  function captureMidi(opts) {
    if (captureInFlight) return captureInFlight;
    const run = runCaptureMidi(opts);
    captureInFlight = run;
    const done = () => { if (captureInFlight === run) captureInFlight = null; };
    run.then(done, done);
    return run;
  }

  /* quarter-note beats in one bar of the session's time signature (4 in 4/4, 3 in 6/8, 3.5 in 7/8) */
  function beatsPerBar() {
    const st = getS();
    const sess = (st && st.session) || {};
    const sig = sess.meter || sess.sig || sess.timeSig;
    const num = Array.isArray(sig) ? Number(sig[0]) : NaN;
    const den = Array.isArray(sig) ? Number(sig[1]) : NaN;
    const bpb = (num * 4) / den;
    return Number.isFinite(bpb) && bpb > 0 ? bpb : 4;
  }

  async function runCaptureMidi(opts) {
    const now = (opts && Number.isFinite(opts.now)) ? opts.now : nowFn();
    const autoCreate = !!(opts && opts.autoCreateMidiTrack);
    let t = selectedMidiTrack(opts && opts.trackId);
    const events = getBuffer(now);

    /* Query engine hardware MIDI capture ring when connected and supported */
    let engStatus = null;
    const canEngineCapture = !!(HX.mcp && HX.mcp.connected && hasEngineTool('midi_capture'));
    if (canEngineCapture && (!t || !t.real) && autoCreate) {
      const realMidi = allTracks().find((x) => x && x.kind === 'midi' && x.real && !x.isMaster && !x.isReturn);
      if (realMidi) t = realMidi;
    }
    if (canEngineCapture && t && t.real && hasEngineTool('midi_capture_status')) {
      engStatus = await pollEngineStatus(t.id);
    }
    const engineHasNotes = !!(engStatus && engStatus.capturable && engStatus.noteOns > 0);

    if (!t && autoCreate) {
      if (!events.length && !engineHasNotes) {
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

    /* Hardware-only capture directly from engine lock-free MIDI capture ring */
    let engineCaptured = null;
    if (canEngineCapture && t.real && (engineHasNotes || (!events.length && !hasEngineTool('midi_capture_status')))) {
      try {
        const capArgs = {
          track_id: String(t.id),
          at: (opts && opts.at) || 'playhead',
          trim_silence: opts && opts.trimSilence === false ? false : true,
        };
        engineCaptured = await HX.mcp.call('midi_capture', capArgs);
        engineStatus = { capturable: false, noteOns: 0, events: 0, trackId: String(t.id), spanSeconds: 0, monitoring: engineStatus.monitoring };
        syncButtons();
        if (HX.refreshRegions) {
          await HX.refreshRegions(t.id).catch(() => {});
        } else if (HX.afterEngineOps) {
          await HX.afterEngineOps([{ trackId: t.id, param: 'midiClipCapture' }]).catch(() => {});
        }
        if (engineCaptured && engineCaptured.regionId) {
          const st = getS();
          if (st && st.ui) st.ui.clipId = String(engineCaptured.regionId);
          if (HX.commitUndoable && !events.length) {
            const capNoteCount = Number(engineCaptured.noteOns || engineCaptured.events || 0);
            await HX.commitUndoable(
              'Capture MIDI (' + capNoteCount + (capNoteCount === 1 ? ' note)' : ' notes)'),
              async () => { await HX.mcp.call('session_redo', { count: 1 }); if (HX.refreshRegions) await HX.refreshRegions(t.id).catch(() => {}); },
              async () => { await HX.mcp.call('session_undo', { count: 1 }); if (HX.refreshRegions) await HX.refreshRegions(t.id).catch(() => {}); },
              { alreadyApplied: true }
            );
          }
          if (HX.emit) { HX.emit('session'); HX.emit('select'); }
        }
      } catch (e) {
        if (!events.length) {
          if (HX.toast) HX.toast('No recent MIDI notes to capture', 2200);
          return null;
        }
      }
    }

    if (!events.length) {
      if (engineCaptured) {
        const nCount = Number(engineCaptured.noteOns || engineCaptured.events || 0);
        if (HX.toast) HX.toast('Captured ' + nCount + (nCount === 1 ? ' hardware MIDI note' : ' hardware MIDI notes') + ' to ' + (t.name || t.id), 2400);
        return engineCaptured;
      }
      if (HX.toast) HX.toast('No recent MIDI notes to capture', 2200);
      return null;
    }

    const st = getS();
    const tr = HX.T;
    let tempo = Number((opts && opts.tempo) || (st && st.session && st.session.tempo) || 120);
    if (!Number.isFinite(tempo) || tempo <= 0) tempo = 120;   /* a broken tempo would turn every note time into NaN */
    const emptyUnplayed = isEmptyUnplayedSet();
    const detectedTempo = (emptyUnplayed && !(opts && opts.autoTempo === false)) ? detectTempo(events) : null;
    const tempoDiffers = !!(detectedTempo && detectedTempo.onsetCount >= 4 && detectedTempo.confidence >= 0.5 && Math.abs(detectedTempo.bpm - tempo) >= 2);
    let appliedAutoTempo = false;
    if (tempoDiffers && ((opts && opts.applyAutoTempo === true) || HX.captureMidi.autoApplyTempo === true)) {
      await applyDetectedTempo(detectedTempo.bpm);
      tempo = detectedTempo.bpm;
      appliedAutoTempo = true;
    }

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

    let playhead = (opts && typeof opts.playhead === 'number')
      ? opts.playhead
      : (HX.pos ? HX.pos() : ((tr && (tr.playing ? tr.anchorBeat : tr.stopBeat)) || 0));
    if (!Number.isFinite(playhead)) playhead = 0;
    /* what was played is time; a clip's notes are beats of the music, which a tempo map makes shorter and longer */
    if (HX.grid && HX.grid.map && HX.viewToNote) {
      const at = Math.max(0, playhead);
      for (const n of notes) {
        const from = HX.viewToNote(at, n.t);
        n.len = round4(HX.viewToNote(at, n.t + n.len) - from); n.t = round4(from);
      }
    }
    /* whole bars of the session's own time signature (was always 4 beats, wrong in 3/4, 6/8, 7/8 ...) */
    const bpb = beatsPerBar();
    const at0 = round4(Math.max(0, playhead)), musicLen = HX.noteLen ? HX.noteLen(at0, maxEndBeat) : maxEndBeat;
    const barsLen = Math.max(bpb, Math.ceil(musicLen / bpb - 1e-9) * bpb);
    const clipLen = round4(HX.viewLen ? HX.viewLen(at0, barsLen) : barsLen);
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
    if (detectedTempo) clip.detectedTempo = detectedTempo;
    if (engineCaptured) clip.engineCapture = engineCaptured;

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

    if (HX.toast) {
      if (appliedAutoTempo) {
        HX.toast('Captured ' + notes.length + (notes.length === 1 ? ' note' : ' notes') + ' · Tempo set to ' + tempo + ' BPM', 2800);
      } else if (tempoDiffers) {
        HX.toast('Captured ' + notes.length + (notes.length === 1 ? ' note' : ' notes') + ' · Detected ~' + Math.round(detectedTempo.bpm) + ' BPM', 4200, {
          action: { label: 'Apply ' + Math.round(detectedTempo.bpm) + ' BPM', onClick: () => applyDetectedTempo(detectedTempo.bpm) },
        });
      } else {
        HX.toast('Captured ' + notes.length + (notes.length === 1 ? ' note' : ' notes') + ' to ' + (t.name || t.id), 2200);
      }
    }
    return clip;
  }

  /* ── Keyboard listeners (capture phase so active QWERTY piano preempts single-key DAW shortcuts) ── */
  function handleKeyDown(e) {
    if (!enabled) return false;
    if (e.metaKey || e.ctrlKey || e.altKey) {
      /* macOS never sends the key-up of a letter that is let go while Cmd is down, and Option
         changes which character the key-up names: let held notes go as soon as a modifier joins in */
      if (active.size) releaseAll();
      return false;
    }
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
    const hasNotes = buffer.length > 0 || active.size > 0 || extActive.size > 0 || !!(engineStatus && engineStatus.capturable);
    if (btnCap) btnCap.classList.toggle('has-notes', hasNotes);
    if (btnCapTop && btnCapTop !== btnCap) btnCapTop.classList.toggle('has-notes', hasNotes);
  }

  let statusPollBusy = false;
  function startStatusPolling() {
    if (statusPollTimer || typeof setInterval !== 'function') return;
    statusPollTimer = setInterval(() => {
      /* nothing to show while the window is hidden, and never stack a new poll on one still waiting */
      if (typeof document !== 'undefined' && document && document.hidden) return;
      if (buffer.length || extActive.size) {
        /* notes older than the capture window no longer keep the Capture button lit */
        const before = buffer.length + extActive.size;
        pruneBuffer(nowFn());
        if (buffer.length + extActive.size !== before) syncButtons();
      }
      if (statusPollBusy || !hasEngineTool('midi_capture_status')) return;
      statusPollBusy = true;
      const done = () => { statusPollBusy = false; };
      pollEngineStatus().then(done, done);
    }, 1500);
    if (statusPollTimer && typeof statusPollTimer.unref === 'function') statusPollTimer.unref();
  }

  function stopStatusPolling() {
    if (statusPollTimer) { clearInterval(statusPollTimer); statusPollTimer = null; }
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
    startStatusPolling();
    syncButtons();
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('keydown', handleKeyDown, true);
    document.addEventListener('keyup', handleKeyUp, true);
    if (typeof window !== 'undefined') window.addEventListener('blur', () => releaseAll());
    /* a key let go while the tab is hidden or the page is leaving never reports its key-up either */
    document.addEventListener('visibilitychange', () => { if (document.hidden) releaseAll(); });
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('pagehide', () => releaseAll());
    }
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
    pollEngineStatus,
    getEngineStatus: () => Object.assign({}, engineStatus),
    startStatusPolling,
    stopStatusPolling,
    detectTempo,
    applyDetectedTempo,
    autoApplyTempo: false,
    WINDOW_MS,
  };
})();
