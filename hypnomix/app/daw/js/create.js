/* HypnoDAW · Generative Music Mode (Compose view + in-place + AI Part modal)
   Discrete opt-in feature (off by default, enabled in Settings → Generative Music → Generative Music Mode).
   Supports:
     1. Full Song from Scratch (4 editable MIDI stems: Drums, Bass, Keys/Chords, Lead/Pad)
     2. Add Matching Instrument locked to open song's BPM, Key/Scale, and bar window
     3. Quick MIDI Pattern / Chord Progression
     4. Real WebAudio multi-stem audition (with per-stem Mute) + 1-click Send to Arrange: MIDI tracks that play, one Undo */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;

  const STYLES = [
    { id: 'indie',     label: 'Warm Indie Pop', bpm: 96 },
    { id: 'house',     label: 'Deep House',     bpm: 124 },
    { id: 'lofi',      label: 'Lo-Fi Chill',    bpm: 82 },
    { id: 'trap',      label: 'Trap / 808',     bpm: 140 },
    { id: 'synthwave', label: 'Synthwave',      bpm: 112 },
    { id: 'neosoul',   label: 'Neo-Soul',       bpm: 88 },
    { id: 'ambient',   label: 'Ambient / Film', bpm: 76 },
    { id: 'funk',      label: 'Funk Groove',    bpm: 108 },
  ];

  const INSTRUMENTS = [
    { id: 'bass',    label: 'Bass',       icon: '🎸' },
    { id: 'drums',   label: 'Drums',      icon: '🥁' },
    { id: 'chords',  label: 'Keys/Chords', icon: '🎹' },
    { id: 'pad',     label: 'Synth Pad',  icon: '🌊' },
    { id: 'lead',    label: 'Lead Melody', icon: '✨' },
    { id: 'arp',     label: 'Analog Arp', icon: '⚡' },
    { id: 'guitar',  label: 'Clean Guitar', icon: '🎵' },
    { id: 'strings', label: 'Strings',    icon: '🎻' },
  ];

  const ROOTS = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
  const SCALES = ['Major', 'Minor', 'Dorian', 'Phrygian', 'Lydian', 'Mixolydian', 'Harmonic Minor', 'Pentatonic Minor', 'Pentatonic Major', 'Blues'];
  const SCALE_ID_TO_NAME = {
    major: 'Major', minor: 'Minor', dorian: 'Dorian', phrygian: 'Phrygian',
    lydian: 'Lydian', mixolydian: 'Mixolydian', harmonic_minor: 'Harmonic Minor',
    pent_minor: 'Pentatonic Minor', pent_major: 'Pentatonic Major', blues: 'Blues',
  };
  const SCALE_NAME_TO_ID = {
    'Major': 'major', 'Minor': 'minor', 'Dorian': 'dorian', 'Phrygian': 'phrygian',
    'Lydian': 'lydian', 'Mixolydian': 'mixolydian', 'Harmonic Minor': 'harmonic_minor',
    'Pentatonic Minor': 'pent_minor', 'Pentatonic Major': 'pent_major', 'Blues': 'blues',
  };

  const state = {
    mode: 'song',         // 'song' | 'part' | 'pattern'
    engine: 'midi',       // the only one that composes here (the local audio models have their own panel)
    style: 'indie',
    instrument: 'bass',
    prompt: '',
    bars: 8,
    energy: 0.65,
    swing: 0.10,
    syncProject: true,
    customBpm: 96,
    customRoot: 'A',
    customScale: 'Minor',
    busy: false,
    error: '',
    note: '',
    takes: [],
    activeTakeIdx: 0,
    mutedStems: {},
    playingTakeId: null,
  };

  let rootEl = null;
  let audioCtx = null;
  let playTimers = [];
  let activeNodes = [];
  let partModalEl = null;
  let partModalPrevFocus = null;
  let partModalKeyHandler = null;
  let modalRenderHook = null;
  let sendSeq = 0;

  function formatCreateError(err) {
    const raw = (err && typeof err === 'object' && err.message != null) ? String(err.message) : String(err || '');
    const first = raw.split(/\r?\n/)[0].trim();
    if (!first || /^(undefined|null|nan|error)$/i.test(first)) {
      return 'Could not generate musical ideas right now. Please try again.';
    }
    if (/traceback|file\s+"|internal server error|^http\s+5\d\d/i.test(raw)) {
      return 'The Compose service hit a server error. Make sure HypnoDAW is running and try again.';
    }
    if (/^http\s+4\d\d/i.test(first)) {
      return 'Compose could not accept those settings. Check the tempo, length, and engine, then try again.';
    }
    if (/failed to fetch|networkerror|load failed|econnrefused/i.test(raw)) {
      return 'Could not reach HypnoDAW. Make sure it is running and try again.';
    }
    return first.replace(/\bundefined\b|\bNaN\b/g, 'unknown');
  }

  function projectKey() {
    const k = (HX.getSongKey && HX.getSongKey()) || { root: 9, scaleId: 'minor' };
    const rootName = typeof k.root === 'number'
      ? (ROOTS[((k.root % 12) + 12) % 12] || 'A')
      : (typeof k.root === 'string' && ROOTS.includes(k.root) ? k.root : 'A');
    const scaleName = (k.scaleId && SCALE_ID_TO_NAME[k.scaleId])
      || (typeof k.scale === 'string' && SCALES.includes(k.scale) ? k.scale : 'Minor');
    return { root: rootName, scale: scaleName };
  }
  /* the song's tempo where the playhead is: a song may have several; in the lead-in it is that of the bars behind it */
  const songBpm = () => (HX.grid && HX.grid.many && HX.grid.many() ? HX.grid.playedTempo() : HX.tempo && HX.tempo.here ? HX.tempo.here() : S.session.tempo);
  function effectiveBpm() {
    if (state.syncProject && S.session && S.session.tempo) return Math.round(songBpm() * 100) / 100;
    return state.customBpm || 96;
  }
  function effectiveRoot() {
    return state.syncProject ? projectKey().root : state.customRoot;
  }
  function effectiveScale() {
    return state.syncProject ? projectKey().scale : state.customScale;
  }

  /* ── WebAudio multi-stem audition synthesizer (plays drums, bass, keys, pad, lead cleanly) ── */
  function stopAudition(closeCtx) {
    playTimers.forEach((t) => clearTimeout(t));
    playTimers = [];
    activeNodes.forEach((n) => { try { n.stop && n.stop(); n.disconnect && n.disconnect(); } catch (_) {} });
    activeNodes = [];
    if (closeCtx && audioCtx) {
      try { audioCtx.close(); } catch (_) {}
      audioCtx = null;
    }
    if (state.playingTakeId) {
      state.playingTakeId = null;
      render();
      if (modalRenderHook) modalRenderHook();
    }
  }

  function ensureAudioCtx() {
    if (audioCtx && audioCtx.state === 'closed') audioCtx = null;   /* a closed context never plays again */
    if (!audioCtx && typeof window !== 'undefined') {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) { try { audioCtx = new AC(); } catch (_) { audioCtx = null; } }
    }
    /* Safari reports "interrupted" (not "suspended") after a call or sleep took the sound device: resume both,
       and never leave the resume() promise's rejection unhandled */
    if (audioCtx && audioCtx.state !== 'running' && typeof audioCtx.resume === 'function') {
      try { const p = audioCtx.resume(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
    }
    return audioCtx;
  }

  function midiToHz(m) {
    return 440 * Math.pow(2, (m - 69) / 12);
  }

  function scheduleDrumHit(ctx, dest, pitch, when, vel) {
    const g = (vel / 127) * 0.28;
    if (pitch === 36) {
      // Kick
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(140, when);
      osc.frequency.exponentialRampToValueAtTime(42, when + 0.14);
      gain.gain.setValueAtTime(g * 1.4, when);
      gain.gain.exponentialRampToValueAtTime(0.001, when + 0.22);
      osc.connect(gain); gain.connect(dest);
      osc.start(when); osc.stop(when + 0.24);
      activeNodes.push(osc, gain);
    } else if (pitch === 38 || pitch === 39) {
      // Snare / Clap: filtered noise + tone
      const len = Math.floor(ctx.sampleRate * 0.14);
      const buf = ctx.createBuffer(1, len, ctx.sampleRate);
      const d = buf.getChannelData(0);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.exp(-i / (len * 0.35));
      const src = ctx.createBufferSource(); src.buffer = buf;
      const flt = ctx.createBiquadFilter(); flt.type = 'bandpass'; flt.frequency.value = pitch === 39 ? 1650 : 1200;
      const gain = ctx.createGain();
      gain.gain.setValueAtTime(g * 0.9, when);
      gain.gain.exponentialRampToValueAtTime(0.001, when + 0.14);
      src.connect(flt); flt.connect(gain); gain.connect(dest);
      src.start(when); src.stop(when + 0.15);
      activeNodes.push(src, flt, gain);
    } else {
      // Hi-hat / Crash
      const dur = pitch === 49 ? 0.45 : (pitch === 46 ? 0.18 : 0.055);
      const len = Math.floor(ctx.sampleRate * dur);
      const buf = ctx.createBuffer(1, len, ctx.sampleRate);
      const d = buf.getChannelData(0);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.exp(-i / (len * 0.32));
      const src = ctx.createBufferSource(); src.buffer = buf;
      const flt = ctx.createBiquadFilter(); flt.type = 'highpass'; flt.frequency.value = pitch === 49 ? 4200 : 7200;
      const gain = ctx.createGain();
      gain.gain.setValueAtTime(g * 0.52, when);
      gain.gain.exponentialRampToValueAtTime(0.001, when + dur);
      src.connect(flt); flt.connect(gain); gain.connect(dest);
      src.start(when); src.stop(when + dur + 0.02);
      activeNodes.push(src, flt, gain);
    }
  }

  function scheduleTone(ctx, dest, inst, pitch, when, durSec, vel) {
    const osc = ctx.createOscillator();
    const flt = ctx.createBiquadFilter();
    const gain = ctx.createGain();
    const amp = (vel / 127) * (inst === 'bass' ? 0.22 : inst === 'pad' || inst === 'strings' ? 0.10 : 0.12);
    osc.type = inst === 'bass' ? 'triangle' : (inst === 'pad' || inst === 'strings' ? 'sawtooth' : (inst === 'lead' || inst === 'arp' ? 'square' : 'triangle'));
    osc.frequency.setValueAtTime(midiToHz(pitch), when);
    flt.type = 'lowpass';
    flt.frequency.setValueAtTime(inst === 'bass' ? 420 : (inst === 'pad' ? 980 : 2400), when);
    const atk = (inst === 'pad' || inst === 'strings') ? Math.min(0.22, durSec * 0.35) : 0.012;
    const rel = Math.min(0.18, durSec * 0.4);
    gain.gain.setValueAtTime(0.0001, when);
    gain.gain.linearRampToValueAtTime(amp, when + atk);
    gain.gain.setValueAtTime(amp * 0.78, Math.max(when + atk, when + durSec - rel));
    gain.gain.exponentialRampToValueAtTime(0.0001, when + durSec + 0.04);
    osc.connect(flt); flt.connect(gain); gain.connect(dest);
    osc.start(when); osc.stop(when + durSec + 0.06);
    activeNodes.push(osc, flt, gain);
  }

  function auditionTake(take) {
    if (!take) return;
    if (state.playingTakeId === take.id) { stopAudition(); return; }
    stopAudition();
    const ctx = ensureAudioCtx();
    if (!ctx) { HX.toast && HX.toast('WebAudio unavailable in this browser', 2200); return; }
    const master = ctx.createGain();
    master.gain.value = 0.85;
    master.connect(ctx.destination);
    activeNodes.push(master);

    /* a take with no (or a broken) tempo or length must not reach the audio clock as NaN: an AudioParam
       given a non-finite time throws, and the audition would stop half-scheduled */
    const takeBpm = Number(take.bpm);
    const secPerBeat = 60 / (Number.isFinite(takeBpm) && takeBpm > 0 ? takeBpm : 96);
    const takeBars = Number(take.bars);
    const previewBeats = Math.min((Number.isFinite(takeBars) && takeBars > 0 ? takeBars : 4) * 4, 32); // audition up to 8 bars cleanly
    const t0 = ctx.currentTime + 0.05;
    (Array.isArray(take.tracks) ? take.tracks : []).forEach((tr) => {
      if (!tr || state.mutedStems[tr.instrument]) return;
      (Array.isArray(tr.notes) ? tr.notes : []).forEach((n) => {
        if (!n) return;
        const st = Number(n.start), dur = Number(n.dur), pitch = Number(n.pitch);
        if (!Number.isFinite(st) || !Number.isFinite(pitch) || st < 0 || st >= previewBeats) return;
        const vel = Math.max(1, Math.min(127, Number.isFinite(Number(n.vel)) ? Number(n.vel) : 100));
        const when = t0 + st * secPerBeat;
        const durSec = Math.max(0.06, Math.min(Number.isFinite(dur) && dur > 0 ? dur : 0.25, previewBeats - st) * secPerBeat);
        try {
          if (tr.instrument === 'drums') scheduleDrumHit(ctx, master, pitch, when, vel);
          else scheduleTone(ctx, master, tr.instrument, pitch, when, durSec, vel);
        } catch (_) {}
      });
    });

    state.playingTakeId = take.id;
    render();
    if (modalRenderHook) modalRenderHook();
    const totalMs = Math.round((previewBeats * secPerBeat + 0.35) * 1000);
    playTimers.push(setTimeout(() => {
      if (state.playingTakeId === take.id) stopAudition();
    }, totalMs));
  }

  /* ── Backend calls (/api/daw/generate) ── */
  function authHeaders(extra) {
    const hdrs = Object.assign({}, extra || {});
    if (window.HX_TOKEN && window.HX_TOKEN !== '__TOKEN__') hdrs['X-Hypnomix'] = window.HX_TOKEN;
    return hdrs;
  }

  async function runGenerate(opts) {
    /* one request at a time: a second Cmd+Enter while composing would race, and the slower answer would win */
    if (state.busy) return null;
    stopAudition();
    const o = opts || {};
    const mode = o.mode || state.mode;
    const instrument = o.instrument || state.instrument;
    const bars = o.bars || state.bars;
    const prompt = o.prompt != null ? o.prompt : state.prompt;
    const style = o.style || state.style;
    const bpm = o.bpm || effectiveBpm();
    const root = o.root || effectiveRoot();
    const scale = o.scale || effectiveScale();
    const engine = o.engine || state.engine;
    const energy = o.energy != null ? o.energy : state.energy;
    const swing = o.swing != null ? o.swing : state.swing;

    state.busy = true;
    state.error = '';
    state.note = '';
    render();
    try {
      const res = await fetch('/api/daw/generate', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          mode, engine, prompt, style, bpm, root, scale, bars, instrument, energy, swing,
          seed: prompt + '|' + Date.now(),
          /* This panel runs only inside HypnoDAW: say so, or the server falls back to the DAW picked in
             Setup and refuses a person who picked REAPER there. */
          daw: 'ardour',
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) throw new Error((data && data.error) || ('HTTP ' + res.status));
      state.takes = Array.isArray(data.takes) ? data.takes.filter((t) => t && typeof t === 'object') : [];
      state.activeTakeIdx = 0;
      state.mutedStems = {};
      state.note = data.note || '';
      return data;
    } catch (e) {
      state.error = formatCreateError(e);
      return null;
    } finally {
      state.busy = false;
      render();
    }
  }

  /* ── Send generated take into Arrangement or Session (1 undoable step!) ── */
  function makeDeviceForInstrument(inst, pluginLabel) {
    const name = pluginLabel || 'Surge XT';
    if (inst === 'drums') {
      return {
        name: 'Drum Rack', kind: 'instrument', cat: 'Drums', on: true,
        params: [
          { n: 'Drive', v: 18, min: 0, max: 100, unit: '%', d: 18 },
          { n: 'Punch', v: 42, min: 0, max: 100, unit: '%', d: 42 },
          { n: 'Room',  v: 16, min: 0, max: 100, unit: '%', d: 16 },
          { n: 'Tone',  v: 50, min: 0, max: 100, unit: '%', d: 50 },
        ],
      };
    }
    return {
      name, kind: 'instrument', cat: 'Instruments', on: true,
      params: [
        { n: 'Cutoff',    v: 64, min: 0, max: 100, unit: '%', d: 64 },
        { n: 'Resonance', v: 18, min: 0, max: 100, unit: '%', d: 18 },
        { n: 'Attack',    v: inst === 'pad' || inst === 'strings' ? 45 : 8, min: 0, max: 100, unit: '%', d: 12 },
        { n: 'Release',   v: inst === 'pad' || inst === 'strings' ? 68 : 28, min: 0, max: 100, unit: '%', d: 30 },
        { n: 'Mix',       v: 100, min: 0, max: 100, unit: '%', d: 100 },
      ],
    };
  }

  /* ── The same in the running app: tracks of the engine that sound ── */
  const live = () => !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function' && HX.songParts && HX.sliceMidi && HX.sliceMidi.soundingTrack);
  const isDrums = (tr) => tr.instrument === 'drums' || tr.instrument === 'percussion';
  /* which sound of the app's own synth a part gets (js/synth_sounds.js), and which of the song's parts it is set beside */
  const SOUND_OF = { bass: 'bass', chords: 'comping', guitar: 'comping', pad: 'pad', strings: 'pad' };
  const ROLE_OF = { bass: 'bass', chords: 'keys', guitar: 'keys', lead: 'keys', arp: 'keys', pad: 'pad', strings: 'pad' };
  /* how loud the parts of a new song are (LU), when there is no recording to set them beside */
  const ALONE_LU = { drums: -20, bass: -21, lead: -23, chords: -25, guitar: -25, arp: -27, pad: -28, strings: -28 };
  let sending = false;

  async function sendTakeLive(take, parts, startBeat) {
    const why = HX.editBlocked && HX.editBlocked();
    if (why) { if (HX.toast) HX.toast(why, 3600); return 0; }
    if (sending) return 0;
    sending = true;
    render();
    if (HX.toast) HX.toast('Adding ' + parts.length + (parts.length === 1 ? ' track…' : ' tracks…'), 2200);
    const sess = S.session, all = Array.isArray(sess.tracks) ? sess.tracks : [];
    const takeBars = Number(take.bars), takeBpm = Number(take.bpm);
    const bars = Math.max(1, Math.round(Number.isFinite(takeBars) && takeBars > 0 ? takeBars : 4));
    /* the tempo of a take of its own goes in only where nothing plays yet: a song keeps the one it was played in */
    const empty = !all.some((t) => t && Array.isArray(t.clips) && t.clips.length);
    const own = !state.syncProject && Number.isFinite(takeBpm) && takeBpm > 0 && Math.abs(takeBpm - (Number(sess.tempo) || 0)) > 0.01;
    const tempo = empty && own ? Math.round(takeBpm * 100) / 100 : 0;
    const at = tempo ? 0 : startBeat;
    const sr = Number(sess.sampleRate) || 48000;
    const secOf = (b) => (tempo ? (b * 60) / tempo : HX.beatsToSec(at + (HX.noteToView ? HX.noteToView(at, b) : b)));
    const startSample = Math.round(secOf(0) * sr), endSample = Math.round(secOf(bars * 4) * sr);
    const taken = new Set(all.map((t) => String((t && t.name) || '')));
    const names = parts.map((tr) => {
      const first = String(tr.name || 'AI Part');
      let name = first;
      for (let n = 2; taken.has(name); n++) name = first + ' ' + n;
      taken.add(name);
      return name;
    });
    const notesOf = (tr) => (Array.isArray(tr.notes) ? tr.notes : []).filter((n) => n && typeof n === 'object');

    /* where the faders stand, measured once: beside the song's recordings, else by how loud such a part is in a mix */
    const measure = async (E, made) => {
      const end = all.reduce((m, t) => (!t || t.isMaster || t.isReturn ? m : (t.clips || []).reduce((x, c) => Math.max(x, (Number(c.start) || 0) + (Number(c.len) || 0)), m)), 0);
      const grid = end > 0 && HX.grid && HX.grid.map ? HX.songParts.grid(end) : null;
      const host_mix = empty ? [] : await HX.songParts.clips(all, { sr, bpm: Number(sess.tempo) || 120, grid });
      const got = host_mix.length ? await HX.songParts.levels(E, made, { secOf, bars, origin: grid ? grid.origin : 0, host_mix }) : {};
      const rest = made.filter((m) => !got[m.id]);
      const alone = rest.length ? await HX.songParts.loudness(E, rest.map((m) => ({ id: m.id, clips: [{ start: at, len: tempo ? (bars * 4 * (Number(sess.tempo) || 120)) / tempo : HX.secToBeats(secOf(bars * 4)) - at }] }))) : null;
      return made.map((m) => {
        if (got[m.id]) return got[m.id].fader_db;
        const lu = alone && alone.loudness[m.id];
        return lu == null ? -8 : Math.round(Math.max(-24, Math.min(6, (ALONE_LU[m.instrument] || -24) - lu)) * 10) / 10;
      });
    };
    let faders = null, first = null;
    const put = async (E) => {
      const made = [];
      if (tempo) await E.call('tempo_set_points', { mode: 'replace-all', points: [{ bar: 1, beat: 1, bpm: tempo }] });
      for (let i = 0; i < parts.length; i++) {
        const tr = parts[i], drums = isDrums(tr), notes = notesOf(tr);
        const t = await HX.sliceMidi.soundingTrack({ name: names[i], devices: [],
          soundPlan: drums ? { kit: HX.sliceMidi.DRUM_KITS } : { synth: SOUND_OF[tr.instrument] || 'lead' } }, E);
        if (!t) throw new Error('no instrument for ' + names[i]);
        await E.call('midi_note_import_json_to_new_region_samples', {
          trackId: String(t.id), name: names[i] + ' · ' + take.root + ' ' + take.scale, startSample, endSample,
          midi: HX.songParts.noteImport(notes.map((n) => ({ t: n.start, len: n.dur, note: n.pitch, vel: n.vel })), { channel: drums ? 10 : 1, drums }),
        });
        made.push({ id: String(t.id), role: drums ? 'drums' : ROLE_OF[tr.instrument] || 'keys', instrument: drums ? 'drums' : tr.instrument, notes });
      }
      if (!faders) faders = await measure(E, made);
      for (let i = 0; i < made.length; i++) await E.call('track_set_fader_db', { id: made[i].id, db: faders[i] }, { quiet: true });
      first = made[0] && made[0].id;
    };
    const key = empty && !state.syncProject && HX.setSongKey ? { root: ROOTS.indexOf(take.root), scaleId: SCALE_NAME_TO_ID[take.scale] || 'minor' } : null;
    const keyBefore = key && HX.getSongKey ? HX.getSongKey() : null;
    const setKey = (k) => { if (k && k.root >= 0) HX.setSongKey(k.root, k.scaleId); };
    const what = 'Compose: ' + (take.label || 'AI take') + ' (' + parts.length + ' track' + (parts.length === 1 ? '' : 's') + ')';
    try {
      await (HX.serial || ((fn) => fn()))(async () => {
        const job = HX.engineJob ? await HX.engineJob.begin() : null;
        if (!job) { await put(HX.mcp); if (HX.loadFromEngine) await (HX.reloadKeepingHistory || HX.loadFromEngine)(); return; }
        try { await put(job); } catch (e) { await job.drop(); throw e; }
        await job.finish(what, { redo: put, undone: () => setKey(keyBefore), redone: () => setKey(key) });
      });
      setKey(key);
      if (HX.select && first) HX.select(first);
      if (HX.setView) HX.setView('arrange');
      if (HX.toast) HX.toast('Added ' + parts.length + ' MIDI track' + (parts.length === 1 ? '' : 's')
        + (own && !empty ? ' at the song\u2019s own tempo' : '') + ' (⌘Z takes ' + (parts.length === 1 ? 'it' : 'them') + ' back)', 3200);
      return parts.length;
    } catch (e) {
      if (HX.log) HX.log('err', 'compose · ' + (e && e.message ? e.message : e));
      if (HX.toast) HX.toast('Could not add the tracks: ' + formatCreateError(e), 3600);
      return 0;
    } finally {
      sending = false;
      render();
    }
  }

  function sendTakeToArrange(take, startBeatOverride, alsoAddScene) {
    if (!take || !Array.isArray(take.tracks) || !take.tracks.length || !S.session) return 0;
    stopAudition();
    if (!Array.isArray(S.session.tracks)) S.session.tracks = [];
    const tracks = S.session.tracks;
    const rawStart = Number.isFinite(startBeatOverride)
      ? startBeatOverride
      : (S.transport && S.transport.loop ? Number(S.transport.loopStart) : HX.barStart ? HX.barStart(Math.floor(HX.barOf(HX.pos ? HX.pos() : 0))) : 0);
    const startBeat = Number.isFinite(rawStart) ? Math.max(0, rawStart) : 0;
    const takeBars = Number(take.bars);
    const clipLen = (Number.isFinite(takeBars) && takeBars > 0 ? takeBars : 4) * 4;
    const takeBpm = Number(take.bpm);
    const prevTempo = S.session.tempo;
    const prevKey = HX.getSongKey ? HX.getSongKey() : null;
    const addedTracks = [];
    const addedScene = alsoAddScene ? { name: 'AI · ' + take.root + ' ' + take.scale, tempo: take.bpm } : null;

    const activeTracks = take.tracks.filter((tr) => tr && typeof tr === 'object' && !state.mutedStems[tr.instrument]);
    if (!activeTracks.length) { HX.toast && HX.toast('Unmute at least one stem first', 1800); return 0; }
    if (live()) return sendTakeLive(take, activeTracks, startBeat);

    const sceneIdx = (S.session.scenes && S.session.scenes.length) || 0;
    const stamp = Date.now() + '_' + (++sendSeq);   /* two sends in one millisecond still get their own ids */
    activeTracks.forEach((tr, idx) => {
      const tid = 'ai_' + stamp + '_' + idx;
      const cid = 'aic_' + stamp + '_' + idx;
      const notes = (Array.isArray(tr.notes) ? tr.notes : []).filter((n) => n && typeof n === 'object').map((n, ni) => ({
        id: cid + '_n' + ni,
        pitch: n.pitch,
        start: n.start,
        dur: n.dur,
        vel: n.vel,
      }));
      const clip = {
        id: cid,
        name: (tr.name || 'AI Part') + ' · ' + take.root + ' ' + take.scale,
        start: startBeat,
        len: clipLen,
        gainDb: 0,
        color: tr.color || '#7b8fd6',
        notes,
        generated: { root: take.root, scale: take.scale, bpm: take.bpm, chords: take.chords },
      };
      const slots = [];
      if (alsoAddScene) {
        while (slots.length < sceneIdx) slots.push(null);
        slots[sceneIdx] = Object.assign({}, clip, { id: cid + '_slot' });
      }
      const newTrack = {
        id: tid,
        name: tr.name || ('AI ' + tr.instrument),
        type: 'midi',
        color: tr.color || '#7b8fd6',
        faderDb: tr.instrument === 'drums' ? -4.0 : (tr.instrument === 'bass' ? -5.0 : -7.0),
        pan: tr.instrument === 'pad' ? 0 : (tr.instrument === 'guitar' ? 0.22 : (tr.instrument === 'lead' ? -0.1 : 0)),
        mute: false, solo: false, arm: false, height: 60,
        meter: { l: -60, r: -60, pk: -60, clip: false },
        sends: (S.session.returns || []).map((r, ri) => ({ index: ri, name: r.name, db: ri === 0 ? -18 : -24 })),
        devices: [makeDeviceForInstrument(tr.instrument, tr.plugin)],
        clips: [clip],
        slots,
      };
      addedTracks.push(newTrack);
    });

    const doApply = () => {
      addedTracks.forEach((t) => tracks.push(t));
      if (addedScene && S.session.scenes) S.session.scenes.push(addedScene);
      if (!state.syncProject && Number.isFinite(takeBpm) && takeBpm > 0) {
        S.session.tempo = takeBpm;
        const tEl = HX.$ && HX.$('#tempo');
        if (tEl) tEl.textContent = takeBpm.toFixed(2);
      }
      /* a session with no length yet (undefined < n is false) still grows to hold the new clips */
      const curLen = Number(S.session.lengthBeats);
      if (!(Number.isFinite(curLen) && curLen >= startBeat + clipLen + 16)) S.session.lengthBeats = startBeat + clipLen + 16;
      if (HX.setSongKey && !state.syncProject) {
        const rIdx = ROOTS.indexOf(take.root);
        const sId = SCALE_NAME_TO_ID[take.scale] || 'minor';
        if (rIdx >= 0) HX.setSongKey(rIdx, sId);
      }
      if (HX.select && addedTracks[0]) HX.select(addedTracks[0].id);
      if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
      if (HX.mountMixer) HX.mountMixer();
      if (HX.mountSession) HX.mountSession();
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('session-light');
      HX.emit('select');
    };
    const doUndo = () => {
      addedTracks.forEach((t) => {
        const i = tracks.indexOf(t);
        if (i >= 0) tracks.splice(i, 1);
      });
      if (addedScene && S.session.scenes) {
        const si = S.session.scenes.indexOf(addedScene);
        if (si >= 0) S.session.scenes.splice(si, 1);
      }
      S.session.tempo = prevTempo;
      const tEl = HX.$ && HX.$('#tempo');
      if (tEl && Number.isFinite(Number(prevTempo))) tEl.textContent = Number(prevTempo).toFixed(2);
      if (prevKey && HX.setSongKey && !state.syncProject) HX.setSongKey(prevKey.root, prevKey.scaleId);
      if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
      if (HX.mountMixer) HX.mountMixer();
      if (HX.mountSession) HX.mountSession();
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('session-light');
    };

    doApply();
    if (S.history) {
      S.history.push({ label: 'Compose: ' + (take.label || 'AI take') + ' (' + addedTracks.length + ' track' + (addedTracks.length === 1 ? '' : 's') + ')', undo: doUndo, redo: doApply });
      S.future = [];
      if (HX.syncUndoRedo) HX.syncUndoRedo();
      HX.emit('history');
    }
    if (alsoAddScene) {
      if (HX.setView) HX.setView('session');
      HX.toast && HX.toast('Added AI scene to Session View (' + addedTracks.length + ' loops · ⌘Z to undo)', 2600);
    } else {
      if (HX.setView) HX.setView('arrange');
      HX.toast && HX.toast('Added ' + addedTracks.length + ' AI MIDI track' + (addedTracks.length === 1 ? '' : 's') + ' to Arrange (⌘Z to undo)', 2800);
    }
    return addedTracks.length;
  }

  function sendTakeToSession(take) {
    return sendTakeToArrange(take, 0, true);
  }

  /* ── Mini piano-roll preview canvas for a generated take ── */
  function drawRollPreview(canvas, take) {
    if (!canvas || !take) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const w = canvas.width = Math.max(320, Math.round(canvas.clientWidth || 640));
    const hh = canvas.height = 112;
    ctx.clearRect(0, 0, w, hh);
    ctx.fillStyle = '#121110';
    ctx.fillRect(0, 0, w, hh);

    const totalBeats = Math.max(4, (take.bars || 4) * 4);
    // Bar grid lines
    for (let b = 0; b <= take.bars; b++) {
      const x = Math.round((b * 4 / totalBeats) * w) + 0.5;
      ctx.strokeStyle = b % 4 === 0 ? 'rgba(255,245,230,0.16)' : 'rgba(255,245,230,0.07)';
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, hh); ctx.stroke();
    }
    // Draw notes from each unmuted stem
    (take.tracks || []).forEach((tr) => {
      if (state.mutedStems[tr.instrument]) return;
      ctx.fillStyle = tr.color || '#e0895d';
      (tr.notes || []).forEach((n) => {
        const x = (n.start / totalBeats) * w;
        const nw = Math.max(3, (n.dur / totalBeats) * w - 1);
        const norm = 1 - Math.max(0, Math.min(1, (n.pitch - 30) / 60));
        const y = 8 + norm * (hh - 18);
        ctx.globalAlpha = Math.max(0.45, n.vel / 127);
        ctx.fillRect(x, y, nw, 4);
      });
    });
    ctx.globalAlpha = 1;
  }

  /* ── Main Compose View Render ── */
  function render() {
    if (!rootEl) return;
    /* the view is rebuilt on session changes too: someone typing a prompt keeps the focus and the caret */
    const ae = document.activeElement;
    const keepPrompt = ae && ae.id === 'crPrompt' && rootEl.contains(ae)
      ? { a: ae.selectionStart, b: ae.selectionEnd, top: ae.scrollTop }
      : null;
    rootEl.innerHTML = '';

    const header = h('div.cr-head', null,
      h('div.cr-title', null,
        h('b', null, '✦ Compose · Generative Music Studio'),
        h('small', null, 'Compose a full multi-stem song from scratch, or generate key- and tempo-locked instruments that play with your open track. Everything lands as undoable tracks.')),
      h('div.cr-mode-seg', { role: 'tablist', 'aria-label': 'Generation Mode' },
        [
          { id: 'song', label: 'Full Song (4 Stems)' },
          { id: 'part', label: 'Add Matching Instrument' },
          { id: 'pattern', label: 'MIDI Loop / Chords' },
        ].map((m) => h('button.cr-seg-btn' + (state.mode === m.id ? '.on' : ''), {
          type: 'button', role: 'tab', 'aria-selected': String(state.mode === m.id),
          onclick: () => { state.mode = m.id; if (m.id === 'pattern' && state.bars > 8) state.bars = 4; render(); },
        }, m.label))));

    // Prompt & musical context card
    const promptInput = h('textarea.cr-prompt#crPrompt', {
      rows: 2,
      value: state.prompt,
      /* the words are the seed of the takes (daw_generate.py): they change what comes out, they are not understood */
      placeholder: 'Any words you like. Style, key, length, energy and swing below shape the music; other words here give you other takes.',
      'aria-label': 'Words that vary the takes',
      oninput: (e) => { state.prompt = e.target.value; },
      onkeydown: (e) => {
        e.stopPropagation();
        if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); runGenerate(); }
      },
    });

    const stylePills = h('div.cr-chips', null, STYLES.map((st) =>
      h('button.cr-chip' + (state.style === st.id ? '.on' : ''), {
        type: 'button',
        onclick: () => {
          state.style = st.id;
          if (!state.syncProject) state.customBpm = st.bpm;
          render();
        },
      }, st.label)));

    const instRow = state.mode !== 'song'
      ? h('div.cr-field-group', null,
          h('span.cr-lbl', null, 'Instrument to Generate'),
          h('div.cr-chips', null, INSTRUMENTS.map((ins) =>
            h('button.cr-chip' + (state.instrument === ins.id ? '.on' : ''), {
              type: 'button',
              onclick: () => { state.instrument = ins.id; render(); },
            }, ins.icon + ' ' + ins.label))))
      : null;

    const lockCb = h('input#crSyncProject', {
      type: 'checkbox',
      checked: state.syncProject,
      onchange: (e) => { state.syncProject = !!e.target.checked; render(); },
    });

    const bpmIn = h('input.cr-num', {
      type: 'number', min: 50, max: 200, step: 1,
      value: String(Math.round(effectiveBpm())),
      disabled: state.syncProject,
      onchange: (e) => { state.customBpm = Math.max(50, Math.min(200, Number(e.target.value) || 96)); render(); },
    });
    const rootSel = h('select.cr-sel', {
      disabled: state.syncProject,
      onchange: (e) => { state.customRoot = e.target.value; render(); },
    }, ROOTS.map((r) => h('option', { value: r, selected: r === effectiveRoot() }, r)));
    const scaleSel = h('select.cr-sel', {
      disabled: state.syncProject,
      onchange: (e) => { state.customScale = e.target.value; render(); },
    }, SCALES.map((sc) => h('option', { value: sc, selected: sc === effectiveScale() }, sc)));
    const barsSel = h('select.cr-sel', {
      onchange: (e) => { state.bars = Number(e.target.value) || 8; render(); },
    }, [4, 8, 16, 32].map((b) => h('option', { value: String(b), selected: b === state.bars }, b + ' Bars')));

    const energyIn = h('input', {
      type: 'range', min: 0, max: 100, value: String(Math.round(state.energy * 100)),
      oninput: (e) => { state.energy = Number(e.target.value) / 100; },
    });
    const swingIn = h('input', {
      type: 'range', min: 0, max: 50, value: String(Math.round(state.swing * 100)),
      oninput: (e) => { state.swing = Number(e.target.value) / 100; },
    });

    const genBtn = h('button.btn.primary.cr-gen-btn#crGenerateBtn', {
      type: 'button',
      disabled: state.busy,
      onclick: () => runGenerate(),
    }, state.busy ? 'Composing 3 Takes…' : (state.mode === 'song' ? '✦ Generate 3 Song Takes' : '✦ Generate 3 Matching Takes'));

    const controlsCard = h('div.cr-card', null,
      h('div.cr-prompt-row', null, promptInput, genBtn),
      h('div.cr-field-group', null, h('span.cr-lbl', null, 'Style / Groove'), stylePills),
      instRow,
      h('div.cr-params-row', null,
        h('label.cr-lock', null, lockCb, h('span', null, 'Lock to open song (' + Math.round(effectiveBpm()) + ' BPM · ' + effectiveRoot() + ' ' + effectiveScale() + ')')),
        h('label.cr-mini', null, h('span', null, 'BPM'), bpmIn),
        h('label.cr-mini', null, h('span', null, 'Key'), rootSel, scaleSel),
        h('label.cr-mini', null, h('span', null, 'Length'), barsSel),
        h('label.cr-mini', null, h('span', null, 'Energy'), energyIn),
        h('label.cr-mini', null, h('span', null, 'Swing'), swingIn)));

    const notice = state.error
      ? h('div.cr-notice.err', null, state.error)
      : (state.note ? h('div.cr-notice', null, state.note) : null);

    // Takes & Audition Panel
    let resultsEl;
    if (!state.takes.length) {
      resultsEl = h('div.cr-empty', null,
        h('b', null, 'Ready to compose in ' + effectiveRoot() + ' ' + effectiveScale() + ' · ' + Math.round(effectiveBpm()) + ' BPM'),
        h('p', null, 'Pick a style above, then click Generate. You get 3 takes to listen to, can switch single parts off, and put the one you like into Arrange as MIDI tracks you can edit.'));
    } else {
      const take = state.takes[state.activeTakeIdx] || state.takes[0];
      const isPlaying = state.playingTakeId === take.id;
      const takeTabs = h('div.cr-take-tabs', null,
        state.takes.map((tk, i) => h('button.cr-take-tab' + (i === state.activeTakeIdx ? '.on' : ''), {
          type: 'button',
          onclick: () => { stopAudition(); state.activeTakeIdx = i; render(); },
        }, tk.label)));

      const chordStrip = h('div.cr-chords', null,
        h('span.cr-lbl', null, 'Chords'),
        ...(take.chords || []).slice(0, 8).map((c, idx) => h('span.cr-chord', null, (idx + 1) + ': ' + c)));

      const stemList = h('div.cr-stems', null,
        (Array.isArray(take.tracks) ? take.tracks : []).filter(Boolean).map((tr) => {
          const muted = !!state.mutedStems[tr.instrument];
          return h('button.cr-stem' + (muted ? '.muted' : '.on'), {
            type: 'button',
            style: { borderLeftColor: tr.color || 'var(--acc)' },
            onclick: () => { state.mutedStems[tr.instrument] = !muted; render(); },
          },
            h('b', null, tr.name),
            h('small', null, (Array.isArray(tr.notes) ? tr.notes.length : 0) + ' notes' + (muted ? ' (muted)' : '')));
        }));

      const rollCv = h('canvas.cr-roll');
      requestAnimationFrame(() => drawRollPreview(rollCv, take));

      resultsEl = h('div.cr-card.cr-results', null,
        h('div.cr-res-head', null,
          takeTabs,
          h('div.cr-res-acts', null,
            h('button.btn' + (isPlaying ? '.primary' : ''), {
              type: 'button',
              onclick: () => auditionTake(take),
            }, isPlaying ? '■ Stop Audition' : '▶ Audition Take'),
            h('button.btn.primary#crSendArrangeBtn', {
              type: 'button',
              disabled: sending,
              onclick: () => sendTakeToArrange(take),
            }, sending ? 'Adding…' : '+ Send to Arrange'),
            live() ? null : h('button.btn#crSendSessionBtn', {
              type: 'button',
              onclick: () => sendTakeToSession(take),
            }, '+ Send to Session'))),
        chordStrip,
        rollCv,
        stemList);
    }

    rootEl.append(header, controlsCard, notice || '', resultsEl);
    if (keepPrompt) {
      const pr = rootEl.querySelector('#crPrompt');
      if (pr) {
        try { pr.focus({ preventScroll: true }); } catch (_) { pr.focus(); }
        try { if (keepPrompt.a != null) pr.setSelectionRange(keepPrompt.a, keepPrompt.b); pr.scrollTop = keepPrompt.top; } catch (_) {}
      }
    }
  }

  /* ── Compact In-Place "+ AI Part" Modal from Arrange Toolbar ── */
  function closeAiPartModal() {
    modalRenderHook = null;
    stopAudition();
    if (partModalKeyHandler && typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
      document.removeEventListener('keydown', partModalKeyHandler, true);
    }
    partModalKeyHandler = null;
    if (partModalEl) { partModalEl.remove(); partModalEl = null; }
    const back = partModalPrevFocus;
    partModalPrevFocus = null;
    try { if (back && back.isConnected !== false && typeof back.focus === 'function') back.focus(); } catch (_) {}
  }
  HX.closeAiPartModal = closeAiPartModal;

  /* Generative Music Mode keeps the Compose tab and its toolbar button out of sight; somebody who chose "Add a part" in a menu
     (asked) has asked for exactly this, so the dialog opens either way. */
  HX.openAiPartModal = function (opts) {
    if (!(opts && opts.asked) && !(HX.getGenerativeMode && HX.getGenerativeMode())) return;
    const opener = (typeof document !== 'undefined' && document.activeElement) || null;
    closeAiPartModal();
    partModalPrevFocus = opener;
    const k = projectKey();
    const bpm = Math.round(((S.session && S.session.tempo && songBpm()) || 92) * 100) / 100;
    const from = Number(S.transport && S.transport.loop ? S.transport.loopStart : HX.pos ? HX.pos() : S.transport && S.transport.pos) || 0;
    const startBar = Math.max(1, HX.barOf ? Math.floor(HX.barOf(from) + 1e-6) : Math.floor(from / 4) + 1);
    const startsAt = HX.barStart ? HX.barStart(startBar) : (startBar - 1) * 4;
    let pickInst = state.instrument || 'bass';
    let pickStyle = state.style || 'indie';
    let pickBars = 4;
    let pickPrompt = '';
    let localTake = null;
    let initialFocusEl = null;

    const modal = h('div.cr-modal', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Add Matching AI Instrument Part', tabindex: '-1' });
    const renderModal = () => {
      modal.innerHTML = '';
      const head = h('div.cr-modal-h', null,
        h('div', null,
          h('b', null, '✦ Add Matching AI Part'),
          h('small', null, 'Locked to open song · ' + bpm + ' BPM · ' + k.root + ' ' + k.scale + ' · Starting at Bar ' + startBar)),
        h('button.btn.ghost', { type: 'button', onclick: closeAiPartModal }, 'Close ×'));

      const instChips = h('div.cr-chips', null, INSTRUMENTS.map((ins) =>
        h('button.cr-chip' + (pickInst === ins.id ? '.on' : ''), {
          type: 'button',
          onclick: () => { pickInst = ins.id; renderModal(); },
        }, ins.icon + ' ' + ins.label)));

      const styleSel = h('select.cr-sel', {
        onchange: (e) => { pickStyle = e.target.value; },
      }, STYLES.map((st) => h('option', { value: st.id, selected: st.id === pickStyle }, st.label)));
      const barsSel = h('select.cr-sel', {
        onchange: (e) => { pickBars = Number(e.target.value) || 4; },
      }, [4, 8, 16].map((b) => h('option', { value: String(b), selected: b === pickBars }, b + ' Bars')));

      const pIn = h('input.hx-ov-search', {
        type: 'text', value: pickPrompt,
        placeholder: 'Optional direction (e.g. "driving octave bass for chorus")…',
        oninput: (e) => { pickPrompt = e.target.value; },
        onkeydown: (e) => {
          if (e && e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeAiPartModal(); return; }
          e.stopPropagation();
        },
      });
      initialFocusEl = pIn;

      const genBtn = h('button.btn.primary', {
        type: 'button',
        disabled: state.busy,
        onclick: async () => {
          const data = await runGenerate({
            mode: 'part', instrument: pickInst, style: pickStyle, bars: pickBars,
            prompt: pickPrompt, bpm, root: k.root, scale: k.scale, engine: 'midi',
          });
          /* the dialog was closed (or opened afresh) while composing: do not refill a dialog nobody sees */
          if (modalRenderHook !== renderModal) return;
          if (data && Array.isArray(data.takes) && data.takes[0]) localTake = data.takes[0];
          renderModal();
        },
      }, state.busy ? 'Generating…' : '✦ Generate Part');

      const body = h('div.cr-modal-b', null,
        h('div.cr-field-group', null, h('span.cr-lbl', null, 'Instrument'), instChips),
        h('div.cr-params-row', null,
          h('label.cr-mini', null, h('span', null, 'Groove'), styleSel),
          h('label.cr-mini', null, h('span', null, 'Length'), barsSel),
          pIn, genBtn),
        state.error ? h('div.cr-notice.err', null, state.error) : null);

      if (localTake && localTake.tracks && localTake.tracks.length) {
        const isPlay = state.playingTakeId === localTake.id;
        const cv = h('canvas.cr-roll');
        requestAnimationFrame(() => drawRollPreview(cv, localTake));
        body.append(
          h('div.cr-modal-prev', null,
            h('div.cr-res-head', null,
              h('b', null, (localTake.tracks[0].name || 'AI Part') + ' · ' + (localTake.chords || []).slice(0, 4).join(' – ')),
              h('div.cr-res-acts', null,
                h('button.btn', { type: 'button', onclick: () => auditionTake(localTake) }, isPlay ? '■ Stop' : '▶ Audition'),
                h('button.btn.primary', {
                  type: 'button',
                  onclick: () => { sendTakeToArrange(localTake, startsAt); closeAiPartModal(); },
                }, '+ Insert at Bar ' + startBar))),
            cv));
      }

      const foot = h('div.cr-modal-f', null,
        h('button.btn.ghost', {
          type: 'button',
          onclick: () => { closeAiPartModal(); state.mode = 'song'; if (HX.openCompose) HX.openCompose(); },
        }, 'Open Full Compose Studio →'));
      modal.append(head, body, foot);
    };

    modalRenderHook = renderModal;
    partModalEl = h('div.hx-app-ov.cr-part-ov', {
      onclick: (e) => { if (e.target === partModalEl) closeAiPartModal(); },
    }, modal);
    partModalKeyHandler = (e) => {
      if (e && e.key === 'Escape' && partModalEl) {
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        closeAiPartModal();
        return;
      }
      /* Tab stays inside the dialog (aria-modal): it never walks into the page behind the overlay */
      if (e && e.key === 'Tab' && partModalEl && typeof modal.querySelectorAll === 'function') {
        const f = Array.prototype.filter.call(modal.querySelectorAll('button, input, select, textarea, [tabindex]:not([tabindex="-1"])'), (el) => !el.disabled);
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        const ae = document.activeElement;
        if (!modal.contains(ae)) { e.preventDefault(); first.focus(); }
        else if (e.shiftKey && ae === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && ae === last) { e.preventDefault(); first.focus(); }
      }
    };
    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      document.addEventListener('keydown', partModalKeyHandler, true);
    }
    renderModal();
    document.body.append(partModalEl);
    try { if (initialFocusEl && typeof initialFocusEl.focus === 'function') initialFocusEl.focus(); else if (typeof modal.focus === 'function') modal.focus(); } catch (_) {}
  };

  HX.compose = { sendTake: sendTakeToArrange };

  let mounted = false;
  HX.mountCreate = function () {
    rootEl = HX.$('#viewCreate');
    if (!rootEl) return;
    /* mounting again (a view reload) must not add a second set of listeners */
    if (mounted) { render(); return; }
    mounted = true;
    if (HX.onEnd) HX.onEnd(() => stopAudition(false));
    if (typeof window !== 'undefined') window.addEventListener('pagehide', () => stopAudition(true));
    HX.on('view', (v) => {
      if (v === 'create') render();
      else stopAudition();
    });
    HX.on('song-key', () => { if (S.ui && S.ui.view === 'create') render(); });
    HX.on('session', () => { if (S.ui && S.ui.view === 'create') render(); });
    render();
  };
})();
