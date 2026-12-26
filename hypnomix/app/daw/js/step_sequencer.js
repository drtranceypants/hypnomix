/* HypnoDAW · Polyrhythmic Step Sequencer (v1.8.0)
   Multi-row pattern sequencer with per-row polyrhythmic step lengths (4..32),
   per-step Velocity, Probability (%), and Ratchet (1x..4x), Euclidean generator,
   Swing, built-in WebAudio drum synthesizer preview, and 1-click Print to MIDI Clip. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX || !HX.h) return;
  const h = HX.h;

  const DEFAULT_ROWS = [
    { id: 'kick',  name: 'Kick',       note: 36, color: '#ef4444', steps: 16, synth: 'kick'  },
    { id: 'snare', name: 'Snare',      note: 38, color: '#f59e0b', steps: 16, synth: 'snare' },
    { id: 'clap',  name: 'Clap',       note: 39, color: '#eab308', steps: 16, synth: 'clap'  },
    { id: 'chat',  name: 'Closed Hat', note: 42, color: '#10b981', steps: 16, synth: 'chat'  },
    { id: 'ohat',  name: 'Open Hat',   note: 46, color: '#06b6d4', steps: 16, synth: 'ohat'  },
    { id: 'rim',   name: 'Rim / Perc', note: 37, color: '#3b82f6', steps: 16, synth: 'rim'   },
    { id: 'tom',   name: 'Low Tom',    note: 45, color: '#8b5cf6', steps: 16, synth: 'tom'   },
    { id: 'sub',   name: 'Sub / 808',  note: 36, color: '#ec4899', steps: 16, synth: 'sub'   },
  ];

  const PRESETS = {
    house: {
      label: 'House · Four on Floor',
      swing: 12,
      rows: {
        kick:  { steps: 16, on: [0, 4, 8, 12] },
        snare: { steps: 16, on: [] },
        clap:  { steps: 16, on: [4, 12] },
        chat:  { steps: 16, on: [0, 2, 4, 6, 8, 10, 12, 14] },
        ohat:  { steps: 16, on: [2, 6, 10, 14] },
        rim:   { steps: 16, on: [7, 15] },
        tom:   { steps: 16, on: [14] },
        sub:   { steps: 16, on: [0, 3, 6, 10, 14] },
      },
    },
    trap: {
      label: 'Trap · 808 & Hat Rolls',
      swing: 6,
      rows: {
        kick:  { steps: 16, on: [0, 7, 10] },
        snare: { steps: 16, on: [8] },
        clap:  { steps: 16, on: [8] },
        chat:  { steps: 16, on: [0, 2, 4, 6, 7, 8, 10, 12, 13, 14, 15], ratchets: { 7: 3, 14: 2, 15: 4 } },
        ohat:  { steps: 16, on: [6, 14] },
        rim:   { steps: 16, on: [3, 11] },
        tom:   { steps: 16, on: [] },
        sub:   { steps: 16, on: [0, 7, 10, 14] },
      },
    },
    techno: {
      label: 'Techno · Driving 16th',
      swing: 8,
      rows: {
        kick:  { steps: 16, on: [0, 4, 8, 12] },
        snare: { steps: 16, on: [4, 12] },
        clap:  { steps: 16, on: [12] },
        chat:  { steps: 16, on: [2, 3, 6, 7, 10, 11, 14, 15] },
        ohat:  { steps: 16, on: [2, 6, 10, 14] },
        rim:   { steps: 12, on: [0, 5, 9] },
        tom:   { steps: 16, on: [3, 6, 11, 14] },
        sub:   { steps: 16, on: [2, 6, 10, 14] },
      },
    },
    dnb: {
      label: 'Drum & Bass · Break',
      swing: 0,
      rows: {
        kick:  { steps: 16, on: [0, 10] },
        snare: { steps: 16, on: [4, 12] },
        clap:  { steps: 16, on: [12] },
        chat:  { steps: 16, on: [0, 2, 4, 6, 8, 10, 12, 14], ratchets: { 14: 2 } },
        ohat:  { steps: 16, on: [6] },
        rim:   { steps: 16, on: [7, 9, 15] },
        tom:   { steps: 16, on: [] },
        sub:   { steps: 16, on: [0, 10] },
      },
    },
    dubstep: {
      label: 'Dubstep · Half-Time',
      swing: 0,
      rows: {
        kick:  { steps: 16, on: [0, 6] },
        snare: { steps: 16, on: [8] },
        clap:  { steps: 16, on: [8] },
        chat:  { steps: 16, on: [0, 4, 8, 12, 14] },
        ohat:  { steps: 16, on: [12] },
        rim:   { steps: 16, on: [3, 11, 15] },
        tom:   { steps: 16, on: [14, 15] },
        sub:   { steps: 16, on: [0, 3, 6, 12] },
      },
    },
    polyrhythm: {
      label: 'Polyrhythm · 12/16 Afro',
      swing: 16,
      rows: {
        kick:  { steps: 16, on: [0, 4, 8, 12] },
        snare: { steps: 16, on: [4, 12] },
        clap:  { steps: 12, on: [0, 3, 7, 10] },
        chat:  { steps: 12, on: [0, 2, 4, 6, 8, 10] },
        ohat:  { steps: 12, on: [5, 11] },
        rim:   { steps: 10, on: [0, 3, 6, 8] },
        tom:   { steps: 12, on: [2, 7, 9] },
        sub:   { steps: 16, on: [0, 6, 10] },
      },
    },
    lofi: {
      label: 'Lo-Fi · Boom Bap',
      swing: 28,
      rows: {
        kick:  { steps: 16, on: [0, 7, 10] },
        snare: { steps: 16, on: [4, 12] },
        clap:  { steps: 16, on: [] },
        chat:  { steps: 16, on: [0, 2, 4, 6, 8, 10, 12, 14] },
        ohat:  { steps: 16, on: [14] },
        rim:   { steps: 16, on: [15] },
        tom:   { steps: 16, on: [] },
        sub:   { steps: 16, on: [0, 10] },
      },
    },
    clear: {
      label: 'Clear Pattern',
      swing: 0,
      rows: {},
    },
  };

  function makeCell(on, vel, prob, ratchet) {
    return { on: !!on, vel: vel == null ? 105 : vel, prob: prob == null ? 100 : prob, ratchet: ratchet || 1 };
  }

  function euclideanSteps(pulses, steps) {
    const n = Math.max(1, Math.min(32, steps | 0));
    const k = Math.max(0, Math.min(n, pulses | 0));
    const out = new Array(n).fill(false);
    if (k === 0) return out;
    for (let i = 0; i < n; i++) {
      if (Math.floor((i * k) / n) !== Math.floor(((i - 1) * k) / n)) out[i] = true;
    }
    return out;
  }

  const state = {
    preset: 'house',
    swing: 12,
    bars: 1,
    playing: false,
    tick: -1,
    selected: { rowIdx: 0, stepIdx: 0 },
    rows: DEFAULT_ROWS.map((r) => ({
      ...r,
      muted: false,
      solo: false,
      eucCycle: 0,
      cells: Array.from({ length: 32 }, () => makeCell(false)),
    })),
  };

  let drawer = null;
  let audioCtx = null;
  let timer = null;
  let nextStepTime = 0;

  /* Safari reports "interrupted" (not "suspended") after a phone call, another app or a sleep took the sound
     device, and only a resume() brings it back. A closed context can never play again, so it is replaced. */
  function wakeAudio(ctx) {
    if (ctx && ctx.state !== 'running' && ctx.state !== 'closed' && typeof ctx.resume === 'function') {
      try { const p = ctx.resume(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
    }
    return ctx;
  }
  function ensureAudio() {
    if (audioCtx && audioCtx.state === 'closed') audioCtx = null;
    if (audioCtx) return wakeAudio(audioCtx);
    if (window.__hxSharedAudioCtx && window.__hxSharedAudioCtx.state !== 'closed') {
      audioCtx = window.__hxSharedAudioCtx;
      return wakeAudio(audioCtx);
    }
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    try { audioCtx = new Ctx(); } catch (_) { audioCtx = null; return null; }
    window.__hxSharedAudioCtx = audioCtx;
    noiseCache = {};
    return wakeAudio(audioCtx);
  }

  /* one buffer of noise per drum length, made once: a new buffer for every hat was thousands of samples of
     fresh memory sixteen times a bar */
  let noiseCache = {};
  function noiseBuffer(ctx, dur) {
    const key = ctx.sampleRate + ':' + dur;
    let buf = noiseCache[key];
    if (buf) return buf;
    const len = Math.max(1, Math.floor(ctx.sampleRate * dur));
    buf = ctx.createBuffer(1, len, ctx.sampleRate);
    const data = buf.getChannelData(0);
    for (let i = 0; i < len; i++) data[i] = Math.random() * 2 - 1;
    noiseCache[key] = buf;
    return buf;
  }

  function triggerDrum(kind, vel, time) {
    const ctx = ensureAudio();
    if (!ctx) return;
    const t = Math.max(ctx.currentTime, Number.isFinite(time) ? time : ctx.currentTime);
    const v = Number(vel);
    const gainVal = Math.max(0.05, Math.min(1.0, (Number.isFinite(v) && v > 0 ? v : 100) / 127));

    if (kind === 'kick' || kind === 'sub') {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = 'sine';
      const f0 = kind === 'sub' ? 95 : 155;
      const f1 = kind === 'sub' ? 38 : 44;
      osc.frequency.setValueAtTime(f0, t);
      osc.frequency.exponentialRampToValueAtTime(f1, t + (kind === 'sub' ? 0.16 : 0.08));
      g.gain.setValueAtTime(gainVal * 0.75, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + (kind === 'sub' ? 0.36 : 0.22));
      osc.connect(g).connect(ctx.destination);
      osc.start(t);
      osc.stop(t + (kind === 'sub' ? 0.38 : 0.24));
      return;
    }
    if (kind === 'tom') {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(140, t);
      osc.frequency.exponentialRampToValueAtTime(75, t + 0.14);
      g.gain.setValueAtTime(gainVal * 0.55, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + 0.18);
      osc.connect(g).connect(ctx.destination);
      osc.start(t);
      osc.stop(t + 0.2);
      return;
    }
    if (kind === 'rim') {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = 'square';
      osc.frequency.setValueAtTime(840, t);
      g.gain.setValueAtTime(gainVal * 0.28, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + 0.035);
      osc.connect(g).connect(ctx.destination);
      osc.start(t);
      osc.stop(t + 0.04);
      return;
    }
    // Noise-based percussion: snare, clap, chat, ohat
    const dur = kind === 'ohat' ? 0.26 : kind === 'snare' ? 0.15 : kind === 'clap' ? 0.12 : 0.055;
    const src = ctx.createBufferSource();
    src.buffer = noiseBuffer(ctx, dur);
    const flt = ctx.createBiquadFilter();
    flt.type = (kind === 'chat' || kind === 'ohat') ? 'highpass' : 'bandpass';
    flt.frequency.value = kind === 'snare' ? 1800 : kind === 'clap' ? 1400 : 7500;
    const g = ctx.createGain();
    g.gain.setValueAtTime(gainVal * (kind === 'chat' ? 0.28 : 0.45), t);
    g.gain.exponentialRampToValueAtTime(0.001, t + dur);
    src.connect(flt).connect(g).connect(ctx.destination);
    src.start(t);
    src.stop(t + dur + 0.01);
  }

  function loadPreset(key) {
    const p = PRESETS[key];
    if (!p) return;
    state.preset = key;
    state.swing = p.swing || 0;
    state.rows.forEach((row) => {
      const spec = p.rows && p.rows[row.id];
      row.steps = (spec && spec.steps) ? spec.steps : 16;
      const onSet = new Set((spec && spec.on) || []);
      const rMap = (spec && spec.ratchets) || {};
      for (let i = 0; i < 32; i++) {
        row.cells[i] = makeCell(onSet.has(i), i % 4 === 0 ? 116 : 96, 100, rMap[i] || 1);
      }
    });
    if (drawer && !drawer.hidden) render();
  }

  function applyEuclidean(rowIdx, pulses) {
    const row = state.rows[rowIdx];
    if (!row) return;
    const cycle = [3, 5, 7, 9, 11, 4, 8];
    const k = pulses != null ? pulses : cycle[row.eucCycle++ % cycle.length];
    const pat = euclideanSteps(k, row.steps);
    for (let i = 0; i < row.steps; i++) {
      row.cells[i].on = pat[i];
      if (pat[i] && row.cells[i].vel < 40) row.cells[i].vel = 105;
    }
    if (drawer && !drawer.hidden) render();
    if (HX.toast) HX.toast(row.name + ': Euclidean ' + k + '/' + row.steps, 1400);
  }

  function currentBpm() {
    const s = HX.S && HX.S.session;
    const b = Number((s && (s.tempo || s.bpm)) || 124);
    return Number.isFinite(b) && b >= 40 && b <= 260 ? b : 124;
  }

  function stepPlayback() {
    if (!state.playing) return;
    const ctx = ensureAudio();
    const bpm = currentBpm();
    const sixteenth = 60 / bpm / 4;
    const anySolo = state.rows.some((r) => r.solo);

    // Monotonic tick counter so polyrhythmic row lengths (6/10/12/24/32) never phase-jump
    state.tick = state.tick + 1;
    const isOdd = (state.tick % 2) === 1;
    const swingDelay = isOdd ? (state.swing / 100) * (sixteenth * 0.5) : 0;
    const baseTime = ctx ? ctx.currentTime + 0.015 + swingDelay : 0;
    /* while the sound device is away (context suspended or "interrupted") its clock stands still: every hit
       scheduled meanwhile would land on the same instant and play as one loud burst when it came back */
    const audible = !!ctx && ctx.state === 'running';

    state.rows.forEach((row) => {
      if (!audible || row.muted || (anySolo && !row.solo)) return;
      const idx = state.tick % Math.max(1, row.steps | 0);
      const cell = row.cells[idx];
      if (!cell || !cell.on) return;
      if (cell.prob < 100 && Math.random() * 100 > cell.prob) return;
      const ratch = Math.max(1, Math.min(4, cell.ratchet | 0));
      for (let r = 0; r < ratch; r++) {
        triggerDrum(row.synth, cell.vel, baseTime + (r * sixteenth) / ratch);
      }
    });

    updatePlayheadHighlight();
    /* each step is timed from where the last one should have been, not from when its timer happened to fire,
       so rounding and late timers do not add up into the pattern slowly dragging behind the song's tempo */
    const stepMs = sixteenth * 1000;
    const nowMs = performance.now();
    nextStepTime += stepMs;
    if (!(nextStepTime > nowMs - 250)) nextStepTime = nowMs + stepMs;        // far behind (a sleeping tab): start afresh
    timer = setTimeout(stepPlayback, Math.max(4, Math.round(nextStepTime - nowMs)));
  }

  function startPlay() {
    if (state.playing) return;
    ensureAudio();
    state.playing = true;
    state.tick = -1;
    nextStepTime = performance.now();
    stepPlayback();
    if (drawer && !drawer.hidden) render();
  }

  function stopPlay() {
    state.playing = false;
    state.tick = -1;
    if (timer) { clearTimeout(timer); timer = null; }
    updatePlayheadHighlight();
    if (drawer && !drawer.hidden) render();
  }

  function updatePlayheadHighlight() {
    if (!drawer || drawer.hidden) return;
    drawer.querySelectorAll('.hx-seq-pad.is-now').forEach((el) => el.classList.remove('is-now'));
    if (!state.playing || state.tick < 0) return;
    state.rows.forEach((row, ri) => {
      const si = state.tick % Math.max(1, row.steps | 0);
      const el = drawer.querySelector(`.hx-seq-pad[data-r="${ri}"][data-s="${si}"]`);
      if (el) el.classList.add('is-now');
    });
  }

  function buildMidiNotes() {
    const totalSteps = Math.max(1, state.bars) * 16;
    const anySolo = state.rows.some((r) => r.solo);
    const notes = [];
    const stepBeats = 0.25; // 16th note
    state.rows.forEach((row) => {
      if (row.muted || (anySolo && !row.solo)) return;
      for (let t = 0; t < totalSteps; t++) {
        const cell = row.cells[t % Math.max(1, row.steps | 0)];
        if (!cell || !cell.on) continue;
        const swingBeat = (t % 2 === 1) ? (state.swing / 100) * (stepBeats * 0.5) : 0;
        const ratch = Math.max(1, Math.min(4, cell.ratchet | 0));
        const subDur = stepBeats / ratch;
        for (let r = 0; r < ratch; r++) {
          notes.push({
            pitch: row.note,
            start: +(t * stepBeats + swingBeat + r * subDur).toFixed(4),
            duration: +(subDur * 0.85).toFixed(4),
            velocity: Math.max(1, Math.min(127, cell.vel | 0)),
            chance: +(Math.max(0.05, Math.min(1.0, cell.prob / 100))).toFixed(2),
          });
        }
      }
    });
    return notes;
  }

  /* the session's time signature: [3, 4] is three quarter-note beats a bar, [6, 8] is six eighths (3 quarter
     beats). bpb = quarter-note beats in a bar; perQuarter = the signature's own beats in one quarter note. */
  function sessionMeter() {
    const sess = (HX.S && HX.S.session) || {};
    const m = [sess.meter, sess.sig, sess.timeSig].find((x) => Array.isArray(x) && x.length >= 2);
    let num = m ? Number(m[0]) : 4, den = m ? Number(m[1]) : 4;
    if (!(Number.isFinite(num) && num > 0)) num = 4;
    if (!(Number.isFinite(den) && den > 0)) den = 4;
    return { num, den, bpb: Math.max(0.25, (num * 4) / den), perQuarter: den / 4 };
  }

  /* a second click while the engine is still making the region would print the pattern twice */
  let printing = false;
  async function printToMidiClip() {
    if (printing) return { ok: false, count: 0, reason: 'busy' };
    printing = true;
    try { return await printToMidiClipNow(); } finally { printing = false; }
  }
  const currentTracks = () => (HX.allTracks ? HX.allTracks() : ((HX.S && ((HX.S.session && HX.S.session.tracks) || HX.S.tracks)) || [])).filter((t) => t && !t.isMaster);
  const isMidi = (t) => t.kind === 'midi' || t.type === 'midi';
  const isDrumTrack = (t) => (HX.classifyTrackRole ? HX.classifyTrackRole(t) === 'drums' : /drum|kit/i.test(String(t.name || '')));
  /* the selected MIDI track, else one that plays drums: a beat never lands on somebody's piano. Without the engine (demo)
     no kit can be made, so there any MIDI track will do. */
  function printTarget() {
    const midi = currentTracks().filter(isMidi);
    const chosen = HX.S && HX.S.ui && HX.S.ui.trackId;
    return midi.find((t) => t.id === chosen) || midi.find(isDrumTrack) || (HX.mcp && HX.mcp.connected ? null : midi[0]) || null;
  }
  function newTrackName() {
    const taken = new Set(currentTracks().map((t) => t.name));
    let name = 'Step Drums';
    for (let n = 2; taken.has(name); n++) name = 'Step Drums ' + n;
    return name;
  }
  async function printToMidiClipNow() {
    const notes = buildMidiNotes();
    if (!notes.length) {
      if (HX.toast) HX.toast('Toggle at least one step before printing to MIDI', 2200);
      return { ok: false, count: 0 };
    }
    const lenBeats = Math.max(1, state.bars) * 4;
    const S = HX.S || {};
    const live = !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');
    const hasTool = (name) => !!(HX.mcp && (!HX.mcp.has || HX.mcp.has(name)));
    const target = printTarget();
    const canMakeTrack = live && HX.sliceMidi && typeof HX.sliceMidi.soundingTrack === 'function' && hasTool('track_add_midi');
    if (!target && !canMakeTrack) {
      if (HX.toast) HX.toast('Select or add a MIDI track before printing a Step Sequencer clip', 2600);
      return { ok: false, count: 0, reason: 'no_midi_track' };
    }

    const livePos = typeof HX.pos === 'function' ? HX.pos() : NaN;
    const heard = Number.isFinite(livePos) ? livePos : (S.transport && Number.isFinite(S.transport.beat) ? S.transport.beat : 0);
    /* the beat of the music the playhead is in, and the pattern's length from there (js/tempogrid.js) */
    const G = HX.grid && HX.grid.map ? HX.grid : null;
    let startBeat = Math.max(0, G ? G.view(Math.floor(G.music(heard) + 1e-6)) : Math.floor(heard));
    const viewLen = () => (G ? HX.noteToView(startBeat, lenBeats) : lenBeats);
    /* the pattern never goes over a clip that is already on these bars: on another track of drums, or else after that clip */
    const inTheWay = (t) => (t.clips || []).find((c) => c && c.start < startBeat + viewLen() - 1e-3 && c.start + c.len > startBeat + 1e-3);
    let after = '';
    if (target && !canMakeTrack) {
      for (let c = inTheWay(target); c; c = inTheWay(target)) { startBeat = G ? G.view(Math.ceil(G.music(c.start + c.len) - 1e-3)) : Math.ceil(c.start + c.len - 1e-3); after = ', after the clip that is already there'; }
    }
    const clipName = 'Step Pattern (' + (PRESETS[state.preset] ? PRESETS[state.preset].label.split('·')[0].trim() : 'Custom') + ')';

    if (live && (hasTool('midi_region_add_samples') || hasTool('midi_region_add_bbt'))
      && hasTool('midi_note_edit')) {
      try {
        const sr = Number(S.session && S.session.sampleRate) || 48000;
        /* the timeline's beats run at the session's own tempo, whatever it is (currentBpm() is the preview's
           clamped tempo and would put a 30 or 300 BPM song's clip in the wrong place) */
        const rawTempo = Number(S.session && (S.session.tempo || S.session.bpm));
        const bpm = Number.isFinite(rawTempo) && rawTempo > 0 ? rawTempo : currentBpm();
        const startSample = Math.round((startBeat * 60 / bpm) * sr);
        const endSample = startSample + Math.max(1, Math.round((viewLen() * 60 / bpm) * sr));
        const mt = sessionMeter();
        const bpb = mt.bpb;
        const startBar = Math.floor(startBeat / bpb + 1e-9) + 1;
        const startBeatInBar = Math.max(0, startBeat - (startBar - 1) * bpb) * mt.perQuarter + 1;
        const endTotal = startBeat + lenBeats;
        const endBar = Math.floor(endTotal / bpb + 1e-9) + 1;
        const endBeatInBar = Math.max(0, endTotal - (endBar - 1) * bpb) * mt.perQuarter + 1;
        /* E = one job of the undo list (js/engine_job.js), or the engine itself where that can't be had */
        const put = async (E) => {
          let on = target && (currentTracks().find((t) => String(t.id) === String(target.id)) || currentTracks().find((t) => isMidi(t) && t.name === target.name));
          const full = on && inTheWay(on) ? on.name : '';
          if (full) on = currentTracks().find((t) => isMidi(t) && /^Step Drums( \d+)?$/.test(t.name) && !inTheWay(t));
          if (!on) {
            const name = target && !full ? target.name : newTrackName();
            const made = await HX.sliceMidi.soundingTrack({ name, soundPlan: { kit: HX.sliceMidi.DRUM_KITS }, devices: [] }, E);
            if (!made) throw new Error('no drum kit for a new track');
            on = { id: made.id, name, drums: true };
          }
          const reg = hasTool('midi_region_add_samples')
            ? await E.call('midi_region_add_samples', { trackId: String(on.id), startSample, endSample, name: clipName })
            : await E.call('midi_region_add_bbt', { trackId: String(on.id), startBar, startBeat: startBeatInBar, endBar, endBeat: endBeatInBar, name: clipName });
          const rid = reg && ((reg.created && reg.created.regionId) || reg.regionId || reg.region_id || reg.id);
          if (!rid) throw new Error('the engine made no clip');
          /* written as edits, not as an import: only those carry each step's chance (js/mcp.js sends percent as 0-1).
             A drum kit listens on channel 10. */
          const channel = on.drums || isDrumTrack(on) ? 10 : 1;
          await E.call('midi_note_edit', {
            regionId: String(rid),
            edits: notes.map((n) => ({
              add: true, channel, note: n.pitch, startBeats: n.start, lengthBeats: n.duration, velocity: n.velocity,
              probability: Math.round(n.chance * 100),
            })),
          });
          return { trackId: on.id, name: on.name, regionId: rid, full };
        };
        const done = await (HX.serial || ((fn) => fn()))(async () => {
          const job = HX.engineJob ? await HX.engineJob.begin() : null;
          if (!job) return put(HX.mcp);
          try {
            const r = await put(job);
            await job.finish('Print step pattern', { redo: put });
            return r;
          } catch (e) { await job.drop(); throw e; }
        });
        if (HX.toast) HX.toast('Printed ' + notes.length + ' notes to ' + done.name + (done.full ? ', because ' + done.full + ' already has a clip there' : after), done.full ? 5000 : 2600);
        return { ok: true, count: notes.length, trackId: done.trackId, regionId: done.regionId };
      } catch (e) {
        if (HX.toast) HX.toast('Could not print to a MIDI clip: ' + (e.message || e), 2600);
        return { ok: false, count: 0, reason: String(e && e.message || e) };
      }
    }
    if (!target) {
      if (HX.toast) HX.toast('This engine can\u2019t make MIDI clips', 2600);
      return { ok: false, count: 0, reason: 'engine_region_failed' };
    }

    // Demo / offline session: push into target MIDI track clips using canonical Piano Roll note schema
    if (!Array.isArray(target.clips)) target.clips = [];
    const clipId = 'seq_' + Date.now();
    const prNotes = notes.map((n, idx) => ({
      noteId: clipId + '_n' + idx,
      t: Number(n.start) || 0,
      len: Math.max(0.05, Number(n.duration) || 0.25),
      pitch: Number(n.pitch) || 36,
      vel: Math.max(1, Math.min(127, Math.round(Number(n.velocity) || 100))),
      channel: 1,
      probability: Math.max(0, Math.min(100, Math.round((n.chance != null ? Number(n.chance) : 1) * 100))),
    }));
    const clip = {
      id: clipId,
      name: clipName + ' (' + prNotes.length + 'n)',
      start: startBeat,
      len: lenBeats,
      kind: 'midi',
      color: '#f59e0b',
      notes: prNotes,
    };
    const show = (on) => {
      const i = target.clips.indexOf(clip);
      if (on && i < 0) target.clips.push(clip);
      else if (!on && i >= 0) target.clips.splice(i, 1);
      if (HX.emit) HX.emit('session');
    };
    show(true);
    if (typeof HX.commitUndoable === 'function') HX.commitUndoable('Print step pattern', { undo: () => show(false), redo: () => show(true), skipDo: true });
    if (HX.toast) HX.toast('Printed ' + notes.length + ' MIDI notes to ' + target.name + after, 2600);
    return { ok: true, count: notes.length, trackId: target.id, clipId };
  }

  function ensureDrawer() {
    if (drawer) return drawer;
    drawer = h('section.hx-seq-drawer', {
      id: 'stepSeqDrawer',
      role: 'region',
      'aria-label': 'Polyrhythmic Step Sequencer',
      hidden: true,
    });
    document.body.appendChild(drawer);
    return drawer;
  }

  function render() {
    const d = ensureDrawer();
    if (!state.rows[state.selected.rowIdx]) state.selected.rowIdx = 0;
    const selRow = state.rows[state.selected.rowIdx];
    const selIdx = Math.min(selRow.steps - 1, Math.max(0, state.selected.stepIdx | 0));
    state.selected.stepIdx = selIdx;        // a row made shorter keeps a real step selected (and shown selected)
    const selCell = selRow.cells[selIdx];

    const presetSel = h('select', {
      id: 'hxSeqPreset',
      'aria-label': 'Step Sequencer Preset',
      onchange: (e) => loadPreset(e.target.value),
    }, ...Object.entries(PRESETS).map(([k, v]) => h('option', { value: k, selected: state.preset === k }, v.label)));

    const swingRange = h('input', {
      id: 'hxSeqSwing',
      type: 'range', min: '0', max: '65', step: '1', value: String(state.swing),
      'aria-label': 'Swing amount',
      oninput: (e) => { state.swing = Number(e.target.value) || 0; const lbl = d.querySelector('#hxSeqSwingVal'); if (lbl) lbl.textContent = state.swing + '%'; },
    });

    const barsSel = h('select', {
      id: 'hxSeqBars',
      'aria-label': 'Print length in bars',
      onchange: (e) => { state.bars = Number(e.target.value) || 1; },
    }, ...[1, 2, 4].map((b) => h('option', { value: String(b), selected: state.bars === b }, b + (b === 1 ? ' Bar' : ' Bars'))));

    const playBtn = h('button.hx-seq-btn' + (state.playing ? '.is-play' : ''), {
      id: 'hxSeqPlayBtn',
      type: 'button',
      onclick: () => (state.playing ? stopPlay() : startPlay()),
    }, state.playing ? '■ Stop' : '▶ Play Pattern');

    const printBtn = h('button.hx-seq-btn.is-primary', {
      id: 'hxSeqPrintBtn',
      type: 'button',
      onclick: () => { printToMidiClip(); },
    }, 'Print to MIDI Clip');

    const closeBtn = h('button.hx-seq-btn', {
      id: 'hxSeqCloseBtn',
      type: 'button',
      'aria-label': 'Close Step Sequencer',
      onclick: close,
    }, '✕');

    const head = h('div.hx-seq-head', null,
      h('span.hx-seq-title', null, h('span.hx-seq-dot', { 'aria-hidden': 'true' }), 'Step Sequencer'),
      playBtn,
      h('label.hx-seq-ctl', null, 'Pattern', presetSel),
      h('label.hx-seq-ctl', null, 'Swing', swingRange, h('span', { id: 'hxSeqSwingVal' }, state.swing + '%')),
      h('label.hx-seq-ctl', null, 'Length', barsSel),
      h('span.hx-seq-spacer'),
      printBtn,
      closeBtn,
    );

    const rowEls = state.rows.map((row, ri) => {
      const muteBtn = h('button.hx-seq-mini' + (row.muted ? '.on' : ''), {
        type: 'button',
        title: 'Mute ' + row.name,
        'aria-label': 'Mute ' + row.name,
        onclick: () => { row.muted = !row.muted; render(); },
      }, 'M');
      const soloBtn = h('button.hx-seq-mini' + (row.solo ? '.on' : ''), {
        type: 'button',
        title: 'Solo ' + row.name,
        'aria-label': 'Solo ' + row.name,
        onclick: () => { row.solo = !row.solo; render(); },
      }, 'S');
      const eucBtn = h('button.hx-seq-mini', {
        type: 'button',
        title: 'Euclidean rhythm fill for ' + row.name,
        'aria-label': 'Euclidean fill ' + row.name,
        onclick: () => applyEuclidean(ri),
      }, 'Euc');
      const lenSel = h('select.hx-seq-len', {
        title: 'Polyrhythmic step length for ' + row.name,
        'aria-label': row.name + ' step length',
        onchange: (e) => { row.steps = Math.max(4, Math.min(32, Number(e.target.value) || 16)); render(); },
      }, ...[4, 6, 8, 10, 12, 16, 24, 32].map((n) => h('option', { value: String(n), selected: row.steps === n }, String(n))));

      const pads = [];
      for (let si = 0; si < row.steps; si++) {
        const c = row.cells[si];
        const isBeatAlt = Math.floor(si / 4) % 2 === 1;
        const isSel = state.selected.rowIdx === ri && state.selected.stepIdx === si;
        const cls = 'hx-seq-pad'
          + (isBeatAlt ? ' is-beat-alt' : '')
          + (c.on ? ' is-on' : '')
          + (isSel ? ' is-sel' : '');
        const pad = h('button.hx-seq-pad', {
          type: 'button',
          class: cls,
          'data-r': String(ri),
          'data-s': String(si),
          'aria-label': `${row.name} step ${si + 1} ${c.on ? 'on' : 'off'}`,
          'aria-pressed': c.on ? 'true' : 'false',
          style: {
            '--row-color': row.color,
            '--vel-pct': Math.round((c.vel / 127) * 100) + '%',
            '--prob-alpha': String(0.35 + (c.prob / 100) * 0.65),
          },
          onclick: () => {
            c.on = !c.on;
            state.selected = { rowIdx: ri, stepIdx: si };
            if (c.on) triggerDrum(row.synth, c.vel);
            render();
          },
          oncontextmenu: (e) => {
            e.preventDefault();
            state.selected = { rowIdx: ri, stepIdx: si };
            if (!c.on) c.on = true;
            c.ratchet = (c.ratchet % 4) + 1;
            render();
          },
        },
          h('span.hx-seq-vel', { 'aria-hidden': 'true' }),
          c.on && c.ratchet > 1 ? h('span.hx-seq-ratch', { 'aria-hidden': 'true' }, c.ratchet + '×') : null,
        );
        pads.push(pad);
      }

      return h('div.hx-seq-row' + (row.muted ? '.is-muted' : ''), { style: { '--row-color': row.color } },
        h('div.hx-seq-lane-hdr', null,
          h('span.hx-seq-lane-name', {
            title: 'Click to audition ' + row.name,
            onclick: () => triggerDrum(row.synth, 112),
          }, row.name),
          muteBtn, soloBtn, eucBtn, lenSel,
        ),
        h('div.hx-seq-steps', { style: { '--row-steps': String(row.steps) } }, ...pads),
      );
    });

    const updateSelectedPadVisual = () => {
      const padEl = d.querySelector(`.hx-seq-pad[data-r="${state.selected.rowIdx}"][data-s="${selIdx}"]`);
      if (padEl) {
        padEl.classList.toggle('is-on', selCell.on);
        padEl.style.setProperty('--vel-pct', Math.round((selCell.vel / 127) * 100) + '%');
        padEl.style.setProperty('--prob-alpha', String(0.35 + (selCell.prob / 100) * 0.65));
      }
    };
    const velValEl = h('span', { id: 'hxSeqVelVal' }, String(selCell.vel));
    const probValEl = h('span', { id: 'hxSeqProbVal' }, selCell.prob + '%');
    const velInp = h('input', {
      type: 'range', min: '20', max: '127', value: String(selCell.vel),
      'aria-label': 'Selected step velocity',
      oninput: (e) => {
        selCell.vel = Number(e.target.value) || 100;
        selCell.on = true;
        velValEl.textContent = String(selCell.vel);
        updateSelectedPadVisual();
      },
    });
    const probInp = h('input', {
      type: 'range', min: '10', max: '100', step: '5', value: String(selCell.prob),
      'aria-label': 'Selected step probability',
      oninput: (e) => {
        selCell.prob = Number(e.target.value) || 100;
        selCell.on = true;
        probValEl.textContent = selCell.prob + '%';
        updateSelectedPadVisual();
      },
    });
    const ratchSel = h('select', {
      'aria-label': 'Selected step ratchet',
      onchange: (e) => { selCell.ratchet = Number(e.target.value) || 1; selCell.on = true; render(); },
    }, ...[1, 2, 3, 4].map((r) => h('option', { value: String(r), selected: selCell.ratchet === r }, r + '×')));

    const foot = h('div.hx-seq-foot', null,
      h('span.hx-seq-inspector', null,
        h('strong', null, `${selRow.name} · Step ${selIdx + 1}/${selRow.steps}`),
        h('label.hx-seq-ctl', null, 'Vel', velInp, velValEl),
        h('label.hx-seq-ctl', null, 'Chance', probInp, probValEl),
        h('label.hx-seq-ctl', null, 'Ratchet', ratchSel),
      ),
      h('span.hx-seq-hint', null, 'Click step to toggle · Right-click to cycle 2×/3×/4× ratchet · Esc to close'),
    );

    /* the drawer is rebuilt on every change: keyboard focus goes back to the same control (a step by its row and
       number, anything else by its id or its place), or each Space/Enter on a step would drop focus to the page */
    const FOCUSABLE = 'button, select, input';
    const ae = document.activeElement;
    let keep = null;
    if (ae && ae !== d && d.contains(ae)) {
      keep = {
        id: ae.id || '',
        r: ae.getAttribute('data-r'),
        s: ae.getAttribute('data-s'),
        tag: ae.tagName,
        at: Array.prototype.indexOf.call(d.querySelectorAll(FOCUSABLE), ae),
      };
    }
    d.replaceChildren(head, h('div.hx-seq-body', null, ...rowEls), foot);
    if (keep) {
      let target = null;
      if (keep.id) target = d.querySelector('#' + keep.id);
      else if (keep.r != null && keep.s != null) {
        const row = state.rows[Number(keep.r)];
        const si = row ? Math.min(Number(keep.s), row.steps - 1) : 0;
        target = d.querySelector('.hx-seq-pad[data-r="' + Number(keep.r) + '"][data-s="' + si + '"]');
      } else if (keep.at >= 0) {
        const cand = d.querySelectorAll(FOCUSABLE)[keep.at];
        if (cand && cand.tagName === keep.tag) target = cand;
      }
      if (target && typeof target.focus === 'function') { try { target.focus({ preventScroll: true }); } catch (_) { target.focus(); } }
    }
    updatePlayheadHighlight();
  }

  function syncToggleBtn() {
    const btn = document.getElementById('togStepSeq');
    if (btn) {
      const openNow = !!(drawer && !drawer.hidden);
      btn.classList.toggle('on', openNow);
      btn.setAttribute('aria-pressed', openNow ? 'true' : 'false');
    }
  }

  function open() {
    const d = ensureDrawer();
    d.hidden = false;
    render();
    syncToggleBtn();
  }

  function close() {
    stopPlay();
    if (drawer) drawer.hidden = true;
    syncToggleBtn();
  }

  function toggle() {
    if (drawer && !drawer.hidden) close();
    else open();
  }

  loadPreset('house');

  function hasHigherModalOpen() {
    /* the Command Palette is #cmdPaletteOverlay (there is no #cmdPalette element) */
    return !!document.querySelector('.overlay:not([hidden]), .hx-ss-overlay:not([hidden]), #cmdPaletteOverlay:not([hidden])');
  }

  document.addEventListener('keydown', (e) => {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (e.key === 'Escape' && drawer && !drawer.hidden) {
      if (hasHigherModalOpen()) return;
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '') && !drawer.contains(t)) return;
      e.preventDefault();
      close();
      return;
    }
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyQ') {
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '')) return;
      if (hasHigherModalOpen()) return;   /* never open or close the sequencer behind the Command Palette or a dialog */
      e.preventDefault();
      toggle();
    }
  });

  function wireToggle() {
    const btn = document.getElementById('togStepSeq');
    if (btn && !btn.dataset.seqWired) { btn.dataset.seqWired = '1'; btn.addEventListener('click', toggle); }
  }
  /* a script loaded after the page finished parsing never hears DOMContentLoaded */
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireToggle);
  else wireToggle();

  HX.stepSequencer = {
    open,
    close,
    toggle,
    isOpen: () => !!(drawer && !drawer.hidden),
    loadPreset,
    applyEuclidean,
    printToMidiClip,
    buildMidiNotes,
    euclideanSteps,
    sessionMeter,
    getState: () => state,
  };
})();
