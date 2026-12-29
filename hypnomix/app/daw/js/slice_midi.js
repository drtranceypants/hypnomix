/* HypnoDAW · Slice to MIDI Track & Convert Audio to MIDI (Drums / Melody / Harmony).
   Ableton Live 12–style audio-to-MIDI workflows. Creates a new MIDI track + MIDI clip
   via HX.commit in a single reversible undo step, working in both Demo mode and live
   via POST /api/daw/audio-to-midi. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const S = HX.S;
  const h = HX.h;

  const BASE_SLICE_NOTE = 36; // C1
  const MAX_SLICES = 16;      // the playable pads: C1 (36) .. D#2 (51)
  const MOST_SLICES = 64;     // what Simpler, the Sampler and a pad controller hold: a few bars of drums, hit by hit
  const PAD_FLAVORS = [
    { id: 'op1-varispeed',   name: 'Varispeed Chops',      short: 'Varispeed',     accent: '#e0895d' },
    { id: 'messina-harmony', name: 'Choir Harmony Pads',   short: 'Choir Pads',    accent: '#5cc8d8' },
    { id: 'cavern-delay',    name: 'Cavern Delay Pads',    short: 'Cavern Delay',  accent: '#b69bf5' },
    { id: 'broken-tape',     name: 'Broken Tape Pads',     short: 'Broken Tape',   accent: '#e87898' },
    { id: 'micro-stutter',   name: 'Micro-Stutter Pads',   short: 'Micro-Stutter', accent: '#f0c365' },
    { id: 'clean-chops',     name: 'Pure 1-Beat Chops',    short: 'Clean Chops',   accent: '#8ad27a' },
  ];
  let seq = 0;

  // A real number from an engine/server value, or `def` when it is missing,
  // empty or not finite (so MIDI note 0 stays note 0 instead of becoming 60).
  function finiteOr(v, def) {
    if (v == null || v === '') return def;
    const n = Number(v);
    return Number.isFinite(n) ? n : def;
  }

  /* The hits come in beats of one tempo, counted from the start of the clip, which is time; a clip's notes are beats
     of the music. In a song with a tempo map these differ, and a slice has to play where its hit was. */
  function toClipNotes(events, clipStart) {
    const at = Number(clipStart) || 0, mapped = !!(HX.grid && HX.grid.map && HX.viewToNote);
    const music = (b) => (mapped ? Math.round(HX.viewToNote(at, b) * 1e6) / 1e6 : b);
    return (Array.isArray(events) ? events : []).filter((ev) => ev && typeof ev === 'object').map((ev, i) => ({
      noteId: 'sm-' + (++seq) + '-' + i,
      t: Math.max(0, music(finiteOr(ev.startBeats, 0))),
      len: Math.max(0.0625, music(finiteOr(ev.startBeats, 0) + (finiteOr(ev.lengthBeats, 0.25) || 0.25)) - music(finiteOr(ev.startBeats, 0))),
      pitch: Math.max(0, Math.min(127, Math.round(finiteOr(ev.note, 60)))),
      vel: Math.max(1, Math.min(127, Math.round(finiteOr(ev.velocity, 100) || 100))),
      channel: 1,
    }));
  }

  // One conversion per clip and action at a time: a second click while a slow
  // conversion is still running returns the same result instead of adding a
  // second track.
  const pendingJobs = new Map();
  function singleFlight(key, run) {
    if (!key) return run();
    const running = pendingJobs.get(key);
    if (running) return running;
    const job = Promise.resolve().then(run);
    pendingJobs.set(key, job);
    const done = () => { if (pendingJobs.get(key) === job) pendingJobs.delete(key); };
    job.then(done, done);
    return job;
  }

  /* Example notes for the page outside the app only. In the app a clip's notes come from its own recording, or there are none. */
  const inApp = () => !!(HX.api && HX.api.inApp && typeof HX.api.post === 'function');
  /* the file with exactly what this clip plays (stem_separate.js); its page note where that module is not loaded */
  async function clipAudio(clip) {
    if (HX.stemSeparate && typeof HX.stemSeparate.clipFile === 'function') return HX.stemSeparate.clipFile(clip);
    return { path: String((clip && (clip.path || clip.sourcePath || clip.source)) || ''), whole: true, separated: '' };
  }
  const noFileText = () => (HX.stemSeparate && HX.stemSeparate.NO_CLIP_FILE) || 'The audio file of this clip was not found.';
  const plain = (e) => {
    const m = String((e && e.message) || e || '').trim();
    return (HX.cleanEngineError ? HX.cleanEngineError(m) : m) || 'the clip could not be read';
  };

  function demoSliceNotes(clip, mode) {
    const len = Math.max(0.5, Number(clip && clip.len) || 4);
    const step = mode === 'bars' ? 4 : mode === 'beats' ? 1 : Math.max(0.25, len / Math.min(MAX_SLICES, Math.max(4, Math.round(len * 2))));
    const count = Math.min(MAX_SLICES, Math.max(1, Math.floor(len / step)));
    const out = [];
    for (let i = 0; i < count; i++) {
      out.push({
        note: BASE_SLICE_NOTE + i,
        startBeats: Number((i * step).toFixed(4)),
        lengthBeats: Number(Math.min(step, len - i * step).toFixed(4)),
        velocity: 100,
      });
    }
    return out;
  }

  function demoConvertNotes(clip, mode) {
    const len = Math.max(0.5, Number(clip && clip.len) || 4);
    const out = [];
    if (mode === 'drums') {
      const steps = Math.max(1, Math.min(32, Math.floor(len * 2)));
      for (let i = 0; i < steps; i++) {
        const t = i * 0.5;
        const note = i % 4 === 0 ? 36 : i % 4 === 2 ? 38 : 42;
        out.push({ note, startBeats: t, lengthBeats: 0.25, velocity: note === 42 ? 84 : 112 });
      }
      return out;
    }
    if (mode === 'melody') {
      const scale = [60, 62, 64, 67, 69, 72, 69, 67];
      const steps = Math.max(1, Math.min(16, Math.floor(len)));
      for (let i = 0; i < steps; i++) {
        out.push({ note: scale[i % scale.length], startBeats: i, lengthBeats: 0.75, velocity: 98 });
      }
      return out;
    }
    // harmony: triad per bar (or half-bar for short clips)
    const chords = [[60, 64, 67], [65, 69, 72], [67, 71, 74], [60, 64, 67]];
    const step = len >= 4 ? 4 : Math.max(1, len / 2);
    const bars = Math.max(1, Math.min(8, Math.ceil(len / step)));
    for (let b = 0; b < bars; b++) {
      const ch = chords[b % chords.length];
      const dur = Math.min(step, len - b * step);
      ch.forEach((p) => out.push({ note: p, startBeats: b * step, lengthBeats: dur, velocity: 92 }));
    }
    return out;
  }

  function resolveSessionDir() {
    const sess = (S && S.session) || {};
    const direct = sess.dir || sess.folder || sess.sessionDir || sess.session_dir;
    if (typeof direct === 'string' && direct.trim()) {
      return direct.trim().replace(/[\\/]+$/, '');
    }
    const raw = String(
      sess.path || sess.sessionPath || HX.engineSessionPath || (HX.engineState && HX.engineState.session) || ''
    ).trim();
    if (!raw) return '';
    const stripped = raw.replace(/[\\/]+$/, '');
    if (/[\\/][^\\/]+\.[A-Za-z]{3,8}$/.test(stripped)) {
      return stripped.replace(/[\\/][^\\/]+$/, '');
    }
    return stripped;
  }

  function hasTool(name) {
    if (!HX.mcp) return false;
    if (typeof HX.mcp.has === 'function') return HX.mcp.has(name);
    if (Array.isArray(HX.mcp.tools) && HX.mcp.tools.length) return HX.mcp.tools.includes(name);
    return true;
  }

  function beatsToSamples(beats) {
    if (typeof HX.beatsToSamples === 'function') return HX.beatsToSamples(beats);
    const sess = (S && S.session) || {};
    const sr = Number(sess.sampleRate) || 48000;
    const bpm = Number(sess.tempo || sess.bpm) || 120;
    return Math.max(0, Math.round((Number(beats) || 0) * ((sr * 60) / bpm)));
  }

  function beatsToBbt(beats) {
    const sig = (S && S.session && (S.session.sig || S.session.meter)) || [4, 4];
    const num = Number(sig[0]) || 4;
    const den = Number(sig[1]) || 4;
    const qPerUnit = 4 / den;
    const qPerBar = num * qPerUnit;
    const b = Math.max(0, Number(beats) || 0);
    const barIdx = Math.floor(b / qPerBar + 1e-9);
    const rem = Math.max(0, b - barIdx * qPerBar);
    return { bar: barIdx + 1, beat: 1 + rem / qPerUnit };
  }

  function buildMidiImportJson(notes, isDrum) {
    if (HX.pianoRoll && typeof HX.pianoRoll.notesToImportJson === 'function') {
      const built = HX.pianoRoll.notesToImportJson(notes || []);
      if (built && Array.isArray(built.midi_events)) return built;
    }
    const sig = (S && S.session && (S.session.sig || S.session.meter)) || [4, 4];
    const num = Number(sig[0]) || 4;
    const den = Number(sig[1]) || 4;
    const qPerUnit = 4 / den;
    const qPerBar = num * qPerUnit;
    const events = (notes || []).map((n) => {
      const start = Math.max(0, Number(n.t) || 0);
      let bar = Math.floor(start / qPerBar + 1e-9);
      const rem = Math.max(0, start - bar * qPerBar);
      bar += 1;
      return {
        bar,
        b: 1 + rem / qPerUnit,
        n: Math.max(0, Math.min(127, Math.round(n.pitch != null ? n.pitch : 60))),
        v: Math.max(1, Math.min(127, Math.round(n.vel != null ? n.vel : 100))),
        l: Math.max(1 / 64, Number(n.len) || 0.25),
        channel: typeof n.channel === 'number' ? Math.max(1, Math.min(16, Math.round(n.channel))) : 1,
      };
    }).sort((a, b) => a.bar - b.bar || a.b - b.b);
    const payload = {
      ticks_per_quarter: 960,
      time_signature: num + '/' + den,
      channel_base: 'one',
      midi_events: events,
    };
    if (isDrum) payload.is_drum_mode = true;
    return payload;
  }

  async function requestEvents(action, mode, clip, opts) {
    const apiAction = action === 'slice_drum_rack' ? 'slice' : action;
    const bpm = (S && S.session && Number(S.session.tempo || S.session.bpm)) || 120;
    const sessionDir = resolveSessionDir();
    if (inApp()) {
      const audio = await clipAudio(clip);
      if (!audio.path) throw new Error(noFileText());
      const payload = {
        action: apiAction,
        mode,
        bpm,
        max_slices: MOST_SLICES,
        path: audio.path,
      };
      if (opts && opts.backend) payload.backend = String(opts.backend);
      if (sessionDir) payload.session_dir = sessionDir;
      const res = await HX.api.post('/api/daw/audio-to-midi', payload);
      if (res && res.error) throw new Error(String(res.error));
      const notes = res && Array.isArray(res.notes) ? res.notes : [];
      const tracks = res && Array.isArray(res.tracks) ? res.tracks : [];
      const engine = (res && typeof res.engine === 'string' && res.engine) ? res.engine : 'builtin';
      return { notes, tracks, engine, path: audio.path };
    }
    const notes = apiAction === 'slice' ? demoSliceNotes(clip, mode) : demoConvertNotes(clip, mode);
    return { notes, tracks: [], engine: 'demo', path: String((clip && (clip.path || clip.sourcePath || clip.source)) || '') };
  }

  function demoMultiTrackResult(clip) {
    const len = Math.max(0.5, Number(clip && clip.len) || 4);
    const piano = demoConvertNotes(clip, 'harmony').map((n) => Object.assign({}, n, { instrument: 'Acoustic Piano', is_drum: false }));
    const bassSteps = Math.max(1, Math.min(8, Math.floor(len)));
    const bassScale = [36, 41, 43, 36];
    const bass = [];
    for (let i = 0; i < bassSteps; i++) {
      bass.push({ note: bassScale[i % bassScale.length], startBeats: i, lengthBeats: 0.9, velocity: 96, instrument: 'Electric Bass', is_drum: false });
    }
    const drums = demoConvertNotes(clip, 'drums').map((n) => Object.assign({}, n, { instrument: 'Drums', is_drum: true }));
    return {
      notes: piano.concat(bass, drums),
      tracks: [
        { name: 'Acoustic Piano', program: 0, is_drum: false, notes: piano.length },
        { name: 'Electric Bass', program: 33, is_drum: false, notes: bass.length },
        { name: 'Drums', program: 0, is_drum: true, notes: drums.length },
      ],
      engine: 'demo',
      path: String((clip && (clip.path || clip.sourcePath || clip.source)) || ''),
    };
  }

  /* Human-readable instrument summary when Dettato detects multiple instruments (e.g. "Acoustic Grand Piano, Drums"). */
  function formatTrackBreakdown(tracks, maxShown) {
    const list = Array.isArray(tracks) ? tracks : [];
    const cap = Number.isFinite(Number(maxShown)) && Number(maxShown) > 0 ? Math.floor(Number(maxShown)) : 4;
    const names = [];
    const seen = new Set();
    for (let i = 0; i < list.length; i++) {
      const t = list[i];
      const raw = typeof t === 'string'
        ? t
        : (t && typeof t === 'object' ? (t.name || t.track_name || t.instrument || (t.is_drum ? 'Drums' : '')) : '');
      const clean = String(raw || '').trim();
      if (!clean) continue;
      const key = clean.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      names.push(clean);
    }
    if (names.length < 2) return '';
    if (names.length <= cap) return names.join(', ');
    return names.slice(0, cap).join(', ') + ' +' + (names.length - cap) + ' more';
  }

  const MULTI_TRACK_COLORS = ['#a78bfa', '#60a5fa', '#34d399', '#f59e0b', '#f472b6', '#2dd4bf'];

  function extractInstrumentGroups(notes, tracksMeta, fallbackLabel) {
    const metaByName = new Map();
    (Array.isArray(tracksMeta) ? tracksMeta : []).forEach((t) => {
      if (!t || typeof t !== 'object') return;
      const nm = String(t.name || t.track_name || (t.is_drum ? 'Drums' : '')).trim();
      if (nm) metaByName.set(nm.toLowerCase(), t);
    });
    const groups = new Map();
    const order = [];
    (Array.isArray(notes) ? notes : []).forEach((ev) => {
      if (!ev || typeof ev !== 'object') return;
      const rawName = String(ev.instrument || ev.track_name || '').trim();
      const meta = rawName ? metaByName.get(rawName.toLowerCase()) : null;
      const isDrum = Boolean(ev.is_drum || (meta && meta.is_drum) || /^drums?$/i.test(rawName));
      const name = rawName || (isDrum ? 'Drums' : (fallbackLabel || 'Harmony'));
      const key = (isDrum ? 'drum:' : 'inst:') + name.toLowerCase();
      if (!groups.has(key)) {
        const entry = {
          name,
          isDrum,
          program: meta && Number.isFinite(Number(meta.program)) ? Number(meta.program) : 0,
          notes: [],
        };
        groups.set(key, entry);
        order.push(entry);
      }
      groups.get(key).notes.push(ev);
    });
    return order;
  }

  function hasSimultaneousNotes(events) {
    if (!Array.isArray(events) || events.length < 2) return false;
    const sorted = events.slice().sort((a, b) => (Number(a.startBeats) || 0) - (Number(b.startBeats) || 0));
    for (let i = 1; i < sorted.length; i++) {
      if (Math.abs((Number(sorted[i].startBeats) || 0) - (Number(sorted[i - 1].startBeats) || 0)) < 0.05) return true;
    }
    return false;
  }

  const SIMPLER_UID = 'urn:hypnomix:simpler';
  const SIMPLER_SAMPLE_URI = 'urn:hypnomix:simpler:sample';
  const SIMPLER_SLICES_URI = 'urn:hypnomix:simpler:slices';
  const SAMPLER_UID = 'urn:hypnomix:sampler';
  const SAMPLER_SAMPLE_URI = 'urn:hypnomix:sampler:sample';
  const SAMPLER_ZONES_URI = 'urn:hypnomix:sampler:zones';

  function computeSliceFractions(events, clipLen) {
    const total = Math.max(0.125, Number(clipLen) || 4);
    const fracs = [];
    const seen = new Set();
    (events || []).forEach((ev) => {
      const sb = Math.max(0, Number(ev && ev.startBeats) || 0);
      const f = Math.max(0, Math.min(0.999, Math.round((sb / total) * 1e6) / 1e6));
      const k = f.toFixed(6);
      if (!seen.has(k) && fracs.length < 64) {
        seen.add(k);
        fracs.push(f);
      }
    });
    fracs.sort((a, b) => a - b);
    if (!fracs.length) fracs.push(0);
    return fracs;
  }

  function serializeSliceZones(zones) {
    if (HX.samplerUI && typeof HX.samplerUI.serializeZones === 'function') {
      return HX.samplerUI.serializeZones(zones);
    }
    return (zones || []).slice(0, 64).map((z) => [
      String(z.path || '').replace(/[\r\n|]/g, ''),
      z.loKey, z.hiKey, z.rootKey,
      0, 127, 0, 0,
      z.gainDb || 0, z.pan || 0, z.tuneCents || 0,
      z.start, z.end, 0,
    ].join('|')).join('\n');
  }

  function buildSimplerSliceDevice(clipPath, sliceCount, sliceFractions, baseNote) {
    const count = Math.max(2, Math.min(64, Math.round(sliceCount || sliceFractions.length || 8)));
    const bn = Math.max(0, Math.min(127, Math.round(baseNote != null ? baseNote : BASE_SLICE_NOTE)));
    return {
      name: 'HypnoMix Simpler',
      uid: SIMPLER_UID,
      pluginId: 'lv2:' + SIMPLER_UID,
      kind: 'instrument',
      isInstrument: true,
      on: true,
      real: false,
      index: 0,
      samplePath: clipPath || '',
      slices: sliceFractions.slice(),
      params: [
        { n: 'Mode', symbol: 'mode', v: 2, min: 0, max: 2, realIndex: 13 },
        { n: 'Start', symbol: 'start', v: 0, min: 0, max: 1, realIndex: 0 },
        { n: 'End', symbol: 'end', v: 1, min: 0, max: 1, realIndex: 1 },
        { n: 'Loop', symbol: 'loop', v: 0, min: 0, max: 1, realIndex: 2 },
        { n: 'Slice Count', symbol: 'slice_count', v: count, min: 2, max: 64, realIndex: 14 },
        { n: 'Slice Base Note', symbol: 'slice_base', v: bn, min: 0, max: 127, realIndex: 15 },
      ],
    };
  }

  function buildSamplerDrumRackDevice(clipPath, sliceFractions, baseNote) {
    const bn = Math.max(0, Math.min(127, Math.round(baseNote != null ? baseNote : BASE_SLICE_NOTE)));
    const zones = sliceFractions.slice(0, 64).map((startFrac, idx) => {
      const nextFrac = idx + 1 < sliceFractions.length ? sliceFractions[idx + 1] : 1;
      const endFrac = Math.max(Math.min(1, startFrac + 1e-5), Math.min(1, nextFrac));
      const note = Math.min(127, bn + idx);
      return {
        path: clipPath || '',
        loKey: note,
        hiKey: note,
        rootKey: note,
        loVel: 0,
        hiVel: 127,
        rrGroup: 0,
        rrIdx: 0,
        gainDb: 0,
        pan: 0,
        tuneCents: 0,
        start: Math.round(startFrac * 1e6) / 1e6,
        end: Math.round(endFrac * 1e6) / 1e6,
        loop: 0,
      };
    });
    return {
      name: 'HypnoMix Sampler',
      uid: SAMPLER_UID,
      pluginId: 'lv2:' + SAMPLER_UID,
      kind: 'drum_rack',
      isInstrument: true,
      on: true,
      real: false,
      index: 0,
      samplePath: clipPath || '',
      zones,
      params: [
        { n: 'Start', symbol: 'start', v: 0, min: 0, max: 1 },
        { n: 'End', symbol: 'end', v: 1, min: 0, max: 1 },
        { n: 'Loop', symbol: 'loop', v: 0, min: 0, max: 1 },
      ],
    };
  }

  function buildMidiTrackSpec(srcTrack, clip, labelSuffix, events, opts) {
    const id = 'slice-midi-track-' + (++seq);
    const clipId = 'slice-midi-clip-' + seq;
    const start = Number(clip && clip.start) || 0;
    let notes = toClipNotes(events, start);
    /* a slice already is as loud as it was played: at full velocity the notes play back the recording itself */
    if (/^slice/.test((opts && opts.action) || '')) notes = notes.map((n) => Object.assign(n, { vel: 127 }));
    const len = Math.max(0.5, Number(clip && clip.len) || 4);
    const baseName = (clip && clip.name) || (srcTrack && srcTrack.name) || 'Audio';
    const action = (opts && opts.action) || '';
    const clipPath = String((opts && opts.path != null ? opts.path : (clip && (clip.path || clip.sourcePath || clip.source))) || '');
    const sliceFractions = computeSliceFractions(events, len);
    const devices = [];
    let slicePlan = null;
    let role = null;
    let drumRack = null;

    if (action === 'slice_drum_rack') {
      const samplerDev = buildSamplerDrumRackDevice(clipPath, sliceFractions, BASE_SLICE_NOTE);
      devices.push(samplerDev);
      role = 'drums';
      drumRack = {
        pads: samplerDev.zones.slice(0, 16).map((z, i) => ({
          note: z.rootKey,
          pitch: z.rootKey,
          name: 'Slice ' + (i + 1),
          path: clipPath,
        })),
      };
      slicePlan = {
        instrument: 'sampler',
        clipPath,
        baseNote: BASE_SLICE_NOTE,
        sliceCount: samplerDev.zones.length,
        sliceFractions,
        zones: samplerDev.zones,
      };
    } else if (action === 'slice') {
      const sliceCount = Math.max(2, Math.min(64, sliceFractions.length || notes.length || 8));
      const simplerDev = buildSimplerSliceDevice(clipPath, sliceCount, sliceFractions, BASE_SLICE_NOTE);
      devices.push(simplerDev);
      slicePlan = {
        instrument: 'simpler',
        clipPath,
        baseNote: BASE_SLICE_NOTE,
        sliceCount,
        sliceFractions,
      };
    }

    /* a converted part needs something to play it, or its track is silent */
    let soundPlan = null;
    if (action === 'convert') {
      const drums = (opts && opts.mode) === 'drums';
      soundPlan = drums ? { kit: DRUM_KITS } : { synth: opts.mode === 'harmony' ? 'comping' : partOf(srcTrack, notes) };
      if (drums) role = 'drums';
      devices.push({ name: drums ? 'Drum kit' : 'HypnoMix Synth', kind: 'instrument', isInstrument: true, on: true, real: false, index: 0, params: [] });
    }

    const midiClip = {
      id: clipId,
      name: baseName + ' (' + labelSuffix + ')',
      kind: 'midi',
      start,
      len,
      fadeIn: 0,
      fadeOut: 0,
      gainDb: 0,
      muted: false,
      real: false,
      notes,
      notesLoaded: true,
      sourceTrackId: srcTrack ? srcTrack.id : null,
      sourceClipId: clip ? clip.id : null,
      sourceClipName: baseName,
    };
    const track = {
      id,
      name: baseName + ' · ' + labelSuffix,
      color: '#a78bfa',
      kind: 'midi',
      isBus: false,
      real: false,
      clips: [midiClip],
      devices,
      sends: [],
      faderDb: 0,
      pan: 0,
      mute: false,
      solo: false,
      arm: false,
      height: 64,
      meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false },
    };
    if (role) track.role = role;
    if (drumRack) track.drumRack = drumRack;
    if (slicePlan) track.slicePlan = slicePlan;
    if (soundPlan) track.soundPlan = soundPlan;
    return track;
  }

  const SYNTH_ID = 'lv2:urn:hypnomix:synth';
  const DRUM_KITS = ['gen:drums:played-studio', 'gen:kit:clean'];
  /* a line that lies low, or comes from a bass track, gets a bass sound */
  function partOf(srcTrack, notes) {
    const mid = (notes || []).map((n) => Number(n.pitch)).filter(Number.isFinite).sort((a, b) => a - b)[Math.floor((notes || []).length / 2)];
    return /bass/i.test(String((srcTrack && (srcTrack.role || srcTrack.name)) || '')) || mid < 45 ? 'bass' : 'lead';
  }

  /* Makes the engine track of a converted part with its instrument on it: a drum kit for drums, the app's own synth with a
     fitting sound for a melody or chords. Resolves the engine's answer, or null when that instrument is not to be had. */
  async function makeSoundingTrack(v, engine) {
    const E = engine || HX.mcp;
    const plan = v && v.soundPlan;
    if (!plan || !hasTool('track_add_midi')) return null;
    let kit = null;
    for (const id of (plan.kit || [])) {
      try { kit = kit || await HX.api.post('/api/daw/sounds/kit', { id }); } catch (_) { /* the next kit */ }
    }
    const kitPlayer = kit && kit.path && (typeof kit.instrument === 'object' && kit.instrument ? (kit.instrument.uri || kit.instrument.pluginId || kit.instrument.name) : kit.instrument);
    if (plan.kit && !kitPlayer) { if (HX.log) HX.log('err', 'audio_to_midi · no drum kit for the new track'); return null; }
    try {
      const r = await E.call('track_add_midi', { name: v.name, instrument: String(kitPlayer || SYNTH_ID) });
      const id = r && (r.trackId || r.track_id || r.id);
      if (!id) return null;
      const dev = v.devices && v.devices[0];
      if (kitPlayer) {
        const inst = r.instrument || {};
        await E.call('sf2_load', { track_id: String(id), processor_id: String(r.processorId || r.processor_id || inst.processorId || inst.processor_id || ''), path: String(kit.path) });
        if (dev) dev.name = String(kit.name || dev.name);
      } else if (HX.synthSound) {
        await HX.synthSound(E, String(id), 0, plan.synth, S && S.session && S.session.tempo);
      }
      if (dev) dev.real = true;
      return Object.assign({}, r, { id: String(id) });
    } catch (e) {
      if (HX.log) HX.log('err', 'audio_to_midi · the instrument of the new track · ' + plain(e));
      return null;
    }
  }

  async function attachSliceInstrumentToEngineTrack(track) {
    const plan = track && track.slicePlan;
    if (!plan || !track.id) return false;
    const canAddUid = hasTool('plugin_add_by_unique_id');
    const canAddPid = hasTool('plugin_add_by_plugin_id');
    if (!canAddUid && !canAddPid) return false;

    const isSamplerPlan = plan.instrument === 'sampler';
    const uid = isSamplerPlan ? SAMPLER_UID : SIMPLER_UID;
    const dev = track.devices && track.devices[0];
    let pluginIndex = 0;

    try {
      const addRes = canAddUid
        ? await HX.mcp.call('plugin_add_by_unique_id', { id: String(track.id), uniqueId: uid, position: 0 })
        : await HX.mcp.call('plugin_add_by_plugin_id', { id: String(track.id), pluginId: 'lv2:' + uid, position: 0 });
      if (addRes && Number.isFinite(Number(addRes.pluginIndex))) pluginIndex = Number(addRes.pluginIndex);
      else if (addRes && Number.isFinite(Number(addRes.index))) pluginIndex = Number(addRes.index);
      if (dev) {
        dev.real = true;
        dev.index = pluginIndex;
      }

      if (plan.clipPath && hasTool('plugin_set_file')) {
        await HX.mcp.call('plugin_set_file', {
          id: String(track.id),
          pluginIndex,
          property: isSamplerPlan ? SAMPLER_SAMPLE_URI : SIMPLER_SAMPLE_URI,
          path: plan.clipPath,
        });
      }

      if (isSamplerPlan) {
        if (plan.zones && plan.zones.length && hasTool('plugin_set_property')) {
          await HX.mcp.call('plugin_set_property', {
            id: String(track.id),
            pluginIndex,
            propertyUri: SAMPLER_ZONES_URI,
            value: plan.zonesText || serializeSliceZones(plan.zones) || '\n',
            valueType: 'string',
          });
        }
      } else {
        if (hasTool('plugin_set_parameter_by_control_value')) {
          /* Set hx-simpler control ports: 4=mode (2=Slice), 18=slice_count, 19=slice_base */
          await HX.mcp.call('plugin_set_parameter_by_control_value', { id: String(track.id), pluginIndex, controlId: 4, value: 2 });
          await HX.mcp.call('plugin_set_parameter_by_control_value', { id: String(track.id), pluginIndex, controlId: 18, value: plan.sliceCount });
          await HX.mcp.call('plugin_set_parameter_by_control_value', { id: String(track.id), pluginIndex, controlId: 19, value: plan.baseNote });
        }
        if (plan.sliceFractions && plan.sliceFractions.length && hasTool('plugin_set_property')) {
          await HX.mcp.call('plugin_set_property', {
            id: String(track.id),
            pluginIndex,
            propertyUri: SIMPLER_SLICES_URI,
            value: plan.sliceFractions.map((f) => Number(f).toFixed(6)).join(','),
            valueType: 'string',
          });
        }
      }
      return true;
    } catch (e) {
      if (HX.log) HX.log('err', 'slice_attach_instrument · ' + (e && e.message ? e.message : String(e)));
      return false;
    }
  }

  if (HX.opHandlers) {
    HX.opHandlers.sliceMidiTrack = {
      storeOwned: true,
      get: (op) => op.before,
      apply(op, v) {
        if (!S || !S.session || !Array.isArray(S.session.tracks)) return;
        if (v) {
          if (!S.session.tracks.includes(v)) S.session.tracks.push(v);
          const firstClip = v.clips && v.clips[0];
          if (HX.select) HX.select(v.id, firstClip ? firstClip.id : null);
        } else if (op.after) {
          const idx = S.session.tracks.indexOf(op.after);
          if (idx >= 0) S.session.tracks.splice(idx, 1);
          if (op.srcTrackId && HX.select) HX.select(op.srcTrackId, op.srcClipId || null);
        }
        if (HX.emit) HX.emit('session-light');
      },
      async send(op, v) {
        if (!HX.mcp || !HX.mcp.connected) {
          if (HX.log) HX.log('mock', (v ? 'slice_midi_add ' : 'slice_midi_remove ') + JSON.stringify({ id: (v || op.after || {}).id }));
          return;
        }
        if (HX.preserveHistoryWindow) HX.preserveHistoryWindow(4000);
        if (v) {
          /* the new track's notes are steps of the engine's own undo list: what they are is kept, so Undo takes them back
             with the track, and the edits before it can be undone after that */
          const J = HX.engineJob;
          op.steps = null;
          let base = null;
          try { base = J && J.depth ? await J.depth() : null; } catch (_) {}
          const stepsDone = async () => {
            try { if (base != null) op.steps = { base, end: await J.depth() }; } catch (_) {}
          };
          const addArgs = { type: 'midi', count: 1 };
          if (v.name) addArgs.name = v.name;
          const res = (await makeSoundingTrack(v)) || await HX.mcp.call('tracks_add', addArgs);
          const made = res && (
            (res.created && res.created.routes && res.created.routes[0])
            || (res.created && res.created.route)
            || res.route
            || res.track
          );
          const id = res && (
            res.id
            || res.trackId
            || res.track_id
            || res.routeId
            || res.route_id
            || (res.ids && res.ids[0])
            || (made && (made.id || made.routeId || made.route_id))
          );
          if (id) {
            v.id = String(id);
            v.real = true;
          }
          if (v.id && v.name) {
            try {
              if (hasTool('track_rename')) {
                await HX.mcp.call('track_rename', { id: v.id, newName: v.name });
              } else if (Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('track_set_name')) {
                await HX.mcp.call('track_set_name', { id: v.id, track_id: v.id, name: v.name });
              }
            } catch (e) {
              if (HX.log) HX.log('err', 'track_rename · ' + (e && e.message ? e.message : String(e)));
            }
          }
          const clip = v.clips && v.clips[0];
          if (v.id && clip) {
            const isDrum = !!(op && (op.key === 'convert:drums' || String(op.key || '').indexOf('convert:drums:') === 0));
            const midiJson = buildMidiImportJson(isDrum ? (clip.notes || []).map((n) => Object.assign({}, n, { channel: 10 })) : (clip.notes || []), isDrum);
            const startBeat = Number(clip.start) || 0;
            const lenBeats = Math.max(0.25, Number(clip.len) || 4);
            const startSample = beatsToSamples(startBeat);
            const endSample = Math.max(startSample + 1, beatsToSamples(startBeat + lenBeats));
            const sBbt = beatsToBbt(startBeat);
            const eBbt = beatsToBbt(startBeat + lenBeats);
            const clipName = clip.name || v.name || 'MIDI';
            let r = null;
            let regionId = null;
            if (hasTool('midi_note_import_json_to_new_region_samples')) {
              r = await HX.mcp.call('midi_note_import_json_to_new_region_samples', {
                trackId: String(v.id),
                name: clipName,
                startSample,
                endSample,
                midi: midiJson,
              });
              regionId = r && ((r.region && (r.region.regionId || r.region.id)) || r.regionId || r.id);
            } else if (hasTool('midi_note_import_json_to_new_region_bbt')) {
              r = await HX.mcp.call('midi_note_import_json_to_new_region_bbt', {
                trackId: String(v.id),
                name: clipName,
                startBar: sBbt.bar,
                startBeat: sBbt.beat,
                endBar: eBbt.bar,
                endBeat: eBbt.beat,
                midi: midiJson,
              });
              regionId = r && ((r.region && (r.region.regionId || r.region.id)) || r.regionId || r.id);
            } else if ((hasTool('midi_region_add_samples') || hasTool('midi_region_add_bbt')) && hasTool('midi_note_import_json_into_region')) {
              const regRes = hasTool('midi_region_add_samples')
                ? await HX.mcp.call('midi_region_add_samples', {
                    trackId: String(v.id),
                    name: clipName,
                    startSample,
                    endSample,
                  })
                : await HX.mcp.call('midi_region_add_bbt', {
                    trackId: String(v.id),
                    name: clipName,
                    startBar: sBbt.bar,
                    startBeat: sBbt.beat,
                    endBar: eBbt.bar,
                    endBeat: eBbt.beat,
                  });
              regionId = regRes && ((regRes.created && regRes.created.regionId) || (regRes.region && (regRes.region.regionId || regRes.region.id)) || regRes.regionId || regRes.id);   // the real engine answers {created:{regionId}}
              if (regionId) {
                r = await HX.mcp.call('midi_note_import_json_into_region', {
                  regionId: String(regionId),
                  midi: midiJson,
                });
              }
            }
            if (regionId || r) {
              if (regionId) clip.id = String(regionId);
              clip.real = true;
              clip.pos = startSample;
              clip.lenS = Math.max(1, endSample - startSample);
              v.real = true;
              if (v.slicePlan) {
                await attachSliceInstrumentToEngineTrack(v);
              } else if (v.soundPlan && v.devices[0] && v.devices[0].real) {
                await sitUnderItsClip(v, op);
              }
              if (v.arm && hasTool('track_set_rec_enable')) {
                try { await HX.mcp.call('track_set_rec_enable', { id: String(v.id), value: true }, { quiet: true }); } catch (_) {}
              }
              if (HX.select) HX.select(v.id, clip.id);
              if (HX.emit) HX.emit('session-light');
            }
            await stepsDone();
          } else if (v.id && v.slicePlan) {
            await attachSliceInstrumentToEngineTrack(v);
            if (v.arm && hasTool('track_set_rec_enable')) {
              try { await HX.mcp.call('track_set_rec_enable', { id: String(v.id), value: true }, { quiet: true }); } catch (_) {}
            }
          }
        } else if (op.after && op.after.id && hasTool('track_remove')) {
          if (op.steps && HX.engineJob && HX.engineJob.backTo) {
            try { await HX.engineJob.backTo(op.steps.base, op.steps.end); } catch (e) { if (HX.log) HX.log('err', 'undo of the new notes · ' + (e && e.message ? e.message : e)); }
            op.steps = null;
          }
          await HX.mcp.call('track_remove', { track_id: op.after.id, confirm: true });
        }
      },
    };
  }

  function runWorkflow(action, mode, srcTrack, clip, labelSuffix) {
    if (!clip || clip.kind !== 'audio') return Promise.resolve(null);
    const key = clip.id != null ? ('wf:' + action + ':' + mode + ':' + clip.id) : '';
    return singleFlight(key, () => runWorkflowNow(action, mode, srcTrack, clip, labelSuffix));
  }

  /* a long clip has more hits than a sampler has pads: say where the slices end, and what to do about the rest */
  function slicedUpTo(made, clip) {
    const notes = (made && made.notes) || [];
    if (notes.length < MOST_SLICES) return '';
    const end = Math.max(...notes.map((n) => (Number(n.t) || 0) + (Number(n.len) || 0)));
    const at = (made.start || 0) + (HX.noteToView ? HX.noteToView(made.start || 0, end) : end);
    if (at > (clip.start || 0) + (clip.len || 0) - 1) return '';
    return '. These are the first ' + MOST_SLICES + ' hits, up to bar ' + Math.floor(HX.barOf ? HX.barOf(at) : at / 4 + 1) + '. To slice the rest, split the clip there and slice the second half too.';
  }

  async function runWorkflowNow(action, mode, srcTrack, clip, labelSuffix) {
    let result = null;
    try {
      result = await requestEvents(action, mode, clip);
    } catch (e) {
      if (HX.toast) HX.toast(labelSuffix + ' was not possible: ' + plain(e), 5500);
      if (HX.log) HX.log('err', 'audio_to_midi · ' + plain(e));
      return null;
    }
    const events = (result && result.notes) || [];
    if (!events.length) {
      if (HX.toast) HX.toast(action === 'convert' ? 'No clear notes were found in this clip, so no track was made.' : 'No place to cut was found in this clip, so no track was made.', 4500);
      return null;
    }
    const engine = (result && typeof result.engine === 'string' && result.engine) ? result.engine : 'builtin';
    const tracks = (result && Array.isArray(result.tracks)) ? result.tracks : [];
    const trackSpec = buildMidiTrackSpec(srcTrack, clip, labelSuffix, events, { action, mode, path: result.path });
    trackSpec.engine = engine;
    if (tracks.length) trackSpec.detectedTracks = tracks.slice();
    if (trackSpec.clips && trackSpec.clips[0]) trackSpec.clips[0].engine = engine;
    const commitLabel = labelSuffix + ': ' + (clip.name || 'clip');
    await HX.commit(commitLabel, [{
      trackId: '',
      param: 'sliceMidiTrack',
      key: action + ':' + mode,
      srcTrackId: srcTrack ? srcTrack.id : null,
      srcClipId: clip.id,
      before: null,
      after: trackSpec,
    }]);
    const engineLabel = engine === 'dettato' ? 'Dettato' : engine === 'basic_pitch' ? 'Basic Pitch' : engine === 'muscriptor' ? 'MuScriptor' : (engine === 'builtin' ? 'built-in' : 'demo');
    const breakdown = engine === 'dettato' ? formatTrackBreakdown(tracks) : '';
    const rest = action === 'convert' ? '' : slicedUpTo(trackSpec.clips && trackSpec.clips[0], clip);
    if (HX.toast) HX.toast(commitLabel + ' (' + events.length + ' notes · ' + engineLabel + (breakdown ? ' · ' + breakdown : '') + ')' + rest, rest ? 7000 : undefined);
    return trackSpec;
  }

  function convertMultiTrack(srcTrack, clip, opts) {
    if (!clip || clip.kind !== 'audio') return Promise.resolve(null);
    const key = clip.id != null ? ('wf:convert_multi:' + clip.id) : '';
    return singleFlight(key, () => convertMultiTrackNow(srcTrack, clip, opts));
  }

  async function convertMultiTrackNow(srcTrack, clip, opts) {
    const o = opts || {};
    const backend = String(o.backend || 'dettato');
    let result = null;
    try {
      result = inApp()
        ? await requestEvents('convert', 'harmony', clip, { backend })
        : demoMultiTrackResult(clip);
    } catch (e) {
      if (HX.toast) HX.toast('Split by Instrument was not possible: ' + plain(e), 5500);
      if (HX.log) HX.log('err', 'audio_to_midi · ' + plain(e));
      return null;
    }
    const baseNotes = (result && Array.isArray(result.notes)) ? result.notes.slice() : [];
    const tracks = (result && Array.isArray(result.tracks)) ? result.tracks.slice() : [];
    const engine = (result && typeof result.engine === 'string' && result.engine) ? result.engine : 'builtin';

    // When Dettato detected drums in result.tracks, fetch the drum pass too if the harmony pass filtered them out.
    const hasDrumMeta = tracks.some((t) => t && t.is_drum);
    const hasDrumNotes = baseNotes.some((n) => n && (n.is_drum || /^drums?$/i.test(String(n.instrument || n.track_name || ''))));
    let combinedNotes = baseNotes;
    if (inApp() && hasDrumMeta && !hasDrumNotes) {
      try {
        const drumRes = await requestEvents('convert', 'drums', clip, { backend });
        const drumEvents = (drumRes && Array.isArray(drumRes.notes)) ? drumRes.notes : [];
        if (drumEvents.length) {
          const drumTrackMeta = tracks.find((t) => t && t.is_drum);
          const drumName = (drumTrackMeta && drumTrackMeta.name) ? String(drumTrackMeta.name) : 'Drums';
          combinedNotes = combinedNotes.concat(drumEvents.map((n) => Object.assign({}, n, {
            instrument: n.instrument || n.track_name || drumName,
            is_drum: true,
          })));
        }
      } catch (e) {
        if (HX.log) HX.log('warn', 'audio_to_midi · drum pass skipped · ' + plain(e));
      }
    }

    if (!combinedNotes.length) {
      if (HX.toast) HX.toast('No clear notes were found in this clip, so no track was made.', 4500);
      return null;
    }

    const groups = extractInstrumentGroups(combinedNotes, tracks, 'Harmony');
    if (!groups.length) return null;

    const trackSpecs = groups.map((g, idx) => {
      const mode = g.isDrum ? 'drums' : 'harmony';
      const ts = buildMidiTrackSpec(srcTrack, clip, g.name, g.notes, { action: 'convert', mode, path: result.path });
      ts.color = MULTI_TRACK_COLORS[idx % MULTI_TRACK_COLORS.length];
      ts.engine = engine;
      ts.instrumentName = g.name;
      if (tracks.length) ts.detectedTracks = tracks.slice();
      if (!g.isDrum) {
        const synthKind = /\bbass\b/i.test(g.name)
          ? 'bass'
          : (hasSimultaneousNotes(g.notes) ? 'comping' : partOf({ name: g.name }, ts.clips && ts.clips[0] ? ts.clips[0].notes : []));
        ts.soundPlan = { synth: synthKind };
      }
      if (ts.clips && ts.clips[0]) ts.clips[0].engine = engine;
      return ts;
    });

    const commitLabel = 'Split by Instrument: ' + (clip.name || 'clip');
    const ops = trackSpecs.map((ts, idx) => ({
      trackId: '',
      param: 'sliceMidiTrack',
      key: (ts.role === 'drums' ? 'convert:drums:' : 'convert:harmony:') + idx,
      srcTrackId: srcTrack ? srcTrack.id : null,
      srcClipId: clip.id,
      before: null,
      after: ts,
    }));
    await HX.commit(commitLabel, ops);

    const engineLabel = engine === 'dettato' ? 'Dettato' : engine === 'basic_pitch' ? 'Basic Pitch' : engine === 'muscriptor' ? 'MuScriptor' : (engine === 'builtin' ? 'built-in' : 'demo');
    const breakdown = formatTrackBreakdown(groups.map((g) => ({ name: g.name, is_drum: g.isDrum })));
    const countLabel = trackSpecs.length + ' ' + (trackSpecs.length === 1 ? 'track' : 'tracks') + ' · ' + combinedNotes.length + ' notes';
    if (HX.toast) {
      HX.toast(commitLabel + ' (' + countLabel + ' · ' + engineLabel + (breakdown ? ' · ' + breakdown : '') + ')');
    }
    return trackSpecs;
  }

  /* A new part sits a little under the clip it was made from: a few bars of both are played and measured. While the song
     plays, that would stop it, so then the instrument's usual distance is taken. */
  const USUAL_DB = { kit: 5, comping: -7, lead: 4, bass: 4 };
  async function sitUnderItsClip(v, op) {
    const plan = v && v.soundPlan;
    if (!plan || !v.id || !hasTool('track_set_fader_db')) return;
    const src = ((S && S.session && S.session.tracks) || []).find((t) => String(t.id) === String(op.srcTrackId));
    const clip = src && (src.clips || []).find((c) => String(c.id) === String(op.srcClipId));
    const own = Number(src && src.faderDb) || 0;
    let db = own + (plan.kit ? USUAL_DB.kit : USUAL_DB[plan.synth] || 0);
    if (!(HX.T && HX.T.playing) && clip && !src.mute && HX.songParts && HX.songParts.loudness) {
      const m = await HX.songParts.loudness(HX.mcp, [Object.assign({}, src, { clips: [clip], solo: false }), { id: v.id, clips: v.clips }]);
      const a = m && m.loudness[src.id], b = m && m.loudness[v.id];
      if (a != null && b != null) db = own + a - b - 1;
    }
    v.faderDb = Math.round(Math.max(-24, Math.min(6, db)) * 10) / 10;
    try { await HX.mcp.call('track_set_fader_db', { id: String(v.id), db: v.faderDb }); } catch (_) { v.faderDb = 0; }
  }

  function buildPadInstrumentTrackSpec(srcTrack, clip, manifest, flavorMeta) {
    const id = 'pad-inst-track-' + (++seq);
    const clipId = 'pad-inst-clip-' + seq;
    const baseName = (clip && clip.name) || (srcTrack && srcTrack.name) || 'Live Clip';
    const pads = (manifest && Array.isArray(manifest.pads) && manifest.pads.length)
      ? manifest.pads
      : Array.from({ length: MAX_SLICES }, (_, i) => ({
          index: i,
          note: BASE_SLICE_NOTE + i,
          name: (flavorMeta.short || 'Pad') + ' ' + (i + 1),
          path: String((clip && (clip.path || clip.sourcePath || clip.source)) || ''),
          gainDb: 0,
          pan: 0,
          tuneCents: 0,
          chokeGroup: flavorMeta.id === 'messina-harmony' || flavorMeta.id === 'cavern-delay' ? 0 : 1,
        }));

    // A pad without a usable note takes its place in the C1 pad row.
    const padNote = (p, i) => Math.max(0, Math.min(127, Math.round(finiteOr(p && p.note, BASE_SLICE_NOTE + i))));
    const zones = pads.slice(0, 64).map((p, i) => ({
      path: String(p.path || ''),
      loKey: padNote(p, i),
      hiKey: padNote(p, i),
      rootKey: padNote(p, i),
      loVel: 0,
      hiVel: 127,
      rrGroup: 0,
      rrIdx: 0,
      gainDb: finiteOr(p.gainDb, 0),
      pan: finiteOr(p.pan, 0),
      tuneCents: finiteOr(p.tuneCents, 0),
      start: 0,
      end: 1,
      loop: 0,
      chokeGroup: finiteOr(p.chokeGroup, 0),
    }));

    const samplerDev = {
      name: 'HypnoMix Sampler',
      uid: SAMPLER_UID,
      pluginId: 'lv2:' + SAMPLER_UID,
      kind: 'drum_rack',
      isInstrument: true,
      on: true,
      real: false,
      index: 0,
      samplePath: zones[0] ? zones[0].path : '',
      zones,
      padFlavor: flavorMeta.id,
      params: [
        { n: 'Start', symbol: 'start', v: 0, min: 0, max: 1 },
        { n: 'End', symbol: 'end', v: 1, min: 0, max: 1 },
        { n: 'Loop', symbol: 'loop', v: 0, min: 0, max: 1 },
      ],
    };

    const start = Number(clip && clip.start) || 0;
    const len = Math.max(4, Number(clip && clip.len) || 4);
    const starterClip = {
      id: clipId,
      name: baseName + ' · ' + flavorMeta.short + ' (Live)',
      kind: 'midi',
      start,
      len,
      fadeIn: 0,
      fadeOut: 0,
      gainDb: 0,
      muted: false,
      real: false,
      notes: [],
      notesLoaded: true,
      sourceTrackId: srcTrack ? srcTrack.id : null,
      sourceClipId: clip ? clip.id : null,
      sourceClipName: baseName,
    };

    return {
      id,
      name: (manifest && manifest.trackName) || (baseName + ' · ' + flavorMeta.short),
      color: flavorMeta.accent || '#e0895d',
      kind: 'midi',
      role: 'drums',
      isBus: false,
      real: false,
      clips: [starterClip],
      devices: [samplerDev],
      sends: [],
      faderDb: 0,
      pan: 0,
      mute: false,
      solo: false,
      arm: true,
      height: 64,
      meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false },
      padFlavor: flavorMeta.id,
      drumRack: {
        pads: pads.slice(0, 16).map((p, i) => ({
          note: padNote(p, i),
          pitch: padNote(p, i),
          name: String(p.name || ('Pad ' + (i + 1))),
          path: String(p.path || ''),
          pan: finiteOr(p.pan, 0),
          chokeGroup: finiteOr(p.chokeGroup, 0),
        })),
      },
      slicePlan: {
        instrument: 'sampler',
        clipPath: zones[0] ? zones[0].path : '',
        baseNote: BASE_SLICE_NOTE,
        sliceCount: zones.length,
        zones,
        zonesText: (manifest && manifest.zonesText) || serializeSliceZones(zones),
        flavor: flavorMeta.id,
      },
    };
  }

  function sliceToPadInstrument(srcTrack, clip, flavor, opts) {
    const flKey = String(flavor || 'op1-varispeed').trim().toLowerCase();
    const key = clip && clip.id != null ? ('pad:' + flKey + ':' + clip.id) : '';
    return singleFlight(key, () => sliceToPadInstrumentNow(srcTrack, clip, flavor, opts));
  }

  async function sliceToPadInstrumentNow(srcTrack, clip, flavor, opts) {
    const flKey = String(flavor || 'op1-varispeed').trim().toLowerCase();
    const flavorMeta = PAD_FLAVORS.find((f) => f.id === flKey) || PAD_FLAVORS[0];
    const o = opts || {};
    const rawBpm = Number((S && S.session && (S.session.tempo || S.session.bpm)) || o.bpm || 120);
    const bpm = Number.isFinite(rawBpm) && rawBpm > 0 ? rawBpm : 120;
    let clipPath = String(o.path || (clip && (clip.path || clip.sourcePath || clip.source)) || '');
    if (inApp() && !o.path && !o.samples_b64 && !o.samples && clip && clip.kind === 'audio') {
      try {
        clipPath = (await clipAudio(clip)).path;
        if (!clipPath) throw new Error(noFileText());
      } catch (e) {
        if (HX.toast) HX.toast('Could not slice this clip to pads: ' + plain(e), 5500);
        return null;
      }
    }
    const clipName = String(o.clipName || (clip && clip.name) || (srcTrack && srcTrack.name) || 'Live Clip');
    let manifest = null;

    const hasAudioInput = !!(clipPath || o.samples_b64 || o.samples);
    const postFn = (HX.api && typeof HX.api.post === 'function')
      ? (u, b) => HX.api.post(u, b)
      : (typeof HX.post === 'function' ? HX.post : null);
    if (postFn && hasAudioInput) {
      let lastErr = '';
      try {
        const payload = {
          flavor: flavorMeta.id,
          bpm,
          count: MAX_SLICES,
          base_note: BASE_SLICE_NOTE,
          clip_name: clipName,
        };
        const sessDir = typeof resolveSessionDir === 'function' ? resolveSessionDir() : '';
        if (sessDir) payload.session_dir = sessDir;
        if (o.samples_b64) {
          payload.samples_b64 = o.samples_b64;
          payload.channels = Number(o.channels) || 1;
          payload.sr = Number(o.sr) || 48000;
        } else if (o.samples) {
          payload.samples = o.samples;
          payload.sr = Number(o.sr) || 48000;
        } else {
          payload.path = clipPath;
        }
        const res = await postFn('/api/daw/slice-pad-instrument', payload);
        if (res && res.ok && Array.isArray(res.pads)) manifest = res;
        else if (res && res.error) lastErr = String(res.error);
      } catch (e) {
        lastErr = e && e.message ? e.message : String(e);
        if (HX.log) HX.log('warn', 'slice_pad_instrument · ' + lastErr);
      }
      if (!manifest && (!clipPath || inApp())) {
        if (HX.toast) HX.toast('Could not slice audio to pads: ' + (lastErr ? plain(lastErr) : 'the audio could not be read'));
        return null;
      }
    }

    const trackSpec = buildPadInstrumentTrackSpec(srcTrack, clip, manifest, flavorMeta);
    const commitLabel = 'Playable pads (' + flavorMeta.short + '): ' + clipName;
    await HX.commit(commitLabel, [{
      trackId: '',
      param: 'sliceMidiTrack',
      key: 'pad_instrument:' + flavorMeta.id,
      srcTrackId: srcTrack ? srcTrack.id : null,
      srcClipId: clip ? clip.id : null,
      before: null,
      after: trackSpec,
    }]);

    if (HX.select) HX.select(trackSpec.id, trackSpec.clips[0].id);
    if (HX.push3 && typeof HX.push3.setMode === 'function') {
      try { HX.push3.setMode('drummer'); } catch (_) {}
    }
    if (HX.toast) {
      HX.toast('Armed ' + trackSpec.name + ': 16 pads (C1–D#2), ready to play and record');
    }
    return trackSpec;
  }

  HX.sliceMidi = {
    PAD_FLAVORS,
    sliceClip: (t, c, mode) => runWorkflow('slice', mode || 'transients', t, c, 'Slice to MIDI'),
    sliceToDrumRack: (t, c, mode) => runWorkflow('slice_drum_rack', mode || 'transients', t, c, 'Slice to Drum Rack'),
    sliceToPadInstrument,
    convertClip: (t, c, mode) => {
      const m = mode || 'melody';
      const title = m === 'drums' ? 'Audio → Drums' : m === 'harmony' ? 'Audio → Harmony' : 'Audio → Melody';
      return runWorkflow('convert', m, t, c, title);
    },
    convertMultiTrack,
    formatTrackBreakdown,
    toClipNotes,
    soundingTrack: makeSoundingTrack,
    DRUM_KITS,
    computeSliceFractions,
    buildSimplerSliceDevice,
    buildSamplerDrumRackDevice,
    menuItems(t, c) {
      if (!c || c.kind !== 'audio') return [];
      const items = [
        { label: 'Slice to MIDI Track', run: () => HX.sliceMidi.sliceClip(t, c, 'transients') },
        { label: 'Slice to Drum Rack', run: () => HX.sliceMidi.sliceToDrumRack(t, c, 'transients') },
        { sep: true },
        { label: 'Playable pads · Varispeed', run: () => HX.sliceMidi.sliceToPadInstrument(t, c, 'op1-varispeed') },
        { label: 'Playable pads · Choir harmony', run: () => HX.sliceMidi.sliceToPadInstrument(t, c, 'messina-harmony') },
        { label: 'Playable pads · Cavern delay', run: () => HX.sliceMidi.sliceToPadInstrument(t, c, 'cavern-delay') },
        { label: 'Playable pads · Broken tape', run: () => HX.sliceMidi.sliceToPadInstrument(t, c, 'broken-tape') },
        { label: 'Playable pads · Micro-stutter', run: () => HX.sliceMidi.sliceToPadInstrument(t, c, 'micro-stutter') },
        { label: 'Playable pads · Clean 1-beat chops', run: () => HX.sliceMidi.sliceToPadInstrument(t, c, 'clean-chops') },
        { sep: true },
        { label: 'Audio → Drums', run: () => HX.sliceMidi.convertClip(t, c, 'drums') },
        { label: 'Audio → Melody', run: () => HX.sliceMidi.convertClip(t, c, 'melody') },
        { label: 'Audio → Harmony', run: () => HX.sliceMidi.convertClip(t, c, 'harmony') },
        { label: 'Split by Instrument (Dettato)', run: () => HX.sliceMidi.convertMultiTrack(t, c) },
      ];
      if (HX.stemSeparate && typeof HX.stemSeparate.menuItems === 'function') {
        const stemItems = HX.stemSeparate.menuItems(t, c, { includeDeep: true });
        if (Array.isArray(stemItems) && stemItems.length && typeof HX.stemSeparate.openModeSelector === 'function') {
          stemItems.push({ sep: true }, { label: 'Stem Separation Options…', run: () => HX.stemSeparate.openModeSelector(t, c) });
        }
        if (Array.isArray(stemItems) && stemItems.length) {
          if (!stemItems[0] || !stemItems[0].sep) items.push({ sep: true });
          stemItems.forEach((si) => { if (si) items.push(si); });
        }
      }
      return items;
    },
    inspectorRows(t, c) {
      if (!h || !c || c.kind !== 'audio') return [];
      const mkBtn = (id, label, info, fn) => h('button.btn.sm.ghost', {
        type: 'button',
        id,
        'data-info': info,
        onclick: () => { const p = fn(); if (p && p.catch) p.catch((e) => HX.toast && HX.toast(e.message)); },
      }, label);
      return [
        h('span', null, 'Audio → MIDI'),
        h('span.clip-actions', null,
          mkBtn('clipSliceMidiBtn', 'Slice to MIDI Track', 'Slice audio transients into HypnoMix Simpler (Slice mode) on a new MIDI track · one undo step', () => HX.sliceMidi.sliceClip(t, c, 'transients')),
          mkBtn('clipSliceDrumRackBtn', 'Slice to Drum Rack', 'Slice audio transients into a 128-pad Drum Rack (HypnoMix Sampler zones) on a new MIDI track · one undo step', () => HX.sliceMidi.sliceToDrumRack(t, c, 'transients')),
          mkBtn('clipPadsBtn', 'Playable Pads', 'Cut the best 1-beat chops of this clip onto 16 playable pads on a new track, ready to record', () => HX.sliceMidi.sliceToPadInstrument(t, c, 'op1-varispeed')),
          mkBtn('clipChoirPadsBtn', 'Choir Pads', 'Cut the best 1-beat chops of this clip onto 16 pads that play them as harmonies', () => HX.sliceMidi.sliceToPadInstrument(t, c, 'messina-harmony')),
          mkBtn('clipToDrumsBtn', 'Audio → Drums', 'Convert percussive hits to Drum MIDI notes on a new MIDI track · one undo step', () => HX.sliceMidi.convertClip(t, c, 'drums')),
          mkBtn('clipToMelodyBtn', 'Audio → Melody', 'Convert monophonic pitch to MIDI notes on a new MIDI track · one undo step', () => HX.sliceMidi.convertClip(t, c, 'melody')),
          mkBtn('clipToHarmonyBtn', 'Audio → Harmony', 'Convert polyphonic chords to MIDI notes on a new MIDI track · one undo step', () => HX.sliceMidi.convertClip(t, c, 'harmony')),
          mkBtn('clipSplitByInstrumentBtn', 'Split by Instrument', 'Transcribe into separate instrument and drum MIDI tracks with Dettato · one undo step', () => HX.sliceMidi.convertMultiTrack(t, c))),
      ];
    },
  };
})();
